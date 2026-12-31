"""Loops: the one record of a commitment, and the pure function that says what is due.

A **loop** is an open loop in David Allen's sense: one of the owner's commitments, held
somewhere other than their head. It is one record whatever place it sits on, so every
list a method keeps (GTD's In, Next, Waiting For, Someday, the tickler) is a view over
loops rather than a separate store.

Two vocabularies, kept apart on purpose (ADR-013):

- ``state`` is the **lifecycle**, in A2A's seven names, the same ones equerry's desk
  ``Item`` uses, so a loop is a desk item without translation. A reminder that is
  scheduled is ``submitted`` with a ``remind_at``; once it fires it is
  ``input-required``; done is ``completed``; dismissed is ``rejected``; withdrawn is
  ``canceled``.
- ``list`` is the **place** the organising method put it in. The record does not know
  the method (ADR-017): the vocabulary and the rules for moving between places belong
  to :mod:`openloops.method`, whose default is Getting Things Done
  (:class:`openloops.gtd.GTD`: ``in``, ``next``, ``waiting``, ``someday``,
  ``reference``; "scheduled", the tickler, is a loop on ``next`` with a future
  ``remind_at``).

Three times, never conflated: ``remind_at`` (when it comes back to you: the tickler,
GTD's defer date), ``due`` (a deadline, a promise to someone) and ``created``. All are
stored as UTC ISO strings.

Nothing here reads a clock, a file or the network: :func:`evaluate` takes ``now`` and
returns the actions a runner should take (:mod:`openloops.remind` is that runner).

>>> now = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)
>>> loop = new_loop("Send the signed draft", remind_at=now + timedelta(hours=3), now=now, id="loop-a")
>>> loop.state, loop.list
('submitted', 'next')
>>> [a["action"] for a in evaluate([loop], now)]
['arm']
"""

from __future__ import annotations

import secrets
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any

__all__ = [
    "STATES",
    "TERMINAL",
    "LISTS",
    "DFLT_HORIZON",
    "MAX_HORIZON",
    "MIN_SCHEDULE_LEAD",
    "Loop",
    "new_loop",
    "evaluate",
    "complete",
    "reopen",
    "snooze",
    "cancel",
    "mark",
    "to_utc",
    "iso",
    "repeat_gap_days",
    "Rearm",
    "DFLT_REARM",
    "OWNER_EVENTS",
    "fired_at",
    "rearms",
    "rearm_left",
]

#: The lifecycle, in A2A's names (the same as equerry's desk Item).
STATES = (
    "submitted",
    "working",
    "input-required",
    "completed",
    "failed",
    "canceled",
    "rejected",
)
#: Closed: only :func:`reopen` leaves these.
TERMINAL = frozenset({"completed", "failed", "canceled", "rejected"})
#: How far ahead a reminder is handed to the delivery channel's own scheduler. ntfy
#: holds a scheduled message for at most three days; an hour's margin absorbs a clock
#: that runs ahead of the server's.
MAX_HORIZON = timedelta(hours=71)
DFLT_HORIZON = MAX_HORIZON
#: How long after a loop was closed a copy its log tells of is still taken back from the
#: channel (one it is still ``armed`` for: until the channel has taken it back).
COPY_KEPT = timedelta(days=30)
#: Below this lead a scheduled delivery is refused by ntfy (10 s), so it is sent now.
MIN_SCHEDULE_LEAD = timedelta(seconds=15)


def to_utc(when: datetime | str) -> datetime:
    """A timezone-aware UTC datetime; a naive one is read as the machine's local time.

    >>> to_utc("2026-11-19T12:00:00Z").isoformat()
    '2026-11-19T12:00:00+00:00'
    """
    if isinstance(when, str):
        when = datetime.fromisoformat(when.replace("Z", "+00:00"))
    if when.tzinfo is None:
        when = when.astimezone()
    return when.astimezone(timezone.utc)


