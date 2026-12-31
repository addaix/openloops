"""The one module that writes to GitHub: a manual task closes on its passing check.

ADR-015 §4. Everything else in openloops reads. This module may, for one issue at a
time, post **one comment**, **close** the issue, and add or remove the ``attempted``
label, and only when all five conditions hold (:func:`refusal`):

1. the issue is open;
2. it carries the ``manual-task`` label;
3. its repository's owner is one the person configured as trusted (``closer.owners`` in
   the config file, :func:`close_settings`; ``OPENLOOPS_CLOSE_OWNERS`` overrides it for one
   run; neither set means the ``gh`` login alone);
4. it was filed under the person's own ``gh`` login;
5. its repository is not shared: it has no outside collaborators (a client's or a team's
   repository inside a trusted organisation), unless the person listed it under
   ``closer.shared_repos``. When the collaborators cannot be read, it counts as shared.
   (A close on the person's spoken word counts everyone with access:
   :func:`other_readers`.)

A close needs a **passing check**: a read-only command (``write_effect`` finds nothing)
whose exit status is 0. The check is the issue's ``**Verify:**`` field, or one the owner
approved with a run plan (ADR-018). A report alone ("I ran it") never closes; a model's
reading of an output never closes. With no check, nothing is closed: only the person's
own tap does that. A run with no check is still reported in one comment. A check that cannot
fail (``df -h /tmp``, ``... | head``, a grep over the issue's own text:
:func:`openloops.vacuous.cannot_fail`, #400) counts as no check: it is not run, and the
task is "left open: the check cannot fail". So does one that reads comments, which cannot
tell the person's answer from an agent's (ADR-015 §1).

Every comment ends with a hidden marker carrying the attempt id, so a retry never posts
twice. Comments say what ran and what the check returned; they never carry command
output, and their text goes through :func:`openloops.egress.scrub` first (an issue in a
public repository is public).

Nothing in the core imports this module: ``import openloops`` still reaches no network
and writes nothing. Its callers are the run-plan executor (:mod:`openloops.runbook_run`),
``ol done <task>`` (:func:`task_done`, ADR-015 §2) and, later, ``ol do``.

Two seams (ADR-015's table): ``gh=`` reads, ``(args, *, input=None) -> (status, stdout)``;
``deliver=`` writes, a :class:`Deliver` (default :class:`GhDeliver`, the ``gh`` CLI the
person already authenticated; a spool or the board store can take its place).

One more writer, for a batch of decisions (#112): :func:`record_decisions` posts one
comment per issue saying which option was taken and what happens next, once (a marker per
batch), under :func:`decision_refusal`'s guards (open, a trusted owner, not shared). It
never closes, edits or labels, and it is not limited to manual tasks: a decision is
recorded on the issue that asked it.

A third kind of write is the body edit of :func:`repair_body` (ADR-024): the body becomes
:func:`openloops.task_lint.repair_task`'s output and nothing else (the function takes no
text from its caller), additive and idempotent, under the same five conditions.

Outcomes use the run vocabulary: ``done`` (it ran as expected), ``failed`` (it ran and
did not), ``check-only`` (nothing ran). ADR-015 §1's ``blocked`` and ``needs-owner`` are
reports that close nothing; a caller maps them to ``failed`` with its own note.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from openloops.egress import CredentialFound, scrub
from openloops.obligations import (
    TWO_COMMANDS,
    PredicateOutcome,
    default_run_check,
    names_two_commands,
    parse_verify,
)
from openloops.predicate_safety import write_effect
from openloops.runbook import parse_ref
from openloops.vacuous import CANNOT_FAIL, cannot_fail
from openloops.store import CONFIG_ENV, config_path  # noqa: F401  (re-exported)

__all__ = [
    "MANUAL_TASK_LABEL",
    "ATTEMPTED_LABEL",
    "CLOSE_OWNERS_ENV",
    "CloseSettings",
    "close_settings",
    "config_path",
    "Deliver",
    "GhDeliver",
    "read_issue",
    "record_check",
    "record_decisions",
    "repair_body",
    "decision_refusal",
    "icebox_issue",
    "other_readers",
    "refusal",
    "report",
    "task_done",
    "trusted_owners",
    "who",
]

MANUAL_TASK_LABEL = "manual-task"
ATTEMPTED_LABEL = "attempted"
#: Outcomes that say "I could not finish this" on the record and close nothing (ADR-015 §1).
REPORT_ONLY = ("blocked", "needs-owner")
#: Every outcome ``ol done`` reports on a manual task.
TASK_OUTCOMES = ("done", *REPORT_ONLY)
#: The most a ``by`` or a ``note`` may say in the comment.
MAX_WHO = 80
MAX_NOTE = 500
CLOSE_OWNERS_ENV = "OPENLOOPS_CLOSE_OWNERS"
MARKER_PREFIX = "ol-close:"
DFLT_GH_TIMEOUT = 60.0

Gh = Callable[..., tuple[int, str]]


def _gh_cli(args: Sequence[str], *, input: str | None = None) -> tuple[int, str]:
    executable = shutil.which("gh")
    if executable is None:
        return 127, "the `gh` CLI is not on PATH"
    try:
        done = subprocess.run(
            [executable, *args],
            input=input,
            capture_output=True,
            text=True,
            timeout=DFLT_GH_TIMEOUT,
            encoding="utf-8",
            errors="replace",
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        return 124, str(exc)
    return done.returncode, done.stdout if done.returncode == 0 else done.stderr


class Deliver(Protocol):
    """Where this module's writes go. Each returns ``(ok, detail)``."""

    def comment(self, ref: str, body: str) -> tuple[bool, str]:
        """Add a comment to the issue ``ref``; ``(ok, detail)``."""

    def close(self, ref: str) -> tuple[bool, str]:
        """Close the issue ``ref`` as completed; ``(ok, detail)``."""

    def label(self, ref: str, name: str, *, add: bool) -> tuple[bool, str]:
        """Add (``add=True``) or remove the label ``name`` on ``ref``; ``(ok, detail)``."""

    def edit_body(self, ref: str, body: str) -> tuple[bool, str]:
        """Replace the body of the issue ``ref`` (:func:`repair_body` only); ``(ok, detail)``."""


class GhDeliver:
    """The default :class:`Deliver`: the ``gh`` CLI, one call per write."""

    def __init__(self, gh: Gh = _gh_cli) -> None:
        """Use ``gh`` as the command runner: ``gh(args, input=...) -> (status, output)``; tests pass a fake."""
        self.gh = gh

    def _repo(self, ref: str) -> tuple[str, str]:
        owner, repo, number = parse_ref(ref)
        return f"{owner}/{repo}", str(number)

    def comment(self, ref: str, body: str) -> tuple[bool, str]:
        """Comment on the issue ``ref`` through ``gh issue comment``."""
        repo, number = self._repo(ref)
        status, out = self.gh(
            ["issue", "comment", number, "-R", repo, "--body-file", "-"], input=body
        )
        return status == 0, out.strip()[:200]

    def close(self, ref: str) -> tuple[bool, str]:
        """Close the issue ``ref`` as completed through ``gh issue close``."""
        repo, number = self._repo(ref)
        status, out = self.gh(
            ["issue", "close", number, "-R", repo, "--reason", "completed"]
        )
        return status == 0, out.strip()[:200]

    def label(self, ref: str, name: str, *, add: bool) -> tuple[bool, str]:
        """Add or remove the label ``name`` on ``ref`` through ``gh issue edit``."""
        repo, number = self._repo(ref)
        flag = "--add-label" if add else "--remove-label"
        status, out = self.gh(["issue", "edit", number, "-R", repo, flag, name])
        return status == 0, out.strip()[:200]

    def ensure_label(
        self, ref: str, name: str, *, color: str, description: str
    ) -> tuple[bool, str]:
        """Make the label ``name`` in ``ref``'s repository (an existing one is left as is)."""
        repo, _ = self._repo(ref)
        status, out = self.gh(
            [
                "label",
                "create",
                name,
                "-R",
                repo,
                "--color",
                color,
                "--description",
                description,
            ]
        )
        return status == 0, out.strip()[:200]

    def edit_body(self, ref: str, body: str) -> tuple[bool, str]:
        """Replace the body of the issue ``ref`` through ``gh issue edit --body-file -``."""
        repo, number = self._repo(ref)
        status, out = self.gh(
            ["issue", "edit", number, "-R", repo, "--body-file", "-"], input=body
        )
        return status == 0, out.strip()[:200]


