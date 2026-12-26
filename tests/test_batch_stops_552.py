"""After a failed step only a clear yes goes on, and a batch holds no step that needs a yes
of its own (#552)."""

from __future__ import annotations

import os
import sys
from dataclasses import replace

import pytest

from openloops import runbook_run as rr
from openloops import tools
from openloops.obligations import PredicateOutcome
from openloops.runbook import Plan, Step

from terminal import Terminal
from test_runbook import MADE, NOW, FakeGh, FakeRunner, _closes, _issue, _store
from test_runbook_issue import QUIET, _batch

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


# --- a batch holds no step that needs a yes of its own ---------------------------------

LOOSE = "touch /nonexistent/loose"


def _reviewer(marked, calls=None):
    """Marks ``discuss`` each step whose issue or command is in *marked*."""

    def review(plan, facts):
        if calls is not None:
            calls.append([s.id for s in plan.steps])
        return [
            {
                "id": s.id,
                "level": "discuss" if {s.issue, s.command} & set(marked) else "show",
                "undo": "rebuild",
                "reasons": ["it makes the site public"],
            }
            for s in plan.steps
        ]

    return review


def _three():
    return FakeGh(
        {f"me/r#{n}": _issue(QUIET.replace("quiet", f"q{n}")) for n in (1, 2, 3)}
    )


REFS = ["me/r#1", "me/r#2", "me/r#3"]


def _saved(tmp_path):
    return [k for k in rr.runbooks_store(str(tmp_path)) if k.startswith("plans/")]


def test_one_yes_to_a_batch_runs_none_of_its_discuss_steps(tmp_path):
    calls = []
    row = _batch(_three(), tmp_path, REFS, reviewer=_reviewer(["me/r#2"], calls))
    assert [i["issue"] for i in row["issues"]] == ["me/r#1", "me/r#3"]
    (left,) = row["skipped"]
    assert left["issue"] == "me/r#2" and "yes of its own" in left["why"]
    assert "it makes the site public" in left["why"]
    assert "ol runbook-issue me/r#2" in left["why"]  # how to run it alone
    assert row["discuss"] == [] and "--discussed" not in row["run_line"]
    assert len(calls) == 1  # what stays was judged already: not asked twice

    runner = FakeRunner({})
    store = rr.runbooks_store(str(tmp_path))
    rr.approve(rr.load_plan(row["plan"], store=store), via="terminal", store=store)
    rr.run_plan(
        rr.load_plan(row["plan"], store=store),
        store=store,
        runner=runner,
        run_check=lambda c: rr.PredicateOutcome(1, ""),
        close=_closes()[1],
    )
    assert runner.ran == ["touch /nonexistent/q1", "touch /nonexistent/q3"]


def test_the_smaller_batch_is_the_batch_of_what_stays(tmp_path):
    """Its own id, hash and reviews: the same as if the task had never been in it."""
    cut = _batch(_three(), tmp_path, REFS, reviewer=_reviewer(["me/r#2"]))
    alone = _batch(_three(), tmp_path, ["me/r#1", "me/r#3"], reviewer=_reviewer([]))
    assert (cut["plan"], cut["hash"]) == (alone["plan"], alone["hash"])
    assert cut["steps"] == alone["steps"]
    assert _saved(tmp_path) == [f"plans/{cut['plan']}.json"]  # never the larger one


def test_a_command_with_no_issue_that_needs_its_own_yes_is_left_out_too(tmp_path):
    row = _batch(
        _three(), tmp_path, ["me/r#1"], reviewer=_reviewer([LOOSE]), also=[LOOSE]
    )
    assert [s["id"] for s in row["steps"]] == ["i1.s1"]
    (left,) = row["skipped"]
    assert left["command"] == LOOSE and "yes of its own" in left["why"]


def test_the_floor_alone_keeps_such_a_step_out(tmp_path):
    gh = _three()
    gh.issues["me/r#2"] = _issue(QUIET.replace("touch /", "rm -rf /"))
    row = _batch(gh, tmp_path, REFS, review=False)
    assert [i["issue"] for i in row["issues"]] == ["me/r#1", "me/r#3"]
    assert "deletes files" in row["skipped"][0]["why"]


