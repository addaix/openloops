"""Everything you could act on, as one list of task records: gather, classify, merge.

:func:`openloops.owed` answers *"what do I owe, and is it still owed?"* for one label.
A task board needs a wider net and a different answer: every open item across a fleet
that asks something of the human (the `manual-task` issues, the issues titled
"Decide…", the PRs waiting on their review), each turned into a **task record** saying
what to do, where to do it, how long it takes and on which device.

Three steps, each a plain function:

1. :func:`gather` sweeps several owners with ``gh search``, one query per owner and
   kind so no owner's results crowd out another's, with no 50-row cap (the search
   API's own ceiling of 1000 per query is the limit, and a query that reaches it is
   *reported* as saturated, never truncated quietly). Exclusions are keyword arguments.
2. :func:`classify` turns each candidate into a record through a ``classifier=``. The
   default, :func:`heuristic_classify`, is deterministic: label, title and body
   patterns decide the tier, the pattern and the minutes, and the deep-link builders
   point at the exact settings page. No model is called, here or anywhere in
   openloops. The richer path is the classifier brief shipped with the
   ``openloops-phone-board`` skill: a subagent reads each item and writes records in
   the same schema, which :func:`merge_records` lays over the heuristic ones.
3. :func:`merge_records` combines record sources by URL, later sources winning, and
   normalises every record to :data:`TASK_FIELDS`.

The record schema is :class:`Task`, defined once, here. The board page, the build
step and the classifier brief all read it; a field added anywhere else is a field the
others do not know about.

**Read-only, like the rest of openloops.** Gathering runs ``gh search``; nothing here
comments, closes, labels or approves anything.

    >>> candidate = {
    ...     'url': 'https://github.com/acme/widget/issues/7', 'repo': 'acme/widget',
    ...     'number': 7, 'title': 'Add the NPM_TOKEN secret so CI can publish',
    ...     'body': '', 'labels': ['manual-task'], 'created': '2026-08-01',
    ... }
    >>> record = heuristic_classify(candidate)
    >>> record['tier'], record['pattern'], record['id']
    ('browser', 'github-settings', 'acme/widget#7')
    >>> [link['label'] for link in record['links']]
    ['GitHub: Actions secrets', 'Issue']
"""

from __future__ import annotations

import fnmatch
import glob
import json
import os
import re
import sys
import time
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path
from typing import Any, NamedTuple

# The one `gh` shell-out and the owner rule live in `obligations` (see the note in
# `blockers`); this module reuses them rather than growing a second copy.
from openloops.icebox import is_iceboxed
from openloops.obligations import (
    SKIP_ARCHIVED,
    DFLT_LABEL,
    DFLT_LIST_TIMEOUT,
    GhRateLimited,
    GhUnavailable,
    _gh,
    configured_owners,
)
from openloops.task_body import CONFIDENCES, IMPACTS, LABELS, labels_of, parse_task_body

__all__ = [
    "DFLT_SEARCHES",
    "PATTERNS",
    "STATUSES",
    "TASK_FIELDS",
    "apply_reviews",
    "TIERS",
    "Rule",
    "Task",
    "classify",
    "gather",
    "github_settings_url",
    "heuristic_classify",
    "load_records",
    "merge_records",
    "npm_access_url",
    "pypi_publishing_url",
]

# --------------------------------------------------------------------------------
# The record schema: the single source of truth.
# --------------------------------------------------------------------------------

#: Where the human does the thing, cheapest first. The board sorts and filters on it.
TIERS = ("tap", "browser", "session", "physical", "mac-only")
#: Whether the item still asks anything of the human.
STATUSES = ("open", "likely-done", "not-for-user", "stale")
#: The controlled vocabulary of repeated chores. A run on the board groups one pattern.
PATTERNS = (
    "npm-trusted-publisher",
    "npm-first-publish",
    "npm-scope",
    "npm-other",
    "pypi-trusted-publisher",
    "pypi-release",
    "api-key",
    "github-settings",
    "server-chore",
    "decision",
    "review-pr",
    "merge-bot-pr",
    "record",
    "device-test",
    "listen-look",
    "live-check",
    "purchase",
    "mac-only",
    "other",
)
KINDS = ("issue", "pr")
NEEDS = ("question", "decision")
#: What a task asks of the human, as an A2A state name (:data:`openloops.loops.STATES`).
#: Every task is ``input-required``: ``status`` carries the classifier's guess that it is
#: done or moot, which is advisory, while the loop states ``completed``/``canceled``/
#: ``rejected`` are final.
TASK_STATE = "input-required"
#: A task card shows the command; a longer one is cut (the issue holds the whole of it).
MAX_COMMAND_CHARS = 2000
#: The preference step's vocabularies for :attr:`Task.review`.
REVIEW_VERDICTS = ("auto", "shown", "logged")
REVIEW_RISKS = ("low", "medium", "high", "uncalibrated")
REVIEW_STANCES = ("fine", "caution", "object")
REVIEW_SEVERITIES = ("blocker", "major", "minor")