def _login(gh: Gh) -> str:
    status, out = gh(["api", "user", "--jq", ".login"])
    return out.strip() if status == 0 else ""


@dataclass(frozen=True)
class CloseSettings:
    """Where the closer may write. ``owners`` empty means the ``gh`` login alone.

    ``shared_repos`` (``owner/name``) are repositories with outside collaborators that
    the person still lets it close issues in; every other shared repository is refused.
    ``voice_shared_repos`` are those anybody else has access to (:func:`other_readers`)
    where an issue may still close on the person's spoken word
    (:mod:`openloops.word_close`): neither list opens a repository to the other kind.
    """

    owners: tuple[str, ...] = ()
    shared_repos: tuple[str, ...] = ()
    voice_shared_repos: tuple[str, ...] = ()


def _names(raw: Any) -> tuple[str, ...]:
    items = re.split(r"[,\s]+", raw) if isinstance(raw, str) else list(raw or ())
    return tuple(str(p).strip() for p in items if str(p).strip())


def close_settings(
    *, environ: Mapping[str, str] = os.environ, path: Path | None = None
) -> CloseSettings:
    """The closer's settings: the ``closer`` section of :func:`config_path`, e.g.
    ``{"closer": {"owners": ["me", "my-org"], "shared_repos": ["my-org/a-shared-repo"]}}``.

    ``OPENLOOPS_CLOSE_OWNERS`` (comma-separated), when set, replaces ``owners`` for one
    run. A missing file means no settings; an unreadable one is an error, never a silent
    default.

    >>> close_settings(environ={'OPENLOOPS_CLOSE_OWNERS': 'acme, widgets'},
    ...                path=Path('/nonexistent/c.json'))
    CloseSettings(owners=('acme', 'widgets'), shared_repos=(), voice_shared_repos=())
    """
    path = path or config_path(environ=environ)
    section: Mapping[str, Any] = {}
    if path.exists():
        try:
            section = json.loads(path.read_text(encoding="utf-8")).get("closer") or {}
        except (OSError, ValueError, AttributeError) as exc:
            raise ValueError(
                f"{path}: cannot read the closer settings ({exc})"
            ) from exc
    owners = _names(environ.get(CLOSE_OWNERS_ENV, "")) or _names(section.get("owners"))
    return CloseSettings(
        owners=owners,
        shared_repos=_names(section.get("shared_repos")),
        voice_shared_repos=_names(section.get("voice_shared_repos")),
    )


def trusted_owners(
    *,
    gh: Gh = _gh_cli,
    environ: Mapping[str, str] = os.environ,
    settings: CloseSettings | None = None,
) -> tuple[str, ...]:
    """Whose trackers this module may write to: the configured owners, else the login.

    >>> trusted_owners(settings=CloseSettings(owners=('acme', 'widgets')))
    ('acme', 'widgets')
    >>> trusted_owners(gh=lambda args, **kw: (0, 'me\\n'), settings=CloseSettings())
    ('me',)
    """
    settings = settings or close_settings(environ=environ)
    if settings.owners:
        return settings.owners
    login = _login(gh)
    return (login,) if login else ()


def who(
    *, gh: Gh = _gh_cli, settings: CloseSettings | None = None
) -> tuple[tuple[str, ...], str, tuple[str, ...]]:
    """``(trusted owners, login, shared repos allowed)``, resolved once per run."""
    settings = settings or close_settings()
    login = _login(gh)
    owners = trusted_owners(
        gh=lambda *a, **k: (0 if login else 1, login), settings=settings
    )
    return owners, login, settings.shared_repos


#: A GitHub login, as it may appear inside a ``--jq`` string literal.
_LOGIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*(\[bot\])?$")


def other_readers(repo: str, *, login: str, gh: Gh = _gh_cli) -> int | None:
    """How many people besides *login* have access to *repo* (``owner/name``).

    Every kind of access counts: an organisation's owners, its members (through a team or
    the organisation's default permission) and outside collaborators. ``None`` when it
    cannot be read (no right to list them, no login to leave out, a list with nobody in
    it, not even the person): a caller takes that as shared.

    It decides where the least evidence is asked for, a close on the person's spoken word
    (:mod:`openloops.word_close`), and where a comment shows the person's own words and
    commands (:func:`_sole_reader`). Whether the writers here may write at all
    counts outside collaborators (:func:`refusal`).

    >>> other_readers('me/r', login='me', gh=lambda args: (0, '2\\n1\\n'))  # two pages
    3
    >>> other_readers('me/r', login='me', gh=lambda args: (1, 'HTTP 403')) is None
    True
    """
    if not _LOGIN.match(login):
        return None
    status, out = gh(
        ["api", f"repos/{repo}/collaborators?affiliation=all&per_page=100"]
        + ["--paginate", "--jq"]
        + [
            'if length == 0 then "nobody" else '
            f'[.[] | select((.login | ascii_downcase) != "{login.lower()}")] | length end'
        ]
    )
    pages = out.split()
    if status != 0 or not pages:
        return None
    try:
        return sum(int(n) for n in pages)
    except ValueError:
        return None


def _sole_reader(issue: Mapping[str, Any], *, login: str, gh: Gh) -> bool:
    """Whether a comment on *issue* (:func:`read_issue`) may carry the person's own words
    and commands: its repository is private and nobody else has access to it
    (:func:`other_readers`; unreadable counts as shared). Elsewhere the text is neutral.

    >>> issue = {'ref': 'me/r#1', 'private': True}
    >>> _sole_reader(issue, login='me', gh=lambda args: (0, '0\\n'))
    True
    >>> _sole_reader(issue, login='me', gh=lambda args: (0, '4\\n'))
    False
    """
    home = issue["ref"].split("#")[0]
    return bool(issue.get("private")) and other_readers(home, login=login, gh=gh) == 0


#: What stands in a comment for text left out of it, and what the result row adds then.
WITHHELD = "(withheld: other people may read this repository)"
LEFT_OUT = "the comment leaves the text out: other people may read this repository"


def read_issue(
    ref: str, *, gh: Gh = _gh_cli, login: str | None = None
) -> dict[str, Any]:
    """The issue's state, labels, author and body, plus its comments' last lines.

    Only each comment's last line is read (where the marker lives), never whole
    comments: they are other people's text. With ``login``, only that login's comments
    count: anyone who can comment could otherwise post a marker and silence a report.
    """
    owner, repo, number = parse_ref(ref)
    if login and not _LOGIN.match(login):
        raise ValueError(f"not a GitHub login: {login!r}")
    status, out = gh(
        ["issue", "view", str(number), "-R", f"{owner}/{repo}"]
        + ["--json", "state,labels,author,body,title,url"]
    )
    if status != 0:
        raise LookupError(f"{ref}: could not read the issue ({out.strip()[:200]})")
    issue = json.loads(out)
    status, out = gh(
        [
            "api",
            f"repos/{owner}/{repo}/issues/{number}/comments",
            "--paginate",
            "--jq",
            ".[] | "
            + (f'select(.user.login == "{login}") | ' if login else "")
            + '(.body | rtrimstr("\\n") | split("\\n") | last)',
        ]
    )
    if status != 0:
        # Without the markers a retry could post twice: read nothing, write nothing.
        raise LookupError(f"{ref}: could not read its comments ({out.strip()[:120]})")
    issue["comment_last_lines"] = out.splitlines()
    # Where the issue lives now (a transferred issue answers from its new repository).
    try:
        o, r, n = parse_ref(issue.get("url") or "")
        issue["ref"] = f"{o}/{r}#{n}"
    except ValueError:
        issue["ref"] = f"{owner}/{repo}#{number}"
    status, out = gh(
        ["repo", "view", issue["ref"].split("#")[0]]
        + ["--json", "visibility", "-q", ".visibility"]
    )
    issue["private"] = status == 0 and out.strip().upper() == "PRIVATE"
    status, out = gh(
        ["api", f"repos/{issue['ref'].split('#')[0]}/collaborators?affiliation=outside"]
        + ["--paginate", "--jq", "length"]
    )
    # None (unreadable, e.g. no admin right on the repository) counts as shared.
    try:
        outside = sum(int(n) for n in out.split()) if status == 0 else None
    except ValueError:
        outside = None
    issue["outside_collaborators"] = outside
    return issue