def test_a_step_that_cannot_be_undone_is_left_out_whatever_its_level(tmp_path):
    gh = _three()
    gh.issues["me/r#2"] = _issue(
        QUIET.replace("touch /nonexistent/quiet", "npm publish")
    )
    for kw in ({"review": False}, {"reviewer": _reviewer([])}):
        row = _batch(gh, tmp_path, REFS, **kw)
        assert [i["issue"] for i in row["issues"]] == ["me/r#1", "me/r#3"]
        assert "publi" in row["skipped"][0]["why"]


def test_the_reason_is_of_who_held_the_step(tmp_path):
    gh = _three()
    gh.issues["me/r#2"] = _issue(QUIET.replace("touch /", "rm -rf /"))
    (left,) = _batch(gh, tmp_path, REFS, reviewer=_reviewer([]))["skipped"]
    assert "deletes files" in left["why"] and "makes the site" not in left["why"]


def test_one_held_step_keeps_its_whole_task_out(tmp_path):
    two = QUIET + "```bash\ntouch /nonexistent/second\n```\n"
    gh = FakeGh({"me/r#1": _issue(two), "me/r#3": _issue(QUIET)})
    row = _batch(
        gh,
        tmp_path,
        ["me/r#1", "me/r#3"],
        reviewer=_reviewer(["touch /nonexistent/second"]),
    )
    assert [s["issue"] for s in row["steps"]] == ["me/r#3"]
    assert row["skipped"][0]["why"].startswith("s2 needs a yes of its own")


def test_a_refused_task_is_not_said_to_run_alone(tmp_path):
    def refuses(plan, facts):
        return [
            {"id": s.id, "level": "refuse", "undo": "x"} for s in plan.steps[:1]
        ] + [{"id": s.id, "level": "show", "undo": "x"} for s in plan.steps[1:]]

    (left,) = _batch(_three(), tmp_path, REFS, reviewer=refuses)["skipped"]
    assert "refused" in left["why"] and "run it alone" not in left["why"]


def test_a_larger_plan_approved_before_does_not_run_any_more(tmp_path):
    store = rr.runbooks_store(str(tmp_path))
    before = _batch(_three(), tmp_path, REFS, reviewer=_reviewer([]))
    rr.approve(rr.load_plan(before["plan"], store=store), via="terminal", store=store)
    now = _batch(_three(), tmp_path, REFS, reviewer=_reviewer(["me/r#2"]))
    assert now["plan"] != before["plan"]
    old = rr.load_plan(before["plan"], store=store)
    runner = FakeRunner({})
    report = rr.run_plan(old, store=store, runner=runner, close=_closes()[1])
    assert report["refused"] and runner.ran == []
    with pytest.raises(ValueError, match="yes by name"):
        rr.approve(old, via="terminal", store=store)


def test_a_batch_of_such_steps_alone_has_nothing_to_run(tmp_path):
    with pytest.raises(ValueError, match="nothing to run: .*yes of its own"):
        _batch(_three(), tmp_path, ["me/r#1"], reviewer=_reviewer(["me/r#1"]))
    assert _saved(tmp_path) == []


def test_one_task_on_its_own_still_runs_on_its_one_yes(tmp_path):
    row = tools.runbook_issue(
        "me/r#1",
        gh=_three(),
        reviewer=_reviewer(["me/r#1"]),
        blockers_of=lambda repo, n: [],
        run_check=lambda c: rr.PredicateOutcome(1, ""),
        help_of=lambda *a, **k: None,
        store=str(tmp_path),
    )
    assert row["discuss"] == ["s1"]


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


def test_a_reviewer_that_judges_a_step_twice_is_not_believed():
    from openloops.runbook_issue import parse_review

    twice = '[{"id": "s1", "level": "discuss"}, {"id": "s1", "level": "show"}]'
    with pytest.raises(ValueError, match="judged a step twice"):
        parse_review(twice, ids=["s1"])


# --- plans saved and run before ----------------------------------------------------------


def _run_saved(plan_id, store):
    runner = FakeRunner({})
    report = rr.run_plan(
        rr.load_plan(plan_id, store=store),
        store=store,
        runner=runner,
        run_check=lambda command: PredicateOutcome(1, ""),
        close=_closes()[1],
    )
    return report["refused"], runner.ran


