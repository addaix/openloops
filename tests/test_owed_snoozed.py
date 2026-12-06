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
        {"me/r#1": "2026-12-07T12:00:00Z"}, [_issue(1, verify="true")], passing={"true"}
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
    assert "until 2026-12-07T12:00  Me/r#1" in text and "(nothing owed)" in text