def iso(when: datetime | None) -> str | None:
    """UTC ISO with a ``Z``, to the second.

    >>> iso(datetime(2026, 11, 19, 12, 0, 30, 999, tzinfo=timezone.utc))
    '2026-11-19T12:00:30Z'
    """
    if when is None:
        return None
    return to_utc(when).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class Loop:
    """One commitment. Most fields are optional; GTD-complete, so the default method has
    every field it needs, and a method that needs fewer ignores the rest.

    ``source`` is where it came from (``{kind, ref, quote, said_by}``): every loop an
    agent makes is traceable. ``proposed_by`` is set when an agent proposed it and the
    person has not accepted it; a proposal never pushes. ``reveal`` says whether a push
    may carry the title (pushes cross a public relay by default). ``armed`` records the
    delivery the channel holds (``{sequence_id, at}``), so it can be replaced or
    cancelled. ``log`` is append-only.

    ``repeat`` makes a reminder come back until it is closed ("remind me until I do it
    or say drop"): ``{at, every_days, after_days, then_every_days, started, asked}``,
    each push counted in ``asked`` (see :func:`repeat_gap_days`). ``done_when`` closes it
    on a fact: ``{issue: "owner/repo#N"}`` is done when that issue is closed. ``links`` are
    the addresses of what it is about, ``{url, label?}`` each (:mod:`openloops.links`).
    """

    id: str
    title: str
    created: str
    state: str = "submitted"
    list: str = field(default_factory=lambda: _default_place())
    remind_at: str | None = None
    due: str | None = None
    reveal: bool = False
    source: Mapping[str, Any] | None = None
    proposed_by: str | None = None
    project: str | None = None
    area: str | None = None
    contexts: tuple[str, ...] = ()
    energy: str | None = None
    minutes: int | None = None
    waiting: Mapping[str, Any] | None = None
    available_when: Mapping[str, Any] | None = None
    done_when: Mapping[str, Any] | None = None
    snoozes: int = 0
    carried: int = 0
    armed: Mapping[str, Any] | None = None
    repeat: Mapping[str, Any] | None = None
    links: tuple[Mapping[str, Any], ...] = ()
    log: tuple[Mapping[str, Any], ...] = field(default_factory=tuple)
    #: Keys a newer writer added that this version does not know: kept and written back.
    extra: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Refuse an unknown state, a missing place or a missing title; store ``contexts`` and ``log`` as tuples."""
        if self.state not in STATES:
            raise ValueError(f"unknown state {self.state!r}; expected one of {STATES}")
        if not isinstance(self.list, str) or not self.list.strip():
            raise ValueError("a loop needs a place (its method's list)")
        if not self.title.strip():
            raise ValueError("a loop needs a title")
        object.__setattr__(self, "contexts", tuple(self.contexts))
        object.__setattr__(self, "links", tuple(self.links or ()))
        object.__setattr__(self, "log", tuple(self.log))

    @property
    def open(self) -> bool:
        """Whether the loop is still open (its state is not a terminal one)."""
        return self.state not in TERMINAL

    def to_dict(self) -> dict[str, Any]:
        """The loop as a JSON-ready dict; keys a newer writer added are kept."""
        d = asdict(self)
        extra = d.pop("extra") or {}
        d["contexts"] = list(self.contexts)
        d["links"] = [dict(x) for x in self.links]
        d["log"] = [dict(e) for e in self.log]
        return {**{k: v for k, v in extra.items() if k not in d}, **d}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Loop:
        """Read a stored loop; keys this version does not know are kept in ``extra``.
        ``ValueError`` when it is not one, or a value that decides when it comes back is
        of another kind: whoever reads many loops can then leave this one out."""
        if not isinstance(data, Mapping):
            raise ValueError(f"not a loop: {type(data).__name__}")
        _check_kinds(data)
        known = {f.name for f in fields(cls)} - {"extra"}
        return cls(
            **{k: v for k, v in data.items() if k in known and v is not None},
            extra={k: v for k, v in data.items() if k not in known and k != "extra"},
        )


#: The kind of the stored values that code here takes for granted (a null one is absent).
_KINDS: dict[str, tuple[type, ...]] = {
    **dict.fromkeys(("id", "title", "created", "state", "list"), (str,)),
    **dict.fromkeys(("remind_at", "due", "project"), (str,)),
    **dict.fromkeys(("source", "waiting", "available_when", "done_when"), (Mapping,)),
    **dict.fromkeys(("armed", "repeat"), (Mapping,)),
    **dict.fromkeys(("contexts", "links", "log"), (list, tuple)),
    **dict.fromkeys(("snoozes", "carried"), (int, float)),
}
_REQUIRED = ("id", "title", "created")
_MARGIN = timedelta(days=366)


def _check_kinds(data: Mapping[str, Any]) -> None:
    for name in _REQUIRED:
        if data.get(name) is None:
            raise ValueError(f"no {name}")
    for name, kinds in _KINDS.items():
        value = data.get(name)
        if value is not None and not isinstance(value, kinds):
            raise ValueError(f"{name} is a {type(value).__name__}")
    for name in ("links", "log"):
        if not all(isinstance(entry, Mapping) for entry in data.get(name) or ()):
            raise ValueError(f"{name} holds something else than records")
    if not all(isinstance(name, str) for name in data.get("contexts") or ()):
        raise ValueError("contexts holds something else than names")
    log = data.get("log") or ()
    if not all(isinstance(entry.get("event"), (str, type(None))) for entry in log):
        raise ValueError("log holds an event that is not a name")
    armed, done_when = data.get("armed") or {}, data.get("done_when") or {}
    waiting = data.get("waiting") or {}
    whens = [data.get("remind_at"), data.get("due"), armed.get("at")]
    whens += [waiting.get("chase_at"), waiting.get("since")]
    whens += [done_when.get("checked")]
    counted = [e.get("at") for e in log]
    counted += [e.get("for") for e in log if e.get("event") == "rearmed"]
    none, days = timedelta(0), _MARGIN  # days are added to those a log is counted from
    whens = [(when, none) for when in (data["created"], *whens) if when]
    for when, margin in [*whens, *((when, days) for when in counted if when)]:
        try:
            _ = to_utc(when) - margin, to_utc(when) + margin
        except (TypeError, ValueError, AttributeError, OverflowError) as exc:
            raise ValueError(f"not a time: {when!r}") from exc


def _event(now: datetime, event: str, by: str, **extra: Any) -> dict[str, Any]:
    return {"at": iso(now), "event": event, "by": by, **extra}


def new_loop(
    title: str,
    *,
    remind_at: datetime | str | None = None,
    due: datetime | str | None = None,
    reveal: bool = False,
    source: Mapping[str, Any] | None = None,
    by: str = "owner",
    now: datetime | None = None,
    id: str | None = None,
    method: Any = None,
    **extra: Any,
) -> Loop:
    """A new loop, logged as created. ``extra`` takes any other :class:`Loop` field.

    ``method`` (default :func:`openloops.method.default_method`, GTD) says where it
    goes: by default its ``default_place``, where an item the owner asked for directly
    lands (GTD: ``next``). ``list`` in ``extra`` overrides that and must be one of the
    method's places; to move a loop *with* the method's rules, use
    :func:`openloops.method.organise`.

    >>> new_loop("x", now=datetime(2026, 11, 28, tzinfo=timezone.utc), list="nowhere")
    Traceback (most recent call last):
    ...
    ValueError: gtd has no list 'nowhere'; its lists are in, next, waiting, someday, reference
    """
    from openloops.method import check_place, default_method

    method = method or default_method()
    now = to_utc(now or datetime.now(timezone.utc))
    loop_id = id or f"loop-{now:%Y%m%d}-{secrets.token_hex(3)}"
    if extra.get("list") is None:
        extra["list"] = method.default_place
    check_place(method, extra["list"])
    return Loop(
        id=loop_id,
        title=" ".join(title.split()),
        created=iso(now),
        remind_at=iso(to_utc(remind_at)) if remind_at else None,
        due=iso(to_utc(due)) if due else None,
        reveal=reveal,
        source=dict(source) if source else None,
        log=(_event(now, "created", by),),
        **extra,
    )


def _default_place() -> str:
    from openloops.method import default_method

    return default_method().default_place


def __getattr__(name: str) -> Any:
    """``LISTS``, kept for old callers: the default method's places, read from it."""
    if name == "LISTS":
        import warnings

        warnings.warn(
            "openloops.loops.LISTS is deprecated: ask the method "
            "(openloops.method.default_method().places); it goes in openloops 0.3",
            DeprecationWarning,
            stacklevel=2,
        )
        from openloops.method import default_method

        return tuple(default_method().places)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def mark(
    loop: Loop,
    now: datetime,
    event: str,
    *,
    by: str = "tick",
    detail: Mapping[str, Any] | None = None,
    **changes: Any,
) -> Loop:
    """A copy with ``changes`` applied and one log entry appended (``detail`` adds keys to it)."""
    note = changes.pop("note", None)
    clash = sorted(set(detail or {}) & {"at", "event", "by", "note"})
    if clash:
        raise ValueError(f"a log entry's detail cannot set {', '.join(clash)}")
    entry = _event(
        to_utc(now),
        event,
        by,
        **(dict(detail or {})),
        **({"note": note} if note else {}),
    )
    return replace(loop, log=(*loop.log, entry), **changes)