def _label_names(issue: Mapping[str, Any]) -> set[str]:
    return {
        str(lab.get("name", "")) if isinstance(lab, Mapping) else str(lab)
        for lab in issue.get("labels") or ()
    }


def refusal(
    issue: Mapping[str, Any],
    *,
    owners: Sequence[str],
    login: str,
    shared_repos: Sequence[str] = (),
) -> str:
    """Why this module must not write to *issue*, or ``""``. The five conditions.

    >>> ok = {'ref': 'me/r#1', 'state': 'OPEN', 'labels': [{'name': 'manual-task'}],
    ...       'author': {'login': 'me'}}
    >>> refusal(ok, owners=('me',), login='me')
    ''
    >>> refusal({**ok, 'state': 'CLOSED'}, owners=('me',), login='me')
    'the issue is not open'
    >>> refusal(ok, owners=('client',), login='me')
    "owner 'me' is not one this module may write to (closer.owners)"
    >>> refusal({**ok, 'author': {'login': 'someone'}}, owners=('me',), login='me')
    "filed by 'someone', not by the person's own login 'me'"
    >>> refusal({**ok, 'outside_collaborators': 2}, owners=('me',), login='me')
    'me/r is shared (2 outside collaborators): add it to closer.shared_repos to allow'
    >>> refusal({**ok, 'outside_collaborators': 2}, owners=('me',), login='me',
    ...         shared_repos=('me/r',))
    ''
    """
    return (
        _not_open(issue)
        or (
            ""
            if MANUAL_TASK_LABEL in _label_names(issue)
            else f"no `{MANUAL_TASK_LABEL}` label"
        )
        or _untrusted_owner(issue, owners)
        or _not_filed_by(issue, login)
        or _shared(issue, shared_repos)
    )


def _not_open(issue: Mapping[str, Any]) -> str:
    return (
        "" if str(issue.get("state", "")).upper() == "OPEN" else "the issue is not open"
    )


def _untrusted_owner(issue: Mapping[str, Any], owners: Sequence[str]) -> str:
    owner = str(issue.get("ref", "")).split("/", 1)[0]
    if owner not in owners:
        return f"owner {owner!r} is not one this module may write to (closer.owners)"
    return ""


def _not_filed_by(issue: Mapping[str, Any], login: str) -> str:
    author = (issue.get("author") or {}).get("login", "")
    if not login or author != login:
        return f"filed by {author!r}, not by the person's own login {login!r}"
    return ""


def _shared(issue: Mapping[str, Any], shared_repos: Sequence[str]) -> str:
    repo = str(issue.get("ref", "")).split("#", 1)[0]
    outside = issue.get("outside_collaborators", 0)
    if outside != 0 and repo not in shared_repos:
        n = "unknown" if outside is None else str(outside)
        return (
            f"{repo} is shared ({n} outside collaborators): "
            "add it to closer.shared_repos to allow"
        )
    return ""


def _marker(attempt: str) -> str:
    return f"<!-- {MARKER_PREFIX}{attempt} -->"


def _already_posted(issue: Mapping[str, Any], attempt: str) -> bool:
    lines = issue.get("comment_last_lines") or ()
    return _marker(attempt) in (line.strip() for line in lines)


def _safe(text: str) -> str:
    """Text for a comment: home paths rewritten, and withheld if it holds a credential."""
    try:
        return scrub(text)
    except CredentialFound:
        return "(withheld: it looked like it held a credential)"
    except AssertionError:
        return "(withheld: a path could not be rewritten)"


def _said(text: str, limit: int) -> str:
    r"""One short line a person or an agent wrote, as inline code: scrubbed, on one line,
    cut to *limit*, with nothing in it that Markdown or GitHub would act on (a mention, a
    comment marker, a backtick).

    >>> _said("waiting on @bob\n<!-- ol-close:x -->  `hi`", 80)
    "`waiting on @bob <!-- ol-close:x --> 'hi'`"
    >>> len(_said("x" * 900, 20))
    22
    """
    kept = "".join(
        c
        for c in _safe(text)
        if unicodedata.category(c) not in ("Cc", "Cf") or c.isspace()
    )
    line = " ".join(kept.split()).replace("`", "'")
    if len(line) > limit:
        line = line[: limit - 1] + "…"
    return f"`{line}`" if line else ""


MAX_TITLE = 120


def _title_of(issue: Mapping[str, Any]) -> str:
    r"""The issue's title as one short plain line, scrubbed (it is another person's text).

    >>> _title_of({"title": "Fix  the\nthing @bob"})
    'Fix the thing @bob'
    >>> _title_of({})
    ''
    """
    return _said(str(issue.get("title") or ""), MAX_TITLE).strip("`")


def _code(text: str) -> str:
    """*text* as Markdown code: inline when it fits, a fenced block when it spans lines.

    >>> _code("npm view x"), _code("a\\nb")
    ('`npm view x`', '\\n```\\na\\nb\\n```\\n')
    >>> _code("echo `date`")
    'echo `date`'
    """
    if "`" in text:
        return text
    return f"\n```\n{text}\n```\n" if "\n" in text else f"`{text}`"


def _comment(
    ran: str,
    outcome: str,
    *,
    source: str,
    check: str,
    status: int | None,
    attempt: str,
    code: bool = False,
    by: str = "",
    note: str = "",
    shown_note: bool = False,
    vacuous: str = "",
    fault: str = CANNOT_FAIL,
    two_commands: bool = False,
) -> str:
    """The one comment. ``vacuous`` (a check whose pass says nothing, #400) says why the task
    stays open instead of an exit status, after its ``fault``. ``code`` (the text is the real command, shown where
    nobody else reads the repository) formats the command and the check as Markdown code. ``by`` names who
    reported; ``note`` is the reason a report-only outcome gives: ``shown_note`` shows both."""
    show = _code if code else (lambda text: text)
    lines = []
    if outcome in REPORT_ONLY:
        who_ = f" by {_said(by, MAX_WHO)}" if by and shown_note else ""
        lines.append(
            f"Reported **{outcome}**{who_}: this task could not be finished. "
            "Nothing was closed."
        )
        if note and _said(note, MAX_NOTE):
            lines.append(
                f"Why: {_said(note, MAX_NOTE)}" if shown_note else f"Why: {WITHHELD}"
            )
        return "\n\n".join(lines) + "\n\n" + _marker(attempt) + "\n"
    if by:
        lines.append(f"Reported by {_said(by, MAX_WHO)}.")
    if ran:
        lines.append(
            f"Ran (owner-approved): {show(_safe(ran))}, outcome **{outcome}**."
        )
    if vacuous:
        lines.append(
            f"{fault[:1].upper()}{fault[1:]}{f' ({vacuous})' if code else ''}, "
            "so it stays open until you close it."
        )
    elif two_commands:
        lines.append(
            "Its Verify field has more than one command, so none was run. "
            "It stays open until you close it."
        )
    elif not check:
        lines.append("This task has no check, so it stays open until you close it.")
    else:
        shown = (
            "exit status unknown (it could not be run)"
            if status is None
            else f"exit status {status}"
        )
        lines.append(f"Check ({source}): {show(_safe(check))} returned {shown}.")
        lines.append(
            "Closing: the check passes."
            if status == 0
            else f"Leaving this open and marking it `{ATTEMPTED_LABEL}`: "
            "the check does not pass yet."
        )
    return "\n\n".join(lines) + "\n\n" + _marker(attempt) + "\n"


