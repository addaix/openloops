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
    """A store holds every loop ever closed: an old one costs the channel no call."""
    loop = L.new_loop("x", now=NOW, id="l")
    loop = L.complete(L.mark(loop, NOW, "woke", state="input-required"), NOW)
    asked = lambda now: [a["action"] for a in L.evaluate([loop], now)]  # noqa: E731
    assert asked(NOW + L.COPY_KEPT) == ["disarm"]
    assert asked(NOW + L.COPY_KEPT + MINUTE) == []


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