@dataclass
class Task:
    """One thing the human could act on. Every record carries every field.

    ``decision`` is ``{question, options, recommendation}`` or ``None``; ``links`` are
    ``{label, url}`` with the item itself last; ``prompt`` is a paste-ready request for
    a coding session (session tier). ``source`` says how the item was found and
    ``created`` when it was opened (``YYYY-MM-DD``). ``command`` is the issue's shell
    command (its first shell code block outside "What I found", at most
    :data:`MAX_COMMAND_CHARS`), or ``None``: the board's "Runnable by command" filter
    and the run plans of ADR-018 key on it. ``run`` is derived from it: the
    ``ol runbook-issue`` line for an issue that carries a command
    (:func:`openloops.obligations.runbook_line`), which a card offers before the command.

    ``blocked_by`` lists the open issues this one waits on (GitHub's ``blocked_by``
    edges, ``owner/name#number``): ``[]`` when none, ``None`` when they were not read
    (never rounded into "ready"). ``facets`` is computed at board build
    (:func:`openloops.facets.task_facets`); a source's value is replaced there.

    ``review`` is ``{verdict, disagreement_risk, reason, concerns}`` or ``None``:
    ``verdict`` one of :data:`REVIEW_VERDICTS` (the gate's route),
    ``disagreement_risk`` one of :data:`REVIEW_RISKS`, ``reason`` a string and
    ``concerns`` a list of ``{concern, stance, severity, reason}`` with ``stance`` in
    :data:`REVIEW_STANCES` and ``severity`` in :data:`REVIEW_SEVERITIES`. It is written
    by a separate, external preference step at board-build time; this package only
    carries it (normalised, never raising) and the board page shows it.

    ``due`` and ``remind_at`` are ISO dates or datetimes a source gives (``None`` when it
    gives none or a value that is not one). ``state`` (an A2A name) is always
    :data:`TASK_STATE` and never taken from a source: the task carries the desk's fields.
    The command's risk is the ``risk`` facet (:mod:`openloops.facets`).

    ``manual_task`` says the issue carries the ``manual-task`` label (its Done goes through
    ``ol done``: the check decides). ``confidence`` (:data:`~openloops.task_body.CONFIDENCES`)
    and ``impact`` (:data:`~openloops.task_body.IMPACTS`) are the recommendation's two words
    read from the body (``""`` when it gives none), and ``task_labels`` the ``do/*`` and
    ``needs/*`` labels its fields give it (:func:`openloops.task_body.labels_of`, ADR-015 §7);
    they come from the body the gatherer read, never from a brief.

    >>> Task.from_mapping({'id': 'a/b#1', 'tier': 'nope', 'pattern': 'x'}).tier
    'session'
    >>> t = Task.from_mapping({'id': 'a/b#1', 'status': 'likely-done', 'due': '2026-12-09'})
    >>> t.state, t.due
    ('input-required', '2026-12-09')
    """

    id: str
    url: str | None = None
    kind: str = "issue"
    org: str | None = None
    repo: str | None = None
    title: str = ""
    ask: str = ""
    tier: str = "session"
    minutes: int | None = None
    links: list[dict[str, str]] = field(default_factory=list)
    decision: dict[str, Any] | None = None
    prompt: str | None = None
    machine: str | None = None
    unblocks: list[str] = field(default_factory=list)
    pattern: str = "other"
    pattern_key: str | None = None
    status: str = "open"
    note: str | None = None
    source: str | None = None
    created: str | None = None
    review: dict[str, Any] | None = None
    command: str | None = None
    run: str | None = None
    #: The last check of the task (ADR-021): when, and what it said; ``None`` = never read.
    checked_at: str | None = None
    verdict: str | None = None
    #: The current command when a comment by the person corrected the body's (#276).
    newer_command: str | None = None
    #: The same for the ``**Verify:**`` predicate.
    newer_verify: str | None = None
    ref: str | None = None
    blocked_by: list[str] | None = None
    facets: dict[str, list[str]] = field(default_factory=dict)
    due: str | None = None
    remind_at: str | None = None
    state: str = "input-required"
    manual_task: bool = False
    confidence: str = ""
    impact: str = ""
    task_labels: list[str] = field(default_factory=list)
    #: The issue asks for a command and names its check but its body lost the ``**Run
    #: it:**`` line (#299); the card says so (``ol run-line-fix``).
    run_line_missing: bool = False
    #: Why ``ol runbook-issue`` would refuse the body's command (#347), ``""`` when it
    #: would plan it: the card then offers no run line.
    not_runnable: str = ""
    #: The body's commands would refuse, with or without a Run it line (#351): a raw
    #: body has nothing to fix (no ``not_runnable`` nag) and is offered no run line.
    run_refused: bool = False
    #: What the owner is asked besides doing: ``"question"`` or ``"decision"`` (a label or
    #: the ``needs-human`` marker, :data:`ASK_LABELS_BY_NEED`), ``""`` for none.
    need: str = ""

    @classmethod
    def from_mapping(cls, record: Mapping[str, Any]) -> Task:
        """Normalise a record from any source: unknown keys dropped, bad vocabulary fixed.

        A value outside its vocabulary becomes the field's safe default (``session``
        tier, ``other`` pattern, ``open`` status) rather than an error, because one
        sloppy classifier record must not sink a board of three hundred.
        """
        known = {f.name for f in fields(cls)}
        values = {k: v for k, v in record.items() if k in known}
        # A GitHub URL decides the id, so a heuristic record and a brief's record for
        # the same item always share a key, whichever of the two fields each one set.
        url = values.get("url") or ""
        values["id"] = (
            _id_of(url) if _GITHUB_ITEM.match(url) else values.get("id") or url
        )
        for name in ("title", "ask"):
            values[name] = str(values.get(name) or "")
        task = cls(**values)
        task.minutes = _int_or_none(task.minutes)
        task.manual_task = bool(task.manual_task)
        task.need = task.need if task.need in NEEDS else ""
        task.confidence = task.confidence if task.confidence in CONFIDENCES else ""
        task.impact = task.impact if task.impact in IMPACTS else ""
        task.task_labels = [
            str(label) for label in task.task_labels or () if str(label) in LABELS
        ]
        if task.tier not in TIERS:
            task.tier = "session"
        if task.pattern not in PATTERNS:
            task.pattern = "other"
        if task.status not in STATUSES:
            task.status = "open"
        if task.kind not in KINDS:
            task.kind = "pr" if "/pull/" in (task.url or "") else "issue"
        task.links = list(task.links or [])
        task.unblocks = list(task.unblocks or [])
        if task.blocked_by is not None:
            task.blocked_by = [str(r) for r in task.blocked_by if str(r).strip()]
        task.facets = {
            str(k): [str(v) for v in vs]
            for k, vs in (task.facets or {}).items()
            if isinstance(vs, (list, tuple))
        }
        task.review = _clean_review(task.review)
        if task.command is not None:
            task.command = str(task.command).strip()[:MAX_COMMAND_CHARS] or None
        task.run = _run_line(task)
        task.newer_command = (
            str(task.newer_command).strip()[:MAX_COMMAND_CHARS] or None
            if task.newer_command
            else None
        )
        task.newer_verify = (
            str(task.newer_verify).strip()[:MAX_COMMAND_CHARS] or None
            if task.newer_verify
            else None
        )
        task.checked_at = _iso_or_none(task.checked_at)
        task.verdict = _in_or_none(task.verdict, tuple(_check_verdicts()))
        if not task.checked_at:
            task.verdict = None
        task.ref = reference(task)
        task.due = _iso_or_none(task.due)
        task.remind_at = _iso_or_none(task.remind_at)
        task.state = TASK_STATE
        return task

    def as_dict(self) -> dict[str, Any]:
        """JSON-ready form."""
        return asdict(self)


#: Every key on every record, in schema order.
TASK_FIELDS = tuple(f.name for f in fields(Task))


_GITHUB_ITEM = re.compile(r"https://github\.com/([^/]+/[^/]+)/(?:issues|pull)/(\d+)")
_ISSUE_REF = re.compile(r"[\w.-]+/[\w.-]+#\d+")


MAX_REF_LINE = 120


def reference(task: Task) -> str | None:
    """A short reference to paste into a session: one line saying what the task is, then
    its link (its id when it has none). Always derived; ``None`` for a task with neither.

    >>> reference(Task.from_mapping({'url': 'https://github.com/a/b/issues/3', 'title': 'Renew the cert'})).splitlines()
    ['Renew the cert', 'https://github.com/a/b/issues/3']
    >>> reference(Task.from_mapping({'id': 'pile-4', 'ask': 'Call Ana'})).splitlines()
    ['Call Ana', 'pile-4']
    >>> reference(Task.from_mapping({})) is None
    True
    """
    what = " ".join((task.title or task.ask or "").split())
    if len(what) > MAX_REF_LINE:
        what = what[: MAX_REF_LINE - 1].rstrip() + "…"
    where = task.url or task.id or ""
    return "\n".join(x for x in (what, where) if x) or None


