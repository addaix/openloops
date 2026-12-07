"""The blocking-task nudge (ADR-015 §5): counts only, one at a time, withdrawn when done.

Every item is invented; the two reads and the loops are fakes.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from openloops import block_nudge

NOW = datetime(2026, 12, 6, 8, 0, tzinfo=timezone.utc)


class Loops:
    def __init__(self, existing=()):
        self.rows = list(existing)
        self.made, self.closed = [], []

    def loops(self, state="all"):
        return {"loops": self.rows}

    def remind(self, title, **kw):
        self.made.append((title, kw))
        return {"id": f"L{len(self.made)}"}

    def done(self, loop_id, **kw):
        self.closed.append((loop_id, kw))


def _task(n, age=1.0, state="open"):
    return {"repo": "o/r", "number": n, "age_days": age, "state": state}


def _run(edges, tasks, loops):
    return block_nudge.nudge(
        edges=lambda **kw: edges,
        owed_rows=lambda **kw: tasks,
        loops_api=loops,
        now=NOW,
    )


def _pending(created_hours_ago=30, remind_in_hours=2):
    return {
        "id": "P1",
        "state": "submitted",
        "source": {"ref": block_nudge.NUDGE_SOURCE},
        "remind_at": (NOW + timedelta(hours=remind_in_hours)).isoformat(),
        "created": (NOW - timedelta(hours=created_hours_ago)).isoformat(),
    }


def test_a_task_that_blocks_nothing_makes_no_push():
    loops = Loops()
    report = _run({}, [_task(1)], loops)
    assert loops.made == [] and report["tasks"] == 0


def test_a_blocker_that_is_not_an_open_manual_task_makes_no_push():
    loops = Loops()
    _run({"o/r#9": ["o/other#4"]}, [_task(1)], loops)
    assert loops.made == []


def test_blocking_tasks_make_one_push_that_counts_and_names_nothing():
    loops = Loops()
    report = _run(
        {"o/r#9": ["o/r#1", "o/r#2"], "o/r#8": ["o/r#1"]},
        [_task(1, age=4.2), _task(2)],
        loops,
    )
    ((title, kw),) = loops.made
    assert title == "2 tasks block 2 issues, oldest 4d"
    assert "o/r" not in title and kw["daily_cap"] == 1 and kw["reveal"] is True
    assert (report["tasks"], report["blocked"], report["made"]) == (2, 2, "L1")


def test_at_most_one_reminder_is_pending_and_one_a_day():
    pending = Loops([_pending()])
    _run({"o/r#9": ["o/r#1"]}, [_task(1)], pending)
    assert pending.made == []  # one is still to come
    fired_today = Loops([{**_pending(created_hours_ago=2), "remind_at": None}])
    _run({"o/r#9": ["o/r#1"]}, [_task(1)], fired_today)
    assert fired_today.made == []  # one was made in the last day


def test_closing_the_last_blocking_task_cancels_the_pending_reminder():
    loops = Loops([_pending()])
    report = _run({"o/r#9": ["o/r#1"]}, [_task(1, state="closed")], loops)
    assert report["closed"] == ["P1"] and loops.made == []
    assert loops.closed[0][1]["only_source"] == block_nudge.NUDGE_SOURCE


def test_an_unreadable_graph_changes_nothing():
    loops = Loops([_pending()])
    report = block_nudge.nudge(
        edges=lambda **kw: None, owed_rows=lambda **kw: [], loops_api=loops, now=NOW
    )
    assert report["unread"] and loops.closed == [] and loops.made == []


def test_an_unknown_edge_is_not_a_block():
    assert block_nudge.blocking({"o/r#9": None}, {"o/r#1": 1.0}) == ([], [])


def test_a_task_with_a_verify_line_counts_when_the_checks_are_not_run():
    """`owed(verify=False)` marks a task with a Verify line `unknown`: it is still owed,
    and it blocks (#182). Only a discharged task does not."""
    loops = Loops()
    report = _run(
        {"o/r#9": ["o/r#1"], "o/r#8": ["o/r#2"]},
        [_task(1, state="unknown"), _task(2, state="discharged")],
        loops,
    )
    assert report["tasks"] == 1 and report["blocked"] == 1 and len(loops.made) == 1


def test_tasks_that_could_not_be_listed_change_nothing():
    """A failed GitHub read (`listed: False`, no rows) is not "nothing is blocked": the
    pending reminder stays (#182)."""
    loops = Loops([_pending()])
    report = _run({"o/r#9": ["o/r#1"]}, {"listed": False, "rows": []}, loops)
    assert report["unread"] and loops.closed == [] and loops.made == []


def test_a_blocks_line_counts_when_github_has_no_edge_and_the_issue_is_open():
    loops = Loops()
    tasks = [{**_task(1), "blocks": ("o/r#9", "o/r#10", "o/r#11")}]
    states = {
        "o/r#9": {"state": "open"},
        "o/r#10": {"state": "closed"},
        "o/r#11": {"state": "open", "pull_request": True},
    }

    def issue(ref):
        if ref not in states:
            raise RuntimeError("404")
        return states[ref]

    report = block_nudge.nudge(
        edges=lambda **kw: {}, owed_rows=lambda **kw: tasks, loops_api=loops,
        now=NOW, issue_source=issue,
    )  # fmt: skip
    assert (report["tasks"], report["blocked"]) == (1, 1)
    assert [t for t, _ in loops.made] == ["1 task block 1 issue, oldest 1d"]


def test_a_blocks_line_never_overrides_an_edge_github_has():
    tasks = [{**_task(1), "blocks": ("o/r#9",)}]
    asked = []
    block_nudge.nudge(
        edges=lambda **kw: {"o/r#9": ["o/r#1"]}, owed_rows=lambda **kw: tasks,
        loops_api=Loops(), now=NOW, issue_source=lambda ref: asked.append(ref) or {"state": "open"},
    )  # fmt: skip
    assert (
        asked == []
    )  # GitHub already has that edge: the line's ref is not asked about


def test_a_failed_blocks_line_read_changes_nothing_and_reads_each_ref_once():
    loops = Loops([_pending()])
    tasks = [{**_task(1), "blocks": ("o/r#9",)}, {**_task(2), "blocks": ("O/R#9",)}]

    def boom(ref):
        raise RuntimeError("rate limited")

    report = block_nudge.nudge(
        edges=lambda **kw: {}, owed_rows=lambda **kw: tasks, loops_api=loops,
        now=NOW, issue_source=boom,
    )  # fmt: skip
    assert report["unread"] is True and loops.closed == [] and loops.made == []

    asked = []
    ok = block_nudge.nudge(
        edges=lambda **kw: {}, owed_rows=lambda **kw: tasks, loops_api=Loops(),
        now=NOW, issue_source=lambda ref: asked.append(ref) or {"state": "open"},
    )  # fmt: skip
    assert (
        ok["tasks"] == 2 and ok["blocked"] == 1 and len(asked) == 2
    )  # o/r#9 and O/R#9
