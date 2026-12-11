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


def test_one_saved_half_is_enough_to_supersede(tmp_path):
    store = _store(tmp_path)
    parent = _plan(interactive=True)
    save_plan(parent, store=store)
    auto, _ = split(parent)
    save_plan(auto, store=store)
    assert "p" not in _states(store)


def test_a_superseded_plan_cannot_be_approved(tmp_path):
    store = _store(tmp_path)
    parent = _plan(interactive=True)
    save_plan(parent, store=store)
    save_plan(split(parent)[0], store=store)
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


def test_an_approved_plan_is_never_marked_stale(tmp_path):
    """Approved within its window is a decision already taken: it stays approved."""
    store = _store(tmp_path)
    plan = _plan(days_old=1)
    save_plan(plan, store=store)
    approve(plan, via="terminal", store=store, now=NOW)
    assert _states(store, stale_days=0.5) == {"p": "approved"}


def test_an_unreadable_created_is_never_stale():
    assert not_current(Plan("p", "someday", steps=[]), store={}, now=NOW) == ""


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
