"""Built, to try: what was built for the person and not tried yet (ADR-034).

An agent that adds a feature without being asked to wait leaves something behind that is
no commitment: nobody owes anything, nothing is late, and yet it is lost when nobody says
it is there. Such a feature is a :class:`ToTry`: a name, what it is in one plain line, the
exact words or link to try it with, how to switch it off, when it was built and where it
came from. It is a sibling of the loop, in a store of its own, so by construction it is
never owed, never pushed, and never in ``ol needs-me``, ``ol review`` or ``ol loops``.

**It clears itself.** An item may name the features that show it was tried, as
``app/feature``. A *usage event* says one was used::

    {"at": "2026-12-31T15:02:11Z", "app": "notes", "feature": "share", "by": "person"}

``by`` is who acted: ``person``, ``agent`` or ``program``. **Only a person's use counts as
trying**: an agent that runs the new command, to test it or for its own work, has tried it
for nobody. ``n`` (default 1) lets one row stand for several uses, as a daily total does.
Any other key is ignored, so this module cannot learn what was typed or read.

Where the events come from is a seam: ``usage=`` takes callables that return them. By
default they are the ``to_try.usage`` sources of the settings file, a command or a file
each (:mod:`openloops.outside` reads its own the same way), and none until one is named.
Without one, items are marked by hand. A source that fails is said and hides nothing.

>>> from datetime import datetime, timezone
>>> now = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
>>> store = {}
>>> made = add("Share a note by link", what="A note can be opened by whoever has its link.",
...            how="Open a note and tap Share", off="nothing to switch off",
...            features=["notes/share"], built="2026-12-28", store=store, now=now)
>>> made["id"], made["state"]
('share-a-note-by-link', 'to-try')
>>> used = [{"at": "2026-12-30T09:00:00Z", "app": "notes", "feature": "share", "by": by}
...         for by in ("agent", "person")]
>>> [row] = refresh(store=store, usage={"here": lambda: used}, now=now)["items"]
>>> row["state"], row["tried"], row["uses"]["n"], row["agent_uses"]
('tried', {'at': '2026-12-30T09:00:00Z', 'how': 'used'}, 1, 1)
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping, MutableMapping, Sequence
from contextlib import nullcontext
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from openloops.loops import iso, to_utc
from openloops.visible_text import visible

__all__ = [
    "DROPPED",
    "PERSON",
    "STATES",
    "TO_TRY",
    "TRIED",
    "ToTry",
    "Usage",
    "add",
    "back",
    "configured_usage",
    "drop",
    "find",
    "import_rows",
    "refresh",
    "to_try_store",
    "tried",
]

TO_TRY, TRIED, DROPPED = "to-try", "tried", "dropped"
STATES = (TO_TRY, TRIED, DROPPED)
#: The one actor whose use counts as trying.
PERSON = "person"

#: A source of usage events: no arguments, the rows.
Usage = Callable[[], Iterable[Mapping[str, Any]]]

#: How long each text may be: the list is read on a phone or heard, never studied.
MAX_TITLE = 80
MAX_TEXT = 400
_MAX_ID = 48
#: The two halves of a feature's name, ``app/feature``. A recorder and this list agree on
#: these; a name is fixed in code, so a path or a typed word never fits by accident.
FEATURE_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}/[a-z0-9][a-z0-9_.-]{0,63}")


@dataclass(frozen=True)
class ToTry:
    """One feature built and not tried yet. ``count_from`` is the moment from which uses
    count: when it was built, or when the person put it back on the list."""

    id: str
    title: str
    what: str
    how: str
    off: str
    built: str
    count_from: str
    state: str = TO_TRY
    features: tuple[str, ...] = ()
    link: str | None = None
    source: str | None = None
    #: ``{at, how}``: ``how`` is ``used`` (a usage event said so) or ``said``.
    tried: Mapping[str, Any] | None = None
    #: The person's uses since ``count_from``: ``{n, first, last}``.
    uses: Mapping[str, Any] | None = None
    agent_uses: int = 0
    note: str | None = None
    log: tuple[Mapping[str, Any], ...] = ()
    #: Keys a newer writer added that this version does not know: kept and written back.
    extra: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Refuse an unknown state; keep ``features`` and ``log`` as tuples."""
        if self.state not in STATES:
            raise ValueError(f"unknown state {self.state!r}; one of {STATES}")
        object.__setattr__(self, "features", tuple(self.features or ()))
        object.__setattr__(self, "log", tuple(self.log or ()))

    def as_dict(self) -> dict[str, Any]:
        """The item as a JSON-ready dict."""
        d = asdict(self)
        extra = d.pop("extra") or {}
        d["features"] = list(self.features)
        d["log"] = [dict(e) for e in self.log]
        return {**{k: v for k, v in extra.items() if k not in d}, **d}

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> ToTry:
        """Read a stored item. ``ValueError`` or ``TypeError`` when it is not one."""
        if not isinstance(data, Mapping):
            raise ValueError("not a record")
        known = {f.name for f in fields(cls)} - {"extra"}
        return cls(
            **{k: v for k, v in data.items() if k in known and v is not None},
            extra={k: v for k, v in data.items() if k not in known and k != "extra"},
        )


