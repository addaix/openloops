"""A reminder the person moves far ahead, or leaves without a time, leaves no copy of its
old time in the channel, whether or not its next delivery was scheduled."""

import re
from dataclasses import replace
from datetime import timedelta

import pytest

import test_reminders_app_is_read_only_when_used as App
from openloops import loops as L
from openloops import remind as R
from test_closed_loop_copy import (
    DAY,
    HOUR,
    MINUTE,
    MOMENTS,
    NOW,
    _brought_back,
    _cancels,
    _kit,
    _late,
    _pushed,
    _repeating,
    _tick,
)
from test_reminders_app_is_read_only_when_used import START, world  # noqa: F401


def _snoozed(lid, at, kit):
    R.snooze(lid, for_="20d", now=at, **kit)


def _filed_far(lid, at, kit):
    R.organise(lid, "next", remind_at="20d", accepted=True, now=at, **kit)


def _no_time(lid, at, kit):
    R.organise(lid, "reference", accepted=True, now=at, **kit)


@pytest.mark.parametrize("move", [_snoozed, _filed_far, _no_time])
@pytest.mark.parametrize("moment", MOMENTS)
def test_moving_it_away_takes_the_old_copy_back_once(moment, move):
    kit = _kit()
    lid, at = moment(kit)
    move(lid, at, kit)
    assert _cancels(kit) == [("cancel", lid)] and kit["store"][lid].open
    for n in range(1, 4):
        _tick(kit, at + n * HOUR)
    assert _cancels(kit) == [("cancel", lid)]


@pytest.mark.parametrize("moment", MOMENTS)
def test_a_snooze_inside_the_horizon_replaces_the_copy_and_cancels_nothing(moment):
    kit = _kit()
    lid, at = moment(kit)
    R.snooze(lid, for_="2d", now=at, **kit)
    assert kit["store"][lid].armed and _cancels(kit) == []


def test_it_still_comes_back_at_its_new_time():
    kit = _kit()
    lid, at = _brought_back(kit)
    _snoozed(lid, at, kit)
    assert _tick(kit, at + 18 * DAY)["actions"] == {"arm": 1}
    assert _tick(kit, at + 20 * DAY)["actions"] == {"woke": 1}
    assert kit["store"][lid].state == "input-required" and len(_cancels(kit)) == 1


def test_a_channel_that_fails_is_asked_again_by_the_next_tick():
    kit = _kit()
    lid, at = _brought_back(kit)
    kit["deliver"].fail = True
    _snoozed(lid, at, kit)
    assert _tick(kit, at + HOUR)["failed"] == [lid]
    kit["deliver"].fail = False
    assert _tick(kit, at + 2 * HOUR)["actions"] == {"disarm": 1}
    assert _tick(kit, at + 3 * HOUR)["actions"] == {}


def test_a_pushed_loop_that_was_not_moved_keeps_its_copy():
    """Filed on another list with its time as it was, it still waits for its answer there."""
    kit = _kit()
    lid, at = _pushed(kit)
    R.organise(lid, "next", project="Garden", by="bosun", now=at, **kit)
    assert kit["store"][lid].state == "input-required" and _cancels(kit) == []


@pytest.mark.parametrize("by", ["owner", "bosun"])
@pytest.mark.parametrize("horizon", [71, 12])
@pytest.mark.parametrize("moment", [_brought_back, _repeating])
def test_filing_it_with_its_time_as_it_was_keeps_the_copy(moment, horizon, by):
    """A repeating reminder in its second week comes back every three days, past the
    horizon; filed meanwhile, the copy that waits for an answer stays."""
    kit = _kit()
    lid, at = moment(kit)
    loop = kit["store"][lid]
    far = L.iso(at + 3 * DAY)
    loop = L.mark(loop, at, "repeated", state="submitted", remind_at=far, armed=None)
    kit["store"][lid] = loop
    kit["settings"] = replace(kit["settings"], horizon_hours=horizon)
    R.organise(lid, "next", project="Garden", by=by, now=at, **kit)
    R.until_done(lid, now=at, **kit)
    assert kit["store"][lid].remind_at == far and _cancels(kit) == []
    R.snooze(lid, for_="20d", now=at, **kit)
    assert _cancels(kit) == [("cancel", lid)]


