"""What the owner taps on a reminder's own page (Done, Snooze), applied without a model.

A reminder on a phone carries the address of its page on the phone board
(``#needs?loop=ID``). Its buttons write one board event each, like every tap on the board
(ADR-008: an immutable document in the store's ``outbox``)::

    {"task_id": "loop:ab12cd", "action": "loop_done", ...}
    {"task_id": "loop:ab12cd", "action": "loop_snooze", "until": "2026-12-24T08:00:00.000Z", ...}
    {"task_id": "loop:ab12cd", "action": "undo", "undoes": "<event id>", ...}

The loops live on the machine that runs the board's receiver job, so
:mod:`openloops.receiver_tick` applies them there itself, on its next tick (minutes),
through the loop record and :mod:`openloops.remind`, and no session
is ever started for one (:func:`split`). An event only ever *selects* one of this
machine's open loops and says one of two things about it: a title, an address or a command
in it is never read. An ``undo`` counts until its target was applied; the page offers it
no longer than that.

A tap may be applied hours after it was made (the machine slept). What it asked for still
holds: a snooze whose time has passed is a reminder that is due, delivered then and there,
unless it came back since. But the newest word wins: a loop somebody moved after the tap
stays where they put it, and of several taps applied together only the last one counts.

:func:`apply` returns the receipts to write; the store itself is the caller's.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, MutableMapping
from datetime import datetime, timedelta
from typing import Any

from openloops import loops as _loops

__all__ = [
    "ACTIONS",
    "MAX_AGE",
    "MAX_AHEAD",
    "PREFIX",
    "apply",
    "is_loop_event",
    "split",
]

#: What an event's ``task_id`` starts with when it is about a loop.
PREFIX = "loop:"
ACTIONS = ("loop_done", "loop_snooze")
#: An event older than this at first sight is not applied (as for the board's others).
MAX_AGE = timedelta(days=7)
#: A snooze from the board goes no further than this (as for a task's).
MAX_AHEAD = timedelta(days=30)

_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")
_UNTIL = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d{3})?)?Z")


def is_loop_event(event: Any) -> bool:
    """Whether a store event is about a loop (its ``undo`` included).

    >>> is_loop_event({"task_id": "loop:ab12cd", "action": "undo"}), is_loop_event({"task_id": "a/b#1"})
    (True, False)
    """
    return isinstance(event, Mapping) and str(event.get("task_id") or "").startswith(
        PREFIX
    )


def split(outbox: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(the events about loops, all the others)``."""
    ours = {k: v for k, v in outbox.items() if is_loop_event(v)}
    return ours, {k: v for k, v in outbox.items() if k not in ours}


def _settled(receipt: Mapping[str, Any] | None) -> bool:
    if not isinstance(receipt, Mapping):
        return False
    result = receipt.get("result")
    transient = isinstance(result, Mapping) and result.get("transient")
    status = receipt.get("status")
    return status in ("recorded", "cancelled") or (status == "failed" and not transient)


def _receipt(status: str, now: datetime, **result: Any) -> dict[str, Any]:
    return {"status": status, "result": result, "at": _loops.iso(now)}


def _time(value: Any) -> datetime | None:
    try:
        return _loops.to_utc(str(value))
    except (ValueError, OverflowError):
        return None