def complete(
    loop: Loop,
    now: datetime,
    *,
    by: str = "owner",
    note: str | None = None,
    detail: Mapping[str, Any] | None = None,
) -> Loop:
    """Done. Refused on a loop already closed, so a second ``done`` is visible, not silent."""
    if not loop.open:
        raise ValueError(f"{loop.id} is already {loop.state}")
    done = dict(state="completed", note=note)
    return mark(loop, now, "completed", by=by, detail=detail, **done)


def cancel(
    loop: Loop, now: datetime, *, by: str = "owner", note: str | None = None
) -> Loop:
    """Withdrawn: it will not fire. A reason belongs in ``note``."""
    if not loop.open:
        raise ValueError(f"{loop.id} is already {loop.state}")
    return mark(loop, now, "canceled", by=by, state="canceled", note=note)


def reopen(
    loop: Loop, now: datetime, *, by: str = "owner", note: str | None = None
) -> Loop:
    """A closed loop, open again, on the list it was on. Refused on a loop that is open.

    A reminder still ahead comes back as it was. A time that has passed (or is too close
    to schedule) is dropped, so that reopening never sets off a push there and then: the
    loop is listed, and :func:`snooze` gives it a new time. What was dropped, and what
    closed it, stay in the log. ``armed`` is left alone: a closed loop that still has it
    is one whose cancel failed, and :func:`evaluate` needs it to cancel that copy.

    >>> now = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)
    >>> done = complete(new_loop("x", now=now, id="l"), now)
    >>> back = reopen(done, now)
    >>> back.state, back.log[-1]["event"], back.log[-1]["was"]
    ('submitted', 'reopened', 'completed')
    """
    if loop.open:
        raise ValueError(f"{loop.id} is already open")
    detail = {"was": loop.state}
    remind_at = loop.remind_at
    if remind_at and to_utc(remind_at) <= to_utc(now) + MIN_SCHEDULE_LEAD:
        detail["dropped"] = remind_at
        remind_at = None
    return mark(
        loop,
        now,
        "reopened",
        by=by,
        detail=detail,
        state="submitted",
        remind_at=remind_at,
        note=note,
    )