def _report_only(
    result: dict[str, Any],
    issue: Mapping[str, Any],
    outcome: str,
    *,
    by: str,
    note: str,
    attempt: str | Callable[[str], str],
    deliver: Deliver,
    dry_run: bool,
    shown: bool,
) -> dict[str, Any]:
    """A ``blocked`` or ``needs-owner`` report: one comment, nothing else is written.
    The note and ``by`` stay in the result row, whether the comment shows them (``shown``)
    or not."""
    said = f"{note or ''}{by or ''}".strip()
    left_out = "" if shown or not said else f"; {LEFT_OUT}"
    result.update(
        action="reported",
        reason=f"reported {outcome}; nothing closed{left_out}",
        note=note,
        by=by,
    )
    attempt = attempt("reported") if callable(attempt) else attempt
    body = _comment(
        "", outcome, source="", check="", status=None, attempt=attempt, by=by,
        note=note, shown_note=shown,
    )  # fmt: skip
    if dry_run:
        result["comment"] = body
    if _already_posted(issue, attempt):
        result["reason"] = f"already reported {outcome} today; nothing new posted"
    elif not dry_run:
        ok, detail = deliver.comment(issue["ref"], body)
        result["commented"] = ok
        if not ok:
            result.update(action="error", reason=f"the comment failed: {detail}")
    return result