# ------------------------------------------------------------------------- the store


def to_try_store(
    rootdir: str | Path | None = None, *, create: bool = True
) -> MutableMapping[str, str]:
    """The default store: one JSON file per item under ``<data dir>/to-try/``. Any
    ``MutableMapping[str, str]`` works in its place. With ``create=False`` one that does
    not exist yet is an empty ``dict``, and a read makes no folder."""
    from openloops.store import AtomicTextFiles, data_dir

    root = Path(rootdir).expanduser() if rootdir else data_dir() / "to-try"
    if not create and not root.is_dir():
        return {}
    return AtomicTextFiles(root)


def _held(store: Any):
    """The default store held against every other writer; another one is the caller's."""
    root = getattr(store, "root", None)
    if root is None:
        return nullcontext()
    from openloops.remind import _file_lock

    return _file_lock(Path(root) / ".lock")


def _load(store: Mapping[str, str]) -> tuple[dict[str, ToTry], list[str]]:
    """The items by id, and what could not be read."""
    items, problems = {}, []
    for key in list(store):
        if not key.endswith(".json"):
            continue
        try:
            item = ToTry.from_mapping(json.loads(store[key]))
        except (KeyError, ValueError, TypeError) as exc:
            problems.append(f"{key}: cannot be read ({type(exc).__name__})")
        else:
            items[item.id] = item
    return items, problems


def _save(store: MutableMapping[str, str], item: ToTry) -> ToTry:
    store[f"{item.id}.json"] = json.dumps(item.as_dict(), indent=1) + "\n"
    return item


def _logged(item: ToTry, now: datetime, event: str, by: str, **changes: Any) -> ToTry:
    entry = {"at": iso(now), "event": event, "by": by}
    return replace(item, log=(*item.log, entry), **changes)


def _now(now: datetime | None) -> datetime:
    return to_utc(now or datetime.now(timezone.utc))


# ------------------------------------------------------------------------- adding


def _said(value: Any, name: str, *, most: int, required: bool = True) -> str | None:
    text = visible(" ".join(str(value).split())) if value is not None else ""
    if not text:
        if required:
            raise ValueError(f"an item needs {name}")
        return None
    if len(text) > most:
        raise ValueError(f"{name} is {len(text)} characters; keep it under {most}")
    return text


def _slug(title: str) -> str:
    """
    >>> _slug("Bring an expert into the room: café edition")
    'bring-an-expert-into-the-room-cafe-edition'
    >>> _slug("One session's story")
    'one-sessions-story'
    """
    title = title.replace("'", "").replace("\u2019", "")
    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")
    return slug[:_MAX_ID].rstrip("-") or "item"


def _features(names: str | Iterable[str] | None) -> tuple[str, ...]:
    names = names.split() if isinstance(names, str) else names or ()
    found = tuple(dict.fromkeys(str(n).strip() for n in names))
    for name in found:
        if not FEATURE_NAME.fullmatch(name):
            raise ValueError(
                f"{name!r} is not a feature's name: app/feature, in lower case, "
                "such as notes/share"
            )
    return found