def _closed(gh):
    gh.issues["me/r#3"]["state"] = "CLOSED"
    return REFS


@pytest.mark.parametrize(
    "then, kw",
    [
        (_closed, {}),  # one task fewer than in the batch approved before
        (lambda gh: REFS[:2], {}),
        (lambda gh: REFS, {"also": ["touch /no/such/loose"]}),
        (lambda gh: REFS[1:2], {}),  # nothing is left to plan
    ],
)
def test_no_batch_approved_before_runs_a_step_that_is_held_now(tmp_path, then, kw):
    gh, store = _three(), rr.runbooks_store(str(tmp_path))
    before = _batch(gh, tmp_path, REFS, reviewer=_reviewer([]))["plan"]
    rr.approve(rr.load_plan(before, store=store), via="terminal", store=store)
    refs = then(gh)
    try:
        _batch(gh, tmp_path, refs, reviewer=_reviewer(["me/r#2"]), **kw)
    except ValueError as exc:
        assert "nothing to run" in str(exc)
    refused, ran = _run_saved(before, store)
    assert "yes by name" in refused and ran == []


def test_a_batch_saved_without_the_rule_is_neither_approved_nor_run(tmp_path):
    store = _store(tmp_path)
    steps = _steps("touch a", "npm publish", interactive=True)
    batch = Plan("batch-0123456789", MADE, steps=steps)
    with pytest.raises(ValueError, match="s2: cannot be undone"):
        rr.approve(batch, via="terminal", store=store, now=NOW)
    rr.approve(
        replace(batch, steps=steps), via="x", discussed=["s2"], store=store, now=NOW
    )
    # an approval from before the rule names nothing
    key = next(k for k in store if k.startswith("approvals/"))
    store[key] = store[key].replace('"s2"', "")
    runner = FakeRunner({})
    report = rr.run_plan(batch, store=store, runner=runner, close=_closes()[1], now=NOW)
    assert "s2: cannot be undone" in report["refused"] and runner.ran == []
    # one task alone, planned with its one yes, is not a batch
    rr.approve(replace(batch, id="me-r-1"), via="terminal", store=store, now=NOW)


def _go(plan_id, store, *, fails=(), **kw):
    """Approve the saved plan, each held step by name, and run it: what ran, the report."""
    plan = rr.load_plan(plan_id, store=store)
    named = [s.id for s in plan.steps if s.level == "discuss"]
    rr.approve(plan, via="terminal", discussed=named, store=store)
    runner = FakeRunner({c: (1, "") for c in fails})
    report = rr.run_plan(
        plan,
        store=store,
        runner=runner,
        run_check=lambda command: PredicateOutcome(1, ""),
        close=_closes()[1],
        **kw,
    )
    return runner.ran, report


def _q(*numbers):
    return [f"touch /nonexistent/q{n}" for n in numbers]


ONCE = "touch /no/such/once"


@pytest.mark.parametrize("closed", [False, True])
def test_what_ran_in_the_larger_batch_does_not_run_again_in_the_smaller(
    tmp_path, closed
):
    gh, store = _three(), rr.runbooks_store(str(tmp_path))
    first = _batch(gh, tmp_path, REFS, reviewer=_reviewer([]), also=[ONCE])["plan"]
    assert _go(first, store, fails=_q(2))[0] == [*_q(1, 2, 3), ONCE]
    if closed:
        gh.issues["me/r#1"]["state"] = "CLOSED"
    now = _batch(gh, tmp_path, REFS, reviewer=_reviewer(["me/r#2"]), also=[ONCE])
    ran, report = _go(now["plan"], store)
    assert ran == [] and {r["result"] for r in report["steps"]} == {"done-earlier"}
    assert "in an earlier run of a batch, on 20" in report["steps"][0]["why"]


def test_what_ran_in_a_smaller_batch_does_not_run_again_in_a_larger(tmp_path):
    gh, store = _three(), rr.runbooks_store(str(tmp_path))
    held = _batch(gh, tmp_path, REFS, reviewer=_reviewer(["me/r#2"]))["plan"]
    assert _go(held, store)[0] == _q(1, 3)
    whole = _batch(gh, tmp_path, REFS, reviewer=_reviewer([]))["plan"]
    assert _go(whole, store)[0] == _q(2)


