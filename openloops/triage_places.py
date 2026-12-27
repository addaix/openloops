"""Where the last full triage sent each row of Needs me (ADR-033, ADR-026).

:mod:`openloops.needs_me` reads no network, so it cannot tell whether an issue changed since
it was judged. A full triage can: it reads every item, and :func:`keep` writes where each one
goes, by row id, in one file. :func:`recent` gives that back while it is fresh. An older one
is not used, and that is said: a list that is too long is better than one that hides a change.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, MutableMapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

__all__ = ["DFLT_MAX_AGE", "keep", "places_of", "places_store", "recent"]

#: How old the last full triage may be before its places are not used.
DFLT_MAX_AGE = timedelta(hours=6)
#: How far ahead of this clock its time may be (two machines, a clock set back).
_CLOCK_SLACK = timedelta(minutes=5)
_KEY = "latest.json"


def places_store(rootdir: str | Path | None = None) -> MutableMapping[str, str]:
    """``<data dir>/triage-places/``: one file, written over by each full triage."""
    from openloops.store import AtomicTextFiles, data_dir

    return AtomicTextFiles(Path(rootdir) if rootdir else data_dir() / "triage-places")


def places_of(
    rows: Mapping[str, str], sorted_: Mapping[str, Mapping[str, Any]]
) -> dict[str, dict[str, Any]]:
    """The place of each Needs me row: *rows* gives the item each row id is about, *sorted_*
    each item's ``{to, why, judged}``. A row whose item was not read has none.

    >>> places_of({'tasks:a/b#1': 'a/b#1', 'asks:q': 'asks:q'},
    ...           {'a/b#1': {'to': 'agent', 'why': 'w', 'judged': {'urgency': 'now'}}})
    {'tasks:a/b#1': {'to': 'agent', 'why': 'w', 'urgency': 'now'}}
    """
    return {
        row: {"to": item["to"], "why": item["why"], "urgency": item["judged"].get("urgency")}
        for row, ident in rows.items()
        if (item := sorted_.get(ident))
    }  # fmt: skip


def keep(
    places: Mapping[str, Mapping[str, Any]],
    *,
    store: MutableMapping[str, str],
    at: datetime,
) -> None:
    """Keep *places*, read at *at* (before the first item was read)."""
    record = {"v": 1, "at": at.isoformat(timespec="seconds"), "rows": dict(places)}
    store[_KEY] = json.dumps(record, indent=1, ensure_ascii=False)


def recent(
    store: Mapping[str, str],
    *,
    now: datetime | None = None,
    max_age: timedelta = DFLT_MAX_AGE,
) -> tuple[dict[str, dict[str, Any]], str]:
    """The places of the last full triage and ``""``; or none, and why they are not used
    (``""`` when there never was one)."""
    now = now or datetime.now(timezone.utc)
    try:
        record = json.loads(store[_KEY])
        at, rows = datetime.fromisoformat(record["at"]), record["rows"]
        if not all(isinstance(p, Mapping) and p.get("to") for p in rows.values()):
            raise ValueError("a place without a destination")
        age = now - at
    except KeyError as exc:
        return {}, "" if exc.args == (_KEY,) else f"the last triage cannot be read: {exc}"
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        return {}, f"the last triage cannot be read: {exc}"
    if not -_CLOCK_SLACK <= age <= max_age:
        said = at.astimezone().strftime("%d %b %H:%M")
        return {}, f"the last triage is from {said}: nothing is left out"
    return dict(rows), ""
