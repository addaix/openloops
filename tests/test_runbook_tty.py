"""A run at the owner's terminal: each step announced, each result said, no silent run-on."""

from __future__ import annotations

import json
import sys

import pytest

from openloops.runbook import Plan, Step
from openloops.runbook_run import approve, run_plan, shell_runner

from terminal import Terminal
from test_runbook import MADE, NOW, FakeRunner, _closes, _store


class TimedRunner(FakeRunner):
    """Records the time limit each command was given."""

    def __init__(self, results=None):
        super().__init__(results)
        self.limits = {}

    def __call__(self, command, *, cwd, timeout, tty, log_path):
        self.limits[command] = timeout
        return super().__call__(
            command, cwd=cwd, timeout=timeout, tty=tty, log_path=log_path
        )


def _paste_plan():
    return Plan(
        "p",
        MADE,
        steps=[
            Step(
                "t09",
                "o/r#1",
                "paste-gh",
                interactive=True,
                close=False,
                timeout=1800,
                note="Make a classic GitHub token (scopes repo, read:org), then paste it.",
            ),
            Step("t10", "o/r#2", "paste-pypi", interactive=True, close=False),
            Step("t11", "o/r#3", "echo plain", close=False, timeout=60),
        ],
    )


def _run(plan, tmp_path, runner, *, answers=(), tty=True):
    store = _store(tmp_path)
    approve(plan, via="terminal", store=store, now=NOW)
    said, asked = [], []
    replies = iter(answers)

    def ask(prompt):
        asked.append(prompt)
        return next(replies, "")

    report = run_plan(
        plan,
        store=store,
        runner=runner,
        close=_closes()[1],
        tty=tty,
        say=said.append,
        ask=ask,
        now=NOW,
    )
    return report, "\n".join(said), asked


def test_each_step_is_announced_with_its_note_and_its_result_said(tmp_path):
    runner = TimedRunner({"paste-gh": (1, "length 0\nnothing pasted: not set\n")})
    report, said, _ = _run(_paste_plan(), tmp_path, runner)
    assert "━━ t09 (1 of 3) · o/r#1 · needs you at this keyboard" in said
    assert "classic GitHub token (scopes repo, read:org)" in said
    assert "https://github.com/o/r/issues/1" in said
    assert "→ t09 FAILED: exited 1 after: nothing pasted: not set" in said
    assert "→ t10 done" in said and "→ t11 done" in said
    # the result of t09 is said before t10 is announced
    assert said.index("→ t09 FAILED") < said.index("━━ t10")
    assert [r["result"] for r in report["steps"]] == ["failed", "ok", "ok"]


def test_a_step_needing_hands_has_no_time_limit_when_attended(tmp_path):
    runner = TimedRunner()
    _run(_paste_plan(), tmp_path, runner)
    assert runner.limits == {"paste-gh": None, "paste-pypi": None, "echo plain": 60}


def test_unattended_steps_keep_their_own_limit(tmp_path):
    plan = Plan("p", MADE, steps=[Step("s1", "o/r#1", "echo a", timeout=60)])
    runner = TimedRunner()
    _run(plan, tmp_path, runner, tty=False)
    assert runner.limits == {"echo a": 60.0}


def test_a_failed_step_asks_before_going_on_and_q_holds_the_rest(tmp_path):
    runner = TimedRunner({"paste-gh": (None, "\n[ol runbook: stopped after 1800s]\n")})
    report, said, asked = _run(_paste_plan(), tmp_path, runner, answers=["q"])
    assert len(asked) == 1 and "t09 failed. Enter: go on to t10" in asked[0]
    assert "→ t09 FAILED: ran out of time" in said
    assert runner.ran == ["paste-gh"]
    assert [r["result"] for r in report["steps"]] == ["failed", "held", "held"]
    assert report["steps"][1]["why"] == "you stopped the run at t09"


def test_enter_goes_on_after_a_failure(tmp_path):
    runner = TimedRunner({"paste-gh": (1, "")})
    report, _, asked = _run(_paste_plan(), tmp_path, runner, answers=[""])
    assert len(asked) == 1 and runner.ran == ["paste-gh", "paste-pypi", "echo plain"]


