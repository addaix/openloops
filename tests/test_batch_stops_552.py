"""A batch holds no step that needs a yes of its own, and runs nothing twice (#552)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone

import pytest

from openloops import runbook_run as rr
from openloops import tools
from openloops.obligations import PredicateOutcome
from openloops.runbook import BATCH_MADE_BY, Plan, Step, split

from test_runbook import MADE, NOW, FakeGh, FakeRunner, _closes, _issue, _store
from test_runbook_issue import QUIET, _batch


def _steps(*commands, **kw):
    return [
        Step(f"s{n}", f"o/r#{n}", c, close=False, **kw)
        for n, c in enumerate(commands, 1)
    ]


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


def _as_batch(*steps, plan_id="batch-0123456789", made_by=BATCH_MADE_BY):
    """A plan of *steps* (one issue each) with the ids and the mark of the batch planner."""
    steps = [replace(s, id=f"i{n}.s1") for n, s in enumerate(steps, 1)]
    return Plan(plan_id, MADE, steps=steps, made_by=made_by)


def test_a_batch_saved_without_the_rule_is_neither_approved_nor_run(tmp_path):
    store = _store(tmp_path)
    batch = _as_batch(*_steps("touch a", "npm publish", interactive=True))
    steps = batch.steps
    with pytest.raises(ValueError, match="i2.s1: cannot be undone"):
        rr.approve(batch, via="terminal", store=store, now=NOW)
    rr.approve(
        replace(batch, steps=steps), via="x", discussed=["i2.s1"], store=store, now=NOW
    )
    # an approval from before the rule names nothing
    key = next(k for k in store if k.startswith("approvals/"))
    store[key] = store[key].replace('"i2.s1"', "")
    runner = FakeRunner({})
    report = rr.run_plan(batch, store=store, runner=runner, close=_closes()[1], now=NOW)
    assert "i2.s1: cannot be undone" in report["refused"] and runner.ran == []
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


def _twice(gh):
    """me/r#1: a command, another, the first again, and one more that waits on it."""
    commands = [*_q(1), "touch /nonexistent/mid", *_q(1), "touch /nonexistent/last"]
    blocks = "".join(f"```bash\n{c}\n```\n" for c in commands)
    gh.issues["me/r#1"] = _issue(f"**Verify:** `test -f /nonexistent/v`\n\n{blocks}")
    return commands


def _results(report, issue="me/r#1"):
    return [r["result"] for r in report["steps"] if r["issue"] == issue]


@pytest.mark.parametrize(
    "other", [False, True]
)  # the same batch again, or a smaller one
def test_a_command_that_stands_twice_in_a_task_runs_twice(tmp_path, other):
    gh, store = _three(), rr.runbooks_store(str(tmp_path))
    first, mid, again, last = _twice(gh)
    plan = _batch(gh, tmp_path, REFS, reviewer=_reviewer([]))["plan"]
    ran, report = _go(plan, store, fails=[mid])
    assert ran[:2] == [first, mid]
    assert _results(report) == ["ok", "failed", "skipped", "skipped"]
    if other:
        plan = _batch(gh, tmp_path, REFS[:2], reviewer=_reviewer([]))["plan"]
    ran, report = _go(plan, store)
    assert ran == [mid, again, last]
    assert _results(report) == ["done-earlier", "ok", "ok", "ok"]
    # and what ran in one batch still does not run again in the next
    ran, report = _go(
        _batch(gh, tmp_path, [REFS[0], REFS[2]], reviewer=_reviewer([]))["plan"], store
    )
    assert ran == [] and _results(report) == ["done-earlier"] * 4


def test_a_command_that_stands_twice_runs_in_both_halves(tmp_path):
    gh, store = _three(), rr.runbooks_store(str(tmp_path))
    hands = "read -r x; touch /nonexistent/h"
    gh.issues["me/r#1"] = _issue(
        "**Verify:** `test -f /nonexistent/v`\n\n"
        + "".join(f"```bash\n{c}\n```\n" for c in (*_q(1), hands, *_q(1)))
    )
    whole = _batch(gh, tmp_path, REFS[:2], reviewer=_reviewer([]))["plan"]
    halves = split(rr.load_plan(whole, store=store))
    for half in halves:
        rr.save_plan(half, store=store)
    ran = [_go(half.id, store, tty=True)[0] for half in halves]
    assert [c for half in ran for c in half if c not in _q(2)] == [
        *_q(1),
        hands,
        *_q(1),
    ]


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
    ids = ["batch-0123456789-auto", "batch-0123456789"]
    for plan_id in ids:
        steps = [
            Step("i1.s1", spelt, "touch a", close=False),
            Step("i1.s2", spelt, "touch b", level="refuse", close=False),
            Step("i2.s1", "me/r#1", "touch c", close=False),
            Step("u1", "", f" {ONCE} ", close=False),
        ]
        plan = Plan(plan_id, MADE, steps=steps, made_by=BATCH_MADE_BY)
        rr.save_plan(plan, store=store)
    rr.hold_in_batches(["me/r#2", ONCE], store=store)
    for plan_id in ids:
        levels = [s.level for s in rr.load_plan(plan_id, store=store).steps]
        assert levels == ["discuss", "refuse", "show", "discuss"]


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
    batch = _as_batch(*_steps("touch a", "npm publish", interactive=True))
    rr.save_plan(batch, store=store)
    got = tools.runbook_check("batch-0123456789", store=str(tmp_path))
    assert "i2.s1: cannot be undone" in str(got)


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


