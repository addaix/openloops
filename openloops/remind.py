"""Reminders: loops kept in a store and delivered through a channel that holds the time.

The runner over :mod:`openloops.loops` (ADR-013). The core modules never import this
one: it is where a store, a clock and a delivery channel are composed, and it is the
only openloops code that sends anything for a reminder.

How a reminder survives a sleeping machine: when a loop comes within the horizon (three
days, ntfy's limit), it is **armed**, handed to ntfy as a scheduled message whose
sequence id is the loop's id. ntfy delivers it at ``remind_at`` whether or not this
machine is awake. Done or snoozed first, the scheduled copy is cancelled or replaced
by the same id, but ntfy.sh does not honour that today (:data:`UNCANCELLABLE_NOTE`), so
the result carries a ``warning`` that the original push may still arrive. A tick (``ol remind-tick``, hourly from a launchd job) arms loops that
came within the horizon, records the ones that fired, and delivers late, saying so,
anything that was never armed.

Three seams, each one keyword argument with a default that works:

- ``store``: a ``MutableMapping[str, Loop]``; default JSON files under
  ``~/.local/share/openloops/loops/`` (:func:`loops_store`).
- ``deliver``: an object with ``schedule``, ``now`` and ``cancel``; default
  :class:`NtfyDelivery`, through correspond's ntfy channel (``pip install
  openloops[remind]``). Another one is named without code: ``module:factory`` in
  ``OPENLOOPS_REMIND_DELIVER`` or in the ``remind.deliver`` key of the openloops settings
  file (:func:`load_deliver`); ``notices`` names the ``notices`` facade's delivery
  (the ``openloops[notices]`` extra: ntfy, Apple Reminders and Calendar, macOS, Slack,
  as ``notices`` is configured, #135). Two optional parts of that protocol: ``redacts = True``
  (it decides per channel what a push may show, so it is handed the real title and
  ``loop.reveal``), and ``replies()`` / ``ack(keys)`` (what the person tapped on a push:
  Done, Snooze, Drop), which :func:`tick` applies to the loops (:func:`apply_replies`).
- ``settings``: :class:`RemindSettings`; default from the environment.

**Privacy.** ntfy.sh is a public relay: anyone holding the topic reads the push. A
push says only that a reminder is due unless the loop was made with ``reveal=True``;
the title then travels too. Reveal short labels only, never names, clients or secrets.
A hidden push still says what to do (:func:`public_push`): its GTD list ("Reminder: next
action"), a short id, and a tap that opens the loop on a page behind sign-in
(``open_url``, e.g. the phone board's Needs me view); never its title, project or issue.

**Links.** A loop keeps the addresses of what it is about (``links``, found when it is made:
:mod:`openloops.links`) and has a page of its own, ``open_url``, where it is marked done or
snoozed. Which channel may carry which is one rule: **the page may go anywhere, a link only
to a private channel**, and ``reveal`` does not change that (it is about the title; and a
title that itself names a repository or an address is not revealed to a relay at all). A
delivery whose ``schedule``/``now`` take ``links=`` and ``page=`` is told both and applies
the rule per channel (``notices`` does); any other is told neither, so nothing leaks.
"""

from __future__ import annotations

import functools
import json
import math
import os
import re
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, MutableMapping
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from openloops import links as _links
from openloops import loops as _loops
from openloops.loops import Loop
from openloops.store import AtomicTextFiles, data_dir

__all__ = [
    "RemindSettings",
    "NtfyDelivery",
    "DeliveryError",
    "LoopsStore",
    "loops_store",
    "parse_in",
    "parse_at",
    "parse_when",
    "attach",
    "local",
    "remind",
    "list_loops",
    "done",
    "snooze",
    "snooze_task",
    "task_closed",
    "snoozed_tasks",
    "unsnooze_task",
    "until_done",
    "issue_closed",
    "DFLT_REPEAT",
    "tick",
    "find",
    "organise",
    "review",
    "engage",
    "UNCANCELLABLE_NOTE",
    "load_deliver",
    "DELIVER_ALIASES",
    "configured_deliver",
    "public_push",
    "show_loop",
    "page_url",
    "links_of",
    "link_loop",
    "relink",
    "PLACE_WORDS",
    "apply_replies",
    "REPLY_TYPES",
]


class DeliveryError(RuntimeError):
    """The channel refused or could not be reached; the loop is left to the next tick."""


@dataclass(frozen=True)
class RemindSettings:
    """What the owner sets once. ``from_env`` reads ``OPENLOOPS_REMIND_*`` and ``OPENLOOPS_TZ``.

    ``channel`` is a correspond reference (``ntfy:`` is the default topic). ``tz`` is an
    IANA zone for reading and echoing times; ``None`` uses the machine's own, with its
    daylight-saving rules applied per instant. ``horizon_hours`` is capped at 71 (ntfy
    schedules three days ahead at most).
    """

    channel: str = "ntfy:"
    horizon_hours: float = 71.0
    generic_title: str = "Reminder"
    generic_text: str = "A reminder you set is due."
    tz: str | None = None
    #: When a reminder that repeats until done comes back, local time (``OPENLOOPS_REMIND_MORNING``).
    morning: str = "09:00"
    #: Another ``deliver``, as ``module:factory`` (``OPENLOOPS_REMIND_DELIVER``; see :func:`load_deliver`).
    deliver: str | None = None
    #: A reminder that fired and is still open comes back the next morning at most this
    #: many times (``OPENLOOPS_REMIND_REARM_CAP``; 0 turns it off; #389).
    rearm_cap: int = _loops.DFLT_REARM.cap
    #: At most this many re-armed pushes on one morning, across all loops
    #: (``OPENLOOPS_REMIND_REARM_BUDGET``).
    rearm_budget: int = _loops.DFLT_REARM.daily_budget
    #: A loop whose last push is older than this many days is not pushed again; it waits
    #: in the weekly review (``OPENLOOPS_REMIND_REARM_FRESH_DAYS``).
    rearm_fresh_days: float = _loops.DFLT_REARM.fresh_for.total_seconds() / 86400
    #: The page a tap on a hidden reminder opens: behind sign-in, ``{id}`` for the loop id
    #: (``OPENLOOPS_REMIND_OPEN_URL``, else ``remind.open_url`` in the settings file).
    open_url: str | None = None

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> RemindSettings:
        """Settings from ``OPENLOOPS_REMIND_*`` and ``OPENLOOPS_TZ`` in ``environ`` (default: the process environment); unset ones keep their defaults."""
        env = os.environ if environ is None else environ
        kwargs: dict[str, Any] = {}
        if env.get("OPENLOOPS_REMIND_CHANNEL"):
            kwargs["channel"] = env["OPENLOOPS_REMIND_CHANNEL"]
        if env.get("OPENLOOPS_REMIND_HORIZON_HOURS"):
            kwargs["horizon_hours"] = float(env["OPENLOOPS_REMIND_HORIZON_HOURS"])
        if env.get("OPENLOOPS_TZ"):
            kwargs["tz"] = env["OPENLOOPS_TZ"]
        if env.get("OPENLOOPS_REMIND_MORNING"):
            kwargs["morning"] = env["OPENLOOPS_REMIND_MORNING"]
        if env.get("OPENLOOPS_REMIND_DELIVER"):
            kwargs["deliver"] = env["OPENLOOPS_REMIND_DELIVER"]
        if env.get("OPENLOOPS_REMIND_OPEN_URL"):
            kwargs["open_url"] = env["OPENLOOPS_REMIND_OPEN_URL"]
        elif environ is None:  # the process's own settings: the settings file too
            try:
                kwargs["open_url"] = _remind_section().get("open_url") or None
            except ValueError as exc:  # a bad optional key never stops the reminders
                _warn(f"{exc}; hidden pushes go out without a link")
        if kwargs.get("open_url") and not _is_open_url(kwargs["open_url"]):
            _warn(
                f"remind open_url {kwargs['open_url']!r} is not an https:// page; "
                "hidden pushes go out without a link"
            )
            kwargs["open_url"] = None
        for key, name, kind in (
            ("rearm_cap", "OPENLOOPS_REMIND_REARM_CAP", int),
            ("rearm_budget", "OPENLOOPS_REMIND_REARM_BUDGET", int),
            ("rearm_fresh_days", "OPENLOOPS_REMIND_REARM_FRESH_DAYS", float),
        ):
            if env.get(name):
                try:
                    kwargs[key] = kind(env[name])
                    if kind is float and not math.isfinite(kwargs[key]):
                        raise ValueError
                except ValueError:
                    raise ValueError(
                        f"{name}={env[name]!r} is not a number of the right kind ({kind.__name__})"
                    ) from None
        return cls(**kwargs)

    def __post_init__(self) -> None:
        """Refuse a bad morning or re-arm setting once, where it is read, with its name.

        The time zone is not resolved here: it is read when it is used (a machine without
        tz data then fails at that point, with its own message), as before.
        """
        try:
            self._rearm(zone=None)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"reminder settings: {exc}") from None
        if self.open_url is not None and not _is_open_url(self.open_url):
            raise ValueError(
                f"reminder settings: open_url must be an https:// page behind sign-in, not {self.open_url!r}"
            )

    @property
    def rearm(self) -> _loops.Rearm:
        """The re-arm policy :func:`openloops.loops.evaluate` applies (#389)."""
        return self._rearm(zone=self.zone)

    def _rearm(self, *, zone) -> _loops.Rearm:
        return _loops.Rearm(
            cap=self.rearm_cap,
            daily_budget=self.rearm_budget,
            morning=self.morning,
            zone=zone,
            fresh_for=timedelta(days=self.rearm_fresh_days),
        )

    @property
    def horizon(self) -> timedelta:
        """How far ahead a reminder may be scheduled: the configured hours, capped at the loops module's maximum."""
        return min(timedelta(hours=self.horizon_hours), _loops.MAX_HORIZON)

    @property
    def zone(self) -> tzinfo | None:
        """A ``ZoneInfo``, or ``None`` for the machine's own zone (see :func:`attach`)."""
        if not self.tz:
            return None
        if self.tz.upper() in ("UTC", "Z"):
            return timezone.utc  # needs no tz database (Windows ships none)
        try:
            return ZoneInfo(self.tz)
        except ZoneInfoNotFoundError:
            raise ValueError(
                f"unknown time zone {self.tz!r} (an IANA name such as Europe/Paris; "
                "on Windows, pip install tzdata)"
            ) from None

    @property
    def channel_label(self) -> str:
        """The channel's name only: a topic in the reference is a bearer secret."""
        return self.channel.partition(":")[0] + ":"


def attach(naive: datetime, zone: tzinfo | None) -> datetime:
    """``naive`` read in ``zone``; ``None`` means this machine's zone, DST rules included.

    >>> attach(datetime(2026, 7, 1, 9, 0), timezone.utc).isoformat()
    '2026-07-01T09:00:00+00:00'
    """
    return naive.replace(tzinfo=zone) if zone is not None else naive.astimezone()


def local(when: datetime, zone: tzinfo | None) -> datetime:
    """``when`` shown in ``zone``, or in this machine's zone (DST-aware) when ``None``."""
    return when.astimezone(zone) if zone is not None else when.astimezone()


