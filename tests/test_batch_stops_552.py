"""A batch holds no step that needs a yes of its own (#552)."""

from __future__ import annotations

import html
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from openloops import runbook_run as rr
from openloops import tools

from terminal import Terminal
from test_runbook import MADE, FakeGh, FakeRunner, _closes, _issue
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
    said = str(none_left.value).splitlines()
    assert [ref in line for ref, line in zip(REFS, said)] == [True] * 3


# --- what ran before is marked, and nothing is skipped for it ---------------------------


def _run(row, tmp_path):
    """Approve the saved plan of *row* and run it with no check passing: what ran."""
    store = rr.runbooks_store(str(tmp_path))
    plan = rr.load_plan(row["plan"], store=store)
    rr.approve(plan, via="terminal", store=store, discussed=row["discuss"])
    runner = FakeRunner({})
    rr.run_plan(
        plan,
        store=store,
        runner=runner,
        run_check=lambda c: rr.PredicateOutcome(1, ""),
        close=_closes()[1],
    )
    return runner.ran


def _one(ref, tmp_path, **kw):
    kw = {"reviewer": _reviewer([]), "gh": _three(), **kw}
    return tools.runbook_issue(
        ref,
        blockers_of=lambda repo, n: [],
        run_check=kw.pop("run_check", lambda c: rr.PredicateOutcome(1, "")),
        help_of=lambda *a, **k: None,
        store=str(tmp_path),
        **kw,
    )


def _shown(row):
    from openloops.__main__ import _batch_plan_text, _issue_plan_text
    from openloops.plan_page import plan_page

    text = _batch_plan_text if row.get("batch") else _issue_plan_text
    return text(row), plan_page(row)


MARK = re.compile(r"ran before, on \d{4}-\d\d-\d\d")


def _marked(row):
    return [s["issue"] for s in row["steps"] if MARK.fullmatch(s["ran_before"])]


def test_a_step_that_ran_in_another_batch_is_marked_and_runs(tmp_path):
    assert len(_run(_batch(_three(), tmp_path, REFS[:2]), tmp_path)) == 2
    row = _batch(_three(), tmp_path, REFS)
    assert _marked(row) == REFS[:2]
    for shown in _shown(row):
        assert len(MARK.findall(shown)) == 2
    assert len(_run(row, tmp_path)) == 3  # a mark skips nothing


def test_a_step_this_plan_skips_anyway_is_not_marked(tmp_path):
    row = _batch(_three(), tmp_path, REFS[:2])
    _run(row, tmp_path)
    again = _batch(_three(), tmp_path, REFS[:2])
    assert again["hash"] == row["hash"] and _marked(again) == []
    assert _run(again, tmp_path) == []
    done = _batch(  # and none whose check passes by now
        _three(), tmp_path, REFS, run_check=lambda c: rr.PredicateOutcome(0, "")
    )
    assert _marked(done) == []


def test_one_issue_alone_is_marked_too(tmp_path):
    _run(_batch(_three(), tmp_path, REFS[:2]), tmp_path)
    row = _one("me/r#1", tmp_path)
    assert _marked(row) == ["me/r#1"]
    assert all(MARK.search(shown) for shown in _shown(row))
    assert _marked(_one("me/r#3", tmp_path)) == []


def test_a_task_left_out_says_which_of_its_steps_ran(tmp_path):
    _run(_batch(_three(), tmp_path, REFS[:2]), tmp_path)
    row = _batch(_three(), tmp_path, REFS, reviewer=_reviewer(["me/r#2", "me/r#3"]))
    two, three = row["skipped"]
    assert re.search(r"s1 ran before, on \d{4}-", two["why"])
    assert "ran before" not in three["why"]


def test_what_failed_was_changed_or_is_of_another_issue_is_not_marked(tmp_path):
    row = _batch(_three(), tmp_path, REFS[:2])
    store = rr.runbooks_store(str(tmp_path))
    plan = rr.load_plan(row["plan"], store=store)
    base = {"hash": "h", "plan": "other", "issues": [], "started": MADE}
    first = plan.steps[0]

    def report(**kw):
        step = {"step": "x", "issue": first.issue, "command": first.command}
        return {**base, "steps": [{**step, "result": "ok", **kw}]}

    assert rr.ran_before(plan, [report()]) == {first.id: MADE[:10]}
    assert rr.ran_before(plan, [report(issue="ME/R#1")]) == {first.id: MADE[:10]}
    for kw in (
        {"result": "failed"},
        {"result": "already-done"},
        {"command": "touch other"},
        {"issue": "me/r#9"},
        {"issue": ""},
    ):
        assert rr.ran_before(plan, [report(**kw)]) == {}


