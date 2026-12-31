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

``by`` is who acted: ``person``, ``agent`` or ``program``. **Only what is surely a person's use
counts as trying**, with a time that says its offset: an agent that runs the new command, to test it or for its own work, has tried it
for nobody. ``n`` (default 1) lets one row stand for several uses, as a daily total does.
Any other key is ignored, so this module cannot learn what was typed or read.

Where the events come from is a seam: ``usage=`` takes callables that return them, given what
is asked (``{"since", "features"}``, so that a source with a long log can say less). By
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
>>> [row] = refresh(store=store, usage={"here": lambda asked: used}, now=now)["items"]
>>> row["state"], row["tried"], row["uses"]["n"], row["other_uses"]
('tried', {'at': '2026-12-30T09:00:00Z', 'how': 'used'}, 1, 1)
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata
from collections.abc import Callable, Iterable, Mapping, MutableMapping, Sequence
from contextlib import nullcontext
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import datetime, timedelta, timezone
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

#: A source of usage events: given ``{"since": time, "features": [names]}``, the rows. It may
#: return more than was asked.
Usage = Callable[[Mapping[str, Any]], Iterable[Mapping[str, Any]]]

#: How long each text may be: the list is read on a phone or heard, never studied.
MAX_TITLE = 80
MAX_TEXT = 400
_MAX_ID = 48
#: No row stands for more uses than this; a clock ahead of ours by more than this is wrong.
_MAX_N = 10**6
_CLOCKS = timedelta(minutes=5)
_DAY = re.compile(r"\d{4}-\d\d-\d\d")
#: The two halves of a feature's name, ``app/feature``. A recorder and this list agree on
#: these; a name is fixed in code, so a path or a typed word never fits by accident.
FEATURE_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}/[a-z0-9][a-z0-9_.-]{0,63}")


