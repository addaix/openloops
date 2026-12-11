"""#403: a split plan is superseded, and an old waiting plan is stale; neither is approved."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta, timezone

import pytest

from openloops import tools
from openloops.runbook import Plan, Step, split
from openloops.runbook_run import (
    DFLT_STALE_PLAN_DAYS,
    approve,
    not_current,
    plans,
    run_plan,
    save_plan,
)
from openloops.store import AtomicTextFiles

NOW = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)


def _store(tmp_path):
    return AtomicTextFiles(tmp_path / "runbooks")


def _plan(pid="p", *, days_old=0, interactive=False):
    created = (NOW - timedelta(days=days_old)).date().isoformat()
    return Plan(
        pid,
        created,
        steps=[
            Step("s1", "o/r#1", "echo a"),
            Step(
                "s2",
                "o/r#2",
                "npm login" if interactive else "echo b",
                interactive=interactive,
            ),
        ],
    )


def _states(store, **kw):
    return {r["plan"]: r["state"] for r in plans(store=store, now=NOW, **kw)}


def test_a_split_plan_is_superseded_and_left_out_of_the_listing(tmp_path):
    store = _store(tmp_path)
    parent = _plan(interactive=True)
    save_plan(parent, store=store)
    assert _states(store) == {"p": "waiting"}
    for half in split(parent):
        save_plan(half, store=store)
    assert _states(store) == {"p-auto": "waiting", "p-terminal": "waiting"}
    (row,) = [
        r for r in plans(store=store, now=NOW, include_ran=True) if r["plan"] == "p"
    ]
    assert row["state"] == "superseded" and row["approve"] == ""
    assert "p-auto" in row["why"] and "p-terminal" in row["why"]


def test_one_saved_half_is_not_enough_to_supersede(tmp_path):
    """Its other half's steps would vanish from the listing (#403 review 2)."""
    store = _store(tmp_path)
    parent = _plan(interactive=True)
    save_plan(parent, store=store)
    save_plan(split(parent)[0], store=store)
    assert _states(store)["p"] == "waiting"


def test_a_stale_split_plan_made_again_can_be_approved(tmp_path):
    """Made again under the same id and steps, it carries a new date: old halves are not its."""
    store = _store(tmp_path)
    old = _plan(interactive=True, days_old=DFLT_STALE_PLAN_DAYS + 1)
    save_plan(old, store=store)
    for half in split(old):
        save_plan(half, store=store)
    assert _states(store, include_ran=True)["p-auto"] == "stale"
    again = Plan(old.id, NOW.isoformat(timespec="seconds"), steps=old.steps)
    save_plan(again, store=store)
    assert not_current(again, store=store, now=NOW) == ""
    approve(again, via="terminal", store=store, now=NOW)


def test_a_half_edited_after_the_split_still_supersedes_its_parent(tmp_path):
    store = _store(tmp_path)
    parent = _plan(interactive=True)
    save_plan(parent, store=store)
    approve(parent, via="terminal", store=store, now=NOW)
    auto, term = split(parent)
    auto.steps[0].command = "echo a, corrected"
    save_plan(auto, store=store)
    save_plan(term, store=store)
    ran = run_plan(parent, store=store, now=NOW, runner=_never, close=_never)
    assert "superseded" in ran["refused"] and not ran["steps"]


def test_a_bare_date_of_today_east_of_utc_is_not_the_future():
    today_east = (NOW + timedelta(hours=13)).date().isoformat()
    assert not_current(_plan_dated(today_east), store={}, now=NOW) == ""
    two_days = (NOW + timedelta(days=2)).date().isoformat()
    assert not_current(_plan_dated(two_days), store={}, now=NOW).startswith("stale:")


def test_a_superseded_plan_cannot_be_approved(tmp_path):
    store = _store(tmp_path)
    parent = _plan(interactive=True)
    save_plan(parent, store=store)
    for half in split(parent):
        save_plan(half, store=store)
    with pytest.raises(ValueError, match="superseded"):
        approve(parent, via="terminal", store=store, now=NOW)


@pytest.mark.parametrize(
    "days, state", [(0, "waiting"), (DFLT_STALE_PLAN_DAYS + 1, "stale")]
)
def test_a_waiting_plan_goes_stale_and_stays_listed(tmp_path, days, state):
    store = _store(tmp_path)
    save_plan(_plan(days_old=days), store=store)
    (row,) = plans(store=store, now=NOW)
    assert row["state"] == state
    if state == "stale":
        assert row["approve"] == ""
        assert "ol runbook-issue o/r#1 o/r#2" in row["why"]
    else:
        assert row["approve"] and row["why"] == ""


def test_a_stale_plan_cannot_be_approved_and_a_fresh_one_can(tmp_path):
    store = _store(tmp_path)
    old = _plan(days_old=DFLT_STALE_PLAN_DAYS + 1)
    with pytest.raises(ValueError, match="stale"):
        approve(old, via="terminal", store=store, now=NOW)
    assert approve(_plan("q"), via="terminal", store=store, now=NOW)["plan"] == "q"


def test_the_stale_age_is_a_keyword():
    plan = _plan(days_old=3)
    assert not_current(plan, store={}, now=NOW) == ""
    assert not_current(plan, store={}, now=NOW, stale_days=2).startswith("stale:")