def with_stale_commands(
    candidates: Iterable[Mapping[str, Any]],
    *,
    owners: Sequence[str],
    read: Callable[[list[str]], Mapping[str, str]],
    field: str = "newer_command",
) -> list[dict[str, Any]]:
    """*candidates* with ``newer_command`` (or *field*) set on each manual task whose command was
    corrected in a comment by the person (*read*: ``owners -> {ref: command}``, see
    :func:`openloops.runbook_issue.read_stale_commands`). A failed read changes nothing.

    >>> got = with_stale_commands([{'id': 'a/b#1', 'manual_task': True}], owners=['a'],
    ...     read=lambda owners: {'a/b#1': 'ls'})
    >>> got[0]['newer_command']
    'ls'
    """
    out = [dict(c) for c in candidates]
    try:
        found = read(list(owners))
    except Exception:
        return out
    for record in out:
        if command := found.get(str(record.get("id", "")).lower()):
            if record.get("manual_task"):
                record[field] = command
    return out


def _check_verdicts() -> Sequence[str]:
    from openloops.checks import VERDICTS

    return tuple(VERDICTS)


def with_checks(
    candidates: Iterable[Mapping[str, Any]],
    *,
    owners: Sequence[str],
    read: Callable[[list[str]], Mapping[str, Mapping[str, Any]]],
) -> list[dict[str, Any]]:
    """*candidates* with ``checked_at`` and ``verdict`` set on each manual task that has a
    check (ADR-021: read from the person's own check comments by *read*, ``owners -> {ref:
    check}``). A read that fails leaves every candidate as it was: never a verdict from a
    failed read.

    >>> from datetime import datetime, timezone
    >>> at = datetime(2026, 12, 7, tzinfo=timezone.utc)
    >>> found = lambda owners: {'a/b#1': {'verdict': 'done', 'at': at}}
    >>> got = with_checks([{'id': 'a/b#1', 'manual_task': True}, {'id': 'a/b#2', 'manual_task': True}], owners=['a'], read=found)
    >>> got[0]['verdict'], got[1].get('verdict')
    ('done', None)
    """
    out = [dict(c) for c in candidates]
    try:
        found = read(list(owners))
    except Exception:  # a failed read adds nothing
        return out
    for record in out:
        latest = found.get(str(record.get("id", "")).lower())
        if latest and record.get("manual_task"):
            record["checked_at"] = latest["at"].isoformat()
            record["verdict"] = latest["verdict"]
    return out


def _run_line(task: Task) -> str | None:
    """The runbook line of an issue task with a command, else ``None`` (always derived).

    >>> Task.from_mapping({'url': 'https://github.com/a/b/issues/3', 'command': 'ls'}).run
    'cd ~ && ol runbook-issue a/b#3'
    >>> Task.from_mapping({'url': 'https://github.com/a/b/issues/3'}).run is None
    True
    """
    from openloops.obligations import not_runnable, runbook_line

    if task.kind != "issue" or not task.command or not _ISSUE_REF.fullmatch(task.id):
        return None
    # a line that refuses is not offered (#347): the body's reason, else the command's
    if (
        task.not_runnable
        or task.run_refused
        or not_runnable(f"```bash\n{task.command}\n```")
    ):
        return None
    return runbook_line(task.id)


def _str_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _in_or_none(value: Any, vocabulary: tuple[str, ...]) -> str | None:
    return value if isinstance(value, str) and value in vocabulary else None


def _clean_review(review: Any) -> dict[str, Any] | None:
    """Normalise a preference annotation; anything unusable becomes ``None``, never an error.

    >>> _clean_review({'disagreement_risk': 'high', 'junk': 1})
    {'verdict': None, 'disagreement_risk': 'high', 'reason': None, 'concerns': []}
    >>> _clean_review({'disagreement_risk': 'sure'}) is None
    True
    """
    if not isinstance(review, Mapping):
        return None
    concerns = []
    raw = review.get("concerns")
    for item in raw if isinstance(raw, (list, tuple)) else ():
        name = item.get("concern") if isinstance(item, Mapping) else None
        if isinstance(name, str) and name.strip():
            concerns.append(
                {
                    "concern": name,
                    "stance": _in_or_none(item.get("stance"), REVIEW_STANCES),
                    "severity": _in_or_none(item.get("severity"), REVIEW_SEVERITIES),
                    "reason": _str_or_none(item.get("reason")),
                }
            )
    cleaned = {
        "verdict": _in_or_none(review.get("verdict"), REVIEW_VERDICTS),
        "disagreement_risk": _in_or_none(review.get("disagreement_risk"), REVIEW_RISKS),
        "reason": _str_or_none(review.get("reason")),
        "concerns": concerns,
    }
    return cleaned if any(cleaned.values()) else None


_ISO = re.compile(
    r"\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2}(?:\.\d{3}|\.\d{6})?)?(?:Z|[+-]\d{2}:\d{2})?)?"
)


def _iso_or_none(value: Any) -> str | None:
    """*value* if it is a ``YYYY-MM-DD`` date or a full ISO datetime, else ``None``.

    The same on every Python version (compact and week forms are refused).

    >>> _iso_or_none('2026-12-09'), _iso_or_none('2026-12-09T09:00:00Z'), _iso_or_none('soon')
    ('2026-12-09', '2026-12-09T09:00:00Z', None)
    >>> _iso_or_none('20261209'), _iso_or_none('2026-02-30'), _iso_or_none(20261209)
    (None, None, None)
    """
    from datetime import datetime

    text = value.strip() if isinstance(value, str) else ""
    if not _ISO.fullmatch(text):
        return None
    try:
        datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return text


def _int_or_none(value: Any) -> int | None:
    """Minutes as an int: ``"5"`` and ``5.0`` are 5, anything unparseable is ``None``."""
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _id_of(url: str) -> str:
    """``owner/repo#N`` from an issue or PR URL; the URL itself when it is not one.

    >>> _id_of('https://github.com/acme/widget/pull/12')
    'acme/widget#12'
    """
    m = _GITHUB_ITEM.match(url or "")
    return f"{m[1]}#{m[2]}" if m else url


# --------------------------------------------------------------------------------
# Gathering: what is out there.
# --------------------------------------------------------------------------------

#: The search API's own per-query ceiling. A query that returns this many is saturated.
DFLT_GATHER_LIMIT = 1000
#: GitHub's search API allows 30 requests a minute; a sweep over several owners and kinds
#: issues more than that back to back. A query refused for it waits this long (a full
#: window plus a margin) and is tried again, up to ``DFLT_RATE_LIMIT_RETRIES`` times.
DFLT_RATE_LIMIT_BACKOFF = 65.0
DFLT_RATE_LIMIT_RETRIES = 2
#: The label an agent files a decision it made itself under (ADR-010).
AGENT_DECIDED_LABEL = "agent-decided"
#: Labels that mark an owner's question or decision (not a manual task), and the kind each
#: gives the card (``Task.need``). ``<!-- needs-human -->`` in a body is a question.
ASK_LABELS_BY_NEED = {
    "question": "question",
    "decision": "decision",
    "needs-decision": "decision",
    "do/decide": "decision",
}
ASK_LABELS = tuple(ASK_LABELS_BY_NEED)
NEEDS_HUMAN_MARKER = "<!-- needs-human -->"
#: Extra searches beyond the label, by name: (search terms, the field they match).
#: A ``label`` match is a label name rather than text: ``agent-decided`` issues are the
#: record of a decision an agent made and the owner can veto (ADR-010).
DFLT_SEARCHES = {
    "decide": ("Decide", "title"),
    # `label:a,b` in the query is an OR in GitHub search: one query for all the labels.
    "asks": ("label:" + ",".join(ASK_LABELS), "query"),
    # The marker is HTML-comment text, so the search is loose and `gather` checks it.
    "needs-human-marker": ('"needs-human"', "body"),
    "needs-user": ('"Needs the user"', "body"),
    AGENT_DECIDED_LABEL: (AGENT_DECIDED_LABEL, "label"),
}
#: Environment override for repositories to leave out: owner/name globs, comma- or
#: space-separated (``acme/secret-*``, ``other-org/*``).
EXCLUDE_ENV_VAR = "OPENLOOPS_EXCLUDE_REPOS"
#: How much of an item's body a candidate keeps: enough for the heuristic patterns.
DFLT_BODY_CHARS = 4000
#: How much shell text of one issue (its blocks and its Verify) is judged for a card. The
#: checks take quadratic time on some texts, and anyone can file an issue in a public repo.
MAX_JUDGED_CHARS = 4000