def snooze(
    loop: Loop,
    until: datetime | str,
    now: datetime,
    *,
    by: str = "owner",
    late: bool = False,
    detail: Mapping[str, Any] | None = None,
) -> Loop:
    """Bring it back at ``until``: scheduled again, one more snooze counted. ``late``
    allows a time that has passed (asked for in time, applied after it): the loop is then
    due, and :func:`evaluate` delivers it late. ``detail`` adds keys to the log entry."""
    if not loop.open:
        raise ValueError(f"{loop.id} is already {loop.state}")
    until_utc = to_utc(until)
    if until_utc <= to_utc(now) and not late:
        raise ValueError("a snooze must end in the future")
    return mark(
        loop,
        now,
        "snoozed",
        by=by,
        detail=detail,
        state="submitted",
        remind_at=iso(until_utc),
        snoozes=loop.snoozes + 1,
        note=f"until {iso(until_utc)}",
    )


def repeat_gap_days(repeat: Mapping[str, Any], *, since_start: timedelta) -> int:
    """Days until a repeating reminder comes back: ``every_days`` for its first
    ``after_days``, then ``then_every_days`` (it keeps asking, less often).

    >>> r = {"every_days": 1, "after_days": 7, "then_every_days": 3}
    >>> repeat_gap_days(r, since_start=timedelta(days=2)), repeat_gap_days(r, since_start=timedelta(days=8))
    (1, 3)
    """
    every = int(repeat.get("every_days") or 1)
    after = repeat.get("after_days")
    later = repeat.get("then_every_days")
    if after is not None and later and since_start >= timedelta(days=float(after)):
        return max(int(later), 1)
    return max(every, 1)