#: Set to ``1`` to let the real sender run inside a test (an end-to-end check that
#: really means to send). Anything else, under pytest, holds it.
ALLOW_SEND_UNDER_TEST = "OPENLOOPS_ALLOW_SEND_UNDER_TEST"


def under_test(environ: Mapping[str, str] | None = None) -> bool:
    """Whether a test is running and has not asked for real sends.

    >>> under_test({"PYTEST_CURRENT_TEST": "t.py::x (call)"})
    True
    >>> under_test({"PYTEST_CURRENT_TEST": "t", "OPENLOOPS_ALLOW_SEND_UNDER_TEST": "1"})
    False
    >>> under_test({})
    False
    """
    env = os.environ if environ is None else environ
    return (
        bool(env.get("PYTEST_CURRENT_TEST")) and env.get(ALLOW_SEND_UNDER_TEST) != "1"
    )


class NtfyDelivery:
    """The default ``deliver``: correspond's ntfy channel, one sequence id per loop.

    ``send`` and ``get_channel`` default to correspond's, imported when first used, so
    ``import openloops.remind`` costs nothing and tests inject fakes. **Under pytest the
    real ones are held** (:func:`under_test`): a test that forgot its fake gets a
    ``DeliveryError`` saying nothing was sent, never a real push on the owner's phone.
    """

    def __init__(
        self,
        ref: str = "ntfy:",
        *,
        send: Callable[..., Any] | None = None,
        get_channel: Callable[[str], Any] | None = None,
    ) -> None:
        """Deliver through the channel named by ``ref``; ``send`` and ``get_channel`` replace correspond's, for tests."""
        self.ref = ref
        self._send = send
        self._get_channel = get_channel

    def _correspond(self):
        if self._send is None or self._get_channel is None:
            if under_test():
                raise DeliveryError(
                    "not sent: running under a test with no fake sender injected "
                    f"(set {ALLOW_SEND_UNDER_TEST}=1 to send for real)"
                )
            try:
                import correspond
            except ImportError as exc:  # pragma: no cover - depends on the extra
                raise DeliveryError(
                    "reminders deliver through correspond, which needs Python 3.11+: "
                    "pip install 'openloops[remind]'"
                ) from exc
            self._send = self._send or correspond.send
            self._get_channel = self._get_channel or correspond.get_channel
        return self._send, self._get_channel

    def _publish(
        self,
        loop: Loop,
        *,
        title: str,
        text: str,
        at: datetime | None,
        public: Mapping[str, Any] | None = None,
    ):
        send, _ = self._correspond()
        native: dict[str, Any] = {"sequence_id": loop.id}
        if at is not None:
            native["at"] = int(at.timestamp())
        if public and public.get("url"):
            native["click"] = public["url"]
        try:
            result = send(self.ref, text, title=title, priority="high", native=native)
        except Exception as exc:  # correspond raises its own error types
            raise DeliveryError(f"{type(exc).__name__}: {exc}") from exc
        if not result.ok:
            raise DeliveryError(result.error or "the channel refused the message")

    def schedule(
        self,
        loop: Loop,
        *,
        at: datetime,
        title: str,
        text: str,
        public: Mapping[str, Any] | None = None,
    ) -> None:
        """Schedule ``title``/``text`` for ``loop`` to be delivered at ``at``; a tap opens ``public['url']``."""
        self._publish(loop, title=title, text=text, at=at, public=public)

    def now(
        self,
        loop: Loop,
        *,
        title: str,
        text: str,
        public: Mapping[str, Any] | None = None,
    ) -> None:
        """Deliver ``title``/``text`` for ``loop`` immediately; a tap opens ``public['url']``."""
        self._publish(loop, title=title, text=text, at=None, public=public)

    def cancel(self, loop: Loop) -> None:
        """Cancel the scheduled delivery for ``loop``; ``DeliveryError`` if the channel refuses."""
        send, get_channel = self._correspond()
        channel_name, _, topic = self.ref.partition(":")
        try:
            channel = get_channel(channel_name)
            channel.cancel(channel.parse_ref(topic), loop.id)
        except Exception as exc:  # correspond raises its own error types
            raise DeliveryError(str(exc)) from exc


class LoopsStore(MutableMapping[str, Loop]):
    """``Loop`` records as ``<id>.json`` files, each write atomic."""

    def __init__(
        self, files: MutableMapping[str, str], *, lock_path: Path | None = None
    ) -> None:
        """Keep the ``files`` mapping (file name to JSON text) the loops are stored in;
        ``lock_path`` is the file :meth:`lock` holds (none: no locking)."""
        self.files = files
        self.lock_path = lock_path

    def lock(self):
        """Hold every other writer off while a loop is read, acted on and written back."""
        return _file_lock(self.lock_path) if self.lock_path else nullcontext()

    def __getitem__(self, key: str) -> Loop:
        """The loop stored under ``key``."""
        return Loop.from_dict(json.loads(self.files[f"{key}.json"]))

    def __setitem__(self, key: str, loop: Loop) -> None:
        """Store ``loop`` under ``key``, which must be the loop's own id."""
        if key != loop.id:
            raise KeyError(f"key {key!r} is not the loop's id {loop.id!r}")
        self.files[f"{key}.json"] = json.dumps(loop.to_dict(), indent=1) + "\n"

    def __delitem__(self, key: str) -> None:
        """Delete the loop stored under ``key``."""
        del self.files[f"{key}.json"]

    def __iter__(self) -> Iterator[str]:
        """The ids of the stored loops."""
        for name in self.files:
            if name.endswith(".json") and "/" not in name:
                yield name[: -len(".json")]

    def __len__(self) -> int:
        """The number of stored loops."""
        return sum(1 for _ in self)


def loops_store(rootdir: str | Path | None = None) -> LoopsStore:
    """The default store: ``~/.local/share/openloops/loops/<id>.json``."""
    root = Path(rootdir).expanduser() if rootdir else data_dir() / "loops"
    return LoopsStore(AtomicTextFiles(root), lock_path=root / ".lock")


#: How long a writer waits for another. Past it, it goes on without the lock: a hung
#: process must not stop every reminder, and a lost update is the smaller harm.
LOCK_WAIT = timedelta(seconds=150)
_LOCK_POLL = 0.05
_held = threading.local()


def _try_lock(handle: Any) -> None:
    """Take the exclusive lock on an open file, or raise ``OSError`` at once; closing the
    file lets it go. ``flock``, and on Windows a lock on the file's first byte."""
    try:
        import fcntl
    except ImportError:
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def _file_lock(path: Path, *, wait: timedelta = LOCK_WAIT) -> Iterator[None]:
    """A lock on ``path`` across processes and threads, reentrant within a thread."""
    held = _held.__dict__
    if held.get(str(path)):
        yield
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(path, "a")
    except OSError:  # a read-only store: the write itself will say so
        yield
        return
    with handle:
        until = time.monotonic() + wait.total_seconds()
        while True:
            try:
                _try_lock(handle)
                break
            except OSError:
                if time.monotonic() >= until:
                    _warn(f"the loops are held by another process for over {wait}")
                    break
                time.sleep(_LOCK_POLL)
        held[str(path)] = True
        try:
            yield
        finally:  # closing the file lets the lock go
            held.pop(str(path), None)


def _lock(store: Any):
    """The store's own lock, or none for a plain mapping."""
    lock = getattr(store, "lock", None)
    return lock() if callable(lock) else nullcontext()


def _serialised(verb: Callable[..., Any]) -> Callable[..., Any]:
    """``verb`` (which takes ``store=``) as one step no other writer comes between."""

    @functools.wraps(verb)
    def locked(*args: Any, store: Any = None, **kwargs: Any) -> Any:
        store = loops_store() if store is None else store
        with _lock(store):
            return verb(*args, store=store, **kwargs)

    return locked


_ISO = r"\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d{3}|\.\d{6})?)?(Z|[+-]\d{2}:\d{2})?)?"
_DURATION = re.compile(r"(\d+(?:\.\d+)?)\s*([smhdw])")
_UNIT = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days", "w": "weeks"}


def parse_in(text: str) -> timedelta:
    """A duration such as ``20m``, ``3h``, ``2d`` or ``1h30m``.

    >>> parse_in("1h30m")
    datetime.timedelta(seconds=5400)
    """
    cleaned = text.strip().lower().replace(" ", "")
    parts = _DURATION.findall(cleaned)
    if not parts or "".join(n + u for n, u in parts) != cleaned:
        raise ValueError(f"not a duration: {text!r} (use e.g. 20m, 3h, 2d, 1h30m)")
    return sum((timedelta(**{_UNIT[u]: float(n)}) for n, u in parts), timedelta())


def parse_at(text: str, *, now: datetime, zone: tzinfo | None) -> datetime:
    """An ISO date-time (naive means ``zone``), an ISO date (09:00 that day) or ``HH:MM``
    (the next one). Natural language is the calling agent's job, not this function's.

    >>> z = timezone.utc
    >>> now = datetime(2026, 11, 19, 12, 0, tzinfo=z)
    >>> parse_at("09:30", now=now, zone=z).isoformat()
    '2026-11-20T09:30:00+00:00'
    >>> parse_at("2026-11-21", now=now, zone=z).isoformat()
    '2026-11-21T09:00:00+00:00'
    >>> parse_at("2026-12-07T09:00:00.000Z", now=now, zone=z).isoformat()  # a browser's toISOString()
    '2026-12-07T09:00:00+00:00'
    """
    raw = text.strip()
    hint = f"not a time: {text!r} (use HH:MM, YYYY-MM-DD, or YYYY-MM-DDTHH:MM)"
    if re.fullmatch(r"\d{1,2}:\d{2}", raw):
        hour, minute = map(int, raw.split(":"))
        if hour > 23 or minute > 59:
            raise ValueError(hint)
        today = local(now, zone).replace(tzinfo=None)
        naive = today.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if attach(naive, zone) <= now:
            naive += timedelta(days=1)
        return attach(naive, zone)
    if not re.fullmatch(_ISO, raw):
        raise ValueError(hint)
    try:
        when = datetime.fromisoformat(raw.replace("Z", "+00:00").replace(" ", "T"))
    except ValueError:
        raise ValueError(hint) from None
    if len(raw) == 10:  # a date alone: 09:00 that day
        when = when.replace(hour=9)
    return when if when.tzinfo else attach(when, zone)


def parse_when(text: str, *, now: datetime, zone: tzinfo | None) -> datetime:
    """A duration from ``now`` (``3h``, ``1h30m``) or a time (:func:`parse_at`): the one form a CLI flag takes.

    >>> now = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)
    >>> parse_when("3h", now=now, zone=timezone.utc).isoformat()
    '2026-11-19T15:00:00+00:00'
    """
    try:
        return now + parse_in(text)
    except ValueError:
        return parse_at(text, now=now, zone=zone)


def _as_time(value: str | datetime, *, now: datetime, zone) -> datetime:
    """A string through :func:`parse_when`; a naive datetime read in ``zone``."""
    if isinstance(value, str):
        return parse_when(value, now=now, zone=zone)
    return value if value.tzinfo else attach(value, zone)


def _load_saying(store: Mapping[str, Loop]) -> list[Loop]:
    """Every loop that reads, for a list a person looks at: what is left out is said."""
    loops, skipped = _load(store)
    if skipped:
        _warn(f"left out, could not be read: {', '.join(skipped)}")
    return loops


