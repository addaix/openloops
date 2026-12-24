"""#508, points 3 and 5: one damaged run plan, approval or report stops no other, and `ol
snooze` says when no push will come.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from openloops import __main__ as cli
from openloops import remind as R
from openloops import receiver_tick, runbook_run, tools
from openloops.loops import Loop
from openloops.runbook import Plan, Step, plan_hash, split
from openloops.receiver_tick import plan_receipts
from openloops.runbook_run import approve, plans, run_plan, runbooks_store, save_plan

NOW = datetime.now(timezone.utc)
GOOD = {"id": "bad", "created": NOW.isoformat(), "steps": []}
STEP = {"id": "s1", "issue": "o/r#1", "command": "touch a"}


def _with_plan(tmp_path):
    store = runbooks_store(tmp_path / "runbooks")
    plan = Plan("good", NOW.isoformat(), steps=[Step(**STEP)])
    save_plan(plan, store=store)
    return store, plan


SHAPES = ["null", "[]", '"x"', "5", "{}", "", '{"id"', "[" * 100_000]
BAD_PLANS = SHAPES + [
    json.dumps({**GOOD, **change})
    for change in (
        {"id": 5},
        {"steps": 5},
        {"steps": [5]},
        {"steps": "x"},
        {"steps": [{"id": "s1"}]},
        {"steps": [{**STEP, "command": None}]},
        {"steps": [STEP], "discuss": [5]},
        {"steps": [STEP], "skipped": 5},
        {"schema": []},
    )
]
#: Odd, and still shown or said.
ODD_PLANS = [
    json.dumps({**GOOD, "steps": [{**STEP}], **change})
    for change in (
        {"created": 5},
        {"created": ["x"]},
        {"title": ["x"]},
        {"page": 5},
        {"steps": [{**STEP, "after": 5, "review": [1], "rewrites": [1]}]},
        {"steps": [{**STEP, "level": 5, "reasons": 5}]},
    )
]


@pytest.mark.parametrize("text", BAD_PLANS, ids=range(len(BAD_PLANS)))
def test_one_damaged_plan_hides_no_other(tmp_path, text):
    store, _ = _with_plan(tmp_path)
    store["plans/bad.json"] = text
    unreadable: list[dict] = []
    rows = plans(store=store, include_ran=True, unreadable=unreadable)
    assert [r["plan"] for r in rows] == ["good"]
    assert [u["plan"] for u in unreadable] == ["bad"] and unreadable[0]["why"]


@pytest.mark.parametrize("text", ODD_PLANS, ids=range(len(ODD_PLANS)))
def test_an_odd_plan_is_shown_or_said(tmp_path, text):
    store, _ = _with_plan(tmp_path)
    store["plans/bad.json"] = text
    unreadable: list[dict] = []
    rows = plans(store=store, include_ran=True, unreadable=unreadable)
    found = [r["plan"] for r in rows] + [u["plan"] for u in unreadable]
    assert sorted(found) == ["bad", "good"]


def test_the_list_says_what_it_could_not_read(tmp_path, monkeypatch):
    store, _ = _with_plan(tmp_path)
    (tmp_path / "runbooks" / "plans" / "bad.json").write_bytes(b"\xff\xfe\x00")
    report = tools.runbook_plans(store=str(tmp_path / "runbooks"))
    assert report["count"] == 1 and report["unreadable"][0]["plan"] == "bad"
    monkeypatch.setattr(tools, "runbook_plans", lambda **k: report)
    assert "could not be read: bad" in cli.runbook_plans()
    alone = {**report, "plans": [], "count": 0}
    monkeypatch.setattr(tools, "runbook_plans", lambda **k: alone)
    said = cli.runbook_plans()
    assert "no run plans waiting" in said and "could not be read: bad" in said


BAD_REPORTS = [
    {"started": 5},
    {"issues": 5},
    {"issues": [5]},
    {"issues": [{"ref": ["x"], "action": "error"}]},
    {"issues": None},
    {"steps": 5, "issues": [{"ref": "o/r#1"}]},
    {"steps": [5], "issues": [{"ref": "o/r#1"}]},
    {"hash": None},
]
BAD = SHAPES + BAD_REPORTS


@pytest.mark.parametrize("checks_only", [False, True])
@pytest.mark.parametrize("text", BAD, ids=range(len(BAD)))
def test_one_damaged_report_or_approval_hides_no_other_plan(
    tmp_path, text, checks_only
):
    store, _ = _with_plan(tmp_path)
    command = "true" if checks_only else "touch b"
    hurt = Plan("hurt", NOW.isoformat(), steps=[Step("s1", "o/r#2", command)])
    save_plan(hurt, store=store)
    if isinstance(text, dict):
        mode = "checks" if checks_only else "terminal"
        text = json.dumps({"hash": plan_hash(hurt), "mode": mode, **text})
    approve(hurt, via="terminal", store=store)

    def listed():
        unreadable: list[dict] = []
        rows = plans(store=store, include_ran=True, unreadable=unreadable)
        states = {r["plan"]: r["state"] for r in rows}
        states.update({u["plan"]: "unreadable" for u in unreadable})
        assert states["good"] == "waiting" and len(states) == 2
        return states["hurt"]

    store["reports/hurt-20261224T100000Z.json"] = text
    assert listed() == "unreadable"
    store[f"approvals/{plan_hash(hurt)}.json"] = text
    assert listed() in ("waiting", "unreadable")


@pytest.mark.parametrize("text", ["", "{", "{}", "null", b"\xff\xfe", b"\0" * 9])
def test_a_plan_whose_report_is_damaged_does_not_run_its_step_again(tmp_path, text):
    store, plan = _with_plan(tmp_path)
    approve(plan, via="terminal", store=store)
    ran = []

    def runner(command, **kw):
        ran.append(command)
        return 0, ""

    def close(ref, **kw):
        return {"ref": ref, "action": "attempted"}

    kw = dict(store=store, runner=runner, close=close, log_dir=tmp_path / "logs")
    run_plan(plan, **kw)
    [name] = [k for k in store if k.startswith("reports/")]
    path = tmp_path / "runbooks" / name
    path.write_bytes(text if isinstance(text, bytes) else text.encode())
    before = list(ran)
    assert STEP["command"] in before
    with pytest.raises(ValueError, match="may say what already ran"):
        run_plan(plan, **kw)
    assert ran == before


HANDS = Step("s2", "o/r#2", "gh auth login", interactive=True)


@pytest.mark.parametrize("damage", [b"null", b"", b"\xff\xfe"], ids=range(3))
@pytest.mark.parametrize(
    "steps, hurt",
    [
        ([Step(**STEP)], ["p-auto"]),
        ([Step(**STEP), HANDS], ["p-auto", "p-terminal"]),
        ([Step(**STEP), HANDS], ["p-auto"]),
    ],
)
def test_a_damaged_half_does_not_bring_its_parent_back(tmp_path, steps, hurt, damage):
    store = runbooks_store(tmp_path / "runbooks")
    plan = Plan("p", NOW.isoformat(), steps=steps)
    for each in (plan, *(half for half in split(plan) if half.steps)):
        save_plan(each, store=store)
    states = {r["plan"]: r["state"] for r in plans(store=store, include_ran=True)}
    assert states["p"] == "superseded"
    for name in hurt:
        (tmp_path / "runbooks" / "plans" / f"{name}.json").write_bytes(damage)
    [row] = [r for r in plans(store=store) if r["plan"] == "p"]
    assert row["state"] == "stale" and not row["approve"]
    assert hurt[0] in row["why"] and "cannot be read" in row["why"]
    with pytest.raises(ValueError, match="cannot be read"):
        approve(plan, via="terminal", store=store)


def test_a_damaged_parent_does_not_bring_its_old_halves_back(tmp_path):
    store = runbooks_store(tmp_path / "runbooks")
    plan = Plan("p", NOW.isoformat(), steps=[Step(**STEP), HANDS])
    for half in split(plan):
        save_plan(half, store=store)
    store["plans/p.json"] = "{"
    rows = plans(store=store)
    assert {r["plan"]: r["state"] for r in rows} == {
        "p-auto": "stale",
        "p-terminal": "stale",
    }
    assert not any(r["approve"] for r in rows)


def test_a_request_is_not_said_to_have_run_while_a_plan_cannot_be_read():
    asked = {"action": "runbook", "task_ids": ["o/r#1", "o/r#2"], "createdAt": "2026"}
    receipts = {"e1": {"status": "dispatched", "result": {}}}
    ran = {"plan": "a", "state": "ran", "issues": ["o/r#1"], "created": "2026-12"}
    bad = {"plan": "b", "state": "unreadable", "why": "?"}
    assert plan_receipts({"e1": asked}, receipts, [ran])["e1"]["status"] == "ran"
    assert plan_receipts({"e1": asked}, receipts, [ran, bad]) == {}
    waits = {**ran, "state": "waiting"}
    new = plan_receipts({"e1": asked}, receipts, [waits, bad])
    assert new["e1"]["status"] == "ready"


def test_the_receiver_is_told_of_a_plan_it_cannot_read(monkeypatch, tmp_path):
    store, _ = _with_plan(tmp_path)
    store["plans/bad.json"] = "null"
    monkeypatch.setattr(runbook_run, "runbooks_store", lambda: store)
    states = {p["plan"]: p["state"] for p in receiver_tick._local_plans()}
    assert states == {"good": "waiting", "bad": "unreadable"}
    assert "could not be read: bad" in receiver_tick._sync_plans(None, {}, {}, now=NOW)


def test_a_snoozed_proposal_is_not_said_to_be_pushed():
    asked = Loop(
        id="ab12cd",
        title="Ask Ada",
        created="2026-12-01T00:00:00Z",
        proposed_by="agent",
    )
    kit = dict(store={"ab12cd": asked}, deliver=None, settings=R.RemindSettings())
    said = R.snooze("ab12cd", for_=timedelta(hours=2), **kit)
    assert not said["armed"] and "never pushed while it is a proposal" in said["echo"]
    assert "ol organise ab12cd in --accept" not in said["echo"]
    assert "ol organise ab12cd next --accept" in said["echo"]
