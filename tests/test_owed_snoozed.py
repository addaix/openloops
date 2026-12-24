"""`ol owed` sets a snoozed task aside until its time (#83): the loop store is the record."""

from datetime import datetime, timedelta, timezone

from openloops import remind as R
from openloops import tools
from openloops.obligations import DISCHARGED

from test_remind import FakeDelivery
from test_remind_until_done import SETTINGS, Issues

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def _issue(n, *, verify="test -f /nonexistent"):
    return {
        "repository": {"nameWithOwner": "Me/r"},
        "number": n,
        "title": f"task {n}",
        "body": f"**Verify:** `{verify}`",
        "url": f"https://github.com/Me/r/issues/{n}",
        "createdAt": "2026-12-01T00:00:00Z",
        "author": {"login": "me"},
        "labels": [{"name": "manual-task"}],
    }


def test_a_task_snoozed_into_the_future_is_listed_and_one_in_the_past_is_not():
    kit = dict(store={}, deliver=FakeDelivery(), settings=SETTINGS)
    R.snooze_task("Me/r#1", for_="1d", is_closed=Issues(), now=NOW, **kit)
    R.snooze_task("me/r#2", for_="1h", is_closed=Issues(), now=NOW, **kit)
    later = NOW + timedelta(hours=2)
    assert R.snoozed_tasks(store=kit["store"], now=NOW) == {
        "me/r#1": "2026-12-07T12:00:00Z",
        "me/r#2": "2026-12-06T13:00:00Z",
    }
    assert R.snoozed_tasks(store=kit["store"], now=later) == {
        "me/r#1": "2026-12-07T12:00:00Z"
    }


def test_a_snoozed_task_comes_back_even_while_its_loop_repeats():
    """The loop re-arms each day; the snooze is over at its own time."""
    kit = dict(store={}, deliver=FakeDelivery(), settings=SETTINGS)
    made = R.snooze_task("me/r#1", for_="1h", is_closed=Issues(), now=NOW, **kit)
    at = NOW + timedelta(hours=1, seconds=30)
    R.tick(now=at, is_closed=Issues(), **kit)  # delivered, re-armed for tomorrow
    R.tick(now=at + timedelta(minutes=1), is_closed=Issues(), **kit)
    assert kit["store"][made["id"]].remind_at > "2026-12-07"
    assert R.snoozed_tasks(store=kit["store"], now=NOW + timedelta(hours=2)) == {}


def test_a_plain_reminder_about_an_issue_does_not_hide_its_task():
    kit = dict(store={}, deliver=FakeDelivery(), settings=SETTINGS)
    R.remind("look at it", issue="me/r#2", is_closed=Issues(), now=NOW, **kit)
    assert R.snoozed_tasks(store=kit["store"], now=NOW) == {}


def test_an_unreadable_loop_is_skipped_not_fatal():
    from dataclasses import replace

    kit = dict(store={}, deliver=FakeDelivery(), settings=SETTINGS)
    made = R.snooze_task("me/r#1", for_="1d", is_closed=Issues(), now=NOW, **kit)
    loop = kit["store"][made["id"]]
    kit["store"][loop.id] = replace(
        loop, extra={**loop.extra, "snoozed_until": "garbage"}
    )
    assert R.snoozed_tasks(store=kit["store"], now=NOW) == {}


def test_a_browser_time_is_a_time():
    when = R.parse_when("2026-12-07T09:00:00.000Z", now=NOW, zone=timezone.utc)
    assert when == datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)


def test_unsnooze_closes_only_that_tasks_loops():
    kit = dict(store={}, deliver=FakeDelivery(), settings=SETTINGS)
    a = R.snooze_task("me/r#1", for_="1d", is_closed=Issues(), now=NOW, **kit)
    b = R.snooze_task("me/r#2", for_="1d", is_closed=Issues(), now=NOW, **kit)
    assert R.unsnooze_task("ME/r#1", **kit) == [a["id"]]
    assert R.snoozed_tasks(store=kit["store"], now=NOW) == {
        "me/r#2": "2026-12-07T12:00:00Z"
    }
    assert kit["store"][b["id"]].open


def _owed(snoozed, issues, passing=()):
    return tools.owed(
        owners=["Me"],
        trusted_owners=["Me"],
        issues_source=lambda **_: issues,
        run_predicate=lambda cmd: 0 if cmd in passing else 1,
        snoozed=snoozed,
    )


def test_owed_sets_a_snoozed_task_aside_and_out_of_the_counts():
    report = _owed({"me/r#1": "2026-12-07T12:00:00Z"}, [_issue(1), _issue(2)])
    assert [r["number"] for r in report["rows"]] == [2]
    (aside,) = report["snoozed"]
    assert aside["number"] == 1 and aside["snoozed_until"] == "2026-12-07T12:00:00Z"
    assert report["counts"]["snoozed"] == 1 and report["counts"]["total"] == 1
    assert report["counts"]["open"] == 1


