"""Has an issue changed since a saved plan was made from it? (#569, ADR-018)

A plan is a snapshot: it runs the commands it was approved with. When one is corrected in its
issue afterwards, the plan still holds the old one. So a plan keeps a digest of what it was
made from, per issue (:func:`digest_of`), and a run compares it with the issue as it stands
(:func:`compared`), all of them before its first step and each once more just before its own.

``""`` means the same. :data:`CHANGED`: a command or the check is another by now, and the
whole plan stops, with the line for a fresh one. :data:`UNKNOWN`: the issue could not be
read, or the plan cannot tell. That is never taken for unchanged: the owner is asked, and
with nobody to ask the plan stops.

An agent may word a command its own way, or take it from anywhere in the text. So it reads
its issues with :func:`reading` (``ol runbook-read``), which gives their text and the digests
of that very text, the whole of it; it puts them in its plan, and :func:`unread` refuses the
plan at the save when an issue is another by then. Neither a date nor a command is guessed
from: a plan without such a digest cannot tell, and says so.

:func:`read_now` reads any number of issues in one call. The rest is pure.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any, NamedTuple

from openloops.obligations import (
    HAND_STEP,
    command_blocks,
    done_by_hand,
    names_two_commands,
    parse_verify,
)
from openloops.runbook import Plan, normal_ref, parse_ref
from openloops.visible_text import visible

__all__ = [
    "CHANGED",
    "UNKNOWN",
    "Found",
    "digest_of",
    "late",
    "compared",
    "reading",
    "unread",
    "read_now",
    "read_nodes",
]

CHANGED = "changed"
UNKNOWN = "unknown"
#: How many issues one call reads.
PER_CALL = 20
#: Between the two digests of an agent's reading: the commands and the check, then all of it.
_AND = "+"


class Found(NamedTuple):
    """What :func:`compared` says of an issue: ``state`` (``""``, :data:`CHANGED` or
    :data:`UNKNOWN`) and ``why``, in words for the owner."""

    state: str
    why: str


def _lf(text: str | None) -> str:
    return (text or "").replace("\r\n", "\n")


def _verify(text: str) -> str:
    command, field = parse_verify(text)
    return command or (field if names_two_commands(command, field) else "")


def _taken(issue: Mapping[str, Any]) -> tuple[list[str], str]:
    """The command blocks and the check that a plan takes from *issue*'s body."""
    body = _lf(issue.get("body"))
    blocks = command_blocks(body)
    if not blocks and done_by_hand(body):
        blocks = [HAND_STEP]
    return blocks, _verify(body)


def late(issue: Mapping[str, Any]) -> list[str]:
    """Each command and Verify line that a comment gives since the body's last edit and the
    body does not have: a correction that never reached the body."""
    from openloops.runbook_issue import newer_commands

    body, since = _lf(issue.get("body")), issue.get("lastEditedAt") or ""
    known, found = _verify(body), []
    for comment in (issue.get("comments") or {}).get("nodes") or []:
        text = _lf(comment.get("body"))
        if (
            max(comment.get("createdAt") or "", comment.get("lastEditedAt") or "")
            > since
        ):
            found += newer_commands(body, [text])
            found += [v] if (v := _verify(text)) and v != known else []
    return found


