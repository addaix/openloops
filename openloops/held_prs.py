"""Pull requests that wait on you: those held on purpose, and those stalled with no reason.

An agent that cannot land its work opens the PR and stops: a change that needs your
decision, an outside step (DNS, a team's review), a repository it may not merge. Such a
PR is a debt of the same kind as a ``manual-task`` issue, but nothing listed it, so it
waited until someone happened to look.

A PR is **held** when it says so: it is a draft, its body has a line ``Held: <reason>``
(a reason of "none", "no" or "n/a" is no hold), or its title starts with ``HELD``,
``Held:`` or ``[Held]``. That is one marker, read the same way by the
``landed_leftovers`` Stop hook and by the session reaper.

Who the hold waits on may stand beside the reason, on a line of its own (#454)::

    Held: the owner has to pick a name
    Waits-On: owner

The words are those of :data:`WAITS_ON`: ``owner`` (the repository's), ``session``
(another agent session), ``ci``, ``release`` (of something it depends on) and
``upstream`` (another project). Several are separated by commas. Each row gives them in
``waits_on``; no such line, or a word that is not one of these, leaves them out, and an
empty list means unknown, never "nobody". It is a line apart, and not
``Held (owner): ...``, because the other readers of the marker look for ``Held:``
(at the start of its line: no list bullet before it).

A PR that is not held and has
not been updated for ``stale_days`` is **stalled**: nobody said why it is open, and a
person has to decide to land it or close it.

>>> from datetime import datetime, timezone
>>> rows = [{'repository': {'nameWithOwner': 'me/r'}, 'number': 4, 'title': 'HELD for DNS',
...          'url': 'u', 'body': '', 'isDraft': False,
...          'createdAt': '2026-11-01T00:00:00Z', 'updatedAt': '2026-11-02T00:00:00Z'}]
>>> report = held_prs(owners=['me'], prs_source=rows, now=datetime(2026, 12, 3, tzinfo=timezone.utc))
>>> report['counts'], report['rows'][0]['kind'], report['rows'][0]['reason']
({'held': 1, 'stalled': 0, 'total': 1}, 'held', 'title: HELD for DNS')
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Any

from openloops.obligations import (
    GhUnavailable,
    _without_quoted_code,
    configured_owners,
    gh_open_prs,
)

DFLT_STALE_DAYS = 7
HELD, STALLED = "held", "stalled"
_HELD_LINE = re.compile(
    r"^[ \t>*_]*held[*_]*\s*:[*_]*[ \t]*(?P<reason>.*?)[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
_NOT_A_REASON = frozenset({"", "no", "none", "n/a", "na", "-"})
#: Who a hold may be said to wait on.
WAITS_ON = ("owner", "session", "ci", "release", "upstream")
_WAITS_ON_LINE = re.compile(
    r"^[ \t>*_-]*waits-on[*_]*[ \t]*:[*_]*[ \t]*(?P<who>.*)$",
    re.IGNORECASE | re.MULTILINE,
)
#: What follows the words: a remark in parentheses, or after a dash.
_REMARK = re.compile(r"\([^()]*\)|\s[-\u2013\u2014]\s.*")
_HTML_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
#: Case matters: "Held-out validation split" is a title, not a hold.
_HELD_TITLE = re.compile(r"^\s*(HELD\b|Held:|\[Held\])")


def hold_reason(pr: dict[str, Any]) -> str:
    """Why ``pr`` is held, or ``""`` when it is not: a ``Held:`` line, a draft, a title starting "Held".

    >>> hold_reason({'body': 'Adds X.\\n\\nHeld: waits on the owner (a design call)'})
    'waits on the owner (a design call)'
    >>> hold_reason({'isDraft': True}), hold_reason({'title': 'Fix y'})
    ('draft', '')
    """
    for found in _HELD_LINE.finditer(pr.get("body") or ""):
        reason = found.group("reason").strip(" .*_\r")
        if reason.lower() not in _NOT_A_REASON:
            return reason
    if pr.get("isDraft"):
        return "draft"
    title = (pr.get("title") or "").strip()
    if _HELD_TITLE.match(title):
        return f"title: {title}"
    return ""


def hold_waits_on(pr: dict[str, Any]) -> list[str]:
    """Whom the body of ``pr`` says it waits on: the words of :data:`WAITS_ON` on its first
    ``Waits-On:`` line made only of them. ``[]`` is unknown. Every part between commas must
    be such a word (a leading "the" aside, and a remark in parentheses or after a dash), so
    "not the owner" and "neither ci, owner" name nobody. A line quoted in a code block or an
    HTML comment is an example, not a hold (:func:`hold_reason` reads those too). The
    remark itself is not read.

    >>> hold_waits_on({'body': 'Held: a design call\\nWaits-On: owner, CI (the Windows job)'})
    ['owner', 'ci']
    >>> hold_waits_on({'body': 'Held: waits on the owner'}), hold_waits_on({})
    ([], [])
    """
    body = pr.get("body") or ""
    if "waits-on" not in body.lower():
        return []
    body = _HTML_COMMENT.sub("", _without_quoted_code(body))
    for found in _WAITS_ON_LINE.finditer(body):
        parts = _REMARK.sub("", found.group("who")).lower().split(",")
        words = [re.sub(r"^the\s+", "", part.strip(" \t\r.*_`")) for part in parts]
        words = [word for word in dict.fromkeys(words) if word]
        if words and all(word in WAITS_ON for word in words):
            return words
    return []


def _days(stamp: str, now: datetime) -> int:
    try:
        then = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return 0
    return max(0, (now - then).days)


def held_prs(
    *,
    owners: Iterable[str] | None = None,
    stale_days: int = DFLT_STALE_DAYS,
    now: datetime | None = None,
    prs_source: Any = None,
) -> dict[str, Any]:
    """The open PRs you opened that are held, or stalled for ``stale_days``, in one envelope.

    ``prs_source`` is the seam: a callable taking ``owners=`` (default:
    :func:`openloops.obligations.gh_open_prs`) or the rows themselves. As with
    :func:`openloops.obligations.owed`, a listing that failed is ``listed: False`` with
    an ``error``, never an empty list. Rows are held first, then stalled, oldest first.
    A held row's ``waits_on`` lists who it waits on (:data:`WAITS_ON`), empty when unknown.
    """
    now = datetime.now(timezone.utc) if now is None else now
    envelope: dict[str, Any] = {
        "listed": True,
        "error": "",
        "owners": list(owners or ()),
        "truncated": False,
        "stale_days": stale_days,
        "counts": {HELD: 0, STALLED: 0, "total": 0},
        "rows": [],
    }
    try:
        owners = tuple(owners) if owners else configured_owners()
        envelope["owners"] = list(owners)
        if prs_source is None:
            found = gh_open_prs(owners=owners)
        elif callable(prs_source):
            found = prs_source(owners=owners)
        else:
            found = list(prs_source)
    except GhUnavailable as exc:
        return {**envelope, "listed": False, "error": str(exc)}
    envelope["truncated"] = bool(getattr(found, "saturated", ()))
    rows = []
    for pr in found:
        reason = hold_reason(pr)
        idle = _days(pr.get("updatedAt") or pr.get("createdAt"), now)
        if not reason and idle < stale_days:
            continue
        rows.append(
            {
                "kind": HELD if reason else STALLED,
                "repo": (pr.get("repository") or {}).get("nameWithOwner", ""),
                "number": pr.get("number"),
                "title": pr.get("title") or "",
                "url": pr.get("url") or "",
                "age_days": _days(pr.get("createdAt"), now),
                "idle_days": idle,
                "reason": reason or f"no Held: line, untouched {idle}d",
                "waits_on": hold_waits_on(pr) if reason else [],
            }
        )
    rows.sort(key=lambda r: (r["kind"] != HELD, -r["age_days"]))
    for r in rows:
        envelope["counts"][r["kind"]] += 1
    envelope["counts"]["total"] = len(rows)
    envelope["rows"] = rows
    return envelope