def test_when_only_the_cancel_fails_the_answer_says_the_new_time_is_saved():
    kit = _kit()
    lid, at = _brought_back(kit)
    kit["deliver"].fail = True
    said = R.snooze(lid, for_="20d", now=at, **kit)["echo"]
    assert f"saved; {R.OLD_COPY_NOTE}" in said and "NOT scheduled" not in said
    said = R.organise(lid, "reference", accepted=True, now=at, **kit)["echo"]
    assert "never pushed" in said and R.OLD_COPY_NOTE in said


def test_set_to_repeat_from_a_new_time_past_the_horizon_takes_the_copy_back():
    kit = _kit()
    lid, at = _late(kit)
    kit["settings"] = replace(kit["settings"], horizon_hours=12)
    R.until_done(lid, now=at, **kit)  # its time has passed: the next morning
    assert _cancels(kit) == [("cancel", lid)]


def test_a_loop_reopened_after_a_close_the_channel_missed_takes_the_copy_back():
    kit = _kit()
    lid, at = _repeating(kit)
    far = L.iso(at + 3 * DAY)
    loop = kit["store"][lid]
    kit["store"][lid] = L.mark(loop, at, "repeated", remind_at=far, armed=None)
    kit["deliver"].fail = True
    R.done(lid, now=at, **kit)
    kit["deliver"].fail = False
    R.reopen(lid, now=at + MINUTE, is_closed=lambda issue: False, **kit)
    assert kit["store"][lid].open and _cancels(kit) == [("cancel", lid)]


def test_a_loop_the_tick_brings_back_past_the_horizon_keeps_its_copy():
    """Nobody answered: the copy is what they still have to answer, until the next push."""
    loop = L.new_loop("x", now=NOW, id="l", remind_at=NOW)
    loop = L.mark(loop, NOW, "woke", state="input-required", armed=None)
    far = L.iso(NOW + 5 * DAY)
    loop = L.mark(loop, NOW, "rearmed", state="submitted", remind_at=far, armed=None)
    assert L.evaluate([loop], NOW) == []
    asked = L.evaluate([L.snooze(loop, NOW + 20 * DAY, NOW)], NOW)
    assert [a["action"] for a in asked] == ["disarm"]


def test_nothing_is_cancelled_for_a_loop_the_channel_never_had():
    kit = _kit()
    lid = R.remind("Far away", in_="20d", now=NOW, **kit)["id"]
    R.snooze(lid, for_="30d", now=NOW + MINUTE, **kit)
    _tick(kit, NOW + HOUR)
    assert kit["deliver"].calls == []


def test_a_loop_moved_long_ago_is_left_alone():
    loop = L.new_loop("x", now=NOW, id="l", remind_at=NOW)
    loop = L.mark(loop, NOW, "woke", state="input-required", armed=None)
    loop = L.snooze(loop, NOW + 90 * DAY, NOW)
    asked = lambda now: [a["action"] for a in L.evaluate([loop], now)]  # noqa: E731
    assert asked(NOW + L.COPY_KEPT) == ["disarm"]
    assert asked(NOW + L.COPY_KEPT + MINUTE) == []


class DeletingApp(App.RemindersApp):
    """The stand-in for the app, which also knows how an item is taken out of it."""

    def __call__(self, cmd, *, input=None, timeout=None):
        if "delete r" in input:
            self.opened += 1
            del self.items[re.search(r'reminder id "(\w+)"', input)[1]]
            return "ok"
        return super().__call__(cmd, input=input, timeout=timeout)


def test_the_app_shows_no_old_item_and_the_loop_stays_open(world, monkeypatch):  # noqa: F811
    """The item taken back is not read as the person's own answer."""
    monkeypatch.setattr(App, "RemindersApp", DeletingApp)
    app, tick, kit = world("todo")
    lid = R.remind("Water the plants", in_="30m", now=START, **kit)["id"]
    tick(30 * MINUTE)
    tick(MINUTE)  # brought back: no delivery is scheduled until the next tick
    assert kit["store"][lid].armed is None and app.items == {"r1": False}
    R.snooze(lid, for_="20d", now=START + 32 * MINUTE, **kit)
    assert app.items == {}
    opened = app.opened
    for _ in range(24):
        tick(HOUR)
    assert app.opened == opened and kit["store"][lid].open
    tick(timedelta(days=17))
    assert list(app.items.values()) == [False] and kit["store"][lid].armed