#: Log events that are someone filing the loop (not the tick): a re-arm count starts
#: again after one of them, and a fired loop they touched is no longer "unanswered".
OWNER_EVENTS = frozenset({"created", "snoozed", "organised", "until-done", "reopened"})


@dataclass(frozen=True)
class Rearm:
    """How a reminder that fired and is still open comes back (#389).

    It comes back at the next ``morning`` (local time in ``zone``; ``None`` is this
    machine's zone) at least ``min_gap`` after it fired, at most ``cap`` times after the
    first push (``0`` turns re-arming off). At most ``daily_budget`` re-armed pushes land
    on one morning across all loops: one that finds its morning full takes the next
    morning with room, as long as that is within ``fresh_for`` of its last push. A loop
    whose last push is older than ``fresh_for``, whose ``cap`` is spent, or that finds
    no morning with room in time is not pushed again: it waits in the weekly review.
    Loops that ``repeat`` have their own cadence and proposals never push, so neither is
    re-armed.
    """

    cap: int = 2
    daily_budget: int = 3
    morning: str = "09:00"
    zone: tzinfo | None = None
    fresh_for: timedelta = timedelta(days=2)
    min_gap: timedelta = timedelta(hours=6)

    def __post_init__(self) -> None:
        """Refuse a negative cap, budget or window and a morning that is not ``H:MM``."""
        if self.cap < 0 or self.daily_budget < 0:
            raise ValueError("a re-arm cap and daily budget are counts: 0 or more")
        if not self.fresh_for >= timedelta(0) or not self.min_gap >= timedelta(0):
            raise ValueError("a re-arm window is a duration: 0 or more")
        _hour_minute(self.morning)

    def morning_after(self, when: datetime) -> datetime:
        """The first ``morning`` at least ``min_gap`` after ``when``, in UTC.

        >>> r = Rearm(zone=timezone.utc)
        >>> r.morning_after(datetime(2026, 12, 1, 15, tzinfo=timezone.utc)).isoformat()
        '2026-12-02T09:00:00+00:00'
        >>> r.morning_after(datetime(2026, 12, 1, 0, 30, tzinfo=timezone.utc)).isoformat()
        '2026-12-01T09:00:00+00:00'
        """
        hour, minute = _hour_minute(self.morning)
        earliest = to_utc(when) + self.min_gap
        day = earliest.astimezone(self.zone).date()
        while True:
            naive = datetime(day.year, day.month, day.day, hour, minute)
            local = naive.replace(tzinfo=self.zone) if self.zone else naive.astimezone()
            if to_utc(local) >= earliest:
                return to_utc(local)
            day += timedelta(days=1)

    def day_of(self, when: datetime | str) -> str:
        """The local date of ``when``, for counting the budget."""
        return to_utc(when).astimezone(self.zone).date().isoformat()


def _hour_minute(text: str) -> tuple[int, int]:
    """``"9:00"`` or ``"09:00"`` as ``(9, 0)``; anything else is refused."""
    try:
        hour, minute = (int(x) for x in str(text).split(":"))
    except ValueError:
        raise ValueError(f"a morning is a time of day as H:MM, not {text!r}") from None
    if not (0 <= hour < 24 and 0 <= minute < 60):
        raise ValueError(f"a morning is a time of day as H:MM, not {text!r}")
    return hour, minute


DFLT_REARM = Rearm()


def _since_owner(loop: Loop) -> tuple[Mapping[str, Any], ...]:
    """The log entries after the last time someone filed the loop."""
    for i in range(len(loop.log) - 1, -1, -1):
        if loop.log[i].get("event") in OWNER_EVENTS:
            return loop.log[i + 1 :]
    return loop.log