@dataclass(frozen=True)
class ToTry:
    """One feature built and not tried yet. ``count_from`` is the moment from which uses
    count: when it was built (the end of that day, when only a day is known), or when the
    person put it back on the list."""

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
    #: ``{at, how, by}``: ``how`` is ``used`` (a usage event said so) or ``said``, then
    #: with ``by``, who said it here: the person, or the agent they told.
    tried: Mapping[str, Any] | None = None
    #: The person's uses since ``count_from``: ``{n, first, last}``.
    uses: Mapping[str, Any] | None = None
    #: Uses that are not surely the person's: an agent's, a program's, a daily total's.
    other_uses: int = 0
    note: str | None = None
    note_by: str | None = None
    log: tuple[Mapping[str, Any], ...] = ()
    #: Keys a newer writer added that this version does not know: kept and written back.
    extra: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Refuse a field that is not what it says; keep ``features`` and ``log`` as tuples."""
        if self.state not in STATES:
            raise ValueError(f"unknown state {self.state!r}; one of {STATES}")
        texts = (self.id, self.title, self.what, self.how, self.off)
        maybe = (self.link, self.source, self.note, self.note_by)
        if not all(isinstance(t, str) and t for t in texts) or not all(
            t is None or isinstance(t, str) for t in maybe
        ):
            raise ValueError("a text is missing or is no text")
        if not all(isinstance(f, str) for f in self.features or ()):
            raise ValueError("features are names")
        if not all(isinstance(e, Mapping) for e in self.log or ()):
            raise ValueError("log is a list of records")
        for at in (self.built, self.count_from):
            to_utc(at)
        if self.tried is not None:
            to_utc(self.tried["at"])
            str.strip(self.tried["how"])
        if self.uses is not None:
            to_utc(self.uses["first"]), to_utc(self.uses["last"])
        for n in (self.other_uses, (self.uses or {"n": 0})["n"]):
            if type(n) is not int:
                raise ValueError("uses are counted")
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
        """Read a stored item. One of :data:`_NOT_ONE` when it is not one."""
        if not isinstance(data, Mapping):
            raise ValueError("not a record")
        known = {f.name for f in fields(cls)} - {"extra"}
        return cls(
            **{k: v for k, v in data.items() if k in known and v is not None},
            extra={k: v for k, v in data.items() if k not in known and k != "extra"},
        )


#: What reading something that is no item raises.
_NOT_ONE = (KeyError, ValueError, TypeError, AttributeError, OverflowError, OSError)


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
            if f"{item.id}.json" != key:
                raise ValueError("another item's id")
        except (*_NOT_ONE, RecursionError) as exc:
            problems.append(f"{visible(key)}: cannot be read ({type(exc).__name__})")
        else:
            items[item.id] = item
    return items, problems


def _save(store: MutableMapping[str, str], item: ToTry) -> ToTry:
    store[f"{item.id}.json"] = json.dumps(item.as_dict(), indent=1) + "\n"
    return item


def _logged(
    item: ToTry, now: datetime, event: str, by: str, *, note=None, **changes: Any
) -> ToTry:
    """*item* with *changes* and a line in its log, which keeps every note ever said."""
    entry = {"at": iso(now), "event": event, "by": by}
    if note:
        entry["note"] = note
        changes = {**changes, "note": note, "note_by": by}
    return replace(item, log=(*item.log, entry), **changes)


def _now(now: datetime | None) -> datetime:
    return to_utc(now or datetime.now(timezone.utc))


def _after(moment: datetime) -> str:
    """The first whole second not before *moment*: stored times have no fractions."""
    return iso(moment + timedelta(seconds=1 if moment.microsecond else 0))


def _built(value: datetime | str | None, now: datetime) -> dict[str, str]:
    """``built`` and ``count_from``. Of a bare day only its end is surely after the building,
    and that is when it has ended everywhere (UTC-12). The day itself is kept."""
    if not value:
        return {"built": iso(now), "count_from": _after(now)}
    if isinstance(value, str) and _DAY.fullmatch(value.strip()):
        day = value.strip()
        end = to_utc(f"{day}T00:00:00Z") + timedelta(days=1, hours=12)
        return {"built": day, "count_from": _after(min(end, now))}
    if isinstance(value, str):
        value = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if value.tzinfo is None:
            raise ValueError("built is a day (2026-12-31) or a time with its offset")
    at = to_utc(value)
    return {"built": iso(at), "count_from": _after(at)}


# ------------------------------------------------------------------------- adding


def _said(value: Any, name: str, *, most: int, required: bool = True) -> str | None:
    text = visible(" ".join(str(value).split())) if value is not None else ""
    if not text:
        if required:
            raise ValueError(f"an item needs {name}")
        return None
    if len(text) > most:
        raise ValueError(f"{name} is {len(text)} characters; keep it under {most}")
    from openloops.egress import find_credentials

    if find_credentials(text):
        raise ValueError(
            f"{name} holds what looks like a password or a key: leave it out"
        )
    return text


def _slug(title: str) -> str:
    """
    >>> _slug("Share a note, the café edition")
    'share-a-note-the-cafe-edition'
    >>> _slug("One session's story")
    'one-sessions-story'
    """
    title = title.replace("'", "").replace("\u2019", "")
    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")
    if not slug:  # a title in another alphabet
        slug = f"item-{hashlib.sha256(title.encode()).hexdigest()[:8]}"
    return slug[:_MAX_ID].rstrip("-")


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
    under the same title is refused unless ``replace_it``. A replaced item keeps what is
    known of its use, unless it was ``built`` anew: then it is to try again.
    """
    said = {"what": what, "how": how, "off": off, "features": features}
    said |= {"link": link, "source": source, "built": built}
    return _put(title, said, {}, replace_it=replace_it, by=by, store=store, now=now)


def _put(title, given, known, *, replace_it, by, store, now) -> dict[str, Any]:
    """:func:`add`, of an item of which something is *known* already on another machine."""
    now = _now(now)
    link = given["link"]
    if link is not None and not str(link).startswith("https://"):
        raise ValueError("link is one https:// address")
    said = {
        "title": _said(title, "a title", most=MAX_TITLE),
        "what": _said(given["what"], "what it is (what)", most=MAX_TEXT),
        "how": _said(given["how"], "how to try it (how)", most=MAX_TEXT),
        "off": _said(given["off"], "how to switch it off (off)", most=MAX_TEXT),
        "source": _said(given["source"], "source", most=MAX_TEXT, required=False),
        "link": _said(link, "link", most=2000, required=False),
        "features": _features(given["features"]),
    }
    when = _built(given["built"], now)
    item = ToTry(id=_slug(said["title"]), **{**when, **said, **known})
    store = to_try_store() if store is None else store
    with _held(store):
        old = _load(store)[0].get(item.id)
        if old is None:
            if f"{item.id}.json" in store:
                raise ValueError(
                    f"{item.id}.json is there and cannot be read: look at it first"
                )
            return {**_row(_save(store, _logged(item, now, "added", by))), "made": True}
        same = all(getattr(old, k) == v for k, v in said.items())
        anew = bool(given["built"]) and old.built != when["built"]
        if same and not anew:
            return {**_row(old), "made": False}
        if not replace_it:
            raise ValueError(
                f"{item.id!r} is on the list already and says something else: "
                "replace it, or give this one another title"
            )
        changes = {**said, **({**_FRESH, **when} if anew else {})}
        new = _logged(old, now, "replaced", by, **changes)
        return {**_row(_save(store, new)), "made": False}


