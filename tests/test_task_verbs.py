"""`ol done` / `ol snooze` on a manual task (ADR-015 §1-2): the check decides, one loop per task."""

from datetime import datetime, timedelta, timezone

import pytest

from openloops import closer, tools
from openloops import remind as R

from test_remind import FakeDelivery
from test_remind_until_done import SETTINGS, Issues
from test_runbook import FakeGh, _issue

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
CHECK = "gh issue view 9"


class Checks:
    """A check runner that passes the commands in ``passing`` and counts its calls."""

    def __init__(self, passing=()):
        self.passing = set(passing)
        self.calls = []

    def __call__(self, command):
        self.calls.append(command)
        return closer.PredicateOutcome(0 if command in self.passing else 1, "")


def _done(gh, checks, *, now=NOW, **kw):
    return closer.task_done(
        "me/r#1",
        gh=gh,
        run_check=checks,
        owners=("me",),
        shared_repos=(),
        now=now,
        **kw,
    )


def _gh(body=f"**Verify:** `{CHECK}`", **kw):
    return FakeGh({"me/r#1": _issue(body, **kw)})


# --------------------------------------------------------------------------------
# closer.task_done


def test_a_passing_check_closes_with_one_comment_and_runs_the_check_once():
    gh, checks = _gh(), Checks({CHECK})
    out = _done(gh, checks)
    assert out["kind"] == "task" and out["action"] == "closed"
    assert gh.issues["me/r#1"]["state"] == "CLOSED"
    assert checks.calls == [CHECK]
    (comment,) = gh.issues["me/r#1"]["comments"]
    assert "Closing: the check passes." in comment
    assert "Ran (owner-approved)" not in comment  # a report, not a run
    assert comment.rstrip().endswith("<!-- ol-close:done-20261206-closed -->")


def test_the_same_report_the_same_day_posts_nothing_new():
    gh, checks = _gh(), Checks({CHECK})
    _done(gh, checks)
    gh.issues["me/r#1"]["state"] = "OPEN"  # reopened by hand
    _done(gh, checks, now=NOW + timedelta(hours=3))
    assert len(gh.issues["me/r#1"]["comments"]) == 1


def test_a_failing_check_marks_attempted_and_a_later_pass_still_says_so():
    gh, checks = _gh(), Checks()
    out = _done(gh, checks)
    assert out["action"] == "attempted"
    assert gh.issues["me/r#1"]["state"] == "OPEN"
    assert {"name": "attempted"} in gh.issues["me/r#1"]["labels"]
    _done(gh, checks)  # repeated: no second comment
    assert len(gh.issues["me/r#1"]["comments"]) == 1

    checks.passing.add(CHECK)
    out = _done(gh, checks)
    assert out["action"] == "closed"
    assert len(gh.issues["me/r#1"]["comments"]) == 2
    assert {"name": "attempted"} not in gh.issues["me/r#1"]["labels"]


def test_a_task_with_no_check_is_left_open_and_nothing_is_written():
    gh, checks = _gh(body="Click the button in the console."), Checks()
    out = _done(gh, checks)
    assert out["action"] == "no-check" and "close it yourself" in out["reason"]
    assert gh.writes == [] and checks.calls == []


@pytest.mark.parametrize(
    "issue_kw",
    [{"labels": ()}, {"author": "someone-else"}, {"state": "CLOSED"}],
    ids=["not-a-manual-task", "not-mine", "closed"],
)
def test_a_refused_task_gets_nothing_written(issue_kw):
    gh, checks = _gh(**issue_kw), Checks({CHECK})
    out = _done(gh, checks)
    assert out["action"] == "refused" and gh.writes == []


def test_a_dry_run_decides_and_writes_nothing():
    gh, checks = _gh(), Checks({CHECK})
    out = _done(gh, checks, dry_run=True)
    assert out["action"] == "closed" and gh.writes == []
    assert gh.issues["me/r#1"]["state"] == "OPEN"


# --------------------------------------------------------------------------------
# remind.snooze_task


def _kit():
    return dict(store={}, deliver=FakeDelivery(), settings=SETTINGS)


def test_a_snoozed_task_is_one_loop_sourced_from_the_issue():
    kit, issues = _kit(), Issues()
    at = NOW + timedelta(days=1)
    made = R.snooze_task("me/r/1", until=at, is_closed=issues, now=NOW, **kit)
    assert made["task"] == "me/r#1"
    loop = kit["store"][made["id"]]
    assert loop.source == {"ref": "me/r#1", "kind": "issue"}
    assert loop.done_when == {"issue": "me/r#1"} and loop.repeat
    assert loop.remind_at == "2026-12-07T12:00:00Z"

    again = R.snooze_task(
        "https://github.com/me/r/issues/1",
        for_="3d",
        is_closed=issues,
        now=NOW,
        **kit,
    )
    assert again["id"] == made["id"] and len(kit["store"]) == 1
    assert kit["store"][made["id"]].remind_at == "2026-12-09T12:00:00Z"


def test_a_closed_task_cannot_be_snoozed():
    with pytest.raises(ValueError, match="already closed"):
        R.snooze_task(
            "me/r#1", for_="1d", is_closed=Issues(closed=True), now=NOW, **_kit()
        )


# --------------------------------------------------------------------------------
# tools: routing, and the surfaces limited to their own reminders


def test_tools_done_routes_a_task_to_the_closer(monkeypatch):
    seen = []
    monkeypatch.setattr(
        closer,
        "task_done",
        lambda ref, **kw: seen.append((ref, kw)) or {"kind": "task", "action": "open"},
    )
    assert tools.done("me/r#1", dry_run=True)["kind"] == "task"
    assert seen == [("me/r#1", {"dry_run": True})]


@pytest.mark.parametrize("verb", ["done", "snooze"])
def test_a_surface_limited_to_its_own_reminders_cannot_touch_a_task(verb):
    kw = {"when": "1d"} if verb == "snooze" else {}
    with pytest.raises(ValueError, match="manual task"):
        getattr(tools, verb)("me/r#1", only_source="claude-ai", **kw)


def test_a_note_or_dry_run_on_the_wrong_kind_is_refused():
    with pytest.raises(ValueError, match="--note is for a loop"):
        tools.done("me/r#1", note="x")
    with pytest.raises(ValueError, match="--dry-run is for a manual task"):
        tools.done("loop-20261206-ab12cd", dry_run=True)
