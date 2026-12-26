"""What you still owe your agents — re-checked against the world before it is shown.

When an agent gets blocked on something only you can do — a secret it cannot write, a
permission it does not have, a decision that is yours — it files a `manual-task` issue
in the affected repo and says so in its closing message. The closing message dies with
the session. The issue does not, and one query lists every one of them across a fleet.

That query has one failure mode, and it is the one that matters: **obligations get
discharged out of band.** Someone adds a deploy key in a web UI, pays an invoice,
answers in chat. None of that emits an event anyone is listening to, so the issue sits
open for months describing something that was done in five minutes. A stale increment
annoys; a phantom row destroys the count, and the count is the product.

So each obligation carries its own answer, in its body, as a shell command whose **exit
status is the question**::

    **Verify:** `gh secret list --repo OWNER/REPO --json name -q '.[].name' | grep -qx NAME`

:func:`owed` lists the open ones, runs each predicate, and reports **three** states —
never two:

===============  ==============================================================
``open``         no predicate at all, or the predicate ran and returned non-zero
``discharged``   the predicate ran and returned ``0``: the ask is done, the issue
                 is merely still open
``unknown``      the predicate could *not* be run, or errored in a way that is not
                 an answer. Displayed as ``?``
===============  ==============================================================

``?`` is not a rounding error, it is the whole point. A surface that says "nothing
owed" because it failed to check is worse than no surface at all, so nothing here is
ever allowed to collapse ``unknown`` into ``open`` or into ``discharged``.

**Nothing here mutates anything.** A passing predicate is evidence, not authority: it
never closes, reopens or relabels an issue, and it never will — the standing rule is
that a human obligation is not closed on a model's judgement. You are shown the
command, its exit status and what it printed, and you decide.

Trust boundary — stated here because it should be read, not discovered
---------------------------------------------------------------------

Evaluating a predicate means **executing text that came from a GitHub issue body**.
That is a real capability and it is bounded here in six ways, each of them visible:

1. **Only owners you named.** A predicate is run only when the issue's repository owner
   is in ``trusted_owners=``, which defaults to the same ``owners=`` the search was
   scoped to. A row outside that set reads ``?`` — never ``open``, because nothing
   checked it, and never ``discharged``, because nothing ran.
2. **The command is always shown next to its verdict.** Every row carries the predicate
   verbatim, so nothing executes invisibly and you can disagree with the answer.
3. **An explicit way not to execute at all.** ``owed(verify=False)`` (``ol owed
   --no-verify``) lists without running anything; every row that has a predicate then
   reads ``?``, because that is the truth about it.
4. **Every evaluation is time-bounded**, by ``predicate_timeout=``. A timeout is
   ``unknown``, never an answer. On POSIX the predicate runs in its own process group
   and the timeout kills the group, so anything it started dies with it. On Windows only
   the shell itself is killed — a predicate that backgrounds work can outlive its
   timeout there, which is a platform limit worth knowing rather than a promise broken
   quietly.
5. **A predicate that looks like a write is not run.** ``gh workflow run``, a ``curl``
   with a write method, ``git push`` and the like read ``?`` with ``unverified: predicate not
   read-only`` (:mod:`openloops.predicate_safety`; ``write_guard=`` is the seam). Asking
   what is owed must not start a deploy.
6. **The whole thing is one keyword argument away from being someone else's code.**
   ``run_predicate=`` replaces the evaluator; ``issues_source=`` replaces the reader.

One honest limit: predicates are POSIX shell. On a shell that cannot parse one, the
command exits non-zero and the row reads ``open``. That is the safe direction to be
wrong in — a stale increment annoys, a wrong decrement destroys the count — and it is
why the exit status and the command text are always on screen.

**Kill criterion** (this module ships on an argument, so it names in advance what would
retire it): if, ninety days after this ships, ``counts['with_predicate']`` is below half
of ``counts['total']`` on a normal run, or nobody has run ``ol owed`` in a fortnight,
delete it. Its entire reason to exist over a one-line ``gh search issues`` alias is the
predicate; with no predicates to run it is a slower alias that draws a table. Removal is
one command — delete this module and ``tests/test_obligations.py``, and drop ``owed``
from ``openloops.tools._dispatch_funcs`` and ``openloops.__main__._commands``. Nothing
imports it, nothing persists, and no other module changes.

**What this is not.** It is a *reader*. There is no store, no schema, no history, no
event log, no cross-repo linking, no session model and no local copy of anything: the
`manual-task` label **is** the record, and a second writable home for the same record
type is the drift this deliberately does not build. State lives in first-class GitHub
fields that a plain ``gh`` command can query, so deleting this module loses no data.

    >>> from datetime import datetime, timezone
    >>> issues = [
    ...     {'number': 7, 'title': 'Add a deploy key so CI can clone',
    ...      'url': 'https://github.com/acme/widget/issues/7',
    ...      'createdAt': '2026-08-01T00:00:00Z',
    ...      'repository': {'nameWithOwner': 'acme/widget'},
    ...      'body': '**Verify:** `[ "$(gh api repos/acme/widget/keys --jq length)" -gt 0 ]`'},
    ...     {'number': 8, 'title': 'Decide whether to publish this at all',
    ...      'url': 'https://github.com/acme/widget/issues/8',
    ...      'createdAt': '2026-08-10T00:00:00Z',
    ...      'repository': {'nameWithOwner': 'acme/widget'},
    ...      'body': '**Verify:** none possible - a judgement call.'},
    ... ]
    >>> report = owed(
    ...     issues_source=issues,               # a list of dicts: no gh, no network
    ...     run_predicate=lambda command: 0,    # canned: the ask turns out to be done
    ...     trusted_owners=('acme',),
    ...     now=datetime(2026, 8, 20, tzinfo=timezone.utc),
    ... )
    >>> report['counts']['discharged'], report['counts']['open']
    (1, 1)
    >>> for row in report['rows']:
    ...     print(row['state'], row['age_days'], f"{row['repo']}#{row['number']}")
    open 10 acme/widget#8
    discharged 19 acme/widget#7

The discharged row is reported, not closed:

    >>> report['rows'][1]['predicate']
    '[ "$(gh api repos/acme/widget/keys --jq length)" -gt 0 ]'

An owner you did not name is never executed, and never silently believed:

    >>> quiet = owed(issues_source=issues, run_predicate=lambda command: 0,
    ...              trusted_owners=(), now=datetime(2026, 8, 20, tzinfo=timezone.utc))
    >>> [(row['number'], row['state']) for row in quiet['rows']]
    [(8, 'open'), (7, 'unknown')]
    >>> next(r['evidence'] for r in quiet['rows'] if r['number'] == 7)
    "not evaluated: owner 'acme' is not in trusted_owners"
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from typing import Any

from openloops.browser_text import Fence, fence_mask, fenced_blocks, folded_mask
from openloops.base import OPEN
from openloops.predicate_safety import write_effect
from openloops.vacuous import CANNOT_FAIL, cannot_fail

__all__ = [
    "set_aside_snoozed",
    "DISCHARGED",
    "OBLIGATION_FIELDS",
    "OBLIGATION_STATES",
    "UNKNOWN",
    "GhRateLimited",
    "GhUnavailable",
    "Obligation",
    "PredicateOutcome",
    "configured_owners",
    "gh_issues",
    "not_runnable",
    "owed",
    "parse_session",
    "parse_verify",
    "shell_predicate",
]

#: The predicate ran and returned 0. The ask is done; the issue is just still open.
DISCHARGED = "discharged"
#: Nothing could be checked. Rendered ``?``. Never collapsed into either other state.
UNKNOWN = "unknown"
#: The three states, in the order a reader cares about them. ``open`` is
#: :data:`openloops.base.OPEN`: a loop that is still open is the same idea either way.
OBLIGATION_STATES = (OPEN, DISCHARGED, UNKNOWN)

#: The fleet-wide label whose meaning is "an agent cannot proceed without the human".
#: The label *is* the record — there is no second copy of it anywhere in openloops.
DFLT_LABEL = "manual-task"
#: GitHub's own ceiling on one search query's results (`gh search --limit` accepts 1-1000).
SEARCH_CEILING = 1000
#: How many rows to report. The default is GitHub's ceiling, so in practice nothing is
#: cut: a smaller value is a deliberate cap. One more than this is requested, so that a
#: result set which saturates its own cap is *reported* rather than silently truncated.
DFLT_LIMIT = SEARCH_CEILING
#: Seconds allowed for the listing call.
DFLT_LIST_TIMEOUT = 30.0
#: Seconds allowed for one predicate. A predicate is a `gh` call or a `curl`; anything
#: slower than this is a hung network, and a hung network is ``unknown``, not an answer.
DFLT_PREDICATE_TIMEOUT = 20.0
#: A check run by the closer or a run plan (ADR-015, ADR-018), not by a listing.
DFLT_CHECK_TIMEOUT = 120.0
#: How much of a predicate's own output is kept as evidence. Enough to see what it saw.
DFLT_EVIDENCE_CHARS = 400
#: Environment override for the owners to search, comma- or space-separated.
OWNERS_ENV_VAR = "OPENLOOPS_OWNERS"

#: The issue fields the listing asks for. ``body`` is here because the predicate lives
#: in it; everything else is what a reader needs to act on the row.
_ISSUE_FIELDS = ("createdAt", "number", "repository", "title", "url", "body", "labels")

_SECONDS_PER_DAY = 86400.0


class GhUnavailable(RuntimeError):
    """The world could not be read: no ``gh``, no credentials, no network, a timeout.

    Raised only by the listing path, and never propagated to a caller of :func:`owed` —
    it becomes ``listed: False`` plus an ``error``, which every surface must render as
    ``?``. Turning it into an empty list would be the one unrecoverable bug here.
    """


class GhRateLimited(GhUnavailable):
    """``gh`` was refused for GitHub's rate limit: an answer to try again later.

    A subclass, so every ``except GhUnavailable`` keeps treating it as ``?``; a caller
    that can wait (:func:`openloops.tasks.gather`) catches it first.
    """


#: What GitHub's stderr says when it is rate limiting (primary, secondary, abuse).
_RATE_LIMIT_TEXT = re.compile(r"rate limit|HTTP 429|abuse detection", re.IGNORECASE)


@dataclass(frozen=True)
class PredicateOutcome:
    """What evaluating one predicate produced.

    ``status`` is the shell exit status, or ``None`` for "could not be run" — the
    difference between an answer and the absence of one. ``output`` is one short line to
    show. ``unusable`` is what :func:`not_an_answer` said of the output before it was cut
    to that line (``""``: it answered); ``None`` when the evaluator did not judge it.

    >>> PredicateOutcome(0).status, PredicateOutcome(None, 'timed out').output
    (0, 'timed out')
    """

    status: int | None
    output: str = ""
    unusable: str | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class Obligation:
    """One open `manual-task` issue, with the verdict its own predicate returned.

    ``run`` is :func:`runbook_line` when the body carries a shell block that
    ``ol runbook-issue`` would plan, else ``''`` (``not_runnable`` says why not).
    ``session`` is the optional ``**Session:**`` field (the id or link of the session that
    opened the issue), ``''`` when absent. ``verify`` is the ``**Verify:**`` field exactly as the issue wrote it and
    ``predicate`` is the runnable command extracted from it — both are carried so a
    reader can disagree with ``state`` rather than absorb it.

    >>> Obligation('acme/widget', 7, 't', 'u', '2026-01-01T00:00:00Z', 3).state
    'open'
    """

    repo: str
    number: int
    title: str
    url: str
    created: str
    age_days: int
    state: str = OPEN
    verify: str = ""
    predicate: str = ""
    evidence: str = ""
    documents: tuple[str, ...] = ()
    session: str = ""
    run: str = ""
    #: The issue carries the ``attempted`` label: a check was run and did not pass.
    attempted: bool = False
    #: The issues the body's ``**Blocks:**`` line names (``owner/repo#N``), unverified.
    blocks: tuple[str, ...] = ()
    #: The body asks for a command and names its check but lost its ``**Run it:**`` line
    #: (#299): ``ol run-line-fix REF`` gives the body back with it.
    run_line_missing: bool = False
    #: Why the body's ``**Run it:**`` line would refuse, ``"; "`` joined
    #: (:func:`not_runnable`, #347); ``""`` when it would plan it, or the body has no such
    #: line. ``run`` is ``""`` whenever the command would refuse: a line that refuses is
    #: not offered.
    not_runnable: str = ""
    #: What a spoken answer needs, read from the body's fields
    #: (:func:`voice_fields`): its ``**Ask:**``, ``**Recommendation:**`` and
    #: ``**Default if no answer:**`` lines (``""`` when absent), its task labels, and
    #: whether it can be answered by ear.
    ask: str = ""
    recommendation: str = ""
    default: str = ""
    task_labels: tuple[str, ...] = ()
    by_ear: bool = False
    #: The day it must be done by, from the body's ``**Due:**`` line, as ``YYYY-MM-DD``;
    #: ``""`` when the body states none (or none that can be read: ``ol task-lint`` says so).
    due: str = ""

    def as_dict(self) -> dict[str, Any]:
        """JSON-ready form."""
        return asdict(self)


#: Labels that mean the owner must read, click, run or type something: not by ear.
NOT_BY_EAR = frozenset({"do/run", "do/hands", "do/browse", "needs/secret"})
#: Where a field's spoken part ends: a blank line, or a folded ``<details>`` block.
_SPOKEN_END = re.compile(r"\n[ \t]*\n|<details\b", re.IGNORECASE)
#: A link in the ask or recommendation: answering means reading a page first.
_LINK = re.compile(r"https?://", re.IGNORECASE)
#: An ask that starts by sending the owner to look at something is not answered by ear.
_LOOK_FIRST = re.compile(
    r"^\W*(?:read|open|check|watch|look|listen|try|test|review)\b", re.IGNORECASE
)


def _spoken(text: str) -> str:
    """The part of a field one says aloud: up to its first blank line or ``<details>``.

    >>> _spoken("keep it\\n<details><summary>Why</summary>long</details>"), _spoken("a\\nb\\n\\nmore")
    ('keep it', 'a\\nb')
    """
    return _SPOKEN_END.split(text or "", maxsplit=1)[0].replace("**", "").strip()


def voice_fields(
    body: str, *, labels: Iterable[str] = (), title: str = ""
) -> dict[str, Any]:
    """What a spoken answer to a manual task needs, from its body.

    ``task_labels`` are the body's (:func:`openloops.task_body.labels_of`) plus any of the
    same labels the issue carries. ``by_ear``: a decision (``do/decide``) with a
    recommendation and nothing to read, click, run or type (no :data:`NOT_BY_EAR` label,
    no link in its ask or recommendation, an ask not starting with read, open, check,
    watch...), so "yes" or "no" by voice settles it. Each text field is its spoken part only
    (:func:`_spoken`): the detail folded below it and bold marks are left out. With no
    ``**Ask:**`` line, ``title`` stands for the ask in these checks (it is what a reader shows).
    ``due`` is the ``**Due:**`` date (:func:`openloops.task_body.due_date`).

    >>> v = voice_fields("**Ask:** Pick a name.\\n**Recommendation:** `quill`\\n**Default if no answer:** quill")
    >>> v["ask"], v["recommendation"], v["default"], v["task_labels"], v["by_ear"]
    ('Pick a name.', '`quill`', 'quill', ('do/decide',), True)
    >>> voice_fields("**Ask:** Set the token.\\n**Recommendation:** do it")["by_ear"]
    False
    >>> voice_fields("**Ask:** Say yes; the plan page https://x.example/p has the detail.\\n**Recommendation:** yes")["by_ear"]
    False
    """
    from openloops.task_body import LABELS, labels_of, parse_task_body

    record = parse_task_body(body or "")
    found = set(labels_of(record)) | {str(x) for x in labels if str(x) in LABELS}
    task_labels = tuple(x for x in LABELS if x in found)
    ask, recommendation = _spoken(record.ask), _spoken(record.recommendation)
    return {
        "ask": ask,
        "recommendation": recommendation,
        "default": _spoken(record.default),
        "task_labels": task_labels,
        "by_ear": "do/decide" in found
        and bool(recommendation)
        and not found & NOT_BY_EAR
        and not _LINK.search(f"{ask or title}\n{recommendation}")
        and not _LOOK_FIRST.match(ask or title),
        "due": record.due,
    }


#: Every key on every row, whatever the issue happened to say. A row shape that varies
#: by issue makes ``row["predicate"]`` a coin flip and makes a JSON schema a lie.
OBLIGATION_FIELDS = tuple(f.name for f in fields(Obligation))


# --------------------------------------------------------------------------------
# Reading the world: the one place openloops invokes `gh`.
# --------------------------------------------------------------------------------


def _gh(args: Sequence[str], *, timeout: float) -> str:
    """Run one ``gh`` command and return its stdout. The only shell-out in the package.

    openloops owns no GitHub client state — no token handling, no HTTP client, no cache
    of its own — and a subprocess call to a CLI the user already authenticated is what
    satisfies that. Keeping it to one function is what makes the claim checkable.

    Every way this can fail is one failure: :class:`GhUnavailable`, which upstream turns
    into ``?``.
    """
    executable = shutil.which("gh")
    if executable is None:
        raise GhUnavailable(
            "the `gh` CLI is not on PATH — install it and run `gh auth login`"
        )
    try:
        done = subprocess.run(
            [executable, *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired:
        raise GhUnavailable(f"`gh {args[0]}` timed out after {timeout:g}s") from None
    except OSError as exc:
        raise GhUnavailable(f"could not run `gh`: {exc}") from None
    if done.returncode != 0:
        detail = _first_line(done.stderr) or f"`gh` exited {done.returncode}"
        limited = _RATE_LIMIT_TEXT.search(done.stderr or "")
        raise (GhRateLimited if limited else GhUnavailable)(detail)
    return done.stdout


def _first_line(text: str) -> str:
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()
    return ""


#: The owners searched when nothing else says (SSOT for ``ol owed`` and the phone board,
#: which resolve through :func:`configured_owners`). ``OPENLOOPS_OWNERS`` or the
#: ``owners`` key of the settings file replaces it; the ``gh owe`` alias only adds to it.
DFLT_OWNERS = (
    "thorwhalen",
    "addaix",
    "i2mint",
    "reeleehq",
    "inoocq",
    "Trufflepig-Travel",
    "cosmograph-org",
)


def _settings_owners() -> tuple[str, ...]:
    """The ``owners`` key of the settings file (a list or a string), or ``()``."""
    from openloops.store import config_path

    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()
    raw = data.get("owners") if isinstance(data, dict) else None
    items = re.split(r"[,\s]+", raw) if isinstance(raw, str) else list(raw or ())
    return tuple(str(p).strip() for p in items if str(p).strip())


def configured_owners(*, timeout: float = DFLT_LIST_TIMEOUT) -> tuple[str, ...]:
    """Whose repositories to search, resolved once: one list for ``ol owed`` and the board.

    In order, first one wins: ``OPENLOOPS_OWNERS`` (comma- or space-separated); the
    ``owners`` key of the settings file (``~/.config/openloops/config.json``); else
    :data:`DFLT_OWNERS` plus any owner the ``gh owe`` alias names that the default lacks
    (the alias is deprecated as a source: add owners to the settings file instead). The
    resolved list is reported back on every result, so a partial answer is a visible one.

    >>> import os
    >>> os.environ['OPENLOOPS_OWNERS'] = 'acme, widgets co'
    >>> configured_owners()
    ('acme', 'widgets', 'co')
    >>> del os.environ['OPENLOOPS_OWNERS']
    """
    raw = os.environ.get(OWNERS_ENV_VAR, "")
    named = tuple(part for part in re.split(r"[,\s]+", raw) if part)
    if named:
        return named
    if configured := _settings_owners():
        return configured
    merged = dict.fromkeys(DFLT_OWNERS)
    known = {o.lower() for o in merged}
    for owner in owners_in_gh_alias(timeout=timeout):
        if owner.lower() not in known:
            merged[owner] = None
    return tuple(merged)


#: Where a fleet's owners are already written down, if the read-path alias is installed.
DFLT_OWE_ALIAS = "owe"

#: `--owner X` as `gh` itself spells it, in either the flag or the `flag=value` form.
_ALIAS_OWNER = re.compile(r"--owner[= ]+(?P<owner>[A-Za-z0-9][A-Za-z0-9-]*)")


def owners_in_gh_alias(
    *, alias: str = DFLT_OWE_ALIAS, timeout: float = DFLT_LIST_TIMEOUT
) -> tuple[str, ...]:
    """The owners named by a `gh` alias, or ``()`` when there is no such alias.

    A fleet of several organisations is usually already written down once, in the alias
    that reads it. Deriving from that rather than from the authenticated login is what
    stops this command from quietly answering about one owner when the alias -- the
    thing the human actually types -- answers about three. A silently partial count is
    the failure this module exists to prevent, so the partial default is the wrong one.

    >>> owners_in_gh_alias(alias='no-such-alias-here')
    ()
    """
    try:
        listing = _gh(["alias", "list"], timeout=timeout)
    except GhUnavailable:
        return ()
    for line in listing.splitlines():
        name, _, expansion = line.partition("\t")
        if not expansion:
            name, _, expansion = line.partition(":")
        if name.strip() == alias:
            found = _ALIAS_OWNER.findall(expansion)
            # dict.fromkeys keeps the alias's own order, which is the order the human
            # reads them in, and drops a repeat rather than searching it twice.
            return tuple(dict.fromkeys(found))
    return ()


class IssueRows(list[dict[str, Any]]):
    """The rows ``gh_issues`` returns, plus the owners whose own query hit its cap."""

    saturated: tuple[str, ...] = ()


#: Issues in an archived repository can be neither done, commented on nor closed, so
#: they are never owed (a grooming pass found one listed for months).
SKIP_ARCHIVED = "--archived=false"


def gh_issues(
    *,
    owners: Sequence[str],
    label: str = DFLT_LABEL,
    state: str = "open",
    limit: int = DFLT_LIMIT,
    timeout: float = DFLT_LIST_TIMEOUT,
) -> list[dict[str, Any]]:
    """The default ``issues_source``: the open `manual-task` issues, from ``gh``.

    This is a *filtered* search, not an enumeration — the label is applied server-side
    and the result is capped — which is the only form of search this package is allowed
    to use. Walking a whole fleet's issues through the search API silently returns wrong
    answers past its first thousand results; that job belongs to per-repo listing.

    One query per owner, each asking for up to ``limit`` rows (clamped to GitHub's
    :data:`SEARCH_CEILING`), so the ceiling applies to an owner, not to the whole fleet.
    An owner whose query returns as many rows as it asked for is named in the result's
    ``saturated`` attribute: its count is a floor.

    Returns whatever ``gh`` returned, unparsed and unjudged: a list of dicts with
    ``createdAt``, ``number``, ``repository``, ``title``, ``url`` and ``body``.
    """
    if not owners:
        raise GhUnavailable(f"no owners to search: set {OWNERS_ENV_VAR}")
    per_query = max(1, min(limit, SEARCH_CEILING))
    rows = IssueRows()
    saturated = []
    for owner in dict.fromkeys(owners):
        args = [
            "search",
            "issues",
            "--owner",
            owner,
            SKIP_ARCHIVED,
            "--label",
            label,
            "--state",
            state,
            "--limit",
            str(per_query),
            "--json",
            ",".join(_ISSUE_FIELDS),
        ]
        payload = _gh(args, timeout=timeout)
        try:
            found = json.loads(payload or "[]")
        except ValueError as exc:
            raise GhUnavailable(
                f"`gh search issues` returned no usable JSON: {exc}"
            ) from None
        if not isinstance(found, list):
            raise GhUnavailable(
                "`gh search issues` returned something other than a list"
            )
        if len(found) >= per_query:
            saturated.append(owner)
        rows.extend(found)
    rows.saturated = tuple(saturated)
    return rows


_PR_FIELDS = (
    "createdAt",
    "updatedAt",
    "number",
    "repository",
    "title",
    "url",
    "body",
    "isDraft",
)


def gh_open_prs(
    *,
    owners: Sequence[str],
    author: str = "@me",
    limit: int = DFLT_LIMIT,
    timeout: float = DFLT_LIST_TIMEOUT,
) -> IssueRows:
    """The open pull requests ``author`` opened in ``owners``' repositories, from ``gh``.

    The same shape of query as :func:`gh_issues`: one filtered search per owner, capped,
    with an owner whose query saturates named in ``saturated``. Returns the rows
    unjudged: dicts with ``createdAt``, ``updatedAt``, ``number``, ``repository``,
    ``title``, ``url``, ``body`` and ``isDraft``.
    """
    if not owners:
        raise GhUnavailable(f"no owners to search: set {OWNERS_ENV_VAR}")
    per_query = max(1, min(limit, SEARCH_CEILING))
    rows = IssueRows()
    saturated = []
    for owner in dict.fromkeys(owners):
        args = [
            "search",
            "prs",
            "--owner",
            owner,
            SKIP_ARCHIVED,
            "--author",
            author,
            "--state",
            "open",
            "--limit",
            str(per_query),
            "--json",
            ",".join(_PR_FIELDS),
        ]
        payload = _gh(args, timeout=timeout)
        try:
            found = json.loads(payload or "[]")
        except ValueError as exc:
            raise GhUnavailable(
                f"`gh search prs` returned no usable JSON: {exc}"
            ) from None
        if not isinstance(found, list):
            raise GhUnavailable("`gh search prs` returned something other than a list")
        if len(found) >= per_query:
            saturated.append(owner)
        rows.extend(found)
    rows.saturated = tuple(saturated)
    return rows


# --------------------------------------------------------------------------------
# Reading the predicate out of an issue body.
# --------------------------------------------------------------------------------

#: How long to wait for a killed predicate's process group to be reaped.
DFLT_REAP_TIMEOUT = 2.0

#: The capture skill's field: ``**Verify:** <text>``. The bold markers are optional so
#: that a hand-written issue is read too — the field is the contract, not its markup.
_VERIFY_FIELD = re.compile(
    r"^[ \t>]*(?:\*\*)?Verify(?:\*\*)?\s*:(?:\*\*)?[ \t]*(?P<text>.*?)[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)

#: The optional ``**Session:** <id or link>`` field: which session opened the issue.
_SESSION_FIELD = re.compile(
    r"^[ \t>]*(?:\*\*)?Session(?:\*\*)?\s*:(?:\*\*)?[ \t]*(?P<text>\S.*?)[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)

#: A markdown code span, with however many backticks it opened with.
_CODE_SPAN = re.compile(r"(?P<ticks>`+)(?P<code>.+?)(?P=ticks)", re.DOTALL)


#: Text the capture skill's own documentation of the field is quoted in. An agent that
#: pastes the spec into its `<details>What I found</details>` must not have the spec's
#: example run instead of its own predicate — so quoted code is not a contract.
def _without_quoted_code(body: str) -> str:
    """The body with fenced and indented code blocks blanked out, lines preserved.

    Blanking rather than deleting keeps every other line where it was, so the field is
    still found at the same place in a body that happens to quote the format.

    >>> body = chr(10).join(["```", "**Verify:** `quoted`", "```", "**Verify:** `real`"])
    >>> _without_quoted_code(body).splitlines()
    ['', '', '', '**Verify:** `real`']
    """
    lines = _lf(body).split("\n")
    # An indented code block is four spaces or a tab at the start of a line. The field
    # itself is never indented that far in the documented format.
    return "\n".join(
        "" if fenced or line.startswith(("    ", "\t")) else line
        for line, fenced in zip(lines, fence_mask(lines))
    )


#: The documented way to say a predicate is impossible. Everything after it is prose,
#: and prose containing a code span (`gh`, `true`) must never be executed -- `gh` with no
#: arguments exits 0, which would mark a live obligation DONE. That is the phantom
#: discharge this whole module exists to prevent, so it is checked first and by prefix.
_NO_PREDICATE_PREFIXES = (
    "none possible",
    "none",
    "n/a",
    "no predicate",
    "not possible",
)


#: Leading decoration stripped before the prefix test: markdown emphasis, a blockquote
#: marker, quotes. Stripping more only ever widens "do not run", which is the safe side.
_FIELD_DECORATION = "*_ >\"'\u201c\u2018"

#: The documented answer, unambiguously: one of the phrases standing alone or followed
#: by a separator (``none possible — …``). ``nonexistent``, ``none of the files
#: remain``, ``n/a until 2.0 ships`` and ``not possible to regress: …`` are not.
_DOCUMENTED_NO_PREDICATE = re.compile(
    r"(?:none possible|no predicate|not possible|none|n/a)"
    r"(?=\s*(?:$|[-\u2014\u2013:;,.(*_!?\"'”’]))"
)


def _field_start(verify_text: str) -> str:
    return (verify_text or "").lower().lstrip(_FIELD_DECORATION)


def _refuses_execution(verify_text: str) -> bool:
    """Whether a field starts with a no-predicate word, so nothing in it may be run.

    Deliberately broad: a bare prefix test with no word boundary. Its only job is to
    prevent the phantom discharge, and over-matching here costs a ``?``, never a false
    ``done``. Whether the field is the *documented* answer is a separate, stricter
    question -- :func:`says_no_check`.

    >>> _refuses_execution('none needed, `true` would pass')
    True
    >>> _refuses_execution('> "none possible" `gh`')
    True
    >>> _refuses_execution('`test -f x`')
    False
    """
    return _field_start(verify_text).startswith(_NO_PREDICATE_PREFIXES)


def says_no_check(verify_text: str) -> bool:
    """Whether a verify field is the documented "no predicate is possible" answer.

    Such a field was read and understood, so it reads ``open`` with its prose as the
    reason -- even when the prose contains a code span (openloops#7). A field that
    merely *starts like* one (``nonexistent: `test ! -e x```) is not: nothing in it is
    run (:func:`_refuses_execution`), and it reads ``?`` rather than a quiet ``open``.

    >>> says_no_check('none possible - no `gh` query observes a decision.')
    True
    >>> says_no_check('**N/A**')
    True
    >>> says_no_check('nonexistent: `test ! -e legacy.py`')
    False
    >>> says_no_check('none of the old files remain: `! ls old/*.py`')
    False
    >>> says_no_check('')
    False
    """
    return bool(_DOCUMENTED_NO_PREDICATE.match(_field_start(verify_text)))


#: A link to a document published to the owner's annals (a page or a group).
DFLT_DOCUMENT_URL = re.compile(r"https://apps\.thorwhalen\.com/annals/[^\s)>\]\"'`]+")


def document_links(
    body: str, *, pattern: re.Pattern[str] = DFLT_DOCUMENT_URL
) -> tuple[str, ...]:
    """The published-document links an issue body names, in order, without repeats.

    A locator, not a fetch: openloops stays read-only and does not need annals
    installed to show where the explaining document lives.

    >>> document_links('See https://apps.thorwhalen.com/annals/d/abc12, and again '
    ...                '(https://apps.thorwhalen.com/annals/d/abc12).')
    ('https://apps.thorwhalen.com/annals/d/abc12',)
    >>> document_links('no link here')
    ()
    """
    seen: dict[str, None] = {}
    for match in pattern.finditer(body or ""):
        seen.setdefault(match.group(0).rstrip(".,;:"), None)
    return tuple(seen)


def parse_session(body: str) -> str:
    """The ``**Session:**`` field of an issue body, ``''`` when absent.

    Quoted code blocks are ignored, as for ``Verify:``.

    >>> parse_session('**Session:** 0a1b2c3d')
    '0a1b2c3d'
    >>> parse_session('**Verify:** `true`')
    ''
    """
    match = _SESSION_FIELD.search(_without_quoted_code(body or ""))
    return match.group("text").strip("` ") if match else ""


#: Why a field that names two commands is no check (:func:`second_command`).
TWO_COMMANDS = "the Verify field has more than one command (join them with `&&` in one)"

#: What joins a second command to a field: "`a` and `b`", "`a` prints 3, then run `b`".
_JOINS = re.compile(
    r"(?:\b(?:and|then|also|or|plus|but|next|afterwards|followed by|as well as)\b"
    r"|[,;.&+/|]|<br\s*/?>)"
    r"(?:\s+(?:and|then|also|else|that|run|with|by|if|when|so|does|the|next|check))*"
    r"(?:\s+on\s+(?:the\s+)?\w+)?"
    r"[\s:,*_]*$",
    re.IGNORECASE,
)
#: As far back from a span as its joining words are looked for: the time stays linear.
_JOIN_REACH = 80
#: An aside in brackets, unless it goes on with the check: "(and `b`)".
_ASIDE = re.compile(r"\((?!\s*(?:and|then)\b)[^()]*\)", re.IGNORECASE)
#: What to do when the check fails is no part of it: "`a`. If not, run `gh run view 3`".
#: It begins a sentence, or stands after a ";" or on a new line with a capital: in the
#: middle of one, "if it fails" says what the first command prints, and what follows goes
#: on with the check.
_NEW_SENTENCE = r"(?:[.;]|\n(?=[\s*_]*(?-i:[A-Z])))[\s*_]*"
_ADVICE = re.compile(
    rf"{_NEW_SENTENCE}(?:(?:and|but|or)\s+)?"
    r"(?:if not|if (?:it|that|this) (?:fails|does not|doesn't|is not|isn't)|otherwise|"
    r"to (?:fix|see why|undo))\b[^.;\n]*$"
    # "`a`. When it is red, `b`": said this short only, since "when it is done" goes on
    # with the check
    rf"|(?P<short>{_NEW_SENTENCE})(?:(?:if|when) (?:it|that|this) "
    r"(?:fails|(?:is|turns) (?:red|failing|broken))|to see more)\s*,\s*(?:run\s*)?$",
    re.IGNORECASE,
)
#: ... unless what comes after an "and" is the check again: "If it fails, rerun it, and
#: then check that `b`". "and run `b`" is still advice. "If it fails, log in and `b`" may be
#: either, and is read as two: that costs a check by hand, the other mistake a task closed
#: on half of its check.
_BACK_TO_THE_CHECK = re.compile(
    r"\band(?:\s+(?:then|also|next|check|that))*[\s:*_]*$", re.IGNORECASE
)
#: ... or it goes on with a demand: "If it fails, `b` must list it". "should" is one after
#: the short form only: "If it fails, `b` should tell you why" is advice.
_MUST = re.compile(
    r"[\s*_\0]*(?:must|has to|needs to|(?P<should>should))\b", re.IGNORECASE
)
#: Backticks in a row, no code span of a check: reading many of them would be slow.
_LONG_RUN = re.compile(r"`{9,}")


def _is_a_command(code: str, first: str) -> bool:
    """Whether *code* reads as a command, not as a value, a state or a name: a program
    known here, the one of the check itself (*first*) or a script by its path, with an
    argument. Variables set before it are not read."""
    from openloops.read_allowlist import READ_FORMS, READ_PROGRAMS, SYSTEM_READS

    words = code.split()
    while words and re.match(r"[A-Za-z_]\w*=", words[0]):
        words = words[1:]
    if not words:
        return False
    known = READ_PROGRAMS | SYSTEM_READS | SHELL_FIRST_WORDS | set(READ_FORMS)
    a_script = words[0].startswith(("./", "../", "~/", "/"))
    return len(words) > 1 and (
        a_script or words[0] in known or words[0] == first.split()[0]
    )


def second_command(verify_text: str) -> str:
    """The second command a Verify field asks for (``''``: it has one at most): a code span
    after a joining word that reads as a command, or that has arguments and is joined to
    the first one directly. What the first one prints, an aside in brackets, a file's name
    and what to do when the check fails are none.

    >>> second_command("`npm view x version` prints `1.0`, and `gh repo view o/x` shows it")
    'gh repo view o/x'
    >>> second_command("`test -f a`, `test -f b`"), second_command("`a x` or `b y`")
    ('test -f b', 'b y')
    >>> second_command("`echo 3` prints `3`"), second_command("`a x` (an agent runs `ls b`)")
    ('', '')
    >>> second_command("`gh x y`; `MERGED` means done. If not, run `gh run view 3`")
    ''
    """
    said = _LONG_RUN.sub("", verify_text or "")
    spans = list(_CODE_SPAN.finditer(said))
    # an aside is blanked, unless it is inside a span: a command may hold brackets
    text = list(said)
    for span in spans:
        text[span.start() : span.end()] = "x" * (span.end() - span.start())
    shown = _ASIDE.sub(lambda m: "\0" * len(m[0]), "".join(text))
    asked = [s for s in spans if shown[s.start()] != "\0"]
    for n, span in enumerate(asked[1:], 1):
        before = shown[asked[n - 1].end() : span.start()].replace("\0", "")
        near = before[-_JOIN_REACH:].rstrip("( ")
        code, first = span.group("code").strip(), asked[0].group("code").strip()
        if not (code and first):
            continue
        advice = _ADVICE.search(near)
        if advice:
            must = _MUST.match(shown, span.end())
            demand = must and (advice["short"] or not must["should"])
            if not demand and not _BACK_TO_THE_CHECK.search(near):
                continue
        if near.strip() and not _JOINS.search(near):
            continue
        joined = near.strip(" \t\n*_")
        direct = n == 1 and joined != "." and (not joined or _JOINS.match(joined))
        if _is_a_command(code, first) or (direct and len(code.split()) > 1):
            return code
    return ""


def names_two_commands(command: str, verify_text: str) -> bool:
    """Whether what :func:`parse_verify` returned says that its field has two commands: a
    whole one is there, and none was given.

    >>> names_two_commands(*parse_verify("**Verify:** `ls a` and `ls b`"))
    True
    >>> any(names_two_commands(*parse_verify(f"**Verify:** {t}")) for t in ("`a`", "`a", "none"))
    False
    """
    if command or _refuses_execution(verify_text):
        return False
    span = _CODE_SPAN.search(verify_text or "")
    return bool(span and span.group("code").strip())


def _rest_of_paragraph(body: str, end: int) -> str:
    """The lines right under a field that GitHub shows as part of it: up to an empty line,
    another field, a list item, a heading, a quote, a table, a tag or a fence."""
    rest = []
    for line in body[end:].split("\n")[1:]:
        if not line.strip() or _NEW_BLOCK.match(line):
            break
        rest.append(line)
    return "".join("\n" + line for line in rest)


#: A line that opens something of its own: a field ("Default:", "**Blocks #12:**"; not
#: "Then:" or "**and**"), a list item (a numbered one only at 1, as in Markdown), a
#: heading, a quote, a table, a tag, a fence.
_NEW_BLOCK = re.compile(
    r"[ \t]*(?:(?![*_]{0,2}(?i:and|then|also|next|plus|or)\b)"
    r"(?:[*_]{1,2}[^\s*_`]|[A-Z][^`:\n]{0,60}:)"
    r"|[-*+][ \t]|1[.)][ \t]|#{1,6}[ \t]|[>|<]|```|~~~)"
)


def parse_verify(body: str) -> tuple[str, str]:
    """``(predicate, verify_text)`` for an issue body. Both are ``''`` when absent.

    The predicate is the first code span in the field. Prose with no code span -- the
    documented "no predicate is possible here" answer -- yields no command, and the
    prose is kept so the row can say *why* rather than merely say nothing.

    >>> parse_verify('**Verify:** `test -f x`')
    ('test -f x', '`test -f x`')
    >>> parse_verify('no such field here')
    ('', '')

    A field that says no predicate is possible yields no command **even when its prose
    contains a code span** -- the documented wording mentions `gh` and `true` naturally,
    and both exit 0, which would report a live obligation as done:

    >>> parse_verify('**Verify:** none possible - no `gh` query observes a decision.')
    ('', 'none possible - no `gh` query observes a decision.')

    A quoted example of the format is not this issue's own predicate:

    >>> body = chr(10).join(['```', '**Verify:** `quoted`', '```', '**Verify:** `real`'])
    >>> parse_verify(body)[0]
    'real'

    Nor is a field with two commands: running the first alone would answer for both
    (:func:`second_command`, #496).

    >>> parse_verify('**Verify:** `test -f x` and `test -f y`')[0]
    ''

    An unterminated code span is not a command -- it is a malformed field, and saying so
    is the difference between a row that reads ``?`` and one that silently reads open:

    >>> parse_verify('**Verify:** `echo one &&' + chr(10) + 'echo two`')
    ('', '`echo one &&')
    """
    shown = _without_quoted_code(body or "")
    match = _VERIFY_FIELD.search(shown)
    if match is None:
        return "", ""
    text = match.group("text").strip()
    if _refuses_execution(text):
        return "", text
    if second_command(text + _rest_of_paragraph(shown, match.end())):
        return "", text
    span = _CODE_SPAN.search(text)
    command = span.group("code").strip() if span else ""
    return command, text


#: What makes a line look like a Verify field to a person, whatever :func:`parse_verify`
#: can read: "Verify the domain" and a name such as ``verify-email`` do not.
_VERIFY = r"(?<![`\w])verif(?:y|ication)\b"
_VERIFY_LIKE = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        # the word at the start of a line (after a bullet, a number, a checkbox, a quote, a
        # tag, a table's bar), then its colon, a stop, a dash, or nothing more
        rf"^(?:[^\w`]|_|\d+[.)]|[a-z][.)]|\[x\]|</?\w+[ ]?/?>)*verif(?:y|ication)\b"
        rf"(?:[ \t]*\([^)\n]*\))?"
        rf"(?:[*_]{{0,3}}(?:</\w+>)?[ \t]*(?:[:|\u2013\u2014]|\.(?![\w])|-\s|$)|[*_]{{2}}|</)",
        # "How to verify:", "Verify by running:", "Verify command (Mac):"
        rf"^\W*(?:\w+\W+){{0,2}}{_VERIFY}"
        rf"(?:[ ]+(?:with|by|running|using|via|commands?|checks?|steps?|live|again|this|it|on|in))"
        rf"{{0,3}}[*_ ]*(?:\([^)\n]{{0,80}}\)[*_ ]*)?:(?!//)",
        # "Verify with `test -f x`": the word, then a command with its arguments
        rf"^\W*(?:\w+\W+){{0,2}}{_VERIFY}[^`\n]{{0,60}}`[^`\s]+\s[^`\n]*`",
        # a "Verify:" that opens a later sentence
        r"[.;!?)]\s+[*_]*verif(?:y|ication)[*_]*\s*:",
        # a heading, a bold label, a tag's label with the word in it
        r"^[\s>]*#{1,6}\s.*\bverif(?:y|ied|ication)\b",
        r"(?:\*\*|__)(?=\S)[^*\n]{0,60}\bverif(?:y|ied|ication)\b[^*\n:]{0,60}"
        r"(?::\s*(?:\*\*|__)|(?:\*\*|__)\s*(?::|`|$))",
        r"<(?:b|strong|summary)>[^<\n]{0,60}\bverif(?:y|ied|ication)\b[^<\n]{0,60}</",
    )
)


def _without_mentions(line: str) -> str:
    """*line* with each code span that names the field (``the `**Verify:**` line``) made a
    plain one: a mention, not a field. Spans are paired from the left, so the text between
    two of them stays."""
    return re.sub(
        r"`[^`\n]*`",
        lambda span: "`a b`" if "verif" in span[0].lower() else span[0],
        line,
    )


def verify_like_lines(body: str) -> list[str]:
    """The lines of *body* that look like a Verify field, read more loosely than
    :func:`parse_verify` does: for a caller that must not take "no command could be read" for "no check was
    asked for". A line quoted in a fenced block does not count, unless a fence is left
    open and nothing says what is quoted.

    >>> verify_like_lines('- [ ] **Verify:** `test -f x`')
    ['- [ ] **Verify:** `test -f x`']
    >>> verify_like_lines('### Verify')
    ['### Verify']
    >>> verify_like_lines('Verify the domain, then tell me')
    []
    """
    lines = _lf(body).split("\n")
    mask = fence_mask([*lines, ""])
    left_open = mask[-1]
    return [
        ln
        for ln, fenced in zip(lines, mask)
        if (left_open or not fenced)
        and any(p.search(_without_mentions(ln)) for p in _VERIFY_LIKE)
    ]


# --------------------------------------------------------------------------------
# Evaluating it.
# --------------------------------------------------------------------------------


def shell_predicate(
    command: str,
    *,
    timeout: float = DFLT_PREDICATE_TIMEOUT,
    env: Mapping[str, str] | None = None,
    isolate_python: bool = True,
) -> PredicateOutcome:
    """The default ``run_predicate``: run the command in a subshell, bounded in time.

    With *isolate_python* (the default), a python the command starts by name runs code
    from its command line or input isolated (``-I``), so a module planted in the folder
    is never imported (:mod:`openloops.isolation`, #320).

    The exit status is the answer and nothing else is interpreted. Anything that is not
    an exit status — a timeout, a shell that would not start — comes back as
    ``status=None``, which is ``unknown``, which is ``?``.

    >>> shell_predicate('exit 0').status
    0
    >>> shell_predicate('exit 3').status
    3
    >>> shell_predicate('   ').status is None
    True
    """
    if not (command or "").strip():
        return PredicateOutcome(None, "no predicate to run")
    # A new session puts the shell and everything it spawns in one process group, so the
    # timeout can kill the group rather than the shell alone. Without it a backgrounded
    # child outlives the timeout, keeps the captured pipe open, and both leaks a process
    # and turns an answered predicate into a false `unknown`. Measured, not assumed.
    popen_kwargs: dict[str, Any] = {}
    if hasattr(os, "setsid"):
        popen_kwargs["start_new_session"] = True
    elif hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP"):  # pragma: no cover - Windows
        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    # Output goes to files rather than pipes on purpose. With pipes, waiting means
    # waiting for EOF, and a backgrounded child inherits the write end -- so
    # `sleep 8 & exit 0` blocks the full timeout and an ANSWERED predicate comes back
    # as `unknown`. Files let us wait on the shell itself and read whatever it left.
    # `ignore_cleanup_errors` is load-bearing on Windows: a killed child can still
    # hold the output file when the block exits, and an un-ignored cleanup raises
    # PermissionError out of what is supposed to be a bounded, total evaluation.
    with tempfile.TemporaryDirectory(
        prefix="openloops-predicate-", ignore_cleanup_errors=True
    ) as scratch:
        out_path = os.path.join(scratch, "out")
        err_path = os.path.join(scratch, "err")
        if isolate_python:
            from openloops.isolation import isolated_env

            try:
                env = isolated_env(os.path.join(scratch, "bin"), env)
            except OSError as exc:
                return PredicateOutcome(None, f"the predicate could not be run: {exc}")
        try:
            with open(out_path, "wb") as out_file, open(err_path, "wb") as err_file:
                process = subprocess.Popen(  # noqa: S602 - running it IS the job
                    command,
                    shell=True,
                    stdout=out_file,
                    stderr=err_file,
                    stdin=subprocess.DEVNULL,
                    env=None if env is None else dict(env),
                    **popen_kwargs,
                )
        except OSError as exc:
            return PredicateOutcome(None, f"the predicate could not be run: {exc}")
        try:
            status = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_group(process)
            return PredicateOutcome(None, f"the predicate timed out after {timeout:g}s")
        out = _read_text(out_path)
        err = _read_text(err_path)
    unusable = not_an_answer(status, f"{out}\n{err}", stderr=err)
    # The line that says why it could not answer comes first, or the cut would hide it.
    first = _says_the_check_failed if unusable else None
    return PredicateOutcome(status, _evidence(out, err, first=first), unusable)


def default_run_check(command: str) -> PredicateOutcome:
    """The one default for running a task's check outside ``ol owed``: :func:`shell_predicate`
    with :data:`DFLT_CHECK_TIMEOUT` (a deploy check may read a remote; it gets longer)."""
    return shell_predicate(command, timeout=DFLT_CHECK_TIMEOUT)


def _read_text(path: str) -> str:
    """Whatever a predicate wrote, decoded leniently. Unreadable reads as nothing."""
    try:
        with open(path, "rb") as stream:
            return stream.read().decode("utf-8", errors="replace")
    except OSError:  # pragma: no cover - the temp dir was ours a moment ago
        return ""


def _kill_group(process: subprocess.Popen) -> None:
    """Kill the predicate and everything it started, then reap it."""
    try:
        if hasattr(os, "killpg"):
            # it leads its own session, so its id is the group's: macOS does not say the
            # group of a process that ended and was not waited for
            os.killpg(process.pid, signal.SIGKILL)
        else:  # pragma: no cover - Windows
            process.kill()
    except (ProcessLookupError, PermissionError, OSError):  # pragma: no cover
        process.kill()
    try:
        process.wait(timeout=DFLT_REAP_TIMEOUT)
    except Exception:  # noqa: BLE001 - pragma: no cover - best effort reap
        pass


def _evidence(*chunks: str, first: Callable[[str], bool] | None = None) -> str:
    """What a predicate printed, flattened to one bounded line-ish blob, with anything
    shaped like a credential withheld: no list of the commands that print one can be
    complete (``printenv``, ``op read``...), so the output itself is scrubbed (#357),
    whole: a key cut into lines is no longer recognised. ``first`` then picks the line to
    put in front.

    >>> _evidence("GITHUB_TOKEN=ghp_" + "a" * 36, "done")
    'GITHUB_TOKEN=[withheld: github_token] done'
    """
    from openloops.egress import redact_credentials

    text = "\n".join(chunk.strip() for chunk in chunks if (chunk or "").strip())
    text = redact_credentials(text)
    if first is not None:
        # from the end: the error is among the last lines, and stderr comes last
        lines = reversed(text.splitlines())
        text = "\n".join([next(filter(first, lines), ""), text])
    text = " ".join(text.split())
    if len(text) > DFLT_EVIDENCE_CHARS:
        text = text[: DFLT_EVIDENCE_CHARS - 3] + "..."
    return text


def _as_outcome(value: Any) -> PredicateOutcome:
    """Normalise whatever a ``run_predicate`` returned.

    An injected evaluator is allowed to be as small as ``lambda command: 0``, or as
    small as ``{'cmd': 0}.get`` — a mapping's ``get`` is already a callable of the right
    shape, and an unknown command returning ``None`` already means ``unknown``.

    >>> _as_outcome(0), _as_outcome(None).status, _as_outcome((2, 'nope')).output
    (PredicateOutcome(status=0, output=''), None, 'nope')
    """
    if isinstance(value, PredicateOutcome):
        return value
    if value is None:
        return PredicateOutcome(None, "the predicate returned no exit status")
    if isinstance(value, bool):
        # `True` reads as "done" to a caller and as exit status 1 -- "not done" -- to a
        # shell. There is no safe coercion, so refuse rather than invert the product.
        raise TypeError(
            "run_predicate returned a bool; an exit status is expected, where 0 means "
            "done. Return 0 or 1 explicitly rather than True or False."
        )
    if isinstance(value, int):
        return PredicateOutcome(int(value))
    if isinstance(value, Sequence) and len(value) == 2:
        status, output = value
        return PredicateOutcome(None if status is None else int(status), str(output))
    raise TypeError(
        f"run_predicate returned {type(value).__name__}; expected an exit status, "
        "None, a (status, output) pair, or a PredicateOutcome"
    )


#: Exit statuses a POSIX shell reserves for "I could not run that", not for an answer.
#: 126 is found-but-not-executable, 127 is not-found, and >128 is death by signal.
NOT_AN_ANSWER_STATUSES = frozenset({126, 127})

#: Stderr shapes that mean the check itself failed rather than the ask being undone.
#: A predicate that cannot authenticate has not observed the world at all, and reading
#: it as "still open" is a false positive on the one number this module publishes.
NOT_AN_ANSWER_STDERR = (
    # POSIX shells
    "command not found",
    "not found",
    # cmd.exe and PowerShell say the same thing in three other ways, and `cmd` reports
    # a missing command as exit 1 rather than 127 -- so without these a Windows machine
    # with no `gh` reads every row as `open` and prints a count it never checked.
    "is not recognized as an internal or external command",
    "is not recognized as the name of a cmdlet",
    "the system cannot find the file specified",
    "the system cannot find the path specified",
    "bad credentials",
    "authentication failed",
    "gh auth login",
    "could not resolve host",
    "network is unreachable",
    "connection refused",
    "temporary failure in name resolution",
    "syntax error",
    "permission denied",
    "http 401",
    "http 403",
    # a python too old to know -I (#320): nothing was observed
    "unknown option: -i",
)
#: The last line of a python run isolated (-I, #320) that could not import a module the
#: folder or the user site provided: nothing was observed. Only as the last line, so a
#: check script or a test run that reports a missing module still answers.
NOT_AN_ANSWER_LAST_LINE = re.compile(
    r"modulenotfounderror: no module named|\S{0,200}python[\w.]{0,20}: no module named",
    re.IGNORECASE,
)


#: How many of the last lines on stderr may say that the check itself failed.
_ERROR_LINES = 3


def _last_lines(text: str, n: int) -> list[str]:
    return [ln.strip() for ln in (text or "").splitlines() if ln.strip()][-n:]


def _says_the_check_failed(line: str) -> bool:
    """Whether *line* of a check's output says that the check itself failed."""
    said = line.strip().lower()
    return any(shape in said for shape in NOT_AN_ANSWER_STDERR) or bool(
        NOT_AN_ANSWER_LAST_LINE.match(said)
    )


def not_an_answer(status: int, output: str, *, stderr: str | None = None) -> str:
    """Why ``status`` is not an answer about the world, or ``''`` when it is one.

    A predicate exits non-zero for two very different reasons: the ask is not done, or
    the check could not run. Only the first is information. Collapsing them means that
    on a machine with no ``gh``, or with an expired token, every row reads *open* and
    the tool prints a confident count it did not earn.

    ``output`` is what was printed, with its line ends. Given ``stderr`` too, a long
    output is judged where an error is: at its start and on the last lines of stderr. A
    log or a listing that mentions "not found" on its way still answers.

    >>> not_an_answer(127, '/bin/sh: nope: command not found')
    'exit 127: the predicate could not be run'
    >>> not_an_answer(1, 'HTTP 401: Bad credentials')
    'exit 1: the check itself failed, so nothing was observed'
    >>> not_an_answer(1, 'no such secret')
    ''
    >>> not_an_answer(0, 'anything')
    ''
    """
    if status == 0:
        return ""
    if status in NOT_AN_ANSWER_STATUSES or status > 128:
        return f"exit {status}: the predicate could not be run"
    said = output or ""
    last = "".join(_last_lines(said, 1))
    if stderr is not None:
        said = " ".join(said.split())[:DFLT_EVIDENCE_CHARS]
        said = "\n".join([said, *_last_lines(stderr, _ERROR_LINES)])
    said = said.lower()
    if any(
        shape in said for shape in NOT_AN_ANSWER_STDERR
    ) or NOT_AN_ANSWER_LAST_LINE.match(last):
        return f"exit {status}: the check itself failed, so nothing was observed"
    return ""


def _verdict(
    *,
    command: str,
    verify_text: str,
    owner: str,
    trusted_owners: frozenset[str],
    verify: bool,
    run_predicate: Callable[[str], Any],
    write_guard: Callable[[str], str],
    vacuity: Callable[..., Any] = cannot_fail,
    ref: str = "",
) -> tuple[str, str]:
    """``(state, evidence)`` for one obligation. The whole three-state rule lives here.

    Read it as a sequence of refusals: with no predicate there is nothing to check and
    the issue stands as filed; with a predicate we did not run, we say so rather than
    guessing; only an exit status decides between ``open`` and ``discharged``.
    """
    if not command:
        if says_no_check(verify_text):
            # The documented "none possible" answer: the field was read and understood
            # to have no predicate, so the issue stands as filed. Its prose may name
            # `gh` or a path -- that is explanation, not a malformed command
            # (openloops#7), so it must win before the backtick test below.
            return OPEN, verify_text
        if "`" not in (verify_text or ""):
            return OPEN, verify_text or "no verify predicate"
        if _refuses_execution(verify_text):
            # Starts with a no-predicate word but is not the documented answer, and
            # carries a code span: it may be a real predicate. Not run, and not a
            # quiet `open` either.
            return UNKNOWN, _evidence(
                "malformed verify field (ambiguous): starts like 'none' but carries a "
                "code span; not run",
                verify_text,
            )
        if names_two_commands(command, verify_text):
            return UNKNOWN, _evidence(
                f"unverified: {TWO_COMMANDS}; not run", verify_text
            )
        # A field with a backtick but no complete code span is a malformed predicate.
        # Saying so is the difference between a `?` and a row that reads open for a
        # typo.
        return UNKNOWN, _evidence("malformed verify field", verify_text)
    if not verify:
        return UNKNOWN, "not evaluated (verify=False)"
    if owner not in trusted_owners:
        return UNKNOWN, f"not evaluated: owner {owner!r} is not in trusted_owners"
    if effect := write_guard(command):
        return UNKNOWN, f"unverified: predicate not read-only ({effect}); not run"
    if found := vacuity(command, ref=ref or None):
        # Its exit 0 would say nothing (#400): `?`, never `discharged`.
        fault = getattr(found, "fault", CANNOT_FAIL)
        return UNKNOWN, f"unverified: {fault} ({found.reason}); not run"
    try:
        outcome = _as_outcome(run_predicate(command))
    except Exception as exc:  # noqa: BLE001 - an evaluator that blew up is not an answer
        return UNKNOWN, _evidence(f"the predicate could not be evaluated: {exc}")
    if outcome.status is None:
        return UNKNOWN, _evidence(outcome.output) or "the predicate could not be run"
    if outcome.status == 0:
        return DISCHARGED, _evidence("exit 0", outcome.output)
    unusable = outcome.unusable
    if unusable is None:
        unusable = not_an_answer(outcome.status, outcome.output)
    if unusable:
        return UNKNOWN, _evidence(unusable, outcome.output)
    return OPEN, _evidence(f"exit {outcome.status}", outcome.output)


# --------------------------------------------------------------------------------
# The operation.
# --------------------------------------------------------------------------------


def _repo_of(issue: Mapping[str, Any]) -> str:
    repository = issue.get("repository") or {}
    if isinstance(repository, Mapping):
        return str(repository.get("nameWithOwner") or repository.get("name") or "")
    return str(repository)


def _age_days(created: str, now: datetime) -> int:
    """Whole days between an ISO-8601 stamp and ``now``. Unparseable reads as 0."""
    try:
        stamp = datetime.fromisoformat((created or "").replace("Z", "+00:00"))
    except ValueError:
        return 0
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return max(0, int((now - stamp).total_seconds() // _SECONDS_PER_DAY))


#: What each state is worth in the ordering: what is owed first, what was never checked
#: next, what is already done last.
_STATE_RANK = {OPEN: 0, UNKNOWN: 1, DISCHARGED: 2}


def _sort_key(row: Obligation) -> tuple:
    # A row with no predicate sinks below one with a checked verdict, rather than being
    # hidden: it is still owed, it is just the one nobody can confirm.
    return (
        _STATE_RANK.get(row.state, 9),
        0 if row.predicate else 1,
        -row.age_days,
        row.repo,
        row.number,
    )


def _issues(
    issues_source: Any,
    **query: Any,
) -> list[dict[str, Any]]:
    """Call the source if it is callable; otherwise take it as the rows themselves."""
    if issues_source is None:
        return gh_issues(**query)
    if callable(issues_source):
        return list(issues_source(**query))
    return [dict(row) for row in issues_source]


def _label_names(issue: Mapping[str, Any]) -> set[str]:
    """The label names on a ``gh`` row (``{"name": ...}`` dicts or bare strings)."""
    return {
        str(lab.get("name") if isinstance(lab, Mapping) else lab).lower()
        for lab in issue.get("labels") or ()
    }


def lint_task(
    body: str, labels: Iterable[str] = (), *, ref: str | None = None
) -> list[str]:
    """What is wrong with one manual-task issue, as one line each (empty: nothing). Pure.

    A task with no ``**Verify:**`` field, or a Verify command the write guard refuses, can
    never be closed by its check; its ``do/*``, ``needs/*`` and ``irreversible`` labels
    should be exactly the ones its body gives it (:func:`openloops.task_body.labels_of`).

    >>> lint_task("**Ask:** x", ["do/run"])
    ['no **Verify:** field', 'labels the body gives that it lacks: none; labels it has that the body does not give: do/run']
    >>> lint_task("**Verify:** `test -f x`", [])  # done by hand: it gets the line too
    ['no **Run it:** line (ol run-line-fix OWNER/REPO#N)']
    >>> lint_task("**Verify:** none possible: a judgement call", [])
    []
    """
    from openloops.task_lint import check_task

    found = [
        f.message
        for f in check_task(body or "", ref=ref, labels=tuple(labels))
        if f.level == "error" or f.code == "labels-differ"
    ]
    if ref is None and run_line_missing(
        body or ""
    ):  # a body with no number yet: any line
        found.append("no **Run it:** line (ol run-line-fix OWNER/REPO#N)")
    return found


def lint_issues(
    *,
    owners: Iterable[str] | None = None,
    label: str = DFLT_LABEL,
    limit: int = DFLT_LIMIT,
    timeout: float = DFLT_LIST_TIMEOUT,
    issues_source: Any = None,
) -> dict[str, Any]:
    """Open manual-task issues that :func:`lint_task` finds fault with: ``{listed, error,
    checked, rows: [{ref, url, problems}]}``. Reads only; ``listed=False`` when the listing
    failed (never "nothing wrong")."""
    try:
        resolved = (
            tuple(owners)
            if owners is not None
            else (configured_owners(timeout=timeout) if issues_source is None else ())
        )
        raw = _issues(
            issues_source, owners=resolved, label=label, limit=limit, timeout=timeout
        )
    except GhUnavailable as exc:
        return {"listed": False, "error": str(exc), "checked": 0, "rows": []}
    rows = []
    for issue in raw:
        repo = _repo_of(issue)
        problems = lint_task(
            issue.get("body") or "",
            _label_names(issue),
            ref=f"{repo}#{int(issue.get('number') or 0)}",
        )
        if problems:
            rows.append(
                {
                    "ref": f"{repo}#{int(issue.get('number') or 0)}",
                    "url": str(issue.get("url") or ""),
                    "problems": problems,
                }
            )
    return {"listed": True, "error": "", "checked": len(raw), "rows": rows}


def owed(
    *,
    verify: bool = True,
    owners: Iterable[str] | None = None,
    trusted_owners: Iterable[str] | None = None,
    label: str = DFLT_LABEL,
    limit: int = DFLT_LIMIT,
    timeout: float = DFLT_LIST_TIMEOUT,
    predicate_timeout: float = DFLT_PREDICATE_TIMEOUT,
    now: datetime | None = None,
    issues_source: Any = None,
    run_predicate: Callable[[str], Any] | None = None,
    write_guard: Callable[[str], str] = write_effect,
    vacuity: Callable[..., Any] = cannot_fail,
) -> dict[str, Any]:
    """The open `manual-task` obligations, each re-checked against the world.

    ``verify=False`` lists without executing anything; every row that carries a
    predicate then reads ``unknown``, because that is what is true about it.

    ``owners=`` scopes the search (default: :func:`configured_owners`).
    ``trusted_owners=`` scopes what may *execute* and defaults to ``owners``, so
    widening the search never quietly widens what runs — pass it explicitly to search
    wider than you trust.

    A predicate that *looks like a write* (``gh workflow run``, a ``curl`` write, ``git
    push``... see :mod:`openloops.predicate_safety`) is not run: the row reads
    ``unknown`` with ``unverified: predicate not read-only``, because asking what is owed
    must not start a deploy (openloops#43). ``write_guard=`` is the seam: any callable
    from command to a non-empty reason (refuse) or ``""`` (run); ``lambda c: ""``
    restores the old behaviour.

    A predicate that *cannot fail* (``df -h /tmp``, ``... | head``, ``... || true``, a
    grep over the issue's own text: :mod:`openloops.vacuous`) is not run either: its exit
    0 would say nothing, so the row reads ``unknown`` with ``unverified: the check cannot
    fail`` (openloops#400). So is one that reads comments (``the check cannot tell who
    answered``, ADR-015 §1). ``vacuity=`` is that seam: a callable from command (and
    ``ref=``) to ``None`` or a finding with a ``reason`` (and a ``fault``, what is wrong).

    Two seams, each one keyword argument, each defaulting to a real implementation:
    ``issues_source=`` (defaults to :func:`gh_issues`; a list of dicts substitutes) and
    ``run_predicate=`` (defaults to :func:`shell_predicate`; any callable from command
    to exit status substitutes). With both injected this reaches no network and needs no
    ``gh``.

    Returns one envelope, never a bare list, because a reader has to be able to tell
    "nothing is owed" from "I could not find out":

    ``listed``
        ``False`` when the *listing itself* failed. Every surface must render that as
        ``?``. The counts are zeros and they mean nothing.
    ``checked``
        whether predicates were evaluated at all.
    ``truncated``
        the result set saturated its own cap, so the count is a floor.
    ``counts``
        ``open`` / ``discharged`` / ``unknown`` / ``with_predicate`` / ``total``.
    ``rows``
        one dict per obligation, with every key in :data:`OBLIGATION_FIELDS`.

    >>> report = owed(issues_source=[], run_predicate=lambda command: 0)
    >>> report['listed'], report['counts']['total'], report['rows']
    (True, 0, [])

    A listing that could not run is not "nothing owed":

    >>> def broken(**query):
    ...     raise GhUnavailable('gh: not logged in')
    >>> report = owed(issues_source=broken)
    >>> report['listed'], report['error'], report['counts']['total']
    (False, 'gh: not logged in', 0)
    """
    run_predicate = (
        (lambda command: shell_predicate(command, timeout=predicate_timeout))
        if run_predicate is None
        else run_predicate
    )
    now = datetime.now(timezone.utc) if now is None else now
    counts = {OPEN: 0, DISCHARGED: 0, UNKNOWN: 0, "with_predicate": 0, "total": 0}

    def envelope(**overrides: Any) -> dict[str, Any]:
        base = {
            "listed": True,
            "checked": verify,
            "error": "",
            "truncated": False,
            "label": label,
            "owners": [],
            "trusted_owners": [],
            "counts": dict(counts),
            "rows": [],
        }
        return {**base, **overrides}

    try:
        # Resolving owners can itself need `gh`. It is skipped entirely when the caller
        # supplied the rows, so an injected source stays offline.
        if owners is not None:
            resolved = tuple(owners)
        elif issues_source is None:
            resolved = configured_owners(timeout=timeout)
        else:
            resolved = ()
        trusted = frozenset(resolved if trusted_owners is None else trusted_owners)
        raw = _issues(
            issues_source,
            owners=resolved,
            label=label,
            # One more than we report: saturation must be visible. `gh_issues` clamps to
            # GitHub's ceiling, and reports a query that reached it as saturated.
            limit=limit + 1,
            timeout=timeout,
        )
    except GhUnavailable as exc:
        return envelope(listed=False, error=str(exc), owners=list(owners or ()))

    # Truncated when the rows exceed what we report, or when one owner's own query hit
    # the search ceiling (GitHub would not say more).
    truncated = len(raw) > limit or bool(getattr(raw, "saturated", ()))
    from openloops.unblocks import blocks_line_refs

    from openloops.icebox import is_iceboxed

    rows = []
    for issue in raw[:limit]:
        if is_iceboxed(issue.get("labels") or ()):  # put off on purpose (ADR-027)
            continue
        repo = _repo_of(issue)
        owner = repo.partition("/")[0]
        refused = not_runnable(issue.get("body") or "")
        command, verify_text = parse_verify(issue.get("body") or "")
        state, evidence = _verdict(
            command=command,
            verify_text=verify_text,
            owner=owner,
            trusted_owners=trusted,
            verify=verify,
            run_predicate=run_predicate,
            write_guard=write_guard,
            vacuity=vacuity,
            ref=f"{repo}#{int(issue.get('number') or 0)}",
        )
        rows.append(
            Obligation(
                repo=repo,
                number=int(issue.get("number") or 0),
                title=str(issue.get("title") or ""),
                url=str(issue.get("url") or ""),
                created=str(issue.get("createdAt") or ""),
                age_days=_age_days(str(issue.get("createdAt") or ""), now),
                state=state,
                verify=verify_text,
                predicate=command,
                evidence=evidence,
                documents=document_links(issue.get("body") or ""),
                session=parse_session(issue.get("body") or ""),
                run=runbook_line(f"{repo}#{int(issue.get('number') or 0)}")
                if command_blocks(issue.get("body") or "") and not refused
                else "",
                attempted="attempted" in _label_names(issue),
                blocks=tuple(blocks_line_refs(issue.get("body") or "", repo=repo)),
                run_line_missing=not refused
                and run_line_missing(
                    issue.get("body") or "", f"{repo}#{int(issue.get('number') or 0)}"
                ),
                # said only under a Run it line: a raw block handed over by hand has
                # nothing left to fix (and is offered no run line either way)
                not_runnable="; ".join(refused)
                if has_run_line(issue.get("body") or "")
                else "",
                **voice_fields(
                    issue.get("body") or "",
                    labels=_label_names(issue),
                    title=str(issue.get("title") or ""),
                ),
            )
        )

    for row in rows:
        counts[row.state] = counts.get(row.state, 0) + 1
        counts["with_predicate"] += 1 if row.predicate else 0
    counts["total"] = len(rows)

    return envelope(
        owners=list(resolved),
        trusted_owners=sorted(trusted),
        truncated=truncated,
        counts=dict(counts),
        rows=[row.as_dict() for row in sorted(rows, key=_sort_key)],
    )


# --------------------------------------------------------------------------------
# The command an issue asks for (ADR-018).

_SHELL_LANGS = frozenset({"bash", "sh", "shell", "zsh", "console", "shell-session"})


def _lf(text: str | None) -> str:
    """*text* with CRLF and CR line ends read as LF: a body saved from GitHub's web editor
    has CRLF, and a fence line ending in ``\\r`` matches no closing fence."""
    return (text or "").replace("\r\n", "\n").replace("\r", "\n")


def command_blocks(body: str) -> list[str]:
    """The shell code blocks of an issue body, outside any ``<details>`` section.

    A block counts when its fence names a shell (``bash``, ``sh``, ``zsh``, ...) and a
    fence closes it. What is folded under "What I found" is evidence, not the ask, and so is
    what is quoted (``>``). A block on the line of a list marker (``- ```bash``) is not read.

    >>> body = "**Ask:** run it\\n\\n```bash\\necho hi\\n```\\n<details>\\n```bash\\nrm x\\n```\\n</details>"
    >>> command_blocks(body)
    ['echo hi']
    """
    lines = _lf(body).split("\n")
    return [
        code
        for block in _asked_blocks(lines)
        if block.lang.lower() in _SHELL_LANGS and (code := block.code(lines).strip())
    ]


def _asked_blocks(lines: list[str]) -> list[Fence]:
    """The code blocks that can hold what a body asks for: closed, in the open."""
    folded = folded_mask(lines, open_folds=True)
    return [
        block
        for block in fenced_blocks(lines)
        if block.plain and block.end is not None and not folded[block.start]
    ]


#: A fence's first word that is a program, when its line shows no other shell sign.
SHELL_FIRST_WORDS = frozenset(
    {"cd", "ssh", "gh", "git", "bash", "sh", "zsh", "open", "security", "brew", "python",
     "python3", "pip", "uv", "npm", "npx", "node", "curl", "ol", "priv", "crowsnest",
     "correspond", "sudo", "launchctl", "defaults", "systemctl", "docker", "make", "wads",
     "export", "source", "claude", "cclaude"}
)  # fmt: skip
_SHELL_SIGN = re.compile(r"&&|\|\||[|;$~]|\s--?\w|\s/|\s\.{1,2}/")
_FIRST_WORD = re.compile(r"^[a-z][a-z0-9._+-]*(?=\s|$)")


def untagged_command_fences(body: str) -> list[int]:
    """The line numbers of the fences that open a shell command but name no language,
    outside ``<details>`` (#178): ``ol runbook-issue`` runs only a block whose fence names a
    shell, so such a command is never run, checked or closed by it.

    A block counts when its first line opens with a lowercase program word and either
    the word is a known program (:data:`SHELL_FIRST_WORDS`) or the line shows a shell
    sign (``&&``, a pipe, a flag, a path, a variable). Prose for a browser (``Go to
    https://...``) and a bare assignment (``KEY=``) do not.

    >>> untagged_command_fences("x\\n```\\ncd ~ && make\\n```\\n```\\nGo to https://a.b\\n```")
    [1]
    >>> untagged_command_fences("```bash\\nls\\n```\\n```\\nKEY=\\n```")
    []
    """
    lines = _lf(body).split("\n")
    out = []
    for block in _asked_blocks(lines):
        if block.lang or not block.bare:  # a language, a title or attributes
            continue
        first = next(
            (x.strip() for x in block.code(lines).split("\n") if x.strip()), ""
        )
        word = _FIRST_WORD.match(first)
        if word and (word.group() in SHELL_FIRST_WORDS or _SHELL_SIGN.search(first)):
            out.append(block.start)
    return out


def with_shell_fences(body: str) -> str:
    """*body* with each :func:`untagged_command_fences` fence tagged ``bash``. Pure and
    idempotent; nothing else changes.

    >>> with_shell_fences("```\\nssh h ls\\n```")
    '```bash\\nssh h ls\\n```'
    """
    lines = _lf(body).split("\n")
    for i in untagged_command_fences(body):
        lines[i] = lines[i].rstrip() + "bash"
    return "\n".join(lines)


#: The one step of a task done by hand (no shell block, a Verify command): it waits for
#: the owner's Enter at his terminal, then the Verify line runs and closes the issue.
#: Fixed text: nothing from the issue reaches the shell.
HAND_STEP = (
    "read -r -p 'Do the steps in the issue yourself, then press Enter here "
    "(Ctrl-C stops): ' _"
)


def done_by_hand(body: str) -> bool:
    """Whether *body* is a task with no shell block whose **Verify:** names a command:
    ``ol runbook-issue`` plans it as one :data:`HAND_STEP`, then checks and closes.

    Not when the Verify is no check (it writes, it cannot fail or it reads comments:
    :mod:`openloops.vacuous`),
    and not when the body asks to run inline code (``command-inline``: that command
    belongs in a ``bash`` block, and the task is then a command task).

    >>> done_by_hand("Click Save.\\n**Verify:** `test -f x`")
    True
    >>> done_by_hand("```bash\\nls\\n```\\n**Verify:** `test -f x`"), done_by_hand("Click Save.")
    (False, False)
    >>> done_by_hand("Click Save.\\n**Verify:** `echo 3` prints `3`")
    False
    """
    from openloops.vacuous import CANNOT_TELL, cannot_fail

    check = parse_verify(body or "")[0]
    if command_blocks(body) or not check or write_effect(check):
        return False
    vacuous = cannot_fail(check)
    if vacuous and (vacuous.level == "error" or vacuous.fault == CANNOT_TELL):
        return False  # it would never close the task
    return not _asks_inline_code(body)


def _asks_inline_code(body: str) -> bool:
    """Whether *body* asks to run inline code, its Run it line's own command aside."""
    from openloops.task_lint import asks_inline_command

    lines = _lf(body).split("\n")
    own = {
        i for s in run_sections(body) if s["refs"] for i in range(s["start"], s["end"])
    }
    # the Run it line's own inline command (the older form) is not the owner's to run
    return asks_inline_command(
        "\n".join(x for i, x in enumerate(lines) if i not in own)
    )


def runbook_line(ref: str) -> str:
    """The one line that runs an issue's command through a run plan (ADR-018).

    It re-checks that the task is still needed, has the command reviewed, asks the
    owner's yes, runs it at his terminal (logins and 2FA work) and closes the issue when
    its Verify line passes. Every surface that shows an issue's command offers this line
    first, so the bare command is the fallback, never the default.

    >>> runbook_line("acme/widget#7")
    'cd ~ && ol runbook-issue acme/widget#7'
    """
    return f"cd ~ && ol runbook-issue {ref}"


#: Said before the line of :func:`runbook_lines`.
ONE_BY_ONE = "the tasks left out, one after another, with a yes for each:"


def runbook_lines(refs: Sequence[str]) -> str:
    """One line that runs each of several issues by itself, one after another; ``""`` for
    fewer than two. One line, since a question drops the lines typed before it; joined
    with ``;``, so a no goes on to the next. A Ctrl-C ends the whole line (some
    older shells go on to the next question).

    >>> runbook_lines(["acme/widget#7", "acme/widget#8"])
    'cd ~ && ol runbook-issue acme/widget#7; ol runbook-issue acme/widget#8'
    >>> runbook_lines(["acme/widget#7"])
    ''
    """
    if len(refs) < 2:
        return ""
    return "cd ~ && " + "; ".join(f"ol runbook-issue {ref}" for ref in refs)


#: The ``**Run it:**`` section's words (the needs-human skill's filing block writes the
#: same): what the runbook command does, before it; the plain fallback, after it.
RUN_LINE_LEAD = (
    "**Run it:** this one command checks it is still needed, has the command reviewed, "
    "asks your yes, runs it at your terminal, then checks and closes this issue:"
)
RUN_LINE_TAIL = "Or paste the command below."
#: The lead of a task done by hand (:func:`done_by_hand`): nothing to paste after it.
RUN_LINE_LEAD_HANDS = (
    "**Run it:** this one command checks it is still needed, waits while you do the "
    "steps below, then checks and closes this issue:"
)
#: The fence the command sits in, on its own line, for a copy button: not a shell, so
#: ``ol runbook-issue`` never runs it as a step (:data:`_SHELL_LANGS`).
RUN_FENCE_LANG = "text"
_RUN_LINE = re.compile(r"ol\s+runbook-issue\s+([\w.-]+/[\w.-]+)#(\d+)", re.IGNORECASE)
#: A ``**Run it:**`` field: a line that opens with it.
_RUN_FIELD_LINE = re.compile(r"^[ \t]*\*\*Run it:\*\*", re.IGNORECASE)
#: The one line a Run it block may hold: the runbook command, with its flags.
_RUN_BLOCK_LINE = re.compile(
    r"^[ \t]*(?:cd ~ && )?ol\s+runbook-issue\s+[\w.-]+/[\w.-]+#\d+(?:\s+--?[\w-]+)*[ \t]*$",
    re.IGNORECASE,
)


def run_line_text(ref: str, *, by_hand: bool = False) -> str:
    """The ``**Run it:**`` section an issue body opens with (#299): the field and what the
    command does, the command alone in a fenced block (one tap to copy), the fallback.

    >>> print(run_line_text("acme/widget#7"))  # doctest: +ELLIPSIS
    **Run it:** this one command checks ... closes this issue:
    <BLANKLINE>
    ```text
    cd ~ && ol runbook-issue acme/widget#7 --page
    ```
    <BLANKLINE>
    Or paste the command below.

    ``by_hand`` (no command to paste: :func:`done_by_hand`) words the lead for it and
    drops the fallback line.
    """
    lead, tail = (
        (RUN_LINE_LEAD_HANDS, "")
        if by_hand
        else (RUN_LINE_LEAD, f"\n\n{RUN_LINE_TAIL}")
    )
    return f"{lead}\n\n```{RUN_FENCE_LANG}\n{runbook_line(ref)} --page\n```{tail}"


def run_sections(body: str) -> list[dict[str, Any]]:
    """The ``**Run it:**`` sections of *body*, outside fenced code and ``<details>``: each
    ``{start, end, refs}`` (line indexes, end exclusive; the issues its runbook command
    names). A section is the field line, then, after blank lines, a ``text`` (or
    unlabelled) fenced block holding only the runbook command, then the fallback line;
    any other block after the field is the owner's and is not part of it. The one-line
    form of before (the command inline on the field line) reads the same.

    >>> [s["refs"] for s in run_sections(run_line_text("a/b#3") + "\\n\\n**Ask:** x")]
    [{'a/b#3'}]
    >>> run_sections("**Run it:** `cd ~ && ol runbook-issue a/b#3` (...)")[0]["refs"]
    {'a/b#3'}
    """
    lines = _lf(body).split("\n")
    fenced = fence_mask(lines)
    folded = folded_mask(lines)
    blocks = {block.start: block for block in fenced_blocks(lines)}
    out, i = [], 0

    def skip_blank(k: int) -> int:
        while k < len(lines) and not lines[k].strip():
            k += 1
        return k

    while i < len(lines):
        if fenced[i] or folded[i] or not _RUN_FIELD_LINE.match(lines[i]):
            i += 1
            continue
        start, texts, end = i, [lines[i]], i + 1
        k = skip_blank(end)
        block = blocks.get(k)
        # only a text (or unlabelled) block holding the runbook command alone is the
        # section's: any other block after the field is the owner's, and stays theirs
        if block and block.bare and block.lang.lower() in ("", RUN_FENCE_LANG):
            if block.end == k + 2 and _RUN_BLOCK_LINE.match(lines[k + 1]):
                texts.append(lines[k + 1])
                end = block.stop
                k = skip_blank(end)
                if k < len(lines) and lines[k].strip() == RUN_LINE_TAIL:
                    end = k + 1
        refs = {f"{r}#{n}".lower() for t in texts for r, n in _RUN_LINE.findall(t)}
        out.append({"start": start, "end": end, "refs": refs})
        i = end
    return out


def has_run_line(body: str, ref: str | None = None) -> bool:
    """Whether *body* carries a ``**Run it:**`` line naming ``ol runbook-issue`` (for *ref*,
    when given), outside fenced code and ``<details>``: a mention in prose or in a code
    block is not the line a reader on GitHub sees first.

    >>> has_run_line("**Run it:** `cd ~ && ol runbook-issue a/b#3` ...", "a/b#3")
    True
    >>> has_run_line("**Run it:** `cd ~ && ol runbook-issue a/b#3`", "a/b#4")
    False
    >>> has_run_line("Do not use ol runbook-issue a/b#3 here.", "a/b#3")
    False
    """
    refs = set().union(*(s["refs"] for s in run_sections(body or "")))
    return bool(refs) if ref is None else ref.lower() in refs


def run_line_inline(body: str) -> bool:
    """Whether *body*'s runbook command is still inline on the ``**Run it:**`` line (the
    form before the command got its own block): a repair moves it into one.

    >>> run_line_inline("**Run it:** `cd ~ && ol runbook-issue a/b#3` (...)")
    True
    >>> run_line_inline(run_line_text("a/b#3"))
    False
    """
    lines = _lf(body).split("\n")
    return any(
        s["refs"] and _RUN_LINE.search(lines[s["start"]])
        for s in run_sections(body or "")
    )


def run_line_missing(body: str, ref: str | None = None) -> bool:
    """A manual task that asks for a command and names its check, but whose body lost the
    ``**Run it:**`` line (#299): it would be handed over as a raw shell block, skipping
    the re-check, the review, the verify and the close. Never for a command the line
    would refuse (:func:`not_runnable`, #347): a line that refuses is not asked for.

    >>> run_line_missing("```bash\\nls\\n```\\n**Verify:** `test -f x`", "a/b#3")
    True
    >>> run_line_missing("Click Save.\\n**Verify:** `test -f x`", "a/b#3")
    True
    >>> run_line_missing("Pick one.\\n**Verify:** none: a decision", "a/b#3")
    False
    """
    if done_by_hand(body):  # #178: planned as one step for his hands
        return not has_run_line(body, ref)
    return (
        bool(command_blocks(body))
        and bool(parse_verify(body or "")[1])
        and not (has_run_line(body, ref))
        and not not_runnable(body)
    )


#: What to do about a step the risk floor refuses (#347).
REFUSED_FIX = (
    "give it a tool verb the policy allows (`<tool> config set ...`), or drop the "
    "**Run it:** line and hand over the raw block"
)
#: The same, for a body that already hands the block over raw (no Run it line).
REFUSED_RAW = "hand it over as the raw block it is; ol runbook-issue will not run it"


def not_runnable(body: str) -> list[str]:
    """Why ``ol runbook-issue`` would refuse the command *body* hands out, read from the
    body alone (#347): ``[]`` when it would plan it, or when the body hands out no
    command (no shell block and no ``**Run it:**`` line: a task for someone's hands).

    The reasons are the ones the run plan gives, so whoever hands the task out fixes
    the issue first, not the owner after typing the line: no fenced shell block (inline
    code only), a placeholder left in a block, a step the risk floor refuses, a Verify
    that writes (it is every step's check) or has two commands. What
    needs I/O (an unknown flag, the issue's state, a comment) is still ``runbook-issue``'s
    to find.

    >>> not_runnable("**Run it:** `cd ~ && ol runbook-issue a/b#3`\\nRun `x set <the address>`.")
    ['no fenced shell block (```bash): ol runbook-issue runs only a block, never inline code']
    >>> not_runnable("```bash\\nx set --to <the address>\\n```")
    ['s1: a placeholder <the address> in the command: put the real value in the issue']
    >>> not_runnable("```bash\\nread -rs T && x login --token-stdin <<<\\"$T\\"\\n```")
    []
    >>> not_runnable("Click Save.")
    []
    """
    from openloops.command_risk import risk_floor
    from openloops.runbook import placeholder_hits
    from openloops.vacuous import CANNOT_TELL, cannot_fail

    blocks = command_blocks(body)
    # none of them is run, so a run could not tell a task that is done already
    unchecked = [TWO_COMMANDS] if names_two_commands(*parse_verify(body)) else []
    if not blocks:
        if not has_run_line(body) or done_by_hand(body):
            return []
        vacuous = cannot_fail(parse_verify(body)[0])
        if vacuous and vacuous.fault == CANNOT_TELL and not _asks_inline_code(body):
            return [
                "nothing to run, and its Verify could not close it: name a check of what "
                "the answer changed, or drop the Run it line"
            ]
        return unchecked or [
            "no fenced shell block (```bash): ol runbook-issue runs only a block, "
            "never inline code"
        ]
    problems = unchecked
    check = parse_verify(body)[0]
    if check and (effect := write_effect(check)):
        # every step's check is the Verify line, and a plan refuses a check that writes
        problems.append(f"the Verify writes ({effect}): a check must only read")
    for n, block in enumerate(blocks, 1):
        if hits := placeholder_hits(block):
            problems.append(
                f"s{n}: a placeholder {', '.join(hits)} in the command: put the real "
                "value in the issue"
            )
        level, reasons = risk_floor(block)
        if level == "refuse":
            fix = REFUSED_FIX if has_run_line(body) else REFUSED_RAW
            problems.append(f"s{n}: refused by policy ({', '.join(reasons)}): {fix}")
    return problems


def with_run_line(body: str, ref: str, *, reformat: bool = False) -> str:
    """*body* with its ``**Run it:**`` line put back at the top; unchanged when it has
    one for *ref* already (idempotent). Pure: the caller writes it back (``gh``,
    ``--body-file``).

    ``reformat`` also rewrites a section in the old one-line form into the current one.

    >>> b = with_run_line("**Ask:** run it", "a/b#3")
    >>> b.splitlines()[0].startswith("**Run it:**") and with_run_line(b, "a/b#3") == b
    True
    >>> old = "**Run it:** `cd ~ && ol runbook-issue a/b#3` (...)\\n\\n**Ask:** x"
    >>> with_run_line(old, "a/b#3", reformat=True) == with_run_line("**Ask:** x", "a/b#3")
    True
    """
    if has_run_line(body, ref) and not (reformat and run_line_inline(body)):
        return body
    text = _lf(body)
    # a Run it section for another issue (a copied body, a moved repo) would run and
    # close that one: it is replaced, never kept under the right one (only a section
    # that names ``ol runbook-issue``: the owner's own Run it prose stays)
    drop = {
        i for s in run_sections(text) if s["refs"] for i in range(s["start"], s["end"])
    }
    lines = text.split("\n")
    kept = "\n".join(x for i, x in enumerate(lines) if i not in drop)
    by_hand = done_by_hand(kept)
    return f"{run_line_text(ref, by_hand=by_hand)}\n\n{kept.lstrip(chr(10))}"


def is_runnable(body: str) -> bool:
    """Whether an issue body asks for something a shell command does.

    >>> is_runnable("```bash\\ngh secret set X\\n```")
    True
    >>> is_runnable("Click Save in the console.")
    False
    """
    return bool(command_blocks(body))


def set_aside_snoozed(
    report: dict[str, Any], snoozed: Mapping[str, str]
) -> dict[str, Any]:
    """Move the rows of snoozed tasks from ``rows`` to ``snoozed``, and out of the counts.

    A discharged row (its check passes) stays: it is done, whatever its snooze.

    >>> r = {"listed": True, "rows": [{"repo": "O/r", "number": 1, "state": "open"}],
    ...      "counts": {"open": 1, "discharged": 0, "unknown": 0, "total": 1}}
    >>> out = set_aside_snoozed(r, {"o/r#1": "2026-12-07T09:00:00Z"})
    >>> out["rows"], out["snoozed"][0]["snoozed_until"], out["counts"]["open"], out["counts"]["snoozed"]
    ([], '2026-12-07T09:00:00Z', 0, 1)
    """
    report = {**report, "snoozed": []}
    if not report.get("listed") or not snoozed:
        report.setdefault("counts", {})
        report["counts"] = {**report["counts"], "snoozed": 0}
        return report
    counts = dict(report.get("counts") or {})
    shown = []
    for row in report.get("rows") or ():
        until = snoozed.get(f"{row['repo']}#{row['number']}".lower())
        if until and row.get("state") != DISCHARGED:
            report["snoozed"].append({**row, "snoozed_until": until})
            if row.get("state") in counts:
                counts[row["state"]] -= 1
            if "total" in counts:
                counts["total"] -= 1
            if row.get("predicate") and "with_predicate" in counts:
                counts["with_predicate"] -= 1
        else:
            shown.append(row)
    counts["snoozed"] = len(report["snoozed"])
    return {**report, "rows": shown, "counts": counts}
