"""A reminder that fired and is still open comes back the next morning, capped per loop
and within a budget per morning, or waits in the weekly review (#389)."""

from datetime import datetime, timedelta, timezone

import pytest

from openloops import loops as L
from openloops import remind as R
from openloops.gtd import GTD

UTC = timezone.utc
NOW = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)
POLICY = L.Rearm(zone=UTC)
SETTINGS = R.RemindSettings(tz="UTC")


def _fired(id, *, at=NOW, **extra):
    """A loop created an hour before ``at`` that fired (``woke``) at ``at``."""
    loop = L.new_loop(
        f"loop {id}", remind_at=at, now=at - timedelta(hours=1), id=id, **extra
    )
    return L.mark(loop, at, "woke", state="input-required")


def _rearmed(loop, at, n):
    target = L.iso(POLICY.morning_after(at))
    return L.mark(
        loop,
        at,
        "rearmed",
        state="submitted",
        remind_at=target,
        detail={"for": target, "count": n},
    )


def _rearm_actions(loops, now=NOW, policy=POLICY):
    return [a for a in L.evaluate(loops, now, rearm=policy) if a["action"] == "rearm"]


def test_a_fired_open_loop_comes_back_the_next_morning():
    (action,) = _rearm_actions([_fired("a")])
    assert action == {
        "action": "rearm",
        "id": "a",
        "at": "2026-12-02T09:00:00Z",
        "count": 1,
    }


def test_the_cap_stops_it_and_the_review_keeps_it():
    loop = _fired("a")
    for n in (1, 2):  # came back twice, fired again each time
        when = NOW + timedelta(days=n)
        loop = L.mark(_rearmed(loop, when - timedelta(hours=1), n), when, "woke",
                      state="input-required")  # fmt: skip
    assert L.rearms(loop) == 2
    assert _rearm_actions([loop], now=NOW + timedelta(days=2)) == []
    later = NOW + timedelta(days=2)
    fired = next(
        s for s in GTD().review([loop], later)["sections"] if s["name"] == "fired"
    )
    assert [r["id"] for r in fired["rows"]] == ["a"]
    assert "pushed 3 times" in fired["rows"][0]["why"]


def test_the_budget_lets_only_so_many_back_on_one_morning_the_rest_take_the_next():
    loops = [_fired(f"l{i}", at=NOW - timedelta(minutes=i)) for i in range(5)]
    loops[4] = L.Loop.from_dict({**loops[4].to_dict(), "due": "2026-12-03T00:00:00Z"})
    got = [(a["id"], a["at"][:10]) for a in _rearm_actions(loops)]
    # The one with a deadline first, then the oldest pushes; the 4th and 5th wait a day.
    assert got == [
        ("l4", "2026-12-02"), ("l3", "2026-12-02"), ("l2", "2026-12-02"),
        ("l1", "2026-12-03"), ("l0", "2026-12-03"),
    ]  # fmt: skip


def test_the_budget_counts_what_is_already_coming_back_that_morning():
    earlier = [
        _rearmed(_fired(f"e{i}", at=NOW - timedelta(hours=2)), NOW, 1) for i in range(2)
    ]
    got = [
        (a["id"], a["at"][:10])
        for a in _rearm_actions([*earlier, _fired("x"), _fired("y")])
    ]
    assert got == [
        ("x", "2026-12-02"),
        ("y", "2026-12-03"),
    ]  # 2 already set for the 2nd


def test_no_morning_with_room_in_time_leaves_it_for_the_review():
    tight = L.Rearm(zone=UTC, daily_budget=1, fresh_for=timedelta(hours=20))
    got = [a["id"] for a in _rearm_actions([_fired("a"), _fired("b")], policy=tight)]
    assert got == ["a"]


def test_a_late_tick_brings_it_back_the_next_morning_from_now_not_in_the_past():
    late = NOW + timedelta(hours=20)  # the laptop slept through the 09:00 it was due
    (action,) = _rearm_actions([_fired("a")], now=late)
    assert action["at"] == "2026-12-03T09:00:00Z"


def test_a_loop_that_fires_after_midnight_comes_back_that_morning_not_the_next():
    night = datetime(2026, 12, 2, 0, 30, tzinfo=UTC)
    (action,) = _rearm_actions([_fired("a", at=night)], now=night)
    assert action["at"] == "2026-12-02T09:00:00Z"
    early = datetime(2026, 12, 2, 8, 0, tzinfo=UTC)  # less than min_gap before 09:00
    (action,) = _rearm_actions([_fired("b", at=early)], now=early)
    assert action["at"] == "2026-12-03T09:00:00Z"


def test_only_the_tick_over_every_loop_rearms_never_a_one_loop_settle():
    store, deliver = {}, _Fake()
    store["a"] = _fired("a")
    R._settle(store["a"], store=store, deliver=deliver, settings=SETTINGS, now=NOW)
    assert store["a"].state == "input-required" and L.rearms(store["a"]) == 0


def test_a_rearmed_loop_is_still_what_to_do_now():
    loop = _rearmed(_fired("a"), NOW, 1)
    assert [r["id"] for r in GTD().engage([loop], NOW)] == ["a"]
    assert "came back to you" in GTD().engage([loop], NOW)[0]["why"]


