"""A batch holds no step that needs a yes of its own (#552)."""

from __future__ import annotations

import pytest

from openloops import runbook_run as rr
from openloops import tools

from test_runbook import FakeGh, FakeRunner, _closes, _issue
from test_runbook_issue import QUIET, _batch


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


def test_a_batch_says_before_the_yes_what_it_does_not_remember(tmp_path):
    from openloops.__main__ import _batch_plan_text
    from openloops.plan_page import plan_page

    row = _batch(_three(), tmp_path, REFS, reviewer=_reviewer(["me/r#2"]))
    for shown in (_batch_plan_text(row), plan_page(row)):
        at = shown.index("already ran in another batch runs again here")
        assert at < shown.index("touch /nonexistent/q1")


def test_a_problem_that_belongs_to_no_step_stops_the_batch(tmp_path, monkeypatch):
    from openloops import runbook

    monkeypatch.setattr(runbook, "validate", lambda plan, **kw: ["the plan is odd"])
    with pytest.raises(ValueError, match="cannot be run as a plan: the plan is odd"):
        _batch(_three(), tmp_path, REFS)
    assert _saved(tmp_path) == []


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