#: What reading one stored loop raises when it is gone, damaged or cannot be opened.
UNREADABLE = (KeyError, ValueError, TypeError, OSError, RecursionError)


def _load(store: Mapping[str, Loop]) -> tuple[list[Loop], list[str]]:
    """Every loop that reads; the keys of those that do not (one bad file must not stop the rest)."""
    loops, skipped = [], []
    for key in list(store):
        try:
            loop = store[key]
        except UNREADABLE as exc:
            skipped.append(f"{key}: {type(exc).__name__}")
            continue
        if loop.id != key:
            skipped.append(f"{key}: holds {loop.id}")
            continue
        loops.append(loop)
    return loops, skipped


def _is_open_url(url: Any) -> bool:
    """An https link with no space or control character in it."""
    text = str(url)
    return text.startswith("https://") and not any(
        c.isspace() or ord(c) < 32 for c in text
    )


def _warn(message: str) -> None:
    import sys

    print(f"openloops remind: {message}", file=sys.stderr)


def _remind_section(*, path: Path | None = None) -> dict[str, Any]:
    """The ``remind`` section of the openloops settings file (``{}`` when there is none).

    An unreadable file is an error, never a silent default (a reminder sent the wrong way
    is worse than one refused).
    """
    from openloops.store import config_path

    path = path or config_path()
    if not path.exists():
        return {}
    try:
        section = json.loads(path.read_text(encoding="utf-8")).get("remind") or {}
        if not isinstance(section, dict):
            raise ValueError("'remind' is not an object")
        return section
    except (OSError, ValueError, AttributeError) as exc:
        raise ValueError(f"{path}: cannot read the remind settings ({exc})") from exc


def configured_deliver(*, path: Path | None = None) -> str | None:
    """The ``remind.deliver`` reference in the openloops settings file, if any.

    A missing file or key means none; an unreadable file is an error.
    """
    return _remind_section(path=path).get("deliver") or None


#: Short names for a ``deliver`` reference (``OPENLOOPS_REMIND_DELIVER=notices``).
DELIVER_ALIASES = {"notices": "notices.openloops:delivery"}


def load_deliver(ref: str) -> Any:
    """The ``deliver`` a ``module:factory`` reference names: the factory, called with no
    arguments. The module is imported only here, so openloops depends on none of them.

    >>> load_deliver("collections:OrderedDict")
    OrderedDict()
    >>> load_deliver("no-colon")
    Traceback (most recent call last):
      ...
    ValueError: a deliver reference is module:factory, not 'no-colon'
    """
    import importlib

    ref = DELIVER_ALIASES.get(ref, ref)
    module, sep, name = ref.partition(":")
    if not (sep and module and name):
        raise ValueError(f"a deliver reference is module:factory, not {ref!r}")
    try:
        factory = getattr(importlib.import_module(module), name)
    except (ImportError, AttributeError) as exc:
        raise ValueError(
            f"cannot load the reminder channel {ref!r} ({exc}); fix or remove "
            "OPENLOOPS_REMIND_DELIVER / remind.deliver in the openloops settings"
        ) from exc
    return factory()


def _resolve(store, deliver, settings):
    settings = settings or RemindSettings.from_env()
    store = loops_store() if store is None else store
    if deliver is None:
        ref = settings.deliver or configured_deliver()
        deliver = load_deliver(ref) if ref else NtfyDelivery(settings.channel)
    return store, deliver, settings


def _source_ref(loop: Loop) -> str:
    return str((loop.source or {}).get("ref") or "")


def find(
    store: Mapping[str, Loop], ref: str, *, only_source: str | None = None
) -> Loop:
    """A loop by id, by a unique prefix (with or without ``loop-``), or by its hex suffix.

    ``only_source`` narrows the search to loops whose ``source.ref`` is exactly that: a
    surface that may only touch what it set itself (a voice connector) passes its own
    name, and every other loop is, for it, not there.
    """
    ref = (ref or "").strip()
    if not ref:
        raise KeyError("name a loop: its id, a unique prefix, or its last part")
    if only_source is not None:
        store = {
            loop.id: loop
            for loop in _load(store)[0]
            if _source_ref(loop) == only_source
        }
    if ref in store:
        return store[ref]
    matches = [
        k
        for k in store
        if k.startswith(ref) or k.startswith(f"loop-{ref}") or k.endswith(f"-{ref}")
    ]
    if len(matches) == 1:
        return store[matches[0]]
    if not matches:
        set_from = f" set from {only_source}" if only_source is not None else ""
        raise KeyError(f"no loop {ref!r}{set_from}")
    raise KeyError(
        f"{ref!r} matches {len(matches)} loops: {', '.join(sorted(matches))}"
    )


#: The words a hidden push may say for each GTD list: the method's own, so they say
#: nothing about the loop. Another list's push just says "Reminder".
PLACE_WORDS = {
    "in": "to sort",
    "next": "next action",
    "waiting": "waiting for",
    "someday": "someday",
    "reference": "reference",
}


def _short_id(loop: Loop) -> str:
    return loop.id.rsplit("-", 1)[-1]


def page_url(loop: Loop, settings: RemindSettings) -> str | None:
    """The loop's own page, behind sign-in, where it is marked done or snoozed: the
    settings' ``open_url`` for this loop, or ``None``. It says nothing about the loop.

    >>> s = RemindSettings(open_url="https://board.example/#needs?loop={short}")
    >>> page_url(_loops.new_loop("Call Dr Smith", id="loop-20261214-c5f66d"), s)
    'https://board.example/#needs?loop=c5f66d'
    """
    if not settings.open_url:
        return None
    return settings.open_url.replace(
        "{short}", quote(_short_id(loop), safe="")
    ).replace("{id}", quote(loop.id, safe=""))


def links_of(loop: Loop) -> list[dict[str, str]]:
    """What the loop is about, as addresses: those it keeps, its source's own, and the
    issue whose closing ends it. Pure: nothing is looked up.

    >>> links_of(_loops.new_loop("x", id="l", done_when={"issue": "acme/desk#5"}))
    [{'url': 'https://github.com/acme/desk/issues/5'}]
    """
    source = loop.source or {}
    implied = []
    if _is_open_url(source.get("url")):
        implied.append({"url": source["url"]})
    for ref in (_issue_of(loop), source.get("ref")):
        if _is_open_url(ref):
            implied.append({"url": ref})
        elif ref and re.fullmatch(r"[\w.-]+/[\w.-]+#\d+", str(ref)):
            implied.append({"url": _links.issue_url(ref)})
    # A stored address no channel would take must not stop the push that carries it.
    return [
        x for x in _links.merged(loop.links, implied) if _links.is_address(x["url"])
    ]


def public_push(
    loop: Loop, settings: RemindSettings, *, late_minutes: int = 0
) -> dict[str, Any]:
    """What a public relay may show for a hidden loop, so the push can still be acted on.

    Its GTD list, a short id (the id's last part, which ``ol loop`` and ``ol done`` take),
    whether it is late or back again, and ``url``: the settings' ``open_url`` for this loop
    (a page behind sign-in; ``{short}`` is the short id, ``{id}`` the whole one, which
    also carries the day it was set), else ``None`` and the text names the command. Never
    the title, project, contexts or an issue: those can name people, clients or
    repositories. Pure.

    >>> s = RemindSettings(open_url="https://board.example/#needs?loop={short}")
    >>> p = public_push(_loops.new_loop("Call Dr Smith", id="loop-20261214-c5f66d"), s)
    >>> p["title"], p["text"]
    ('Reminder: next action', 'Tap to open it on your board (c5f66d).')
    >>> p["url"]
    'https://board.example/#needs?loop=c5f66d'
    >>> public_push(_loops.new_loop("x", id="loop-1-ab12"), RemindSettings())["text"]
    'A reminder you set is due. On the Mac: ol loop ab12'
    """
    word = PLACE_WORDS.get(getattr(loop, "list", None) or "")
    title = f"{settings.generic_title}: {word}" if word else settings.generic_title
    short = _short_id(loop)
    url = page_url(loop, settings)
    text = (
        f"Tap to open it on your board ({short})."
        if url
        else f"{settings.generic_text} On the Mac: ol loop {short}"
    )
    if late_minutes > 1:
        text += f" (late by {late_minutes} min)"
    if loop.repeat is not None:
        n = int(loop.repeat.get("asked") or 0) + 1
        times = "the first time" if n == 1 else f"{_ordinal(n)} time"
        text += f" Asking {times}: it comes back until it is done or you drop it."
    elif _loops.rearms(loop):
        text += (
            f" Back a {_ordinal(_loops.rearms(loop) + 1)} time, as it is still open."
        )
    return {"title": title[:120], "text": text, "url": url}


#: What makes a title one a public relay never shows: an address, a path or repository
#: (``owner/repo``), a site (``x.example``), a numbered item (``#12``). Wider than what
#: :mod:`openloops.links` finds on purpose: hiding a harmless title costs a tap, showing a
#: private name cannot be undone.
_NAMES_A_PLACE = re.compile(r"://|[\w.-]/[\w.-]|#\s?\d|\b[\w-]+\.[a-z]{2,}\b", re.I)


def _as_pushed(loop: Loop) -> Loop:
    """The loop as a delivery sees it: a title that names a repository, a site or an
    address is never shown to a public relay, whatever ``reveal`` says (a private channel
    shows every title anyway).

    >>> _as_pushed(_loops.new_loop("Stretch", id="l", reveal=True)).reveal
    True
    >>> _as_pushed(_loops.new_loop("Review acme/desk", id="l", reveal=True)).reveal
    False
    """
    if loop.reveal and _NAMES_A_PLACE.search(loop.title):
        return replace(loop, reveal=False)
    return loop


def _takes(method: Any, *names: str) -> bool:
    """Whether a ``deliver`` method names these parameters (notices' does; an older one may
    not, and one that takes only ``**kwargs`` is not assumed to)."""
    import inspect

    if method is None:
        return False
    try:
        return set(names) <= set(inspect.signature(method).parameters)
    except (TypeError, ValueError):
        return False


def _takes_public(method: Any) -> bool:
    return _takes(method, "public")


def _takes_links(method: Any) -> bool:
    return _takes(method, "links", "page")


def _send(
    deliver: Any,
    op: str,
    loop: Loop,
    public: dict[str, Any],
    settings: RemindSettings,
    **kwargs,
) -> Any:
    """``deliver.schedule`` / ``now`` / ``amend``, handing over ``public``, and the
    ``links`` with the loop's ``page``, when it takes them."""
    method = getattr(deliver, op)
    if not loop.reveal and _takes_public(method):
        kwargs["public"] = public
    if _takes_links(method):
        kwargs["links"] = links_of(loop)
        kwargs["page"] = page_url(loop, settings)
    return method(loop, **kwargs)


#: The longest title handed to a channel: a private list shows a long one whole, so a cut
#: is for the pathological case only. Without its own note a channel keeps the short one.
_TITLE_MAX, _SHORT_TITLE_MAX = 400, 120


