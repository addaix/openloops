"""How the owner answered the decisions agents made on their own (ADR-010, #358).

ADR-010 lets an agent decide a reversible, clearly recommended choice and record it in an
``agent-decided`` issue that the owner can keep or veto from the board. The vetoes are the
evidence for tightening or loosening that eligibility test, but a veto is only a comment
on the issue, so nothing showed the rate. :func:`veto_counts` reads it: over a window,
each ``agent-decided`` issue the owner's login opened is

- ``kept`` or ``vetoed``: the board's receiver recorded that answer;
- ``hand``: no board answer, but the owner's login commented by hand (a veto may be
  written by hand, ``openloops-needs-human``): read it, it is not counted as either.
  The comment of a close by voice is not one: an assistant wrote it (ADR-020);
- ``closed``: closed with neither (closed by hand: the decision stands);
- ``unanswered``: open with neither.

A board answer is a comment by the authenticated login whose last line is the receiver's
``<!-- ptb:<event> -->`` marker (``receiver.md``'s comment template): its header
``**Owner, via the phone task board (...):** Keep`` (or ``Veto``), or a line saying "Kept
by the owner." (or "Vetoed by the owner."), outside the quoted note (``> `` lines, which
are store text). The newest answer wins, and a newer "Retracted by the owner" (an undo)
whose line names an answer first (Keep, Veto, or "answer", after at most a few words
such as "the" or "my") cancels the answers before it; one that takes back anything else
leaves them standing, even when its line mentions an answer later. A comment saying both is ``hand``. A hand comment
never overrides a board answer. An issue someone else opened carries the label without
being a record (an issue template can apply it), so it is left out and counted as
``not_owner``. Reads only.

Limits, all on GitHub's side: a search returns at most 1000 issues per owner, only the
newest :data:`DFLT_COMMENTS` comments of an issue are read, and the window is on the day
an issue was opened, not the day it was answered.

>>> veto = "**Owner, via the phone task board (2026-12-01 10:00):** Veto\\n\\n> Keep it\\n\\nA worker reverts it.\\n<!-- ptb:7 -->"
>>> classify({"state": "OPEN", "comments": [{"author": "me", "body": veto}]}, me="me")
'vetoed'
>>> classify({"state": "OPEN", "comments": []}, me="me")
'unanswered'
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from typing import Any

from openloops.base import record_lines
from openloops.word_close import is_word_close

__all__ = ["ANSWERS", "STATES", "classify", "veto_counts"]

_HEADER = r"^\*\*Owner, via the phone task board \([^)\n]*\):\*\*[ \t]*"
#: How a board comment's own text (not its quoted note) says each answer: the header's
#: answer, or the receiver's sentence (``receiver.md``, ADR-010).
ANSWERS: Mapping[str, re.Pattern[str]] = {
    "kept": re.compile(rf"(?im)(?:{_HEADER}Keep\b|\bKept by the owner\b)"),
    "vetoed": re.compile(rf"(?im)(?:{_HEADER}Veto\b|\bVetoed by the owner\b)"),
}
#: The rest of the retraction's own line; a lone CR ends a line too (#368).
_RETRACTED = re.compile(r"(?i)\bRetracted by the owner\b([^\r\n]*)")
#: What a retraction must name, first, to take back an answer ("Retracted by the owner:
#: Keep", or "...: the answer"): an undo of a note or another action leaves the answer
#: before it standing, even when its words mention one ("the note on my answer", "the
#: skip (keep it for later)", #368).
#: The answer must end its clause (#431): "...: the Veto reason", "...: my Veto note",
#: "...: the **Veto** reason", "...: the Keep-for-later skip" or "...: Veto? no, the note"
#: undo something else. After the answer (and any closing markup or quote) comes
#: punctuation, the end of the line, a dash or parenthesis, "answer"/"decision", "and",
#: or a place or reason ("the answer above", "Keep by mistake", "the Keep sent in error").
#: Quotes and markup before the answer are taken only after a lead-in word, so no two
#: parts of the pattern compete for the same characters (linear time).
_LEADS = (
    r"the|my|your|his|their|this|that|earlier|previous|last|latest|prior|original|"
    r"accidental|mistaken|board|board['’]s|most\s+recent|owner['’]s"
)
_MARKS = "['\"‘“`*_~\\[]"
_CLOSES = "['\"’”`*_~\\]]"
_NAMES_AN_ANSWER = re.compile(
    rf"(?i)^[\W_]*(?:(?:(?:{_LEADS})\s+)+{_MARKS}*)?"
    r"(?:Keep|Kept|Veto|Vetoed|answer)"  # the end check below keeps out Keeping, answer's
    rf"(?={_CLOSES}*(?:[.,;:)!…]|\s*$|\s+[-–—(]|\s*\("
    r"|\s+(?:answer|decision|and)\b"
    r"|(?:\s+(?:sent|tapped|given|made|pressed))?\s+(?:in\s+error|by\s+mistake)\b"
    r"|\s+(?:above|below|before|earlier|again)\s*(?:[.,;:)!…]|$)))"
)
_MARKER = re.compile(r"<!--\s*ptb:[^>]*-->\s*\Z")
#: Every state a row can have, in the order they are reported.
STATES = ("kept", "vetoed", "hand", "closed", "unanswered")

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
    ``comments`` (``{author, body}``, oldest first): the newest board answer by ``me``
    wins, unless a newer retraction cancels it."""
    by_hand = False
    for comment in reversed(list(issue.get("comments") or ())):
        if comment.get("author") != me:
            continue
        body = comment.get("body") or ""
        if is_word_close(body):  # the assistant's words, never the owner's answer
            continue
        if not _MARKER.search(body):
            by_hand = True
            continue
        # split on "\n" alone: the receiver quotes the note line by line on "\n"
        own = "\n".join(
            line for line in body.split("\n") if not line.lstrip().startswith(">")
        )
        if retracted := _RETRACTED.search(own):
            if _NAMES_AN_ANSWER.match(retracted.group(1)):  # on its own line only
                break  # an undo of the answer: the answers before it no longer count
            continue
        said = [state for state, pattern in ANSWERS.items() if pattern.search(own)]
        if len(said) == 1:
            return said[0]
        if said:  # says both: nothing to count, read it
            return "hand"
    if by_hand:
        return "hand"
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
        for line in record_lines(out):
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
