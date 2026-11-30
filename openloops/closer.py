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
own tap does that, elsewhere.

Every comment ends with a hidden marker carrying the attempt id, so a retry never posts
twice. Comments say what ran and what the check returned; they never carry command
output, and their text goes through :func:`openloops.egress.scrub` first (an issue in a
public repository is public).

Nothing in the core imports this module: ``import openloops`` still reaches no network
and writes nothing. Its callers are the run-plan executor
(:mod:`openloops.runbook_run`) and, later, ``ol do`` (ADR-015 §2).

The ``gh=`` seam takes ``(args, *, input=None) -> (exit_status, stdout)``; the default
runs the ``gh`` CLI the person already authenticated.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from openloops.egress import CredentialFound, scrub
from openloops.obligations import PredicateOutcome, parse_verify, shell_predicate
from openloops.predicate_safety import write_effect

__all__ = [
    "MANUAL_TASK_LABEL",
    "ATTEMPTED_LABEL",
    "CLOSE_OWNERS_ENV",
    "parse_ref",
    "read_issue",
    "refusal",
    "report",
    "trusted_owners",
]

MANUAL_TASK_LABEL = "manual-task"
ATTEMPTED_LABEL = "attempted"
CLOSE_OWNERS_ENV = "OPENLOOPS_CLOSE_OWNERS"
MARKER_PREFIX = "ol-close:"
DFLT_GH_TIMEOUT = 60.0
DFLT_CHECK_TIMEOUT = 120.0

Gh = Callable[..., tuple[int, str]]

_REF = re.compile(
    r"^(?:https://github\.com/)?(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+)(?:#|/issues/|/)(?P<number>\d+)$"
)


def parse_ref(ref: str) -> tuple[str, str, int]:
    """``(owner, repo, number)`` from ``o/r#3``, ``o/r/3`` or an issue URL.

    >>> parse_ref('acme/widget#12')
    ('acme', 'widget', 12)
    >>> parse_ref('https://github.com/acme/widget/issues/12')
    ('acme', 'widget', 12)
    """
    match = _REF.match((ref or "").strip())
    if not match:
        raise ValueError(f"not an issue reference: {ref!r} (want owner/repo#number)")
    return match["owner"], match["repo"], int(match["number"])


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


