"""Replies owed, questions asked and replies awaited, for :mod:`openloops.needs_me` (#447, ADR-032).

acquaint keeps a ledger of asks: who asked or promised what to whom, and who holds the next
move. An ask that is merely open is no news. It needs the person on a **symptom** only: a
date that binds whoever holds the move is past or near, or the wait has been longer than
usual. Three sources come from one reading of the ledger, and an ask is in one of them:
``owed`` (the move is the person's), ``asked`` (their request or question, with a date that
binds the other) and ``awaited`` (the rest of what others owe them).

The ledger is asked of the ``acquaint`` command each time and never copied. It holds private
words about other people, so the sources are for this machine: the board and the delivered
weekly page are made without them.

>>> from datetime import datetime, timezone
>>> now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
>>> ask = {"id": "a1", "kind": "request", "from": "ada", "to": "me", "next": "me",
...        "state": "open", "phase": "requested", "ask": "Send the export",
...        "at": "2026-12-10T09:00:00+00:00"}
>>> dated = {**ask, "id": "a2", "respond_by": {"date": "2026-12-15", "basis": "stated"}}
>>> found = replies_report([("people/ada", ask), ("people/ada", dated)], now)
>>> [(row["ref"], row["tier"], row["why"]) for row in found["owed"]]
[('people/ada/a1', 'decide', 'ada has waited for your answer for 8 days'), ('people/ada/a2', 'escalated', 'you were to answer ada 2 days ago')]
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, NamedTuple

from openloops import loops as _loops
from openloops import needs_me as _nm
from openloops.owner_command import DFLT_TIMEOUT, hear
from openloops.visible_text import visible

__all__ = [
    "DFLT_DELAY",
    "DFLT_HORIZON",
    "SOURCES",
    "Ledgers",
    "read_ledgers",
    "replies_report",
    "reply_sources",
]

#: The sources, in the order they are listed.
SOURCES = ("owed", "asked", "awaited")
#: A date this near is shown.
DFLT_HORIZON = timedelta(hours=24)
#: Business days without a word before an ask with no date is shown.
DFLT_DELAY = 3
#: What a measured delay is held between, in business days: the person's own pace only
#: shortens the wait, and nobody's habit of being late hides an ask for good.
MIN_DELAY, MAX_DELAY = 1, 10
#: A date nobody confirmed holds back the wait for this long, no more: it may be misread.
GUESS_HOLDS = timedelta(days=30)
#: Replies on record before someone's usual delay is measured, and the share it covers.
MIN_REPLIES = 5
USUAL = 0.8

#: How the ledger is asked for.
COMMAND = ("acquaint",)
#: Where the records are. The check it names is on by default, and the flag turns it *off*:
#: with it on, the command goes to the network.
WHERE = ("sync", "status", "--check-visibility", "--json")
LEDGER = "asks.yaml"
MAX_BYTES = 16 << 20
#: Seconds for all the ledgers together, and how many are asked at once.
MAX_SECONDS = 45.0
AT_ONCE = 4

ME = "me"
_STATES = frozenset({"open", "answered", "declined", "withdrawn", "superseded"})
_ASKED = ("request", "question")
_KINDS = (*_ASKED, "offer", "promise")
_MAX_WHY = 300
_SEGMENT = re.compile(r"[a-z0-9][a-z0-9-]*")
_COUNTED = re.compile(r"(\d+) of (\d+) ask")
#: The phases in which someone did reply to an ask.
_REPLIED = frozenset({"countered", "promised", "delivered", "satisfied", "declined"})

LedgerRow = tuple[str, Mapping[str, Any]]


class Ledgers(NamedTuple):
    """Every ask of every record, as ``(record, row)``, and what could not be read."""

    rows: Sequence[LedgerRow] = ()
    problems: Sequence[str] = ()


class _Due(NamedTuple):
    at: datetime
    stated: bool
    answer: bool  #: an answer is due then, not the work itself


# -- one ask --------------------------------------------------------------------------


def _party(value: Any) -> str:
    """Who, as acquaint compares them: in any case."""
    return " ".join(str(value or "").split()).casefold()


def _time(value: Any) -> datetime | None:
    """An ISO time with its offset; ``None`` for anything else (an anchor may be a link)."""
    try:
        at = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        return at.astimezone(timezone.utc) if at.tzinfo else None
    except (ValueError, OverflowError):
        return None


def _date(value: Any, now: datetime) -> tuple[datetime, bool] | None:
    """A date of the ledger as ``(when it is over, whether a message stated it)``."""
    if value is None:
        return None
    basis = value.get("basis", "stated") if isinstance(value, Mapping) else "stated"
    text = str(value.get("date") if isinstance(value, Mapping) else value).strip()
    if at := _time(text):
        return at, basis == "stated"
    day = datetime.strptime(text, "%Y-%m-%d")  # as acquaint: that day, where we are
    over = day.replace(hour=23, minute=59, second=59)
    over = over.replace(tzinfo=now.tzinfo) if now.tzinfo else over.astimezone()
    return over.astimezone(timezone.utc), basis == "stated"


def _phase(row: Mapping[str, Any]) -> str:
    phase = (row.get("view") or {}).get("phase") or row.get("phase")
    return phase or ("promised" if row.get("kind") == "promise" else "requested")


def _opening(row: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The entry the ask was noted with: the first, unless it is of a later time than the
    ask. A row written by hand may have no opening, and its first entry is then a move."""
    first = next(iter(row.get("history") or []), None)
    if not first:
        return None
    noted, asked = _time(first.get("anchor")), _time(row["at"])
    return None if noted and asked and noted > asked else first


