"""A saved plan does not run a command that was changed in its issue since (#569)."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

import pytest

from openloops import __main__ as cli
from openloops import issue_now
from openloops import runbook_run as rr
from openloops import tools
from openloops.obligations import PredicateOutcome
from openloops.runbook import Plan, Step, plan_hash, split
from openloops.runbook_issue import plan_from_issue

from test_batch_stops_552 import REFS, _three
from test_runbook import FakeRunner, _closes
from test_runbook_issue import QUIET, _batch

OLD = "touch /nonexistent/q{}"


class Issues:
    """The issues as they stand; ``calls`` is what each read asked for."""

    def __init__(self, gh):
        self.rows = {
            r: {"body": i["body"], "comments": {"nodes": []}}
            for r, i in gh.issues.items()
        }
        self.calls = []

    def __call__(self, refs):
        self.calls.append(list(refs))
        return {ref: self.rows.get(ref) for ref in refs}

    def edit(self, ref, old, new):
        assert old in self.rows[ref]["body"]
        self.rows[ref]["body"] = self.rows[ref]["body"].replace(old, new)


@pytest.fixture
def batch(tmp_path):
    gh = _three()
    row = _batch(gh, tmp_path, REFS)
    return row, rr.runbooks_store(str(tmp_path)), Issues(gh)


def _run(plan_id, store, issues, *, runner=None, approve=True, **kw):
    plan = rr.load_plan(plan_id, store=store)
    if approve:
        rr.approve(plan, via="terminal", store=store)
    runner = runner or FakeRunner({})
    report = rr.run_plan(
        plan,
        store=store,
        runner=runner,
        run_check=lambda c: PredicateOutcome(1, ""),
        close=_closes()[1],
        issues_now=issues,
        **kw,
    )
    return report, runner.ran


class Meanwhile(FakeRunner):
    """Calls *then* while the first command runs."""

    def __init__(self, then, results=None):
        super().__init__(results)
        self.then = then

    def __call__(self, command, **kw):
        if not self.ran:
            self.then()
        return super().__call__(command, **kw)


def _corrected(issues, ref="me/r#2"):
    issues.edit(ref, f"touch /nonexistent/q{ref[-1]}", "touch /nonexistent/right")


ALL = [OLD.format(n) for n in (1, 2, 3)]
FRESH = "cd ~ && ol runbook-issue me/r#1 me/r#2 me/r#3"


# --------------------------------------------------------------------------------
# An edit stops the whole plan.


@pytest.mark.parametrize(
    "old, new",
    [("touch /nonexistent/q2", "touch /nonexistent/right"), ("**Verify:** `", "**Verify:** `true && ")],
)  # fmt: skip
def test_nothing_runs_when_a_command_or_a_verify_line_was_changed(batch, old, new):
    row, store, issues = batch
    issues.edit("me/r#2", old, new)
    report, ran = _run(row["plan"], store, issues, ask=pytest.fail)
    assert ran == [] and report["steps"] == []
    assert "Verify line of me/r#2 was changed after" in report["refused"]
    assert FRESH in report["refused"]
    assert not [k for k in store if k.startswith("reports/")]
    assert rr.plans(store=store)[0]["state"] == "approved"  # not taken for run


def test_an_edit_to_other_text_stops_nothing(batch):
    row, store, issues = batch
    issues.rows["me/r#2"]["body"] += "\r\n\r\nSee also the other one.\r\n"
    issues.rows["me/r#2"]["comments"]["nodes"] = [
        {"body": "Looks good, no command.", "createdAt": "2099-01-01T00:00:00Z"}
    ]
    _, ran = _run(row["plan"], store, issues)
    assert ran == ALL


@pytest.mark.parametrize(
    "given", ["```bash\ntouch right\n```", "**Verify:** `test -f right`"]
)
def test_what_a_later_comment_corrects_is_a_change(batch, given):
    row, store, issues = batch
    comment = {"body": f"Rather:\n{given}", "createdAt": "2099-01-01T00:00:00Z"}
    issues.rows["me/r#2"]["comments"] = {"nodes": [comment]}
    report, ran = _run(row["plan"], store, issues)
    assert ran == [] and "me/r#2 was changed" in report["refused"]
    issues.rows["me/r#2"]["lastEditedAt"] = (
        "2099-01-02T00:00:00Z"  # taken up in the body
    )
    assert _run(row["plan"], store, issues)[1] == ALL


def test_all_are_read_in_one_call_then_each_just_before_its_step(batch):
    row, store, issues = batch
    _run(row["plan"], store, issues)
    assert issues.calls == [REFS, *([ref] for ref in REFS)]


def test_an_edit_while_the_batch_runs_stops_the_rest(batch):
    row, store, issues = batch
    told = []
    runner = Meanwhile(lambda: _corrected(issues))
    report, ran = _run(row["plan"], store, issues, runner=runner, say=told.append)
    assert ran == ALL[:1]
    assert [s["result"] for s in report["steps"]] == ["ok", "held", "held"]
    for held in report["steps"][1:]:
        assert "me/r#2 was changed" in held["why"]
        assert "ol runbook-issue me/r#2 me/r#3" in held["why"]  # the first one is done
    assert sum("was changed" in line for line in told) == 1


def test_a_batch_that_stopped_half_way_does_not_go_on_after_an_edit(batch):
    row, store, issues = batch
    first = FakeRunner({ALL[1]: (1, "wrong flag\n")})
    _, ran = _run(row["plan"], store, issues, runner=first, ask=lambda q: "no")
    assert ran == ALL[:2]
    _corrected(issues)
    report, ran = _run(row["plan"], store, issues, approve=False)
    assert ran == [] and "me/r#2 was changed" in report["refused"]
    assert "ol runbook-issue me/r#2 me/r#3" in report["refused"]
    assert issues.calls[-1] == ["me/r#2", "me/r#3"]


def test_an_edit_to_a_task_that_is_done_stops_nothing(batch):
    row, store, issues = batch
    _run(
        row["plan"],
        store,
        issues,
        runner=FakeRunner({ALL[1]: (1, "")}),
        ask=lambda q: "no",
    )
    _corrected(issues, "me/r#1")
    assert _run(row["plan"], store, issues, approve=False)[1] == ALL[1:]


def test_a_pilot_looks_at_its_own_tasks(batch):
    row, store, issues = batch
    _corrected(issues)
    steps = rr.load_plan(row["plan"], store=store).steps
    assert _run(row["plan"], store, issues, only=[steps[0].id])[1] == ALL[:1]
    assert _run(row["plan"], store, issues, only=[steps[1].id])[1] == []


# --------------------------------------------------------------------------------
# What cannot be told is asked, for the whole plan.


def _raises(refs):
    raise RuntimeError("no network")


@pytest.mark.parametrize("reader", [_raises, lambda refs: {}, lambda refs: None])
@pytest.mark.parametrize(
    "answer, runs", [("yes", True), ("Y ", True), ("", False), ("go", False), (None, False)]
)  # fmt: skip
def test_issues_that_cannot_be_read_are_one_question(batch, reader, answer, runs):
    row, store, _ = batch
    asked = []

    def ask(question):
        asked.append(question)
        if answer is None:
            raise EOFError
        return answer

    report, ran = _run(row["plan"], store, reader, ask=ask)
    assert ran == (ALL if runs else []) and len(asked) == 1
    assert asked[0].count("could not be read") == 3 and FRESH in asked[0]
    assert runs or "could not be read" in report["refused"]


def test_with_nobody_to_ask_the_plan_stops(batch):
    row, store, _ = batch
    report, ran = _run(row["plan"], store, lambda refs: {})
    assert ran == [] and "could not be read" in report["refused"]
    assert rr.plans(store=store)[0]["state"] == "approved"


def test_a_ctrl_c_at_that_question_stops_the_run(batch):
    row, store, _ = batch

    def ask(question):
        raise KeyboardInterrupt

    report, ran = _run(row["plan"], store, lambda refs: {}, ask=ask)
    assert ran == [] and report["interrupted"] and report["refused"]


def test_an_edit_while_that_question_waits_is_seen(batch):
    row, store, issues = batch
    rows, issues.rows = issues.rows, {}

    def ask(question):
        issues.rows = rows
        _corrected(issues)
        return "yes"

    report, ran = _run(row["plan"], store, issues, ask=ask)
    assert ran == [] and "me/r#2 was changed" in report["refused"]


def test_an_issue_that_can_no_longer_be_read_half_way_is_asked_about(batch):
    row, store, issues = batch
    asked = []

    def ask(question):
        asked.append(question)
        return "yes" if len(asked) == 1 else ""

    runner = Meanwhile(issues.rows.clear)
    report, ran = _run(row["plan"], store, issues, runner=runner, ask=ask)
    assert ran == ALL[:2] and len(asked) == 2  # each question is about one issue here
    assert "me/r#2 could not" in asked[0] and "me/r#3 could not" in asked[1]
    assert report["steps"][2]["result"] == "held"


def _agents_plan(store):
    plan = _written()
    plan.created = datetime.now(timezone.utc).isoformat()
    rr.save_plan(plan, store=store)
    return plan


def test_a_yes_is_to_the_text_that_was_there(tmp_path):
    store = rr.runbooks_store(str(tmp_path))
    plan, asked = _agents_plan(store), []
    texts = iter([QUIET, QUIET, QUIET.replace("quiet", "loud")] * 2)

    def ask(question):
        asked.append(question)
        return "yes" if len(asked) == 1 else "no"

    report, ran = _run(
        plan.id, store, lambda refs: {refs[0]: {"body": next(texts)}}, ask=ask
    )
    assert ran == [] and len(asked) == 2 and report["steps"][0]["result"] == "held"
    assert "does not say which text of me/r#7" in asked[0]


def test_a_dry_run_asks_nothing_and_says_an_edit(batch):
    row, store, issues = batch
    report, _ = _run(row["plan"], store, _raises, ask=pytest.fail, dry_run=True)
    assert {s["result"] for s in report["steps"]} == {"would-run"}
    assert "could not be read" in cli._run_report_text(report)
    _corrected(issues)
    report, _ = _run(row["plan"], store, issues, ask=pytest.fail, dry_run=True)
    assert "me/r#2 was changed" in report["refused"]


def _stopped_after_one(row, store, issues, **kw):
    """The first task done, the second failed, the rest left."""
    first = FakeRunner({ALL[1]: (1, "wrong flag\n")})
    return _run(row["plan"], store, issues, runner=first, ask=lambda q: "no", **kw)


def test_a_dry_run_and_the_approval_leave_out_what_is_done(tmp_path, batch):
    row, store, issues = batch
    _stopped_after_one(row, store, issues)
    _corrected(issues, "me/r#1")
    assert not _run(row["plan"], store, issues, dry_run=True)[0]["refused"]
    kw = {"store": str(tmp_path), "issues_now": issues}
    assert tools.runbook_changed(row["plan"], **kw) == []
    _corrected(issues, "me/r#3")
    said = tools.runbook_changed(row["plan"], **kw)
    assert (
        "me/r#3 was changed" in said[0] and "ol runbook-issue me/r#2 me/r#3" in said[-1]
    )


@pytest.mark.parametrize("tty", [True, False])
def test_unread_half_way_the_same_plan_goes_on_later(batch, tty):
    row, store, issues = batch
    rows = dict(issues.rows)
    runner = Meanwhile(issues.rows.clear)
    report, ran = _run(row["plan"], store, issues, runner=runner, tty=tty)
    assert (
        ran == ALL[:1]
        and "run it again when they can be read" in report["steps"][1]["why"]
    )
    assert [p["state"] for p in rr.plans(store=store)] == ["approved"]
    issues.rows = rows
    assert _run(row["plan"], store, issues, approve=False, tty=tty)[1] == ALL[1:]


def test_a_ctrl_c_at_a_question_half_way_is_no_failed_step(batch):
    row, store, issues = batch
    closed, close = _closes()

    def ask(question):
        raise KeyboardInterrupt

    plan = rr.load_plan(row["plan"], store=store)
    rr.approve(plan, via="terminal", store=store)
    report = rr.run_plan(
        plan, store=store, runner=Meanwhile(issues.rows.clear), close=close,
        run_check=lambda c: PredicateOutcome(1, ""), issues_now=issues, ask=ask,
    )  # fmt: skip
    assert [s["result"] for s in report["steps"]] == ["ok", "held", "held"]
    assert report["interrupted"] and [ref for ref, *_ in closed] == ["me/r#1"]


@pytest.mark.parametrize(
    "odd", [{"body": "b", "comments": {"nodes": [None]}}, {"body": 3}, [], "x"]
)
def test_an_answer_that_makes_no_sense_is_not_a_read(batch, odd):
    row, store, issues = batch
    runner = Meanwhile(lambda: issues.rows.update({"me/r#2": odd}))
    report, ran = _run(row["plan"], store, issues, runner=runner)
    assert ran == ALL[:1] and "me/r#2 could not be read" in report["steps"][1]["why"]


def test_a_command_with_no_issue_does_not_run_after_the_stop(tmp_path):
    gh = _three()
    row = _batch(gh, tmp_path, REFS[:2], also=["touch /nonexistent/loose"])
    store, issues = rr.runbooks_store(str(tmp_path)), Issues(gh)
    runner = Meanwhile(lambda: _corrected(issues))
    report, ran = _run(row["plan"], store, issues, runner=runner)
    assert ran == ALL[:1] and {s["result"] for s in report["steps"][1:]} == {"held"}
    assert "1 command(s) that belong to no issue" in report["steps"][1]["why"]


def test_the_order_of_blocks_and_a_block_added_count():
    two = "**Verify:** `test -f b`\n\n```bash\ntouch a\n```\n\n```bash\n{}\n```"
    issue = {"ref": "me/r#9", "title": "", "body": two.format("touch b")}
    plan = plan_from_issue(issue)
    more = issue["body"] + "\n\n```bash\ntouch c\n```"
    turned = two.format("touch a").replace("touch a", "touch b", 1)
    for taken in (plan.taken, {}):
        plan.taken = taken
        assert issue_now.compared(plan, "me/r#9", issue).state == ""
        for body in (more, turned, two.format("touch  b")):
            assert (
                issue_now.compared(plan, "me/r#9", {"body": body}).state
                == issue_now.CHANGED
            )


def test_checks_only_reads_nothing(batch):
    row, store, _ = batch
    report, ran = _run(row["plan"], store, pytest.fail, only_checks=True, approve=False)
    assert ran == [] and not report["refused"]


# --------------------------------------------------------------------------------
# Plans saved before the digests, and what travels with a plan.


def _forget(plan_id, store):
    row = json.loads(store[f"plans/{plan_id}.json"])
    del row["taken"]
    store[f"plans/{plan_id}.json"] = json.dumps(row)


@pytest.mark.parametrize("part", ["touch /nonexistent/q2", "**Verify:** `"])
def test_a_batch_from_before_is_compared_word_for_word(batch, part):
    row, store, issues = batch
    _forget(row["plan"], store)
    assert _run(row["plan"], store, issues, dry_run=True)[0]["refused"] == ""
    issues.edit(
        "me/r#2",
        part,
        part.replace("q2", "right") if "q2" in part else part + "true && ",
    )
    report, ran = _run(row["plan"], store, issues, ask=pytest.fail)
    assert ran == [] and "me/r#2 was changed" in report["refused"]


def test_the_digest_goes_with_a_batch_its_parts_and_its_halves(tmp_path, batch):
    row, store, issues = batch
    plan = rr.load_plan(row["plan"], store=store)
    assert set(plan.taken) == set(REFS)
    part = tools.runbook_leave_out(
        row["plan"], ["me/r#1"], shown_hash=row["hash"], store=str(tmp_path)
    )
    assert set(rr.load_plan(part["plan"], store=store).taken) == set(REFS[1:])
    _corrected(issues, "me/r#1")
    dry = {"dry_run": True}  # a task left out may change
    assert not _run(part["plan"], store, issues, **dry)[0]["refused"]
    _corrected(issues)
    assert _run(part["plan"], store, issues, **dry)[0]["refused"]
    plan.steps[0].interactive = True
    for half in split(plan):
        assert set(half.taken) == {s.issue for s in half.steps}
    odd = {
        "taken": {"no ref": "x", "https://github.com/me/r/issues/1": "d", "me/r#2": 3}
    }
    assert Plan.from_mapping({**plan.to_dict(), **odd}).taken == {
        "me/r#1": "d",
        "me/r#2": "3",
    }
    bare = Plan.from_mapping({**plan.to_dict(), "taken": None})
    assert bare.taken == {} and plan_hash(bare) == plan_hash(plan)


# --------------------------------------------------------------------------------
# The surfaces.


@pytest.mark.parametrize("surface", ["terminal", "page"])
def test_an_edit_while_the_yes_is_awaited_stops_the_plan(
    tmp_path, batch, monkeypatch, surface
):
    row, store, issues = batch
    runner = FakeRunner({})

    def yes(*_, **__):
        _corrected(issues)
        return "yes" if surface == "terminal" else (True, "page")

    def run(plan_id, *, approve_hash, say, ask, **kw):
        tools.runbook_approve(plan_id, hash_prefix=approve_hash, store=str(tmp_path))
        return _run(
            plan_id, store, issues, runner=runner, approve=False, say=say, ask=ask
        )[0]

    monkeypatch.setattr(cli, "_at_terminal", lambda: True)
    monkeypatch.setattr("builtins.input", yes)
    monkeypatch.setattr(tools, "runbook_run", run)
    confirm = yes if surface == "page" else None
    text = cli._approve_and_run(row, what="the batch", via="x", confirm=confirm)
    assert runner.ran == [] and "me/r#2 was changed" in text


def test_the_ol_commands_compare(tmp_path, batch, monkeypatch):
    row, store, issues = batch
    monkeypatch.setattr(issue_now, "read_now", issues)
    monkeypatch.setattr(rr, "runbooks_store", lambda root=None: store)
    assert "but" not in cli.runbook_approve(row["plan"], hash=row["hash"])
    _corrected(issues)
    said = cli.runbook_approve(row["plan"], hash=row["hash"])
    assert "but:" in said and "me/r#2 was changed" in said and FRESH in said
    assert "me/r#2 was changed" in cli.runbook_run(row["plan"])


# --------------------------------------------------------------------------------
# A plan that an agent wrote, from what `ol runbook-read` gave it.


def _written(command="touch rewritten", plan_id="p7", **kw):
    step = Step("s1", "me/r#7", command, check="test -f x")
    made = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return Plan(plan_id, made, steps=[step], **kw)


def _text(body=QUIET, *, edited=None, comments=()):
    """An issue as GitHub gives it to both readers."""
    return {
        "body": body,
        "createdAt": "2020-01-01T00:00:00Z",
        "lastEditedAt": edited,
        "author": {"login": "me"},
        "userContentEdits": {"totalCount": 0, "nodes": []},
        "comments": {"nodes": list(comments)},
    }


def _comment(body, *, at="2020-01-02T00:00:00Z", edited=None):
    return {
        "body": body,
        "createdAt": at,
        "lastEditedAt": edited,
        "author": {"login": "me"},
    }


def _taken(issue):
    return tools.runbook_read(["me/r/7"], issues_now=lambda refs: {refs[0]: issue})[
        "taken"
    ]


def _save(tmp_path, plan, issue):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan.to_dict()), encoding="utf-8")
    kw = {"store": str(tmp_path / "s"), "login": "me", "help_of": lambda *a, **k: None}
    row = tools.runbook_save(str(path), history_of=lambda ref: issue, **kw)
    return row, rr.load_plan(plan.id, store=rr.runbooks_store(kw["store"]))


LOUD = QUIET.replace("quiet", "loud")


def test_what_an_agent_reads_is_the_text_and_its_digest(tmp_path):
    rows = {"me/r#7": _text(comments=[_comment("why")]), "me/r#8": None}
    read = tools.runbook_read(
        ["https://github.com/me/r/issues/7", "me/r#8"], issues_now=lambda refs: rows
    )
    assert read["issues"]["me/r#7"]["body"] == QUIET and read["unread"] == ["me/r#8"]
    row, kept = _save(tmp_path, _written(taken=read["taken"]), rows["me/r#7"])
    assert "unsaid" not in row and kept.taken == read["taken"]
    assert issue_now.compared(kept, "me/r#7", rows["me/r#7"]).state == ""


def test_a_plan_made_from_an_older_text_is_not_saved(tmp_path):
    """Whatever its date and id, and however its commands are worded."""
    old = _taken(_text())
    for plan in (_written(taken=old), _written("touch  other", "p8", taken=old)):
        with pytest.raises(ValueError, match="me/r#7 is another text now") as refused:
            _save(tmp_path, plan, _text(LOUD))
        assert "ol runbook-read me/r#7" in str(refused.value)
    row, _ = _save(tmp_path, _written(taken=_taken(_text(LOUD))), _text(LOUD))
    assert "unsaid" not in row  # read again: nothing is held against it


def test_a_plan_that_does_not_say_what_it_read_is_asked_about(tmp_path):
    row, kept = _save(tmp_path, _written(), _text())
    assert row["unsaid"] == ["me/r#7"] and kept.taken == {}
    found = issue_now.compared(kept, "me/r#7", _text())
    assert found.state == issue_now.UNKNOWN and "does not say which text" in found.why
    ((block,), check) = issue_now._taken(_text())
    own = _written(block, "p8")  # nor when its steps are the issue's own words
    own.steps[0].check = check
    assert _save(tmp_path, own, _text())[0]["unsaid"] == ["me/r#7"]


@pytest.mark.parametrize(
    "ask", ["```\ntouch old\n```", "Run `touch old`.", "- do\n  ```\n  touch old\n  ```",
            "<details>\n\n```bash\ntouch old\n```\n\n</details>"],
)  # fmt: skip
def test_a_command_anywhere_in_the_text_counts_for_an_agents_plan(ask):
    before = _text(f"**Verify:** `test -f x`\n\n{ask}")
    after = {**before, "body": before["body"].replace("old", "right")}
    plan = _written(taken=_taken(before))
    assert issue_now.compared(plan, "me/r#7", before).state == ""
    assert issue_now.compared(plan, "me/r#7", after).state == issue_now.UNKNOWN


@pytest.mark.parametrize(
    "before, after", [("old:", "new:"), ("old:", "old, not before Monday:")]
)
def test_the_text_around_a_command_counts_for_an_agents_plan(tmp_path, before, after):
    """Its step can be the very block, and take its folder from the words before it."""
    text = _text(
        f"**Verify:** `test -f x`\n\nIn `~/{before}\n\n```bash\ntouch made\n```"
    )
    plan = _written("touch made", taken=_taken(text))
    plan.steps[0].cwd = "~/old"
    edited = {**text, "body": text["body"].replace(before, after)}
    assert issue_now.compared(plan, "me/r#7", text).state == ""
    assert issue_now.compared(plan, "me/r#7", edited).state == issue_now.UNKNOWN
    with pytest.raises(ValueError, match="is another text now"):
        _save(tmp_path, plan, edited)
    store = rr.runbooks_store(str(tmp_path / "s"))
    rr.save_plan(plan, store=store)
    report, ran = _run("p7", store, lambda refs: {r: edited for r in refs})
    assert ran == [] and "was edited after this plan was made" in report["refused"]


@pytest.mark.parametrize(
    "comment",
    [
        {"body": "Now:\n**Verify:** `test -f right`", "createdAt": "2099-01-01T00:00:00Z"},
        {"body": "```bash\ntouch right\n```", "createdAt": "2020-01-01T00:00:00Z",
         "lastEditedAt": "2099-01-01T00:00:00Z"},
    ],
)  # fmt: skip
def test_a_fresh_plan_is_refused_for_what_would_stop_it(monkeypatch, comment):
    """Else the line for a fresh plan would lead back to the old text."""
    from openloops import runbook_issue as ri

    real = ri.issue_history
    given = {
        **comment,
        "author": {"login": "me"},
        "userContentEdits": {"totalCount": 0, "nodes": []},
    }

    def history(ref, **kw):
        return {
            **real(ref, **kw),
            "lastEditedAt": "2021-01-01T00:00:00Z",
            "comments": {"nodes": [given]},
        }

    monkeypatch.setattr(ri, "issue_history", history)
    with pytest.raises(ValueError, match="a comment gives"):
        tools._issue_plan("me/r#1", gh=_three(), blockers_of=lambda repo, n: [])


def test_for_an_agents_plan_a_changed_command_stops_and_other_text_asks():
    plan = _written(taken=_taken(_text()))
    states = {
        name: issue_now.compared(plan, "me/r#7", issue).state
        for name, issue in {
            "command": _text(LOUD),
            "check": _text(QUIET.replace("**Verify:** `", "**Verify:** `true && ")),
            "text": _text(QUIET + "\nMore."),
            "line ends": _text(QUIET.replace("\n", "\r\n")),
            "a remark": _text(
                comments=[_comment("Thanks. Check (its Verify line): fails.")]
            ),
            "a comment with a command": _text(
                comments=[_comment("```bash\ntouch y\n```")]
            ),
        }.items()
    }
    assert states == {
        "command": issue_now.CHANGED,
        "check": issue_now.CHANGED,
        "text": issue_now.UNKNOWN,
        "line ends": "",
        "a remark": "",
        "a comment with a command": issue_now.UNKNOWN,
    }


def test_the_command_line_says_how_to_settle_it(tmp_path, monkeypatch):
    monkeypatch.setattr(
        tools,
        "runbook_save",
        lambda *a, **k: {"plan": "p7", "hash": "0" * 64, "unsaid": ["me/r#7"]},
    )
    said = cli.runbook_save("plan.json")
    assert "ol runbook-read me/r#7" in said and "does not start unattended" in said
    monkeypatch.setattr(issue_now, "read_now", lambda refs: {r: _text() for r in refs})
    assert json.loads(cli.runbook_read("me/r#7"))["taken"] == _taken(_text())


# --------------------------------------------------------------------------------
# The reader.


def _github(rows, calls):
    """Answers a query from *rows* as ``gh`` does: an issue that is not there fails it."""

    def gh(args):
        query = args[-1]
        calls.append(query)
        asked = re.findall(
            r'(i\d+): repository\(owner: "(.*?)", name: "(.*?)"\) \{ issue\(number: (\d+)\)',
            query,
        )
        assert "lastEditedAt" in query and "comments(last: 100)" in query
        refs = {alias: f"{o}/{r}#{n}" for alias, o, r, n in asked}
        if missing := [r for r in refs.values() if r not in rows]:
            return 1, f"gh: Could not resolve to an Issue ({missing[0]})"
        return 0, json.dumps(
            {
                "data": {
                    a: {"issue": {"body": rows[r], "comments": {"nodes": []}}}
                    for a, r in refs.items()
                }
            }
        )

    return gh


def test_many_issues_are_read_in_few_calls(tmp_path):
    refs = [f"o/r#{n}" for n in range(1, issue_now.PER_CALL + 3)]
    rows, calls = {ref: f"text of {ref}" for ref in refs}, []
    read = issue_now.read_now([*refs, refs[0]], gh=_github(rows, calls))
    assert len(calls) == 2 and {r: i["body"] for r, i in read.items()} == rows


def test_one_issue_that_does_not_exist_leaves_the_others_read():
    refs, calls = [f"o/r#{n}" for n in range(1, 21)], []
    rows = {ref: "text" for ref in refs if ref != "o/r#7"}
    read = issue_now.read_now(refs, gh=_github(rows, calls))
    assert [r for r, i in read.items() if i is None] == ["o/r#7"] and len(calls) < 12


def test_a_failed_call_is_not_repeated():
    calls = []
    read = issue_now.read_now(REFS, gh=lambda args: calls.append(1) or (1, "HTTP 502"))
    assert read == dict.fromkeys(REFS) and len(calls) == 1


@pytest.mark.parametrize(
    "said", ["", "[]", "null", '{"data": null}', '{"data": []}', '{"data": {"i0": []}}',
             '{"data": {"i0": {"issue": {"body": null, "comments": {"nodes": []}}}}}',
             '{"data": {"i0": {"issue": {"body": "b", "comments": null}}}}'],
)  # fmt: skip
def test_an_answer_of_another_shape_is_not_a_read(said):
    assert issue_now.read_now(["o/r#1"], gh=lambda args: (0, said)) == {"o/r#1": None}
    good = '{"data": {"i0": {"issue": {"body": "b", "comments": {"nodes": []}}}}}'
    assert issue_now.read_now(["o/r#1"], gh=lambda args: (1, good)) == {"o/r#1": None}


def test_a_task_waits_on_a_decision_closed_by_voice():
    """Closing it answered nothing (ADR-020), so what waits on it does not run."""
    labels = [{"name": "needs-decision"}, {"name": "closed-by-voice"}]
    decision = {"number": 7, "state": "closed", "labels": labels}
    with pytest.raises(ValueError, match="without an answer: me/r#7"):
        tools._issue_plan("me/r#1", gh=_three(), blockers_of=lambda repo, n: [decision])
