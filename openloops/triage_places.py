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
import time
from collections.abc import Collection, Mapping, MutableMapping, Sequence
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from openloops.store import one_pass_at_a_time
from openloops.triage import _name, said

__all__ = [
    "DFLT_MAX_AGE",
    "drop",
    "forget",
    "judged_tasks",
    "keep",
    "place_of",
    "places_store",
    "print_of",
    "recent",
    "writing",
]

#: How old the last full triage may be before its places are not used.
DFLT_MAX_AGE = timedelta(hours=6)
#: How far ahead of this clock its time may be (two machines, a clock set back).
_CLOCK_SLACK = timedelta(minutes=5)
#: What a row says by itself. Not its ``why`` nor its severity: they hold ages.
_SAYS = ("title", "kind", "tier", "issue", "says")

Place = dict[str, Any]


def places_store(rootdir: str | Path | None = None) -> MutableMapping[str, str]:
    """``<data dir>/triage-places/``: one file per board, written over by each full triage."""
    from openloops.store import AtomicTextFiles, data_dir

    return AtomicTextFiles(Path(rootdir) if rootdir else data_dir() / "triage-places")


def _key(board: str | Path) -> str:
    """The file of one board: two boards can have two piles, whose rows share their ids."""
    path = str(Path(board).expanduser().resolve())
    return f"{hashlib.sha256(path.encode()).hexdigest()[:12]}.json"


@contextmanager
def writing(store: MutableMapping[str, str], *, patience: float = 10):
    """Hold the *store* while its files are changed, waiting up to *patience* seconds: an
    import made during a pass must not have its :func:`forget` written over."""
    until = time.monotonic() + patience
    while True:
        lock = one_pass_at_a_time(store, what="change of the triage places")
        try:
            lock.__enter__()
            break
        except BlockingIOError:
            if time.monotonic() > until:
                raise
            time.sleep(0.05)
    try:
        yield
    finally:
        lock.__exit__(None, None, None)


def print_of(row: Mapping[str, Any]) -> str:
    """A short digest of what *row* says, the same from one hour to the next.

    >>> row = {'title': 'Pick a name', 'kind': 'ask', 'says': '1f', 'why': 'asked today'}
    >>> print_of(row) == print_of({**row, 'why': 'asked 2 days ago'})
    True
    >>> print_of(row) == print_of({**row, 'says': '2e'})
    False
    """
    says = json.dumps([row.get(k) for k in _SAYS], default=str)
    return hashlib.sha256(says.encode()).hexdigest()[:12]


def place_of(
    row: Mapping[str, Any],
    *,
    item: str,
    sorted_: Mapping[str, Any],
    told: Sequence[Mapping[str, Any]] = (),
) -> Place:
    """The place of *row*, which is about *item*, from what
    :func:`openloops.triage.sort_out` says of that item. ``repeats`` names the item it is a
    duplicate of, when that is why it goes to the closing list; ``told``, what was judged
    of it (:func:`openloops.triage.told`)."""
    repeats = sorted_.get("repeats")
    return {
        "item": _name(item),
        "print": print_of(row),
        "to": sorted_["to"],
        "why": sorted_["why"],
        "urgency": (sorted_["held"].get("urgency") or {}).get("value"),
        "importance": (sorted_["held"].get("importance") or {}).get("value"),
        "repeats": _name(repeats) if repeats else None,
        "told": [dict(line) for line in told],
    }


def judged_tasks(places: Mapping[str, Place]) -> dict[str, dict[str, Any]]:
    """What was judged of each task, by its id, for its card on the board: ``{to, why,
    passes}``, a pass being ``{by, at, says: [[dimension, value, why, detail]]}``, newest first.

    >>> line = dict(dim='stale', value='no', why='asked', detail='', by='p', at='2026-12-01T09:00:00Z', left='')
    >>> found = judged_tasks({'tasks:a/b#1': {'to': 'agent', 'why': 'w', 'told': [line]}})
    >>> found['a/b#1']['passes']
    [{'by': 'p', 'at': '2026-12-01T09:00:00Z', 'says': [['stale', 'no', 'asked', '']]}]
    """
    found = {}
    for row_id, place in places.items():
        source, _, ref = row_id.partition(":")
        if source != "tasks" or not place.get("told"):
            continue
        passes: dict[tuple[str, str], list[list[str]]] = {}
        for line in place["told"]:
            old = f" (to judge again: {line['left']})" if line["left"] else ""
            passes.setdefault((line["at"], line["by"]), []).append(
                [
                    line["dim"].replace("_", " "),
                    said(line["value"]) + old,
                    line["why"],
                    line["detail"],
                ]
            )
        found[ref] = {"to": place["to"], "why": place["why"],
                      "passes": [{"by": by, "at": at, "says": says}
                                 for (at, by), says in sorted(passes.items(), reverse=True)]}  # fmt: skip
    return found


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
    store[_key(board)] = json.dumps(record, indent=1)


def drop(board: str | Path, *, store: MutableMapping[str, str]) -> None:
    """Remove the last pass of *board*, so that nothing is left out by it."""
    store.pop(_key(board), None)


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
    items = {_name(i) for i in items}
    for key in list(store):
        try:
            record = json.loads(store[key])
            rows = _checked(record)[1]
        except (OSError, KeyError, ValueError, TypeError, AttributeError):
            continue
        left = {row: p for row, p in rows.items() if p["item"] not in items}
        if len(left) < len(rows):
            store[key] = json.dumps({**record, "rows": left}, indent=1)