def _moves(row: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The entries of the history that moved the ask on: not its opening, nor a re-check
    or a confirmation, which leave it where it was."""
    opening = _opening(row)
    moved, state = [], "open"
    phase = "promised" if row.get("kind") == "promise" else "requested"
    for entry in row.get("history") or []:
        new = entry.get("phase") or phase
        if entry is not opening and (entry.get("state") != state or new != phase):
            moved.append(entry)
        state, phase = entry.get("state"), new
    return moved


def _since(row: Mapping[str, Any], *, handed: bool) -> datetime:
    """When the ask last moved: the message that moved it, else the day it was noted.

    *handed*: someone was given the move by hand since. The ledger does not say in which
    entry, so it is taken to be the first that can be, and a later re-check changes nothing.
    """
    history, moves = row.get("history") or [], _moves(row)
    if handed:
        start = 0 if _opening(row) else -1
        last = max((n for n, e in enumerate(history) if e in moves), default=start)
        later = [e for e in history[last + 1 :] if e.get("note") != "confirmed"]
        moves += later[:1]
    for entry in reversed(moves):
        noted = _nm._iso(entry.get("recorded"))
        if at := _time(entry.get("anchor")) or _time(noted):
            return at
    if at := _time(row["at"]):
        return at
    raise ValueError("no time")


def _after(start: datetime, days: int) -> datetime:
    """*days* business days after *start*.

    >>> _after(datetime(2026, 12, 18, 9), 1).isoformat()  # a Friday
    '2026-12-21T09:00:00'
    """
    while days:
        start += timedelta(days=1)
        days -= start.weekday() < 5
    return start


def _reply_delays(rows: Iterable[LedgerRow]) -> dict[tuple[str, str], timedelta]:
    """How long the one asked usually takes to reply to the one asking, for each two with
    enough replies on record: most of the replies (:data:`USUAL`) came within it."""
    seen: dict[tuple[str, str], list[timedelta]] = {}
    known = set()
    for _, row in rows:
        try:
            first = next(iter(_moves(row)), None)
            opened = first and row["history"][0].get("phase")
            if not first or opened not in (None, "requested") or _same(row) in known:
                continue
            known.add(_same(row))
            if row.get("kind") == "promise":
                continue
            word = first.get("phase") or first.get("state")
            if first.get("by") == "timer" or word not in {*_REPLIED, "answered"}:
                continue
            asked, came = _time(row["at"]), _time(first.get("anchor"))
            if asked and came and came >= asked:
                two = (_party(row["to"]), _party(row["from"]))
                seen.setdefault(two, []).append(came - asked)
        except (AttributeError, KeyError, TypeError):
            continue  # said where the row itself is read
    return {
        two: sorted(delays)[math.ceil(USUAL * len(delays)) - 1]
        for two, delays in seen.items()
        if len(delays) >= MIN_REPLIES
    }


def _binding(
    row: Mapping[str, Any], holder: str, phase: str, now: datetime
) -> list[_Due]:
    """The dates that bind *holder*, the soonest first: the asker is never the one to
    answer, nor the one the work is for the one to deliver it."""
    asker, asked = _party(row["from"]), _party(row["to"])
    customer = asker if row["kind"] in _ASKED else asked
    found = []
    if phase == "requested" and holder != asker:
        found.append((row.get("respond_by"), True))
    if phase != "delivered" and holder != customer:
        found.append((row.get("complete_by"), False))
    dates = [(_date(value, now), answer) for value, answer in found]
    return sorted(_Due(*date, answer) for date, answer in dates if date)


def _same(row: Mapping[str, Any]) -> tuple[str, ...]:
    """What two copies of one ask, on two records, have in common."""
    who = (_party(row.get("from")), _party(row.get("to")))
    return who + tuple(str(row.get(k)) for k in ("kind", "ref", "at", "ask"))


# -- the rows -------------------------------------------------------------------------


def _for(days: int) -> str:
    return f"for {days} day{'' if days == 1 else 's'}" if days else "for hours"


def _dated(
    due: _Due, now: datetime, mine: bool, holder: str, other: str, customer: str
) -> str:
    """*customer* is the one the work is for: not always the *other* of the two, when a
    round gave the move to someone else."""
    what = "answer" if due.answer else "deliver"
    if mine:
        what += f" {other}" if due.answer else f" it to {customer}"
    who = ("you were" if due.at < now else "you are") if mine else f"{holder} "
    if not mine:
        who += "was" if due.at < now else "is"
    if due.at < now:
        days = (now - due.at).days
        return f"{who} to {what} {_nm._ago(days) if days else 'less than a day ago'}"
    hours = max(1, math.ceil((due.at - now).total_seconds() / 3600))
    return f"{who} to {what} within {hours} h"


def _waited(phase: str, days: int, mine: bool, holder: str, other: str) -> str:
    long = _for(days)
    if mine and phase == "delivered":
        return f"{other} has waited {long} to hear whether what they delivered is right"
    if mine and phase == "promised":
        return f"you promised it to {other}, and nothing was said {long}"
    if mine:
        return f"{other} has waited for your answer {long}"
    if phase == "promised":
        return f"{holder} promised it, and nothing was said {long}: follow up"
    return f"no answer from {holder} {long}: follow up"


def _holder(row: Mapping[str, Any]) -> str:
    """Who holds the next move of an open ask, or ``""``: nobody."""
    view = row.get("view") or {}
    if row["state"] not in _STATES or row["kind"] not in _KINDS:
        raise ValueError("a state or kind nobody knows")
    if row.get("register") and (row["state"] == "open" or not row.get("proposed")):
        # its state is kept there; a proposal that was rejected is over here
        if (view.get("register") or {}).get("error"):
            raise ValueError("its register does not answer")
        holder = view["move"]
    elif row["state"] == "open":
        holder = row["next"]  # a round may have handed the move over
    else:
        return ""
    return "" if _party(holder) == "nobody" else _party(holder)


def _found(
    key: str,
    row: Mapping[str, Any],
    now: datetime,
    usual: Mapping[tuple[str, str], timedelta],
    horizon: timedelta,
) -> tuple[str, _nm.Row] | None:
    """The source an ask belongs to and its row there; ``None``: nothing yet."""
    holder, phase = _holder(row), _phase(row)
    asker, asked = _party(row["from"]), _party(row["to"])
    mine = holder == ME
    if not holder or (not mine and ME not in (asker, asked)):
        return None
    # whose move the phase makes it: another holder was given it by hand
    handed = holder != _party((row.get("view") or {}).get("move") or holder)
    if phase == "delivered" and not mine and not handed:
        return None  # the person did their part
    other = asked if holder == asker else asker
    dates = _binding(row, holder, phase, now)
    source = "owed" if mine else "awaited"
    if not mine and dates and asker == ME and row["kind"] in _ASKED:
        source = "asked"

    proposed = bool(row.get("proposed"))
    near = [d for d in dates if d.at - now <= horizon]
    if near:  # the soonest that a message stated says more than a guessed one
        due = min(near, key=lambda d: not d.stated)
        late, sure = due.at < now, due.stated and not proposed
        tier = "escalated" if late and sure else "decide"
        levels = ("high", "medium") if mine else ("medium", "low")
        severity = levels[0] if sure else levels[1]
        customer = asker if row["kind"] in _ASKED else asked
        why = _dated(due, now, mine, holder, other, customer)
        why += "" if due.stated else " (the date is inferred)"
        at = due.at if late else due.at - horizon
    else:
        kept = bool(row.get("register"))
        since = _since(row, handed=handed).astimezone(now.tzinfo)
        if since - now > timedelta(days=1):
            raise ValueError("asked in the future")
        for due in dates:  # still to come: it stands for the wait
            sure = due.stated and not proposed
            if (due.answer or phase == "promised") and (
                sure or now - since < GUESS_HOLDS
            ):
                return None
        at = _patience(since, usual.get((holder, other)), mine)
        if at > now:
            return None
        tier, severity = ("decide", "medium") if mine else ("fired", "low")
        if proposed:
            tier, severity = "capture", "low"
        days = (now - since).days
        if kept:  # the ledger does not know what was said since
            why = (
                f"asked {_nm._ago(days)}, and the move is {'yours' if mine else holder}"
            )
        elif handed:  # when, the ledger does not say
            waited = _for((now - _since(row, handed=False)).days)
            why = f"the move is {'yours' if mine else f'with {holder}'}, given by hand, and the ask has waited {waited}"
        else:
            why = _waited(phase, days, mine, holder, other)
    if proposed:
        why += " (proposed by an agent: confirm or reject it)"
    ref = visible(f"{key}/{row['id']}")
    return source, _nm._row(
        source,
        ref,
        kind="reply",
        tier=tier,
        severity=severity,
        title=visible(_nm._clip(row.get("ask") or "", 200)),
        why=visible(_nm._clip(why, _MAX_WHY)),
        at=_nm._iso(at),
        act=f"acquaint asks {key} --open-only",
    )


def _patience(since: datetime, usual: timedelta | None, mine: bool) -> datetime:
    """Until when a wait that began at *since* is no longer than usual."""
    if usual is None:
        return _after(since, DFLT_DELAY)
    least, most = (MIN_DELAY, DFLT_DELAY) if mine else (DFLT_DELAY, MAX_DELAY)
    return min(max(since + usual, _after(since, least)), _after(since, most))


def _urgency(row: _nm.Row) -> tuple[int, int]:
    return _nm.TIERS.index(row["tier"]), _nm.SEVERITIES.index(row["severity"])


def replies_report(
    rows: Iterable[LedgerRow],
    now: datetime,
    *,
    horizon: timedelta = DFLT_HORIZON,
) -> dict[str, Any]:
    """The asks with a symptom: a list of rows for each of :data:`SOURCES`, and ``bad``,
    how many asks could not be read. *rows* are every ask, the settled ones too: they say
    how long a reply usually takes. *now* carries the zone a bare date is read in. Pure.
    """
    rows = list(rows)
    usual = _reply_delays(rows)
    bad = 0
    copies: dict[tuple[str, ...], dict[str, list[tuple[str, _nm.Row]]]] = {}
    for key, row in rows:
        try:
            if found := _found(key, row, now, usual, horizon):
                copies.setdefault(_same(row), {}).setdefault(key, []).append(found)
        except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
            bad += 1  # one odd ask never hides the others
    report: dict[str, Any] = {name: [] for name in SOURCES}
    for on in copies.values():
        # one ask written on two records is listed from the one where it presses most;
        # two alike on one record are two
        for source, found in min(
            on.values(), key=lambda asks: min(_urgency(r) for _, r in asks)
        ):
            report[source].append(found)
    return {**report, "bad": bad}


# -- reading the ledger ---------------------------------------------------------------


def _root() -> Path:
    """Where acquaint keeps its records, as it says itself."""
    # exit 1: the folder's sync is not as it should be, which is not our question
    heard = hear((*COMMAND, *WHERE), codes=(0, 1))
    if heard.problem:
        raise ValueError(heard.problem)
    try:
        return Path(json.loads(heard.text)["root"])
    except (ValueError, KeyError, TypeError):
        raise ValueError("acquaint did not say where its records are") from None


def _records(root: Path) -> tuple[list[str], int]:
    """The records with a ledger, and how many folders could not be looked into."""
    found, closed = [], 0
    for kind in sorted(filter(_SEGMENT.fullmatch, os.listdir(root))):
        try:
            names = sorted(filter(_SEGMENT.fullmatch, os.listdir(root / kind)))
        except NotADirectoryError:
            continue
        except OSError:
            closed += 1
            continue
        for name in names:
            try:
                (root / kind / name / LEDGER).stat()
                found.append(f"{kind}/{name}")
            except (FileNotFoundError, NotADirectoryError):
                continue
            except OSError:
                closed += 1
    return found, closed


def _asks_of(key: str, now: datetime, timeout: float) -> tuple[list[Any], int] | None:
    """The asks of one record and how many acquaint left out; ``None``: not read."""
    if timeout <= 0:
        return None
    words = (*COMMAND, "asks", key, "--now", now.isoformat(), "--json")
    heard = hear(words, timeout=min(timeout, DFLT_TIMEOUT), max_bytes=MAX_BYTES)
    if heard.problem:
        return None
    try:  # an answer cut short is no JSON
        said = json.loads(heard.text)
        asks = said["asks"]
        listed, total = map(int, _COUNTED.match(said["summary"]).groups())
    except (ValueError, KeyError, TypeError, AttributeError):
        return None  # not an answer we know: said, never read as nothing left out
    return (asks, total - listed) if isinstance(asks, list) else None


def read_ledgers(now: datetime) -> Ledgers:
    """Every ask of this machine's ledger. Opens no message and asks no mailbox.

    :class:`openloops.needs_me.SourceMissing` without acquaint or without records."""
    if shutil.which(COMMAND[0]) is None:
        raise _nm.SourceMissing("not installed: acquaint keeps the asks")
    root = _root()
    if not root.exists():
        raise _nm.SourceMissing("acquaint keeps no records on this machine")
    keys, unread = _records(root)
    until = time.monotonic() + MAX_SECONDS
    with ThreadPoolExecutor(max_workers=AT_ONCE) as pool:
        answers = list(
            pool.map(lambda key: _asks_of(key, now, until - time.monotonic()), keys)
        )
    rows: list[LedgerRow] = []
    left_out = 0
    for key, answer in zip(keys, answers):
        if answer is None:
            unread += 1
            continue
        rows += [(key, row) for row in answer[0]]
        left_out += answer[1]
    problems = []
    if unread:
        problems.append(f"the asks of {unread} record(s) could not be read")
    if left_out:
        problems.append(f"{left_out} ask(s) left out as malformed (acquaint lint)")
    return Ledgers(rows, problems)


def reply_sources(
    read: Callable[[datetime], Ledgers] = read_ledgers,
) -> dict[str, _nm.Source]:
    """The three sources of :func:`openloops.needs_me.needs_me`, from one reading.

    What could not be read is said by each: it may have belonged to any of them."""
    last: dict[datetime, dict[str, Any] | Exception] = {}

    def made_of(now: datetime) -> dict[str, Any]:
        here = _loops.to_utc(now).astimezone()  # a bare date is a day of this place
        ledgers = read(here)
        made = replies_report(ledgers.rows, here)
        problems = list(ledgers.problems)
        if made["bad"]:
            problems.append(f"{made['bad']} ask(s) could not be read")
        return {**made, "partial": "; ".join(problems) or None}

    def report(now: datetime) -> dict[str, Any]:
        if now not in last:
            last.clear()
            try:
                last[now] = made_of(now)
            except Exception as exc:  # the other two do not wait for it again
                last[now] = exc
        made = last[now]
        if isinstance(made, Exception):
            raise made
        return made

    def source(name: str) -> _nm.Source:
        def rows(now: datetime) -> dict[str, Any]:
            made = report(now)
            return {"rows": made[name], "partial": made["partial"]}

        return rows

    return {name: source(name) for name in SOURCES}