_ISSUE_FIELDS = (
    "number",
    "title",
    "url",
    "repository",
    "createdAt",
    "updatedAt",
    "labels",
    "body",
)


def _split(raw: str | None) -> tuple[str, ...]:
    return tuple(p for p in re.split(r"[,\s]+", raw or "") if p)


def _retrying(
    run: Callable[..., str],
    *,
    retries: int,
    backoff: float,
    sleep: Callable[[float], Any],
) -> Callable[..., str]:
    """``run`` that waits out the search rate limit and tries again, then gives up.

    Only :class:`GhRateLimited` is retried; any other failure is raised as it was. Once
    one query has spent its retries the limit is not clearing, so later queries fail
    at once instead of each waiting it out again: the envelope says ``listed: false``
    after one wait, not after an hour.
    """
    exhausted = False

    def run_with_retry(args: Sequence[str], *, timeout: float) -> str:
        nonlocal exhausted
        attempt = 0
        while True:
            try:
                return run(args, timeout=timeout)
            except GhRateLimited:
                if exhausted or attempt >= retries:
                    exhausted = True
                    raise
                attempt += 1
                print(
                    f"search rate limit: waiting {backoff:g}s ({attempt}/{retries})",
                    file=sys.stderr,
                )
                sleep(backoff)

    return run_with_retry


def excluded_repos(globs: Sequence[str] | None = None) -> tuple[str, ...]:
    """The owner/name globs the board leaves out, lower-cased: ``globs``, else
    ``OPENLOOPS_EXCLUDE_REPOS``.

    >>> excluded_repos(["Acme/*"])
    ('acme/*',)
    """
    raw = globs if globs is not None else _split(os.environ.get(EXCLUDE_ENV_VAR))
    return tuple(g.lower() for g in raw)


def gather(
    *,
    owners: Sequence[str] | None = None,
    exclude_owners: Sequence[str] = (),
    exclude_repos: Sequence[str] | None = None,
    label: str = DFLT_LABEL,
    searches: Sequence[str] = (),
    review_prs: bool = False,
    limit: int = DFLT_GATHER_LIMIT,
    timeout: float = DFLT_LIST_TIMEOUT,
    run_gh: Callable[..., str] | None = None,
    rate_limit_retries: int = DFLT_RATE_LIMIT_RETRIES,
    rate_limit_backoff: float = DFLT_RATE_LIMIT_BACKOFF,
    sleep: Callable[[float], Any] = time.sleep,
) -> dict[str, Any]:
    """Every open item that asks something of the human, across ``owners``, deduplicated.

    One query per owner and per kind: the ``label`` (``manual-task``), each named
    search in ``searches`` (keys of :data:`DFLT_SEARCHES`), and with ``review_prs`` the
    open PRs requesting your review. ``owners`` defaults to
    :func:`openloops.obligations.configured_owners`; ``exclude_repos`` (owner/name
    globs) defaults to ``OPENLOOPS_EXCLUDE_REPOS``. ``run_gh`` replaces the ``gh``
    runner (``run_gh(args, timeout=...) -> stdout``).

    The result is an envelope: ``listed`` is ``False`` with an ``error`` when any query
    failed, because a partial sweep presented as a whole one is the failure that
    matters. ``saturated`` names the queries that hit ``limit``.

    A query GitHub refuses for the search rate limit (30 a minute) waits
    ``rate_limit_backoff`` seconds and is retried up to ``rate_limit_retries`` times
    before it counts as failed, so a many-owner sweep completes in one call.

    >>> def fake(args, *, timeout):
    ...     return json.dumps([{'number': 1, 'title': 'Add a key',
    ...         'url': 'https://github.com/acme/w/issues/1',
    ...         'repository': {'nameWithOwner': 'acme/w'}, 'labels': [], 'body': ''}])
    >>> report = gather(owners=['acme'], run_gh=fake)
    >>> report['listed'], [c['id'] for c in report['candidates']]
    (True, ['acme/w#1'])
    """
    if rate_limit_retries < 0:
        raise ValueError("rate_limit_retries must be >= 0")
    run = _retrying(
        run_gh or _gh,
        retries=rate_limit_retries,
        backoff=rate_limit_backoff,
        sleep=sleep,
    )
    unknown = [name for name in searches if name not in DFLT_SEARCHES]
    if unknown:
        raise ValueError(f"unknown search {unknown}; known: {sorted(DFLT_SEARCHES)}")
    # GitHub names are case-insensitive, so every comparison here is too: an exclusion
    # that misses `Acme/w` because it was written `acme/*` leaks that repo onto a board.
    excluded = {o.lower() for o in exclude_owners}
    globs = excluded_repos(exclude_repos)
    try:
        resolved = tuple(owners) if owners else configured_owners(timeout=timeout)
    except GhUnavailable as exc:
        return _envelope([], owners=(), errors=[str(exc)], saturated=[], queries=[])
    unique: dict[str, str] = {}
    for owner in resolved:
        if owner.lower() not in excluded:
            unique.setdefault(owner.lower(), owner)
    resolved = tuple(unique.values())

    queries: list[tuple[str, str, list[str]]] = []
    for owner in resolved:
        base = [
            "--owner",
            owner,
            SKIP_ARCHIVED,
            "--state",
            "open",
            "--limit",
            str(limit),
        ]
        queries.append(
            (
                owner,
                f"label:{label}",
                [
                    "search",
                    "issues",
                    *base,
                    "--label",
                    label,
                    "--json",
                    ",".join(_ISSUE_FIELDS),
                ],
            )
        )
        for name in searches:
            terms, match = DFLT_SEARCHES[name]
            by = (
                ["--label", terms]
                if match == "label"
                else []
                if match == "query"
                else ["--match", match]
            )
            tail = [] if match == "label" else ["--", terms]
            queries.append(
                (
                    owner,
                    name,
                    [
                        "search",
                        "issues",
                        *base,
                        *by,
                        "--json",
                        ",".join(_ISSUE_FIELDS),
                        *tail,
                    ],
                )
            )
        if review_prs:
            queries.append(
                (
                    owner,
                    "review-requested",
                    [
                        "search",
                        "prs",
                        *base,
                        "--review-requested",
                        "@me",
                        "--json",
                        ",".join(_ISSUE_FIELDS),
                    ],
                )
            )

    seen: dict[str, dict[str, Any]] = {}
    errors, saturated = [], []
    for owner, name, args in queries:
        try:
            rows = json.loads(run(args, timeout=timeout) or "[]")
        except (GhUnavailable, ValueError) as exc:
            errors.append(f"{owner} {name}: {exc}")
            continue
        if not isinstance(rows, list):
            errors.append(f"{owner} {name}: gh returned something other than a list")
            continue
        if len(rows) >= limit:
            saturated.append(f"{owner} {name}")
        for row in rows:
            candidate = _candidate(row, src=name)
            if not candidate["url"] or candidate["url"] in seen:
                continue
            if candidate["kind"] == "issue" and is_iceboxed(row.get("labels") or ()):
                continue  # put off on purpose (ADR-027); a PR is never iceboxed
            if name == "needs-human-marker" and not candidate["needs_human_marker"]:
                continue
            repo = candidate["repo"].lower()
            if repo.split("/")[0] in excluded or any(
                fnmatch.fnmatchcase(repo, g) for g in globs
            ):
                continue
            if candidate["kind"] == "issue":  # only for what is kept: it takes time
                candidate["facts"] = body_facts(row.get("body") or "", candidate["id"])
            seen[candidate["url"]] = candidate
    _tag_visibility(seen.values(), run, timeout=timeout)
    return _envelope(
        list(seen.values()),
        owners=resolved,
        errors=errors,
        saturated=saturated,
        queries=[f"{o} {n}" for o, n, _ in queries],
    )


