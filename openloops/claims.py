"""Who holds an issue: the claim comments sessions leave, read, and the issues in flight.

A session that takes an issue says so on GitHub (crowsnest's ``crowsnest claim``, ADR 0002
there): the native status ``In progress`` and one comment whose *last line* is a machine
marker, ``<!-- crowsnest-claim {"session": ..., "state": "claimed", "until": ...} -->``.
This module only **reads** them. :func:`parse_body`, :func:`claims_in` and
:func:`holders` are the reader, taken from crowsnest's ``ghclaims`` (they import nothing
from it, and crowsnest depends on openloops, not the reverse); :func:`in_flight` is the
GitHub-side half of "in flight": the issues claimed ``In progress`` across the owners,
each with who holds it, and the stale ones named as such. Nothing is written.

Only a comment by the authenticated login counts as a claim: anyone can write the marker
into a public issue, and a thread that discusses the format quotes it.

>>> body = 'Taking this.\\n\\n<!-- crowsnest-claim {"session": "s-1", "state": "claimed", "until": "2026-12-08T00:00:00Z"} -->'
>>> [c.session for c in claims_in([{"id": 1, "user": {"login": "me"}, "body": body}], author="me")]
['s-1']
>>> claims_in([{"id": 1, "user": {"login": "stranger"}, "body": body}], author="me")
[]
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from openloops.base import record_lines

__all__ = ["Claim", "claims_in", "holders", "in_flight", "parse_body"]

#: The marker every claim comment ends with (crowsnest's comment format, version 1).
MARKER = "crowsnest-claim"
_MARK = re.compile(r"<!--\s*" + MARKER + r"\s+(\{.*\})\s*-->")

#: GitHub's category for In progress and In review: someone has the issue.
HELD_CATEGORY = "started"
HELD_STATUSES = ("In progress", "In review")
IN_PROGRESS = "In progress"

#: How long a claim lasts unless renewed, and how long a status with no live claim and no
#: activity stays "in flight" before it is called stale.
DFLT_HOURS = 24.0
DFLT_STALE_DAYS = 14
#: Comments read per issue (the newest), and how long one ``gh`` call may take.
DFLT_COMMENTS = 30
DFLT_TIMEOUT = 60


@dataclass(frozen=True)
class Claim:
    """One session's claim, as its comment says it."""

    session: str
    state: str
    at: str
    until: str
    comment_id: int = 0
    comment_url: str = ""

    def live(self, now: datetime) -> bool:
        """Whether the claim is still held at ``now``: claimed, and its ``until`` has not passed."""
        return self.state == "claimed" and (_when(self.until) or now) > now

    def as_dict(self) -> dict[str, Any]:
        """The claim as a plain dict."""
        return asdict(self)


def parse_body(body: str) -> dict[str, Any] | None:
    """The claim a comment's body carries, or ``None``: the marker must be its last line,
    so a comment that quotes or discusses one is not a claim.

    >>> parse_body('nothing here') is None
    True
    >>> parse_body('<!-- crowsnest-claim {"v": 1, "session": "x", "state": "claimed"} -->')['state']
    'claimed'
    >>> parse_body('```\\n<!-- crowsnest-claim {"session": "x"} -->\\n```') is None
    True
    """
    lines = [line for line in str(body or "").splitlines() if line.strip()]
    found = _MARK.fullmatch(lines[-1].strip()) if lines else None
    if not found:
        return None
    try:
        doc = json.loads(found.group(1))
    except ValueError:
        return None
    if not isinstance(doc, dict) or not doc.get("session"):
        return None
    return doc


def claims_in(
    comments: Iterable[Mapping[str, Any]], *, author: str | None = None
) -> list[Claim]:
    """Each session's latest claim among ``comments`` (GitHub's issue-comment dicts),
    oldest comment first. With ``author``, only that login's comments count."""
    latest: dict[str, Claim] = {}
    for c in sorted(comments, key=lambda c: int(c.get("id") or 0)):
        login = str(((c.get("user") or {}).get("login")) or "")
        if author is not None and login.lower() != author.lower():
            continue
        doc = parse_body(c.get("body") or "")
        if doc is None:
            continue
        found = Claim(
            session=str(doc["session"]),
            state=str(doc.get("state") or ""),
            at=str(doc.get("at") or ""),
            until=str(doc.get("until") or ""),
            comment_id=int(c.get("id") or 0),
            comment_url=str(c.get("html_url") or ""),
        )
        latest[found.session] = found
    return sorted(latest.values(), key=lambda c: c.comment_id)


