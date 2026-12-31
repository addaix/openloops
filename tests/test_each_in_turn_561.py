"""``ol runbook-issue A B C --each``: several tasks in turn, a yes for each (#561)."""

from __future__ import annotations

import functools
import html
import subprocess
import sys

import pytest

from openloops import command_syntax
from openloops import __main__ as cli
from openloops import plan_approval, tools
from openloops import plan_page as page_module
from openloops import runbook_run as rr
from openloops.obligations import runbook_lines
from openloops.runbook_walk import how_it_ended, walk
from test_runbook import FakeGh, _closes, _issue

posix = pytest.mark.skipif(sys.platform == "win32", reason="bash only")
REFS = ["me/r#1", "me/r#2", "me/r#3"]


class Walk:
    """The command with GitHub, the reviewer, the closer and the owner's answers replaced;
    the plans, the approvals and the runs are real, in a scratch store."""

    def __init__(
        self,
        monkeypatch,
        tmp_path,
        answers,
        *,
        at_terminal=True,
        help_of=lambda *a, **k: None,
    ):
        self.dir, self.answers = tmp_path, iter(answers)
        self.questions, self.reviewed, self.plans, self.facts = [], [], [], []
        self.gh = FakeGh({ref: _issue(self.body(ref)) for ref in REFS})
        self.waits = {}
        store = rr.runbooks_store(str(tmp_path))
        reads = dict(
            gh=self.gh,
            blockers_of=lambda repo, n: self.waits.get(f"{repo}#{n}", []),
            help_of=help_of,
        )
        plan_one = functools.partial(
            tools.runbook_issue, **reads, store=str(tmp_path), reviewer=self.review
        )

        def runbook_issue(ref, **kw):
            self.plans.append(plan_one(ref, **kw))
            return self.plans[-1]

        def runbook_run(plan, *, approve_hash=None, via="", ask=None, **kw):
            plan = rr.load_plan(plan, store=store)
            assert rr.plan_hash(plan) == approve_hash  # what was shown
            rr.approve(plan, via=via, store=store)
            return rr.run_plan(
                plan, store=store, close=_closes()[1], log_dir=tmp_path / "logs"
            )

        monkeypatch.setattr(
            tools,
            "reviewer_for_each",
            functools.partial(tools.reviewer_for_each, **reads, reviewer=self.review),
        )
        monkeypatch.setattr(tools, "runbook_issue", runbook_issue)
        monkeypatch.setattr(tools, "runbook_run", runbook_run)
        monkeypatch.setattr(cli, "_at_terminal", lambda: at_terminal)
        monkeypatch.setattr("builtins.input", self.answer)

    def made(self, ref):
        return self.dir / f"made-{ref[-1]}"

    def body(self, ref, command="touch"):
        made = self.made(ref).as_posix()
        return f"**Verify:** `test -f {made}`\n\n```bash\n{command} {made}\n```\n"

    def review(self, plan, facts):
        self.reviewed.append([s.issue for s in plan.steps])
        self.facts.append(facts)
        return [{"id": s.id, "level": "show", "undo": "rebuild"} for s in plan.steps]

    def answer(self, prompt):
        self.questions.append(prompt)
        said = next(self.answers)
        if callable(said):
            said = said(self) or "yes"
        if said == "ctrl-c":
            raise KeyboardInterrupt
        return said


@posix
def test_three_tasks_a_no_to_the_second_and_the_third_runs(
    monkeypatch, tmp_path, capsys
):
    w = Walk(monkeypatch, tmp_path, ["yes", "no", "yes"])
    cli.runbook_issue(*REFS, each=True)
    assert len({(p["plan"], p["hash"]) for p in w.plans}) == 3
    assert [w.made(r).exists() for r in REFS] == [True, False, True]
    assert w.reviewed == [REFS]  # one call, about all
    assert [q.split(" now")[0] for q in w.questions] == [
        f"Run {ref} ({n} of 3)" for n, ref in enumerate(REFS, 1)
    ]
    for question, plan in zip(w.questions, w.plans):
        assert plan["plan"] in question and plan["hash"][:12] in question
    out = capsys.readouterr().out
    assert "2 of 3: me/r#2" in out
    assert out.rstrip().endswith(
        "3 task(s):\n"
        "  me/r#1: done, and its issue is closed\n"
        "  me/r#2: declined\n"
        "  me/r#3: done, and its issue is closed"
    )