def _note(loop: Loop, settings: RemindSettings, *, late_minutes: int = 0) -> str:
    """What a private copy says under its title and links: only what those do not say.

    Nothing for a first push. Never the title again, and no command when the loop has a
    page to tap.

    >>> _note(_loops.new_loop("Call the bank", id="loop-1-ab12"), RemindSettings())
    'Done: ol done ab12 (on the Mac).'
    >>> s = RemindSettings(open_url="https://board.example/#needs?loop={short}")
    >>> _note(_loops.new_loop("Call the bank", id="loop-1-ab12"), s)
    ''
    """
    said = []
    if late_minutes > 1:
        said.append(f"Late by {late_minutes} min.")
    if loop.repeat is not None:
        n = int(loop.repeat.get("asked") or 0) + 1
        end = "its issue is closed" if _issue_of(loop) else "it is done"
        said.append(
            (f"Back a {_ordinal(n)} time" if n > 1 else "Comes back")
            + f", until {end} or you drop it."
        )
    elif n := _loops.rearms(loop):
        last = n >= settings.rearm_cap
        said.append(
            f"Back a {_ordinal(n + 1)} time, still open."
            + (
                " The last push: after this it waits in your weekly review."
                if last
                else ""
            )
        )
    if not settings.open_url:
        said.append(f"Done: ol done {_short_id(loop)} (on the Mac).")
    return " ".join(said)


def _push_text(
    loop: Loop, settings: RemindSettings, *, late_minutes: int = 0, deliver: Any = None
):
    """The title and text of a push: generic unless the loop reveals itself or the
    channel ``redacts`` per channel on its own (it gets the real title and ``loop.reveal``)."""
    shown = loop.reveal or getattr(deliver, "redacts", False) is True
    if not shown:  # the channel shows what it is given: only what a public relay may
        if not _takes_public(getattr(deliver, "now", None)):  # no link can go with it
            settings = replace(settings, open_url=None)
        public = public_push(loop, settings, late_minutes=late_minutes)
        return public["title"], public["text"]
    if _takes_links(getattr(deliver, "now", None)):  # it shows a title and a note apart
        note = _note(loop, settings, late_minutes=late_minutes)
        return loop.title[:_TITLE_MAX], note
    title = text = loop.title
    if late_minutes > 1:
        text += f" (late by {late_minutes} min)"
    if loop.repeat is not None:
        n = int(loop.repeat.get("asked") or 0) + 1
        times = "the first time" if n == 1 else f"{_ordinal(n)} time"
        text += (
            f" Asking {times}: it comes back until "
            + (
                f"{loop.done_when['issue']} is closed"
                if _issue_of(loop)
                else "it is done"
            )
            + f" or you drop it (ol done {loop.id})."
        )
    elif _loops.rearms(loop):
        n = _loops.rearms(loop) + 1
        text += (
            f" Back a {_ordinal(n)} time, as it is still open"
            f" (ol done {loop.id}, or snooze it); after the last it waits in your weekly review."
        )
    return title[:_SHORT_TITLE_MAX], text


def _ordinal(n: int) -> str:
    """>>> [_ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22)]
    ['1st', '2nd', '3rd', '4th', '11th', '12th', '13th', '21st', '22nd']
    """
    if 10 <= n % 100 <= 20:
        return f"{n}th"
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th') }"


def _issue_of(loop: Loop) -> str | None:
    return (loop.done_when or {}).get("issue") or None


#: How a reminder that repeats until done comes back: daily for a week, then every 3 days.
DFLT_REPEAT = {"every_days": 1, "after_days": 7, "then_every_days": 3}
#: How often the tick asks GitHub whether a reminder's issue is closed (it runs each minute).
DFLT_ISSUE_CHECK = timedelta(hours=1)


def _next_repeat(loop: Loop, now: datetime, settings: RemindSettings) -> datetime:
    """The next time a repeating reminder comes back, after it fired at about ``now``."""
    repeat = loop.repeat or {}
    started = _loops.to_utc(repeat.get("started") or loop.created)
    gap = _loops.repeat_gap_days(repeat, since_start=now - started)
    hour, minute = (
        int(x) for x in str(repeat.get("at") or settings.morning).split(":")
    )
    day = local(now, settings.zone).date() + timedelta(days=gap)
    return _loops.to_utc(
        attach(datetime(day.year, day.month, day.day, hour, minute), settings.zone)
    )


def _rearm(loop: Loop, now: datetime, settings: RemindSettings) -> Loop:
    """A repeating reminder that just fired goes back on the clock, its count one higher."""
    asked = int((loop.repeat or {}).get("asked") or 0) + 1
    nxt = _next_repeat(loop, now, settings)
    shown = local(nxt, settings.zone)
    return _loops.mark(
        loop,
        now,
        "repeated",
        state="submitted",
        remind_at=_loops.iso(nxt),
        armed=None,
        repeat={**(loop.repeat or {}), "asked": asked},
        note=f"asked {asked} time(s); back {shown:%a %d %b %H:%M}",
    )


def _again(woke: Loop, now: datetime, settings: RemindSettings) -> Loop:
    """What a loop that was just pushed becomes. The push is out whatever happens here, so
    a record too damaged to repeat stays fired rather than being pushed again."""
    if woke.repeat is None:
        return woke
    try:
        return _rearm(woke, now, settings)
    except Exception as exc:
        note = f"cannot repeat: {type(exc).__name__}: {exc}"
        return _loops.mark(woke, now, "repeat-failed", by="tick", note=note)


