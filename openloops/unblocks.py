"""What a manual task's closing frees up, as data (ADR-015 §5).

After a task closes (``ol done``, or a run plan), the owner's agents are still waiting
on it. :func:`unblocks` answers "what should happen next" and tells nobody: the open
issues the task blocked, whether each is now free of every other blocker, and the open
loops that pointed at the task (``done_when.issue``). Whatever supervises the owner's
sessions reads the plan and acts (the pattern of ADR-014).

GitHub's own edges come first (``dependencies/blocking`` on the task); only when they name
nothing is the ``**Blocks:**`` line of the task's body read, since an agent that could not
set an edge still wrote the line. Reads only. Imported by nothing in the core; the reads
go through three seams so a test needs no network.

>>> task = "acme/w#1"
>>> edges = {"acme/w#1": [{"number": 7, "state": "open", "repository": {"full_name": "acme/w"}}],
...          "acme/w#7": [{"number": 1, "state": "closed", "repository": {"full_name": "acme/w"}},
...                       {"number": 3, "state": "open", "repository": {"full_name": "acme/x"}}]}
>>> plan = unblocks(task, blocking_source=lambda repo, n: edges.get(f"{repo}#{n}", []),
...                 blocked_by_source=lambda repo, n: edges.get(f"{repo}#{n}", []),
...                 issue_source=lambda ref: {"body": "", "state": "closed"},
...                 loops_source=lambda: [{"id": "L1", "done_when": {"issue": "acme/w#1"}}])
>>> plan["blocked"]
[{'ref': 'acme/w#7', 'source': 'edge', 'free': False, 'other_blockers': ['acme/x#3']}]
>>> plan["loops"], plan["free"]
(['L1'], [])
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from openloops.blockers import GhUnavailable, _gh, _repo_of_blocker, gh_blocked_by
from openloops.obligations import _without_quoted_code
from openloops.runbook import normal_ref, parse_ref
from openloops.word_close import closed_unanswered

__all__ = ["unblocks", "blocks_line_refs", "sitting_of", "gh_blocking", "gh_issue"]

_PER_PAGE = 100

#: ``owner/repo#N`` or an issue URL, or a bare ``#N`` (the task's own repository).
_ANY_REF = re.compile(
    r"(?:https://github\.com/)?(?P<repo>[\w.-]+/[\w.-]+)?(?:#|/issues/)(?P<n>\d+)"
)
_BLOCKS = re.compile(r"^\*\*Blocks:\*\*[ \t]*(?P<rest>.*)$", re.MULTILINE)
_PART_OF = re.compile(
    r"^\*\*(?:Now )?part of(?: one sitting)?:\*\*[ \t]*[`\[<]?(?P<rest>\S*)",
    re.MULTILINE | re.IGNORECASE,
)


def blocks_line_refs(body: str, *, repo: str) -> list[str]:
    """The issues the body's ``**Blocks:**`` line names, as ``owner/repo#N`` (bare ``#N`` is *repo*'s).

    >>> blocks_line_refs("x\\n**Blocks:** acme/x#3, #4 and https://github.com/acme/y/issues/5", repo="acme/w")
    ['acme/x#3', 'acme/w#4', 'acme/y#5']
    >>> blocks_line_refs("**Blocks:** Nothing", repo="acme/w")
    []
    """
    found = _BLOCKS.search(body or "")
    return _refs_in(found["rest"] if found else "", repo=repo)


def sitting_of(body: str, *, repo: str) -> str:
    """The issue that does this task with others in one sitting, as ``owner/repo#N``: the
    ref that comes first on its ``**Part of:**`` line (``**Now part of one sitting:**``
    too), or ``""``. A line in a code block or an HTML comment does not count.

    >>> sitting_of("**Part of:** acme/x#3", repo="acme/w")
    'acme/x#3'
    >>> sitting_of("**Now part of one sitting:** #9 does it with the others.", repo="acme/w")
    'acme/w#9'
    >>> sitting_of("**Part of:** nothing (it was #9)", repo="acme/w")
    ''
    """
    shown = "".join(
        part.partition("-->")[2] if n else part
        for n, part in enumerate(_without_quoted_code(body or "").split("<!--"))
    )
    found = _PART_OF.search(shown)
    first = _ANY_REF.match(found["rest"]) if found else None
    return f"{first['repo'] or repo}#{first['n']}" if first else ""


def _refs_in(text: str, *, repo: str) -> list[str]:
    refs: list[str] = []
    for hit in _ANY_REF.finditer(text):
        ref = f"{hit['repo'] or repo}#{hit['n']}"
        if ref not in refs:
            refs.append(ref)
    return refs


def gh_blocking(repo: str, number: int) -> list[dict[str, Any]]:
    """The default ``blocking_source``: the issues GitHub says *repo#number* blocks."""
    path = f"repos/{repo}/issues/{number}/dependencies/blocking?per_page={_PER_PAGE}"
    payload = _gh(["api", path, "--paginate"], timeout=30)
    try:
        rows = json.loads(payload or "[]")
    except json.JSONDecodeError as exc:
        raise GhUnavailable(f"`gh api {path}` returned no usable JSON: {exc}") from None
    if not isinstance(rows, list):
        raise GhUnavailable(f"`gh api {path}` returned something other than a list")
    return rows


