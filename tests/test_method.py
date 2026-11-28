"""The organising method is a seam (ADR-017): the loop record is neutral, GTD is the default and only method, and a different method plugs in through ``method=`` without any other change."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

import pytest

from openloops import loops as L
from openloops import remind as R
from openloops.gtd import GTD, PLACES
from openloops.method import (
    Method,
    Question,
    capture,
    check_place,
    default_method,
    describe,
    organise,
)

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
SETTINGS = R.RemindSettings(tz="UTC")


class FakeDelivery:
    def __init__(self):
        self.calls = []

    def schedule(self, loop, *, at, title, text):
        self.calls.append(("schedule", loop.id))

    def now(self, loop, *, title, text):
        self.calls.append(("now", loop.id))

    def cancel(self, loop):
        self.calls.append(("cancel", loop.id))


def _kit():
    return dict(store={}, deliver=FakeDelivery(), settings=SETTINGS)


def _ids(rows):
    return [r["id"] for r in rows]


def _section(packet, name):
    (section,) = [s for s in packet["sections"] if s["name"] == name]
    return section["rows"]


# -- the seam -----------------------------------------------------------------------


@dataclass(frozen=True)
class Kanban:
    """A second method, written only in this test: columns as places, a WIP limit, pull from Ready."""

    name: str = "kanban"
    places: tuple = ("backlog", "ready", "doing", "finished")
    inbox: str = "backlog"
    default_place: str = "ready"
    questions: tuple = (Question("ready", "Is it ready to pull?"),)
    criteria: tuple = ()
    wip: int = 1

    def clarify(self, answers):
        place = "ready" if answers.get("ready") else "backlog"
        return {
            "place": place,
            "changes": {},
            "do_now": False,
            "close": None,
            "why": place,
        }

    def organise(self, loop, place, now, *, others=(), **fields):
        doing = [o for o in others if o.open and o.list == "doing"]
        if place == "doing" and len(doing) >= self.wip:
            raise ValueError(f"WIP limit {self.wip} reached")
        return {}

    def review(self, loops, now):
        return {"method": self.name, "at": L.iso(now), "sections": [], "counts": {}}

    def engage(self, loops, now, *, limit=None, **criteria):
        ready = sorted(
            (lp for lp in loops if lp.open and lp.list == "ready"),
            key=lambda lp: lp.created,
        )
        return [
            {"id": lp.id, "title": lp.title, "list": lp.list, "why": "top of Ready"}
            for lp in ready[:1]
        ]


def test_the_default_method_is_gtd_and_satisfies_the_protocol():
    method = default_method()
    assert isinstance(method, GTD) and isinstance(method, Method)
    assert describe()["places"] == list(PLACES)
    with pytest.warns(DeprecationWarning):
        assert L.LISTS == PLACES  # the old constant still reads, from the method


def test_another_method_plugs_in_without_touching_the_record_or_the_runner():
    kanban = Kanban()
    assert isinstance(kanban, Method)
    kit = _kit()
    first = R.remind("Write the intro", now=NOW, method=kanban, **kit)
    assert first["list"] == "ready"  # Kanban's default place, not GTD's
    R.remind("Fix the figure", now=NOW + timedelta(minutes=1), method=kanban, **kit)
    (top,) = R.engage(method=kanban, store=kit["store"], now=NOW)
    assert top["id"] == first["id"]
    R.organise(first["id"], "doing", method=kanban, now=NOW, **kit)
    assert kit["store"][first["id"]].list == "doing"
    second = next(k for k in kit["store"] if k != first["id"])
    with pytest.raises(ValueError, match="WIP limit"):  # a rule that counts the others
        R.organise(second, "doing", method=kanban, now=NOW, **kit)
    assert R.review(method=kanban, store=kit["store"], now=NOW)["method"] == "kanban"
    with pytest.raises(ValueError, match="gtd has no list 'ready'"):
        R.remind("x", now=NOW, place="ready", **kit)  # the default, GTD, refuses it


def test_a_stored_loop_from_another_method_still_reads():
    loop = L.new_loop("x", now=NOW, id="loop-k", method=Kanban(), list="doing")
    assert L.Loop.from_dict(loop.to_dict()).list == "doing"


def test_engage_refuses_a_criterion_the_method_does_not_use():
    with pytest.raises(ValueError, match="chooses by context, minutes, energy"):
        R.engage(store={}, now=NOW, colour="red")
    with pytest.raises(ValueError, match="not context"):
        R.engage(method=Kanban(), store={}, now=NOW, context="@mac")


# -- GTD clarify: the workflow decision tree ------------------------------------------


@pytest.mark.parametrize(
    "answers, place, extra",
    [
        ({"actionable": False, "keep": "trash"}, None, {"close": "canceled"}),
        ({"actionable": "no", "keep": "reference"}, "reference", {}),
        (
            {"actionable": False, "keep": "someday", "remind_at": "2027-01-04"},
            "someday",
            {},
        ),
        ({"actionable": True, "minutes": 2}, "next", {"do_now": True}),
        ({"actionable": "true", "minutes": "30"}, "next", {"do_now": False}),
        ({"actionable": True, "delegate_to": "the parser session"}, "waiting", {}),
        ({"actionable": True, "remind_at": "2026-12-01T09:00Z"}, "next", {}),
        (
            {
                "actionable": True,
                "project": "Move flat",
                "contexts": "@phone, @errands",
            },
            "next",
            {},
        ),
    ],
)
def test_clarify_follows_the_gtd_workflow_map(answers, place, extra):
    decision = GTD().clarify(answers)
    assert decision["place"] == place
    for key, value in extra.items():
        assert decision[key] == value
    assert decision["why"]


def test_clarify_reads_answers_by_kind_and_never_silently_trashes():
    assert (
        GTD().clarify({"actionable": "false", "keep": "trash"})["close"] == "canceled"
    )
    with pytest.raises(ValueError, match="trash it, incubate it"):
        GTD().clarify({"actionable": False})
    with pytest.raises(ValueError, match="needs 'actionable'"):
        GTD().clarify({})
    with pytest.raises(ValueError, match="does not ask urgent"):
        GTD().clarify({"actionable": True, "urgent": True})
    with pytest.raises(ValueError, match="yes or no"):
        GTD().clarify({"actionable": "maybe"})
    with pytest.raises(ValueError, match="as an object"):
        GTD().clarify([1, 2])
    with pytest.raises(ValueError, match="list of words"):
        GTD().clarify({"actionable": True, "contexts": 5})
    decision = GTD().clarify(
        {"actionable": True, "project": "P", "contexts": "@phone, @errands"}
    )
    assert decision["changes"] == {"project": "P", "contexts": ("@phone", "@errands")}


# -- organise --------------------------------------------------------------------------


def test_waiting_for_needs_someone_and_merges_what_is_there():
    loop = L.new_loop("Ask the bank", now=NOW, id="loop-a")
    with pytest.raises(ValueError, match="on whom"):
        organise(loop, "waiting", NOW)
    moved = organise(
        loop,
        "waiting",
        NOW,
        waiting={"on": "the bank", "check": {"kind": "gh_closed"}},
    )
    assert moved.waiting == {
        "on": "the bank",
        "check": {"kind": "gh_closed"},
        "since": "2026-11-28T12:00:00Z",
    }
    later = NOW + timedelta(days=2)
    chased = organise(
        moved, "waiting", later, waiting={"chase_at": later + timedelta(days=1)}
    )
    assert chased.waiting["check"] == {"kind": "gh_closed"}  # kept
    assert chased.waiting["since"] == "2026-11-28T12:00:00Z"  # same person: same clock
    other = organise(chased, "waiting", later, waiting={"on": "the notary"})
    assert other.waiting["since"] == L.iso(later)  # someone else: the clock restarts
    assert (
        moved.log[-1]["event"] == "organised"
        and moved.log[-1]["note"] == "next -> waiting"
    )


def test_filing_as_reference_disarms_a_scheduled_push_and_refuses_a_new_one():
    kit = _kit()
    made = R.remind("Read later", in_="2h", now=NOW, **kit)
    assert kit["store"][made["id"]].armed
    row = R.organise(made["id"], "reference", now=NOW, **kit)
    assert row["list"] == "reference" and row["remind_at"] is None and not row["armed"]
    assert ("cancel", made["id"]) in kit["deliver"].calls
    with pytest.raises(ValueError, match="takes no reminder"):
        R.remind("Ref", in_="1h", place="reference", now=NOW, **_kit())


def test_remind_onto_another_list_goes_through_the_methods_rules():
    kit = _kit()
    with pytest.raises(ValueError, match="on whom"):
        R.remind("Hear back", now=NOW, place="waiting", **kit)
    made = R.remind("Learn the cello", in_="2d", place="someday", now=NOW, **kit)
    assert (
        made["list"] == "someday" and made["armed"]
    )  # incubated, with a date to come back


def test_only_an_explicit_acceptance_makes_a_proposal_a_commitment():
    kit = _kit()
    made = R.capture(
        "Book the dentist",
        by="bosun",
        source={"kind": "voice", "quote": "dentist"},
        now=NOW,
        store=kit["store"],
    )
    assert made["list"] == "in" and made["proposed_by"] == "bosun"
    row = R.organise(made["id"], "next", remind_at="1h", by="bosun", now=NOW, **kit)
    assert row["proposed_by"] == "bosun" and not row["armed"]  # filed, still a proposal
    assert kit["deliver"].calls == []  # and a proposal never pushes
    row = R.organise(made["id"], "next", accepted=True, now=NOW, **kit)
    assert row["proposed_by"] is None and row["armed"]


def test_a_fired_loop_given_a_new_time_is_scheduled_again():
    kit = _kit()
    made = R.remind("Call back", in_="1h", now=NOW, **kit)
    R.tick(now=NOW + timedelta(hours=2), **kit)
    assert kit["store"][made["id"]].state == "input-required"
    row = R.organise(
        made["id"], "next", remind_at="2d", now=NOW + timedelta(hours=2), **kit
    )
    assert row["state"] == "submitted" and row["armed"]


def test_organise_refuses_what_the_method_does_not_know():
    loop = L.new_loop("x", now=NOW, id="loop-x")
    with pytest.raises(ValueError, match="no list 'done'"):
        organise(loop, "done", NOW)
    with pytest.raises(ValueError, match="not colour"):
        organise(loop, "next", NOW, colour="red")
    with pytest.raises(ValueError, match="energy is one of"):
        organise(loop, "next", NOW, energy="huge")
    with pytest.raises(ValueError, match="already completed"):
        organise(L.complete(loop, NOW), "next", NOW)
    assert check_place(GTD(), "someday") == "someday"


def test_trash_is_a_cancel_not_a_done():
    kit = _kit()
    made = R.remind("Old idea", in_="1h", now=NOW, **kit)
    row = R.cancel(made["id"], note="trash", now=NOW, **kit)
    assert row["state"] == "canceled" and ("cancel", made["id"]) in kit["deliver"].calls


def test_a_capture_is_never_pushed():
    proposal = capture("x", by="bosun", now=NOW, id="loop-c")
    proposal = replace(proposal, remind_at=L.iso(NOW - timedelta(minutes=1)))
    assert L.evaluate([proposal], NOW) == []


# -- review: the weekly review as exceptions ----------------------------------------------


def test_the_review_lists_only_what_needs_a_decision():
    old = NOW - timedelta(days=10)
    loops = [
        capture("raw capture", by="bosun", now=NOW, id="loop-in"),
        replace(L.new_loop("late capture", now=old, id="loop-in-late", list="in", due=NOW - timedelta(hours=1)), proposed_by="bosun"),
        replace(capture("proposed next", by="bosun", now=NOW, id="loop-prop"), list="next"),
        L.new_loop("late", now=old, id="loop-late", due=NOW - timedelta(days=1)),
        replace(L.new_loop("fired", now=old, id="loop-fired"), state="input-required"),
        L.new_loop("soon", now=NOW, id="loop-soon", remind_at=NOW + timedelta(days=2)),
        L.new_loop("far", now=NOW, id="loop-far", remind_at=NOW + timedelta(days=30)),
        L.new_loop("chase me", now=old, id="loop-w1", list="waiting", waiting={"on": "Ann", "since": L.iso(old)}),
        L.new_loop("not yet", now=NOW, id="loop-w2", list="waiting", waiting={"on": "Bo", "since": L.iso(NOW)}),
        L.new_loop("idea", now=old, id="loop-some", list="someday", project="Garden"),
        L.new_loop("in limbo", now=old, id="loop-limbo", list="in", project="Taxes"),
        L.new_loop("moving", now=NOW, id="loop-moving", project="House"),
        L.complete(L.new_loop("closed", now=NOW, id="loop-closed", project="House"), NOW),
    ]  # fmt: skip
    packet = GTD().review(loops, NOW)
    assert _ids(_section(packet, "in")) == ["loop-in", "loop-in-late", "loop-limbo"]
    assert _ids(_section(packet, "proposals")) == ["loop-prop"]
    assert _ids(_section(packet, "overdue")) == ["loop-in-late", "loop-late"]
    assert _ids(_section(packet, "fired")) == ["loop-fired"]
    assert _ids(_section(packet, "coming_up")) == ["loop-soon"]
    chase = _section(packet, "waiting_to_chase")
    assert _ids(chase) == ["loop-w1"] and "10 days" in chase[0]["why"]
    # Garden is incubated (someday only): not stalled. Taxes has only an unclarified
    # capture: stalled. House has a next action.
    assert _ids(_section(packet, "stalled_projects")) == ["Taxes"]
    assert _ids(_section(packet, "someday")) == ["loop-some"]
    assert packet["counts"] == {
        "in": 3,
        "next": 6,
        "waiting": 2,
        "someday": 1,
        "reference": 0,
    }
    assert [s["group"] for s in packet["sections"]][:2] == ["get clear", "get clear"]


def test_a_chase_clock_ignores_ticks_and_deliveries():
    loop = L.new_loop(
        "x",
        now=NOW - timedelta(days=9),
        id="loop-w",
        list="waiting",
        waiting={"on": "Ann"},
    )
    ticked = L.mark(loop, NOW - timedelta(hours=1), "armed", armed={"at": L.iso(NOW)})
    assert "9 days" in GTD()._chase(ticked, NOW)
    dated = replace(
        loop, waiting={"on": "Ann", "chase_at": L.iso(NOW - timedelta(hours=1))}
    )
    assert "chase date" in GTD()._chase(dated, NOW)


# -- engage: the four criteria -----------------------------------------------------------


def test_engage_filters_by_context_time_and_energy_then_orders_by_priority():
    loops = [
        L.new_loop("call", now=NOW - timedelta(days=3), id="loop-call", contexts=["@phone"], minutes=10, energy="low"),
        L.new_loop("deep", now=NOW - timedelta(days=5), id="loop-deep", contexts=["@mac"], minutes=120, energy="high"),
        L.new_loop("anywhere", now=NOW - timedelta(days=1), id="loop-any"),
        L.new_loop("deadline", now=NOW, id="loop-due", due=NOW + timedelta(days=1)),
        L.new_loop("later", now=NOW, id="loop-later", remind_at=NOW + timedelta(days=1)),
        replace(L.new_loop("came back", now=NOW, id="loop-back"), state="input-required"),
        replace(L.new_loop("proposal", now=NOW, id="loop-prop"), proposed_by="bosun"),
        L.new_loop("someday", now=NOW, id="loop-some", list="someday"),
    ]  # fmt: skip
    gtd = GTD(engage_limit=10)
    assert _ids(gtd.engage(loops, NOW)) == ["loop-due", "loop-back", "loop-deep", "loop-call", "loop-any"]  # fmt: skip
    assert _ids(gtd.engage(loops, NOW, context="@phone", minutes=30, energy="low")) == [
        "loop-due",
        "loop-back",
        "loop-call",
        "loop-any",
    ]
    assert len(GTD().engage(loops, NOW, limit=2)) == 2
    assert _ids(gtd.engage(loops, NOW, minutes="30", context="@phone")) == [
        "loop-due",
        "loop-back",
        "loop-call",
        "loop-any",
    ]  # a surface may hand the numbers over as text
    with pytest.raises(ValueError, match="energy is one of"):
        gtd.engage(loops, NOW, energy="max")


def test_a_delegated_loop_reaches_the_review_not_engage():
    kit = _kit()
    then = NOW - timedelta(days=8)
    made = R.remind("Port the parser", now=then, **kit)
    R.organise(
        made["id"], "waiting", waiting={"on": "the parser session"}, now=then, **kit
    )
    assert R.engage(store=kit["store"], now=NOW) == []
    chase = _section(R.review(store=kit["store"], now=NOW), "waiting_to_chase")
    assert _ids(chase) == [made["id"]] and "the parser session" in chase[0]["why"]


def test_accepting_a_loop_that_came_back_settles_it_without_a_second_push():
    kit = _kit()
    made = R.remind("Call back", in_="1h", now=NOW, **kit)
    later = NOW + timedelta(hours=2)
    R.tick(now=later, **kit)
    agent = R.organise(made["id"], "someday", by="bosun", now=later, **kit)
    assert (
        agent["state"] == "input-required"
    )  # an agent does not settle the owner's loop
    row = R.organise(made["id"], "next", accepted=True, project="P", now=later, **kit)
    assert row["state"] == "submitted" and row["remind_at"] is None
    calls = len(kit["deliver"].calls)
    for _ in range(3):
        R.organise(made["id"], "next", accepted=True, now=later, **kit)
        R.tick(now=later, **kit)
    assert len(kit["deliver"].calls) == calls  # no second push


def test_the_owners_own_capture_is_unclarified_not_a_proposal():
    assert capture("x", by="owner", now=NOW, id="loop-o").proposed_by is None
    assert capture("x", by="bosun", now=NOW, id="loop-b").proposed_by == "bosun"


def test_zero_minutes_is_kept_and_leaving_waiting_for_clears_it():
    assert GTD().clarify({"actionable": True, "minutes": 0})["changes"] == {
        "minutes": 0
    }
    loop = organise(
        L.new_loop("x", now=NOW, id="loop-w"), "waiting", NOW, waiting={"on": "Ann"}
    )
    assert organise(loop, "next", NOW).waiting is None


def test_remind_onto_waiting_says_on_whom():
    kit = _kit()
    row = R.remind("Hear back", now=NOW, place="waiting", waiting={"on": "Ann"}, **kit)
    assert row["list"] == "waiting" and kit["store"][row["id"]].waiting["on"] == "Ann"


def test_the_echo_of_a_time_already_past_says_it_came_back():
    loop = replace(
        L.new_loop("x", now=NOW, id="loop-p", remind_at=NOW - timedelta(hours=1)),
        state="input-required",
    )
    assert R._echo(loop, SETTINGS, NOW).startswith("came back")
