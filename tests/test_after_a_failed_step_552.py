"""After a failed step only a clear yes goes on (#552)."""

from __future__ import annotations

import os
import sys
import time

import pytest

from openloops import runbook_run as rr
from openloops.runbook import Plan, Step

from terminal import Terminal
from test_runbook import MADE, NOW, FakeRunner, _closes, _store

FIRST_FAILS = {"touch a": (1, "boom")}


def _run(steps, tmp_path, *answers, discussed=(), **kw):
    """The commands that ran, the questions asked and the results, after ``touch a`` fails."""
    plan, store = Plan("p", MADE, steps=steps), _store(tmp_path)
    rr.approve(plan, via="terminal", discussed=discussed, store=store, now=NOW)
    runner, asked, replies = FakeRunner(FIRST_FAILS), [], iter(answers)

    def ask(prompt):
        asked.append(prompt)
        return next(replies)

    report = rr.run_plan(
        plan,
        store=store,
        runner=runner,
        close=_closes()[1],
        tty=True,
        ask=ask,
        now=NOW,
        **kw,
    )
    return runner.ran, asked, [r["result"] for r in report["steps"]]


def _steps(*commands, **kw):
    return [
        Step(f"s{n}", f"o/r#{n}", c, close=False, **kw)
        for n, c in enumerate(commands, 1)
    ]


STOPS = ["no", "n", "N", "No.", "q", "quit", "stop", "wait", "yes?", "ye", "s2", None]


@pytest.mark.parametrize("answer", STOPS)
def test_anything_but_a_clear_yes_stops_after_a_failed_step(tmp_path, answer):
    ran, asked, results = _run(
        _steps("touch a", "touch b", "touch c"), tmp_path, answer
    )
    assert ran == ["touch a"] and len(asked) == 1
    assert results == ["failed", "held", "held"]


@pytest.mark.parametrize("answer", ["", "  ", "y", "yes", "YES ", "go"])
def test_enter_or_a_clear_yes_goes_on(tmp_path, answer):
    ran, _, results = _run(_steps("touch a", "touch b"), tmp_path, answer)
    assert ran == ["touch a", "touch b"] and results == ["failed", "ok"]


@pytest.mark.parametrize("answer", ["", "y", "yes", *STOPS])
@pytest.mark.parametrize("last", ["npm publish", "rm -rf ~/x"])
def test_before_a_step_with_no_undo_only_a_typed_go_goes_on(tmp_path, last, answer):
    steps = _steps("touch a", "touch b", last, interactive=True)
    ran, (question,), results = _run(steps, tmp_path, answer, discussed=["s3"])
    assert ran == ["touch a"] and results == ["failed", "held", "held"]
    assert "Type go" in question and "s3" in question  # and which step is the reason


def test_a_typed_go_goes_on_before_a_step_with_no_undo(tmp_path):
    steps = _steps("touch a", "npm publish", interactive=True)
    ran, _, _ = _run(steps, tmp_path, " Go ")
    assert ran == ["touch a", "npm publish"]


def test_the_reviewers_word_that_there_is_no_undo_counts_too(tmp_path):
    steps = _steps("touch a", "touch b")
    steps[1].review = {
        "level": "show",
        "undo": "It cannot be undone",
        "stakes": {"undo": "easy"},
    }
    assert _run(steps, tmp_path, "")[0] == ["touch a"]


def test_a_step_held_by_name_asks_for_a_go_whatever_its_undo(tmp_path):
    steps = _steps("touch a", "touch b")
    steps[1].review = {"level": "discuss", "stakes": {"undo": "easy"}}
    ran, (question,), _ = _run(steps, tmp_path, "yes", discussed=["s2"])
    assert ran == ["touch a"] and "Type go" in question


def test_a_step_done_in_an_earlier_run_asks_for_no_go(tmp_path):
    steps = _steps("touch a", "npm publish", "touch c", interactive=True)
    assert _run(steps, tmp_path, "go")[0] == ["touch a", "npm publish", "touch c"]
    steps[2].after = ["s2"]  # another plan, so nothing of it ran
    assert _run(steps, tmp_path, "go")[0] == ["touch a", "npm publish", "touch c"]
    ran, asked, results = _run(steps, tmp_path, "")
    assert ran == ["touch a"] and asked == []  # the rest is done: nothing to go on to
    assert results == ["failed", "done-earlier", "done-earlier"]


def test_what_waits_on_the_failed_step_is_not_asked_about(tmp_path):
    steps = _steps("touch a", "npm publish", "touch c", "touch d", interactive=True)
    steps[1].after, steps[2].after = ["s1"], ["s2"]
    ran, (question,), results = _run(steps, tmp_path, "")
    assert "go on to s4" in question and "Type go" not in question
    assert ran == ["touch a", "touch d"]
    assert results == ["failed", "skipped", "skipped", "ok"]