def test_ctrl_c_stops_the_walk_and_says_what_was_reached(monkeypatch, tmp_path, capsys):
    w = Walk(monkeypatch, tmp_path, ["no", "ctrl-c", "yes"])
    with pytest.raises(KeyboardInterrupt):  # `ol` then ends as Ctrl-C ends a program
        cli.runbook_issue(*REFS, each=True)
    assert len(w.questions) == 2 and not w.made(REFS[2]).exists()
    out = capsys.readouterr().out
    assert "me/r#1: declined" in out and "me/r#2: stopped here\n" in out
    assert "me/r#3: not reached" in out


@posix
def test_a_failed_task_goes_on_to_the_next(monkeypatch, tmp_path, capsys):
    w = Walk(monkeypatch, tmp_path, ["yes", "yes"])
    w.gh.issues[REFS[0]]["body"] = w.body(REFS[0], "ls /no/such/file &&")
    cli.runbook_issue(*REFS[:2], each=True)
    assert "me/r#1: failed: s1 failed" in capsys.readouterr().out
    assert w.made(REFS[1]).exists()


def test_a_command_that_changed_since_the_review_is_judged_again(monkeypatch, tmp_path):
    def edit(w):
        w.gh.issues[REFS[1]]["body"] = w.body(REFS[1], "rm -r")
        return "no"

    w = Walk(monkeypatch, tmp_path, [edit, "no", "no"])
    cli.runbook_issue(*REFS, each=True)
    assert w.reviewed == [REFS, [REFS[1]]]
    assert "rm -r" in w.plans[1]["steps"][0]["command"]


def test_a_changed_check_is_judged_again(monkeypatch, tmp_path):
    def edit(w):
        body = w.gh.issues[REFS[1]]["body"]
        w.gh.issues[REFS[1]]["body"] = body.replace("test -f", "test -d")
        return "no"

    w = Walk(monkeypatch, tmp_path, [edit, "no", "no"])
    cli.runbook_issue(*REFS, each=True)
    assert w.reviewed == [REFS, [REFS[1]]]


def test_a_refused_task_is_said_and_one_freed_by_an_earlier_task_is_asked(
    monkeypatch, tmp_path, capsys
):
    w = Walk(monkeypatch, tmp_path, [lambda w: w.waits.clear() or "no", "no"])
    w.gh.issues[REFS[1]]["state"] = "CLOSED"
    w.waits[REFS[2]] = [{"number": 1, "state": "open"}]
    cli.runbook_issue(*REFS, each=True)
    out = capsys.readouterr().out
    assert "me/r#2: not run: me/r#2 is closed: nothing to run" in out
    assert "me/r#3: declined" in out and len(w.questions) == 2
    assert w.reviewed == [[REFS[0]], [REFS[2]]]


def test_without_a_review_none_is_asked(monkeypatch, tmp_path):
    w = Walk(monkeypatch, tmp_path, ["no", "no", "no"])
    cli.runbook_issue(*REFS, each=True, no_review=True)
    assert w.reviewed == [] and not any(p["reviewed"] for p in w.plans)


def test_a_step_that_ran_before_says_so(monkeypatch, tmp_path, capsys):
    import json

    w = Walk(monkeypatch, tmp_path, ["no", "no"])
    step = {"step": "i1.s1", "issue": REFS[1], "result": "ok"}
    step["command"] = f"touch {w.made(REFS[1]).as_posix()}"
    report = {"plan": "other", "hash": "h", "started": "2026-12-01T00:00:00Z"}
    rr.runbooks_store(str(tmp_path))["reports/other-1.json"] = json.dumps(
        {**report, "steps": [step], "issues": []}
    )
    cli.runbook_issue(*REFS[:2], each=True)
    first, second = capsys.readouterr().out.split("2 of 2: ")
    assert "ran before" in second and "ran before" not in first