def fired_at(loop: Loop) -> datetime | None:
    """When the loop last came back (pushed) since someone last filed it; ``None`` if not.

    >>> now = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)
    >>> loop = mark(new_loop("x", now=now, id="l"), now, "woke", state="input-required")
    >>> fired_at(loop).isoformat()
    '2026-12-01T09:00:00+00:00'
    """
    for entry in reversed(_since_owner(loop)):
        if entry.get("event") == "woke" and entry.get("at"):
            return to_utc(entry["at"])
    return None


def _was_closed(entry: Mapping[str, Any]) -> bool:
    return entry.get("event") in TERMINAL


def _was_moved(entry: Mapping[str, Any]) -> bool:
    """Whether someone gave the loop another time, or none (``when`` is the new one): not
    one filed elsewhere, or set to repeat, with its time as it was."""
    return entry.get("event") in ("snoozed", "reopened") or "when" in entry


def _copy_left(loop: Loop, now: datetime) -> bool:
    """Whether a loop that was closed, or that is open and was moved to another time, may
    still have the copy from before that in the channel, by its log: one was scheduled or
    pushed there and not taken back since. ``armed`` alone cannot say: it is the *next*
    delivery, and a loop that was just pushed or brought back has none yet. ``False`` for an
    open loop whose copy came after it was last moved: that one is the reminder it waits on.

    A send the channel failed may have arrived all the same (it timed out): that copy is
    asked for once, and a copy known to be there until the channel has taken it back.
    ``False`` for a loop closed, or moved, longer than :data:`COPY_KEPT` ago.

    >>> now = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)
    >>> pushed = mark(new_loop("x", now=now, id="l"), now, "woke", state="input-required")
    >>> closed = complete(pushed, now)
    >>> _copy_left(closed, now), _copy_left(mark(closed, now, "disarmed"), now)
    (True, False)
    >>> _copy_left(pushed, now), _copy_left(snooze(pushed, now + timedelta(days=9), now), now)
    (False, True)
    """
    ended = _was_moved if loop.open else _was_closed
    last = max((i for i, entry in enumerate(loop.log) if ended(entry)), default=None)
    if last is None or not (at := loop.log[last].get("at")):
        return False
    if now - to_utc(at) > COPY_KEPT:
        return False
    if loop.open and any(e.get("event") in ("armed", "woke") for e in loop.log[last:]):
        return False
    asked = False
    for entry in reversed(loop.log):
        event, note = entry.get("event"), str(entry.get("note") or "")
        if event == "disarmed":
            return False
        if event in ("armed", "woke"):
            return True
        if event == "delivery-failed":  # its note starts with the action that failed
            if note.startswith("disarm:"):
                asked = True
            elif note.startswith(("arm:", "deliver:")) and not asked:
                return True
    return False


def rearms(loop: Loop) -> int:
    """How many times the tick brought it back since someone last filed it."""
    return sum(1 for e in _since_owner(loop) if e.get("event") == "rearmed")


def rearm_left(
    loop: Loop, now: datetime, policy: Rearm = DFLT_REARM
) -> datetime | None:
    """The first morning a fired, open loop could come back under ``policy`` (never
    before ``now``); ``None`` when it will not (cap spent, too old, a proposal, a
    repeating loop, or not fired). The daily budget is not applied here
    (:func:`evaluate` applies it across loops)."""
    if (
        not loop.open
        or loop.state != "input-required"
        or loop.proposed_by
        or loop.repeat is not None
        or policy.cap <= 0
        or rearms(loop) >= policy.cap
    ):
        return None
    fired = fired_at(loop)
    now = to_utc(now)
    if fired is None or now - fired > policy.fresh_for:
        return None
    first = policy.morning_after(fired)
    if first <= now:  # the tick ran late (a sleeping laptop): the next morning from now
        first = policy.morning_after(now - policy.min_gap)
    return first if first - fired <= policy.fresh_for else None