def issue_closed(ref: str) -> bool | None:
    """Whether a GitHub issue is closed (``gh``); ``None`` when that cannot be told."""
    import subprocess

    from openloops.runbook import parse_ref

    owner, repo, number = parse_ref(ref)
    try:
        done = subprocess.run(
            [
                "gh",
                "issue",
                "view",
                str(number),
                "-R",
                f"{owner}/{repo}",
                "--json",
                "state",
                "-q",
                ".state",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    state = done.stdout.strip().upper() if done.returncode == 0 else ""
    return {"CLOSED": True, "OPEN": False}.get(state)


def _apply(
    loop: Loop, action: Mapping[str, Any], *, deliver, settings, now: datetime
) -> Loop:
    """Carry out one evaluator action; a channel failure is logged and left for the next tick."""
    kind, told = action["action"], _as_pushed(loop)
    try:
        if kind == "arm":
            at = _loops.to_utc(action["at"])
            title, text = _push_text(told, settings, deliver=deliver)
            public = public_push(loop, settings)
            if at - now < _loops.MIN_SCHEDULE_LEAD:
                _send(deliver, "now", told, public, settings, title=title, text=text)
                woke = _loops.mark(
                    loop, now, "woke", state="input-required", armed=None
                )
                return _again(woke, now, settings)
            _send(
                deliver,
                "schedule",
                told,
                public,
                settings,
                at=at,
                title=title,
                text=text,
            )
            return _loops.mark(
                loop,
                now,
                "armed",
                armed={"sequence_id": loop.id, "at": action["at"]},
                note=f"scheduled on {settings.channel_label} for {action['at']}",
            )
        if kind == "deliver":
            late = action["late_minutes"]
            title, text = _push_text(told, settings, late_minutes=late, deliver=deliver)
            public = public_push(loop, settings, late_minutes=late)
            _send(deliver, "now", told, public, settings, title=title, text=text)
            woke = _loops.mark(
                loop,
                now,
                "woke",
                state="input-required",
                armed=None,
                note=f"delivered late by {action['late_minutes']} min"
                if action["late_minutes"] > 1
                else None,
            )
            return _again(woke, now, settings)
        if kind == "woke":
            held = {"pushed": loop.armed["at"]}  # not the time this tick noticed it
            woke = _loops.mark(loop, now, "woke", state="input-required", detail=held)
            return _again(woke, now, settings)
        if kind == "disarm":
            deliver.cancel(loop)
            return _loops.mark(loop, now, "disarmed", armed=None)
        if kind == "rearm":
            at = _loops.to_utc(action["at"])
            shown = local(at, settings.zone)
            return _loops.mark(
                loop,
                now,
                "rearmed",
                state="submitted",
                remind_at=action["at"],
                armed=None,
                detail={"for": action["at"], "count": action["count"]},
                note=f"came back unanswered; back {shown:%a %d %b %H:%M} "
                f"({action['count']} of {settings.rearm_cap})",
            )
    except DeliveryError as exc:
        return _failed(loop, now, f"{kind}: {exc}")
    raise ValueError(f"unknown action {kind!r}")


def _failed(loop: Loop, now: datetime, note: str) -> Loop:
    """Log a channel failure; a repeat of the last one is counted, not appended again."""
    last = loop.log[-1] if loop.log else {}
    if last.get("event") == "delivery-failed" and last.get("note") == note:
        again = {**last, "count": last.get("count", 1) + 1, "last_at": _loops.iso(now)}
        return replace(loop, log=(*loop.log[:-1], again))
    return _loops.mark(loop, now, "delivery-failed", by="tick", note=note)


def _aside_no_longer_than_its_reminder(loop: Loop) -> Loop:
    """*loop*, its task set aside (``extra.snoozed_until``) at most until its next push.

    A loop brought forward (a thaw, a shorter snooze) brings its task back to ``ol owed``
    with it. Moved later, the snooze stays as it is: a push later than the task's own
    return hides nothing.
    """
    until, at = loop.extra.get("snoozed_until"), loop.remind_at
    try:
        if not (until and at) or _loops.to_utc(until) <= _loops.to_utc(at):
            return loop
    except (TypeError, ValueError, AttributeError, OverflowError):
        return loop  # a date nobody can read: nothing to compare
    until = _loops.iso(_loops.to_utc(at))
    return replace(loop, extra={**loop.extra, "snoozed_until": until})


def _settle(loop: Loop, *, store, deliver, settings, now: datetime) -> Loop:
    """Evaluate one loop now, apply what it needs, save it."""
    loop = _aside_no_longer_than_its_reminder(loop)
    # One loop alone cannot see the morning's budget: only the tick, over every loop,
    # brings a fired loop back.
    for action in _loops.evaluate([loop], now, horizon=settings.horizon, rearm=None):
        loop = _apply(loop, action, deliver=deliver, settings=settings, now=now)
    store[loop.id] = loop
    return loop


#: Said when the channel failed to take back the copy of a time that no longer holds.
OLD_COPY_NOTE = "the channel failed, so its old copy may still be there"


def _echo(loop: Loop, settings: RemindSettings, now: datetime) -> str:
    failed = loop.log and loop.log[-1].get("event") == "delivery-failed"
    kept = failed and str(loop.log[-1].get("note") or "").startswith("disarm:")
    if not loop.remind_at:
        echo = "no time set: listed by `ol loops`, never pushed"
        return f"{echo}; {OLD_COPY_NOTE}" if kept else echo
    if loop.proposed_by and loop.open:
        place = "next" if loop.list == "in" else loop.list
        return (
            f"never pushed while it is a proposal by {loop.proposed_by}: "
            f"`ol organise {loop.id} {place} --accept` makes it yours"
        )
    when = _loops.to_utc(loop.remind_at)
    shown = local(when, settings.zone)
    delta = when - now
    hours, rest = divmod(-(-int(delta.total_seconds()) // 60), 60)  # round up
    days, hours = divmod(hours, 24)
    ahead = (
        f"{days}d {hours}h" if days else (f"{hours}h {rest}m" if hours else f"{rest}m")
    )
    if delta.total_seconds() <= 0 and not failed:
        return f"came back {shown:%a %d %b %H:%M %Z}; still open"
    if kept:
        how = f"saved; {OLD_COPY_NOTE}"
    elif failed:
        how = "NOT scheduled (the channel failed; the next tick retries)"
    elif loop.armed:
        how = f"push via {settings.channel_label}"
    elif loop.state == "input-required":
        how = f"pushed now via {settings.channel_label}"
    else:
        how = "pushed once it is within 3 days (the hourly tick arms it)"
    reveal = "" if _as_pushed(loop).reveal else " (title not sent)"
    return f"{shown:%a %d %b %H:%M %Z} (in {ahead}), {how}{reveal}"


#: Measured on ntfy.sh, 2026-11-19: a DELETE (or a replacement under the same sequence
#: id) of a *scheduled* message is acknowledged with a ``message_delete`` event, yet the
#: original is still delivered at its time. ntfy's documentation says otherwise; until
#: the server honours it, an early ``done`` or ``snooze`` is said, not hidden.
UNCANCELLABLE_NOTE = (
    "ntfy.sh still delivers a scheduled push that was cancelled or replaced, so the "
    "original push may arrive at {at} anyway"
)


def _pending_push(loop: Loop, now: datetime) -> str | None:
    """The time of a scheduled push still ahead of ``now``, if the loop had one armed."""
    armed_at = (loop.armed or {}).get("at")
    if armed_at and _loops.to_utc(armed_at) > now:
        return armed_at
    return None


def _warning(pending: str | None, settings: RemindSettings) -> dict[str, str]:
    if not pending:
        return {}
    shown = local(_loops.to_utc(pending), settings.zone)
    return {"warning": UNCANCELLABLE_NOTE.format(at=f"{shown:%a %d %b %H:%M}")}


def returns_of(loop: Loop) -> tuple[int, str | None]:
    """How often the same want came back as a later capture (its log's ``returned``
    events, one per source), and when it last did (#361)."""
    seen: dict[str, str] = {}
    for entry in loop.log:
        if entry.get("event") == "returned":
            key = str(entry.get("source") or entry.get("at"))
            seen[key] = max(seen.get(key, ""), str(entry.get("at") or ""))
    return len(seen), (max(seen.values()) or None) if seen else None


@_serialised
def returned(
    ref: str,
    *,
    source: str,
    by: str = "owner",
    store: MutableMapping[str, Loop] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Record on loop REF that ``source`` (a later capture's URL) asked for it again: one
    ``returned`` event in its append-only log, nothing else changed (its state, list and
    push stay as they are). Recording the same source twice changes nothing (#361)."""
    if not (source or "").strip():
        raise ValueError("name the capture that came back (source=, its URL)")
    store = loops_store() if store is None else store
    now = _loops.to_utc(now or datetime.now(timezone.utc))
    loop = find(store, ref)
    if not loop.open:
        raise ValueError(
            f"{loop.id} is {loop.state}: a return recorded there is never listed; "
            "make a new loop for the want that came back"
        )
    if any(
        e.get("event") == "returned" and e.get("source") == source for e in loop.log
    ):
        return {**_summary(loop), "recorded": False}
    event = {"at": _loops.iso(now), "event": "returned", "by": by, "source": source}
    loop = replace(loop, log=(*loop.log, event))
    store[loop.id] = loop
    return {**_summary(loop), "recorded": True}


def _summary(loop: Loop) -> dict[str, Any]:
    last = loop.log[-1] if loop.log else {}
    return {
        "id": loop.id,
        "title": loop.title,
        "state": loop.state,
        "list": loop.list,
        "proposed_by": loop.proposed_by,
        "project": loop.project,
        "remind_at": loop.remind_at,
        "due": loop.due,
        "armed": bool(loop.armed),
        "reveal": loop.reveal,
        "snoozes": loop.snoozes,
        "repeat": dict(loop.repeat) if loop.repeat is not None else None,
        "done_when": dict(loop.done_when) if loop.done_when else None,
        "returns": returns_of(loop)[0],
        "last_returned": returns_of(loop)[1],
        "last_event": last.get("event"),
        "last_note": last.get("note"),
        "source": dict(loop.source) if loop.source else None,
        "links": links_of(loop),
        "created": loop.created,
    }


def remind(
    title: str,
    *,
    at: str | datetime | None = None,
    in_: str | timedelta | None = None,
    due: str | datetime | None = None,
    reveal: bool = False,
    source: Mapping[str, Any] | None = None,
    by: str = "owner",
    daily_cap: int | None = None,
    place: str | None = None,
    waiting: Mapping[str, Any] | None = None,
    method: Any = None,
    until_done: bool = False,
    issue: str | None = None,
    is_closed: Any = None,
    idempotency_key: str | None = None,
    links: Iterable[str | Mapping[str, Any]] = (),
    lookup: _links.Lookup | None = None,
    store: MutableMapping[str, Loop] | None = None,
    deliver: Any = None,
    settings: RemindSettings | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Make a loop that comes back at ``at`` (or after ``in_``), arm it, and say when.

    ``idempotency_key`` makes a retry safe (a caller whose call timed out, an agent
    re-running a step): the same key returns the loop the first call made (``replayed:
    true``, no second loop, no second push); the same key with a different request (title,
    time, place...) is refused, never silently mapped to the first.

    ``until_done`` makes it come back after each push (:data:`DFLT_REPEAT`: daily at the
    first push's time of day, every 3 days after a week) until it is closed: ``ol done``,
    a cancel, or, with ``issue`` (``owner/repo#N``), that issue closing. With neither
    ``at`` nor ``in_`` it first comes back at the next ``settings.morning``.

    ``place`` is where the organising ``method`` (default GTD) files it; by default,
    where it sends an actionable item (GTD: ``next``). A loop on ``someday`` with a time
    is an incubated item that comes back on that date; one on ``waiting`` needs
    ``waiting={"on": <whom>}``.

    ``links`` are the addresses of what it is about (an https address, ``owner/repo#N``,
    or ``LABEL=`` either); those the title mentions are found by themselves
    (:func:`openloops.links.gather`; ``lookup`` is its seam). What pointed somewhere and
    has no address is in the result's ``links_missing``: say so, and give the address.

    Give at most one of ``at`` and ``in_``; with neither, the loop is listed but never
    pushed. Returns the loop's summary and ``echo``, the one line to repeat to the owner.

    ``daily_cap`` refuses a new loop once that many loops from the same ``source.ref``
    were created in the last 24 hours: a surface driven by a model that reads other
    people's text pins it, so a steered loop cannot flood the phone or the push quota.
    """
    # GitHub is asked before the loops are held, so a slow answer keeps no other writer
    # waiting; a retry whose loop exists already asks nothing.
    links = list(links or ())
    store = loops_store() if store is None else store
    known = idempotency_key is not None and _by_key(store, idempotency_key) is not None
    gathered = ([], []) if known else _links.gather(title, links, lookup=lookup)
    closed = bool(issue) and not known and _asked_closed(issue, is_closed)
    return _make(
        title,
        links=links,
        gathered=gathered,
        closed=closed,
        store=store,
        at=at,
        in_=in_,
        due=due,
        reveal=reveal,
        source=source,
        by=by,
        daily_cap=daily_cap,
        place=place,
        waiting=waiting,
        method=method,
        until_done=until_done,
        issue=issue,
        idempotency_key=idempotency_key,
        deliver=deliver,
        settings=settings,
        now=now,
    )


def _asked_closed(issue: str, is_closed: Any) -> bool:
    from openloops.runbook import normal_ref

    return bool((is_closed or issue_closed)(normal_ref(issue)))


@_serialised
def _make(
    title: str,
    *,
    links: list,
    gathered: tuple[list, list],
    closed: bool,
    at: Any,
    in_: Any,
    due: Any,
    reveal: Any,
    source: Any,
    by: Any,
    daily_cap: Any,
    place: Any,
    waiting: Any,
    method: Any,
    until_done: Any,
    issue: Any,
    idempotency_key: Any,
    deliver: Any,
    settings: Any,
    now: Any,
    store: MutableMapping[str, Loop],
) -> dict[str, Any]:
    """:func:`remind` once everything it asks GitHub is known: check, write, push."""
    store, deliver, settings = _resolve(store, deliver, settings)
    now = _loops.to_utc(now or datetime.now(timezone.utc))
    request = None
    if idempotency_key is not None:
        request = _request_of(
            title, at=at, in_=in_, due=due, reveal=reveal, place=place, waiting=waiting,
            until_done=until_done, issue=issue, source=source,
            **({"links": links} if links else {}),
        )  # fmt: skip
        if (first := _by_key(store, idempotency_key)) is not None:
            if first.extra.get("idempotency_request") != request:
                raise ValueError(
                    f"idempotency key {idempotency_key!r} was already used for a "
                    f"different reminder ({first.title!r}, {first.id}): use a new key"
                )
            return {
                **_summary(first),
                "echo": _echo(first, settings, now),
                "replayed": True,
            }
    if daily_cap is not None:
        ref = str((source or {}).get("ref") or "")
        since = now - timedelta(days=1)
        recent = [
            loop
            for loop in _load(store)[0]
            if _source_ref(loop) == ref and _loops.to_utc(loop.created) > since
        ]
        if len(recent) >= daily_cap:
            raise ValueError(
                f"{len(recent)} reminders from {ref or 'this source'} in the last 24 hours, "
                f"which is the cap ({daily_cap}); set more from the Mac"
            )
    if at is not None and in_ is not None:
        raise ValueError("give a time (at) or a delay (in), not both")
    when = None
    if in_ is not None:
        when = now + (parse_in(in_) if isinstance(in_, str) else in_)
    elif at is not None:
        when = _as_time(at, now=now, zone=settings.zone)
    if when is not None and _loops.to_utc(when) <= now:
        shown = local(_loops.to_utc(when), settings.zone)
        raise ValueError(f"{shown:%a %d %b %H:%M} is not in the future")
    if due is not None:
        due = _as_time(due, now=now, zone=settings.zone)
    found, missing = gathered
    repeat = done_when = None
    if until_done or issue:
        if issue:
            from openloops.runbook import normal_ref

            issue = normal_ref(issue)
            if closed:
                raise ValueError(f"{issue} is already closed: nothing to remind of")
            done_when = {"issue": issue}
        if when is None:
            when = _next_morning(now, settings)
        repeat = _repeat_record(when, now, settings)
    method = _method(method)
    elsewhere = (place is not None and place != method.default_place) or bool(waiting)
    loop = _loops.new_loop(
        title,
        remind_at=None if elsewhere else when,
        due=due,
        reveal=reveal,
        source=source,
        by=by,
        now=now,
        method=method,
    )
    if elsewhere:
        # Filed somewhere other than the default place: the method's rules apply
        # (Waiting For needs someone to wait on; reference takes no reminder).
        from openloops.method import organise as _organise

        loop = _organise(
            loop,
            place or method.default_place,
            now,
            method=method,
            by=by,
            accepted=True,
            remind_at=when,
            waiting=waiting,
        )
    if found:
        loop = replace(loop, links=tuple(found))
    if repeat is not None:
        loop = replace(loop, repeat=repeat, done_when=done_when)
    if idempotency_key is not None:
        loop = replace(
            loop,
            extra={
                **loop.extra,
                "idempotency_key": idempotency_key,
                "idempotency_request": request,
            },
        )
    loop = _settle(loop, store=store, deliver=deliver, settings=settings, now=now)
    return {
        **_summary(loop),
        "echo": _echo(loop, settings, now),
        **({"links_missing": missing} if missing else {}),
    }


def link_loop(
    ref: str,
    links: Iterable[str | Mapping[str, Any]] = (),
    *,
    by: str = "owner",
    lookup: _links.Lookup | None = None,
    store: MutableMapping[str, Loop] | None = None,
    deliver: Any = None,
    settings: RemindSettings | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Give an open loop the addresses it lacks (``links``, and those its title mentions)
    and bring the reminders already out up to date **without a new alert**.

    The loop's state, times and log of pushes stay as they are. A delivery with ``amend``
    changes the words of the copies it can change quietly; ``copies`` says what each
    channel did (empty when there is none, or the delivery has no ``amend``).
    """
    store, deliver, settings = _resolve(store, deliver, settings)
    now = _loops.to_utc(now or datetime.now(timezone.utc))
    loop = find(store, ref)
    if not loop.open:
        raise ValueError(f"{loop.id} is already {loop.state}")
    links = list(links or ())
    found, missing = _links.gather(loop.title, links, lookup=lookup)
    # What is given now is said first; with nothing given, what the loop had keeps its place.
    with _lock(store):  # held only now: the lookup took a while, so read it again
        loop = store[loop.id]
        order = (found, loop.links) if links else (loop.links, found)
        known = tuple(_links.merged(*order))
        if known != loop.links:
            loop = _loops.mark(loop, now, "linked", by=by, links=known)
            store[loop.id] = loop
        copies = _amended(loop, deliver, settings)
    return {
        **_summary(loop),
        "copies": copies,
        **({"links_missing": missing} if missing else {}),
    }


def _amended(loop: Loop, deliver: Any, settings: RemindSettings) -> list[dict]:
    """The loop's words of now on the copies already out: ``[{channel, amended, why}]``."""
    told = _as_pushed(loop)
    title, text = _push_text(told, settings, deliver=deliver)
    copies: list[dict[str, Any]] = []
    if loop.open and _takes_links(getattr(deliver, "amend", None)):
        try:
            public = public_push(loop, settings)
            copies = list(
                _send(deliver, "amend", told, public, settings, title=title, text=text)
                or ()
            )
        except Exception as exc:  # the loop has its links; the copy keeps its old words
            copies = [
                {
                    "channel": "?",
                    "amended": False,
                    "why": f"{type(exc).__name__}: {exc}",
                }
            ]
    return copies


def relink(
    *,
    lookup: _links.Lookup | None = None,
    store: MutableMapping[str, Loop] | None = None,
    deliver: Any = None,
    settings: RemindSettings | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """:func:`link_loop` for every open loop; one that fails carries ``error`` and the rest
    still go. Running it again changes nothing that is already right."""
    store, deliver, settings = _resolve(store, deliver, settings)
    rows = []
    for loop in _load(store)[0]:
        if not loop.open:
            continue
        try:
            rows.append(
                link_loop(loop.id, by="relink", lookup=lookup, store=store,
                          deliver=deliver, settings=settings, now=now)
            )  # fmt: skip
        except Exception as exc:
            rows.append({**_summary(loop), "error": f"{type(exc).__name__}: {exc}"})
        time.sleep(4 * _LOCK_POLL)  # let whoever waits for the loops have their turn
    return rows


def _by_key(store: MutableMapping[str, Loop], key: str) -> Loop | None:
    """The loop a request with idempotency *key* already made, if any."""
    return next(
        (loop for loop in _load(store)[0] if loop.extra.get("idempotency_key") == key),
        None,
    )


def _request_of(title: str, **given: Any) -> dict[str, Any]:
    """What a retry must repeat to be the same request: the arguments as given, as JSON.

    >>> _request_of("t", at=None, place="someday") == _request_of("t", place="someday", at=None)
    True
    """
    return json.loads(
        json.dumps({"title": title, **given}, default=str, sort_keys=True)
    )


def _next_morning(now: datetime, settings: RemindSettings) -> datetime:
    hour, minute = (int(x) for x in settings.morning.split(":"))
    today = local(now, settings.zone)
    at = attach(
        datetime(today.year, today.month, today.day, hour, minute), settings.zone
    )
    return _loops.to_utc(at if _loops.to_utc(at) > now else at + timedelta(days=1))


def _repeat_record(when: datetime, now: datetime, settings: RemindSettings) -> dict:
    """The ``repeat`` record: it keeps the time of day of its first push."""
    first = local(_loops.to_utc(when), settings.zone)
    return {
        **DFLT_REPEAT,
        "at": f"{first:%H:%M}",
        "started": _loops.iso(now),
        "asked": 0,
    }


@_serialised
def until_done(
    ref: str,
    *,
    issue: str | None = None,
    by: str = "owner",
    only_source: str | None = None,
    is_closed: Any = None,
    store: MutableMapping[str, Loop] | None = None,
    deliver: Any = None,
    settings: RemindSettings | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Make an open loop come back until it is done (or ``issue`` closes), keeping its time.

    Its next push stays where it is; each push re-arms it on :data:`DFLT_REPEAT` at the
    same time of day. ``ol done`` (or a cancel) drops it.
    """
    store, deliver, settings = _resolve(store, deliver, settings)
    now = _loops.to_utc(now or datetime.now(timezone.utc))
    before = find(store, ref, only_source=only_source)
    if not before.open:
        raise ValueError(f"{before.id} is already {before.state}")
    done_when = dict(before.done_when or {})
    if issue:
        from openloops.runbook import normal_ref

        issue = normal_ref(issue)
        if (is_closed or issue_closed)(issue):
            raise ValueError(f"{issue} is already closed: close the loop instead")
        done_when["issue"] = issue
    when = (
        _loops.to_utc(before.remind_at)
        if before.remind_at and _loops.to_utc(before.remind_at) > now
        else _next_morning(now, settings)
    )
    changes: dict[str, Any] = {
        "repeat": {**_repeat_record(when, now, settings), **(before.repeat or {})}
        if before.repeat
        else _repeat_record(when, now, settings),
        "done_when": done_when or None,
        "remind_at": _loops.iso(when),
    }
    if before.state != "submitted":
        changes["state"] = "submitted"
    loop = _loops.mark(
        before,
        now,
        "until-done",
        by=by,
        detail={"when": changes["remind_at"]}
        if changes["remind_at"] != before.remind_at
        else None,
        note=f"comes back until {issue or 'done'} or dropped",
        **changes,
    )
    loop = _settle(loop, store=store, deliver=deliver, settings=settings, now=now)
    return {**_summary(loop), "echo": _echo(loop, settings, now)}


def show_loop(ref: str, *, store: Mapping[str, Loop] | None = None) -> dict[str, Any]:
    """One loop, by id, a unique prefix or its last part (the short id a hidden push
    shows): its summary and its log."""
    store = loops_store() if store is None else store
    loop = find(store, ref)
    return {**_summary(loop), "log": [dict(e) for e in loop.log]}


def list_loops(
    *,
    state: str = "open",
    sort: str = "soonest",
    store: Mapping[str, Loop] | None = None,
) -> list[dict[str, Any]]:
    """Loops as summaries, soonest first. ``state``: ``open``, ``closed``, ``all`` or one A2A state.

    ``sort="returns"`` lists first the loops whose want came back most often (#361)."""
    if sort not in SORTS:
        raise ValueError(f"unknown sort {sort!r}; expected one of {SORTS}")
    store = loops_store() if store is None else store
    rows = []
    for loop in _load_saying(store):
        if (
            state == "all"
            or (state == "open" and loop.open)
            or (state == "closed" and not loop.open)
            or loop.state == state
        ):
            rows.append(_summary(loop))
    far = "9999"
    rows.sort(key=lambda r: (r["remind_at"] or far, r["id"]))
    if sort == "returns":
        rows.sort(key=lambda r: -r["returns"])  # stable: soonest first within a count
    return rows


#: How :func:`list_loops` can order what it lists (``ol pile`` has oldest and returns).
SORTS = ("soonest", "returns")


@_serialised
def done(
    ref: str,
    *,
    note: str | None = None,
    by: str = "owner",
    only_source: str | None = None,
    store: MutableMapping[str, Loop] | None = None,
    deliver: Any = None,
    settings: RemindSettings | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Close a loop as done and cancel its scheduled push, if any."""
    store, deliver, settings = _resolve(store, deliver, settings)
    now = _loops.to_utc(now or datetime.now(timezone.utc))
    before = find(store, ref, only_source=only_source)
    pending = _pending_push(before, now)
    loop = _loops.complete(before, now, by=by, note=note)
    loop = _settle(loop, store=store, deliver=deliver, settings=settings, now=now)
    return {**_summary(loop), **_warning(pending, settings)}


def reopen(
    ref: str,
    *,
    note: str | None = None,
    by: str = "owner",
    only_source: str | None = None,
    is_closed: Any = None,
    store: MutableMapping[str, Loop] | None = None,
    deliver: Any = None,
    settings: RemindSettings | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Open a closed loop again (:func:`openloops.loops.reopen`): nothing is pushed now.

    A reminder still ahead is armed again. A repeating one whose time has passed takes
    its next one; any other is listed without a time. One that waits on an
    issue stops waiting when that issue is closed already, or the next tick would close
    the loop again. Refused when another open loop already brings that issue back.
    """
    # GitHub is asked before the loops are held, as in :func:`remind`.
    store = loops_store() if store is None else store
    issue = _issue_of(find(store, ref, only_source=only_source))
    over = bool(issue) and _asked_closed(issue, is_closed)
    return _reopen(
        ref,
        over=over,
        note=note,
        by=by,
        only_source=only_source,
        store=store,
        deliver=deliver,
        settings=settings,
        now=now,
    )


@_serialised
def _reopen(
    ref: str, *, over: bool, note, by, only_source, store, deliver, settings, now
) -> dict[str, Any]:
    """:func:`reopen`, once it is known whether the loop's issue is ``over`` (closed)."""
    store, deliver, settings = _resolve(store, deliver, settings)
    now = _loops.to_utc(now or datetime.now(timezone.utc))
    before = find(store, ref, only_source=only_source)
    loop = _loops.reopen(before, now, by=by, note=note)
    issue = _issue_of(before)
    if issue and (twin := next(iter(_task_loops(store, issue)), None)):
        raise ValueError(f"{twin.id} is open and already brings back {issue}")
    if over:
        why = f"{issue} is closed: this loop no longer waits on it"
        loop = _loops.mark(loop, now, "condition-dropped", done_when=None, note=why)
    dropped = next(e for e in reversed(loop.log) if e["event"] == "reopened")
    if loop.repeat is not None and "dropped" in dropped:
        try:
            at = _loops.iso(_next_repeat(loop, now, settings))
            loop = replace(loop, remind_at=at)
        except Exception as exc:  # a record too damaged to repeat is still reopened
            why = f"cannot repeat: {type(exc).__name__}: {exc}"
            loop = _loops.mark(loop, now, "repeat-failed", by="tick", note=why)
    loop = _settle(loop, store=store, deliver=deliver, settings=settings, now=now)
    echo = _echo(loop, settings, now)
    if "dropped" in dropped and not loop.remind_at:
        echo += (
            f"; its time has passed, `ol snooze {_short_id(loop)} WHEN` sets another"
        )
    return {**_summary(loop), "echo": echo}


@_serialised
def snooze(
    ref: str,
    *,
    until: str | datetime | None = None,
    for_: str | timedelta | None = None,
    by: str = "owner",
    only_source: str | None = None,
    max_ahead: timedelta | None = None,
    store: MutableMapping[str, Loop] | None = None,
    deliver: Any = None,
    settings: RemindSettings | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Bring a loop back later (``until`` a time, or ``for_`` a duration); re-arms its push."""
    store, deliver, settings = _resolve(store, deliver, settings)
    now = _loops.to_utc(now or datetime.now(timezone.utc))
    if (until is None) == (for_ is None):
        raise ValueError("give either until (a time) or for (a duration)")
    if for_ is not None:
        when = now + (parse_in(for_) if isinstance(for_, str) else for_)
    else:
        when = _as_time(until, now=now, zone=settings.zone)
    if max_ahead is not None and _loops.to_utc(when) - now > max_ahead:
        raise ValueError(
            f"a snooze from here moves a loop at most {max_ahead.days} days ahead"
        )
    before = find(store, ref, only_source=only_source)
    pending = _pending_push(before, now)
    loop = _loops.snooze(before, when, now, by=by)
    loop = _settle(loop, store=store, deliver=deliver, settings=settings, now=now)
    return {
        **_summary(loop),
        "echo": _echo(loop, settings, now),
        **_warning(pending, settings),
    }


def _task_loops(store: Mapping[str, Loop], issue: str) -> list[Loop]:
    """The open loops that bring back manual task *issue* (case aside, as GitHub reads it)."""
    issue = issue.lower()
    return [
        loop
        for loop in _load(store)[0]
        if loop.open and (_issue_of(loop) or "").lower() == issue
    ]


def follow_issue(
    issue: str,
    until: str | datetime,
    *,
    move: str,
    store: MutableMapping[str, Loop] | None = None,
    deliver: Any = None,
    settings: RemindSettings | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Move the open loops tied to ``issue`` (their ``done_when``) to ``until``, as the
    issue moves in or out of the icebox (ADR-027). ``move="later"`` moves only the loops
    due before ``until`` (iceboxing: none comes back before the issue does);
    ``move="earlier"`` only those due after it (a thaw: none waits past the issue), and a
    task set aside by a snooze comes back to ``ol owed`` with its loop. A loop that fails is
    reported and the rest still move.

    Returns ``{moved: [id], kept: [id], failed: {id: why}, warnings: [text]}``."""
    if move not in ("later", "earlier"):
        raise ValueError(f"move is 'later' or 'earlier', not {move!r}")
    store, deliver, settings = _resolve(store, deliver, settings)
    now = _loops.to_utc(now or datetime.now(timezone.utc))
    when = _loops.to_utc(_as_time(until, now=now, zone=settings.zone))
    out: dict[str, Any] = {"moved": [], "kept": [], "failed": {}, "warnings": []}
    for loop in _task_loops(store, issue):
        try:
            at = _loops.to_utc(loop.remind_at) if loop.remind_at else None
            if at is not None and (at >= when if move == "later" else at <= when):
                with _lock(store):
                    if (current := store.get(loop.id)) is not None and current.open:
                        aside = _aside_no_longer_than_its_reminder(current)
                        if aside != current:
                            store[loop.id] = aside
                out["kept"].append(loop.id)
                continue
            row = snooze(loop.id, until=when, by="icebox", store=store, deliver=deliver,
                         settings=settings, now=now)  # fmt: skip
        except Exception as exc:  # one bad loop must not strand the others
            out["failed"][loop.id] = f"{type(exc).__name__}: {exc}"[:200]
            continue
        out["moved"].append(loop.id)
        if row.get("warning"):
            out["warnings"].append(row["warning"])
    return out


@_serialised
def snooze_task(
    issue: str,
    *,
    until: str | datetime | None = None,
    for_: str | timedelta | None = None,
    title: str | None = None,
    by: str = "owner",
    max_ahead: timedelta | None = None,
    is_closed: Any = None,
    store: MutableMapping[str, Loop] | None = None,
    deliver: Any = None,
    settings: RemindSettings | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Snooze a manual task (an issue, ``owner/repo#N``): bring it back at a time, as a loop.

    ADR-015 §2: a snooze on a task is a loop whose source is the issue, so every surface
    sees it and the reminder runner brings it back. The loop repeats after its first push
    until the issue is closed (``ol done <task>`` closes it once its check passes) or
    ``ol done <loop id>`` drops it (:func:`remind` with ``issue``). A task that already
    has an open loop is snoozed there: one loop per task, never a second. Nothing is
    written to the issue. ``title`` is the loop's title (default: the reference); a push
    shows it only for a revealed loop. ``max_ahead`` refuses a time further ahead.
    """
    from openloops.runbook import normal_ref

    store, deliver, settings = _resolve(store, deliver, settings)
    now = _loops.to_utc(now or datetime.now(timezone.utc))
    issue = normal_ref(issue)
    if (is_closed or issue_closed)(issue):
        raise ValueError(f"{issue} is already closed: nothing to snooze")
    if (until is None) == (for_ is None):
        raise ValueError("give either until (a time) or for (a duration)")
    when = (
        now + (parse_in(for_) if isinstance(for_, str) else for_)
        if for_ is not None
        else _as_time(until, now=now, zone=settings.zone)
    )
    if max_ahead is not None and _loops.to_utc(when) - now > max_ahead:
        raise ValueError(
            f"a snooze from here moves a task at most {max_ahead.days} days ahead"
        )
    kit = dict(store=store, deliver=deliver, settings=settings, now=now)
    if existing := _task_loops(store, issue):
        made = snooze(existing[0].id, until=when, by=by, **kit)
    else:
        made = remind(
            title or f"Manual task {issue}",
            at=when,
            source={"ref": issue, "kind": "issue"},
            by=by,
            issue=issue,
            is_closed=lambda _ref: False,  # just asked
            **kit,
        )
    # The snooze itself, apart from the loop's next push (a repeating loop's `remind_at`
    # moves on after each push): `ol owed` sets the task aside only until this time.
    loop = store[made["id"]]
    store[loop.id] = replace(
        loop, extra={**loop.extra, "snoozed_until": _loops.iso(_loops.to_utc(when))}
    )
    return {**made, "task": issue, "snoozed_until": _loops.iso(_loops.to_utc(when))}


def snoozed_tasks(
    *,
    store: Mapping[str, Loop] | None = None,
    now: datetime | None = None,
) -> dict[str, str]:
    """``{owner/repo#N (lower case): until}`` for each manual task snoozed into the future.

    Only a snooze counts (``extra.snoozed_until``, written by :func:`snooze_task`), never
    a reminder's next push: a plain ``ol remind --issue`` does not hide its task, and a
    snoozed task comes back to ``ol owed`` at its time even while its loop keeps
    repeating. Read-only; an unreadable store, or a loop it cannot read, is skipped.
    """
    store = loops_store() if store is None else store
    now = _loops.to_utc(now or datetime.now(timezone.utc))
    try:
        loops = _load(store)[0]
    except OSError:
        return {}
    out: dict[str, str] = {}
    for loop in loops:
        try:
            issue, until = _issue_of(loop), loop.extra.get("snoozed_until")
            if not (issue and loop.open and until) or _loops.to_utc(until) <= now:
                continue
        except (TypeError, ValueError, AttributeError):
            continue
        key = issue.lower()
        out[key] = max(out.get(key, until), until)
    return out


@_serialised
def unsnooze_task(
    issue: str,
    *,
    by: str = "owner",
    store: MutableMapping[str, Loop] | None = None,
    deliver: Any = None,
    settings: RemindSettings | None = None,
    now: datetime | None = None,
) -> list[str]:
    """Take a manual task's snooze back: close the loops that bring it back. Returns their ids.

    The task is chosen by its reference, never by a loop id a caller hands in (the board
    receiver's undo reads its target from ``tasks.json``).
    """
    from openloops.runbook import normal_ref

    store, deliver, settings = _resolve(store, deliver, settings)
    issue = normal_ref(issue)
    return [
        done(
            loop.id, note="snooze taken back", by=by,
            store=store, deliver=deliver, settings=settings, now=now,
        )["id"]
        for loop in _task_loops(store, issue)
    ]  # fmt: skip


def task_closed(
    issue: str,
    *,
    by: str = "owner",
    store: MutableMapping[str, Loop] | None = None,
    deliver: Any = None,
    settings: RemindSettings | None = None,
    now: datetime | None = None,
) -> list[str]:
    """Close the loops that brought back manual task *issue*, now that it is closed.

    The tick would close them within the hour (``done_when``); this does it at once, so
    no push for a finished task is still to come. Returns the closed loops' ids.
    """
    from openloops.runbook import normal_ref

    store, deliver, settings = _resolve(store, deliver, settings)
    issue = normal_ref(issue)
    return [
        done(
            loop.id, note=f"{issue} is closed", by=by,
            store=store, deliver=deliver, settings=settings, now=now,
        )["id"]
        for loop in _task_loops(store, issue)
    ]  # fmt: skip


def _close_finished(loops, *, store, deliver, settings, now, is_closed, counts, failed):
    """Close each open loop whose ``done_when`` issue is closed. GitHub is asked at most
    every :data:`DFLT_ISSUE_CHECK` per loop, and always just before a push is due."""
    due = {
        a["id"]
        for a in _loops.evaluate(
            loops, now, horizon=settings.horizon, rearm=settings.rearm
        )
    }
    kept = []
    for loop in loops:
        issue = _issue_of(loop) if loop.open else None
        checked = (loop.done_when or {}).get("checked")
        stale = not checked or now - _loops.to_utc(checked) >= DFLT_ISSUE_CHECK
        if not issue or not (stale or loop.id in due):
            kept.append(loop)
            continue
        closed = is_closed(issue)
        with _lock(store):
            try:  # GitHub took a while: act on the loop as it is now
                loop = store[loop.id]
            except UNREADABLE:
                continue
            if not loop.open or _issue_of(loop) != issue:
                pass
            elif closed:
                try:
                    done_ = _loops.complete(
                        loop, now, by="tick", note=f"{issue} is closed"
                    )
                    loop = _settle(
                        done_, store=store, deliver=deliver, settings=settings, now=now
                    )
                    counts["closed"] = counts.get("closed", 0) + 1
                except Exception as exc:  # still open: the next tick tries again
                    loop = _failed(loop, now, f"close: {type(exc).__name__}: {exc}")
                    store[loop.id] = loop
                    failed.append(loop.id)
            elif closed is False:
                loop = replace(
                    loop, done_when={**loop.done_when, "checked": _loops.iso(now)}
                )
                store[loop.id] = loop
        kept.append(loop)
    return kept


#: What a reply may ask, and the loop operation that carries it out.
REPLY_TYPES = ("done", "snooze", "cancel", "dismissed")


def _replied(loop: Loop, key: str) -> bool:
    return any(entry.get("reply") == key for entry in loop.log)


def _snooze_until(
    value: str | None, now: datetime, settings: RemindSettings
) -> datetime:
    """A reply's snooze: ``tomorrow`` is the next morning, a duration is from now; else 1h."""
    if value == "tomorrow":
        return _next_morning(now, settings)
    try:
        return now + parse_in(value or "1h")
    except ValueError:
        return now + timedelta(hours=1)


def _answer(loop: Loop, reply: Mapping[str, Any], now: datetime, settings) -> Loop:
    """The loop after one reply, its log entry carrying the reply's key."""
    kind, by = reply.get("type"), "reply"
    if kind == "done":
        loop = _loops.complete(loop, now, by=by, note="Done on a push")
    elif kind == "cancel":
        loop = _loops.cancel(loop, now, by=by, note="Dropped on a push")
    elif kind == "snooze":
        loop = _loops.snooze(
            loop, _snooze_until(reply.get("value"), now, settings), now, by=by
        )
    else:  # dismissed: the copy went away without a verdict; the loop stays as it is
        loop = _loops.mark(loop, now, "dismissed", by=by)
    return replace(loop, log=(*loop.log[:-1], {**loop.log[-1], "reply": reply["key"]}))


def apply_replies(
    deliver: Any,
    *,
    store: MutableMapping[str, Loop],
    settings: RemindSettings,
    now: datetime,
) -> dict[str, Any]:
    """Apply what the person tapped on a push (``deliver.replies()``), then ``ack`` it.

    Each reply is a mapping ``{key, type, loop, value}``: ``type`` one of
    :data:`REPLY_TYPES`, ``loop`` the loop id, ``value`` a snooze length (``1h``,
    ``tomorrow``). A reply whose key a loop's log already holds is acknowledged without
    acting again, so a crash between applying and acknowledging repeats nothing. A reply
    that cannot be applied is not acknowledged and comes back next time; one for a loop
    that is gone, already closed or of an unknown type is acknowledged and counted.
    """
    counts: dict[str, int] = {}
    errors: list[str] = []
    try:
        replies = list(deliver.replies())
    except Exception as exc:  # one channel down must not stop the tick
        return {"counts": counts, "errors": [f"replies: {type(exc).__name__}: {exc}"]}
    handled: list[str] = []
    for reply in replies:
        key, kind = reply.get("key"), reply.get("type")
        if not key:
            continue
        with _lock(store):
            try:
                loop = store[str(reply.get("loop"))]
            except (KeyError, ValueError, TypeError):
                loop = None
            except (OSError, RecursionError) as exc:  # not acknowledged: comes back
                errors.append(f"{reply.get('loop')}: {type(exc).__name__}")
                continue
            if loop is None or kind not in REPLY_TYPES:
                outcome = "unknown"
            elif _replied(loop, key):
                outcome = "repeated"
            elif not loop.open and kind != "dismissed":
                outcome = "already-closed"
            else:
                try:
                    loop = _answer(loop, reply, now, settings)
                    _settle(
                        loop, store=store, deliver=deliver, settings=settings, now=now
                    )
                    outcome = kind
                except Exception as exc:
                    errors.append(f"{loop.id}: {kind}: {type(exc).__name__}: {exc}")
                    continue
        counts[outcome] = counts.get(outcome, 0) + 1
        handled.append(key)
    if handled:
        try:
            deliver.ack(handled)
        except Exception as exc:
            errors.append(f"ack: {type(exc).__name__}: {exc}")
    return {"counts": counts, "errors": errors}


def tick(
    *,
    is_closed: Any = None,
    store: MutableMapping[str, Loop] | None = None,
    deliver: Any = None,
    settings: RemindSettings | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Apply replies, arm what came within the horizon, record what fired, deliver late
    what was missed.

    Replies first (:func:`apply_replies`, when ``deliver`` has ``replies``), so a loop
    marked Done on the phone is not pushed again this tick. Model-free and idempotent: run it as often as you like (the launchd job runs it
    hourly). Returns counts per action and the loops whose channel call failed.
    """
    store, deliver, settings = _resolve(store, deliver, settings)
    now = _loops.to_utc(now or datetime.now(timezone.utc))
    replies = (
        apply_replies(deliver, store=store, settings=settings, now=now)
        if callable(getattr(deliver, "replies", None))
        else None
    )
    loops, skipped = _load(store)
    counts: dict[str, int] = {}
    failed: list[str] = []
    loops = _close_finished(
        loops,
        store=store,
        deliver=deliver,
        settings=settings,
        now=now,
        is_closed=is_closed or issue_closed,
        counts=counts,
        failed=failed,
    )
    finished = set(failed)  # their issue is closed: nothing to push meanwhile
    by_id = {loop.id: loop for loop in loops}
    for action in _loops.evaluate(
        [loop for loop in loops if loop.id not in finished],
        now,
        horizon=settings.horizon,
        rearm=settings.rearm,
    ):
        seen = by_id[action["id"]]
        with _lock(store):
            try:
                current = store[seen.id]
            except UNREADABLE:
                continue
            if current != seen:
                # Changed since this tick read it (an `ol done` meanwhile): judge it afresh.
                redo = _loops.evaluate(
                    [current], now, horizon=settings.horizon, rearm=None
                )  # changed meanwhile: judged again, and brought back by a later tick
                if not redo:
                    continue
                action = redo[0]
            try:
                loop = _apply(
                    _aside_no_longer_than_its_reminder(current),
                    action,
                    deliver=deliver,
                    settings=settings,
                    now=now,
                )
            except Exception as exc:  # one loop's trouble never stops the others
                loop = _failed(
                    current, now, f"{action['action']}: {type(exc).__name__}: {exc}"
                )
            store[loop.id] = loop
        if loop.log[-1].get("event") == "delivery-failed":
            failed.append(loop.id)
        else:
            counts[action["action"]] = counts.get(action["action"], 0) + 1
    return {
        "at": _loops.iso(now),
        "loops": len(loops),
        "open": sum(1 for loop in loops if loop.open),
        "actions": counts,
        "failed": failed,
        "skipped": skipped,
        **({"replies": replies} if replies is not None else {}),
        **({"channel": problems} if (problems := _channel_problems(deliver)) else {}),
    }


def _channel_problems(deliver: Any) -> list[str]:
    """What the channel newly found wrong with itself this tick (``deliver.problems()``,
    when it has one), e.g. an app the OS refuses, which the channel then leaves alone for a
    while: said once, never on every tick. A channel without the method says nothing."""
    problems = getattr(deliver, "problems", None)
    if not callable(problems):
        return []
    try:
        return [str(p) for p in problems() or ()]
    except Exception as exc:  # the report never fails the tick
        return [f"the channel could not say ({type(exc).__name__}: {exc})"]


# --------------------------------------------------------------------------------
# The organising method's operations over the store (openloops.method; ADR-017). The
# method is pure; these compose it with the store, the clock and, for organise, the
# channel (a move can change when a loop comes back).
# --------------------------------------------------------------------------------


def _method(method: Any):
    if method is None:
        from openloops.method import default_method

        return default_method()
    return method


@_serialised
def organise(
    ref: str,
    place: str,
    *,
    by: str = "owner",
    accepted: bool = False,
    only_source: str | None = None,
    method: Any = None,
    store: MutableMapping[str, Loop] | None = None,
    deliver: Any = None,
    settings: RemindSettings | None = None,
    now: datetime | None = None,
    **fields: Any,
) -> dict[str, Any]:
    """Move loop ``ref`` to ``place`` under ``method`` (default GTD), setting ``fields``.

    ``fields`` are the method's (GTD: project, area, contexts, energy, minutes,
    waiting, remind_at, due); a ``remind_at`` or ``due`` may be a duration or a time, as
    for :func:`remind`. ``accepted=True`` (only on the owner's own yes) turns an agent's
    proposal into a commitment. The loop is then settled: a new time is armed, a cleared
    one disarmed.
    """
    from openloops.method import organise as _organise

    store, deliver, settings = _resolve(store, deliver, settings)
    now = _loops.to_utc(now or datetime.now(timezone.utc))
    for key in ("remind_at", "due"):
        if fields.get(key) is not None:
            fields[key] = _as_time(fields[key], now=now, zone=settings.zone)
            if key == "remind_at" and _loops.to_utc(fields[key]) <= now:
                raise ValueError("a new time must be in the future")
    loops, _ = _load(store)
    before = find(store, ref, only_source=only_source)
    pending = _pending_push(before, now)
    loop = _organise(
        before,
        place,
        now,
        method=_method(method),
        by=by,
        accepted=accepted,
        others=[other for other in loops if other.id != before.id],
        **fields,
    )
    loop = _settle(loop, store=store, deliver=deliver, settings=settings, now=now)
    moved = pending if loop.remind_at != before.remind_at else None
    return {
        **_summary(loop),
        "echo": _echo(loop, settings, now),
        **_warning(moved, settings),
    }


def capture(
    title: str,
    *,
    by: str,
    source: Mapping[str, Any] | None = None,
    method: Any = None,
    store: MutableMapping[str, Loop] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """An agent's capture, kept on the method's inbox as a proposal: never pushed."""
    from openloops.method import capture as _capture

    store = loops_store() if store is None else store
    now = _loops.to_utc(now or datetime.now(timezone.utc))
    loop = _capture(title, by=by, source=source, method=_method(method), now=now)
    store[loop.id] = loop
    return _summary(loop)


@_serialised
def cancel(
    ref: str,
    *,
    note: str | None = None,
    by: str = "owner",
    only_source: str | None = None,
    store: MutableMapping[str, Loop] | None = None,
    deliver: Any = None,
    settings: RemindSettings | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Withdraw a loop (GTD's trash: not done, just no longer wanted); cancels its push."""
    store, deliver, settings = _resolve(store, deliver, settings)
    now = _loops.to_utc(now or datetime.now(timezone.utc))
    before = find(store, ref, only_source=only_source)
    pending = _pending_push(before, now)
    loop = _loops.cancel(before, now, by=by, note=note)
    loop = _settle(loop, store=store, deliver=deliver, settings=settings, now=now)
    return {**_summary(loop), **_warning(pending, settings)}


def review(
    *,
    method: Any = None,
    store: Mapping[str, Loop] | None = None,
    now: datetime | None = None,
    outside: Iterable[Loop] = (),
) -> dict[str, Any]:
    """The method's review packet over every stored loop: the exceptions to decide on.
    ``outside``: loops kept elsewhere, reviewed with them (:mod:`openloops.outside`)."""
    store = loops_store() if store is None else store
    now = _loops.to_utc(now or datetime.now(timezone.utc))
    loops, skipped = _load(store)
    packet = _method(method).review([*loops, *outside], now)
    return {**packet, "skipped": skipped} if skipped else packet


def engage(
    *,
    limit: int | None = None,
    method: Any = None,
    store: Mapping[str, Loop] | None = None,
    now: datetime | None = None,
    **criteria: Any,
) -> list[dict[str, Any]]:
    """What to do now, best first, under ``method``; ``criteria`` are the method's filters.

    A criterion the method does not list (GTD: context, minutes, energy) is refused, and
    an empty one ignored.
    """
    method = _method(method)
    unknown = sorted(set(criteria) - set(method.criteria))
    if unknown:
        raise ValueError(
            f"{method.name} chooses by {', '.join(method.criteria)}; not {', '.join(unknown)}"
        )
    store = loops_store() if store is None else store
    now = _loops.to_utc(now or datetime.now(timezone.utc))
    given = {k: v for k, v in criteria.items() if v is not None}
    return method.engage(_load_saying(store), now, limit=limit, **given)