def apply(
    events: Mapping[str, Mapping[str, Any]],
    receipts: Mapping[str, Mapping[str, Any]],
    *,
    now: datetime,
    store: MutableMapping[str, Any] | None = None,
    deliver: Any = None,
    settings: Any = None,
) -> dict[str, dict[str, Any]]:
    """Apply each loop event not settled yet; ``{event id: its receipt}``. The newest tap on
    a loop that can be applied is; older ones that waited with it are overridden.

    ``recorded`` when it was applied, or the loop was already so; ``cancelled`` for an
    event undone before it was applied, and its undo; ``failed`` for one that names no
    loop, a bad time or an old event, or that something newer overrides, and, marked ``transient``, for a failure
    the next tick retries and for a loop this machine does not have (``elsewhere``). Applying one again (its receipt was never written) changes
    nothing more. ``store``, ``deliver`` and ``settings`` are :mod:`openloops.remind`'s.
    """
    from openloops import remind as _remind

    todo = {
        eid: event
        for eid, event in sorted(
            events.items(),
            key=lambda kv: (str(kv[1].get("createdAt") or ""), kv[0]),
            reverse=True,
        )
        if not _settled(receipts.get(eid))
    }
    if not todo:
        return {}
    kit = dict(store=store, deliver=deliver, settings=settings)
    kit["store"], kit["deliver"], kit["settings"] = _remind._resolve(**kit)
    out: dict[str, dict[str, Any]] = {}
    undone = {
        str(event.get("undoes")): eid
        for eid, event in todo.items()
        if event.get("action") == "undo"
    }
    moved: set[str] = set()  # the loops a tap of this pass was applied to
    waits: set[Any] = set()  # those whose newest tap is tried again at the next pass
    for eid, event in todo.items():
        undo = undone.get(eid)
        try:
            if event.get("action") == "undo":
                if str(event.get("undoes")) not in todo:
                    out[eid] = _refused(now, "already applied: change it on the Mac")
            elif (
                undo is not None
                and todo[undo].get("task_id") == event.get("task_id")
                and not _ran(event, eid, kit["store"])
            ):
                out[eid] = _receipt("cancelled", now, reason="taken back")
                out[undo] = _receipt(
                    "cancelled", now, reason="taken back before it ran"
                )
            elif event.get("task_id") in waits:
                why = "a newer tap on this reminder is tried again first"
                out[eid] = _receipt("failed", now, error=why, transient=True)
            else:
                out[eid] = _one(event, eid, kit, now, moved=moved)
                done = out[eid]["result"]
                # one applied in an earlier pass is compared by the loop's log instead
                if out[eid]["status"] == "recorded" and done.get("reason") != _ALREADY:
                    moved.add(out[eid]["result"]["loop"])
        except Exception as exc:  # one bad document never holds up the others
            out[eid] = _retry(now, exc)
            if isinstance(
                exc, OSError
            ):  # a write that may do better, not a bad document
                waits.add(event.get("task_id"))
    _settle(out, kit, now)
    for eid in todo:  # its target ran after all, or belongs to another loop
        if eid not in out:
            tap = str(todo[eid].get("undoes"))
            target = (out.get(tap) or {}).get("result") or {}
            if target.get("transient") and not _applied(todo[tap], tap, kit["store"]):
                why = "what it takes back is tried again first"
                out[eid] = _receipt("failed", now, error=why, transient=True)
            else:
                out[eid] = _refused(now, "too late: it was already applied")
    return out


_ALREADY = "already applied"


def _refused(now: datetime, why: str, **more: Any) -> dict[str, Any]:
    return _receipt("failed", now, error=why, transient=False, **more)


def _retry(now: datetime, exc: Exception) -> dict[str, Any]:
    said = f"{type(exc).__name__}: {exc}"[:200]
    return _receipt("failed", now, error=said, transient=True)


def _ran(event: Mapping[str, Any], eid: str, store: Mapping[str, Any]) -> bool:
    """Whether the loop's own log says this tap was applied (its receipt may be lost)."""
    from openloops import remind as _remind

    try:
        loop = _remind.find(store, str(event["task_id"])[len(PREFIX) :])
    except (KeyError, ValueError, TypeError):
        return False
    return any(entry.get("tap") == eid for entry in loop.log)


def _applied(event: Mapping[str, Any], eid: str, store: Mapping[str, Any]) -> bool:
    """:func:`_ran`, and no when the reminder cannot be read now."""
    try:
        return _ran(event, eid, store)
    except Exception:  # what failed is said on the tap itself
        return False


def _moved_since(loop: _loops.Loop, made: datetime) -> bool:
    """Whether somebody gave the loop another time, or reopened it, after *made*. An earlier tap counts from
    when it was made, not from when it was applied; what was answered on a push has no time
    to compare, nor has a tap applied before that time was kept."""
    for entry in loop.log:
        if "tap" in entry:
            said = entry.get("tapped")
        elif "reply" in entry:
            continue
        elif (
            entry.get("event") in ("snoozed", "until-done", "reopened")
            or "when" in entry
        ):
            said = entry.get("at")
        else:  # made, armed, pushed, or filed elsewhere at the same time
            continue
        when = _time(said) if said else None
        if when is not None and when > made:
            return True
    return False


