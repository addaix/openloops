"""The one module that writes to GitHub: a manual task closes on its passing check.

ADR-015 §4. Everything else in openloops reads. This module may, for one issue at a
time, post **one comment**, **close** the issue, and add or remove the ``attempted``
label, and only when all four conditions hold (:func:`refusal`):

1. the issue is open;
2. it carries the ``manual-task`` label;
3. its repository's owner is one the person configured as trusted
   (``OPENLOOPS_CLOSE_OWNERS``; unset means the ``gh`` login alone, so a client's or a
   team's tracker is never written to unless named);
4. it was filed under the person's own ``gh`` login.

A close needs a **passing check**: a read-only command (``write_effect`` finds nothing)
whose exit status is 0. The check is the issue's ``**Verify:**`` field, or one the owner
approved with a run plan (ADR-018). A report alone ("I ran it") never closes; a model's
reading of an output never closes. With no check, nothing is closed: only the person's
own tap does that. A run with no check is still reported in one comment.

Every comment ends with a hidden marker carrying the attempt id, so a retry never posts
twice. Comments say what ran and what the check returned; they never carry command
output, and their text goes through :func:`openloops.egress.scrub` first (an issue in a
public repository is public).

Nothing in the core imports this module: ``import openloops`` still reaches no network
and writes nothing. Its callers are the run-plan executor (:mod:`openloops.runbook_run`)
and, later, ``ol do`` (ADR-015 §2).

Two seams (ADR-015's table): ``gh=`` reads, ``(args, *, input=None) -> (status, stdout)``;
``deliver=`` writes, a :class:`Deliver` (default :class:`GhDeliver`, the ``gh`` CLI the
person already authenticated; a spool or the board store can take its place).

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
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Protocol

from openloops.egress import CredentialFound, scrub
from openloops.obligations import PredicateOutcome, default_run_check, parse_verify
from openloops.predicate_safety import write_effect
from openloops.runbook import parse_ref

__all__ = [
    "MANUAL_TASK_LABEL",
    "ATTEMPTED_LABEL",
    "CLOSE_OWNERS_ENV",
    "Deliver",
    "GhDeliver",
    "read_issue",
    "refusal",
    "report",
    "trusted_owners",
    "who",
]

MANUAL_TASK_LABEL = "manual-task"
ATTEMPTED_LABEL = "attempted"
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

    def comment(self, ref: str, body: str) -> tuple[bool, str]: ...
    def close(self, ref: str) -> tuple[bool, str]: ...
    def label(self, ref: str, name: str, *, add: bool) -> tuple[bool, str]: ...


class GhDeliver:
    """The default :class:`Deliver`: the ``gh`` CLI, one call per write."""

    def __init__(self, gh: Gh = _gh_cli):
        self.gh = gh

    def _repo(self, ref: str) -> tuple[str, str]:
        owner, repo, number = parse_ref(ref)
        return f"{owner}/{repo}", str(number)

    def comment(self, ref: str, body: str) -> tuple[bool, str]:
        repo, number = self._repo(ref)
        status, out = self.gh(
            ["issue", "comment", number, "-R", repo, "--body-file", "-"], input=body
        )
        return status == 0, out.strip()[:200]

    def close(self, ref: str) -> tuple[bool, str]:
        repo, number = self._repo(ref)
        status, out = self.gh(
            ["issue", "close", number, "-R", repo, "--reason", "completed"]
        )
        return status == 0, out.strip()[:200]

    def label(self, ref: str, name: str, *, add: bool) -> tuple[bool, str]:
        repo, number = self._repo(ref)
        flag = "--add-label" if add else "--remove-label"
        status, out = self.gh(["issue", "edit", number, "-R", repo, flag, name])
        return status == 0, out.strip()[:200]


def _login(gh: Gh) -> str:
    status, out = gh(["api", "user", "--jq", ".login"])
    return out.strip() if status == 0 else ""


def trusted_owners(
    *, gh: Gh = _gh_cli, environ: Mapping[str, str] = os.environ
) -> tuple[str, ...]:
    """Whose trackers this module may write to: ``OPENLOOPS_CLOSE_OWNERS``, else the login.

    >>> trusted_owners(environ={'OPENLOOPS_CLOSE_OWNERS': 'acme, widgets'})
    ('acme', 'widgets')
    >>> trusted_owners(gh=lambda args, **kw: (0, 'me\\n'), environ={})
    ('me',)
    """
    raw = environ.get(CLOSE_OWNERS_ENV, "")
    named = tuple(p for p in re.split(r"[,\s]+", raw) if p)
    if named:
        return named
    login = _login(gh)
    return (login,) if login else ()


def who(*, gh: Gh = _gh_cli) -> tuple[tuple[str, ...], str]:
    """``(trusted owners, login)``, resolved once; a run passes them to every report."""
    login = _login(gh)
    return trusted_owners(gh=lambda *a, **k: (0 if login else 1, login)), login


def read_issue(ref: str, *, gh: Gh = _gh_cli) -> dict[str, Any]:
    """The issue's state, labels, author and body, plus its comments' last lines.

    Only each comment's last line is read (where the marker lives), never whole
    comments: they are other people's text.
    """
    owner, repo, number = parse_ref(ref)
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
            '.[] | (.body | rtrimstr("\\n") | split("\\n") | last)',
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
    return issue


def _label_names(issue: Mapping[str, Any]) -> set[str]:
    return {
        str(lab.get("name", "")) if isinstance(lab, Mapping) else str(lab)
        for lab in issue.get("labels") or ()
    }


def refusal(issue: Mapping[str, Any], *, owners: Sequence[str], login: str) -> str:
    """Why this module must not write to *issue*, or ``""``. The four conditions.

    >>> ok = {'ref': 'me/r#1', 'state': 'OPEN', 'labels': [{'name': 'manual-task'}],
    ...       'author': {'login': 'me'}}
    >>> refusal(ok, owners=('me',), login='me')
    ''
    >>> refusal({**ok, 'state': 'CLOSED'}, owners=('me',), login='me')
    'the issue is not open'
    >>> refusal(ok, owners=('client',), login='me')
    "owner 'me' is not one this module may write to (OPENLOOPS_CLOSE_OWNERS)"
    >>> refusal({**ok, 'author': {'login': 'someone'}}, owners=('me',), login='me')
    "filed by 'someone', not by the person's own login 'me'"
    """
    if str(issue.get("state", "")).upper() != "OPEN":
        return "the issue is not open"
    if MANUAL_TASK_LABEL not in _label_names(issue):
        return f"no `{MANUAL_TASK_LABEL}` label"
    owner = str(issue.get("ref", "")).split("/", 1)[0]
    if owner not in owners:
        return (
            f"owner {owner!r} is not one this module may write to ({CLOSE_OWNERS_ENV})"
        )
    author = (issue.get("author") or {}).get("login", "")
    if not login or author != login:
        return f"filed by {author!r}, not by the person's own login {login!r}"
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


def _comment(
    ran: str,
    outcome: str,
    *,
    source: str,
    check: str,
    status: int | None,
    attempt: str,
) -> str:
    lines = []
    if ran:
        lines.append(f"Ran (owner-approved): {_safe(ran)}, outcome **{outcome}**.")
    if not check:
        lines.append("This task has no check, so it stays open until you close it.")
    else:
        shown = (
            "exit status unknown (it could not be run)"
            if status is None
            else f"exit status {status}"
        )
        lines.append(f"Check ({source}): {_safe(check)} returned {shown}.")
        lines.append(
            "Closing: the check passes."
            if status == 0
            else f"Leaving this open and marking it `{ATTEMPTED_LABEL}`: "
            "the check does not pass yet."
        )
    return "\n\n".join(lines) + "\n\n" + _marker(attempt) + "\n"


def report(
    ref: str,
    *,
    attempt: str,
    ran: str = "",
    ran_label: str = "",
    outcome: str = "done",
    check: str | None = None,
    check_source: str = "",
    gh: Gh = _gh_cli,
    deliver: Deliver | None = None,
    run_check: Callable[[str], PredicateOutcome] = default_run_check,
    owners: Sequence[str] | None = None,
    login: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Report an outcome for one manual task; close it only if its check passes.

    ``outcome`` is ``done``, ``failed`` or ``check-only`` (nothing ran; the check is run to
    see whether it is already done). ``ran`` is a one-line description of what ran (it is
    scrubbed before it is posted); ``ran_label`` names it without its text (``"step s3 of
    run plan p (ab12cd34)"``), and is what a comment on a repository that is not private
    says instead of the command and the check. ``check`` overrides the issue's own ``**Verify:**``
    command; ``check_source`` says where it came from (``"run plan <hash8>"``).

    Returns ``{ref, action, reason, check, check_status, commented}`` where ``action`` is
    one of ``closed``, ``attempted``, ``open`` (nothing ran and the check fails: nothing
    written), ``no-check`` (reported in a comment when something ran; never closed) or
    ``refused`` (a condition failed: nothing written). ``dry_run`` decides as usual and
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
    }
    try:
        issue = read_issue(ref, gh=gh)
    except (LookupError, ValueError, json.JSONDecodeError) as exc:
        result["reason"] = str(exc)
        return result
    login = _login(gh) if login is None else login
    owners = trusted_owners(gh=gh) if owners is None else tuple(owners)
    if why := refusal(issue, owners=owners, login=login):
        result["reason"] = why
        return result

    own_check, _ = parse_verify(issue.get("body") or "")
    command = (check or own_check or "").strip()
    source = check_source if check else "the issue's Verify line"
    result["check"] = command or None
    status: int | None = None
    if not command:
        result.update(
            action="no-check",
            reason="no check: only the person's own tap closes this task",
        )
        if not (ran and outcome in ("done", "failed")):
            return result
    else:
        if effect := write_effect(command):
            result["reason"] = f"the check writes ({effect}); a check must only read"
            return result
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

    if not issue.get("private"):
        # A public issue is public: say which step ran and what the check returned,
        # never the text of either (it can carry hosts, paths and tokens).
        ran = ran_label or ("an owner-approved command" if ran else "")
        shown_check = "(the approved check)" if command else ""
    else:
        shown_check = command
    body = _comment(
        ran, outcome, source=source, check=shown_check, status=status, attempt=attempt
    )
    if dry_run:
        result["comment"] = body
        return result
    if not _already_posted(issue, attempt):
        ok, detail = deliver.comment(issue["ref"], body)
        result["commented"] = ok
        if not ok:
            result.update(action="refused", reason=f"the comment failed: {detail}")
            return result
    labels = _label_names(issue)
    if result["action"] == "closed":
        ok, detail = deliver.close(issue["ref"])
        if not ok:
            result.update(action="refused", reason=f"the close failed: {detail}")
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