@pytest.mark.parametrize("error", [RuntimeError, KeyboardInterrupt, EOFError])
def test_a_question_that_cannot_be_asked_stops_and_the_report_is_kept(tmp_path, error):
    plan, store = Plan("p", MADE, steps=_steps("touch a", "touch b")), _store(tmp_path)
    rr.approve(plan, via="terminal", store=store, now=NOW)

    def ask(question):
        raise error

    runner = FakeRunner(FIRST_FAILS)
    rr.run_plan(
        plan, store=store, runner=runner, close=_closes()[1], ask=ask, tty=True, now=NOW
    )
    assert runner.ran == ["touch a"]
    assert [k for k in store if k.startswith("reports/")]


def test_with_tty_and_no_terminal_to_answer_from_a_failure_stops(monkeypatch):
    from openloops import __main__ as cli

    seen = {}
    monkeypatch.setattr(cli.tools, "runbook_run", lambda plan, **kw: seen.update(kw))
    monkeypatch.setattr(cli.sys, "stdin", open(os.devnull))
    cli.runbook_run("p", tty=True, json_out=True)
    assert not rr.goes_on(seen["ask"]("s1 failed."))
    cli.runbook_run("p", json_out=True)
    assert seen["ask"] is None  # an unattended run holds what waits on the failed step


def test_a_step_with_no_undo_that_this_run_leaves_alone_asks_for_no_go(tmp_path):
    steps = _steps("touch a", "touch b", "npm publish", interactive=True)
    ran, (question,), _ = _run(steps, tmp_path, "", only=["s1", "s2"])
    assert ran == ["touch a", "touch b"] and "Type go" not in question


# --- at a real terminal ----------------------------------------------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="a pty and bash (POSIX only)")
@pytest.mark.parametrize(
    "keys, second",
    [
        (b"\r", "ok"),
        (b"yes\r", "ok"),
        (b"no\r", "held"),
        (b"n\r", "held"),
        (b"huh\r", "held"),
        (b"no\ryes\r", "held"),  # several lines pasted: the first is the answer
        (b"\xff\xfe\r", "held"),  # keys that are no text
        (b"\x04", "held"),  # the end of the input
        (b"\x03", "held"),  # Ctrl-C
    ],
)
def test_each_answer_at_a_real_terminal(tmp_path, monkeypatch, keys, second):
    monkeypatch.setenv("PYTHONIOENCODING", "utf-8:strict")
    with Terminal(_source(tmp_path, "false")) as terminal:
        terminal.until("s1 failed.")
        terminal.until(" > ")
        terminal.type(keys)
        if keys == b"\x03":
            # a Ctrl-C between the prompt and the read is only acted on at the next key
            end = time.monotonic() + 2
            while "END" not in terminal.shown and time.monotonic() < end:
                terminal.read(0.1)
            if "END" not in terminal.shown:
                terminal.type(b"\r")
        shown = terminal.until(" END")
        assert terminal.finish() == 0
    assert f"VERDICT failed {second} END" in shown
    assert (tmp_path / "ran").exists() == (second == "ok")


@pytest.mark.skipif(sys.platform == "win32", reason="a pty and bash (POSIX only)")
def test_an_enter_pressed_before_the_question_is_no_answer_to_it(tmp_path):
    with Terminal(_source(tmp_path, "sleep 2; false")) as terminal:
        terminal.until("━━ s1 (1 of 2)")
        terminal.type(b"\r\r")  # while it runs
        terminal.until("s1 failed.")
        terminal.until(" > ")
        terminal.type(b"no\r")
        shown = terminal.until(" END")
        assert terminal.finish() == 0
    assert "VERDICT failed held END" in shown and not (tmp_path / "ran").exists()


def _source(tmp_path, first):
    return f"""
from pathlib import Path
from openloops.__main__ import _ask, _say
from openloops.runbook import Plan, Step
from openloops.runbook_run import approve, run_plan
from test_runbook import MADE, NOW, _closes, _store

tmp = Path({str(tmp_path)!r})
plan = Plan("p", MADE, steps=[
    Step("s1", "o/r#1", {first!r}, close=False),
    Step("s2", "o/r#2", f"touch {{tmp}}/ran", close=False),
])
store = _store(tmp)
approve(plan, via="terminal", store=store, now=NOW)
report = run_plan(plan, store=store, close=_closes()[1], tty=True, say=_say, ask=_ask,
                  now=NOW, log_dir=tmp / "logs")
print("\\nVERDICT", *[r["result"] for r in report["steps"]], "END", flush=True)
"""


def test_a_yes_typed_before_the_question_is_dropped(monkeypatch):
    from openloops import __main__ as cli

    order = []
    monkeypatch.setattr(rr, "flush_stdin", lambda: order.append("flush"))
    monkeypatch.setattr("builtins.input", lambda *a: order.append("ask") or "no")
    cli._terminal_yes({"plan": "p", "hash": "0" * 64}, what="it")
    assert order == ["flush", "ask"]


def test_keys_that_are_no_text_are_a_no(monkeypatch):
    from openloops import __main__ as cli

    def undecodable(prompt):
        raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")

    monkeypatch.setattr("builtins.input", undecodable)
    assert not rr.goes_on(cli._ask("s1 failed."))