def holders(
    claims: Iterable[Claim],
    *,
    status: str | None = None,
    category: str | None = None,
    state: str = "open",
    updated_at: str = "",
    stale_after: float = DFLT_HOURS,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Who holds the issue, first-come first: each live claim; else, when the status
    says someone has it (``category`` ``started``, or by name), no claim still marked
    claimed explains it, and the issue changed within ``stale_after`` hours, one
    ``{'session': '', 'why': ...}``. A closed issue is held by nobody.

    >>> t = datetime(2026, 12, 4, tzinfo=timezone.utc)
    >>> c = Claim('a', 'claimed', '2026-12-04T00:00:00Z', '2026-12-05T00:00:00Z', 1)
    >>> [h['session'] for h in holders([c], now=t)]
    ['a']
    >>> holders([], status='In progress', now=t)[0]['why']
    'status In progress, no claim says who'
    >>> holders([c], state='closed', now=t)
    []
    >>> holders([], status='In progress', updated_at='2026-11-01T00:00:00Z', now=t)
    []
    """
    now = now or datetime.now(timezone.utc)
    if state != "open":
        return []
    claims = list(claims)
    live = [dict(c.as_dict(), why="claimed") for c in claims if c.live(now)]
    if live:
        return live
    held = category == HELD_CATEGORY if category else status in HELD_STATUSES
    explained = any(c.state == "claimed" for c in claims)
    changed = _when(updated_at)
    recent = changed is None or now - changed < timedelta(hours=stale_after)
    if held and not explained and recent:
        return [{"session": "", "why": f"status {status}, no claim says who"}]
    return []


def _when(text: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


# --------------------------------------------------------------------------------
# The issues in flight, from GitHub

_QUERY = (
    """
query($q: String!, $endCursor: String) {
  search(query: $q, type: ISSUE, first: 50, after: $endCursor) {
    nodes { ... on Issue {
      number title url updatedAt repository { nameWithOwner isPrivate }
      comments(last: %d) { nodes { databaseId url body author { login } } }
    } }
    pageInfo { hasNextPage endCursor }
  }
}
"""
    % DFLT_COMMENTS
)


def _gh(args: Sequence[str], *, timeout: float) -> str:
    from openloops.obligations import _gh as gh

    return gh(list(args), timeout=timeout)


def in_flight(
    *,
    owners: Sequence[str] | None = None,
    stale_days: int = DFLT_STALE_DAYS,
    now: datetime | None = None,
    run_gh: Callable[..., str] | None = None,
    login: str | None = None,
) -> dict[str, Any]:
    """The open issues whose native status is ``In progress``, across ``owners``, each with
    who holds it, and the stale ones named. Reads only.

    One GraphQL search per owner returns the issues and their newest comments together,
    so an issue in flight costs no second read. A claim is a comment by the authenticated
    login whose last line is the marker. Each row is ``{ref, title, url, updated, age_days,
    holders: [{session, why, until}], state}``, where ``state`` is ``claimed`` (a live
    claim), ``unexplained`` (the status says someone has it and no claim says who, and the
    issue changed lately) or ``stale`` (no live claim and no activity for ``stale_days``).

    Returns ``{listed, owners, rows, counts, errors}``; ``listed`` is ``False`` when no
    owner could be read at all, so "nothing in flight" is never read off a failure.
    """
    from openloops.obligations import GhUnavailable, configured_owners

    run = run_gh or _gh
    now = now or datetime.now(timezone.utc)
    errors: list[str] = []
    try:
        owners = tuple(owners) if owners else configured_owners()
        me = (
            login
            if login is not None
            else run(["api", "user", "--jq", ".login"], timeout=DFLT_TIMEOUT).strip()
        )
    except GhUnavailable as exc:
        return {
            "listed": False,
            "owners": [],
            "rows": [],
            "counts": {},
            "errors": [str(exc)],
        }
    rows: list[dict[str, Any]] = []
    listed = False
    for owner in owners:
        q = f'user:{owner} is:issue is:open status:"{IN_PROGRESS}"'
        try:
            out = run(
                ["api", "graphql", "--paginate", "-f", f"query={_QUERY}", "-F", f"q={q}",
                 "--jq", ".data.search.nodes[]"],
                timeout=DFLT_TIMEOUT,
            )  # fmt: skip
        except GhUnavailable as exc:
            errors.append(f"{owner}: {exc}")
            continue
        listed = True
        for line in record_lines(out):
            if line.strip():
                rows.append(
                    _row(json.loads(line), me=me, stale_days=stale_days, now=now)
                )
    rows.sort(key=lambda r: (r["state"] != "claimed", -r["age_days"]))
    counts = {"in_flight": len(rows)}
    for state in ("claimed", "unexplained", "stale"):
        counts[state] = sum(1 for r in rows if r["state"] == state)
    return {
        "listed": listed, "owners": list(owners), "rows": rows, "counts": counts, "errors": errors,
    }  # fmt: skip


def _row(
    node: Mapping[str, Any], *, me: str, stale_days: int, now: datetime
) -> dict[str, Any]:
    comments = [
        {"id": c.get("databaseId"), "html_url": c.get("url"), "body": c.get("body"),
         "user": {"login": (c.get("author") or {}).get("login")}}
        for c in ((node.get("comments") or {}).get("nodes") or ())
    ]  # fmt: skip
    claims = claims_in(comments, author=me)
    updated = str(node.get("updatedAt") or "")
    changed = _when(updated)
    age = (now - changed).total_seconds() / 86400 if changed else 0.0
    live = [c for c in claims if c.live(now)]
    if live:
        state = "claimed"
    elif age >= stale_days:
        state = "stale"
    else:
        state = "unexplained"
    return {
        "ref": f"{(node.get('repository') or {}).get('nameWithOwner')}#{node.get('number')}",
        "title": node.get("title") or "",
        "url": node.get("url") or "",
        "updated": updated,
        "age_days": round(age, 1),
        "state": state,
        "holders": [
            {"session": c.session, "why": "claimed", "until": c.until, "at": c.at} for c in live
        ],
    }  # fmt: skip