def gh_issue(ref: str) -> dict[str, Any]:
    """The default ``issue_source``: ``{state, body, pull_request}`` of one issue or pull
    request (state lower-case), with what :func:`~openloops.word_close.closed_unanswered` reads."""
    owner, repo, number = parse_ref(ref)
    path = f"repos/{owner}/{repo}/issues/{number}"
    row = json.loads(_gh(["api", path], timeout=30) or "{}")
    return {
        "state": str(row.get("state", "")).lower(),
        "body": row.get("body") or "",
        "pull_request": bool(row.get("pull_request")),
        "state_reason": row.get("state_reason") or "",
        "labels": row.get("labels") or [],
    }


def _default_loops() -> list[dict[str, Any]]:
    from openloops import remind

    return remind.list_loops(state="open")


def _ref_of(edge: Mapping[str, Any]) -> str:
    repo, number = _repo_of_blocker(edge), edge.get("number")
    return f"{repo}#{number}" if repo and number else ""


def _open(edge: Mapping[str, Any]) -> bool:
    return str(edge.get("state", "")).lower() == "open"


def unblocks(
    ref: str,
    *,
    blocking_source: Callable[[str, int], Sequence[Mapping[str, Any]]] = gh_blocking,
    blocked_by_source: Callable[
        [str, int], Sequence[Mapping[str, Any]]
    ] = gh_blocked_by,
    issue_source: Callable[[str], Mapping[str, Any]] = gh_issue,
    loops_source: Callable[[], Sequence[Mapping[str, Any]]] = _default_loops,
    closed_loops: Sequence[str] = (),
) -> dict[str, Any]:
    """What closing manual task *ref* frees up. Returns::

        {ref, blocked: [{ref, source: "edge"|"body", free, other_blockers}],
         free: [refs of the blocked issues with no other open blocker],
         loops: [ids of the open loops whose done_when.issue is the task],
         errors: [what could not be read]}

    ``free`` on a blocked row is ``True`` / ``False``, or ``None`` when its other
    blockers could not be read (never guessed ready). Only open issues are listed. A
    decision closed by voice has no answer yet, so it still counts among the blockers, the
    task itself included.
    ``closed_loops`` are loops already closed for the task (``ol done`` closes them first):
    they are listed with the open ones, so the plan says which loops pointed at it. A read
    that fails lands in ``errors`` and the rest is still answered.
    """
    ref = normal_ref(ref)
    owner, repo, number = parse_ref(ref)
    errors: list[str] = []
    candidates: dict[str, str] = {}  # blocked issue ref -> where it came from
    try:
        for edge in blocking_source(f"{owner}/{repo}", number):
            if (blocked := _ref_of(edge)) and _open(edge):
                candidates.setdefault(blocked, "edge")
    except GhUnavailable as exc:
        errors.append(f"blocking edges: {exc}")
    undecided = False
    if not candidates:  # no edges (or none readable): the body's line
        try:
            task = issue_source(ref)
            body, undecided = task.get("body") or "", closed_unanswered(task)
        except (GhUnavailable, ValueError, json.JSONDecodeError) as exc:
            body = ""
            errors.append(f"Blocks line: {exc}")
        for named in blocks_line_refs(body, repo=f"{owner}/{repo}"):
            try:  # one unreadable reference must not hide the rest
                found = issue_source(named)
            except (GhUnavailable, ValueError, json.JSONDecodeError) as exc:
                errors.append(f"{named}: {exc}")
                continue
            if found.get("pull_request"):
                continue  # a pull request is not a blocked issue
            if found.get("state") == "open":
                candidates.setdefault(normal_ref(named), "body")
    rows = []
    for blocked, source in candidates.items():
        b_owner, b_repo, b_number = parse_ref(blocked)
        others: list[str] | None
        try:
            others = [
                other
                for edge in blocked_by_source(f"{b_owner}/{b_repo}", b_number)
                if (other := _ref_of(edge))
                and ((_open(edge) and other != ref) or closed_unanswered(edge))
            ]
            if undecided and ref not in others:
                others.append(ref)
        except GhUnavailable as exc:
            errors.append(f"{blocked} blocked-by: {exc}")
            others = None
        rows.append(
            {
                "ref": blocked,
                "source": source,
                "free": None if others is None else not others,
                "other_blockers": others,
            }
        )
    try:
        loops = [
            loop["id"]
            for loop in loops_source()
            if str((loop.get("done_when") or {}).get("issue", "")).lower()
            == ref.lower()
        ]
    except Exception as exc:  # noqa: BLE001 - a loops store problem must not hide the rest
        errors.append(f"loops: {exc}")
        loops = []
    loops = sorted({*loops, *closed_loops})
    return {
        "ref": ref,
        "blocked": rows,
        "free": [row["ref"] for row in rows if row["free"]],
        "loops": loops,
        "errors": errors,
    }
