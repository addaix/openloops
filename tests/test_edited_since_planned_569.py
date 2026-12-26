"""A saved plan does not run a command that was changed in its issue since (#569)."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

import pytest

from openloops import __main__ as cli
from openloops import issue_now
from openloops import runbook_run as rr
from openloops import tools
from openloops.obligations import PredicateOutcome
from openloops.runbook import Plan, Step, plan_hash, split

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


def test_a_command_given_in_a_later_comment_is_a_change(batch):
    row, store, issues = batch
    comment = {"body": "Rather:\n```bash\ntouch right\n```", "createdAt": "2099-01-01T00:00:00Z"}  # fmt: skip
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
    assert "cannot tell whether it was made from" in asked[0]


def test_a_dry_run_asks_nothing_and_says_an_edit(batch):
    row, store, issues = batch
    report, _ = _run(row["plan"], store, _raises, ask=pytest.fail, dry_run=True)
    assert {s["result"] for s in report["steps"]} == {"would-run"}
    _corrected(issues)
    report, _ = _run(row["plan"], store, issues, ask=pytest.fail, dry_run=True)
    assert "me/r#2 was changed" in report["refused"]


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
    assert _run(part["plan"], store, issues)[1] == ALL[1:]  # a task left out may change
    _corrected(issues)
    assert _run(part["plan"], store, issues, dry_run=True)[0]["refused"]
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
# A plan that an agent wrote: what its issues say is noted when it is saved.


HOUR = timedelta(hours=1)


def _ago(hours):
    return (datetime.now(timezone.utc) - hours * HOUR).isoformat(timespec="seconds")


def _written(command="touch rewritten", plan_id="p7", **kw):
    step = Step("s1", "me/r#7", command, check="test -f x")
    return Plan(plan_id, kw.pop("created", _ago(3)), steps=[step], **kw)


def _save(tmp_path, plan, body=QUIET, *, edited=None, comments=()):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan.to_dict()), encoding="utf-8")
    history = {
        "body": body,
        "createdAt": _ago(900),
        "lastEditedAt": edited,
        "author": {"login": "me"},
        "userContentEdits": {"totalCount": 0, "nodes": []},
        "comments": {"nodes": list(comments)},
    }
    kw = {"store": str(tmp_path / "s"), "login": "me", "help_of": lambda *a, **k: None}
    row = tools.runbook_save(str(path), history_of=lambda ref: history, **kw)
    kept = rr.load_plan(plan.id, store=rr.runbooks_store(kw["store"]))
    return row.get("unsure", []), issue_now.compared(kept, "me/r#7", history).state


KNOWN, ASKED = ([], ""), (["me/r#7"], issue_now.UNKNOWN)
LOUD = QUIET.replace("quiet", "loud")


def test_saving_notes_what_the_issue_says(tmp_path):
    assert _save(tmp_path, _written()) == KNOWN
    kept = rr.load_plan("p7", store=rr.runbooks_store(str(tmp_path / "s")))
    assert issue_now.compared(kept, "me/r#7", {"body": LOUD}).state == issue_now.CHANGED


@pytest.mark.parametrize("plan_id", ["p7", "p8"])
def test_a_new_date_or_a_new_id_is_no_new_reading(tmp_path, plan_id):
    assert _save(tmp_path, _written()) == KNOWN
    again = _written(plan_id=plan_id, created=_ago(0))
    for _ in range(2):  # nor is saving it twice
        assert _save(tmp_path, again, LOUD, edited=_ago(1)) == ASKED
    # another command was written after reading
    fresh = _written("touch loudly", plan_id=plan_id, created=_ago(0))
    assert _save(tmp_path, fresh, LOUD, edited=_ago(1)) == KNOWN


def test_nor_for_a_plan_saved_before_the_digests(tmp_path):
    store = rr.runbooks_store(str(tmp_path / "s"))
    rr.save_plan(_written(), store=store)
    again = _written(created=_ago(0))
    assert (
        _save(tmp_path, again, edited=_ago(5)) == KNOWN
    )  # it was read after that edit
    rr.save_plan(_written(), store=store)
    assert _save(tmp_path, again, edited=_ago(1)) == ASKED


@pytest.mark.parametrize(
    "created, edited, found",
    [(_ago(1), _ago(2), KNOWN), (_ago(2), _ago(1), ASKED), ("soon", _ago(1), ASKED),
     (_ago(1)[:19], _ago(2), ASKED), (_ago(1)[:19], _ago(20), KNOWN)],
)  # fmt: skip
def test_an_issue_edited_after_the_plan_was_made(tmp_path, created, edited, found):
    """A date with no time zone may be hours earlier than it reads."""
    assert _save(tmp_path, _written(created=created), edited=edited) == found


@pytest.mark.parametrize("posted, found", [(4, KNOWN), (1, ASKED)])
def test_a_command_in_a_comment_after_the_plan_was_made(tmp_path, posted, found):
    comment = {"body": "```bash\ntouch right\n```", "createdAt": _ago(posted),
               "author": {"login": "me"}}  # fmt: skip
    assert _save(tmp_path, _written(), comments=[comment]) == found


def test_what_is_the_issues_own_words_needs_no_vouching(tmp_path):
    (block,) = issue_now._taken({"body": QUIET})[0]
    plan = _written(block)
    plan.steps[0].check = issue_now._taken({"body": QUIET})[1]
    assert _save(tmp_path, plan, edited=_ago(0)) == KNOWN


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
            {"data": {a: {"issue": {"body": rows[r]}} for a, r in refs.items()}}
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
             '{"data": {"i0": {"issue": {"body": null}}}}'],
)  # fmt: skip
def test_an_answer_of_another_shape_is_not_a_read(said):
    assert issue_now.read_now(["o/r#1"], gh=lambda args: (0, said)) == {"o/r#1": None}
    good = '{"data": {"i0": {"issue": {"body": "b"}}}}'
    assert issue_now.read_now(["o/r#1"], gh=lambda args: (1, good)) == {"o/r#1": None}
