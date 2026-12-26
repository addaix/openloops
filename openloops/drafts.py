"""Unsent drafts that need the person, for :mod:`openloops.needs_me` (#447).

correspond keeps one record per outgoing message, from draft to sent (``correspond
drafts``). A draft that merely exists is no news: it is listed there, always. It needs the
person on a **symptom** only: it was to go out by a time that has passed or is near, it
went stale (others wrote since, or its date passed), its send failed and may have gone
out, or it was made elsewhere and the rulebook would stop it.

The records are asked of the ``correspond`` command each time and never copied; a
message's text is not part of them. They are private words to other people, so the source
is for this machine: the board and the delivered weekly page are made without it.

>>> from datetime import datetime, timezone
>>> now = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
>>> made = {"id": "d1", "state": "ready", "subject": "The export"}
>>> late = {**made, "id": "d2", "send_by": "2026-12-18T09:00:00Z"}
>>> found = drafts_report([made, late], now)
>>> [(row["ref"], row["tier"], row["why"]) for row in found["rows"]]
[('d2', 'escalated', 'was to go out 2 days ago, and is not sent')]
"""

from __future__ import annotations

import json
import math
import re
import shutil
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta, timezone
from typing import Any, NamedTuple

from openloops import loops as _loops
from openloops import needs_me as _nm
from openloops.owner_command import hear
from openloops.visible_text import visible

__all__ = ["DFLT_HORIZON", "drafts_report", "drafts_source"]

#: A draft whose time to go out is this near is shown.
DFLT_HORIZON = timedelta(hours=24)

#: What is asked: the records as JSON, without any message's text.
COMMAND = ("correspond", "drafts", "--json")
#: As much of its answer as is read. It lists every message ever sent, about 1.5 KB each.
MAX_BYTES = 64 << 20

#: The states in which nothing is left to send.
_ENDED = frozenset({"sent", "abandoned"})
#: correspond's word for a draft that goes stale when others write in the conversation.
_MOVED = "conversation_moved"
_ID = re.compile(r"[\w-]{1,80}")


class _Symptom(NamedTuple):
    tier: str
    severity: str
    why: str
    since: datetime | None = None  #: when it began, when it is not the last change
    can_send: bool = True  #: whether ``correspond send-draft`` is the next step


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


def _may_have_gone(record: Mapping[str, Any]) -> bool:
    """Whether correspond wants the person to look in Sent before anything else: the send
    failed half way, or a message there has the draft's text."""
    box = record.get("mailbox") or {}
    copies = set(box.get("copies") or ()) - set(box.get("dismissed") or ())
    return record.get("state") == "failed" or bool(copies)


def _stale(record: Mapping[str, Any], now: datetime) -> tuple[str, datetime | None]:
    """Why the draft is stale (``""``: it is not), and since when, if by its date."""
    over = _time(record.get("stale_when"))
    if record.get("state") == "stale":
        said = record.get("stale_reason")
        if not said:
            moved = record.get("stale_when") == _MOVED
            said = "others wrote since it was made" if moved else "marked stale"
        return " ".join(str(said).split())[:160], None
    # correspond never ends a held write by its date
    if over and over < now and record.get("state") != "held":
        return "its date has passed", over
    return "", None


def _symptom(
    record: Mapping[str, Any], now: datetime, horizon: timedelta
) -> _Symptom | None:
    """What is wrong with a draft, the worst first; ``None``: nothing yet."""
    by = _time(record.get("send_by"))
    late = bool(by and by < now)
    if _may_have_gone(record):
        why = "it may have gone out already: look there before sending it again"
        return _Symptom("escalated" if late else "decide", "high", why, can_send=False)
    held = record.get("state") == "held"
    unsent = "waits for your approval" if held else "is not sent"
    if by and late:
        days = (now - by).days
        ago = _nm._ago(days) if days else "less than a day ago"
        why = f"was to go out {ago}, and {unsent}"
        return _Symptom("escalated", "high", why, since=by, can_send=not held)
    near = ""
    if by and by - now <= horizon:
        hours = max(1, math.ceil((by - now).total_seconds() / 3600))
        near = f"to go out within {hours} h"
    severity = "high" if near else "medium"
    stale, since = _stale(record, now)
    if stale:
        why = f"stale ({stale}): write it again or drop it"
        return _Symptom(
            "decide", severity, f"{near}; {why}" if near else why, since, False
        )
    if by and near:
        why = f"{near}, and {unsent}"
        return _Symptom("decide", "high", why, by - horizon, can_send=not held)
    check = record.get("check")
    blocked = isinstance(check, Mapping) and check.get("outcome") == "block"
    if record.get("origin") == "adopted" and blocked:
        said = " ".join(str(check.get("line") or "").split())[:160]
        why = f"the rulebook stops it: {said}".rstrip(": ")
        return _Symptom("decide", "medium", why)
    return None


def _row(record: Mapping[str, Any], found: _Symptom) -> _nm.Row:
    ref, to = visible(record.get("id") or ""), record.get("ref") or ""
    adopted = record.get("origin") == "adopted"  # its text is in the mailbox only
    why = found.why + (" (it is in the mail client)" if adopted else "")
    can_send = found.can_send and not adopted and _ID.fullmatch(ref)
    changed = record.get("state_at") or record.get("created_at")
    return _nm._row(
        "drafts",
        ref,
        kind="draft",
        tier=found.tier,
        severity=found.severity,
        title=visible(record.get("subject") or record.get("intent") or f"To {to}"),
        why=visible(f"{why} ({to})" if to else why),
        at=_nm._iso(found.since or _time(changed)),
        act=f"correspond send-draft {ref} --dry-run" if can_send else "",
    )


def _unread(count: int) -> str:
    return f"{count} record{'' if count == 1 else 's'} could not be read"


def drafts_report(
    records: Iterable[Mapping[str, Any]],
    now: datetime,
    *,
    horizon: timedelta = DFLT_HORIZON,
) -> dict[str, Any]:
    """The drafts with a symptom as ``rows``, one each, from correspond's records, and
    ``partial``: how many records could not be read, or ``None``. Pure."""
    rows, bad = [], 0
    for record in records:
        try:
            if record.get("state") in _ENDED:
                continue
            if found := _symptom(record, now, horizon):
                rows.append(_row(record, found))
        except (AttributeError, TypeError, ValueError, OverflowError):
            bad += 1  # one odd record never hides the other drafts
    return {"rows": rows, "partial": _unread(bad) if bad else None}


def drafts_source(now: datetime) -> dict[str, Any]:
    """:func:`drafts_report` of this machine's records. Asks no mailbox."""
    if shutil.which(COMMAND[0]) is None:
        raise _nm.SourceMissing("not installed: correspond keeps the drafts")
    heard = hear(COMMAND, max_bytes=MAX_BYTES)
    if heard.problem or heard.cut:
        raise ValueError(heard.problem or "correspond listed too much to read")
    said = json.loads(heard.text)
    if not isinstance(said, Mapping) or not isinstance(said.get("drafts"), list):
        raise ValueError("correspond gave no list of drafts")
    found = drafts_report(said["drafts"], now)
    if damaged := said.get("unreadable"):  # an older correspond does not say
        what = "some records could not be read by correspond"
        if isinstance(damaged, list):
            names = visible(", ".join(str(name)[:80] for name in damaged[:20]))
            what = f"{_unread(len(damaged))} by correspond: {_nm._clip(names, 200)}"
        found["partial"] = "; ".join(filter(None, (found["partial"], what)))
    return found
