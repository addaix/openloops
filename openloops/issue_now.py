"""Has an issue changed since a saved plan was made from it? (#569, ADR-018)

A plan is a snapshot: it runs the commands it was approved with. When one is corrected in its
issue afterwards, the plan still holds the old one. So a plan keeps a digest of what it took
from each issue (:func:`digest_of`), and a run compares it with the issue as it stands
(:func:`compared`), all of them before its first step and each once more just before its own.

``""`` means the same text. :data:`CHANGED`: it is another by now, and the whole plan stops,
with the line for a fresh one. :data:`UNKNOWN`: the issue could not be read, or the plan
cannot tell which text its steps were made from. That is never taken for unchanged: the owner
is asked, and with nobody to ask the plan stops.

:func:`read_now` reads any number of issues in one call. The rest is pure.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from typing import Any, NamedTuple

from openloops.obligations import HAND_STEP, command_blocks, done_by_hand, parse_verify
from openloops.runbook import Plan, parse_ref

__all__ = ["CHANGED", "UNKNOWN", "Found", "digest_of", "compared", "note", "read_now"]

CHANGED = "changed"
UNKNOWN = "unknown"
#: How many issues one call reads.
PER_CALL = 20
#: How far a date with no time zone may be from the same date in UTC.
_ZONES = timedelta(hours=14)
#: What a plan keeps for an issue when it cannot tell which text its steps were made from.
NOT_KNOWN = ""


class Found(NamedTuple):
    """What :func:`compared` says of an issue: ``state`` (``""``, :data:`CHANGED` or
    :data:`UNKNOWN`) and ``why``, in words for the owner."""

    state: str
    why: str


def _taken(issue: Mapping[str, Any]) -> tuple[list[str], str]:
    """The command blocks and the check that a plan takes from *issue*'s body."""
    body = (issue.get("body") or "").replace("\r\n", "\n")
    blocks = command_blocks(body)
    if not blocks and done_by_hand(body):
        blocks = [HAND_STEP]
    return blocks, parse_verify(body)[0] or ""


def _late_commands(issue: Mapping[str, Any]) -> list[tuple[str, str]]:
    """``(when, block)`` for each command that a comment gives since the body's last edit and
    the body does not: a fresh plan is refused for one, so a saved one does not run either."""
    from openloops.runbook_issue import newer_commands

    since = issue.get("lastEditedAt") or issue.get("createdAt") or ""
    nodes = (issue.get("comments") or {}).get("nodes") or []
    return [
        (max(c.get("createdAt") or "", c.get("lastEditedAt") or ""), block)
        for c in nodes
        if (c.get("createdAt") or "") > since
        for block in newer_commands(issue.get("body") or "", [c.get("body") or ""])
    ]


def digest_of(issue: Mapping[str, Any]) -> str:
    """A digest of what a plan takes from *issue* (``{body, lastEditedAt, comments}``): its
    command blocks, its Verify line, and a command that only a later comment gives. Other
    text does not count.

    >>> a = digest_of({"body": "**Verify:** `test -f x`\\n\\n```bash\\ntouch x\\n```"})
    >>> a == digest_of({"body": "Why.\\n\\n**Verify:** `test -f x`\\n\\n```bash\\ntouch x\\n```\\nMore."})
    True
    >>> a == digest_of({"body": "**Verify:** `test -f x`\\n\\n```bash\\ntouch y\\n```"})
    False
    """
    late = [block for _, block in _late_commands(issue)]
    raw = json.dumps([*_taken(issue), late], ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()


def _word_for_word(plan: Plan, ref: str, issue: Mapping[str, Any]) -> bool:
    """Whether *plan*'s steps for *ref* are what *issue* says, block by block."""
    blocks, verify = _taken(issue)
    steps = [s for s in plan.steps if s.issue == ref]
    return (
        [s.command for s in steps] == blocks
        and {s.check or "" for s in steps} == {verify}
        and not _late_commands(issue)
    )


def compared(plan: Plan, ref: str, now: Mapping[str, Any] | None) -> Found:
    """Is the issue *ref* as it stands *now* (``None``: not read) what *plan* took from it?"""
    if now is None:
        return Found(
            UNKNOWN,
            f"{ref} could not be read, so nothing shows whether its command was changed "
            f"since this plan was made ({plan.created})",
        )
    kept = plan.taken.get(ref)
    if (kept and kept == digest_of(now)) or _word_for_word(plan, ref, now):
        return Found("", "")
    if kept or plan.made_by.startswith(
        "ol runbook-issue"
    ):  # that copies, so a difference is an edit
        return Found(
            CHANGED,
            f"a command or the Verify line of {ref} was changed after this plan was made "
            f"({plan.created})",
        )
    return Found(
        UNKNOWN,
        f"this plan cannot tell whether it was made from what {ref} says now, and its steps "
        "are not word for word what the issue says",
    )


def _moment(text: Any) -> datetime | None:
    """The earliest moment an ISO text can mean: 14 hours less when it names no zone."""
    try:
        at = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc) - _ZONES