def read_issue(ref: str, *, gh: Gh = _gh_cli) -> dict[str, Any]:
    """The issue's state, labels, author and body, plus its comments' last lines.

    Only each comment's last line is read (where the marker lives), never whole
    comments: they are other people's text.
    """
    owner, repo, number = parse_ref(ref)
    status, out = gh(
        [
            "issue",
            "view",
            str(number),
            "-R",
            f"{owner}/{repo}",
            "--json",
            "state,labels,author,body,title,url",
        ]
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
    issue["comment_last_lines"] = out.splitlines() if status == 0 else []
    issue["ref"] = f"{owner}/{repo}#{number}"
    return issue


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
    labels = {
        str(lab.get("name", lab) if isinstance(lab, Mapping) else lab)
        for lab in issue.get("labels") or ()
    }
    if MANUAL_TASK_LABEL not in labels:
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
    return _marker(attempt) in (
        line.strip() for line in issue.get("comment_last_lines") or ()
    )


def _safe(text: str) -> str:
    """Text for a comment: home paths rewritten, and refused if it holds a credential."""
    try:
        return scrub(text)
    except CredentialFound:
        return "(withheld: it looked like it held a credential)"
    except AssertionError:
        return "(withheld: a path could not be rewritten)"


def report(
    ref: str,
    *,
    attempt: str,
    ran: str = "",
    outcome: str = "done",
    check: str | None = None,
    check_source: str = "",
    gh: Gh = _gh_cli,
    run_check: Callable[[str], PredicateOutcome] | None = None,
    owners: Sequence[str] | None = None,
    login: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Report an outcome for one manual task; close it only if its check passes.

    ``outcome`` is ``done`` (something ran and exited as expected), ``failed`` or
    ``check-only`` (nothing ran; the check is run to see whether it is already done).
    ``ran`` is a one-line description of what ran (it is scrubbed before it is posted).
    ``check`` overrides the issue's own ``**Verify:**`` command; ``check_source`` says
    where it came from (``"run plan <hash8>"``), for the comment.

    Returns ``{ref, action, reason, check, check_status, commented}`` where ``action`` is
    one of ``closed``, ``attempted``, ``open`` (the check fails and nothing ran: nothing
    is written), ``refused`` (a condition failed: nothing is written) or ``no-check``.
    ``dry_run`` decides as usual and writes nothing.
    """
    run_check = run_check or (
        lambda cmd: shell_predicate(cmd, timeout=DFLT_CHECK_TIMEOUT)
    )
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
    if not command:
        result.update(
            action="no-check",
            reason="no check: only the person's own tap closes this task",
        )
        if ran and outcome in ("done", "failed"):
            # Say what ran, so the person knows; close nothing, label nothing.
            body = (
                f"Ran (owner-approved): `{_safe(ran)}`, outcome **{outcome}**.\n\n"
                "This task has no check, so it stays open until you close it.\n\n"
                + _marker(attempt)
                + "\n"
            )
            if dry_run:
                result["comment"] = body
            elif not _already_posted(issue, attempt):
                owner, repo, number = parse_ref(ref)
                status_c, _ = gh(
                    ["issue", "comment", str(number), "-R", f"{owner}/{repo}"]
                    + ["--body-file", "-"],
                    input=body,
                )
                result["commented"] = status_c == 0
        return result
    if effect := write_effect(command):
        result.update(
            action="refused",
            reason=f"the check writes ({effect}); a check must only read",
        )
        return result

    outcome_of_check = run_check(command)
    status = outcome_of_check.status
    result["check_status"] = status
    passed = status == 0
    if not passed and outcome == "check-only":
        result.update(
            action="open",
            reason="the check does not pass yet; nothing ran, nothing written",
        )
        return result

    owner, repo, number = parse_ref(ref)
    labels = {
        str(lab.get("name", ""))
        for lab in issue.get("labels") or ()
        if isinstance(lab, Mapping)
    }
    lines = []
    if ran:
        lines.append(
            f"Ran (owner-approved, {source if check else 'from this issue'}): `{_safe(ran)}`, outcome **{outcome}**."
        )
    shown = (
        "exit status unknown (it could not be run)"
        if status is None
        else f"exit status {status}"
    )
    lines.append(f"Check ({source}): `{_safe(command)}` returned {shown}.")
    lines.append(
        "Closing: the check passes."
        if passed
        else f"Leaving this open and marking it `{ATTEMPTED_LABEL}`: the check does not pass yet."
    )
    body = "\n\n".join(lines) + "\n\n" + _marker(attempt) + "\n"
    result["action"] = "closed" if passed else "attempted"
    result["reason"] = "the check passes" if passed else "the check does not pass yet"
    if dry_run:
        result["comment"] = body
        return result

    repo_arg = f"{owner}/{repo}"
    if not _already_posted(issue, attempt):
        status_c, out = gh(
            ["issue", "comment", str(number), "-R", repo_arg, "--body-file", "-"],
            input=body,
        )
        result["commented"] = status_c == 0
        if status_c != 0:
            result.update(
                action="refused", reason=f"the comment failed: {out.strip()[:200]}"
            )
            return result
    if passed:
        status_x, out = gh(
            ["issue", "close", str(number), "-R", repo_arg, "--reason", "completed"]
        )
        if status_x != 0:
            result.update(
                action="refused", reason=f"the close failed: {out.strip()[:200]}"
            )
            return result
        if ATTEMPTED_LABEL in labels:
            gh(
                [
                    "issue",
                    "edit",
                    str(number),
                    "-R",
                    repo_arg,
                    "--remove-label",
                    ATTEMPTED_LABEL,
                ]
            )
    elif ATTEMPTED_LABEL not in labels:
        status_l, out = gh(
            [
                "issue",
                "edit",
                str(number),
                "-R",
                repo_arg,
                "--add-label",
                ATTEMPTED_LABEL,
            ]
        )
        if status_l != 0:
            result["reason"] += (
                f" (the `{ATTEMPTED_LABEL}` label could not be added: {out.strip()[:120]})"
            )
    return result