def _came_back(loop: _loops.Loop, now: datetime) -> datetime | None:
    """When the last push went out: a copy the channel held, at the time it held it for
    (the tick may have noticed hours later)."""
    held = _time((loop.armed or {}).get("at"))
    if held is not None and held <= now:
        return held
    for entry in reversed(loop.log):
        if entry.get("event") == "woke":
            return _time(entry.get("pushed") or entry.get("at"))
    return None


def _one(
    event: Mapping[str, Any],
    eid: str,
    kit: Mapping[str, Any],
    now: datetime,
    *,
    moved: Collection[str] = (),
) -> dict[str, Any]:
    from openloops import remind as _remind

    action, ref = event.get("action"), str(event["task_id"])[len(PREFIX) :]
    if action not in ACTIONS:
        return _refused(now, "unknown action")
    if not _ID.fullmatch(ref):
        return _refused(now, "not a loop id")
    made = _time(event.get("createdAt"))
    if made is None or now - made > MAX_AGE:
        return _refused(now, "stale")
    until = None
    if action == "loop_snooze":
        raw = str(event.get("until") or "")
        until = _time(raw) if _UNTIL.fullmatch(raw) else None
        if until is None:
            return _refused(now, "bad until")
        if until - now > MAX_AHEAD:
            return _refused(now, f"more than {MAX_AHEAD.days} days ahead")
    store = kit["store"]
    with _remind._lock(store):
        try:
            loop = _remind.find(store, ref)
        except KeyError:
            # Another machine may hold it: said on the page, and open to its answer.
            why = "no such reminder on this machine"
            return _receipt("failed", now, error=why, transient=True, elsewhere=True)
        if any(entry.get("tap") == eid for entry in loop.log):
            return _receipt("recorded", now, loop=loop.id, reason=_ALREADY)
        if not loop.open and until is not None:
            return _refused(now, f"it is already {loop.state}", loop=loop.id)
        if not loop.open:
            reason = f"already {loop.state}"
            return _receipt("recorded", now, loop=loop.id, reason=reason)
        if loop.id in moved or _moved_since(loop, made):
            why = "the reminder was changed after this tap, and stays as it is"
            return _refused(now, why, loop=loop.id)
        if until is not None and loop.proposed_by:
            why = "it is a proposal nobody accepted yet, so no reminder of it comes"
            return _refused(now, why, loop=loop.id)
        # Its log says which tap did it, should the receipt be lost.
        detail = {"tap": eid, "tapped": _loops.iso(min(made, now))}
        said: dict[str, Any] = {"until": _loops.iso(until)} if until else {"done": True}
        if until is None:
            note = "Done on the board"
            loop = _loops.complete(loop, now, by="board", note=note, detail=detail)
        elif until <= now and (came := _came_back(loop, now)) and came >= until:
            said["reason"] = "it already came back since"
            loop = _loops.mark(loop, now, "snooze-over", by="board", detail=detail)
        else:
            loop = _loops.snooze(
                loop, until, now, by="board", late=until <= now, detail=detail
            )
        store[loop.id] = loop
    return _receipt("recorded", now, loop=loop.id, **said)


def _settle(
    out: dict[str, dict[str, Any]], kit: Mapping[str, Any], now: datetime
) -> None:
    """Bring the channel in line with each loop the taps changed, **once per loop**, after
    all of them. Fills in the receipts. A failure here leaves the change in the loop: an
    undo sent after it is answered as too late."""
    from openloops import remind as _remind

    touched: dict[str, list[dict[str, Any]]] = {}
    for eid, receipt in out.items():
        if receipt["status"] == "recorded" and receipt["result"].get("loop"):
            touched.setdefault(receipt["result"]["loop"], []).append(receipt)
    for lid, receipts in touched.items():
        try:
            with _remind._lock(kit["store"]):
                before = kit["store"][lid]
                loop = _remind._settle(before, now=now, **kit)
        except Exception as exc:  # the next pass, or the tick, ends it
            for receipt in receipts:
                receipt.update(_retry(now, exc))
            continue
        since = [entry.get("event") for entry in loop.log[len(before.log) :]]
        for result in (receipt["result"] for receipt in receipts):
            until = _time(result.get("until"))
            if until is None or until > now or "reason" in result:
                continue
            how = "it is back now"
            if "woke" not in since:
                how = "the next reminder run brings it back"
            result["reason"] = f"its time had passed: {how}"