@posix
def test_each_page_says_which_task_it_is(monkeypatch, tmp_path):
    pages = []

    def on_page(row, *, what, timeout):
        pages.append((what, page_module.plan_page(row), row["page_line"]))
        return False, "page"

    Walk(monkeypatch, tmp_path, [])
    monkeypatch.setattr(page_module, "can_open_browser", lambda: True)
    monkeypatch.setattr(plan_approval, "confirm_on_page", on_page)
    cli.runbook_issue(*REFS, each=True, page=True)
    assert [what for what, _, _ in pages] == [
        f"{ref} ({n} of 3)" for n, ref in enumerate(REFS, 1)
    ]
    what, text, again = pages[1]
    assert "2 of 3" in text and html.escape(REFS[1]) in text
    assert again == "cd ~ && ol runbook-issue me/r#2 --page"
    pages.clear()
    cli.runbook_issue(REFS[0], each=True, page=True, no_review=True)
    assert "--no-review" in pages[0][2]


@pytest.mark.parametrize(
    "kw", [{"also": ["ls"]}, {"from_owed": True}, {"org": "me"}, {"json_out": True}]
)
def test_what_a_walk_does_not_take_is_refused_before_any_review(
    monkeypatch, tmp_path, kw
):
    w = Walk(monkeypatch, tmp_path, [])
    with pytest.raises(ValueError, match="--each takes REFs alone"):
        cli.runbook_issue(*REFS, each=True, **kw)
    assert w.reviewed == w.plans == []


def test_with_no_terminal_nothing_is_planned(monkeypatch, tmp_path):
    w = Walk(monkeypatch, tmp_path, [], at_terminal=False)
    with pytest.raises(ValueError, match="run it at your terminal"):
        cli.runbook_issue(*REFS, each=True)
    assert w.reviewed == w.plans == []


def test_one_task_named_twice_is_asked_once(monkeypatch, tmp_path):
    w = Walk(monkeypatch, tmp_path, ["no"])
    cli.runbook_issue(REFS[0], REFS[0], each=True)
    assert len(w.questions) == 1


def test_the_line_for_the_tasks_a_batch_left_out_is_a_walk():
    assert runbook_lines(REFS) == (
        "cd ~ && ol runbook-issue me/r#1 me/r#2 me/r#3 --each"
    )


def _walk_of(plan, run):
    said = []
    walk(["o/r#1"], plan=plan, run=run, say=said.append)
    return said


def _raises(error):
    def fail(*args):
        raise error

    return fail


def test_what_an_error_says_shows_no_hidden_character():
    said = _walk_of(_raises(ValueError("bad \x1b[2J\nname")), None)
    assert "\x1b" not in "".join(said) and said[-1].count("\n") == 1


@pytest.mark.parametrize("error", [RuntimeError("x"), TypeError("x"), KeyError("x")])
def test_any_error_goes_on_to_the_next(error):
    ran, said = [], []
    walk(
        REFS[:2],
        plan=lambda ref, count: ran.append(ref) or _raises(error)(),
        run=None,
        say=said.append,
    )
    assert ran == REFS[:2] and said[-1].count("not run: ") == 2


def test_the_end_starts_on_a_line_of_its_own_after_ctrl_c():
    said = []
    with pytest.raises(KeyboardInterrupt):
        walk(REFS, plan=_raises(KeyboardInterrupt()), run=None, say=said.append)
    assert said[0] == "" and said[1].startswith("3 task(s):")


def test_a_task_whose_issue_stays_open_says_why_once():
    said = how_it_ended(
        {"steps": [{"step": "s1", "result": "ok"}]},
        keep_open="the issue stays open: it has no check",
    )
    assert said == "it ran; the issue stays open: it has no check"