def _tag_visibility(
    candidates: Iterable[dict[str, Any]],
    run: Callable[..., str],
    *,
    timeout: float,
) -> None:
    """Set each candidate's ``visibility`` to ``public``, ``private``, ``internal`` or None.

    One ``gh repo list OWNER`` per owner (not per repo, and not a search: the search rate
    limit is the scarce one). A repository the list does not show, or an owner whose list
    could not be read, stays None: *unknown*, never public, so a consumer's default-deny
    holds.

    >>> rows = [{'repo': 'acme/w', 'visibility': None}, {'repo': 'acme/x', 'visibility': None}]
    >>> ask = lambda args, timeout: '[{"nameWithOwner": "acme/w", "visibility": "PUBLIC"}]'
    >>> _tag_visibility(rows, ask, timeout=1); [r['visibility'] for r in rows]
    ['public', None]
    """
    by_owner: dict[str, list[dict[str, Any]]] = {}
    for candidate in candidates:
        by_owner.setdefault(candidate["repo"].split("/")[0].lower(), []).append(
            candidate
        )
    for owner, group in by_owner.items():
        try:
            listing = json.loads(
                run(
                    [
                        "repo",
                        "list",
                        owner,
                        "--limit",
                        str(DFLT_REPO_LIST_LIMIT),
                        "--json",
                        "nameWithOwner,visibility",
                    ],
                    timeout=timeout,
                )
                or "[]"
            )
        except (GhUnavailable, ValueError):
            continue
        if not isinstance(listing, list):
            continue
        known = {
            str(r["nameWithOwner"]).lower(): str(r["visibility"]).lower()
            for r in listing
            if isinstance(r, Mapping) and r.get("nameWithOwner") and r.get("visibility")
        }
        for candidate in group:
            found = known.get(candidate["repo"].lower())
            candidate["visibility"] = found if found in _VISIBILITIES else None


#: The values a candidate's ``visibility`` may take besides None (unknown).
_VISIBILITIES = ("public", "private", "internal")
#: How many repositories ``gh repo list OWNER`` is asked for: more than any owner here has.
DFLT_REPO_LIST_LIMIT = 1000


def _candidate(row: Mapping[str, Any], *, src: str) -> dict[str, Any]:
    """One search row, flattened to what classification needs."""
    repository = row.get("repository") or {}
    repo = (
        repository.get("nameWithOwner", "")
        if isinstance(repository, Mapping)
        else str(repository)
    )
    url = row.get("url") or ""
    labels = [
        lab.get("name", "") if isinstance(lab, Mapping) else str(lab)
        for lab in row.get("labels") or []
    ]
    whole = row.get("body") or ""
    found = {
        "id": _id_of(url),
        "url": url,
        "kind": "pr" if "/pull/" in url else "issue",
        "repo": repo,
        "number": row.get("number"),
        "title": row.get("title") or "",
        "body": whole[:DFLT_BODY_CHARS],
        # read from the whole body: it is the last line, which a long body loses
        "needs_human_marker": NEEDS_HUMAN_MARKER in whole,
        "labels": labels,
        "src": src,
        "created": (row.get("createdAt") or "")[:10] or None,
        "updated": (row.get("updatedAt") or "")[:10] or None,
        "visibility": None,
    }
    return found


def _envelope(candidates, *, owners, errors, saturated, queries) -> dict[str, Any]:
    by_src: dict[str, int] = {}
    for c in candidates:
        by_src[c["src"]] = by_src.get(c["src"], 0) + 1
    return {
        "listed": not errors,
        "error": "; ".join(errors) or None,
        "owners": list(owners),
        "queries": queries,
        "saturated": saturated,
        "counts": {"total": len(candidates), **by_src},
        "candidates": candidates,
    }


# --------------------------------------------------------------------------------
# Deep links: the exact page where the action happens.
# --------------------------------------------------------------------------------


def npm_access_url(package: str) -> str:
    """npm package settings: trusted publisher, publishing access, 2FA requirement.

    >>> npm_access_url('@acme/widget')
    'https://www.npmjs.com/package/@acme/widget/access'
    """
    return f"https://www.npmjs.com/package/{package}/access"


def pypi_publishing_url(project: str | None = None) -> str:
    """PyPI trusted publishers: a project's page, or the pending-publisher page.

    >>> pypi_publishing_url()
    'https://pypi.org/manage/account/publishing/'
    """
    if project:
        return f"https://pypi.org/manage/project/{project}/settings/publishing/"
    return "https://pypi.org/manage/account/publishing/"


#: GitHub repository settings pages, by what the ask mentions.
GITHUB_SETTINGS = {
    "secrets": ("secrets/actions", "GitHub: Actions secrets"),
    "variables": ("variables/actions", "GitHub: Actions variables"),
    "environments": ("environments", "GitHub: environments"),
    "pages": ("pages", "GitHub: Pages settings"),
    "actions": ("actions", "GitHub: Actions settings"),
    "keys": ("keys", "GitHub: deploy keys"),
}


def github_settings_url(repo: str, section: str) -> str:
    """A repository settings page (a key of :data:`GITHUB_SETTINGS`).

    >>> github_settings_url('acme/widget', 'pages')
    'https://github.com/acme/widget/settings/pages'
    """
    return f"https://github.com/{repo}/settings/{GITHUB_SETTINGS[section][0]}"


# --------------------------------------------------------------------------------
# Classifying: the deterministic default.
# --------------------------------------------------------------------------------


class Rule(NamedTuple):
    """A heuristic: when ``regex`` matches title + body, the item is this pattern."""

    pattern: str
    tier: str
    minutes: int
    regex: str