def report(
    ref: str,
    *,
    attempt: str | Callable[[str], str],
    ran: str = "",
    ran_label: str = "",
    outcome: str = "done",
    by: str = "",
    note: str = "",
    check: str | None = None,
    check_source: str = "",
    gh: Gh = _gh_cli,
    deliver: Deliver | None = None,
    run_check: Callable[[str], PredicateOutcome] = default_run_check,
    owners: Sequence[str] | None = None,
    login: str | None = None,
    shared_repos: Sequence[str] | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Report an outcome for one manual task; close it only if its check passes.

    ``outcome`` is ``done``, ``failed`` or ``check-only`` (nothing ran; the check is run to
    see whether it is already done), or ``blocked`` / ``needs-owner`` (one comment that
    says the task could not be finished, with ``note`` as the reason; no check runs,
    nothing closes and no label is written: action ``reported``). ``by`` names who
    reported (a person, a browser agent, a script). ``ran`` is a one-line description of what ran (it is
    scrubbed before it is posted); ``ran_label`` names it without its text (``"step s3 of
    run plan p (ab12cd34)"``), and is what a comment says instead of the command and the
    check unless the repository is private and nobody else has access to it. ``check`` overrides the issue's own ``**Verify:**``
    command; ``check_source`` says where it came from (``"run plan <hash8>"``).

    ``attempt`` is the id the comment's marker carries, or a function from the decided
    action (``closed``, ``attempted``, ``no-check``) to that id.

    Returns ``{ref, action, reason, check, check_status, commented, title}`` (``title``: the issue's title as one scrubbed line, untrusted text; empty until the issue is read) where ``action`` is
    one of ``closed``, ``attempted``, ``reported`` (a blocked or needs-owner report was
    posted), ``open`` (nothing ran and the check fails: nothing written), ``no-check`` (reported in a comment when something ran; never closed),
    ``refused`` (a condition failed: nothing written) or ``error`` (``gh`` could not read
    or write: retry; the same attempt id posts no second comment). ``dry_run`` decides as usual and
    writes nothing.
    """
    deliver = deliver or GhDeliver(gh)
    result: dict[str, Any] = {
        "ref": ref,
        "action": "refused",
        "reason": "",
        "check": None,
        "check_status": None,
        "commented": False,
        "title": "",
    }
    login = _login(gh) if login is None else login
    try:
        issue = read_issue(ref, gh=gh, login=login or None)
    except ValueError as exc:  # not an issue reference, or not a login
        result["reason"] = str(exc)
        return result
    except (LookupError, json.JSONDecodeError) as exc:  # gh could not read it: retry
        result.update(action="error", reason=str(exc))
        return result
    result["title"] = _title_of(issue)
    if owners is None or shared_repos is None:
        settings = close_settings()
        owners = trusted_owners(gh=gh, settings=settings) if owners is None else owners
        shared_repos = settings.shared_repos if shared_repos is None else shared_repos
    if why := refusal(
        issue, owners=tuple(owners), login=login, shared_repos=tuple(shared_repos)
    ):
        result["reason"] = why
        return result

    if outcome in REPORT_ONLY:
        return _report_only(
            result, issue, outcome, by=by, note=note, attempt=attempt,
            deliver=deliver, dry_run=dry_run,
            shown=_sole_reader(issue, login=login, gh=gh),
        )  # fmt: skip
    own_check, own_text = parse_verify(issue.get("body") or "")
    command = (check or own_check or "").strip()
    source = check_source if check else "the issue's Verify line"
    result["check"] = command or None
    status: int | None = None
    vacuous, fault = "", CANNOT_FAIL
    if not command:
        result.update(
            action="no-check",
            reason="no check: only the person's own tap closes this task",
        )
        if names_two_commands(own_check, own_text):
            result.update(reason=f"left open: {TWO_COMMANDS}", two_commands=True)
        if not (ran and outcome in ("done", "failed")):
            return result
    else:
        if effect := write_effect(command):
            result["reason"] = f"the check writes ({effect}); a check must only read"
            return result
        if vacuity := cannot_fail(command, ref=issue.get("ref") or ref):
            vacuous, fault = vacuity.reason, vacuity.fault
            result.update(
                action="no-check",
                reason=f"left open: {fault} ({vacuous})",
                vacuous=vacuous,
            )
            if not (ran and outcome in ("done", "failed")):
                return result
    if command and not vacuous:
        status = run_check(command).status
        result["check_status"] = status
        if status != 0 and outcome == "check-only":
            result.update(
                action="open",
                reason="the check does not pass yet; nothing ran, nothing written",
            )
            return result
        passed = status == 0
        result["action"] = "closed" if passed else "attempted"
        result["reason"] = (
            "the check passes" if passed else "the check does not pass yet"
        )

    shown = _sole_reader(issue, login=login, gh=gh)
    if not shown:
        # Other people may read it: say which step ran and what the check returned,
        # never the text of either (it can carry hosts, paths and tokens).
        ran = ran_label or ("an owner-approved command" if ran else "")
        shown_check = (
            ("(the approved check)" if check else "(the issue's Verify check)")
            if command
            else ""
        )
    else:
        shown_check = command
    attempt = attempt(result["action"]) if callable(attempt) else attempt
    body = _comment(
        ran,
        outcome,
        source=source,
        check=shown_check,
        status=status,
        attempt=attempt,
        code=shown,
        vacuous=vacuous,
        fault=fault,
        two_commands=bool(result.get("two_commands")),
    )
    if dry_run:
        result["comment"] = body
        return result
    if not _already_posted(issue, attempt):
        ok, detail = deliver.comment(issue["ref"], body)
        result["commented"] = ok
        if not ok:
            result.update(action="error", reason=f"the comment failed: {detail}")
            return result
    labels = _label_names(issue)
    if result["action"] == "closed":
        ok, detail = deliver.close(issue["ref"])
        if not ok:
            result.update(
                action="error",
                reason=f"the close failed after the comment was posted: {detail}",
            )
            return result
        if ATTEMPTED_LABEL in labels:
            deliver.label(issue["ref"], ATTEMPTED_LABEL, add=False)
    elif result["action"] == "attempted" and ATTEMPTED_LABEL not in labels:
        ok, detail = deliver.label(issue["ref"], ATTEMPTED_LABEL, add=True)
        if not ok:
            result["reason"] += (
                f" (the `{ATTEMPTED_LABEL}` label could not be added: {detail[:120]})"
            )
    return result


def task_done(
    ref: str,
    *,
    outcome: str = "done",
    by: str = "",
    note: str = "",
    gh: Gh = _gh_cli,
    deliver: Deliver | None = None,
    run_check: Callable[[str], PredicateOutcome] = default_run_check,
    owners: Sequence[str] | None = None,
    login: str | None = None,
    shared_repos: Sequence[str] | None = None,
    now: datetime | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """The person says a manual task is done (``ol done <task>``): close it only if its check passes.

    ADR-015 §1: the report is a hint and the issue's ``**Verify:**`` check is the
    evidence. A pass posts one comment naming the check and closes; a fail posts one
    comment and marks the issue ``attempted``; with no check nothing is written (only
    the person's own close ends such a task). Every condition of :func:`refusal` holds as
    for any other report.

    The attempt id is the UTC day and the outcome, so repeating the same report on the
    same day posts nothing new, while a pass after a fail still says so. Only markers on
    the person's own comments count (:func:`read_issue`), so nobody else can silence one.

    ``outcome="blocked"`` or ``"needs-owner"`` (with ``note`` saying why and ``by`` who
    reports) is the other report: "I could not finish this", on the record. It posts one
    comment, runs no check and closes nothing, so a report that something is stuck can never
    end a task (and ``done`` still closes only on a passing check, whoever reports it). The attempt id carries the outcome, so the same report on the same
    day posts once.

    Returns :func:`report`'s record, with ``kind: "task"``.
    """
    if outcome not in ("done", *REPORT_ONLY):
        raise ValueError(f"outcome {outcome!r}: one of done, {', '.join(REPORT_ONLY)}")
    if owners is None or login is None or shared_repos is None:
        o, lg, sh = who(gh=gh)
        owners = o if owners is None else owners
        login = lg if login is None else login
        shared_repos = sh if shared_repos is None else shared_repos
    day = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    row = report(
        ref,
        attempt=lambda action: (
            f"done-{day:%Y%m%d}-{action}"
            if outcome == "done"
            else f"report-{day:%Y%m%d}-{outcome}"
        ),
        outcome=outcome,
        by=by,
        note=note,
        gh=gh,
        deliver=deliver,
        run_check=run_check,
        owners=owners,
        login=login,
        shared_repos=shared_repos,
        dry_run=dry_run,
    )
    said = row.get("vacuous") or row.get("two_commands")
    if row["action"] == "no-check" and not said:
        row["reason"] = (
            "no Verify check, so a report cannot close it: close it yourself if it is done"
        )
    return {**row, "kind": "task"}


# --------------------------------------------------------------- 'check it' (#257)


def _checker_text(text: str, limit: int) -> str:
    """A checker's note or proposal as inline code: :func:`_said` (which drops invisible
    characters first), then any comment opener broken so it can never read as a marker.

    >>> _checker_text("ok <!\u200b-- x", 80)
    '`ok < !-- x`'
    """
    return _said(text, limit).replace("<!--", "< !--")


#: What ``--by`` may say: a short name, never a free sentence (it is shown on the issue).
_BY = re.compile(r"^[\w.@-]{1,40}$")


#: The most a check's note or proposal may say in the comment.
MAX_PROPOSAL = 1000


def _check_comment(
    verdict: str,
    *,
    at: datetime,
    by: str,
    note: str,
    proposal: str,
    shown: bool,
    ref: str,
) -> str:
    from openloops.checks import PROPOSALS, VERDICTS, marker, note_digest

    who_ = f" by `{by}`" if by and shown else ""
    lines = [f"Checked{who_}: **{VERDICTS[verdict]}**."]
    if note.strip():
        lines.append(f"Why: {_checker_text(note, MAX_NOTE) if shown else WITHHELD}")
    if verdict in PROPOSALS:
        what = {
            "done": f"close it: `ol done {ref}` closes it when its check passes",
            "not-needed": "close it as not planned (yourself: a check never closes)",
            "needs-edit": "edit the task",
        }[verdict]
        lines.append(f"Proposed: {what}.")
        if proposal.strip():
            lines.append(
                f"Proposal: {_checker_text(proposal, MAX_PROPOSAL) if shown else WITHHELD}"
            )
        lines.append("Nothing was closed or edited: this is a proposal for you.")
    n = note_digest(verdict, note, proposal)
    return "\n\n".join(lines) + "\n\n" + marker(verdict, at=at, n=n) + "\n"


def record_check(
    ref: str,
    verdict: str,
    *,
    note: str = "",
    proposal: str = "",
    by: str = "",
    gh: Gh = _gh_cli,
    deliver: Deliver | None = None,
    owners: Sequence[str] | None = None,
    login: str | None = None,
    shared_repos: Sequence[str] | None = None,
    now: datetime | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Record a check of owed task *ref* (#257): one comment ending in the
    ``openloops-check`` marker (:mod:`openloops.checks`), and nothing else.

    It never closes, edits or labels: a ``done``, ``not-needed`` or ``needs-edit`` verdict
    is written as a proposal. Every condition of :func:`refusal` holds, as for a report.
    The note and the proposal are scrubbed, capped, put in inline code, and withheld
    unless the repository is private and nobody else has access to it (the result row keeps
    them, for the person). ``by`` is a short name (letters, digits, ``.@-``), shown only there.
    Posting again when the newest check already says the same verdict, the same note, the
    same UTC day, posts nothing (only the person's own comments are read, so nobody else
    can silence or fake one); a different verdict or note in between is a new check, and
    so is one after the issue changed (edited, renamed or reopened): the last one is then
    about an earlier state of it.

    Returns ``{ref, verdict, action, reason, title, proposal, proposal_text, commented,
    note, by}`` (``proposal``: whether the verdict proposes something): ``action`` is
    ``recorded``, ``already-recorded``, ``would-record`` (dry run), ``refused`` or
    ``error`` (``gh`` failed: retry).
    """
    from openloops.checks import (
        PROPOSALS,
        VERDICTS,
        newest,
        note_digest,
        read_changed_at,
        read_checks,
    )

    if verdict not in VERDICTS:
        raise ValueError(f"verdict {verdict!r}: one of {', '.join(VERDICTS)}")
    if by and not _BY.match(by):
        raise ValueError(f"--by is a short name (letters, digits, .@-), not {by!r}")
    at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    result: dict[str, Any] = {
        "ref": ref,
        "verdict": verdict,
        "action": "refused",
        "reason": "",
        "title": "",
        "proposal": verdict in PROPOSALS,
        "proposal_text": proposal,
        "commented": False,
        "note": note,
        "by": by,
    }
    deliver = deliver or GhDeliver(gh)
    login = _login(gh) if login is None else login
    try:
        issue = read_issue(ref, gh=gh, login=login or None)
    except ValueError as exc:
        result["reason"] = str(exc)
        return result
    except (LookupError, json.JSONDecodeError) as exc:
        result.update(action="error", reason=str(exc))
        return result
    result["title"] = _title_of(issue)
    if owners is None or shared_repos is None:
        settings = close_settings()
        owners = trusted_owners(gh=gh, settings=settings) if owners is None else owners
        shared_repos = settings.shared_repos if shared_repos is None else shared_repos
    if why := refusal(
        issue, owners=tuple(owners), login=login, shared_repos=tuple(shared_repos)
    ):
        result["reason"] = why
        return result
    try:
        last = newest(read_checks(issue["ref"], login=login, gh=gh))
        repeats = (
            last
            and last["verdict"] == verdict
            and last["at"].date() == at.date()
            and last["n"] == note_digest(verdict, note, proposal)
        )
        changed = read_changed_at(issue["ref"], gh=gh) if repeats else None
    except LookupError as exc:  # without these reads a retry could post twice
        result.update(action="error", reason=str(exc))
        return result
    if repeats and not (changed and changed >= last["at"]):
        result.update(
            action="already-recorded",
            reason=f"already checked {verdict} today, with this note; nothing new posted",
        )
        return result
    shown = _sole_reader(issue, login=login, gh=gh)
    body = _check_comment(
        verdict, at=at, by=by, note=note, proposal=proposal, shown=shown, ref=issue["ref"],
    )  # fmt: skip
    said = by or note.strip() or (verdict in PROPOSALS and proposal.strip())
    left_out = "" if shown or not said else f"; {LEFT_OUT}"
    if dry_run:
        result.update(action="would-record", reason=f"dry run{left_out}", comment=body)
        return result
    ok, detail = deliver.comment(issue["ref"], body)
    result["commented"] = ok
    if ok:
        result.update(action="recorded", reason=f"checked: {verdict}{left_out}")
    else:
        result.update(action="error", reason=f"the comment failed: {detail}")
    return result


# ------------------------------------------------------------- recorded decisions (#112)

#: A batch's marker name: what makes posting it again a no-op.
_DECISION_BATCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
DECISION_MARKER_PREFIX = "openloops-decision "
#: How a decision reads on a private repository nobody else has access to
#: (``{decision}``, ``{next}``).
DFLT_DECISION_PRIVATE = "**Decision recorded:** {decision}\n\n**Next:** {next}"
#: How it reads on any other repository: a neutral line that names no decision and no
#: rationale (other people read it), unless the item brings its own ``public`` text. All
#: text passes through :func:`openloops.egress.scrub`; a credential withholds it.
DFLT_DECISION_PUBLIC = (
    "A decision on this issue was recorded; it is followed up elsewhere."
)
#: The longest a decision, its next step or its public line may be, in characters.
MAX_DECISION_TEXT = 2000


def decision_refusal(
    issue: Mapping[str, Any], *, owners: Sequence[str], shared_repos: Sequence[str] = ()
) -> str:
    """Why a decision must not be recorded on *issue*, or ``""``: it must be open, in a
    trusted owner's repository that is not shared (as :func:`refusal`, without the
    manual-task and author conditions: a decision is recorded where it was asked).

    >>> ok = {'ref': 'me/r#1', 'state': 'OPEN', 'outside_collaborators': 0}
    >>> decision_refusal(ok, owners=('me',))
    ''
    >>> decision_refusal({**ok, 'state': 'CLOSED'}, owners=('me',))
    'the issue is not open'
    >>> decision_refusal({**ok, 'outside_collaborators': None}, owners=('me',))
    'me/r is shared (unknown outside collaborators): add it to closer.shared_repos to allow'
    """
    return (
        _not_open(issue)
        or _untrusted_owner(issue, owners)
        or _shared(issue, shared_repos)
    )


def _plain(text: str, *, lines: bool = False) -> str:
    r"""Someone's text for a comment: no control or format characters, no live mention,
    no comment marker, cut to :data:`MAX_DECISION_TEXT`; one line unless *lines*.

    >>> _plain("ask @bob\u202e <!-- x -->\nnow")
    'ask `@bob` &lt;!-- x --> now'
    >>> _plain("a\n\nb", lines=True)
    'a\n\nb'
    """
    kept = "".join(
        c
        for c in str(text or "")
        if unicodedata.category(c) not in ("Cc", "Cf") or c in "\n "
    )
    rows = kept.split("\n") if lines else [kept]
    out = "\n".join(" ".join(row.split()) for row in rows).strip()
    out = _MENTION.sub(r"`\1`", out.replace("<!--", "&lt;!--"))
    if len(out) > MAX_DECISION_TEXT:
        out = out[: MAX_DECISION_TEXT - 1] + "…"
    return out


#: A GitHub @mention (not an email address): put in code so it notifies nobody.
_MENTION = re.compile(r"(?<![\w`])(@[A-Za-z0-9][A-Za-z0-9-]*(?:/[\w.-]+)?)")


def _decision_comment(
    item: Mapping[str, Any], *, batch: str, shown: bool, template: str
) -> str:
    decision = _plain(item.get("decision"))
    after = _plain(item.get("next")) or "nothing more on this issue"
    own = item.get("public")
    text = (
        _plain(own, lines=True)
        if (not shown and isinstance(own, str) and own.strip())
        else template.format(decision=decision, next=after)
    )
    try:
        text = scrub(text)
    except CredentialFound as exc:
        raise ValueError("the decision text looks like it holds a credential") from exc
    except AssertionError as exc:
        raise ValueError("a path in the decision text could not be rewritten") from exc
    return f"{text}\n\n<!-- {DECISION_MARKER_PREFIX}{batch} -->\n"


def record_decisions(
    items: Sequence[Mapping[str, Any]],
    *,
    batch: str,
    template_private: str = DFLT_DECISION_PRIVATE,
    template_public: str = DFLT_DECISION_PUBLIC,
    gh: Gh = _gh_cli,
    deliver: Deliver | None = None,
    owners: Sequence[str] | None = None,
    login: str | None = None,
    shared_repos: Sequence[str] | None = None,
    dry_run: bool = False,
) -> list[dict[str, Any]]:
    """Record each accepted decision on its issue: one comment, once per *batch* (#112).

    *items* are ``{id: "owner/repo#N", decision, next, public?}`` (``decision_line`` is read
    as ``decision``). ``template_private`` is for a private repository nobody else has
    access to; anywhere else the text is ``template_public``, or the item's ``public``. A
    comment by your own login ending with this batch's marker means it was
    posted already: a retried batch posts nothing twice. Returns one row per item:
    ``{id, action, reason, decision?, next?, comment?}`` with ``action`` ``posted``, ``would-post`` (dry run,
    with the text), ``skipped`` (closed, refused, already recorded, no decision) or
    ``error`` (``gh`` failed: retry the batch).
    """
    if not _DECISION_BATCH.match(batch or ""):
        raise ValueError(f"a batch name is letters, digits and ._- (not {batch!r})")
    for name, template in (("private", template_private), ("public", template_public)):
        try:
            template.format(decision="", next="")
        except (KeyError, IndexError, ValueError) as exc:
            raise ValueError(
                f"the {name} template may use {{decision}} and {{next}} only ({exc})"
            ) from exc
    deliver = deliver or GhDeliver(gh)
    login = _login(gh) if login is None else login
    if owners is None or shared_repos is None:
        settings = close_settings()
        owners = trusted_owners(gh=gh, settings=settings) if owners is None else owners
        shared_repos = settings.shared_repos if shared_repos is None else shared_repos
    marker = f"<!-- {DECISION_MARKER_PREFIX}{batch} -->"
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in items:
        item = dict(raw) if isinstance(raw, Mapping) else {}
        if "decision" not in item and "decision_line" in item:
            item["decision"] = item["decision_line"]
        row: dict[str, Any] = {"id": str(item.get("id") or ""), "action": "skipped"}
        rows.append(row)
        if not str(item.get("decision") or "").strip():
            row["reason"] = "no decision given"
            continue
        if row["id"] in seen:
            row["reason"] = "the same issue twice in this batch"
            continue
        seen.add(row["id"])
        if not login:  # without it anyone's marker would silence the decision
            row.update(action="error", reason="no gh login: run `gh auth login`")
            continue
        try:
            issue = read_issue(row["id"], gh=gh, login=login)
        except ValueError as exc:
            row["reason"] = str(exc)
            continue
        except (LookupError, json.JSONDecodeError) as exc:
            row.update(action="error", reason=str(exc))
            continue
        if why := decision_refusal(
            issue, owners=tuple(owners), shared_repos=tuple(shared_repos)
        ):
            row["reason"] = why
            continue
        if marker in (line.strip() for line in issue.get("comment_last_lines") or ()):
            row["reason"] = "already recorded in this batch"
            continue
        shown = _sole_reader(issue, login=login, gh=gh)
        try:
            body = _decision_comment(
                item,
                batch=batch,
                shown=shown,
                template=template_private if shown else template_public,
            )
        except ValueError as exc:
            row["reason"] = str(exc)
            continue
        own = isinstance(line := item.get("public"), str) and line.strip()
        told = shown or ("{decision}" in template_public and not own)
        left_out = "" if told else f"; {LEFT_OUT}"
        row.update(decision=item["decision"], next=item.get("next") or "")
        if dry_run:
            row.update(action="would-post", reason=f"dry run{left_out}", comment=body)
            continue
        ok, detail = deliver.comment(issue["ref"], body)
        row.update(
            action="posted" if ok else "error",
            reason=f"recorded{left_out}" if ok else f"the comment failed: {detail}",
        )
    return rows


# ------------------------------------------------------- repaired bodies (ADR-024)


def _kept_lines(text: str) -> tuple[list[str], list[bool]]:
    """The stripped, non-empty lines of *text* and, for each, whether a repair may replace
    it: a ``**Run it:**`` section naming ``ol runbook-issue`` (its field line, command
    block and fallback line), the marker alone on its line, outside fenced code, or the
    opening fence of a command block that names no language (the repair tags it ``bash``;
    nothing else: the owner's own text always survives)."""
    from openloops.obligations import run_sections, untagged_command_fences
    from openloops.task_lint import marker_lines

    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    markers = set(marker_lines(lines))
    runs = {i for s in run_sections("\n".join(lines)) if s["refs"]
            for i in range(s["start"], s["end"])}  # fmt: skip
    runs |= set(untagged_command_fences(text))
    out, free = [], []
    for i, ln in enumerate(lines):
        if not ln.strip():
            continue
        out.append(ln.strip())
        free.append(i in markers or i in runs)
    return out, free


def _additive(old: str, new: str) -> str:
    """Why *new* is not an additive repair of *old*, or ``""``: every old line survives
    (as a multiset) except a ``**Run it:**`` line naming ``ol runbook-issue`` and the
    marker, and the marker, if any, is last."""
    from collections import Counter

    from openloops.task_lint import marker_lines

    old_lines, old_free = _kept_lines(old)
    new_lines, new_free = _kept_lines(new)
    need = Counter(ln for ln, free in zip(old_lines, old_free) if not free)
    kept = Counter(ln for ln, free in zip(new_lines, new_free) if not free)
    lost = sum((need - kept).values())
    if lost:
        return f"the repair would drop {lost} line(s) of the body"
    had_marker = bool(marker_lines(old.replace("\r\n", "\n").split("\n")))
    nl = new.replace("\r\n", "\n").split("\n")
    last = max((i for i, ln in enumerate(nl) if ln.strip()), default=-1)
    if had_marker and last not in marker_lines(nl):
        return "the marker is not last"
    return ""


def _receipt(row: Mapping[str, Any], *, before: str, after: str) -> None:
    """One local line per write (ref, codes, hash before and after): best effort."""
    import hashlib

    from openloops.store import state_dir

    def digest(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]

    line = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ref": row["ref"],
        "applied": row["applied"],
        "before": digest(before),
        "after": digest(after),
    }
    try:
        path = state_dir() / "task-lint-receipts.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(line) + "\n")
    except OSError:
        pass


def repair_body(
    ref: str,
    *,
    gh: Gh = _gh_cli,
    deliver: Deliver | None = None,
    owners: Sequence[str] | None = None,
    login: str | None = None,
    shared_repos: Sequence[str] | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Repair manual task *ref*'s body in place (ADR-024; ``ol task-lint REF --fix``).

    The new body is :func:`openloops.task_lint.repair_task` applied to the body read now,
    and nothing else: there is no ``body=`` or ``text=`` argument, so no hook, sweep or
    agent can put words into an issue through it. It is additive (:func:`_additive` is
    checked at run time), idempotent (an unchanged body writes nothing), keeps the
    ``<!-- needs-human -->`` marker last, posts no comment, and refuses when the added text
    changes under :func:`openloops.egress.scrub`. Every condition of :func:`refusal` holds.
    The body is read again just before the write; if it changed meanwhile, nothing is written.

    Then the task labels (:data:`openloops.task_body.LABELS`) the (repaired) body gives
    (:func:`openloops.task_body.labels_of`) and the issue lacks are added, a missing one
    made in the repository first, so GitHub, ``ge`` and a label search see the same kind
    of task as the board. Add-only, but for ``do/run``: it gives way to ``do/hands``
    (:data:`openloops.task_body.GIVES_WAY_TO`), so it is removed, and named in
    ``labels_swapped``, when the body gives ``do/hands``, and not added beside a
    ``do/hands`` a person gave. Any other task label the body does not give is left and
    named in ``labels_extra``.

    Returns ``{ref, action, reason, applied, left, labels_added, labels_swapped,
    labels_extra}`` (and ``labels_error`` when a label could not be moved): ``action`` is
    ``repaired``, ``would-repair`` (dry run), ``unchanged``, ``refused`` or ``error``.
    """
    from openloops.browser_text import lf
    from openloops.task_lint import repair_task

    result: dict[str, Any] = {
        "ref": ref, "action": "refused", "reason": "", "applied": [], "left": [],
        "labels_added": [], "labels_swapped": [], "labels_extra": [],
    }  # fmt: skip
    deliver = deliver or GhDeliver(gh)
    if owners is None or login is None or shared_repos is None:
        o, lg, sh = who(gh=gh)
        owners = o if owners is None else owners
        login = lg if login is None else login
        shared_repos = sh if shared_repos is None else shared_repos
    try:
        issue = read_issue(ref, gh=gh)
    except ValueError as exc:
        result["reason"] = str(exc)
        return result
    except (LookupError, json.JSONDecodeError) as exc:
        result.update(action="error", reason=str(exc))
        return result
    result["ref"] = issue["ref"]
    if why := refusal(
        issue, owners=tuple(owners), login=login, shared_repos=tuple(shared_repos)
    ):
        result["reason"] = why
        return result
    old = str(issue.get("body") or "")
    fixed = repair_task(old, issue["ref"], title=_title_of(issue))
    result.update(applied=list(fixed.applied), left=list(fixed.left))
    if not fixed.applied or fixed.body == old:
        result.update(action="unchanged", reason="nothing to repair on its own")
        return _sync_task_labels(result, issue, old, deliver=deliver, dry_run=dry_run)
    if why := _additive(old, fixed.body):
        result.update(action="refused", reason=why)
        return result
    from collections import Counter

    spare = Counter(ln.strip() for ln in old.split("\n"))
    fresh = []
    for ln in fixed.body.split("\n"):
        if ln.strip() and spare[ln.strip()] > 0:
            spare[ln.strip()] -= 1
        elif ln.strip():
            fresh.append(ln)
    added = "\n".join(fresh)
    try:
        if scrub(added) != added:
            result.update(reason="the added text changes under the egress scrub")
            return result
    except CredentialFound:
        result.update(reason="the added text looks like it holds a credential")
        return result
    if dry_run:
        result.update(action="would-repair", reason="dry run")
        return _sync_task_labels(
            result, issue, fixed.body, deliver=deliver, dry_run=True
        )
    status, out = gh(
        ["issue", "view", str(parse_ref(ref)[2]), "-R", "/".join(parse_ref(ref)[:2])]
        + ["--json", "body", "--jq", ".body"]
    )
    # A body saved in the web editor has CRLF line ends. This read is text, where they
    # become LF, and the first was JSON, where they stay: compare them made equal.
    if status != 0 or lf(out).rstrip("\n") != lf(old).rstrip("\n"):
        result.update(
            action="error",
            reason="the body changed (or could not be read) meanwhile: nothing written",
        )
        return result
    ok, detail = deliver.edit_body(issue["ref"], fixed.body)
    if not ok:
        result.update(action="error", reason=f"the edit failed: {detail}")
        return result
    result.update(action="repaired", reason="repaired: " + ", ".join(fixed.applied))
    _receipt(result, before=old, after=fixed.body)
    return _sync_task_labels(
        result, issue, fixed.body, deliver=deliver, dry_run=dry_run
    )


def _sync_task_labels(
    result: dict[str, Any], issue: Mapping[str, Any], body: str, *, deliver: Deliver,
    dry_run: bool,
) -> dict[str, Any]:  # fmt: skip
    """Add the task labels *body* gives that *issue* lacks; record them in *result*.

    Add-only (ADR-024 §2 as amended): a task label the body does not give stays, since
    a person may have put it there on purpose; it is reported in ``labels_extra``. The
    exception is ``do/run``, which gives way to ``do/hands``: it is removed when the body
    gives ``do/hands``, after that one is on the issue, and reported in
    ``labels_swapped``; beside a ``do/hands`` only a person gave, it is not added. A
    failure is ``labels_error``, never a change of ``action``: the body step's outcome
    stands.
    """
    from openloops.task_body import GIVES_WAY_TO, LABEL_COLORS, LABEL_DESCRIPTIONS
    from openloops.task_body import LABELS, labels_of, parse_task_body

    want = set(labels_of(parse_task_body(body)))
    have = {n.casefold() for n in _label_names(issue)} & set(LABELS)
    held = {n for n, other in GIVES_WAY_TO.items() if other in have - want}
    add = sorted(want - have - held)
    stale = {n: o for n, o in GIVES_WAY_TO.items() if n in have and o in want}
    result.update(
        labels_added=add,
        labels_swapped=sorted(stale),
        labels_extra=sorted(have - want - set(stale)),
    )
    if not (add or stale):
        return result
    if dry_run:
        if result["action"] == "unchanged":
            result.update(action="would-repair", reason="dry run: labels")
        return result
    ensure = getattr(deliver, "ensure_label", None)
    failed = []
    for name in add:
        ok, detail = deliver.label(issue["ref"], name, add=True)
        if not ok and ensure is not None:
            ensure(issue["ref"], name, color=LABEL_COLORS.get(name.split("/")[0], "ededed"),
                   description=LABEL_DESCRIPTIONS.get(name, ""))  # fmt: skip
            ok, detail = deliver.label(issue["ref"], name, add=True)
        if not ok:
            failed.append(f"+{name}: {detail}")
    if failed:
        result["labels_added"] = [
            n for n in add if not any(f.startswith(f"+{n}:") for f in failed)
        ]
    # The right one first: an issue is never left with neither.
    result["labels_swapped"] = []
    for name in sorted(n for n, right in stale.items()
                       if right in have or right in result["labels_added"]):  # fmt: skip
        ok, detail = deliver.label(issue["ref"], name, add=False)
        if ok:
            result["labels_swapped"].append(name)
        else:
            failed.append(f"-{name}: {detail}")
    if failed:
        result["labels_error"] = "; ".join(failed)[:300]
    moved = [f"+{n}" for n in result["labels_added"]]
    moved += [f"-{n}" for n in result["labels_swapped"]]
    if moved and result["action"] == "unchanged":
        result.update(action="repaired", reason="labels: " + ", ".join(moved))
    return result


# ------------------------------------------------------------------ the icebox (ADR-027)


def _icebox_comment(
    *,
    until: Any,
    at: datetime,
    why: str,
    thawed: bool,
    shown: bool,
    ref: str,
) -> str:
    """The comment that puts an issue in the icebox (or takes it out), marker last.

    Unless ``shown`` (:func:`_sole_reader`) the text is neutral: a date, no reason
    and nothing about the person's tools."""
    from openloops.icebox import marker

    if not shown:
        head = "Thawed." if thawed else f"Put off until {until.isoformat()}; kept open."
    elif thawed:
        head = "**Thawed:** back in the lists (open loops, the board, Needs me)."
    else:
        head = (
            f"**Iceboxed** until {until.isoformat()}: kept open, and left out of open "
            "loops, the board and Needs me until then. The weekly review brings it back "
            f"on that date. `ol thaw {ref}` brings it back sooner."
        )
    lines = [head]
    note = _said(why, MAX_NOTE) if why and shown else ""
    if note:
        lines += ["", f"Why: {_code(note)}"]
    return "\n".join(lines) + "\n\n" + marker(until=until, at=at, thawed=thawed)


def icebox_issue(
    ref: str,
    *,
    until: Any = None,
    why: str = "",
    thaw: bool = False,
    gh: Gh = _gh_cli,
    deliver: Deliver | None = None,
    owners: Sequence[str] | None = None,
    login: str | None = None,
    shared_repos: Sequence[str] | None = None,
    now: datetime | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Put the open issue *ref* in the icebox until *until* (a date or a span such as
    ``90d``, ``3m``; none: 90 days), or take it out (``thaw=True``). ADR-027.

    Two writes: the ``icebox`` label (added, or removed on a thaw; made in the repository
    first when it has none), then one comment whose last line is the
    ``openloops-icebox`` marker with the revisit date. It never closes or edits the
    issue. As :func:`decision_refusal`: the issue must be open, in a trusted owner's
    repository that is not shared. Iceboxing again until the same date, or thawing an
    issue that is not iceboxed, writes nothing.

    The reason (``why``) is written only on a private repository nobody but the person
    can read (no other collaborator or member); elsewhere it stays in the result row.

    Returns ``{ref, action, reason, title, until, was_until, why, why_shown}``: ``action`` is
    ``iceboxed``, ``thawed``, ``already``, ``would-icebox``/``would-thaw`` (dry run),
    ``refused`` or ``error``; ``was_until`` is the date the newest marker held."""
    from openloops.icebox import (
        ICEBOX_LABEL,
        LABEL_COLOR,
        LABEL_DESCRIPTION,
        is_iceboxed,
        newest,
        parse_marker,
        parse_until,
    )

    at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    result: dict[str, Any] = {"ref": ref, "action": "refused", "reason": "", "title": "",
                              "until": None, "was_until": None, "why": why, "why_shown": False}  # fmt: skip
    deliver = deliver or GhDeliver(gh)
    login = _login(gh) if login is None else login
    try:  # "today" is the person's own day, not UTC's
        until_date = None if thaw else parse_until(until, today=at.astimezone().date())
    except ValueError as exc:
        result["reason"] = str(exc)
        return result
    try:
        issue = read_issue(ref, gh=gh, login=login or None)
    except ValueError as exc:
        result["reason"] = str(exc)
        return result
    except (LookupError, json.JSONDecodeError) as exc:
        result.update(action="error", reason=str(exc))
        return result
    result.update(title=_title_of(issue), ref=issue["ref"])
    if owners is None or shared_repos is None:
        settings = close_settings()
        owners = trusted_owners(gh=gh, settings=settings) if owners is None else owners
        shared_repos = settings.shared_repos if shared_repos is None else shared_repos
    if why_not := decision_refusal(
        issue, owners=tuple(owners), shared_repos=tuple(shared_repos)
    ):
        result["reason"] = why_not
        return result
    labelled = is_iceboxed(issue.get("labels") or [])
    last = newest(
        [
            m
            for line in issue.get("comment_last_lines") or []
            if (m := parse_marker(line))
        ]
    )
    if last and not last["thawed"] and last["until"]:
        result["was_until"] = str(last["until"])
    if thaw and not labelled:
        result.update(action="already", reason="not in the icebox")
        return result
    if (
        not thaw
        and labelled
        and last
        and not last["thawed"]
        and last["until"] == until_date
    ):
        result.update(
            action="already",
            reason=f"already iceboxed until {until_date}",
            until=str(until_date),
        )
        return result
    result["until"] = str(until_date) if until_date else None
    shown = _sole_reader(issue, login=login, gh=gh)
    result["why_shown"] = bool(why) and shown
    left_out = f"; {LEFT_OUT}" if (why or "").strip() and not shown else ""
    body = _icebox_comment(
        until=until_date, at=at, why=why, thawed=thaw, shown=shown,
        ref=issue["ref"],
    )  # fmt: skip
    if dry_run:
        result.update(
            action="would-thaw" if thaw else "would-icebox",
            reason=f"dry run{left_out}",
            comment=body,
        )
        return result
    if thaw or not labelled:
        ok, detail = deliver.label(issue["ref"], ICEBOX_LABEL, add=not thaw)
        if not ok and not thaw:  # the repository may not have the label yet
            repo = issue["ref"].split("#")[0]
            gh(
                [
                    "label",
                    "create",
                    ICEBOX_LABEL,
                    "-R",
                    repo,
                    "--color",
                    LABEL_COLOR,
                    "--description",
                    LABEL_DESCRIPTION,
                ]
            )  # fmt: skip (fails harmlessly if it exists)
            ok, detail = deliver.label(issue["ref"], ICEBOX_LABEL, add=True)
        if not ok:
            result.update(action="error", reason=f"the label failed: {detail}")
            return result
    ok, detail = deliver.comment(issue["ref"], body)
    if not ok:
        result.update(action="error", reason=f"the comment failed: {detail}")
        return result
    if thaw:
        result.update(action="thawed", reason=f"back in the lists{left_out}")
    else:
        result.update(
            action="iceboxed", reason=f"iceboxed until {until_date}{left_out}"
        )
    return result
