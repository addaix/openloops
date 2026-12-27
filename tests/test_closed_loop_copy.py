"""A closed loop's copy is taken back from the channel, whatever the moment it is closed."""

from datetime import datetime, timedelta, timezone

import pytest

from openloops import loops as L
from openloops import remind as R
from test_remind import FakeDelivery
from test_reminders_app_is_read_only_when_used import START, world  # noqa: F401

NOW = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
MINUTE, HOUR, DAY = timedelta(minutes=1), timedelta(hours=1), timedelta(days=1)
SETTINGS = R.RemindSettings(tz="UTC", morning="09:00")


def _kit(**kw):
    return dict(store={}, deliver=FakeDelivery(**kw), settings=SETTINGS)


def _tick(kit, now):
    return R.tick(now=now, is_closed=lambda issue: False, **kit)


def _cancels(kit):
    return [call for call in kit["deliver"].calls if call[0] == "cancel"]


def _scheduled(kit):
    return R.remind("Water the plants", in_="30m", now=NOW, **kit)["id"], NOW + MINUTE


def _pushed(kit):
    lid, _ = _scheduled(kit)
    _tick(kit, NOW + 31 * MINUTE)
    return lid, NOW + 32 * MINUTE


def _brought_back(kit):
    lid, at = _pushed(kit)
    assert _tick(kit, at)["actions"] == {"rearm": 1}
    return lid, at + MINUTE


def _repeating(kit):
    lid, _ = _scheduled(kit)
    R.until_done(lid, now=NOW, **kit)
    _tick(kit, NOW + 31 * MINUTE)
    return lid, NOW + 32 * MINUTE


def _sent_at_once(kit):
    return R.remind("Water the plants", in_="5s", now=NOW, **kit)["id"], NOW + MINUTE


def _late(kit):
    kit["deliver"].fail = True
    lid, _ = _scheduled(kit)
    kit["deliver"].fail = False
    assert _tick(kit, NOW + HOUR)["actions"] == {"deliver": 1}
    return lid, NOW + HOUR + MINUTE


MOMENTS = [_scheduled, _pushed, _brought_back, _repeating, _sent_at_once, _late]
UNARMED = [_brought_back, _repeating, _sent_at_once, _late]


@pytest.mark.parametrize("close", [R.done, R.cancel])
@pytest.mark.parametrize("moment", MOMENTS)
def test_closing_takes_the_copy_back_once(moment, close):
    kit = _kit()
    lid, at = moment(kit)
    assert (kit["store"][lid].armed is None) == (moment in UNARMED)
    close(lid, now=at, **kit)
    assert _cancels(kit) == [("cancel", lid)]
    for n in range(1, 4):
        _tick(kit, at + n * HOUR)
    assert _cancels(kit) == [("cancel", lid)]


def test_a_channel_that_fails_is_asked_again_by_the_next_tick():
    kit = _kit()
    lid, at = _brought_back(kit)
    kit["deliver"].fail = True
    R.done(lid, now=at, **kit)
    assert _tick(kit, at + HOUR)["failed"] == [lid]
    kit["deliver"].fail = False
    assert _tick(kit, at + 2 * HOUR)["actions"] == {"disarm": 1}
    assert _cancels(kit) == [("cancel", lid)]


def _never_sent(kit, *, fail_until_closed=True):
    """A loop whose only send failed, closed a minute later."""
    kit["deliver"].fail = True
    lid, at = _scheduled(kit)
    kit["deliver"].fail = not fail_until_closed
    R.done(lid, now=at, **kit)
    return lid, at


def test_a_send_that_failed_may_have_arrived_and_is_asked_for_once():
    kit = _kit()
    lid, at = _never_sent(kit, fail_until_closed=True)
    assert _cancels(kit) == [("cancel", lid)]
    kit = _kit()  # a channel that never works is not asked at every tick
    lid, at = _never_sent(kit, fail_until_closed=False)
    kit["deliver"].fail = False
    assert _tick(kit, at + HOUR)["actions"] == {} and kit["deliver"].calls == []