def _rearm_actions(
    loops: list[Loop], now: datetime, policy: Rearm
) -> list[dict[str, Any]]:
    """``rearm`` actions for fired, open loops, within each morning's budget."""
    used: dict[str, int] = {}
    for loop in loops:
        for entry in loop.log:
            if entry.get("event") == "rearmed" and entry.get("for"):
                day = policy.day_of(entry["for"])
                used[day] = used.get(day, 0) + 1
    candidates = []
    for loop in loops:
        at = rearm_left(loop, now, policy)
        if at is not None:
            due = (
                to_utc(loop.due)
                if loop.due
                else datetime.max.replace(tzinfo=timezone.utc)
            )
            candidates.append((due, fired_at(loop), loop.id, loop, at))
    actions = []
    for _, fired, _, loop, at in sorted(candidates, key=lambda c: c[:3]):
        # A full morning: the next one with room, while still within the window.
        while used.get(policy.day_of(at), 0) >= policy.daily_budget:
            at = policy.morning_after(at)
            if at - fired > policy.fresh_for:
                at = None
                break
        if at is None:
            continue  # no room in time: it waits, and the review lists it
        day = policy.day_of(at)
        used[day] = used.get(day, 0) + 1
        actions.append(
            {"action": "rearm", "id": loop.id, "at": iso(at), "count": rearms(loop) + 1}
        )
    return actions


def evaluate(
    loops: Iterable[Loop],
    now: datetime,
    *,
    horizon: timedelta = DFLT_HORIZON,
    rearm: Rearm | None = DFLT_REARM,
) -> list[dict[str, Any]]:
    """What a runner should do now, as data. Pure: same loops and ``now``, same actions.

    For each open, accepted loop with a ``remind_at``:

    - ``arm``: due within ``horizon`` and not yet handed to the channel at that time.
      The channel delivers it at ``remind_at`` even if this machine is asleep then.
    - ``deliver``: due and never armed (created late, or arming failed, or the machine
      slept past the horizon). Sent now, saying how late.
    - ``woke``: due and armed, so the channel has delivered it; the loop now needs its
      owner (``input-required``).
    - ``disarm``: closed while the channel may hold a copy (scheduled, or pushed and not
      taken back), or moved outside the horizon, or left without a time, while the
      channel may hold the copy for its old time: cancel the channel's copy.
    - ``rearm``: fired and still open, so it comes back at ``at`` (the next morning),
      under the ``rearm`` policy (:class:`Rearm`: a cap per loop, a budget per morning;
      ``None`` turns it off). A loop the policy will not bring back waits in the review.

    Proposals (``proposed_by`` set) never produce a delivery.

    >>> now = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)
    >>> far = new_loop("x", remind_at=now + timedelta(days=5), now=now, id="far")
    >>> late = new_loop("y", remind_at=now - timedelta(minutes=5), now=now, id="late")
    >>> [(a["action"], a["id"]) for a in evaluate([far, late], now)]
    [('deliver', 'late')]
    """
    now = to_utc(now)
    loops = list(loops)
    actions: list[dict[str, Any]] = []
    for loop in loops:
        armed_at = (loop.armed or {}).get("at")
        when = to_utc(loop.remind_at) if loop.remind_at else None
        armed_here = (
            armed_at is not None and when is not None and to_utc(armed_at) == when
        )
        if not loop.open:
            if loop.armed or _copy_left(loop, now):
                actions.append({"action": "disarm", "id": loop.id})
            continue
        # Moved while the channel holds the old copy: scheduled again below, in its place,
        # if still inside the horizon, else cancelled.
        away = when is None or when - now > horizon
        if loop.armed:
            unwanted = away or loop.proposed_by or loop.state != "submitted"
            moved = not armed_here and unwanted
        else:
            moved = away and _copy_left(loop, now)
        if moved:
            actions.append({"action": "disarm", "id": loop.id})
            continue
        if loop.proposed_by or when is None or loop.state != "submitted":
            continue
        if when <= now:
            if armed_here:
                actions.append({"action": "woke", "id": loop.id})
            else:
                late = int((now - when).total_seconds() // 60)
                actions.append(
                    {"action": "deliver", "id": loop.id, "late_minutes": late}
                )
        elif when - now <= horizon and not armed_here:
            actions.append({"action": "arm", "id": loop.id, "at": loop.remind_at})
    # What is due goes out before copies are taken back: a channel may limit its calls.
    actions.sort(key=lambda action: action["action"] == "disarm")
    if rearm is not None:
        actions.extend(_rearm_actions(loops, now, rearm))
    return actions
