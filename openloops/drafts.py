"""Unsent drafts that need the person, for :mod:`openloops.needs_me` (#447).

correspond keeps one record per outgoing message, from draft to sent (``correspond
drafts``). A draft that merely exists is no news: it is listed there, always. It needs the
person on a **symptom** only: it was to go out by a time that has passed or is near, it
went stale (others wrote since, or its date passed), or it was made elsewhere and the
rulebook would stop its send.

The records are read each time and never copied, and a message's text is never read. They
are private words to other people, so the source is for this machine: it is not one of
those the board or the delivered weekly page is made from.

>>> from datetime import datetime, timezone
>>> now = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
>>> made = {"id": "d1", "state": "ready", "subject": "The export"}
>>> draft_rows([made], now)
[]
>>> [row] = draft_rows([{**made, "send_by": "2026-12-18T09:00:00Z"}], now)
>>> row["tier"], row["why"]
('escalated', 'was to go out 2 days ago, and is not sent')
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

from openloops import loops as _loops
from openloops import needs_me as _nm
from openloops.visible_text import visible

__all__ = ["DFLT_HORIZON", "draft_rows", "drafts_source"]

#: A draft whose time to go out is this near is shown.
DFLT_HORIZON = timedelta(hours=24)

#: The states in which nothing is left to send.
_ENDED = frozenset({"sent", "abandoned"})
#: correspond's word for a draft that goes stale when others write in the conversation.
_MOVED = "conversation_moved"


def _time(value: Any) -> datetime | None:
    """A time of the record as correspond reads it: a bare date is the whole of that day,
    and a time without a zone is UTC."""
    text = value.strip().replace("Z", "+00:00") if isinstance(value, str) else ""
    try:
        at = datetime.fromisoformat(text)
        if len(text) == len("2026-12-20"):
            at = at.replace(hour=23, minute=59, second=59)
        return _loops.to_utc(at if at.tzinfo else at.replace(tzinfo=timezone.utc))
    except (ValueError, OverflowError):
        return None


def _symptom(
    record: Mapping[str, Any], now: datetime, horizon: timedelta
) -> tuple[str, str, str] | None:
    """``(tier, severity, why)`` of what is wrong with a draft, the worst first."""
    by = _time(record.get("send_by"))
    if by and by < now:
        days = (now - by).days
        ago = _nm._ago(days) if days else "less than a day ago"
        return "escalated", "high", f"was to go out {ago}, and is not sent"
    if record.get("state") == "stale":
        moved = record.get("stale_when") == _MOVED
        why = "others wrote since it was made" if moved else "its date has passed"
        return "decide", "medium", f"stale: {why}; write it again or drop it"
    if (over := _time(record.get("stale_when"))) and over < now:
        return (
            "decide",
            "medium",
            "stale: its date has passed; write it again or drop it",
        )
    if by and by - now <= horizon:
        hours = max(1, round((by - now).total_seconds() / 3600))
        return "decide", "high", f"to go out within {hours} h, and is not sent"
    check = record.get("check")
    blocked = isinstance(check, Mapping) and check.get("outcome") == "block"
    if record.get("origin") == "adopted" and blocked:
        said = " ".join(str(check.get("line") or "").split())[:160]
        return "decide", "medium", f"the rulebook would stop it: {said}".rstrip(": ")
    return None


def draft_rows(
    records: Iterable[Mapping[str, Any]],
    now: datetime,
    *,
    horizon: timedelta = DFLT_HORIZON,
) -> list[_nm.Row]:
    """The drafts with a symptom, one row each, from correspond's records. Pure."""
    rows = []
    for record in records:
        if not isinstance(record, Mapping) or record.get("state") in _ENDED:
            continue
        if not (found := _symptom(record, now, horizon)):
            continue
        tier, severity, why = found
        ref = str(record.get("id") or "")
        to = record.get("ref") or ""
        rows.append(
            _nm._row(
                "drafts",
                ref,
                kind="draft",
                tier=tier,
                severity=severity,
                title=visible(
                    record.get("subject") or record.get("intent") or f"To {to}"
                ),
                why=visible(f"{why} ({to})" if to else why),
                at=_nm._iso(record.get("state_at") or record.get("created_at")),
                act=f"correspond send-draft {ref} --dry-run",
            )
        )
    return rows


def drafts_source(now: datetime) -> list[_nm.Row]:
    """The rows of the records on this machine. Reads files only, no mailbox."""
    try:
        from correspond.drafts import drafts
    except ImportError:
        raise _nm.SourceMissing("not installed: correspond keeps the drafts") from None
    return draft_rows(drafts(), now)