#: Checked in order, first match wins: the specific chores before the general words.
DFLT_RULES = (
    Rule(
        "mac-only",
        "mac-only",
        10,
        r"\b(macos|mac app|keychain|xcode|launchd|on the mac)\b",
    ),
    Rule(
        "npm-first-publish",
        "session",
        10,
        r"npm.*(first publish|not (yet )?on npm|does not exist)|first publish.*npm",
    ),
    Rule(
        "npm-trusted-publisher",
        "browser",
        3,
        r"npm.*trusted publish|trusted publish.*npm",
    ),
    Rule("npm-scope", "browser", 3, r"npm (org|scope)|claim .*scope"),
    Rule(
        "pypi-trusted-publisher",
        "browser",
        3,
        r"pypi.*(trusted|pending) publish|(trusted|pending) publish.*pypi",
    ),
    Rule(
        "pypi-release", "session", 5, r"pypi.*(release|upload)|(release|upload).*pypi"
    ),
    # `\A` anchors to the start of the title: a title phrased as a question or a call to
    # decide is a decision whatever chore words its body goes on to mention.
    Rule(
        "decision",
        "tap",
        2,
        r"\A\s*(decision|decide|confirm|should|reopen|choose|pick)\b|\A[^\n]*\?|\A[^\n]*\bdecide\b",
    ),
    Rule(
        "github-settings",
        "browser",
        3,
        r"\b(secret|deploy key|github pages|environment|actions settings|repo(sitory)? settings)\b",
    ),
    Rule(
        "api-key",
        "browser",
        5,
        r"\b(api key|api token|access token|create (an )?account|sign up)\b",
    ),
    Rule(
        "purchase",
        "browser",
        5,
        r"\b(purchase|buy|paid plan|subscription|invoice|billing)\b",
    ),
    Rule(
        "record",
        "physical",
        15,
        r"\brecord (yourself|a|an|audio|video|your)\b|\bvoice sample\b",
    ),
    Rule(
        "device-test",
        "physical",
        10,
        r"\b(on (a|your) (phone|device)|test on (ios|android|a device))\b",
    ),
    Rule("listen-look", "physical", 10, r"\b(listen to|look at|judge|eyeball)\b"),
    Rule("live-check", "session", 5, r"\blive (check|test|run)\b|\breal (api )?key\b"),
    Rule(
        "server-chore",
        "session",
        5,
        r"\b(deploy|install|ssh|sudo|server|cron|systemd)\b",
    ),
    Rule(
        "decision",
        "tap",
        2,
        r"\b(go-ahead|which option|options?:|recommend(ation|ed)?:?\*\*)",
    ),
)
#: When no rule matches: a manual task does ask something, so it is not "nothing".
DFLT_FALLBACK = Rule("other", "browser", 5, "")

_NPM_PACKAGE = re.compile(r"npmjs\.com/package/(@[\w.-]+/[\w.-]+|[\w.-]+)")
_PYPI_PROJECT = re.compile(r"pypi\.org/(?:project|manage/project)/([\w.-]+)")
_RECOMMEND = re.compile(r"\*\*Recommend(?:ation|ed)?:?\*\*:?\s*(.+)", re.IGNORECASE)
#: What an ``agent-decided`` body says a Veto would undo, and by when (ADR-010). One line
#: each (``[ \t]``, never across a newline); the Veto-by value stops at its first sentence.
_AGENT_DECIDED_REVERSE = re.compile(r"^\*\*Reverse:\*\*[ \t]*(\S.*)$", re.MULTILINE)
_AGENT_DECIDED_VETO_BY = re.compile(r"^\*\*Veto by:\*\*[ \t]*([^.\n]+)", re.MULTILINE)


def _agent_decided_note(body: str, *, whole: bool = False) -> str:
    """The card line that tells the owner what a Veto would undo, so they never veto blind.
    ``whole``: *body* is all of it, whatever its length.

    >>> _agent_decided_note("**Reverse:** `git revert abc1234`\\n**Veto by:** 2026-11-08. To veto")
    'Reverse: `git revert abc1234` · Veto by: 2026-11-08'
    >>> _agent_decided_note("**Reverse:**\\n**Veto by:** 2026-11-08.")
    'No Reverse line in the issue: a Veto reverts nothing · Veto by: 2026-11-08'
    """
    reverse = _AGENT_DECIDED_REVERSE.search(body)
    veto_by = _AGENT_DECIDED_VETO_BY.search(body)
    if reverse:
        head = f"Reverse: {reverse[1].strip()}"
    elif (
        not whole and len(body) >= DFLT_BODY_CHARS
    ):  # cut before the line: unknown, not absent
        head = "Reverse line not seen (long issue): open it before vetoing"
    else:
        head = "No Reverse line in the issue: a Veto reverts nothing"
    return head + (f" · Veto by: {veto_by[1].strip()}" if veto_by else "")


_BOT_PR = re.compile(
    r"^(build\(deps|chore\(deps|bump )|\[bot\]|dependabot|renovate", re.IGNORECASE
)


def _first_command(body: str) -> str | None:
    from openloops.obligations import command_blocks

    blocks = command_blocks(body)
    return blocks[0] if blocks else None


#: A run of backticks or tildes no fence needs: the readers of fences and code spans are
#: quadratic on it.
_FENCE_RUN = re.compile(r"`{40,}|~{40,}")


def body_facts(body: str, ref: str, *, whole: bool = True) -> dict[str, Any]:
    """What a card shows that is read from an issue's body alone: its command, whether that
    can run, the task's own fields and labels, the recommendation, an agent's Reverse line.

    :func:`gather` reads them once, from the whole body, and carries them beside the part
    it keeps (``DFLT_BODY_CHARS``): a manual task has its Verify and Run lines at its end.
    ``whole``: *body* is not cut. Commands longer than :data:`MAX_JUDGED_CHARS` together
    are not judged: the card says so, and offers no run line.

    >>> text = "```bash\\nmake\\n```\\n**Verify:** `test -f x`\\n**Confidence:** high"
    >>> facts = body_facts(text, "o/r#1")
    >>> facts["command"], facts["confidence"], facts["run_line_missing"]
    ('make', 'high', True)
    """
    from openloops.obligations import command_blocks, has_run_line, parse_verify

    body = _FENCE_RUN.sub(lambda run: run[0][:40], body)
    record = parse_task_body(body)
    recommended = _RECOMMEND.search(body)
    blocks = command_blocks(body)
    judged = sum(map(len, blocks)) + len(parse_verify(body)[1] or "")
    judged = max(judged, len(record.command or ""))
    long = judged > MAX_JUDGED_CHARS
    if long:
        record = replace(record, command="")
    too_long = f"its commands are too long to check here ({judged} characters)"
    return {
        "command": (_first_command(body) or "")[:MAX_COMMAND_CHARS] or None,
        "confidence": record.confidence,
        "impact": record.impact,
        "task_labels": list(labels_of(record)),
        "run_line_missing": not long and _run_line_missing(body, ref),
        "not_runnable": (too_long if has_run_line(body) else "")
        if long
        else _not_runnable(body),
        "run_refused": long or _run_refused(body),
        "recommendation": recommended[1].strip() if recommended else None,
        "decided_note": _agent_decided_note(body, whole=whole),
    }