def test_the_larger_batch_saved_before_runs_only_what_is_left(tmp_path):
    gh, store = _three(), rr.runbooks_store(str(tmp_path))
    before = _batch(gh, tmp_path, REFS, reviewer=_reviewer([]))["plan"]
    now = _batch(gh, tmp_path, REFS, reviewer=_reviewer(["me/r#2"]))["plan"]
    assert _go(now, store)[0] == _q(1, 3)
    assert _go(before, store)[0] == _q(2)  # named in the yes, and never ran


def test_a_task_that_went_half_way_goes_on_from_there(tmp_path):
    gh, store = _three(), rr.runbooks_store(str(tmp_path))
    second = "touch /nonexistent/second"
    gh.issues["me/r#1"] = _issue(
        QUIET.replace("quiet", "q1") + f"```bash\n{second}\n```\n"
    )
    first = _batch(gh, tmp_path, REFS, reviewer=_reviewer([]))["plan"]
    assert second in _go(first, store, fails=[second])[0]
    now = _batch(gh, tmp_path, REFS[:2], reviewer=_reviewer([]))["plan"]
    assert _go(now, store)[0] == [second]


def test_what_failed_or_was_changed_since_runs_in_another_batch(tmp_path):
    gh, store = _three(), rr.runbooks_store(str(tmp_path))
    first = _batch(gh, tmp_path, REFS, reviewer=_reviewer([]))["plan"]
    _go(first, store, fails=_q(1))
    gh.issues["me/r#2"] = _issue(QUIET.replace("quiet", "other"))
    now = _batch(gh, tmp_path, REFS[:2], reviewer=_reviewer([]))["plan"]
    assert _go(now, store)[0] == [*_q(1), "touch /nonexistent/other"]


def test_a_command_with_no_issue_runs_again_beside_other_tasks(tmp_path):
    gh, store = _three(), rr.runbooks_store(str(tmp_path))
    kw = {"reviewer": _reviewer([]), "also": [ONCE]}
    assert _go(_batch(gh, tmp_path, REFS[:1], **kw)["plan"], store)[0][-1] == ONCE
    assert _go(_batch(gh, tmp_path, REFS[1:], **kw)["plan"], store)[0][-1] == ONCE
    assert ONCE not in _go(_batch(gh, tmp_path, REFS[:2], **kw)["plan"], store)[0]


def test_a_dry_run_says_what_another_batch_did(tmp_path):
    gh, store = _three(), rr.runbooks_store(str(tmp_path))
    _go(_batch(gh, tmp_path, REFS, reviewer=_reviewer([]))["plan"], store)
    now = _batch(gh, tmp_path, REFS[:2], reviewer=_reviewer([]))["plan"]
    _, report = _go(now, store, dry_run=True)
    assert [r["result"] for r in report["steps"]] == ["done-earlier"] * 2


def test_a_held_task_that_ran_before_says_so(tmp_path):
    gh, store = _three(), rr.runbooks_store(str(tmp_path))
    _go(_batch(gh, tmp_path, REFS, reviewer=_reviewer([]))["plan"], store)
    (left,) = _batch(gh, tmp_path, REFS, reviewer=_reviewer(["me/r#2"]))["skipped"]
    assert "s1 already ran on 20" in left["why"]


def test_a_batch_report_that_cannot_be_read_stops_the_next_batch(tmp_path):
    gh, store = _three(), rr.runbooks_store(str(tmp_path))
    first = _batch(gh, tmp_path, REFS, reviewer=_reviewer([]))["plan"]
    store[f"reports/{first}-20260101T000000.json"] = "{"
    now = _batch(gh, tmp_path, REFS[:2], reviewer=_reviewer([]))["plan"]
    with pytest.raises(ValueError, match="may say what already ran"):
        _go(now, store)