def _sha(*what: Any) -> str:
    raw = json.dumps(what, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()


def digest_of(issue: Mapping[str, Any], *, whole: bool = False) -> str:
    """A digest of what a plan takes from *issue* (``{body, lastEditedAt, comments}``): its
    command blocks, its Verify line, and those that only a later comment gives. Other text
    does not count, unless ``whole``: then all of the body is in a second digest beside it.

    >>> a = digest_of({"body": "**Verify:** `test -f x`\\n\\n```bash\\ntouch x\\n```"})
    >>> a == digest_of({"body": "Why.\\n\\n**Verify:** `test -f x`\\n\\n```bash\\ntouch x\\n```\\nMore."})
    True
    >>> a == digest_of({"body": "**Verify:** `test -f x`\\n\\n```bash\\ntouch y\\n```"})
    False
    """
    if not whole:
        return _sha(_taken(issue), late(issue))
    return f"{_sha(_taken(issue))}{_AND}{_sha(_lf(issue.get('body')), late(issue))}"


def _word_for_word(plan: Plan, ref: str, issue: Mapping[str, Any]) -> bool:
    """Whether *plan*'s steps for *ref* are what *issue* says, block by block: how a plan
    that `ol runbook-issue` copied before it kept digests is compared."""
    blocks, verify = _taken(issue)
    steps = [s for s in plan.steps if s.issue == ref]
    return (
        [s.command for s in steps] == blocks
        and all((s.check or "") == verify for s in steps)
        and not late(issue)
    )


def compared(plan: Plan, ref: str, now: Mapping[str, Any] | None) -> Found:
    """Is the issue *ref* as it stands *now* (``None``: not read) what *plan* was made from?"""
    if now is None:
        return Found(
            UNKNOWN,
            f"{ref} could not be read, so nothing shows whether its command was changed "
            f"since this plan was made ({visible(plan.created)})",
        )
    kept = plan.taken.get(ref) or ""
    by_agent = _AND in kept
    copied = not kept and plan.made_by.startswith("ol runbook-issue")
    if kept == digest_of(now, whole=by_agent):
        return Found("", "")
    if copied and _word_for_word(plan, ref, now):
        return Found("", "")
    if by_agent:
        changed = kept.split(_AND)[0] != digest_of(now, whole=True).split(_AND)[0]
    else:  # `ol runbook-issue` copies, so there a difference is an edit, digest or not
        changed = bool(kept) or copied
    if changed:
        return Found(
            CHANGED,
            f"a command or the Verify line of {ref} was changed after this plan was made "
            f"({visible(plan.created)})",
        )
    return Found(
        UNKNOWN,
        f"the text of {ref} was edited after this plan was made ({visible(plan.created)}), "
        "and its steps are an agent's wording, so nothing shows whether they still hold"
        if by_agent
        else f"this plan does not say which text of {ref} it was made from",
    )


def reading(issues: Mapping[str, Mapping[str, Any] | None]) -> dict[str, Any]:
    """What an agent plans from: ``issues`` (the text of each), ``taken`` (what its plan
    keeps of them, as it is), and ``unread``."""
    read = {normal_ref(ref): issue for ref, issue in issues.items()}
    return {
        "taken": {
            r: digest_of(i, whole=True) for r, i in read.items() if i is not None
        },
        "issues": {r: i for r, i in read.items() if i is not None},
        "unread": [r for r, i in read.items() if i is None],
    }


def unread(
    plan: Plan, issues: Mapping[str, Mapping[str, Any]]
) -> tuple[list[str], list[str]]:
    """Of the *issues* of a *plan* that is about to be saved: those that are another text by
    now than the plan says it read, and those of which it does not say what it read."""
    edited, unsaid = [], []
    for ref, issue in issues.items():
        found = compared(plan, ref, issue)
        if found.state and plan.taken.get(ref):
            edited.append(ref)
        elif found.state:
            unsaid.append(ref)
    return edited, unsaid


_FIELDS = (
    "title state body createdAt lastEditedAt "
    "comments(last: 100) { nodes { author { login } body createdAt lastEditedAt } }"
)


def _query(refs: Sequence[str], fields: str, pull_fields: str | None) -> str:
    parts = []
    for n, ref in enumerate(refs):
        owner, repo, number = parse_ref(ref)
        node = (
            f"issueOrPullRequest(number: {int(number)}) "
            f"{{ ... on Issue {{ {fields} }} "
            f"... on PullRequest {{ {fields} {pull_fields} }} }}"
            if pull_fields is not None
            else f"issue(number: {int(number)}) {{ {fields} }}"
        )
        parts.append(
            f"i{n}: repository(owner: {json.dumps(owner)}, name: {json.dumps(repo)}) "
            f"{{ {node} }}"
        )
    return "query { " + " ".join(parts) + " }"


#: What ``gh`` says when one issue of a call cannot be had, which fails the whole call.
_ONE_IS_MISSING = ("Could not resolve", "SAML")


def read_nodes(
    refs: Iterable[str],
    *,
    fields: str = _FIELDS,
    pull_fields: str | None = None,
    at_once: int = 1,
    gh: Callable[..., tuple[int, str]] | None = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """What GitHub's GraphQL gives of each of *refs*: ``(read, why not)``, every ref in one of
    them. One call for up to :data:`PER_CALL`, and a few more to find one that cannot be had.
    *pull_fields*: read pull requests too, with these fields besides. *at_once*: calls made at the same time (keep it small)."""
    from openloops.closer import _gh_cli

    run = gh or _gh_cli
    refs = list(dict.fromkeys(refs))
    read: dict[str, dict[str, Any]] = {}
    failed: dict[str, str] = {}

    def ask(part: Sequence[str]) -> None:
        why = "GitHub gave no usable answer"
        nodes: list[Any] = [None] * len(part)
        try:
            status, out = run(
                ["api", "graphql", "-f", f"query={_query(part, fields, pull_fields)}"]
            )
            if status and any(s in out for s in _ONE_IS_MISSING) and len(part) > 1:
                half = len(part) // 2
                ask(part[:half])
                ask(part[half:])
                return
            if status:
                why = " ".join(out.split())[:160] or why
            else:
                data = json.loads(out)["data"]
                name = "issue" if pull_fields is None else "issueOrPullRequest"
                nodes = [
                    (data.get(f"i{n}") or {}).get(name) for n in range(len(part))
                ]
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            nodes = [None] * len(part)
        for ref, node in zip(part, nodes):
            if _is_an_issue(node):
                read[ref] = node
            else:
                failed[ref] = why

    parts = [refs[at : at + PER_CALL] for at in range(0, len(refs), PER_CALL)]
    if at_once > 1 and len(parts) > 1:
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=at_once) as pool:
            list(pool.map(ask, parts))
    else:
        for part in parts:
            ask(part)
    return read, failed


def _is_an_issue(row: Any) -> bool:
    """Whole, or not read at all: comments that are missing may hold a correction."""
    return (
        isinstance(row, Mapping)
        and isinstance(row.get("body"), str)
        and isinstance(comments := row.get("comments"), Mapping)
        and isinstance(comments.get("nodes"), list)
    )


def read_now(
    refs: Iterable[str], *, gh: Callable[..., tuple[int, str]] | None = None
) -> dict[str, dict[str, Any] | None]:
    """Each of *refs* as it stands on GitHub, ``None`` for one that could not be read: one
    call for up to :data:`PER_CALL` of them, and a few more to find one that does not exist.

    >>> none = {"comments": {"nodes": []}}
    >>> data = {"i0": {"issue": {"body": "b", **none}}, "i1": {"issue": {"body": "c", **none}}}
    >>> read = read_now(["o/r#1", "o/r#2"], gh=lambda args: (0, json.dumps({"data": data})))
    >>> [read["o/r#1"]["body"], read["o/r#2"]["body"]]
    ['b', 'c']
    >>> read_now(["o/r#1"], gh=lambda args: (1, "no network"))
    {'o/r#1': None}
    """
    refs = list(dict.fromkeys(refs))
    read, _ = read_nodes(refs, gh=gh)
    return {ref: read.get(ref) for ref in refs}
