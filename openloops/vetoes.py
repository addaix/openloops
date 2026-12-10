"""How the owner answered the decisions agents made on their own (ADR-010, #358).

ADR-010 lets an agent decide a reversible, clearly recommended choice and record it in an
``agent-decided`` issue that the owner can keep or veto from the board. The vetoes are the
evidence for tightening or loosening that eligibility test, but a veto is only a comment
on the issue, so nothing showed the rate. :func:`veto_counts` reads it: over a window,
each ``agent-decided`` issue the owner's login opened is

- ``kept``: the board's receiver commented "Kept by the owner.";
- ``vetoed``: it commented "Vetoed by the owner.";
- ``closed``: closed with neither (closed by hand: the decision stands);
- ``unanswered``: open with neither.

Only comments by the authenticated login count, and the newest answer wins. An issue
someone else opened carries the label without being a record (an issue template can apply
it), so it is left out and counted as ``not_owner``. Reads only.

>>> classify({"state": "OPEN", "comments": []}, me="me")
'unanswered'
>>> classify({"state": "CLOSED", "comments": [
...     {"author": "me", "body": "Vetoed by the owner.\\n<!-- ptb:1 -->"},
...     {"author": "x", "body": "Kept by the owner."}]}, me="me")
'vetoed'
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from typing import Any

__all__ = ["ANSWERS", "STATES", "classify", "veto_counts"]

#: The first words of the receiver's comment for each answer (``receiver.md``, ADR-010).
ANSWERS: Mapping[str, str] = {
    "kept": "Kept by the owner.",
    "vetoed": "Vetoed by the owner.",
}
#: Every state a row can have, in the order they are reported.
STATES = ("kept", "vetoed", "closed", "unanswered")

DFLT_DAYS = 30
#: Comments read per issue (the newest), and how long one ``gh`` call may take.
DFLT_COMMENTS = 50
DFLT_TIMEOUT = 60
LABEL = "agent-decided"

_QUERY = (
    """
query($q: String!, $endCursor: String) {
  search(query: $q, type: ISSUE, first: 50, after: $endCursor) {
    nodes { ... on Issue {
      number title url state createdAt closedAt
      author { login } repository { nameWithOwner }
      comments(last: %d) { nodes { body createdAt author { login } } }
    } }
    pageInfo { hasNextPage endCursor }
  }
}
"""
    % DFLT_COMMENTS
)


def classify(issue: Mapping[str, Any], *, me: str) -> str:
    """The state of one issue (one of :data:`STATES`), from its ``state`` and its
    ``comments`` (``{author, body}``, oldest first): the newest answer by ``me`` wins."""
    for comment in reversed(list(issue.get("comments") or ())):
        if comment.get("author") != me:
            continue
        first = (comment.get("body") or "").lstrip()
        for state, words in ANSWERS.items():
            if first.startswith(words):
                return state
    return "closed" if str(issue.get("state", "")).upper() == "CLOSED" else "unanswered"


def _gh(args: Sequence[str], *, timeout: float) -> str:
    from openloops.obligations import _gh as gh

    return gh(list(args), timeout=timeout)


def veto_counts(
    *,
    days: int = DFLT_DAYS,
    owners: Sequence[str] | None = None,
    now: datetime | None = None,
    run_gh: Callable[..., str] | None = None,
    login: str | None = None,
) -> dict[str, Any]:
    """How the ``agent-decided`` issues opened in the last ``days`` were answered.

    One GraphQL search per owner (open and closed issues, newest comments included).
    Returns ``{listed, days, since, owners, rows, counts, veto_rate, errors}``: each row
    is ``{ref, title, url, created, state}``; ``counts`` has one entry per state plus
    ``total`` and ``not_owner``; ``veto_rate`` is vetoed over answered (kept + vetoed),
    ``None`` when nothing was answered. ``listed`` is ``False`` when no owner could be
    read, so "no vetoes" is never read off a failure.
    """
    from openloops.obligations import GhUnavailable, configured_owners

    run = run_gh or _gh
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=days)).date().isoformat()
    report: dict[str, Any] = {
        "listed": False, "days": days, "since": since, "owners": [], "rows": [],
        "counts": {}, "veto_rate": None, "errors": [],
    }  # fmt: skip
    try:
        owners = tuple(owners) if owners else configured_owners()
        me = (
            login
            if login is not None
            else run(["api", "user", "--jq", ".login"], timeout=DFLT_TIMEOUT).strip()
        )
    except GhUnavailable as exc:
        report["errors"].append(str(exc))
        return report
    report["owners"] = list(owners)
    not_owner = 0
    for owner in owners:
        q = f"user:{owner} is:issue label:{LABEL} created:>={since}"
        try:
            out = run(
                ["api", "graphql", "--paginate", "-f", f"query={_QUERY}", "-F", f"q={q}",
                 "--jq", ".data.search.nodes[]"],
                timeout=DFLT_TIMEOUT,
            )  # fmt: skip
        except GhUnavailable as exc:
            report["errors"].append(f"{owner}: {exc}")
            continue
        report["listed"] = True
        for line in (out or "").splitlines():
            if not line.strip():
                continue
            node = json.loads(line)
            if ((node.get("author") or {}).get("login")) != me:
                not_owner += 1
                continue
            issue = {
                "state": node.get("state"),
                "comments": [
                    {
                        "author": (c.get("author") or {}).get("login"),
                        "body": c.get("body"),
                    }
                    for c in ((node.get("comments") or {}).get("nodes") or ())
                ],
            }
            repo = (node.get("repository") or {}).get("nameWithOwner", "")
            report["rows"].append({
                "ref": f"{repo}#{node.get('number')}",
                "title": node.get("title") or "",
                "url": node.get("url") or "",
                "created": str(node.get("createdAt") or ""),
                "state": classify(issue, me=me),
            })  # fmt: skip
    rows = report["rows"]
    rows.sort(key=lambda r: (STATES.index(r["state"]), r["created"]))
    counts = {state: sum(1 for r in rows if r["state"] == state) for state in STATES}
    counts["total"] = len(rows)
    counts["not_owner"] = not_owner
    report["counts"] = counts
    answered = counts["kept"] + counts["vetoed"]
    report["veto_rate"] = round(counts["vetoed"] / answered, 3) if answered else None
    return report