def test_a_log_detail_cannot_overwrite_the_entry():
    with pytest.raises(ValueError, match="cannot set at"):
        L.mark(_fired("a"), NOW, "x", detail={"at": "then"})


def test_a_loop_that_fired_long_ago_waits_in_the_review_instead():
    old = _fired("old", at=NOW - timedelta(days=3))
    assert _rearm_actions([old]) == []
    fired = next(
        s for s in GTD().review([old], NOW)["sections"] if s["name"] == "fired"
    )
    assert [r["id"] for r in fired["rows"]] == ["old"]


def test_filing_it_again_starts_the_count_over():
    loop = _rearmed(_fired("a"), NOW, 1)
    loop = L.mark(_rearmed(loop, NOW, 2), NOW, "woke", state="input-required")
    assert _rearm_actions([loop]) == []
    again = L.snooze(loop, NOW + timedelta(hours=1), NOW)
    again = L.mark(again, NOW + timedelta(hours=1), "woke", state="input-required")
    assert L.rearms(again) == 0
    assert [a["id"] for a in _rearm_actions([again], now=NOW + timedelta(hours=1))] == [
        "a"
    ]


def test_proposals_repeating_loops_and_a_zero_cap_are_never_rearmed():
    proposal = L.Loop.from_dict({**_fired("p").to_dict(), "proposed_by": "agent"})
    repeating = L.Loop.from_dict({**_fired("r").to_dict(), "repeat": {"every_days": 1}})
    assert _rearm_actions([proposal, repeating]) == []
    assert _rearm_actions([_fired("a")], policy=L.Rearm(cap=0, zone=UTC)) == []
    assert [a for a in L.evaluate([_fired("a")], NOW, rearm=None)] == []


def test_a_bad_policy_is_refused():
    with pytest.raises(ValueError, match="counts"):
        L.Rearm(cap=-1)
    with pytest.raises(ValueError):
        L.Rearm(morning="nine")
    assert (
        L.Rearm(morning="9:00").morning == "9:00"
    )  # what the morning setting has always taken
    with pytest.raises(ValueError, match="morning"):
        R.RemindSettings(morning="25:00")


class _Fake:
    def __init__(self):
        self.calls = []

    def schedule(self, loop, *, at, title, text):
        self.calls.append(("schedule", loop.id, at, text))

    def now(self, loop, *, title, text):
        self.calls.append(("now", loop.id, text))

    def cancel(self, loop):
        self.calls.append(("cancel", loop.id))


def test_the_tick_rearms_then_pushes_again_saying_so():
    store, deliver = {}, _Fake()
    store["a"] = _fired("a")
    first = R.tick(store=store, deliver=deliver, settings=SETTINGS, now=NOW,
                   is_closed=lambda ref: None)  # fmt: skip
    assert first["actions"] == {"rearm": 1}
    loop = store["a"]
    assert loop.state == "submitted" and loop.remind_at == "2026-12-02T09:00:00Z"
    assert loop.log[-1]["event"] == "rearmed" and loop.log[-1]["count"] == 1
    # Within the horizon, the next tick arms it, with a text that says it came back.
    R.tick(store=store, deliver=deliver, settings=SETTINGS, now=NOW + timedelta(minutes=1),
           is_closed=lambda ref: None)  # fmt: skip
    (call,) = deliver.calls
    assert call[0] == "schedule" and "Back a 2nd time" in call[3]
    # The review lists it as fired, not as coming up.
    sections = {
        s["name"]: s["rows"] for s in GTD().review([store["a"]], NOW)["sections"]
    }
    assert [r["id"] for r in sections["fired"]] == ["a"]
    assert sections["coming_up"] == []


def test_the_cap_and_budget_are_settings():
    s = R.RemindSettings.from_env(
        {"OPENLOOPS_REMIND_REARM_CAP": "0", "OPENLOOPS_REMIND_REARM_BUDGET": "5",
         "OPENLOOPS_REMIND_REARM_FRESH_DAYS": "1.5", "OPENLOOPS_TZ": "UTC"}
    )  # fmt: skip
    assert (s.rearm.cap, s.rearm.daily_budget, s.rearm.fresh_for) == (
        0, 5, timedelta(days=1.5),
    )  # fmt: skip
    store, deliver = {"a": _fired("a")}, _Fake()
    out = R.tick(
        store=store, deliver=deliver, settings=s, now=NOW, is_closed=lambda r: None
    )
    assert out["actions"] == {} and store["a"].state == "input-required"
    with pytest.raises(ValueError, match="OPENLOOPS_REMIND_REARM_CAP"):
        R.RemindSettings.from_env({"OPENLOOPS_REMIND_REARM_CAP": "two"})
    with pytest.raises(ValueError, match="FRESH_DAYS"):
        R.RemindSettings.from_env({"OPENLOOPS_REMIND_REARM_FRESH_DAYS": "nan"})


def test_settings_do_not_resolve_the_time_zone_when_built():
    """A machine without tz data (Windows without tzdata) can still build the settings."""
    s = R.RemindSettings(tz="Mars/Base")  # not resolved here
    with pytest.raises(ValueError, match="unknown time zone"):
        s.rearm
