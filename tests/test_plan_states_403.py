"""#403: a split plan is superseded, and an old waiting plan is stale; neither is approved."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timedelta, timezone

import pytest

from openloops import tools
from openloops.runbook import Plan, Step, split
from openloops.runbook_run import (
    DFLT_STALE_PLAN_DAYS,
    approval_of,
    approve,
    load_plan,
    not_current,
    plans,
    run_plan,
    runbooks_store,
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


def test_with_one_half_saved_the_parent_stays_listed_but_cannot_run(tmp_path):
    """Its other half's steps would vanish from the listing (#403 review 2), and both it
    and the saved half could run (#444)."""
    store = _store(tmp_path)
    parent = _plan(interactive=True)
    save_plan(parent, store=store)
    approve(parent, via="terminal", store=store, now=NOW)
    save_plan(split(parent)[0], store=store)
    (row,) = [r for r in plans(store=store, now=NOW) if r["plan"] == "p"]
    assert row["state"] == "stale" and row["approve"] == ""
    assert "p-terminal is not saved" in row["why"]
    ran = run_plan(parent, store=store, now=NOW, runner=_never, close=_never)
    assert "p-terminal" in ran["refused"] and not ran["steps"]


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


def test_the_receiver_tick_says_when_all_the_plans_of_a_request_are_stale(tmp_path):
    from openloops.receiver_tick import plan_receipts

    store = _store(tmp_path)
    plan = _plan(days_old=DFLT_STALE_PLAN_DAYS + 3)
    save_plan(plan, store=store)
    rows = plans(store=store, now=NOW, include_ran=True)
    assert [r["state"] for r in rows] == ["stale"]
    outbox = {"e1": {"action": "runbook", "task_ids": ["o/r#1"],
                     "createdAt": "2026-11-01T00:00:00Z"}}  # fmt: skip
    new = plan_receipts(outbox, {"e1": {"status": "ready"}}, rows)["e1"]
    assert new["status"] == "stale"  # not "approve it": the rows say why, with no command
    (row,) = new["result"]["plans"]
    assert (
        row["state"] == "stale"
        and row["approve"] == ""
        and row["why"].startswith("stale:")
    )
    fresh = [{**rows[0], "plan": "q", "state": "waiting"}]
    again = plan_receipts(outbox, {"e1": new}, fresh)["e1"]
    assert again["status"] == "ready"  # a plan made again moves it on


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


def test_a_half_whose_steps_changed_does_not_bring_the_parent_back(tmp_path):
    store = _store(tmp_path)
    parent = _plan(interactive=True)
    parent.steps.append(Step("s3", "o/r#3", "echo c"))
    save_plan(parent, store=store)
    approve(parent, via="terminal", store=store, now=NOW)
    auto, term = split(parent)
    save_plan(auto, store=store)
    save_plan(term, store=store)
    auto.steps.pop()
    save_plan(auto, store=store)
    ran = run_plan(parent, store=store, now=NOW, runner=_never, close=_never)
    assert "superseded" in ran["refused"] and not ran["steps"]


def test_a_half_saved_again_without_its_origin_keeps_it(tmp_path):
    """A planner that writes the file anew drops the field."""
    store = _store(tmp_path)
    parent = _plan(interactive=True)
    save_plan(parent, store=store)
    for half in split(parent):
        save_plan(half, store=store)
    record = split(parent)[0].to_dict()
    del record["split_from"]
    record["steps"][0]["id"] = "s1a"
    save_plan(Plan.from_mapping(record), store=store)
    assert "p" not in _states(store)


def test_a_plan_made_again_takes_over_from_its_old_halves(tmp_path):
    """Both halves approved, then the plan made again with the same commands."""
    store = _store(tmp_path)
    old = _plan(interactive=True)
    save_plan(old, store=store)
    approve(old, via="terminal", store=store, now=NOW)
    halves = split(old)
    for half in halves:
        save_plan(half, store=store)
        approve(half, via="terminal", store=store, now=NOW)
    again = Plan("p", NOW.isoformat(timespec="seconds"), steps=old.steps)
    save_plan(again, store=store)
    assert _states(store) == {"p": "waiting"}  # its approval was the old plan's
    for half in halves:
        ran = run_plan(half, store=store, now=NOW, runner=_never, close=_never)
        assert "p was made again" in ran["refused"] and not ran["steps"]
    for half in split(again):
        save_plan(half, store=store)
    assert _states(store) == {"p-auto": "waiting", "p-terminal": "waiting"}


def test_a_plan_corrected_the_same_day_is_not_its_old_halves(tmp_path):
    """A bare date is the same all day: the halves still hold the old command."""
    store = _store(tmp_path)
    old = _plan(interactive=True)
    for half in split(old):
        save_plan(half, store=store)
    fixed = _plan(interactive=True)
    fixed.steps[0].command = "echo a, corrected"
    save_plan(fixed, store=store)
    assert _states(store) == {"p": "waiting"}


def _saver(tmp_path, store_root):
    """`ol runbook-save`, on fakes: a function of a plan."""
    mine = {
        "body": "",
        "author": {"login": "me"},
        "userContentEdits": {"totalCount": 0, "nodes": []},
        "comments": {"totalCount": 0, "nodes": []},
    }

    def save(plan):
        file = tmp_path / "saved.json"
        file.write_text(json.dumps(plan.to_dict()))
        return tools.runbook_save(
            str(file), store=store_root, help_of=lambda *a, **k: "",
            history_of=lambda ref: mine, login="me",
        )  # fmt: skip

    return save


LOCAL = (NOW + timedelta(hours=1)).replace(tzinfo=None).isoformat()  # now, at UTC+2
AHEAD = (NOW + timedelta(hours=6)).isoformat()


@pytest.mark.parametrize(
    "first, then",
    [
        (NOW.date().isoformat(), NOW.date().isoformat()),
        ((NOW - timedelta(days=9)).isoformat(), NOW.isoformat()),
        (LOCAL, NOW.isoformat()),
        (AHEAD, NOW.isoformat()),
    ],
)
def test_a_corrected_plan_is_saved_before_its_halves(tmp_path, first, then):
    """Dates do not tell which version is the later one: the saved plan does."""
    root = str(tmp_path / "runbooks")
    save, store = _saver(tmp_path, root), runbooks_store(root)
    old = Plan("p", first, steps=_plan(interactive=True).steps)
    with pytest.raises(ValueError, match="p-auto was split from p; save that one first"):
        save(split(old)[0])
    save(old)
    for half in split(old):
        save(half)
    fixed = Plan("p", then, steps=_plan(interactive=True).steps)
    fixed.steps[0].command = "echo a, corrected"
    for half in split(fixed):
        with pytest.raises(ValueError, match="another version of p"):
            save(half)
    save(fixed)
    assert _states(store) == {"p": "waiting"}
    save(split(fixed)[1])
    assert _states(store) == {"p": "stale", "p-terminal": "waiting"}
    save(split(fixed)[0])
    assert _states(store) == {"p-auto": "waiting", "p-terminal": "waiting"}


def test_a_half_written_anew_without_its_origin_is_held_to_the_same_rules(tmp_path):
    root = str(tmp_path / "runbooks")
    save, store = _saver(tmp_path, root), runbooks_store(root)
    old = _plan(interactive=True)
    save(old)
    auto, term = split(old)
    save(auto)
    fixed = _plan(interactive=True)
    fixed.steps[0].command = "echo a, corrected"
    save(fixed)
    anew = Plan("p-auto", NOW.isoformat(), steps=split(fixed)[0].steps)
    with pytest.raises(ValueError, match="another version of p"):
        save(anew)


def test_a_step_moved_to_the_other_half_leaves_the_old_half_behind(tmp_path):
    store = _store(tmp_path)
    old = _plan(interactive=True)
    for plan in (old, *split(old)):
        save_plan(plan, store=store)
    moved = _plan(interactive=True)
    moved.steps[0].interactive = True
    auto, term = split(moved)
    assert not auto.steps
    save_plan(moved, store=store)
    save_plan(term, store=store)
    assert _states(store) == {"p-terminal": "waiting"}


def test_a_half_whose_origin_is_no_text_does_not_break_the_listing(tmp_path):
    store = _store(tmp_path)
    save_plan(_plan("q"), store=store)
    record = split(_plan(interactive=True))[0].to_dict() | {"split_from": None}
    store["plans/p-auto.json"] = json.dumps(record)
    assert _states(store) == {"q": "waiting", "p-auto": "waiting"}


@pytest.mark.parametrize("keeps_origin", [True, False])
def test_a_half_given_a_new_date_is_still_a_half(tmp_path, keeps_origin):
    store = _store(tmp_path)
    parent = _plan(interactive=True, days_old=DFLT_STALE_PLAN_DAYS + 1)
    save_plan(parent, store=store)
    for half in split(parent):
        save_plan(half, store=store)
        half.created = NOW.isoformat(timespec="seconds")
        half.steps[0].command += " again"
        if not keeps_origin:
            half.split_from = ""
        save_plan(half, store=store)
    assert _states(store) == {"p-auto": "waiting", "p-terminal": "waiting"}


def test_the_halves_of_a_half_are_left_behind_with_it(tmp_path):
    store = _store(tmp_path)
    old = _plan(interactive=True, days_old=1)
    save_plan(old, store=store)
    auto, term = split(old)
    auto.steps.append(Step("s9", "o/r#9", "npm login", interactive=True))
    for half in (auto, term, *split(auto)):
        save_plan(half, store=store)
    assert _states(store) == dict.fromkeys(
        ["p-auto-auto", "p-auto-terminal", "p-terminal"], "waiting"
    )
    save_plan(Plan("p", NOW.isoformat(timespec="seconds"), steps=old.steps), store=store)
    assert _states(store) == {"p": "waiting"}


@pytest.mark.parametrize("change", ["note", "skipped"])
def test_a_plan_read_again_can_be_saved_with_both_its_halves(tmp_path, change):
    """What is new may show in one half only; the other is not "only redated" for that."""
    root = str(tmp_path / "runbooks")
    save, store = _saver(tmp_path, root), runbooks_store(root)
    old = _plan(interactive=True)
    old.created = (datetime.now(timezone.utc) - timedelta(days=9)).isoformat()
    for plan in (old, *split(old)):
        save_plan(plan, store=store)
    again = Plan.from_mapping(old.to_dict())
    again.created = datetime.now(timezone.utc).isoformat()
    if change == "note":
        again.steps[0].note = "read again"
    else:
        again.skipped = [{"issue": "o/r#7", "why": "closed since"}]
    for plan in (again, *split(again)):
        save(plan)
    now = datetime.now(timezone.utc)
    assert {r["plan"]: r["state"] for r in plans(store=store, now=now)} == {
        "p-auto": "waiting",
        "p-terminal": "waiting",
    }
    redated = split(again)[1]
    store["plans/p-terminal.json"] = json.dumps(
        redated.to_dict() | {"created": old.created}
    )
    with pytest.raises(ValueError, match="only its date is new"):
        save(redated)


def test_a_stale_plan_reviewed_again_is_not_only_redated(tmp_path):
    root = str(tmp_path / "runbooks")
    save, store = _saver(tmp_path, root), runbooks_store(root)
    old = _plan(days_old=DFLT_STALE_PLAN_DAYS + 1)
    old.created = (datetime.now(timezone.utc) - timedelta(days=9)).isoformat()
    save_plan(old, store=store)
    again = Plan("p", datetime.now(timezone.utc).isoformat(), steps=old.steps)
    with pytest.raises(ValueError, match="only its date is new"):
        save(again)
    again.steps[0].note = "its issue was read again"
    save(again)


def test_halves_saved_before_the_origin_was_kept_are_read_as_before(tmp_path):
    store = _store(tmp_path)
    parent = _plan(interactive=True)
    save_plan(parent, store=store)
    for half in split(parent):
        half.split_from = ""
        save_plan(half, store=store)
    assert _states(store) == {"p-auto": "waiting", "p-terminal": "waiting"}


def test_an_approval_kept_before_it_named_the_date_still_counts(tmp_path):
    store = _store(tmp_path)
    plan = _plan()
    record = approve(plan, via="terminal", store=store, now=NOW)
    key = f"approvals/{record['hash']}.json"
    old = {k: v for k, v in record.items() if k != "created"}
    store[key] = json.dumps(old)
    assert approval_of(plan, store=store, now=NOW) == old


@pytest.mark.parametrize("hours, stale", [(13, False), (15, True)])
def test_a_time_with_no_zone_may_be_as_far_ahead_as_a_bare_date(hours, stale):
    ahead = (NOW + timedelta(hours=hours)).replace(tzinfo=None).isoformat()
    found = not_current(_plan_dated(ahead), store={}, now=NOW)
    assert found.startswith("stale:") is stale


def test_a_new_date_alone_does_not_make_a_stale_plan_current(tmp_path):
    root = str(tmp_path / "runbooks")
    now = datetime.now(timezone.utc)
    old = _plan_dated((now - timedelta(days=9)).isoformat(timespec="seconds"))
    file = tmp_path / "p.json"
    mine = {
        "body": "",
        "author": {"login": "me"},
        "userContentEdits": {"totalCount": 0, "nodes": []},
        "comments": {"totalCount": 0, "nodes": []},
    }

    def save(**changes):
        file.write_text(json.dumps({**old.to_dict(), **changes}))
        return tools.runbook_save(
            str(file), store=root, help_of=lambda *a, **k: "",
            history_of=lambda ref: mine,
            login="me",
        )  # fmt: skip

    save()
    save(page="https://x/p")  # the same date: a page is added
    with pytest.raises(ValueError, match="only its date is new"):
        save(created=now.isoformat(timespec="seconds"))
    assert load_plan("p", store=runbooks_store(root)).created == old.created
    steps = [{**old.to_dict()["steps"][0], "command": "echo b"}]
    save(created=now.isoformat(timespec="seconds"), steps=steps)