def test_an_error_after_the_plan_is_not_said_to_have_run_nothing():
    full = OSError(28, "No space left on device")
    assert "not run: [Errno 28] No space left" in _walk_of(_raises(full), None)[-1]
    last = _walk_of(lambda *a: {}, _raises(full))[-1]
    assert "may have run: [Errno 28] No space left" in last and "not run" not in last


# --- the review is used only for what was judged ----------------------------------------


def test_a_script_that_changed_since_the_review_is_judged_again(monkeypatch, tmp_path):
    script = tmp_path / "job.sh"
    script.write_text("ls\n")

    def rewrite(w):
        script.write_text("ls; mv a b\n")
        return "no"

    w = Walk(monkeypatch, tmp_path, [rewrite, "no", "no"])
    for ref in REFS[1:]:
        w.gh.issues[ref]["body"] = w.body(ref, f"bash {script.as_posix()}")
    w.gh.issues[REFS[2]]["body"] = w.body(REFS[2], "bash /no/such/job.sh")
    cli.runbook_issue(*REFS, each=True)
    assert w.reviewed == [REFS, [REFS[1]]]
    assert "mv a b" in str(w.facts[1])


def test_a_program_replaced_by_the_task_before_is_judged_as_it_is_now(
    monkeypatch, tmp_path
):
    says = ["lists --all there is"]
    monkeypatch.setattr(command_syntax, "_askable", lambda word, cwd: word)
    command_syntax.forget_help()

    run = subprocess.run

    def answers(argv, **kw):
        if argv[0] != "shipit":
            return run(argv, **kw)
        return subprocess.CompletedProcess(argv, 0, says[0], "")

    monkeypatch.setattr(command_syntax.subprocess, "run", answers)

    def replace(w):
        says[0] = "uploads --all to a public site"
        return "no"

    w = Walk(monkeypatch, tmp_path, [replace, "no"], help_of=command_syntax.help_text)
    w.gh.issues[REFS[1]]["body"] = w.body(REFS[1], "shipit --all")
    cli.runbook_issue(*REFS[:2], each=True)
    command_syntax.forget_help()
    assert w.reviewed == [REFS[:2], [REFS[1]]]
    assert "a public site" in str(w.facts[1])


def test_a_task_the_review_left_out_is_judged_by_itself(monkeypatch, tmp_path):
    w = Walk(monkeypatch, tmp_path, ["no", "no"])
    w.gh.issues[REFS[0]]["body"] += "\n```bash\nls\n```\n"
    whole = w.review
    monkeypatch.setattr(
        tools,
        "reviewer_for_each",
        functools.partial(
            tools.reviewer_for_each, reviewer=lambda plan, facts: whole(plan, facts)[1:]
        ),
    )
    cli.runbook_issue(*REFS[:2], each=True)
    assert w.reviewed == [[REFS[0], REFS[0], REFS[1]], [REFS[0], REFS[0]]]


def test_a_task_that_cannot_be_read_leaves_the_others_to_one_review(
    monkeypatch, tmp_path
):
    w = Walk(monkeypatch, tmp_path, ["no", "no"])
    del w.gh.issues[REFS[0]]
    cli.runbook_issue(*REFS, each=True)
    assert w.reviewed == [REFS[1:]] and len(w.questions) == 2


def test_a_step_taken_out_since_the_review_has_the_task_judged_again(
    monkeypatch, tmp_path
):
    def edit(w):
        w.gh.issues[REFS[1]]["body"] = w.body(REFS[1])
        return "no"

    w = Walk(monkeypatch, tmp_path, [edit, "no"])
    w.gh.issues[REFS[1]]["body"] += "\n```bash\nls\n```\n"
    cli.runbook_issue(*REFS[:2], each=True)
    assert w.reviewed == [[REFS[0], REFS[1], REFS[1]], [REFS[1]]]