def heuristic_classify(
    candidate: Mapping[str, Any],
    *,
    rules: Sequence[Rule] = DFLT_RULES,
    machines: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """A task record from a gathered candidate, by patterns alone. No model, no network.

    ``rules`` are tried in order against the title and body; ``machines`` maps an owner
    to the machine its session-tier prompts name. Status is always ``open``: whether an
    ask was already done is a judgement only a reader of the thread can make (the
    classifier brief's job).

    >>> pr = {'url': 'https://github.com/acme/w/pull/3', 'repo': 'acme/w',
    ...       'title': 'Bump lodash from 4.17.20 to 4.17.21', 'body': ''}
    >>> heuristic_classify(pr)['pattern'], heuristic_classify(pr)['links'][0]['url']
    ('merge-bot-pr', 'https://github.com/acme/w/pull/3/files')
    """
    url = candidate.get("url") or ""
    repo = candidate.get("repo") or ""
    org, _, name = repo.partition("/")
    title = candidate.get("title") or ""
    body = candidate.get("body") or ""
    kind = "pr" if "/pull/" in url else "issue"
    facts: Mapping[str, Any] = {}
    if kind == "issue":
        facts = candidate.get("facts") or body_facts(
            body, candidate.get("id") or _id_of(url), whole=False
        )
    text = f"{title}\n{body}"

    # By label, not by which query found it first: deduplication keeps the first query
    # that returned an issue, and the `decide` title search can return it too.
    agent_decided = AGENT_DECIDED_LABEL in (
        str(lab).lower() for lab in candidate.get("labels") or ()
    )
    if agent_decided:
        rule = Rule("decision", "tap", 1, "")  # keep or veto: one tap
    elif kind == "pr":
        rule = (
            Rule("merge-bot-pr", "tap", 2, "")
            if _BOT_PR.search(title)
            else Rule("review-pr", "tap", 5, "")
        )
    else:
        rule = next(
            (
                r
                for r in rules
                if re.search(r.regex, text, re.IGNORECASE | re.MULTILINE)
            ),
            DFLT_FALLBACK,
        )

    npm = _NPM_PACKAGE.search(text)
    pypi = _PYPI_PROJECT.search(text)
    links: list[dict[str, str]] = []
    if rule.pattern.startswith("npm-") and npm:
        links.append(
            {"label": f"npm: {npm[1]} settings", "url": npm_access_url(npm[1])}
        )
    elif rule.pattern == "pypi-trusted-publisher":
        links.append(
            {
                "label": "PyPI: trusted publishers",
                "url": pypi_publishing_url(pypi[1] if pypi else None),
            }
        )
    elif rule.pattern == "github-settings" and repo:
        section = next(
            (
                s
                for s, words in _SETTINGS_WORDS
                if re.search(words, text, re.IGNORECASE)
            ),
            "secrets",
        )
        links.append(
            {
                "label": GITHUB_SETTINGS[section][1],
                "url": github_settings_url(repo, section),
            }
        )
    elif kind == "pr":
        links.append({"label": "PR: files changed", "url": url.rstrip("/") + "/files"})
    links.append({"label": "PR" if kind == "pr" else "Issue", "url": url})

    decision, note = None, None
    if agent_decided:
        # An agent already chose (ADR-010): the owner's only question is keep or veto.
        decision = {
            "question": "Keep the decision the agent made?",
            "options": ["Keep", "Veto"],
            "recommendation": "Keep",
        }
        # What a Veto would undo, on the card itself: the owner never vetoes blind.
        note = facts.get("decided_note") or _agent_decided_note(body)
    elif rule.pattern == "decision":
        decision = {
            "question": title,
            "options": [],
            "recommendation": facts.get("recommendation"),
        }

    session = rule.tier == "session"
    return Task.from_mapping(
        {
            "id": candidate.get("id") or _id_of(url),
            "url": url or None,
            "kind": kind,
            "org": org or None,
            "repo": name or None,
            "title": title,
            "ask": title if len(title) <= 120 else title[:117] + "...",
            "tier": rule.tier,
            "minutes": rule.minutes,
            "links": links,
            "decision": decision,
            "note": note,
            "prompt": f"Do what {url} asks, run its Verify line if it has one, and comment the result on it."
            if session
            else None,
            "machine": (machines or {}).get(org) if session else None,
            "pattern": rule.pattern,
            "pattern_key": (
                npm[1]
                if npm and rule.pattern.startswith("npm-")
                else pypi[1]
                if pypi and rule.pattern.startswith("pypi-")
                else name or None
            ),
            "status": "open",
            "source": candidate.get("src"),
            "created": candidate.get("created"),
            "command": facts.get("command"),
            "manual_task": "manual-task"
            in (str(lab).lower() for lab in candidate.get("labels") or ()),
            "confidence": facts.get("confidence", ""),
            "impact": facts.get("impact", ""),
            "task_labels": list(facts.get("task_labels", ())),
            "run_line_missing": facts.get("run_line_missing", False),
            "not_runnable": facts.get("not_runnable", ""),
            "run_refused": facts.get("run_refused", False),
            "need": _need_of(
                candidate.get("labels") or (),
                body,
                marked=bool(candidate.get("needs_human_marker")),
            )
            if kind == "issue"
            else "",
        }
    ).as_dict()


def _need_of(labels: Iterable[Any], body: str, *, marked: bool = False) -> str:
    """``decision`` or ``question`` from the labels (decision wins) or the marker, else ``""``.

    The marker counts only on an issue without the ``manual-task`` label: on a manual task it
    marks the filing skill, not a question, and the task is already a manual task.
    ``marked``: the whole body has it, though *body* may be cut before it.

    >>> _need_of(['Question'], ''), _need_of(['question', 'needs-decision'], '')
    ('question', 'decision')
    >>> _need_of([], 'x ' + NEEDS_HUMAN_MARKER), _need_of(['bug'], '')
    ('question', '')
    >>> _need_of(['manual-task'], 'x ' + NEEDS_HUMAN_MARKER)
    ''
    """
    names = {str(lab).lower() for lab in labels}
    found = {ASK_LABELS_BY_NEED.get(name) for name in names}
    if "decision" in found:
        return "decision"
    marker = marked or NEEDS_HUMAN_MARKER in (body or "")
    if "question" in found or (marker and "manual-task" not in names):
        return "question"
    return ""


def _not_runnable(body: str) -> str:
    """Why the body's Run it line would refuse; ``""`` without a line (a raw block
    handed over by hand has nothing to fix)."""
    from openloops.obligations import has_run_line, not_runnable

    return "; ".join(not_runnable(body)) if has_run_line(body) else ""


def _run_refused(body: str) -> bool:
    """Whether ``ol runbook-issue`` would refuse any of the body's commands (every block
    and the Verify, not only the first), Run it line or not (#351)."""
    from openloops.obligations import not_runnable

    return bool(not_runnable(body))


def _run_line_missing(body: str, ref: str | None) -> bool:
    from openloops.obligations import run_line_missing

    return bool(ref) and run_line_missing(body, ref)


_SETTINGS_WORDS = (
    ("keys", r"deploy key"),
    ("pages", r"github pages|\bpages\b"),
    ("environments", r"environment"),
    ("variables", r"\bvariable"),
    ("secrets", r"secret"),
    ("actions", r"actions settings"),
)


def classify(
    candidates: Iterable[Mapping[str, Any]],
    *,
    classifier: Callable[[Mapping[str, Any]], Mapping[str, Any]] = heuristic_classify,
) -> list[dict[str, Any]]:
    """One normalised record per candidate, through ``classifier``.

    >>> classify([{'url': 'https://github.com/a/b/issues/1', 'title': 'Decide the name'}])[0]['tier']
    'tap'
    """
    return [Task.from_mapping(classifier(c)).as_dict() for c in candidates]


# --------------------------------------------------------------------------------
# Merging record sources.
# --------------------------------------------------------------------------------


_BODY_FIELDS = (
    "run_line_missing",
    "not_runnable",
    "run_refused",
    "manual_task",
    "need",
    "confidence",
    "impact",
    "task_labels",
    "checked_at",
    "verdict",
    "newer_command",
    "newer_verify",
)
_BODY_DEFAULTS: dict[str, Any] = {
    "run_line_missing": False,
    "not_runnable": "",
    "run_refused": False,
    "manual_task": False,
    "need": "",
    "confidence": "",
    "impact": "",
    "task_labels": [],
    "checked_at": None,
    "verdict": None,
    "newer_command": None,
    "newer_verify": None,
}


def merge_records(
    *sources: Iterable[Mapping[str, Any]], briefs: Collection[int] = ()
) -> list[dict[str, Any]]:
    """Records from several sources, one per item, later sources winning.

    Keyed by ``id`` (derived from the URL for a GitHub item, so the two sources agree);
    a record with no id and no URL is dropped. A later record replaces the
    earlier one whole, except that an empty ``url`` or ``created`` is filled from it:
    the classifier brief reads threads, the gatherer knows dates; a ``command`` is kept
    when the later record has no ``command`` key. A ``review`` is kept
    when the later record has no ``review`` key and the same ``decision``; a later
    record with the key (even ``null``) replaces it, and a changed decision drops it.

    ``briefs`` are the positions (in ``sources``) of classifier-brief sources. What the
    labels and body say (``manual_task``, ``need``, ``confidence``... :data:`_BODY_FIELDS`) is
    read only by the gatherer, so a brief never sets it: the earlier reading stays (defaults when
    there is none), whereas any other source's newer reading wins, as for every field.

    >>> heuristic = [{'id': 'a/b#1', 'url': 'u1', 'tier': 'browser', 'created': '2026-01-02'}]
    >>> enriched = [{'id': 'a/b#1', 'url': 'u1', 'tier': 'tap', 'ask': 'Say yes'}]
    >>> [(r['tier'], r['ask'], r['created']) for r in merge_records(heuristic, enriched)]
    [('tap', 'Say yes', '2026-01-02')]
    >>> kept = [{'id': 'a/b#1', 'url': 'u1', 'review': {'disagreement_risk': 'low'}}]
    >>> merge_records(kept, enriched)[0]['review']['disagreement_risk']
    'low'
    >>> newer = [{'id': 'a/b#1', 'url': 'u1', 'review': {'disagreement_risk': 'high'}}]
    >>> merge_records(kept, newer)[0]['review']['disagreement_risk']
    'high'
    """
    merged: dict[str, dict[str, Any]] = {}
    for position, source in enumerate(sources):
        for record in source:
            task = Task.from_mapping(record).as_dict()
            key = task["id"]
            if not key:
                continue
            earlier = merged.get(key)
            for name in ("url", "created"):
                if earlier and not task[name]:
                    task[name] = earlier[name]
            # The command comes from the issue body, which the gatherer read: a brief
            # that says nothing about it (no key) keeps it.
            if earlier and "command" not in record:
                task["command"] = earlier["command"]
                task["run"] = earlier["run"]
            # Dependency edges are read by the refresh, not by a brief: same rule.
            if earlier and "blocked_by" not in record:
                task["blocked_by"] = earlier["blocked_by"]
            for name in ("due", "remind_at"):
                if earlier and name not in record:
                    task[name] = earlier.get(name)
            # What the body says about the task comes from the body, which only the
            # gatherer read: a brief never sets it (the bulk-accept guard rests on it), and
            # a record silent about it keeps the earlier reading.
            for name in _BODY_FIELDS:
                if position in briefs:
                    task[name] = earlier[name] if earlier else _BODY_DEFAULTS[name]
                elif earlier and name not in record:
                    task[name] = earlier[name]
            # the run line follows from the fields just settled (#351)
            task["run"] = Task.from_mapping(task).run
            # A review survives a reclassification only if the later record is silent
            # about it (no key at all; an explicit null clears) and the decision it
            # annotated is unchanged.
            if (
                earlier
                and "review" not in record
                and task["decision"] == earlier["decision"]
            ):
                task["review"] = earlier["review"]
            merged[key] = task
    return list(merged.values())


def apply_reviews(
    records: Iterable[Mapping[str, Any]], reviews: Iterable[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Set only ``review`` on records, from ``{id, review}`` overlays; nothing else changes.

    Overlays match by ``id`` or by GitHub URL (ids derived as :class:`Task` does); an
    overlay for an id no record has is ignored. The review is normalised.

    >>> recs = [{'id': 'a/b#1', 'tier': 'tap'}]
    >>> out = apply_reviews(recs, [{'url': 'https://github.com/a/b/issues/1',
    ...                             'review': {'disagreement_risk': 'low'}},
    ...                            {'id': 'x/y#9', 'review': {'disagreement_risk': 'high'}}])
    >>> [(r['tier'], r['review']['disagreement_risk']) for r in out]
    [('tap', 'low')]
    """
    by_id: dict[str, dict[str, Any] | None] = {}
    for overlay in reviews:
        url = overlay.get("url") or ""
        key = _id_of(url) if _GITHUB_ITEM.match(url) else overlay.get("id") or url
        if key:
            by_id[key] = _clean_review(overlay.get("review"))
    out = []
    for record in records:
        record = dict(record)
        url = record.get("url") or ""
        key = _id_of(url) if _GITHUB_ITEM.match(url) else record.get("id") or url
        if key in by_id:
            record["review"] = by_id[key]
        out.append(record)
    return out


def load_records(paths: Iterable[str | Path]) -> list[dict[str, Any]]:
    """The records in JSON files (each a list, or an envelope with ``candidates``).

    Globs are expanded, in sorted order, so ``out_*.json`` reads a batch directory. A
    glob that matches nothing raises: the batches a subagent failed to write must not
    quietly turn into a board built from the heuristic alone.
    """
    found: list[dict[str, Any]] = []
    for raw in paths:
        raw = str(raw)
        matched = sorted(glob.glob(raw)) if glob.has_magic(raw) else [raw]
        if not matched:
            raise FileNotFoundError(f"no file matches {raw!r}")
        for path in matched:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            if isinstance(data, Mapping):
                data = data.get("candidates") or data.get("records") or []
            found.extend(data)
    return found