def test_a_copy_known_to_be_there_is_asked_for_after_a_later_send_failed():
    kit = _kit()
    lid, at = _brought_back(kit)
    kit["deliver"].fail = True
    _tick(kit, at)  # its next delivery could not be scheduled
    R.done(lid, now=at + MINUTE, **kit)
    assert _tick(kit, at + HOUR)["failed"] == [lid]
    kit["deliver"].fail = False
    assert _tick(kit, at + 2 * HOUR)["actions"] == {"disarm": 1}


def test_what_is_due_goes_out_before_copies_are_taken_back():
    pushed = L.mark(
        L.new_loop("a", now=NOW, id="a"), NOW, "woke", state="input-required"
    )
    due = L.new_loop("b", remind_at=NOW, now=NOW - HOUR, id="b")
    asked = L.evaluate([L.complete(pushed, NOW), due], NOW + HOUR)
    assert [a["action"] for a in asked] == ["deliver", "disarm"]


def test_nothing_is_cancelled_for_a_loop_the_channel_never_had():
    kit = _kit()
    for made in (
        R.remind("No time set", now=NOW, **kit),
        R.remind("Far away", in_="20d", now=NOW, **kit),
    ):
        R.done(made["id"], now=NOW + MINUTE, **kit)
    _tick(kit, NOW + HOUR)
    assert kit["deliver"].calls == []


def test_a_loop_closed_long_ago_is_left_alone():
    """A store holds every loop ever closed: an old one costs the channel no call. The
    days are counted from the close, not from when it was made or last touched."""
    loop = L.new_loop("x", now=NOW - 60 * DAY, id="l")
    loop = L.complete(L.mark(loop, NOW, "woke", state="input-required"), NOW)
    asked = lambda now: [a["action"] for a in L.evaluate([loop], now)]  # noqa: E731
    assert asked(NOW + L.COPY_KEPT) == ["disarm"]
    later = NOW + L.COPY_KEPT + MINUTE
    assert asked(later) == []
    loop = L.mark(loop, later, "delivery-failed", note="disarm: offline")
    assert asked(later) == []


def test_the_days_count_from_the_last_close():
    then = NOW - 40 * DAY
    loop = L.complete(L.new_loop("x", now=then, id="l"), then)
    loop = L.mark(L.reopen(loop, NOW), NOW, "woke", state="input-required")
    asked = L.evaluate([L.complete(loop, NOW)], NOW + HOUR)
    assert [a["action"] for a in asked] == ["disarm"]


def test_a_late_send_that_failed_is_asked_for_too():
    loop = L.new_loop("x", now=NOW, id="l")
    loop = L.mark(loop, NOW, "delivery-failed", note="deliver: no answer")
    asked = L.evaluate([L.complete(loop, NOW)], NOW)
    assert [a["action"] for a in asked] == ["disarm"]


def test_a_damaged_log_entry_stops_nothing():
    loop = L.new_loop("x", now=NOW, id="l").to_dict()
    log = [*loop["log"], {"event": "woke"}, {"event": "completed"}, {"event": None}]
    loop = {**loop, "state": "completed"}
    assert L.evaluate([L.Loop.from_dict({**loop, "log": log})], NOW) == []
    log = [
        {"event": "delivery-failed", "note": 5},
        {"event": "completed", "at": L.iso(NOW)},
    ]
    assert L.evaluate([L.Loop.from_dict({**loop, "log": log})], NOW) == []


def test_an_open_loop_keeps_its_copy_while_it_waits_to_come_back():
    kit = _kit()
    lid, at = _brought_back(kit)
    _tick(kit, at)
    assert kit["store"][lid].open and _cancels(kit) == []


def test_the_app_item_is_ticked_and_the_app_left_alone_after_a_close_between_ticks(
    world,  # noqa: F811
):
    app, tick, kit = world("todo")
    lid = R.remind("Water the plants", in_="30m", now=START, **kit)["id"]
    tick(30 * MINUTE)
    tick(MINUTE)  # brought back: no delivery is scheduled until the next tick
    assert kit["store"][lid].armed is None and app.items == {"r1": False}
    R.done(lid, now=START + 32 * MINUTE, **kit)
    assert app.items == {"r1": True}
    opened = app.opened
    for _ in range(24):
        tick(HOUR)
    assert app.opened == opened