@pytest.mark.parametrize(
    "text",
    [
        "{",
        "[]",
        '{"hash": "h", "steps": [{"step": "s1", "issue": "me/r#1", "result": "ok"}], '
        '"issues": []}',
    ],
)
def test_a_report_that_cannot_be_read_is_said(tmp_path, text):
    store = rr.runbooks_store(str(tmp_path))
    store["reports/other-20261201T000000000000.json"] = text
    for row in (_batch(_three(), tmp_path, REFS), _one("me/r#1", tmp_path)):
        assert "other-2026" in row["note"] and "not known" in row["note"]
        assert all("not known for sure" in shown for shown in _shown(row))
    with pytest.raises(ValueError, match="not known for sure"):
        _batch(_three(), tmp_path, REFS, reviewer=_reviewer(REFS))


# --- the tasks left out, with one line --------------------------------------------------


def test_the_tasks_left_out_have_one_line(tmp_path):
    row = _batch(_three(), tmp_path, REFS, reviewer=_reviewer(["me/r#2", "me/r#3"]))
    line = "cd ~ && ol runbook-issue me/r#2 me/r#3 --each"
    assert row["alone_line"] == line
    text, page = _shown(row)
    assert line in text and html.escape(line) in page
    with pytest.raises(ValueError) as none_left:
        _batch(_three(), tmp_path, REFS, reviewer=_reviewer(REFS))
    assert "cd ~ && ol runbook-issue me/r#1 me/r#2 me/r#3 --each" in str(
        none_left.value
    )
    one = _batch(_three(), tmp_path, REFS, reviewer=_reviewer(["me/r#2"]))
    assert one["alone_line"] == ""  # its own line is beside the reason


ONE_RUN = """
import sys
from openloops import __main__ as cli, tools

def runbook_issue(ref, **kw):
    steps = [{"id": "s1", "issue": ref, "level": "show", "interactive": False,
              "command": "true", "check": "", "floor_reasons": [], "review": {}}]
    return {"plan": ref, "hash": "0" * 64, "issue": ref, "title": "t", "reviewed": True,
            "already_done": False, "closes": True, "discuss": [], "steps": steps,
            "run_line": "later"}

def runbook_run(plan, *, ask, **kw):
    from openloops import runbook_run as rr
    from openloops.runbook import Plan, Step
    from test_runbook import MADE, NOW, _closes, _store
    import pathlib, tempfile
    tmp = pathlib.Path(tempfile.mkdtemp(dir=sys.argv[2]))
    plan = Plan("p", MADE, steps=[Step("s1", "o/r#1", "false", close=False),
                                  Step("s2", "o/r#1", "true", close=False)])
    store = _store(tmp)
    rr.approve(plan, via="terminal", store=store, now=NOW)
    return rr.run_plan(plan, store=store, close=_closes()[1], tty=True, ask=ask,
                       now=NOW, log_dir=tmp / "logs")

tools.runbook_issue, tools.runbook_run = runbook_issue, runbook_run
cli.main(["runbook-issue", sys.argv[1]])
"""


@pytest.mark.skipif(sys.platform == "win32", reason="a pty and bash (POSIX only)")
@pytest.mark.parametrize(
    "keys, goes_on",
    [
        ([b"no\r"], True),
        ([b"yes\r", b"no\r"], True),  # a no after a failed step is of that task
        ([b"\x03"], False),
        ([b"yes\r", b"\x03"], False),
    ],
)
def test_ctrl_c_at_a_question_ends_the_whole_line(tmp_path, keys, goes_on):
    """At an interactive shell of its own, as the line is pasted."""
    version = subprocess.run(
        ["/bin/bash", "-c", "echo $BASH_VERSINFO"], capture_output=True, text=True
    )
    if int(version.stdout) < 4:
        pytest.skip("this bash goes on to the next command of the line")
    (tmp_path / "ol.py").write_text(ONE_RUN)
    ol = f"{sys.executable} {tmp_path}/ol.py"
    shell = "import os; os.execv('/bin/bash', ['bash', '--norc', '--noprofile', '-i'])"
    here = os.pathsep.join(
        str(p) for p in (Path(__file__).parent, Path(rr.__file__).parents[1])
    )
    with Terminal(
        f"import os; os.environ.update(PS1='READY> ', PYTHONPATH={here!r}); {shell}"
    ) as terminal:
        terminal.until("READY> ")
        terminal.type(f"{ol} o/r#1 {tmp_path}; {ol} o/r#2 {tmp_path}\r".encode())
        for n, key in enumerate(keys):
            terminal.until(" > " if n else "approve it: ")
            time.sleep(0.3)  # the prompt is shown just before the read
            terminal.type(key)
        if goes_on:
            terminal.until("Plan o/r#2 at hash")
            return
        # a Ctrl-C between the prompt and the read is only acted on at the next key
        end = time.monotonic() + 3
        while terminal.shown.count("READY> ") < 2 and time.monotonic() < end:
            terminal.read(0.1)
        if terminal.shown.count("READY> ") < 2:
            terminal.type(b"\r")
        while terminal.shown.count("READY> ") < 2:
            terminal.until("READY> ")
            assert terminal.read(0.1) and time.monotonic() < end + 20, terminal.shown
        assert "Plan o/r#2" not in terminal.shown and "Traceback" not in terminal.shown