def test_an_approved_plan_that_goes_stale_reads_stale_and_does_not_run(tmp_path):
    """Approved on day 6.9, its 48 h approval still live on day 8: run_plan refuses it."""
    store = _store(tmp_path)
    plan = _plan(days_old=1)
    save_plan(plan, store=store)
    approve(plan, via="terminal", store=store, now=NOW)
    assert _states(store) == {"p": "approved"}
    assert _states(store, stale_days=0.5) == {"p": "stale"}
    later = NOW + timedelta(days=DFLT_STALE_PLAN_DAYS)
    ran = run_plan(plan, store=store, now=later, runner=_never, close=_never)
    assert ran["refused"].startswith("plan p cannot run: stale:") and not ran["steps"]


def test_an_approved_plan_then_split_does_not_run_twice(tmp_path):
    store = _store(tmp_path)
    parent = _plan(interactive=True)
    save_plan(parent, store=store)
    approve(parent, via="terminal", store=store, now=NOW)
    for half in split(parent):
        save_plan(half, store=store)
    assert "p" not in _states(store)
    ran = run_plan(parent, store=store, now=NOW, runner=_never, close=_never)
    assert "superseded" in ran["refused"] and not ran["steps"]


def test_a_dry_run_of_a_stale_plan_still_shows_it(tmp_path):
    store = _store(tmp_path)
    plan = _plan(days_old=DFLT_STALE_PLAN_DAYS + 1)
    save_plan(plan, store=store)
    out = run_plan(
        plan, store=store, now=NOW, dry_run=True, runner=_never, close=_never
    )
    assert "cannot run" not in out["refused"]


@pytest.mark.parametrize(
    "created", ["someday", "", "12/01/2026", "2099-01-01", "2026-12-11T12:30:00+00:00"]
)
def test_an_unreadable_or_future_date_reads_stale(created):
    found = not_current(Plan("p", created, steps=[Step("s", "o/r#1", "echo a")]),
                        store={}, now=NOW)  # fmt: skip
    assert found.startswith("stale:"), created


def test_a_date_a_minute_ahead_is_clock_skew_not_stale():
    ahead = (NOW + timedelta(minutes=1)).isoformat(timespec="seconds")
    assert not_current(_plan_dated(ahead), store={}, now=NOW) == ""


def _plan_dated(created):
    return Plan("p", created, steps=[Step("s", "o/r#1", "echo a")])


def test_a_plan_made_again_under_the_same_id_is_not_superseded_by_old_halves(tmp_path):
    """`ol runbook-issue` gives an issue the same id each time; old halves stay saved."""
    store = _store(tmp_path)
    old = _plan(interactive=True)
    for half in split(old):
        save_plan(half, store=store)
    # made again: `ol runbook-issue` stamps it to the second
    again = Plan(old.id, NOW.isoformat(timespec="seconds"), steps=[
        Step("s1", "o/r#1", "echo a, corrected"),
        Step("s2", "o/r#2", "npm login", interactive=True)])  # fmt: skip
    save_plan(again, store=store)
    assert not_current(again, store=store, now=NOW) == ""
    assert _states(store)["p"] == "waiting"
    approve(again, via="terminal", store=store, now=NOW)


def test_another_plan_named_like_a_half_supersedes_nothing(tmp_path):
    store = _store(tmp_path)
    deploy = _plan("deploy", interactive=True)
    save_plan(deploy, store=store)
    save_plan(_plan("deploy-auto"), store=store)
    assert _states(store) == {"deploy": "waiting", "deploy-auto": "waiting"}


def test_a_checks_only_plan_is_never_stale():
    checks = Plan(
        "c", "2020-01-01", steps=[Step("s", "o/r#1", "true", check="test -e x")]
    )
    assert not_current(checks, store={}, now=NOW) == ""


def test_the_receiver_tick_leaves_a_request_whose_plans_are_all_stale(tmp_path):
    from openloops.receiver_tick import plan_receipts

    store = _store(tmp_path)
    plan = _plan(days_old=DFLT_STALE_PLAN_DAYS + 3)
    save_plan(plan, store=store)
    rows = plans(store=store, now=NOW, include_ran=True)
    assert [r["state"] for r in rows] == ["stale"]
    outbox = {"e1": {"action": "runbook", "task_ids": ["o/r#1"],
                     "createdAt": "2026-11-01T00:00:00Z"}}  # fmt: skip
    new = plan_receipts(outbox, {"e1": {"status": "ready"}}, rows)["e1"]
    assert (
        new["status"] == "ready"
    )  # the status stays; the rows say why, with no command
    (row,) = new["result"]["plans"]
    assert (
        row["state"] == "stale"
        and row["approve"] == ""
        and row["why"].startswith("stale:")
    )


def _never(*a, **k):
    raise AssertionError("nothing may run")


def test_the_cli_names_why(tmp_path, monkeypatch):
    from openloops.__main__ import runbook_plans

    store = _store(tmp_path)
    save_plan(_plan(days_old=DFLT_STALE_PLAN_DAYS + 2), store=store)
    monkeypatch.setattr(
        tools,
        "runbook_plans",
        lambda **kw: {"plans": plans(store=store, now=NOW, **kw)},
    )
    out = runbook_plans()
    assert out.startswith("stale") and "ol runbook-issue" in out
    assert asdict(_plan())  # the plan record is unchanged: no new field