def add(
    title: str,
    *,
    what: str,
    how: str,
    off: str,
    features: str | Iterable[str] | None = None,
    link: str | None = None,
    source: str | None = None,
    built: datetime | str | None = None,
    replace_it: bool = False,
    by: str = "owner",
    store: MutableMapping[str, str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Put one built feature on the list and return its row, with ``made``.

    ``what`` it is, ``how`` to try it (the exact words, link or command) and how to switch
    it ``off`` are asked for: an item without them cannot be tried, or not safely. The id
    is made from the title. The same item twice is one item (``made`` false); another one
    under the same title is refused unless ``replace_it``, which keeps what is known of
    its use.
    """
    now = _now(now)
    if link is not None and not str(link).startswith("https://"):
        raise ValueError("link is one https:// address")
    at = iso(to_utc(built)) if built else iso(now)
    said = {
        "title": _said(title, "a title", most=MAX_TITLE),
        "what": _said(what, "what it is (what)", most=MAX_TEXT),
        "how": _said(how, "how to try it (how)", most=MAX_TEXT),
        "off": _said(off, "how to switch it off (off)", most=MAX_TEXT),
        "source": _said(source, "source", most=MAX_TEXT, required=False),
        "link": _said(link, "link", most=2000, required=False),
        "features": _features(features),
    }
    item = ToTry(id=_slug(said["title"]), built=at, count_from=at, **said)
    store = to_try_store() if store is None else store
    with _held(store):
        old = _load(store)[0].get(item.id)
        if old is None:
            return {**_row(_save(store, _logged(item, now, "added", by))), "made": True}
        same = all(getattr(old, k) == v for k, v in said.items())
        if same and (not built or old.built == at):
            return {**_row(old), "made": False}
        if not replace_it:
            raise ValueError(
                f"{item.id!r} is on the list already and says something else: "
                "replace it, or give this one another title"
            )
        when = {"built": at, "count_from": at} if built and old.built != at else {}
        return {
            **_row(_save(store, _logged(old, now, "replaced", by, **said, **when))),
            "made": False,
        }


def import_rows(
    rows: Iterable[Mapping[str, Any]],
    *,
    by: str = "owner",
    store: MutableMapping[str, str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """:func:`add` for each row, such as those ``ol to-try --json`` printed elsewhere.
    What the row says of its use is not taken: usage is counted where the list is.
    ``{added, there, problems}``; one bad row stops no other."""
    store = to_try_store() if store is None else store
    done: dict[str, list[str]] = {"added": [], "there": [], "problems": []}
    takes = ("what", "how", "off", "features", "link", "source", "built")
    for i, row in enumerate(rows, 1):
        try:
            if not isinstance(row, Mapping):
                raise ValueError("not a record")
            given = {k: row.get(k) for k in takes}
            made = add(row.get("title"), **given, by=by, store=store, now=now)
        except (ValueError, TypeError, AttributeError) as exc:
            done["problems"].append(f"row {i}: {exc}")
        else:
            done["added" if made["made"] else "there"].append(made["id"])
    return done


# ------------------------------------------------------------------------- by hand


def find(ref: str, items: Mapping[str, ToTry]) -> ToTry:
    """The one item *ref* names: its id, the start of it, or some words of its title.
    ``KeyError`` when it names none, or several."""
    ref = str(ref).strip()
    if ref in items:
        return items[ref]
    words = _slug(ref) if ref else ""
    for fits in (str.startswith, str.__contains__):
        hits = [i for i in items if words and fits(i, words)]
        if len(hits) == 1:
            return items[hits[0]]
        if hits:
            raise KeyError(f"{ref!r} could be {', '.join(sorted(hits)[:5])}")
    raise KeyError(f"nothing to try is called {ref!r}")


def _change(ref: str, change: Callable[[ToTry], ToTry], *, store) -> dict[str, Any]:
    store = to_try_store() if store is None else store
    with _held(store):
        return _row(_save(store, change(find(ref, _load(store)[0]))))


def tried(
    ref: str,
    *,
    note: str | None = None,
    by: str = "owner",
    store: MutableMapping[str, str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """The person says they tried it. ``note`` keeps what they thought of it. An item that
    usage marked already keeps that date and takes the note."""
    now = _now(now)
    said = _said(note, "note", most=MAX_TEXT, required=False)

    def change(item: ToTry) -> ToTry:
        first = item.tried or {"at": iso(now), "how": "said"}
        return _logged(
            item, now, "tried", by, state=TRIED, tried=first, note=said or item.note
        )

    return _change(ref, change, store=store)


def drop(
    ref: str,
    *,
    note: str | None = None,
    by: str = "owner",
    store: MutableMapping[str, str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Take an item off the list untried: not wanted, or gone. :func:`back` undoes it."""
    now = _now(now)
    said = _said(note, "note", most=MAX_TEXT, required=False)
    return _change(
        ref,
        lambda i: _logged(i, now, "dropped", by, state=DROPPED, note=said or i.note),
        store=store,
    )


def back(
    ref: str,
    *,
    by: str = "owner",
    store: MutableMapping[str, str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Put a tried or dropped item back on the list; only a use from now on clears it."""
    now = _now(now)
    fresh = {"state": TO_TRY, "tried": None, "uses": None, "agent_uses": 0}
    return _change(
        ref,
        lambda i: _logged(i, now, "back", by, count_from=iso(now), **fresh),
        store=store,
    )


# ------------------------------------------------------------------------- by usage


def configured_usage(*, path: Path | None = None) -> dict[str, Usage]:
    """The sources of usage events the settings file names under ``to_try.usage``, by
    name: a command that prints the events as a JSON list, or a file, each. ``{}`` when it
    names none: items are then marked tried by hand."""
    from openloops.outside import configured

    return configured(path=path, setting=("to_try", "usage"))


def _uses(
    rows: Iterable[Any], wanted: frozenset[str]
) -> list[tuple[str, Any, str, int]]:
    """``(name, at, by, n)`` of each row about a *wanted* feature; the others are not
    judged, and one that cannot be read is no use at all."""
    out = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        name = f"{row.get('app')}/{row.get('feature')}"
        if name not in wanted:
            continue
        try:
            n = int(row.get("n", 1))
            if n > 0:
                out.append((name, to_utc(row["at"]), str(row.get("by")), n))
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            continue
    return out


def _counted(item: ToTry, uses: Sequence[tuple[str, Any, str, int]]) -> ToTry:
    """*item* with its uses since ``count_from``, tried when the person is among them.
    What was counted before is never lowered: a log may have been pruned, or be away."""
    since = to_utc(item.count_from)
    own = [u for u in uses if u[0] in item.features and u[1] >= since]
    mine = [u for u in own if u[2] == PERSON]
    agents = max(item.agent_uses, sum(u[3] for u in own if u[2] != PERSON))
    if not mine:
        return replace(item, agent_uses=agents)
    was = item.uses or {}
    first, last = iso(min(u[1] for u in mine)), iso(max(u[1] for u in mine))
    counted = {
        "n": max(sum(u[3] for u in mine), was.get("n", 0)),
        "first": min(first, was.get("first", first)),
        "last": max(last, was.get("last", last)),
    }
    item = replace(item, uses=counted, agent_uses=agents)
    if item.state != TO_TRY:
        return item
    return replace(item, state=TRIED, tried={"at": counted["first"], "how": "used"})


def refresh(
    *,
    store: MutableMapping[str, str] | None = None,
    usage: Mapping[str, Usage] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Read the usage once, mark what was tried, and return ``items`` (every row, newest
    built first) and ``problems``. Only this list's own records are written."""
    now = _now(now)
    store = to_try_store(create=False) if store is None else store
    items, problems = _load(store)
    wanted = frozenset(f for i in items.values() for f in i.features)
    if usage is None and wanted:
        try:
            usage = configured_usage()
        except ValueError as exc:
            problems.append(str(exc))
    uses: list[tuple[str, Any, str, int]] = []
    for name, read in (usage or {}).items() if wanted else ():
        try:
            uses += _uses(read(), wanted)
        except Exception as exc:  # a machine that is away hides no other
            why = visible(" ".join(str(exc).split()))[:200]
            problems.append(f"usage from {name}: {why or type(exc).__name__}")
    if uses:
        with _held(store):
            items = _load(store)[0]  # as they are now that nobody else writes
            for item in items.values():
                counted = _counted(item, uses)
                if counted == item:
                    continue
                if counted.state != item.state:
                    counted = _logged(counted, now, "tried", "usage")
                items[item.id] = _save(store, counted)
    rows = sorted(items.values(), key=lambda i: (i.built, i.id), reverse=True)
    return {"items": [_row(i) for i in rows], "problems": problems}


def _row(item: ToTry) -> dict[str, Any]:
    """The item as a flat row: all of it but its log."""
    return {k: v for k, v in item.as_dict().items() if k != "log"}
