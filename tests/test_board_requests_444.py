"""#444: a run-plan request whose plans are all out of date says so on the board."""

import json
import shutil
import subprocess

import pytest

from openloops import board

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
