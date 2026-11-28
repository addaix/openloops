"""The organising method is a seam (ADR-017): the loop record is neutral, GTD is the default and only method, and a different method plugs in through ``method=`` without any other change."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

import pytest

from openloops import loops as L
from openloops import remind as R
from openloops.gtd import GTD, PLACES
from openloops.method import Method, Question, capture, default_method, describe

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


# -- the seam -----------------------------------------------------------------------


@dataclass(frozen=True)
class Kanban:
    """A second method, written only in this test: columns as places, pull from Ready."""

    name: str = "kanban"
    places: tuple = ("backlog", "ready", "doing", "done-column")
    inbox: str = "backlog"
    questions: tuple = (Question("ready", "Is it ready to pull?"),)
    wip: int = 2

    def clarify(self, answers):
        place = "ready" if answers.get("ready") else "backlog"
        return {
            "place": place,
            "changes": {},
            "do_now": False,
            "close": None,
            "why": place,
        }

    def organise(self, loop, place, now, *, by="owner", accepted=None, **fields):
        if place not in self.places:
            raise ValueError(f"no column {place!r}")
        return L.mark(loop, now, "moved", by=by, list=place)

    def review(self, loops, now):
        doing = [lp.id for lp in loops if lp.open and lp.list == "doing"]
        return {"method": self.name, "over_wip": doing if len(doing) > self.wip else []}

    def engage(
        self, loops, now, *, context=None, minutes=None, energy=None, limit=None
    ):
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
    assert L.LISTS == PLACES  # the old constant still reads, from the method


def test_another_method_plugs_in_without_touching_the_record_or_the_runner():
    kanban = Kanban()
    assert isinstance(kanban, Method)
    kit = _kit()
    made = R.remind("Write the intro", now=NOW, method=kanban, place="ready", **kit)
    assert made["list"] == "ready"
    R.remind(
        "Fix the figure",
        now=NOW + timedelta(minutes=1),
        method=kanban,
        place="ready",
        **kit,
    )
    (top,) = R.engage(method=kanban, store=kit["store"], now=NOW)
    assert top["id"] == made["id"]
    R.organise(made["id"], "doing", method=kanban, now=NOW, **kit)
    assert kit["store"][made["id"]].list == "doing"
    assert R.review(method=kanban, store=kit["store"], now=NOW) == {
        "method": "kanban",
        "over_wip": [],
    }
    with pytest.raises(ValueError, match="GTD has no list 'ready'"):
        R.remind(
            "x", now=NOW, place="ready", **kit
        )  # GTD, the default, refuses Kanban's column


def test_a_stored_loop_from_another_method_still_reads():
    loop = L.new_loop("x", now=NOW, id="loop-k", method=Kanban(), list="doing")
    again = L.Loop.from_dict(loop.to_dict())
    assert again.list == "doing"


# -- GTD clarify: the workflow decision tree ------------------------------------------


@pytest.mark.parametrize(
    "answers, place, extra",
    [
        ({"actionable": False, "keep": "trash"}, None, {"close": "canceled"}),
        ({"actionable": False, "keep": "reference"}, "reference", {}),
        (
            {"actionable": False, "keep": "someday", "remind_at": "2027-01-04"},
            "someday",
            {},
        ),
        ({"actionable": True, "minutes": 2}, "next", {"do_now": True}),
        ({"actionable": True, "minutes": 30}, "next", {"do_now": False}),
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


def test_clarify_never_silently_trashes_and_refuses_unknown_questions():
    with pytest.raises(ValueError, match="trash it, incubate it"):
        GTD().clarify({"actionable": False})
    with pytest.raises(ValueError, match="needs 'actionable'"):
        GTD().clarify({})
    with pytest.raises(ValueError, match="does not ask urgent"):
        GTD().clarify({"actionable": True, "urgent": True})
    decision = GTD().clarify(
        {"actionable": True, "project": "P", "contexts": "@phone, @errands"}
    )
    assert decision["changes"] == {"project": "P", "contexts": ("@phone", "@errands")}


# -- organise --------------------------------------------------------------------------


def test_waiting_for_needs_someone_and_records_since():
    loop = L.new_loop("Ask the bank", now=NOW, id="loop-a")
    with pytest.raises(ValueError, match="on whom"):
        GTD().organise(loop, "waiting", NOW)
    moved = GTD().organise(
        loop,
        "waiting",
        NOW,
        waiting={"on": "the bank", "chase_at": "2026-12-05T09:00:00Z"},
    )
    assert moved.waiting == {
        "on": "the bank",
        "chase_at": "2026-12-05T09:00:00Z",
        "since": "2026-11-28T12:00:00Z",
    }
    assert (
        moved.log[-1]["event"] == "organised"
        and moved.log[-1]["note"] == "next -> waiting"
    )


def test_filing_as_reference_disarms_a_scheduled_push():
    kit = _kit()
    made = R.remind("Read later", in_="2h", now=NOW, **kit)
    assert kit["store"][made["id"]].armed
    row = R.organise(made["id"], "reference", now=NOW, **kit)
    assert row["list"] == "reference" and row["remind_at"] is None and not row["armed"]
    assert ("cancel", made["id"]) in kit["deliver"].calls


def test_only_the_owner_accepts_a_proposal():
    proposal = capture(
        "Book the dentist",
        by="bosun",
        now=NOW,
        id="loop-p",
        source={"kind": "voice", "quote": "dentist"},
    )
    assert proposal.list == "in" and proposal.proposed_by == "bosun"
    by_agent = GTD().organise(proposal, "next", NOW, by="bosun", contexts=["@phone"])
    assert by_agent.proposed_by == "bosun"  # an agent filing it keeps it a proposal
    by_owner = GTD().organise(by_agent, "next", NOW)
    assert by_owner.proposed_by is None and by_owner.log[-1]["by"] == "owner"


def test_organise_refuses_what_the_method_does_not_know():
    loop = L.new_loop("x", now=NOW, id="loop-x")
    with pytest.raises(ValueError, match="no list 'done'"):
        GTD().organise(loop, "done", NOW)
    with pytest.raises(ValueError, match="not colour"):
        GTD().organise(loop, "next", NOW, colour="red")
    with pytest.raises(ValueError, match="energy is one of"):
        GTD().organise(loop, "next", NOW, energy="huge")
    with pytest.raises(ValueError, match="already completed"):
        GTD().organise(L.complete(loop, NOW), "next", NOW)


def test_a_capture_is_never_pushed():
    proposal = capture("x", by="bosun", now=NOW, id="loop-c")
    proposal = replace(proposal, remind_at=L.iso(NOW - timedelta(minutes=1)))
    assert L.evaluate([proposal], NOW) == []


# -- review: the weekly review as exceptions ----------------------------------------------


def test_the_review_lists_only_what_needs_a_decision():
    old = NOW - timedelta(days=10)
    loops = [
        capture("raw capture", by="bosun", now=NOW, id="loop-in"),
        replace(
            capture("proposed next", by="bosun", now=NOW, id="loop-prop"), list="next"
        ),
        L.new_loop("late", now=old, id="loop-late", due=NOW - timedelta(days=1)),
        replace(L.new_loop("fired", now=old, id="loop-fired"), state="input-required"),
        L.new_loop("soon", now=NOW, id="loop-soon", remind_at=NOW + timedelta(days=2)),
        L.new_loop("far", now=NOW, id="loop-far", remind_at=NOW + timedelta(days=30)),
        L.new_loop(
            "chase me",
            now=old,
            id="loop-w1",
            list="waiting",
            waiting={"on": "Ann", "since": L.iso(old)},
        ),
        L.new_loop(
            "not yet",
            now=NOW,
            id="loop-w2",
            list="waiting",
            waiting={"on": "Bo", "since": L.iso(NOW)},
        ),
        L.new_loop("idea", now=old, id="loop-some", list="someday", project="Garden"),
        L.new_loop("moving", now=NOW, id="loop-moving", project="Taxes"),
        L.complete(
            L.new_loop("closed", now=NOW, id="loop-closed", project="Garden"), NOW
        ),
    ]
    packet = GTD().review(loops, NOW)
    ids = lambda rows: [r["id"] for r in rows]  # noqa: E731
    assert ids(packet["get_clear"]["in"]) == ["loop-in"]
    assert ids(packet["get_clear"]["proposals"]) == ["loop-prop"]
    current = packet["get_current"]
    assert ids(current["overdue"]) == ["loop-late"]
    assert ids(current["fired"]) == ["loop-fired"]
    assert ids(current["coming_up"]) == ["loop-soon"]
    assert (
        ids(current["waiting_to_chase"]) == ["loop-w1"]
        and "10 days" in current["waiting_to_chase"][0]["why"]
    )
    assert ids(current["stalled_projects"]) == ["Garden"]  # Taxes has a next action
    assert ids(packet["get_creative"]["someday"]) == ["loop-some"]
    assert packet["counts"] == {
        "in": 1,
        "next": 6,
        "waiting": 2,
        "someday": 1,
        "reference": 0,
    }


def test_a_chase_date_overrides_the_default_wait():
    loop = L.new_loop(
        "x",
        now=NOW,
        id="loop-w",
        list="waiting",
        waiting={"on": "Ann", "chase_at": L.iso(NOW - timedelta(hours=1))},
    )
    assert "chase date" in GTD()._chase(loop, NOW)


# -- engage: the four criteria -----------------------------------------------------------


def test_engage_filters_by_context_time_and_energy_then_orders_by_priority():
    loops = [
        L.new_loop(
            "call",
            now=NOW - timedelta(days=3),
            id="loop-call",
            contexts=["@phone"],
            minutes=10,
            energy="low",
        ),
        L.new_loop(
            "deep",
            now=NOW - timedelta(days=5),
            id="loop-deep",
            contexts=["@mac"],
            minutes=120,
            energy="high",
        ),
        L.new_loop("anywhere", now=NOW - timedelta(days=1), id="loop-any"),
        L.new_loop("deadline", now=NOW, id="loop-due", due=NOW + timedelta(days=1)),
        L.new_loop(
            "later", now=NOW, id="loop-later", remind_at=NOW + timedelta(days=1)
        ),
        replace(
            L.new_loop("came back", now=NOW, id="loop-back"), state="input-required"
        ),
        replace(L.new_loop("proposal", now=NOW, id="loop-prop"), proposed_by="bosun"),
        L.new_loop("someday", now=NOW, id="loop-some", list="someday"),
    ]
    gtd = GTD(engage_limit=10)
    assert [r["id"] for r in gtd.engage(loops, NOW)] == [
        "loop-due",
        "loop-back",
        "loop-deep",
        "loop-call",
        "loop-any",
    ]
    assert [
        r["id"]
        for r in gtd.engage(loops, NOW, context="@phone", minutes=30, energy="low")
    ] == [
        "loop-due",
        "loop-back",
        "loop-call",
        "loop-any",
    ]
    assert len(GTD().engage(loops, NOW, limit=2)) == 2
    with pytest.raises(ValueError, match="energy is one of"):
        gtd.engage(loops, NOW, energy="max")


def test_a_delegated_loop_reaches_the_review_not_engage():
    kit = _kit()
    made = R.remind("Port the parser", now=NOW - timedelta(days=8), **kit)
    R.organise(
        made["id"],
        "waiting",
        waiting={"on": "the parser session"},
        now=NOW - timedelta(days=8),
        **kit,
    )
    assert R.engage(store=kit["store"], now=NOW) == []
    chase = R.review(store=kit["store"], now=NOW)["get_current"]["waiting_to_chase"]
    assert [r["id"] for r in chase] == [made["id"]] and "the parser session" in chase[
        0
    ]["why"]