@pytest.mark.parametrize("spelt", ["me/r#2", "ME/R#2"])
def test_a_task_is_held_in_halves_and_whatever_its_spelling(tmp_path, spelt):
    store = _store(tmp_path)
    ids = {"batch-0123456789-auto": spelt, "batch-0123456789": spelt}
    for plan_id, issue in ids.items():
        steps = [
            Step("s1", issue, "touch a", close=False),
            Step("s2", "", f" {ONCE} ", close=False),
            Step("s3", issue, "touch b", level="refuse", close=False),
            Step("s4", "me/r#1", "touch c", close=False),
        ]
        rr.save_plan(Plan(plan_id, MADE, steps=steps), store=store)
    rr.hold_in_batches(["me/r#2", ONCE], store=store)
    for plan_id in ids:
        levels = [s.level for s in rr.load_plan(plan_id, store=store).steps]
        assert levels == ["discuss", "discuss", "refuse", "show"]


def test_a_file_that_holds_another_plan_is_left_alone(tmp_path):
    store = _store(tmp_path)
    plan = Plan("me-r-2", MADE, steps=[Step("s1", "me/r#2", "touch a", close=False)])
    rr.save_plan(plan, store=store)
    before = store["plans/me-r-2.json"]
    store["plans/batch-z.json"] = before
    rr.hold_in_batches(["me/r#2"], store=store)
    assert store["plans/me-r-2.json"] == store["plans/batch-z.json"] == before


def test_the_check_of_a_plan_says_what_the_run_would(tmp_path):
    store = rr.runbooks_store(str(tmp_path))
    steps = _steps("touch a", "npm publish", interactive=True)
    rr.save_plan(Plan("batch-0123456789", MADE, steps=steps), store=store)
    got = tools.runbook_check("batch-0123456789", store=str(tmp_path))
    assert "s2: cannot be undone" in str(got)


def test_a_saved_batch_that_cannot_be_read_does_not_stop_a_new_one(tmp_path):
    first = _batch(_three(), tmp_path, REFS, reviewer=_reviewer([]))["plan"]
    (tmp_path / "plans" / f"{first}.json").write_bytes(b"\xff\xfe\x00")
    row = _batch(_three(), tmp_path, REFS, reviewer=_reviewer(["me/r#2"]))
    assert len(row["skipped"]) == 1


@pytest.mark.parametrize("reasons", ["it is public", {"a": 1}, 3, None, []])
def test_the_reviewers_reasons_in_another_shape_lose_no_batch(tmp_path, reasons):
    def review(plan, facts):
        return [
            {
                "id": s.id,
                "level": "discuss" if s.issue == "me/r#2" else "show",
                "undo": "x",
                "reasons": reasons,
            }
            for s in plan.steps
        ]

    (left,) = _batch(_three(), tmp_path, REFS, reviewer=review)["skipped"]
    assert "needs a yes of its own" in left["why"]
    assert ("it is public" in left["why"]) == isinstance(reasons, str)


def test_the_rules_reason_is_given_when_the_reviewer_holds_the_step_too(tmp_path):
    gh = _three()
    gh.issues["me/r#2"] = _issue(QUIET.replace("touch /", "rm -rf /"))
    (left,) = _batch(gh, tmp_path, REFS, reviewer=_reviewer(["me/r#2"]))["skipped"]
    assert "deletes files" in left["why"]


def test_two_names_of_one_issue_are_one_task(tmp_path):
    gh = _three()
    url = "https://github.com/me/r/issues/1"  # it answers from its new repository
    gh.issues["me/old#1"] = {**gh.issues["me/r#1"], "url": url}
    row = _batch(gh, tmp_path, ["me/r#1", "me/old#1"])
    assert [s["issue"] for s in row["steps"]] == ["me/r#1"] and row["skipped"] == []


def test_a_yes_typed_before_the_question_is_dropped(monkeypatch):
    from openloops import __main__ as cli

    order = []
    monkeypatch.setattr(rr, "flush_stdin", lambda: order.append("flush"))
    monkeypatch.setattr("builtins.input", lambda *a: order.append("ask") or "no")
    cli._terminal_yes({"plan": "p", "hash": "0" * 64}, what="it")
    assert order == ["flush", "ask"]


def test_when_all_are_left_out_each_reason_has_its_line(tmp_path):
    with pytest.raises(ValueError) as none_left:
        _batch(_three(), tmp_path, REFS, reviewer=_reviewer(REFS))
    assert len(str(none_left.value).splitlines()) == 3
