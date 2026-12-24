"""#444: a run-plan request whose plans are all out of date says so on the board."""

import json
import shutil
import subprocess

import pytest

from openloops import board
from openloops.receiver_tick import plan_receipts

PAGE = (board.board_dir() / "index.html").read_text(encoding="utf-8")


def _function(name: str) -> str:
    start = PAGE.index(f"function {name}(")
    return PAGE[start : PAGE.index("\n}\n", start) + 3]


def _state(receipt: dict) -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed: the behaviour check needs it")
    script = (
        f"const server = {{ receipts: {{ e1: {json.dumps(receipt)} }} }};\n"
        "const receiverState = () => ({ down: false }), span = x => x, "
        "PLANNING_SLOW_H = 3, SESSION = 's';\n"
        + _function("requestState")
        + "\nconsole.log(JSON.stringify(requestState("
        "{ id: 'e1', createdAt: '2026-12-01T00:00:00Z' })));"
    )
    done = subprocess.run(
        [node, "-e", script], capture_output=True, encoding="utf-8", timeout=30
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_a_request_with_only_stale_plans_asks_to_be_made_again():
    got = _state({"status": "stale", "result": {"plans": [{"state": "stale"}]}})
    assert got["say"] == "Out of date: ask for it again"
    assert got["needsYou"] is True
    assert got["live"] is False  # its tasks can be asked for again


def test_a_ready_request_still_asks_for_the_approval():
    got = _state({"status": "ready", "result": {"plans": [{"state": "waiting"}]}})
    assert (got["say"], got["live"]) == ("Plan ready: approve it", True)


def _status(*plans):
    event = {
        "action": "runbook",
        "task_ids": ["o/r#1", "o/r#2"],
        "createdAt": "2026-12-01T00:00:00Z",
    }
    new = plan_receipts({"e1": event}, {"e1": {"status": "dispatched"}}, plans)
    return new["e1"]["status"]


def _row(plan, state, *issues, created="2026-12-02T00:00:00Z"):
    return {"plan": plan, "state": state, "issues": list(issues), "created": created}


def test_a_request_with_a_part_left_undone_does_not_read_ran():
    auto = _row("p-auto", "ran", "o/r#1")
    assert _status(auto, _row("p", "stale", "o/r#1", "o/r#2")) == "stale"
    assert _status(auto, _row("p-terminal", "stale", "o/r#2")) == "stale"
    assert _status(auto, _row("p-terminal", "stale", "o/r#1")) == "stale"
    assert _status(auto, _row("p-terminal", "ran", "o/r#2")) == "ran"


def test_a_stale_plan_whose_work_was_done_since_does_not_hold_a_request():
    done = _row("q", "ran", "o/r#1", "o/r#2", created="2026-12-20T00:00:00Z")
    assert _status(_row("p", "stale", "o/r#1", "o/r#2"), done) == "ran"