def test_when_all_are_left_out_each_reason_has_its_line(tmp_path):
    with pytest.raises(ValueError) as none_left:
        _batch(_three(), tmp_path, REFS, reviewer=_reviewer(REFS))
    assert len(str(none_left.value).splitlines()) == 3


# --- plans the batch planner did not make -------------------------------------------------

A, B, C = "touch a", "touch b", "touch c"


def _by_hand(*rows, plan_id="batch-by-hand", made_by="a session"):
    """A plan written by hand under a batch's name: ``(id, issue, command)`` each."""
    steps = [Step(i, ref, c, close=False) for i, ref, c in rows]
    today = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return Plan(plan_id, today, steps=steps, made_by=made_by)


SAME_TAIL = [("pre.1", "o/r#1", A), ("mid.1", "o/r#1", B), ("post.1", "o/r#1", A)]
LOOSE_TWICE = [("s1", "", A), ("s2", "o/r#2", B), ("s3", "", A)]
TWO_NUMBERS = [("i1.s1", "o/r#1", A), ("i2.s1", "o/r#2", B), ("i3.s1", "O/R#1", A)]


@pytest.mark.parametrize("made_by", ["a session", "", BATCH_MADE_BY])
@pytest.mark.parametrize("rows", [SAME_TAIL, LOOSE_TWICE, TWO_NUMBERS])
def test_two_equal_commands_in_a_plan_written_by_hand_both_run(tmp_path, rows, made_by):
    store = _store(tmp_path)
    last = ("end.1", "o/r#1", C)
    rr.save_plan(_by_hand(*rows, last, made_by=made_by), store=store)
    stop = {"ask": lambda question: "no", "tty": True}
    assert _go("batch-by-hand", store, fails=[B], **stop)[0] == [A, B]
    assert _go("batch-by-hand", store)[0] == [B, A, C]


@pytest.mark.parametrize("first_by_hand", [True, False])
def test_a_plan_written_by_hand_and_a_batch_know_nothing_of_each_other(
    tmp_path, first_by_hand
):
    store = _store(tmp_path)
    theirs = _by_hand(("i1.s1", "o/r#1", A))
    ours = replace(theirs, id="batch-0123456789", made_by=BATCH_MADE_BY)
    for plan in (theirs, ours) if first_by_hand else (ours, theirs):
        rr.save_plan(plan, store=store)
        assert _go(plan.id, store)[0] == [A]
        assert _go(plan.id, store)[0] == []  # each keeps its own memory


def test_the_rules_of_a_batch_do_not_bind_a_plan_written_by_hand(tmp_path):
    store = _store(tmp_path)
    plan = _by_hand(("s1", "o/r#1", "npm publish"))
    plan.steps[0].interactive = True
    rr.approve(plan, via="terminal", store=store)
    rr.save_plan(plan, store=store)
    before = store["plans/batch-by-hand.json"]
    rr.hold_in_batches(["o/r#1"], store=store)
    assert store["plans/batch-by-hand.json"] == before


def test_the_planner_marks_its_batches_and_their_halves(tmp_path):
    from openloops.runbook import made_as_batch

    store = rr.runbooks_store(str(tmp_path))
    row = _batch(_three(), tmp_path, REFS, reviewer=_reviewer([]), also=[ONCE])
    plan = rr.load_plan(row["plan"], store=store)
    assert made_as_batch(plan) and all(map(made_as_batch, split(plan)))
    assert not made_as_batch(replace(plan, made_by="a session"))
    assert not made_as_batch(replace(plan, id="another"))


def test_one_issue_alone_runs_again_after_a_batch(tmp_path):
    gh, store = _three(), rr.runbooks_store(str(tmp_path))
    _go(_batch(gh, tmp_path, REFS, reviewer=_reviewer([]))["plan"], store)
    row = tools.runbook_issue(
        "me/r#1",
        gh=gh,
        reviewer=_reviewer([]),
        blockers_of=lambda repo, n: [],
        run_check=lambda c: rr.PredicateOutcome(1, ""),
        help_of=lambda *a, **k: None,
        store=str(tmp_path),
    )
    assert _go(row["plan"], store)[0] == _q(1)