def note(
    plan: Plan, issues: Mapping[str, Mapping[str, Any]], *, before: Iterable[Plan] = ()
) -> list[str]:
    """Keep in *plan*, which an agent wrote, what its *issues* say now; return those it can
    not vouch for: a command there is newer than the plan's date, or a plan saved *before*
    holds the same step and was made from another text. A new date alone is no new reading."""
    before = list(before)

    def older(ref: str, issue: Mapping[str, Any], made: datetime | None) -> bool:
        edits = [issue.get("lastEditedAt"), *(at for at, _ in _late_commands(issue))]
        return any(
            made is None or (at := _moment(edit)) is None or at > made
            for edit in edits
            if edit
        )

    def steps_of(p: Plan, ref: str) -> set[tuple[str, str]]:
        return {(s.command, s.check or "") for s in p.steps if s.issue == ref}

    unsure = []
    for ref, issue in issues.items():
        now = digest_of(issue)
        doubt = plan.taken.get(ref, now) != now or older(
            ref, issue, _moment(plan.created)
        )
        for p in before:
            if steps_of(p, ref) & steps_of(plan, ref):
                doubt |= (
                    p.taken[ref] != now
                    if ref in p.taken
                    else older(ref, issue, _moment(p.created))
                )
        plan.taken[ref] = NOT_KNOWN if doubt else now
        if doubt and not _word_for_word(plan, ref, issue):
            unsure.append(ref)
    return unsure


_FIELDS = (
    "body createdAt lastEditedAt "
    "comments(last: 100) { nodes { body createdAt lastEditedAt } }"
)


def _query(refs: Sequence[str]) -> str:
    parts = []
    for n, ref in enumerate(refs):
        owner, repo, number = parse_ref(ref)
        parts.append(
            f"i{n}: repository(owner: {json.dumps(owner)}, name: {json.dumps(repo)}) "
            f"{{ issue(number: {int(number)}) {{ {_FIELDS} }} }}"
        )
    return "query { " + " ".join(parts) + " }"


def _is_an_issue(row: Any) -> bool:
    return isinstance(row, Mapping) and isinstance(row.get("body"), str)


def read_now(
    refs: Iterable[str], *, gh: Callable[..., tuple[int, str]] | None = None
) -> dict[str, dict[str, Any] | None]:
    """Each of *refs* as it stands on GitHub, ``None`` for one that could not be read: one
    call for up to :data:`PER_CALL` of them, and a few more to find one that does not exist.

    >>> said = '{"data": {"i0": {"issue": {"body": "b"}}, "i1": {"issue": {"body": "c"}}}}'
    >>> read_now(["o/r#1", "o/r#2"], gh=lambda args: (0, said))
    {'o/r#1': {'body': 'b'}, 'o/r#2': {'body': 'c'}}
    >>> read_now(["o/r#1"], gh=lambda args: (1, "no network"))
    {'o/r#1': None}
    """
    from openloops.closer import _gh_cli

    run = gh or _gh_cli
    refs = list(dict.fromkeys(refs))
    found: dict[str, dict[str, Any] | None] = dict.fromkeys(refs)
    parts = [refs[at : at + PER_CALL] for at in range(0, len(refs), PER_CALL)]
    while parts:
        part = parts.pop(0)
        try:
            status, out = run(["api", "graphql", "-f", f"query={_query(part)}"])
            if status and "Could not resolve" in out and len(part) > 1:
                half = len(part) // 2  # one of them does not exist: read the others
                parts[:0] = [part[:half], part[half:]]
                continue
            data = json.loads(out)["data"] if status == 0 else {}
            rows = [(data.get(f"i{n}") or {}).get("issue") for n in range(len(part))]
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            continue
        found.update({ref: row for ref, row in zip(part, rows) if _is_an_issue(row)})
    return found
