"""Where the last full triage sent each row of Needs me (ADR-033, ADR-026).

:mod:`openloops.needs_me` reads no network, so it cannot tell whether an issue changed since
it was judged. A full triage can: it reads every item, and :func:`keep` writes where each one
goes, by row id, in one file per board. :func:`recent` gives that back while it is fresh. An
older one is not used, and that is said: a list that is too long is better than one that
hides a change. What this machine can see by itself is looked at every time: a place holds
the :func:`print_of` its row, and is not used for a row that says something else now.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Mapping, MutableMapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

__all__ = [
    "DFLT_MAX_AGE",
    "forget",
    "keep",
    "place_of",
    "places_store",
    "print_of",
    "recent",
]

#: How old the last full triage may be before its places are not used.
DFLT_MAX_AGE = timedelta(hours=6)
#: How far ahead of this clock its time may be (two machines, a clock set back).
_CLOCK_SLACK = timedelta(minutes=5)
#: What a row says by itself. Not its ``why`` nor its severity: they hold ages.
_SAYS = ("title", "kind", "tier", "issue", "state")

Place = dict[str, Any]


def places_store(rootdir: str | Path | None = None) -> MutableMapping[str, str]:
    """``<data dir>/triage-places/``: one file per board, written over by each full triage."""
    from openloops.store import AtomicTextFiles, data_dir

    return AtomicTextFiles(Path(rootdir) if rootdir else data_dir() / "triage-places")


def _key(board: str | Path) -> str:
    """The file of one board: two boards can have two piles, whose rows share their ids."""
    path = str(Path(board).expanduser().resolve())
    return f"{hashlib.sha256(path.encode()).hexdigest()[:12]}.json"


def print_of(row: Mapping[str, Any]) -> str:
    """A short digest of what *row* says, the same from one hour to the next.

    >>> row = {'title': 'Pick a name', 'kind': 'ask', 'state': 'open', 'why': 'asked today'}
    >>> print_of(row) == print_of({**row, 'why': 'asked 2 days ago'})
    True
    >>> print_of(row) == print_of({**row, 'state': 'unread'})
    False
    """
    says = json.dumps([row.get(k) for k in _SAYS], ensure_ascii=False, default=str)
    return hashlib.sha256(says.encode()).hexdigest()[:12]


def place_of(row: Mapping[str, Any], *, item: str, sorted_: Mapping[str, Any]) -> Place:
    """The place of *row*, which is about *item*, from what
    :func:`openloops.triage.sort_out` says of that item. ``repeats`` names the item it is a
    duplicate of, when that is why it goes to the closing list."""
    return {
        "item": item,
        "print": print_of(row),
        "to": sorted_["to"],
        "why": sorted_["why"],
        "urgency": (sorted_["held"].get("urgency") or {}).get("value"),
        "repeats": sorted_.get("repeats"),
    }


def keep(
    places: Mapping[str, Place],
    *,
    board: str | Path,
    store: MutableMapping[str, str],
    at: datetime,
    note: str = "",
) -> None:
    """Keep the *places* of the rows of *board*, read at *at* (before the first item was
    read). *note*: what the pass could not do, for whoever shows the list."""
    record = {"v": 1, "at": at.isoformat(timespec="seconds"), "note": note,
              "rows": dict(places)}  # fmt: skip
    store[_key(board)] = json.dumps(record, indent=1, ensure_ascii=False)


def _checked(record: Any) -> tuple[datetime, dict[str, Place], str]:
    at, rows = datetime.fromisoformat(record["at"]), record["rows"]
    if at.tzinfo is None:
        raise ValueError("a time without its zone")
    for place in rows.values():
        texts = [place["item"], place["print"], place["to"]]
        texts += [place.get(k) or "" for k in ("urgency", "repeats")]
        if not all(isinstance(t, str) for t in texts):
            raise ValueError("a place that is not text")
    return at, dict(rows), str(record.get("note") or "")


def recent(
    store: Mapping[str, str],
    *,
    board: str | Path,
    now: datetime | None = None,
    max_age: timedelta = DFLT_MAX_AGE,
) -> tuple[dict[str, Place], str]:
    """The places of the last full triage of *board*, and a note: why they are not used, or
    what that pass could not do. No places and ``""`` when there never was one."""
    now = now or datetime.now(timezone.utc)
    try:
        text = store[_key(board)]
    except KeyError:
        return {}, ""
    except (OSError, ValueError) as exc:
        return {}, f"the last triage cannot be read: {exc}"
    try:
        at, rows, note = _checked(json.loads(text))
    except (KeyError, ValueError, TypeError, AttributeError) as exc:
        return {}, f"the last triage cannot be read: {type(exc).__name__}: {exc}"
    if not -_CLOCK_SLACK <= now - at <= max_age:
        said = at.astimezone().strftime("%d %b %H:%M")
        return {}, f"the last triage is from {said}: nothing is left out"
    return rows, note


def forget(items: Collection[str], *, store: MutableMapping[str, str]) -> None:
    """Drop the places of *items* on every board: judged anew, they are listed until the
    next full triage. A file that cannot be read is left alone: it is not used either."""
    items = set(items)
    for key in list(store):
        try:
            record = json.loads(store[key])
            rows = _checked(record)[1]
        except (OSError, KeyError, ValueError, TypeError, AttributeError):
            continue
        left = {row: p for row, p in rows.items() if p["item"] not in items}
        if len(left) < len(rows):
            store[key] = json.dumps({**record, "rows": left}, indent=1, ensure_ascii=False)