def test_held_steps_rerun_with_the_same_approval(tmp_path):
    plan = _paste_plan()
    runner = TimedRunner({"paste-gh": (1, "")})
    _run(plan, tmp_path, runner, answers=["q"])
    store = _store(tmp_path)
    again = FakeRunner()
    report = run_plan(
        plan, store=store, runner=again, close=_closes()[1], tty=True, now=NOW
    )
    assert again.ran == ["paste-gh", "paste-pypi", "echo plain"]
    assert not report["refused"]


@pytest.mark.skipif(sys.platform == "win32", reason="bash only")
def test_the_ctrl_c_of_a_terminal_step_is_its_own_stop(tmp_path, monkeypatch):
    import subprocess

    def interrupted(self, timeout=None):
        raise KeyboardInterrupt

    calls = {"n": 0}
    real_wait = subprocess.Popen.wait

    def wait(self, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            return interrupted(self, timeout)
        return real_wait(self, timeout=timeout)

    monkeypatch.setattr(subprocess.Popen, "wait", wait)
    status, out = shell_runner(
        "sleep 30", cwd=None, timeout=None, tty=True, log_path=tmp_path / "s.log"
    )
    assert status is None and "stopped by you (Ctrl-C)" in out


# --------------------------------------------------------------------------------
# On a real terminal (a pty standing in for the owner's): what broke on 2026-12-04.

_posix_terminal = pytest.mark.skipif(
    sys.platform == "win32", reason="a pty and bash (POSIX only)"
)


@_posix_terminal
def test_a_pasted_secret_reaches_the_step_even_after_a_step_was_stopped(tmp_path):
    source = f"""
from pathlib import Path
from openloops.runbook import Step
from openloops.runbook_run import run_step

logs = Path({str(tmp_path)!r})
stuck = Step("a", "o/r#1", "read -rs -p 'A: ' T", interactive=True)
paste = Step(
    "b", "o/r#2", 'read -rs -p "B: " T; echo " (B length ${{#T}})"', interactive=True
)
run_step(stuck, tty=True, attended_timeout=1, log_path=logs / "a.log")
row = run_step(paste, tty=True, attended_timeout=30, log_path=logs / "b.log")
print(f"\\nVERDICT ok={{row['ok']}}.", flush=True)
"""
    with Terminal(source) as terminal:
        terminal.until("B: ")
        terminal.type(b"secret123\r")
        shown = terminal.until("VERDICT ok=True.")
        assert terminal.finish() == 0
    assert "(B length 9)" in shown and "secret123" not in shown


@_posix_terminal
def test_ctrl_c_at_a_paste_step_stops_the_run_and_keeps_the_report(tmp_path):
    source = f"""
import json
from pathlib import Path
from openloops.runbook import Plan, Step
from openloops.runbook_run import approve, run_plan
from test_runbook import MADE, NOW, _closes, _store

tmp = Path({str(tmp_path)!r})
plan = Plan("p", MADE, steps=[
    Step("a", "o/r#1", "read -rs -p 'A: ' T", interactive=True, close=False),
    Step("b", "o/r#2", "echo never", interactive=True, close=False),
])
store = _store(tmp)
approve(plan, via="terminal", store=store, now=NOW)
report = run_plan(
    plan, store=store, close=_closes()[1], tty=True, now=NOW, log_dir=tmp / "logs"
)
rows = [(r["step"], r["result"], r.get("why", "")) for r in report["steps"]]
print("\\nVERDICT " + json.dumps(rows) + " END", flush=True)
"""
    with Terminal(source) as terminal:
        terminal.until("A: ")
        terminal.type(b"\x03")
        shown = terminal.until(" END")
        assert terminal.finish() == 0
    before, verdict = shown.split(" END")[0].split("VERDICT ", 1)
    assert json.loads(verdict) == [
        ["a", "failed", "you stopped it (Ctrl-C)"],
        ["b", "held", "you stopped the run at a"],
    ]
    assert "never" not in before
    assert any(k.startswith("reports/p-") for k in _store(tmp_path))
