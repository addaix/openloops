"""Loops kept somewhere else: what the person waits on other people for (#344, ADR-031).

A question, a data request or a check put to someone is open until **they** answer. It
lives in a register outside openloops (issues of a repository shared with them, a form's
answers). A *source* hands openloops the records and keeps the register out of it: a
callable that returns rows ::

    {"id": "ADA-12", "title": "Which export has the trip dates?",
     "state": "open",               # they owe an answer; "answered": it is your move
     "waiting_on": "ada-lovelace", "since": "2026-12-01T09:00:00Z", "due": "2026-12-15",
     "url": "https://example.com/12", "source": {"kind": "ask", "ref": "..."}}

An open row reads as a Waiting For item with its person, an answered one as a next action.
Nothing is stored and nothing is written: a loop is gone when its source stops returning
it, and is closed or chased where it is kept. An answer's text is never part of a row.

**None is read by default.** The settings file names each one, as a JSON file or as a
command that prints the rows ::

    {"loops": {"sources": [
        {"name": "asks", "command": "my-asks --json"},
        {"name": "form", "file": "~/answers.json", "publish": true}]}}

``publish`` also puts them on the board and in the delivered weekly page; without it they
stay on this machine. A row is data that others may have written: it is shown, one line,
with control characters spelled out, and never followed.

>>> from datetime import datetime, timezone
>>> now = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
>>> rows = [{"id": "A-1", "title": "Which export?", "state": "open", "waiting_on": "ada",
...          "since": "2026-12-01T09:00:00Z", "due": "2026-12-15"}, {"id": "A-2"}]
>>> found = gather({"asks": lambda: rows}, now=now)
>>> [(loop.id, loop.list, dict(loop.waiting)["on"]) for loop in found["loops"]]
[('asks:A-1', 'waiting', 'ada')]
>>> found["problems"]
['asks: 1 row could not be read (no title)']
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from openloops import loops as _loops
from openloops.gtd import NEXT, WAITING
from openloops.owner_command import DFLT_TIMEOUT, hear, words_of
from openloops.visible_text import visible

__all__ = [
    "MAX_BYTES",
    "MAX_ROWS",
    "MAX_SECONDS",
    "Source",
    "command_source",
    "configured",
    "file_source",
    "gather",
    "is_set",
    "to_loop",
    "waiting_rows",
]

#: A source of outside loops: no arguments, the rows.
#: Called with nothing, or with what is asked (a record), which a command gets as JSON on its
#: standard input and may use to say less; the reader still judges every row.
Source = Callable[..., Iterable[Mapping[str, Any]]]

#: What one source may hand over; the rest is said, not read.
MAX_BYTES = 1 << 20
MAX_ROWS = 500
_MAX_TEXT = 300
#: Seconds for all the sources together: past it, the next one is not asked.
MAX_SECONDS = 60.0
_STATES = ("open", "answered")
_NAME = re.compile(r"[A-Za-z0-9_-]{1,40}")


# ------------------------------------------------------------------------- sources


def _rows_in(text: str) -> list[Any]:
    rows = json.loads(text)
    if not isinstance(rows, list):
        raise ValueError("not a list of rows")
    return rows


def file_source(path: str | Path) -> Source:
    """The rows of a JSON file: a list, written by whatever keeps the register."""

    def read(asked: Mapping[str, Any] | None = None) -> list[Any]:
        with Path(path).expanduser().open("rb") as f:
            text = f.read(MAX_BYTES + 1)
        if len(text) > MAX_BYTES:
            raise ValueError(f"over {MAX_BYTES} bytes")
        return _rows_in(text.decode("utf-8"))

    return read


def command_source(command: Sequence[str], *, timeout: float = DFLT_TIMEOUT) -> Source:
    """The rows a command prints as a JSON list (:mod:`openloops.owner_command`)."""

    def read(asked: Mapping[str, Any] | None = None) -> list[Any]:
        text = json.dumps(asked) if asked else ""
        heard = hear(command, text=text, timeout=timeout, max_bytes=MAX_BYTES)
        if heard.problem or heard.cut:
            raise ValueError(heard.problem or f"over {MAX_BYTES} bytes")
        return _rows_in(heard.text)

    return read


def configured(
    *,
    path: Path | None = None,
    published_only: bool = False,
    setting: tuple[str, str] = ("loops", "sources"),
) -> dict[str, Source]:
    """The sources the settings file names under ``loops.sources``, by name; ``{}`` when
    it names none. ``published_only``: those that say ``"publish": true``, the others not
    even judged. A setting that cannot be read is a ``ValueError`` that says why; with
    ``published_only`` it says nothing of a file that is no JSON but that. ``setting``:
    another ``(section, key)`` of the file that names sources the same way."""
    from openloops.store import config_path

    named = ".".join(setting)

    path = path or config_path()
    if not path.exists():
        return {}
    try:
        section = json.loads(path.read_text(encoding="utf-8")).get(setting[0]) or {}
        entries = section.get(setting[1]) or []
        if published_only and isinstance(entries, list):
            entries = [e for e in entries if _is_published(e)]
    except (OSError, ValueError, AttributeError) as exc:
        if published_only:
            raise ValueError("the settings file cannot be read") from None
        raise ValueError(f"{path}: cannot read {named} ({exc})") from exc
    try:
        if not isinstance(entries, list):
            raise ValueError("it is a list")
        found: dict[str, Source] = {}
        for entry in entries:
            name, read = _source_of(entry)
            if name in found:
                raise ValueError(f"two sources are named {name!r}")
            found[name] = read
    except ValueError as exc:
        raise ValueError(f"{path}: cannot read {named} ({exc})") from exc
    return found


def is_set(*, published_only: bool = False) -> bool:
    """Whether the settings name a source, or say something of one that cannot be read."""
    try:
        return bool(configured(published_only=published_only))
    except ValueError:
        return True


def _is_published(entry: Any) -> bool:
    return isinstance(entry, Mapping) and entry.get("publish") is True


def _source_of(entry: Any) -> tuple[str, Source]:
    if not isinstance(entry, Mapping):
        raise ValueError("each source is a record with a name and a command or a file")
    name, command, file = (entry.get(k) for k in ("name", "command", "file"))
    if not (isinstance(name, str) and _NAME.fullmatch(name)):
        raise ValueError("a source's name is one word (letters, digits, - and _)")
    if bool(command) == bool(file):
        raise ValueError(f"{name} has a command or a file, one of them")
    if file:
        if not isinstance(file, str):
            raise ValueError(f"{name}: file is a path")
        return name, file_source(file)
    return name, command_source(words_of(command, name=f"{name}: command"))


# ------------------------------------------------------------------------- reading


def _text(value: Any) -> str:
    said = visible(" ".join(str(value).split())) if value is not None else ""
    return said if len(said) <= _MAX_TEXT else said[:_MAX_TEXT] + "..."


def _link(value: Any) -> str | None:
    """An https address as it is, or ``None``: one that would be cut leads nowhere."""
    url = value if isinstance(value, str) else ""
    return url if url.startswith("https://") and url == _text(url) else None


def _when(value: Any, name: str, *, end: bool = False) -> str | None:
    """A time as openloops writes it. A bare date is that day: its start, or its *end*."""
    if value in (None, ""):
        return None
    try:
        at = _loops.to_utc(value)
        if end and len(str(value).strip()) == len("2026-12-15"):
            at += timedelta(days=1, seconds=-1)
        return _loops.iso(at)
    except (TypeError, ValueError, AttributeError, OverflowError, OSError) as exc:
        raise ValueError(
            f"{name} is not a time"
        ) from exc  # OSError: Windows, old dates


def to_loop(row: Mapping[str, Any], *, name: str, now: datetime) -> _loops.Loop:
    """One row of the source *name* as a loop, never stored: Waiting For while they owe an
    answer, a next action once they answered. ``ValueError`` says what is wrong with it."""
    if not isinstance(row, Mapping):
        raise ValueError("not a record")
    for key in ("id", "title"):
        if not _text(row.get(key)):
            raise ValueError(f"no {key}")
    state = row.get("state", "open")
    if state not in _STATES:
        raise ValueError(f"state is not one of {', '.join(_STATES)}")
    since = _when(row.get("since"), "since")
    waiting = None
    if state == "open":
        waiting = {"on": _text(row.get("waiting_on")) or "someone"}
        if since:
            waiting["since"] = since
    url = _link(row.get("url"))
    origin = row.get("source") if isinstance(row.get("source"), Mapping) else {}
    return _loops.Loop(
        id=f"{name}:{_text(row['id'])}",
        title=_text(row["title"]),
        created=since or _loops.iso(now),
        list=WAITING if waiting else NEXT,
        waiting=waiting,
        due=_when(row.get("due"), "due", end=True) if waiting else None,
        links=({"url": url},) if url else (),
        source={
            "kind": _text(origin.get("kind")) or name,
            "ref": _text(origin.get("ref")),
        },
    )


def gather(
    sources: Mapping[str, Source] | None = None,
    *,
    now: datetime | None = None,
    published_only: bool = False,
) -> dict[str, Any]:
    """Every source's rows as ``loops``, the ``sources`` read, by name, and the
    ``problems``: a setting or a source that failed, a row that could not be read. None
    of them stops the others. ``None``: the settings' sources (:func:`configured`)."""
    now = _loops.to_utc(now or datetime.now(timezone.utc))
    loops: dict[str, _loops.Loop] = {}
    problems: list[str] = []
    if sources is None:
        try:
            sources = configured(published_only=published_only)
        except ValueError as exc:
            sources = {}
            problems.append(_text(exc))
    until = time.monotonic() + MAX_SECONDS
    for name, read in sources.items():
        if time.monotonic() > until:
            problems.append(f"{name}: not asked, the others took {MAX_SECONDS:g} s")
            continue
        try:
            rows = list(read())
        except Exception as exc:  # one register that is away never hides another
            problems.append(f"{name}: {_text(exc) or type(exc).__name__}")
            continue
        if len(rows) > MAX_ROWS:
            problems.append(f"{name}: {len(rows)} rows, the first {MAX_ROWS} are read")
        bad: list[str] = []
        for row in rows[:MAX_ROWS]:
            try:
                loop = to_loop(row, name=name, now=now)
                if loop.id in loops:
                    raise ValueError("an id that another row has")
            except ValueError as exc:
                bad.append(str(exc))
            else:
                loops[loop.id] = loop
        if bad:
            count = f"{len(bad)} row{'s' if len(bad) > 1 else ''}"
            problems.append(f"{name}: {count} could not be read ({bad[0]})")
    return {"loops": list(loops.values()), "sources": [*sources], "problems": problems}


def waiting_rows(
    found: Iterable[_loops.Loop], *, now: datetime
) -> list[dict[str, Any]]:
    """What other people still owe, as flat rows, the longest wait first: ``id``, ``title``,
    ``on``, ``days`` (``None`` when it is not known since when), ``due``, ``overdue``,
    ``url``."""
    rows = []
    for loop in found:
        if not loop.waiting:
            continue
        since = loop.waiting.get("since")
        days = max(0, (now - _loops.to_utc(since)).days) if since else None
        rows.append(
            {
                "id": loop.id,
                "title": loop.title,
                "on": loop.waiting["on"],
                "days": days,
                "due": loop.due,
                "overdue": bool(loop.due) and _loops.to_utc(loop.due) < now,
                "url": loop.links[0]["url"] if loop.links else None,
            }
        )
    return sorted(rows, key=lambda r: (-(r["days"] or 0), r["id"]))
