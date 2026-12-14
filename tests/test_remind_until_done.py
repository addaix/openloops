"""Remind until done: a reminder tied to an issue (or not) keeps coming back, counting,
daily then every 3 days, until the issue closes or the owner drops it."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from openloops import remind as R

from test_remind import FakeDelivery

NOW = datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)
SETTINGS = R.RemindSettings(tz="UTC", morning="09:00")


class Issues:
    def __init__(self, closed=False):
        self.closed = closed
        self.asked = []

    def __call__(self, ref):
        self.asked.append(ref)
        return self.closed


def _kit():
    return dict(store={}, deliver=FakeDelivery(), settings=SETTINGS)


def _fire(kit, loop_id, at, issues):
    """The tick at ``at``: the channel delivered the armed push; re-arm, then arm."""
    R.tick(now=at, is_closed=issues, **kit)
    R.tick(now=at + timedelta(minutes=1), is_closed=issues, **kit)
    return kit["store"][loop_id]


def test_it_comes_back_each_morning_counting_until_the_issue_closes():
    kit, issues = _kit(), Issues()
    made = R.remind(
        "Rotate the keys", issue="o/r#730", is_closed=issues, now=NOW, **kit
    )
    assert made["remind_at"] == "2026-12-05T09:00:00Z"
    assert made["repeat"]["at"] == "09:00" and made["done_when"] == {"issue": "o/r#730"}
    first = kit["deliver"].calls[-1]
    assert first[0] == "schedule" and "Asking the first time" in first[4]
    # a hidden push names no issue: a repository name on a public relay says too much
    assert "o/r#730" not in first[3] + first[4]
    assert f"ol loop {made['id'].rsplit('-', 1)[-1]}" in first[4]

    loop = _fire(
        kit, made["id"], datetime(2026, 12, 5, 9, 0, 30, tzinfo=timezone.utc), issues
    )
    assert loop.state == "submitted" and loop.remind_at == "2026-12-06T09:00:00Z"
    assert loop.repeat["asked"] == 1 and loop.armed
    assert "Asking 2nd time" in kit["deliver"].calls[-1][4]

    issues.closed = True
    R.tick(
        now=datetime(2026, 12, 5, 11, 0, tzinfo=timezone.utc), is_closed=issues, **kit
    )
    loop = kit["store"][made["id"]]
    assert loop.state == "completed" and "o/r#730 is closed" in loop.log[-2]["note"]
    assert kit["deliver"].calls[-1][0] == "cancel"


def test_after_a_week_it_asks_every_three_days():
    kit, issues = _kit(), Issues()
    made = R.remind("x", until_done=True, now=NOW, **kit)
    at = datetime(2026, 12, 12, 9, 0, 30, tzinfo=timezone.utc)  # day 8
    kit["store"][made["id"]] = replace(
        kit["store"][made["id"]], remind_at="2026-12-12T09:00:00Z", armed=None
    )
    R.tick(now=at, is_closed=issues, **kit)
    R.tick(now=at + timedelta(minutes=1), is_closed=issues, **kit)
    return kit["store"][loop_id]


def test_it_comes_back_each_morning_counting_until_the_issue_closes():
    kit, issues = _kit(), Issues()
    made = R.remind(
        "Rotate the keys", issue="o/r#730", is_closed=issues, now=NOW, **kit
    )
    assert made["remind_at"] == "2026-12-05T09:00:00Z"
    assert made["repeat"]["at"] == "09:00" and made["done_when"] == {"issue": "o/r#730"}
    first = kit["deliver"].calls[-1]
    assert first[0] == "schedule" and "Asking the first time" in first[4]
    # a hidden push names no issue: a repository name on a public relay says too much
    assert "o/r#730" not in first[3] + first[4]
    assert f"ol loop {made['id'].rsplit('-', 1)[-1]}" in first[4]

    loop = _fire(
        kit, made["id"], datetime(2026, 12, 5, 9, 0, 30, tzinfo=timezone.utc), issues
    )
    assert loop.state == "submitted" and loop.remind_at == "2026-12-06T09:00:00Z"
    assert loop.repeat["asked"] == 1 and loop.armed
    assert "Asking 2nd time" in kit["deliver"].calls[-1][4]

    issues.closed = True
    R.tick(
        now=datetime(2026, 12, 5, 11, 0, tzinfo=timezone.utc), is_closed=issues, **kit
    )
    loop = kit["store"][made["id"]]
    assert loop.state == "completed" and "o/r#730 is closed" in loop.log[-2]["note"]
    assert kit["deliver"].calls[-1][0] == "cancel"


def test_after_a_week_it_asks_every_three_days():
    kit, issues = _kit(), Issues()
    made = R.remind("x", until_done=True, now=NOW, **kit)
    at = datetime(2026, 12, 12, 9, 0, 30, tzinfo=timezone.utc)  # day 8
    kit["store"][made["id"]] = kit["store"][made["id"]].__class__(
        **{
            **kit["store"][made["id"]].__dict__,
            "remind_at": "2026-12-12T09:00:00Z",
            "armed": None,
        }
    )
    R.tick(
        now=at, is_closed=issues, **kit
    )  # delivered late (never armed), then re-armed
    assert kit["store"][made["id"]].remind_at == "2026-12-15T09:00:00Z"


def test_done_drops_it_and_nothing_comes_back():
    kit, issues = _kit(), Issues()
    made = R.remind("x", until_done=True, now=NOW, **kit)
    R.done(made["id"], now=NOW + timedelta(hours=1), **kit)
    R.tick(
        now=datetime(2026, 12, 6, 9, 0, tzinfo=timezone.utc), is_closed=issues, **kit
    )
    assert kit["store"][made["id"]].state == "completed"
    assert [c[0] for c in kit["deliver"].calls] == ["schedule", "cancel"]


def test_an_existing_reminder_is_made_to_come_back_until_done_keeping_its_time():
    kit, issues = _kit(), Issues()
    made = R.remind("Rotate", at="2026-12-05T10:00", now=NOW, **kit)
    row = R.until_done(made["id"], issue="o/r#730", is_closed=issues, now=NOW, **kit)
    assert row["remind_at"] == "2026-12-05T10:00:00Z" and row["repeat"]["at"] == "10:00"
    loop = _fire(
        kit, made["id"], datetime(2026, 12, 5, 10, 0, 30, tzinfo=timezone.utc), issues
    )
    assert loop.remind_at == "2026-12-06T10:00:00Z" and loop.repeat["asked"] == 1


def test_a_closed_issue_is_refused_and_github_is_asked_at_most_hourly():
    kit = _kit()
    with pytest.raises(ValueError, match="already closed"):
        R.remind("x", issue="o/r#1", is_closed=Issues(closed=True), now=NOW, **kit)
    issues = Issues()
    R.remind("x", issue="o/r#2", is_closed=issues, now=NOW, **kit)
    for minute in range(1, 6):
        R.tick(now=NOW + timedelta(minutes=minute), is_closed=issues, **kit)
    assert issues.asked.count("o/r#2") == 2  # at creation, then the first tick
