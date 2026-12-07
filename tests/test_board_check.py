"""The board's check action (#263, ADR-021): a card asks, the receiver dispatches the fixed brief."""

from datetime import datetime, timezone

from openloops import board, tasks
from openloops.tasks import Task, with_checks

AT = datetime(2026, 12, 7, 10, tzinfo=timezone.utc)


def _page():
    return (board.board_dir() / "index.html").read_text(encoding="utf-8")


def _receiver():
    return (
        board.board_dir().parent / "skills/openloops-phone-board/references/receiver.md"
    ).read_text(encoding="utf-8")


def test_a_manual_task_card_has_a_check_button_and_shows_its_last_check():
    page = _page()
    assert 'act(t, "check")' in page and '"Check it"' in page
    assert "t.manual_task && !isOn" in page
    assert "Last checked" in page and "Never checked" in page
    assert "still-needed" in page  # the verdict wording table


def test_the_receiver_dispatches_only_the_fixed_brief_and_never_writes():
    ref = _receiver()
    row = next(line for line in ref.splitlines() if line.startswith("| `check`"))
    assert "ol check-brief" in row and "never from the event" in row
    assert "no comment, no close, no edit" in row
    assert "ol last-check" in row


def test_task_fields_keep_a_check_and_drop_a_bad_verdict():
    good = Task.from_mapping(
        {
            "url": "https://github.com/a/b/issues/1",
            "checked_at": AT.isoformat(),
            "verdict": "done",
        }
    )
    assert good.verdict == "done" and good.checked_at
    bad = Task.from_mapping(
        {
            "url": "https://github.com/a/b/issues/1",
            "checked_at": AT.isoformat(),
            "verdict": "close it now",
        }
    )
    assert bad.verdict is None
    # a verdict with no time is not a check
    assert (
        Task.from_mapping(
            {"url": "https://github.com/a/b/issues/1", "verdict": "done"}
        ).verdict
        is None
    )


def test_with_checks_marks_manual_tasks_only_and_a_failed_read_changes_nothing():
    cands = [
        {"id": "a/b#1", "manual_task": True},
        {"id": "a/b#2", "manual_task": False},
    ]
    found = lambda owners: {
        "a/b#1": {"verdict": "done", "at": AT},
        "a/b#2": {"verdict": "done", "at": AT},
    }
    got = with_checks(cands, owners=["a"], read=found)
    assert got[0]["verdict"] == "done" and "verdict" not in got[1]

    def broken(owners):
        raise LookupError("gh down")

    assert with_checks(cands, owners=["a"], read=broken) == cands


def test_a_brief_never_sets_a_check_and_the_earlier_reading_stays():
    gathered = {
        "id": "a/b#1",
        "url": "https://github.com/a/b/issues/1",
        "manual_task": True,
        "checked_at": AT.isoformat(),
        "verdict": "done",
    }
    brief = {
        "id": "a/b#1",
        "url": "https://github.com/a/b/issues/1",
        "verdict": "needs-edit",
    }
    merged = tasks.merge_records([gathered], [brief], briefs=[1])
    assert merged[0]["verdict"] == "done"