def import_rows(
    rows: Iterable[Mapping[str, Any]],
    *,
    by: str = "owner",
    store: MutableMapping[str, str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """:func:`add` for each row, such as those ``ol to-try --json-out`` printed elsewhere,
    with what the row knows of being tried. An item that is there already is left as it is.
    ``{added, there, problems}``; one bad row stops no other."""
    store = to_try_store() if store is None else store
    done: dict[str, list[str]] = {"added": [], "there": [], "problems": []}
    takes = ("what", "how", "off", "features", "link", "source", "built")
    knows = ("state", "tried", "uses", "other_uses", "count_from", "note_by")
    for i, row in enumerate(rows, 1):
        try:
            if not isinstance(row, Mapping):
                raise ValueError("not a record")
            known = {k: row[k] for k in knows if row.get(k) is not None}
            if row.get("note") is not None:
                known["note"] = _said(row["note"], "note", most=MAX_TEXT)
            made = _put(row.get("title"), {k: row.get(k) for k in takes}, known,
                        replace_it=False, by=by, store=store, now=now)  # fmt: skip
        except _NOT_ONE as exc:
            why = exc.args[0] if exc.args else type(exc).__name__
            done["problems"].append(visible(f"row {i}: {why}"))
        else:
            done["added" if made["made"] else "there"].append(made["id"])
    return done


# ------------------------------------------------------------------------- by hand

#: What an item is that nobody has tried.
_FRESH = {"state": TO_TRY, "tried": None, "uses": None, "other_uses": 0}


def _words(text: str) -> list[str]:
    """
    >>> _words("One session's Café-list")
    ['one', 'sessions', 'cafe', 'list']
    """
    plain = unicodedata.normalize("NFKD", re.sub("['\u2019]", "", text)).casefold()
    return re.findall(r"\w+", "".join(c for c in plain if not unicodedata.combining(c)))


def _says(title: str, words: list[str]) -> bool:
    """Whether *title* has each of *words*, or a word that begins with it when it is long
    enough to mean something."""
    there = _words(title)
    return bool(words) and all(
        any(t == w or (len(w) > 3 and t.startswith(w)) for t in there) for w in words
    )


def find(ref: str, items: Mapping[str, ToTry], *, among: Sequence[str] = ()) -> ToTry:
    """The one item *ref* names: its id, its title, or some words of its title. When the
    words fit several, those whose state is in *among* go first. ``KeyError`` when it names
    none, or several."""
    ref = str(ref).strip()
    if ref in items:
        return items[ref]
    words = _words(ref)
    hits = [i for i in items.values() if _says(i.title, words)]
    for fewer in (
        [i for i in hits if _words(i.title) == words],
        [i for i in hits if i.state in among],
        hits,
    ):
        if len(fewer) == 1:
            return fewer[0]
    if hits:
        ids = sorted(i.id for i in hits)
        raise KeyError(f"{ref!r} could be {', '.join(ids[:5])}")
    raise KeyError(f"nothing to try is called {ref!r}")


def _change(
    ref: str, change: Callable[[ToTry], ToTry], *, store, among=(TO_TRY,), by_id=False
) -> dict[str, Any]:
    store = to_try_store() if store is None else store
    with _held(store):
        items = _load(store)[0]
        if by_id and ref not in items:
            raise KeyError(f"no item to try has the id {ref!r}")
        item = find(ref, items, among=among)
        return _row(_save(store, change(item)))


def tried(
    ref: str,
    *,
    note: str | None = None,
    by: str = "owner",
    by_id: bool = False,
    store: MutableMapping[str, str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """The person says they tried it, and ``note`` what they thought of it. ``by`` is who
    passes that on. An item marked already keeps its date and takes the note. ``by_id``
    takes *ref* as an id and nothing else: for a caller that must never guess the item."""
    now = _now(now)
    said = _said(note, "note", most=MAX_TEXT, required=False)

    def change(item: ToTry) -> ToTry:
        first = item.tried or {"at": iso(now), "how": "said", "by": by}
        return _logged(item, now, "tried", by, note=said, state=TRIED, tried=first)

    return _change(ref, change, store=store, by_id=by_id)


def drop(
    ref: str,
    *,
    note: str | None = None,
    by: str = "owner",
    by_id: bool = False,
    store: MutableMapping[str, str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Take an item off the list untried: not wanted, or gone. :func:`back` undoes it."""
    now = _now(now)
    said = _said(note, "note", most=MAX_TEXT, required=False)
    return _change(
        ref,
        lambda i: _logged(i, now, "dropped", by, note=said, state=DROPPED),
        store=store,
        by_id=by_id,
    )


def back(
    ref: str,
    *,
    by: str = "owner",
    by_id: bool = False,
    store: MutableMapping[str, str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Put a tried or dropped item back on the list; only a use from now on clears it."""
    now = _now(now)
    return _change(
        ref,
        lambda i: _logged(i, now, "back", by, count_from=_after(now), **_FRESH),
        store=store,
        among=(TRIED, DROPPED),
        by_id=by_id,
    )


# ------------------------------------------------------------------------- by usage


def configured_usage(*, path: Path | None = None) -> dict[str, Usage]:
    """The sources of usage events the settings file names under ``to_try.usage``, by
    name: a command that prints the events as a JSON list, or a file, each. ``{}`` when it
    names none: items are then marked tried by hand."""
    from openloops.outside import configured

    return configured(path=path, setting=("to_try", "usage"))


def _uses(
    rows: Iterable[Any], wanted: frozenset[str], now: datetime
) -> list[tuple[str, Any, bool, int]]:
    """``(name, at, is it surely the person's, n)`` of each row about a *wanted* feature; the
    others are not judged, and one that cannot be read, or is from the future, is no use."""
    out = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        name = f"{row.get('app')}/{row.get('feature')}"
        if name not in wanted:
            continue
        try:
            n, said = int(row.get("n", 1)), str(row["at"]).replace("Z", "+00:00")
            at = to_utc(said)
            # a day alone, or a clock with no offset, is hours of doubt
            is_sure = datetime.fromisoformat(said).tzinfo is not None
        except (
            KeyError,
            TypeError,
            ValueError,
            AttributeError,
            OverflowError,
            OSError,
        ):
            continue
        if 0 < n <= _MAX_N and at <= now + _CLOCKS:
            out.append((name, at, is_sure and row.get("by") == PERSON, n))
    return out


def _counted(item: ToTry, uses: Sequence[tuple[str, Any, bool, int]]) -> ToTry:
    """*item* with its uses since ``count_from``, tried when the person is among them.
    What was counted before is never lowered: a log may have been pruned, or be away."""
    since = to_utc(item.count_from)
    own = [u for u in uses if u[0] in item.features and u[1] >= since]
    mine = [u for u in own if u[2]]
    others = max(item.other_uses, sum(u[3] for u in own if not u[2]))
    if not mine:
        return replace(item, other_uses=others)
    was = item.uses or {}
    first, last = iso(min(u[1] for u in mine)), iso(max(u[1] for u in mine))
    counted = {
        **was,
        "n": max(sum(u[3] for u in mine), was.get("n", 0)),
        "first": min(first, was.get("first", first)),
        "last": max(last, was.get("last", last)),
    }
    item = replace(item, uses=counted, other_uses=others)
    if item.state != TO_TRY:
        return item
    return replace(item, state=TRIED, tried={"at": counted["first"], "how": "used"})


def _asked(items: Iterable[ToTry]) -> dict[str, Any]:
    """What a source is asked for: the features the list names, from the earliest moment."""
    named = [i for i in items if i.features]
    return {
        "since": iso(min(to_utc(i.count_from) for i in named)),
        "features": sorted({f for i in named for f in i.features}),
    }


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
    from openloops.outside import MAX_SECONDS

    uses: list[tuple[str, Any, bool, int]] = []
    asked = _asked(items.values()) if wanted else {}
    until = time.monotonic() + MAX_SECONDS
    for name, read in (usage or {}).items() if wanted else ():
        if time.monotonic() > until:
            problems.append(f"usage from {name}: not asked, the others took too long")
            continue
        try:
            uses += _uses(read(asked), wanted, now)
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