def test_the_reviewer_sees_the_order_they_are_asked_in_and_that_each_stands_alone(
    monkeypatch, tmp_path
):
    w = Walk(monkeypatch, tmp_path, ["no", "no", "no"])
    cli.runbook_issue(*REFS[::-1], each=True)
    assert w.reviewed == [REFS[::-1]]
    ((first, *_),) = [list(w.facts[0].values())]
    assert first[0].startswith("task 1 of 3, run on a yes of its own")
    assert all("may not have run" in rows[0] for rows in w.facts[0].values())


def test_a_verdict_is_of_its_own_issue(monkeypatch, tmp_path):
    """The same command in two issues, judged differently."""

    def review(plan, facts):
        return [
            {"id": s.id, "undo": "rebuild", "level": "discuss"}
            if s.issue == REFS[1]
            else {"id": s.id, "undo": "rebuild", "level": "show"}
            for s in plan.steps
        ]

    w = Walk(monkeypatch, tmp_path, ["no", "no"])
    w.review = review
    same = w.body(REFS[0])
    w.gh.issues[REFS[1]]["body"] = same
    monkeypatch.setattr(
        tools,
        "reviewer_for_each",
        functools.partial(tools.reviewer_for_each, reviewer=review),
    )
    cli.runbook_issue(*REFS[:2], each=True)
    assert [p["steps"][0]["level"] for p in w.plans] == ["show", "discuss"]


# --- what is said at the end ------------------------------------------------------------


@pytest.mark.parametrize(
    "results, row, says",
    [
        (["ok", "ok"], {"action": "closed"}, "done, and its issue is closed"),
        (["already-done"], {"action": "closed"}, "done, and its issue is closed"),
        (["ok"], {"action": "attempted"}, "failed: its check does not pass"),
        (["ok"], {"action": "error", "reason": "no gh"}, "it ran; its issue was not"),
        (["done-earlier"], None, "it ran before, and nothing ran now"),
        (
            ["already-done"],
            {"action": "open", "reason": "no"},
            "nothing ran; its issue",
        ),
        (["ok", "skipped"], None, "failed: s2 skipped"),
        (["ok", "held"], None, "failed: s2 held"),
        (["needs-terminal"], None, "failed: s1 needs-terminal"),
    ],
)
def test_done_is_said_of_a_closed_issue_alone(results, row, says):
    steps = [{"step": f"s{n}", "result": r} for n, r in enumerate(results, 1)]
    said = how_it_ended({"steps": steps, "issues": [row] if row else []})
    assert said.startswith(says) and ("done, " in said) == ("closed" in says)


@pytest.mark.parametrize("already_done", [False, True])
def test_ctrl_c_in_a_step_or_in_the_closing_check_stops_the_walk(
    monkeypatch, tmp_path, capsys, already_done
):
    w = Walk(monkeypatch, tmp_path, ["yes", "yes"])
    stopped = {"plan": "p", "hash": "h", "mode": "terminal", "interrupted": True}
    monkeypatch.setattr(
        tools, "runbook_run", lambda *a, **kw: {**stopped, "steps": [], "issues": []}
    )
    if already_done:
        w.made(REFS[0]).touch()
        monkeypatch.setattr(rr, "plan_check", lambda c: rr.PredicateOutcome(0, ""))
    with pytest.raises(KeyboardInterrupt):
        cli.runbook_issue(*REFS, each=True)
    assert len(w.questions) == (0 if already_done else 1) and len(w.plans) == 1
    assert "me/r#1: stopped here" in capsys.readouterr().out


def test_two_names_of_one_issue_are_asked_once(monkeypatch, tmp_path, capsys):
    w = Walk(monkeypatch, tmp_path, ["no", "no"])
    one = tools.runbook_issue
    monkeypatch.setattr(
        tools, "runbook_issue", lambda ref, **kw: {**one(ref, **kw), "issue": REFS[0]}
    )
    cli.runbook_issue(*REFS[:2], each=True)
    assert len(w.questions) == 1
    assert "me/r#2: not run: the same issue as me/r#1" in capsys.readouterr().out