def test_a_done_task_is_shown_whatever_its_snooze():
    report = _owed(
        {"me/r#1": "2026-12-07T12:00:00Z"},
        [_issue(1, verify="test -e done")],
        passing={"test -e done"},
    )
    assert [r["state"] for r in report["rows"]] == [DISCHARGED]
    assert report["snoozed"] == []


def test_no_snooze_changes_nothing():
    plain = _owed({}, [_issue(1)])
    assert [r["number"] for r in plain["rows"]] == [1]
    assert plain["snoozed"] == [] and plain["counts"]["snoozed"] == 0


def test_the_cli_names_what_is_snoozed(monkeypatch, capsys):
    from openloops import __main__ as cli

    report = _owed({"me/r#1": "2026-12-07T12:00:00Z"}, [_issue(1)])
    text = cli._owed_report(report)
    assert "snoozed (1), back at their time:" in text
    assert "until 2026-12-07T12:00 UTC  Me/r#1" in text and "(nothing owed)" in text


def _snoozed_kit(days):
    kit = dict(store={}, deliver=FakeDelivery(), settings=SETTINGS)
    R.snooze_task("me/r#1", for_=f"{days}d", is_closed=Issues(), now=NOW, **kit)
    return kit, next(iter(kit["store"]))


def _aside_until(kit, now=NOW):
    return R.snoozed_tasks(store=kit["store"], now=now).get("me/r#1")


def test_a_snoozed_task_that_is_thawed_comes_back_with_its_reminder():
    kit, _ = _snoozed_kit(20)
    R.follow_issue("me/r#1", "2027-03-01T09:00", move="later", now=NOW, **kit)
    assert _aside_until(kit) == "2026-12-26T12:00:00Z"  # moved later: the snooze stays
    R.follow_issue("me/r#1", NOW + timedelta(days=1), move="earlier", now=NOW, **kit)
    assert _aside_until(kit) == "2026-12-07T12:00:00Z"
    after = NOW + timedelta(days=1, minutes=1)
    R.tick(now=after, is_closed=Issues(), **kit)  # it rang, and repeats tomorrow
    assert _aside_until(kit, after) is None


def test_a_snoozed_task_whose_reminder_is_brought_forward_comes_back_with_it():
    kit, loop = _snoozed_kit(20)
    R.snooze(loop, for_="2h", now=NOW, **kit)
    assert _aside_until(kit) == "2026-12-06T14:00:00Z"
    R.snooze(loop, for_="3d", now=NOW, **kit)  # the reminder alone moves later
    assert _aside_until(kit) == "2026-12-06T14:00:00Z"
    R.snooze_task("me/r#1", for_="5d", is_closed=Issues(), now=NOW, **kit)
    assert _aside_until(kit) == "2026-12-11T12:00:00Z"


def test_a_thaw_brings_back_a_task_left_aside_past_its_own_reminder():
    """As stored before the two moved together: the reminder early, the snooze late."""
    from dataclasses import replace

    kit, loop = _snoozed_kit(1)
    stored = kit["store"][loop]
    late = {**stored.extra, "snoozed_until": "2027-01-20T12:00:00Z"}
    kit["store"][loop] = replace(stored, extra=late)
    out = R.follow_issue(
        "me/r#1", NOW + timedelta(days=2), move="earlier", now=NOW, **kit
    )
    assert out["kept"] == [loop] and out["moved"] == []
    assert _aside_until(kit) == "2026-12-07T12:00:00Z"


def test_a_task_left_aside_past_its_reminder_comes_back_when_it_rings():
    from dataclasses import replace

    kit, loop = _snoozed_kit(1)
    stored = kit["store"][loop]
    late = {**stored.extra, "snoozed_until": "2027-01-20T12:00:00Z"}
    kit["store"][loop] = replace(stored, extra=late)
    after = NOW + timedelta(days=1, minutes=1)
    R.tick(now=after, is_closed=Issues(), **kit)
    assert _aside_until(kit, after + timedelta(minutes=1)) is None


def test_a_loop_that_cannot_be_saved_does_not_strand_the_others():
    from dataclasses import replace

    class Stuck(dict):
        stuck = ""

        def __setitem__(self, key, value):
            if key == self.stuck:
                raise OSError("disk full")
            super().__setitem__(key, value)

    kit = dict(store=Stuck(), deliver=FakeDelivery(), settings=SETTINGS)
    R.snooze_task("me/r#1", for_="1d", is_closed=Issues(), now=NOW, **kit)
    (first,) = kit["store"]
    stored = kit["store"][first]
    late = {**stored.extra, "snoozed_until": "2027-01-20T12:00:00Z"}
    kit["store"][first] = replace(stored, extra=late)
    far = R.remind(
        "look", issue="me/r#1", in_="20d", is_closed=Issues(), now=NOW, **kit
    )
    kit["store"].stuck = first
    out = R.follow_issue(
        "me/r#1", NOW + timedelta(days=2), move="earlier", now=NOW, **kit
    )
    assert out["moved"] == [far["id"]] and "disk full" in out["failed"][first]
    assert first not in out["kept"]
