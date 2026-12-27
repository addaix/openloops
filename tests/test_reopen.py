"""Reopening a closed loop: listed again with its history, and never a push by surprise."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from openloops import __main__ as cli
from openloops import loop_events
from openloops import loops as L
from openloops import remind as R
from openloops import tools

from test_remind import FakeDelivery

NOW = datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)


def _kit():
    settings = R.RemindSettings(tz="UTC", morning="09:00")
    return dict(store={}, deliver=FakeDelivery(), settings=settings)


def _said(kit):
    return [call[0] for call in kit["deliver"].calls]


@pytest.mark.parametrize("close", [R.done, R.cancel])
def test_a_closed_loop_is_open_again_on_its_list_with_its_history(close):
    kit = _kit()
    made = R.remind("Learn the cello", place="someday", now=NOW, **kit)
    closed = close(made["id"], now=NOW + HOUR, **kit)
    row = R.reopen(
        made["id"], by="agent", note="not finished", now=NOW + 2 * HOUR, **kit
    )
    loop = kit["store"][made["id"]]
    assert loop.open and loop.list == "someday" and row["state"] == "submitted"
    assert [e["event"] for e in loop.log][-2:] == [closed["state"], "reopened"]
    assert loop.log[0]["event"] == "created"
    last = loop.log[-1]
    assert (last["was"], last["by"], last["note"]) == (
        closed["state"],
        "agent",
        "not finished",
    )
    assert _said(kit) == []
    assert R.done(made["id"], now=NOW + 3 * HOUR, **kit)["state"] == "completed"


def test_an_open_loop_is_refused():
    kit = _kit()
    made = R.remind("x", now=NOW, **kit)
    with pytest.raises(ValueError, match="already open"):
        R.reopen(made["id"], now=NOW, **kit)


def test_a_time_still_ahead_is_scheduled_again():
    kit = _kit()
    made = R.remind("x", in_="5h", now=NOW, **kit)
    R.done(made["id"], now=NOW + HOUR, **kit)
    row = R.reopen(made["id"], now=NOW + 2 * HOUR, **kit)
    assert _said(kit) == ["schedule", "cancel", "schedule"]
    assert row["armed"] and row["remind_at"] == made["remind_at"]


def test_a_time_that_passed_is_dropped_and_no_tick_pushes_it():
    kit = _kit()
    made = R.remind("x", in_="5h", now=NOW, **kit)
    R.done(made["id"], now=NOW + HOUR, **kit)
    row = R.reopen(made["id"], now=NOW + 6 * HOUR, **kit)
    before = _said(kit)
    for days in range(4):
        R.tick(now=NOW + timedelta(days=days, hours=7), **kit)
    assert _said(kit) == before == ["schedule", "cancel"]
    assert row["remind_at"] is None and "never pushed" in row["echo"]
    assert kit["store"][made["id"]].log[-1]["dropped"] == made["remind_at"]


def test_a_reminder_that_repeats_takes_its_next_time():
    kit = _kit()
    made = R.remind("x", until_done=True, now=NOW, **kit)
    R.done(made["id"], now=NOW + HOUR, **kit)
    later = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
    row = R.reopen(made["id"], now=later, **kit)
    assert row["remind_at"] == "2026-12-07T09:00:00Z" and row["armed"]
    assert "now" not in _said(kit)


def test_a_surface_reopens_only_what_it_set():
    kit = _kit()
    source = {"kind": "ref", "ref": "messages"}
    made = R.remind("x", source=source, now=NOW, **kit)
    R.done(made["id"], now=NOW, **kit)
    with pytest.raises(KeyError):
        R.reopen(made["id"], only_source="another", now=NOW, **kit)
    assert R.reopen(made["id"], only_source="messages", now=NOW, **kit)["id"]


def test_a_request_repeated_after_a_reopening_is_the_same_loop():
    kit = _kit()
    made = R.remind("x", idempotency_key="k", now=NOW, **kit)
    R.done(made["id"], now=NOW, **kit)
    R.reopen(made["id"], now=NOW, **kit)
    again = R.remind("x", idempotency_key="k", now=NOW + HOUR, **kit)
    assert again["id"] == made["id"] and len(kit["store"]) == 1


def test_a_tap_made_before_the_reopening_does_not_close_it_again():
    loop = L.complete(L.new_loop("x", now=NOW, id="l"), NOW + HOUR)
    loop = L.reopen(loop, NOW + 2 * HOUR)
    assert loop_events._moved_since(loop, NOW + HOUR)
    assert not loop_events._moved_since(loop, NOW + 3 * HOUR)


def test_a_board_tap_from_before_the_reopening_is_refused():
    kit = _kit()
    made = R.remind("x", now=NOW, **kit)
    R.done(made["id"], now=NOW + HOUR, **kit)
    R.reopen(made["id"], now=NOW + 2 * HOUR, **kit)
    tap = {
        "task_id": f"loop:{made['id']}",
        "action": "loop_done",
        "createdAt": "2026-12-04T16:30:00.000Z",
    }
    receipt = loop_events._one(tap, "e1", kit, NOW + 3 * HOUR)
    assert "changed after this tap" in str(receipt)
    assert kit["store"][made["id"]].open


def test_a_repeating_loop_that_had_no_time_gets_none():
    kit = _kit()
    made = R.remind("x", until_done=True, now=NOW, **kit)
    R.organise(made["id"], "reference", now=NOW, **kit)
    R.done(made["id"], now=NOW + HOUR, **kit)
    row = R.reopen(made["id"], now=NOW + 2 * HOUR, **kit)
    assert row["remind_at"] is None and not row["armed"]


def test_a_copy_whose_cancel_failed_is_cancelled_after_the_reopening():
    kit = _kit()
    made = R.remind("x", in_="5h", now=NOW, **kit)
    kit["deliver"].fail = True
    R.organise(made["id"], "reference", now=NOW, **kit)
    R.done(made["id"], now=NOW + HOUR, **kit)
    assert kit["store"][made["id"]].armed
    kit["deliver"].fail = False
    R.reopen(made["id"], now=NOW + 2 * HOUR, **kit)
    assert _said(kit)[-1] == "cancel" and not kit["store"][made["id"]].armed


def test_a_time_seconds_away_is_dropped_rather_than_pushed():
    kit = _kit()
    made = R.remind("x", in_="5h", now=NOW, **kit)
    R.done(made["id"], now=NOW + HOUR, **kit)
    row = R.reopen(made["id"], now=NOW + 5 * HOUR - timedelta(seconds=5), **kit)
    assert "now" not in _said(kit) and row["remind_at"] is None
    assert "its time has passed" in row["echo"]


@pytest.mark.parametrize("over", [True, False])
def test_the_issue_it_waits_on_is_kept_only_while_open(over):
    kit = _kit()
    made = R.remind("x", issue="acme/w#1", is_closed=lambda ref: False, now=NOW, **kit)
    R.done(made["id"], now=NOW + HOUR, **kit)
    R.reopen(made["id"], is_closed=lambda ref: over, now=NOW + 2 * HOUR, **kit)
    R.tick(now=NOW + 4 * HOUR, is_closed=lambda ref: over, **kit)
    loop = kit["store"][made["id"]]
    assert loop.open and bool(loop.done_when) is not over


def test_one_loop_per_task_holds():
    kit = _kit()
    issue = dict(issue="acme/w#1", is_closed=lambda ref: False)
    first = R.remind("x", now=NOW, **issue, **kit)
    R.done(first["id"], now=NOW, **kit)
    second = R.remind("y", now=NOW, **issue, **kit)
    with pytest.raises(ValueError, match=second["id"]):
        R.reopen(first["id"], is_closed=lambda ref: False, now=NOW, **kit)
    assert not kit["store"][first["id"]].open


def test_a_damaged_repeat_is_reopened_without_a_time():
    kit = _kit()
    made = R.remind("x", until_done=True, now=NOW, **kit)
    R.done(made["id"], now=NOW, **kit)
    loop = kit["store"][made["id"]]
    kit["store"][made["id"]] = replace(loop, repeat={**loop.repeat, "at": "nine"})
    row = R.reopen(made["id"], now=NOW + 48 * HOUR, **kit)
    assert row["state"] == "submitted" and row["last_event"] == "repeat-failed"


def test_a_manual_task_is_not_reopened_here():
    for verb in (cli.restore, tools.restore):
        with pytest.raises(ValueError, match="GitHub"):
            verb("acme/widget#12")
    assert tools.restore in tools._dispatch_funcs
