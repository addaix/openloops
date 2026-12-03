"""Pull requests that wait on you: those held on purpose, and those stalled with no reason.

An agent that cannot land its work opens the PR and stops: a change that needs your
decision, an outside step (DNS, a team's review), a repository it may not merge. Such a
PR is a debt of the same kind as a ``manual-task`` issue, but nothing listed it, so it
waited until someone happened to look.

A PR is **held** when it says so: it is a draft, its body has a line ``Held: <reason>``
(a reason of "none", "no" or "n/a" is no hold), or its title starts with ``HELD``,
``Held:`` or ``[Held]``. That is one marker, read the same way by the
``landed_leftovers`` Stop hook and by the session reaper. A PR that is not held and has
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

from openloops.obligations import GhUnavailable, configured_owners, gh_open_prs

DFLT_STALE_DAYS = 7
HELD, STALLED = "held", "stalled"
_HELD_LINE = re.compile(
    r"^[ \t>*_]*held[*_]*\s*:[*_]*[ \t]*(?P<reason>.*?)[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)
_NOT_A_REASON = frozenset({"", "no", "none", "n/a", "na", "-"})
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
        reason = found.group("reason").strip(" .*_")
        if reason.lower() not in _NOT_A_REASON:
            return reason
    if pr.get("isDraft"):
        return "draft"
    title = (pr.get("title") or "").strip()
    if _HELD_TITLE.match(title):
        return f"title: {title}"
    return ""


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
            }
        )
    rows.sort(key=lambda r: (r["kind"] != HELD, -r["age_days"]))
    for r in rows:
        envelope["counts"][r["kind"]] += 1
    envelope["counts"]["total"] = len(rows)
    envelope["rows"] = rows
    return envelope
