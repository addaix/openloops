"""#447: replies owed, questions asked and replies awaited, on a symptom only (ADR-032).

Every person here is invented, and the ledger is a stand-in for the ``acquaint`` command.
"""

from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime, timedelta, timezone

import pytest

from openloops import needs_me as N
from openloops import replies as R
from openloops.owner_command import hear

NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)  # a Friday
ADA = "people/ada"


def _at(**kw):
    return (NOW + timedelta(**kw)).isoformat()


def _due(basis="stated", **kw):
    return {"date": _at(**kw), "basis": basis}


def _ask(sender="me", to="ada", **kw):
    """An open request, a day old: nothing about it needs anyone yet."""
    row = {
        "id": "a1",
        "kind": "request",
        "from": sender,
        "to": to,
        "next": to,
        "ref": f"email:{sender}-{to}",
        "at": _at(days=-1),
        "ask": "The export",
        "state": "open",
        "phase": "requested",
    }
    return {**row, **kw}


def _moved(phase, ago, *, state="open", **kw):
    return {"state": state, "phase": phase, "anchor": _at(**ago), **kw}


OPENED = {"state": "open", "phase": "requested", "anchor": _at(days=-30)}


def _settled(sender, to, took, n):
    """An ask answered after *took*."""
    asked = NOW - timedelta(days=60 + n)
    done = {
        "state": "answered",
        "phase": "satisfied",
        "anchor": (asked + took).isoformat(),
    }
    return _ask(
        sender,
        to,
        id=f"s{n}",
        at=asked.isoformat(),
        state="answered",
        phase="satisfied",
        next="nobody",
        history=[OPENED, done],
    )


def _report(*rows, now=NOW):
    made = R.replies_report([(ADA, row) for row in rows], now)
    assert made.pop("bad") == 0
    return made


def _one(*rows):
    """The one row found, with its source."""
    [(source, row)] = [(s, r) for s, found in _report(*rows).items() for r in found]
    assert row["source"] == source and row["id"] == f"{source}:{row['ref']}"
    return source, row


OLD = {"at": _at(days=-30)}
MINE = {"sender": "ada", "to": "me"}


@pytest.mark.parametrize(
    "row, source, tier, severity, why",
    [
        # a date that binds whoever holds the move, past
        (_ask(**MINE, respond_by=_due(days=-3)), "owed", "escalated", "high",
         "you were to answer ada 3 days ago"),
        (_ask(**MINE, respond_by=_due(hours=-2)), "owed", "escalated", "high",
         "you were to answer ada less than a day ago"),
        (_ask(kind="promise", phase="promised", next="me", complete_by=_due(days=-3)),
         "owed", "escalated", "high", "you were to deliver it to ada 3 days ago"),
        (_ask(respond_by=_due(days=-3)), "asked", "escalated", "medium",
         "ada was to answer 3 days ago"),
        (_ask(phase="promised", complete_by=_due(days=-3)), "asked", "escalated",
         "medium", "ada was to deliver 3 days ago"),
        (_ask(**{**MINE, "sender": "ada"}, kind="promise", phase="promised", next="ada",
              complete_by=_due(days=-3)), "awaited", "escalated", "medium",
         "ada was to deliver 3 days ago"),
        (_ask(kind="offer", respond_by=_due(days=-3)), "awaited", "escalated", "medium",
         "ada was to answer 3 days ago"),
        # near
        (_ask(**MINE, respond_by=_due(hours=5)), "owed", "decide", "high",
         "you are to answer ada within 5 h"),
        (_ask(respond_by=_due(hours=5)), "asked", "decide", "medium",
         "ada is to answer within 5 h"),
        # unsure: never at the top
        (_ask(**MINE, respond_by=_due("inferred", days=-3)), "owed", "decide", "medium",
         "3 days ago (the date is inferred)"),
        (_ask(proposed=True, respond_by=_due(days=-3)), "asked", "decide", "low",
         "(proposed by an agent"),
        # no date: the wait
        (_ask(**MINE, **OLD), "owed", "decide", "medium",
         "ada has waited for your answer for 30 days"),
        (_ask(**OLD), "awaited", "fired", "low", "no answer from ada for 30 days: follow up"),
        (_ask(**OLD, phase="promised"), "awaited", "fired", "low", "ada promised it"),
        (_ask(**OLD, phase="promised", kind="promise", next="me"), "owed", "decide",
         "medium", "you promised it to ada"),
        (_ask(**OLD, phase="delivered", next="me"), "owed", "decide", "medium",
         "whether what they delivered is right"),
        (_ask(**OLD, phase="countered", next="me"), "owed", "decide", "medium",
         "waited for your answer"),
        (_ask(**OLD, proposed=True), "awaited", "capture", "low", "confirm or reject"),
        (_ask(**MINE, **OLD, proposed=True), "owed", "capture", "low", "confirm or reject"),
        # a round handed the move over by hand
        (_ask(**OLD, next="me"), "owed", "decide", "medium", "waited for your answer"),
        (_ask(**OLD, next="bob"), "awaited", "fired", "low", "no answer from bob"),
        # nobody ever said yes: a far delivery date does not hide it
        (_ask(**OLD, complete_by=_due(days=90)), "asked", "fired", "low", "no answer"),
        # they answered by then, and no date binds them any more
        (_ask(**OLD, phase="promised", respond_by=_due(days=-20)), "awaited", "fired",
         "low", "ada promised it"),
        # the date is the other's, who holds no move
        (_ask(**OLD, kind="offer", complete_by=_due(days=-3)), "awaited", "fired", "low",
         "no answer from ada"),
        # written before phases, or by hand
        ({k: v for k, v in _ask(**OLD, **{"from": "Me"}).items() if k != "phase"},
         "awaited", "fired", "low", "no answer from ada"),
    ],
)  # fmt: skip
def test_a_symptom_puts_an_ask_on_the_list(row, source, tier, severity, why):
    got, found = _one(row)
    assert (got, found["tier"], found["severity"]) == (source, tier, severity)
    assert why in found["why"]
    assert (found["ref"], found["title"]) == (f"{ADA}/a1", "The export")
    assert found["act"] == f"acquaint asks {ADA} --open-only"


@pytest.mark.parametrize(
    "row",
    [
        _ask(),
        _ask(**MINE),
        _ask(**OLD, respond_by=_due(days=3)),
        _ask(**MINE, **OLD, respond_by=_due(days=3)),
        _ask(**OLD, phase="promised", complete_by=_due(days=3)),
        _ask(**OLD, state="answered", phase="satisfied", next="nobody"),
        _ask(**OLD, next="nobody"),
        _ask(**MINE, **OLD, phase="delivered", next="ada"),  # the person did their part
        _ask("ada", "bob", **OLD, respond_by=_due(days=-3)),
        # a promise from before phases
        {
            k: v
            for k, v in _ask(
                **OLD, kind="promise", next="me", complete_by=_due(days=3)
            ).items()
            if k != "phase"
        },
    ],
)
def test_an_ask_that_merely_exists_is_silent(row):
    assert _report(row) == {"owed": [], "asked": [], "awaited": []}


def test_the_wait_counts_business_days():
    silent = _report(_ask(at="2026-12-15T12:00:01+00:00"))
    assert silent["awaited"] == []
    # asked on Friday 11th, noon: three business days end on Wednesday 16th
    source, row = _one(_ask(at="2026-12-11T12:00:00+00:00"))
    assert (source, row["at"]) == ("awaited", "2026-12-16T12:00:00Z")


def test_the_wait_starts_again_when_the_ask_moves_not_when_it_is_looked_at():
    moved = [OPENED, _moved("promised", {"days": -1})]
    row = _ask(**OLD, phase="promised", history=moved)
    assert _report(row)["awaited"] == []
    checked = {"state": "open", "anchor": _at(days=-1), "note": "confirmed"}
    _, row = _one(_ask(**OLD, history=[OPENED, checked]))
    assert "for 30 days" in row["why"]
    link = {"state": "open", "phase": "promised", "anchor": "https://example.com/1"}
    late_note = _moved("promised", {"days": -10}, recorded="2026-12-17")
    noted = _ask(**OLD, phase="promised", history=[OPENED, late_note])
    assert "for 10 days" in _one(noted)[1]["why"]
    noted = _ask(
        **OLD, phase="promised", history=[OPENED, {**link, "recorded": "2026-12-17"}]
    )
    assert _report(noted)["awaited"] == []


def test_someone_slow_to_reply_is_given_their_usual_time():
    slow = [_settled("me", "ada", timedelta(days=20), n) for n in range(5)]
    waiting = _ask(at=_at(days=-10))
    assert _report(*slow, waiting)["awaited"] == []
    assert _one(*slow[:4], waiting)[0] == "awaited"  # too few to know
    assert _one(*slow, _ask(at=_at(days=-21)))[0] == "awaited"


def test_a_quick_reply_of_the_persons_own_is_missed_early():
    quick = [_settled("ada", "me", timedelta(hours=2), n) for n in range(5)]
    waiting = _ask(**MINE, at=_at(days=-2))
    assert _report(waiting)["owed"] == []
    assert _one(*quick, waiting)[0] == "owed"
    assert _report(*quick, _ask(**MINE, at=_at(hours=-20)))["owed"] == []
    # how fast Ada is says nothing about how fast the person is
    others = [_settled("me", "ada", timedelta(hours=2), n) for n in range(5)]
    assert _report(*others, waiting)["owed"] == []


def test_a_bare_date_is_late_only_once_the_day_is_over():
    _, row = _one(_ask(**MINE, respond_by={"date": "2026-12-18", "basis": "stated"}))
    assert "within 12 h" in row["why"]
    _, row = _one(_ask(**MINE, respond_by="2026-12-17"))
    assert row["tier"] == "escalated"
    east = NOW.astimezone(timezone(timedelta(hours=14)))  # there it is the 19th
    late = _report(_ask(**MINE, respond_by="2026-12-18"), now=east)["owed"][0]
    assert late["tier"] == "escalated"


def test_a_register_says_whose_move_it_is():
    kept = {"register": "reg:1", **OLD, "next": "ada"}
    view = {"phase": "delivered", "move": "me", "register": {"error": None}}
    assert _one(_ask(**kept, view=view))[0] == "owed"
    over = {"phase": "satisfied", "move": "nobody", "register": {"error": None}}
    assert _report(_ask(**kept, view=over))["awaited"] == []
    lost = {"phase": None, "move": "unknown", "register": {"error": "no reader"}}
    made = R.replies_report([(ADA, _ask(**kept, view=lost))], NOW)
    assert made["bad"] == 1 and not made["awaited"]


def test_an_ask_on_two_records_is_listed_once():
    row = _ask(**OLD)
    rows = [(ADA, row), ("projects/engine", {**row, "id": "a7"})]
    assert [r["ref"] for r in R.replies_report(rows, NOW)["awaited"]] == [f"{ADA}/a1"]
    assert len(_report(row, {**row, "id": "a2"})["awaited"]) == 2


def test_an_odd_row_hides_no_other_and_its_words_are_data():
    odd = [
        5,
        {},
        _ask(**OLD, history=[1, 2]),
        _ask(at="soon"),
        _ask(respond_by="soon"),
        _ask(respond_by=["x"]),
        _ask(**OLD, view=3),
    ]
    rows = [*odd, _ask(**OLD, ask="a\x1b[8mb")]
    made = R.replies_report([(ADA, row) for row in rows], NOW)
    assert made["bad"] == len(odd)
    assert "\x1b" not in made["awaited"][0]["title"]


# -- reading the ledger ---------------------------------------------------------------

STAND_IN = """
import json, os, sys, time
root, log = {root!r}, {log!r}
words = sys.argv[1:]
# a file per call: several are asked at once, and two appends to one file can lose a line
with open(os.path.join(log, f"{{time.time_ns():020}}-{{os.getpid()}}"), "x") as f:
    f.write(" ".join(words))
if words[0] == "sync":
    print(json.dumps({{"ok": False, "root": root}}))
    sys.exit(1)  # its folder is not guarded: no matter here
text = open(os.path.join(root, words[1], "asks.yaml")).read()
if not text.startswith("["):
    sys.exit("YAML did not parse")
rows = json.loads(text)
good = [r for r in rows if "from" in r]
print(json.dumps({{"asks": good, "summary": f"{{len(good)}} of {{len(rows)}} ask(s) for x"}}))
"""


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    """Stand in for the command: ``ledger(record, text)`` writes that record's ledger."""
    root, script = tmp_path / "records", tmp_path / "acquaint.py"
    log = tmp_path / "log"
    log.mkdir()
    script.write_text(STAND_IN.format(root=str(root), log=str(log)))
    monkeypatch.setattr(R, "COMMAND", (sys.executable, str(script)))

    def write(record, text):
        path = root / record / "asks.yaml"
        path.parent.mkdir(parents=True)
        path.write_text(text)

    write.root, write.log = root, log
    write.calls = lambda: [p.read_text() for p in sorted(log.iterdir())]
    return write


def _asked(now=NOW):
    sources = {k: v for k, v in N.default_sources().items() if k in R.SOURCES}
    assert tuple(sources) == R.SOURCES
    return N.needs_me(sources=sources, now=now)


def test_the_three_sources_come_from_one_reading(ledger):
    ledger(ADA, json.dumps([_ask(**OLD), _ask(id="a2", respond_by=_due(days=-3))]))
    ledger("projects/engine", json.dumps([_ask("bob", "me", **OLD)]))
    (ledger.root / "people" / "carl").mkdir()  # nothing asked
    (ledger.root / "README.md").write_text("x")
    data = _asked()
    assert data["listed"]
    assert [r["id"] for r in data["rows"]] == [
        f"asked:{ADA}/a2",
        "owed:projects/engine/a1",
        f"awaited:{ADA}/a1",
    ]
    asked = ledger.calls()
    assert len(asked) == 3 and "--check-visibility" in asked[0]


def test_what_cannot_be_read_is_said_and_hides_nothing(ledger):
    ledger(ADA, json.dumps([_ask(**OLD), {"id": "zz"}]))
    ledger("people/bob", "asks: [")
    data = _asked()
    assert not data["listed"] and [r["ref"] for r in data["rows"]] == [f"{ADA}/a1"]
    said = data["sources"]["owed"]["error"]
    assert "1 record(s)" in said and "1 ask(s) left out" in said


def test_a_summary_of_another_shape_is_said(ledger, monkeypatch):
    ledger(ADA, json.dumps([_ask(**OLD)]))
    script = ledger.root.parent / "acquaint.py"
    script.write_text(script.read_text().replace(" ask(s) for x", " rows"))
    assert "1 record(s)" in _asked()["sources"]["awaited"]["error"]


def test_out_of_time_is_said(ledger, monkeypatch):
    ledger(ADA, json.dumps([_ask(**OLD)]))
    monkeypatch.setattr(R, "MAX_SECONDS", 0)
    data = _asked()
    assert not data["listed"] and data["total"] == 0


def test_a_command_that_fails_is_said_and_asked_once(ledger):
    script = ledger.root.parent / "acquaint.py"
    script.write_text(
        f"open({str(ledger.log / 'once')!r}, 'a').write('x\\n'); raise SystemExit(2)"
    )
    data = _asked()
    assert not data["listed"] and all(s["error"] for s in data["sources"].values())
    assert ledger.calls() == ["x\n"]


@pytest.mark.parametrize("installed", [True, False])
def test_without_acquaint_or_its_records_the_source_is_missing(
    ledger, monkeypatch, installed
):
    if not installed:
        monkeypatch.setattr(shutil, "which", lambda name: None)
    data = _asked()
    assert data["listed"] and all(s["missing"] for s in data["sources"].values())


def test_they_stay_off_what_is_published(ledger, tmp_path):
    assert not set(R.SOURCES) & set(N.default_sources(board_only=True))
    ledger(ADA, json.dumps([_ask(**OLD), _ask(**MINE, **OLD, id="a2", ref="x")]))
    data = _asked()
    assert data["total"] == 2
    assert "The export" not in N.write_board(tmp_path, data).read_text()
    packet = N.review_packet(needs=data, review={"sections": []}, now=NOW)
    assert "The export" not in json.dumps(N.scrubbed(packet))


def test_an_exit_status_may_be_no_failure():
    says = [sys.executable, "-c", "print('hi'); raise SystemExit(1)"]
    assert hear(says).problem and not hear(says).text
    assert hear(says, codes=(0, 1)).text.strip() == "hi"


# -- what an independent review broke -------------------------------------------------


@pytest.mark.parametrize(
    "odd", [{"state": "Open"}, {"state": "pending"}, {"kind": "x"}]
)
def test_a_state_or_kind_nobody_knows_is_said(ledger, odd):
    ledger(ADA, json.dumps([_ask(**{**OLD, **odd})]))
    data = _asked()
    assert not data["listed"]
    assert "1 ask(s) could not be read" in data["sources"]["owed"]["error"]


def test_a_habit_of_being_late_hides_nothing_for_good():
    late = [_settled("ada", "me", timedelta(days=90), n) for n in range(5)]
    assert _one(*late, _ask(**MINE, at=_at(days=-6)))[0] == "owed"
    late = [_settled("me", "ada", timedelta(days=90), n) for n in range(5)]
    assert _report(*late, _ask(at=_at(days=-11)))["awaited"] == []
    assert _one(*late, _ask(at=_at(days=-15)))[0] == "awaited"


def test_a_quick_reply_of_someone_else_does_not_shorten_the_wait():
    quick = [_settled("me", "ada", timedelta(hours=2), n) for n in range(5)]
    assert _report(*quick, _ask(at=_at(days=-2)))["awaited"] == []


def test_the_usual_time_covers_most_replies_not_all():
    took = [1, 1, 1, 8, 30]
    past = [_settled("me", "ada", timedelta(days=d), n) for n, d in enumerate(took)]
    assert _report(*past, _ask(at=_at(days=-7)))["awaited"] == []
    assert _one(*past, _ask(at=_at(days=-9)))[0] == "awaited"


def _slow(**kw):
    """Five asks that would make Ada slow, each changed so that it says nothing of her."""
    rows = [_settled("me", "ada", timedelta(days=12), n) for n in range(5)]
    for row in rows:
        row["history"] = [dict(entry) for entry in row["history"]]
        row["history"][-1].update(kw)
    return rows


@pytest.mark.parametrize(
    "past",
    [
        _slow(by="timer"),
        _slow(state="withdrawn", phase="lapsed"),
        _slow(anchor="https://example.com/1"),
        [*_slow()[:4], _slow(anchor=_at(days=-300))[4]],  # before it was asked
        [{**row, "kind": "promise"} for row in _slow()],
        [{**row, "history": [{**OPENED, "phase": "promised"}, row["history"][1]]}
         for row in _slow()],
        [{**_slow()[0], "id": f"s{n}"} for n in range(5)],  # one reply, noted five times
    ],
)  # fmt: skip
def test_only_replies_say_how_long_a_reply_takes(past):
    waiting = _ask(at=_at(days=-9))
    assert _report(*_slow(), waiting)["awaited"] == []
    assert _one(*past, waiting)[0] == "awaited"


def test_the_copy_that_presses_most_is_the_one_listed():
    row = _ask(**MINE, **OLD)
    guess, broken = {**row, "proposed": True}, {**row, "respond_by": _due(days=-3)}
    rows = [(ADA, guess), ("projects/engine", broken)]
    for order in (rows, rows[::-1]):
        [found] = R.replies_report(order, NOW)["owed"]
        assert (found["ref"], found["tier"]) == ("projects/engine/a1", "escalated")
    other = [(ADA, row), ("projects/engine", {**row, "ref": "slack:x"})]
    assert len(R.replies_report(other, NOW)["owed"]) == 2


def test_a_broken_date_that_was_stated_says_more_than_a_guess():
    guess, stated = _due("inferred", days=-8), _due(days=-2)
    _, row = _one(_ask(**MINE, respond_by=guess, complete_by=stated))
    assert (
        row["tier"] == "escalated" and "to deliver it to ada 2 days ago" in row["why"]
    )
    _, row = _one(_ask(**MINE, respond_by=_due(days=-1), complete_by=_due(days=-4)))
    assert "4 days ago" in row["why"]


def test_a_guess_does_not_hold_back_the_wait_for_ever():
    far = {"respond_by": _due("inferred", days=600)}
    assert _report(_ask(at=_at(days=-20), **far))["asked"] == []
    assert _one(_ask(at=_at(days=-31), **far))[0] == "asked"
    assert _report(_ask(at=_at(days=-31), respond_by=_due(days=600)))["asked"] == []
    made = R.replies_report([(ADA, _ask(at=_at(days=300)))], NOW)
    assert made["bad"] == 1


def test_a_rejected_proposal_kept_in_a_register_is_over():
    view = {"phase": "requested", "move": "ada", "register": {"error": None}}
    row = _ask(**OLD, register="reg:1", view=view, proposed=True)
    assert _one(row)[0] == "awaited"
    assert _report({**row, "state": "withdrawn"})["awaited"] == []


def test_a_register_row_claims_nothing_about_silence():
    view = {"phase": "promised", "move": "ada", "register": {"error": None}}
    _, row = _one(_ask(**OLD, register="reg:1", view=view))
    assert row["why"] == "asked 4 weeks ago, and the move is ada"
    _, row = _one(_ask(**OLD, register="reg:1", view={**view, "move": "me"}))
    assert row["why"] == "asked 4 weeks ago, and the move is yours"


def test_an_ask_handed_over_waits_from_then():
    view = {"phase": "requested", "move": "ada", "overdue": None}
    handed = [OPENED, {"state": "open", "anchor": _at(days=-1)}]
    row = _ask(**OLD, next="me", view=view, history=handed)
    assert _report(row)["owed"] == []
    # the date goes with the move
    dated = {**row, "next": "bob", "respond_by": _due(days=-3)}
    assert _one(dated)[1]["why"] == "bob was to answer 3 days ago"
    # Ada asked, and the person handed it on: not a question of theirs
    row = _ask(**MINE, **OLD, next="bob", respond_by=_due(days=-3))
    assert _one(row)[0] == "awaited"


def test_people_are_the_same_in_any_case_and_the_asker_is_named():
    row = _ask(to="Ada", next="ada", respond_by=_due(days=-3))
    assert _one(row)[0] == "asked"
    _, row = _one(_ask("carl", "bob", **OLD, next="me"))
    assert row["why"] == "carl has waited for your answer for 30 days"


def test_dates_bind_nobody_once_the_ask_moved_on():
    late = {"respond_by": _due(days=-3), "complete_by": _due(days=-3)}
    _, row = _one(_ask(**OLD, phase="countered", next="me", **late))
    assert "for 30 days" in row["why"]
    _, row = _one(_ask(**OLD, phase="delivered", next="me", **late))
    assert "for 30 days" in row["why"]


def test_a_near_date_needs_the_person_since_it_came_near():
    row = _ask(**MINE, respond_by=_due(hours=30))
    assert _report(row)["owed"] == []
    made = R.replies_report([(ADA, row)], NOW, horizon=timedelta(hours=48))
    assert made["owed"][0]["at"] == "2026-12-17T18:00:00Z"


def test_long_or_hostile_words_stay_one_short_line():
    _, row = _one(
        _ask("a\x1b[8m" + "d" * 5000, "me", **OLD, ask="x" * 5000, id="a\x1b")
    )
    assert len(row["why"]) <= 310 and len(row["title"]) <= 200
    assert "\x1b" not in row["why"] + row["ref"]


@pytest.mark.parametrize("what", ["folder", "ledger", "long answer"])
def test_each_thing_unread_is_said(ledger, monkeypatch, what):
    ledger(ADA, json.dumps([_ask(**OLD)]))
    if what == "long answer":
        monkeypatch.setattr(R, "MAX_BYTES", 10)
    else:  # root reads every folder, so the refusal is made up
        closed = ledger.root / ("people" if what == "folder" else f"{ADA}/asks.yaml")

        def refuse(real):
            def call(path, *args, **kw):
                if str(path) == str(closed):
                    raise PermissionError(13, "denied")
                return real(path, *args, **kw)

            return call

        monkeypatch.setattr(R.os, "listdir", refuse(R.os.listdir))
        monkeypatch.setattr(R.Path, "stat", refuse(R.Path.stat))
    data = _asked()
    assert not data["listed"] and data["total"] == 0
    assert "1 record(s)" in data["sources"]["asked"]["error"]


def test_the_command_is_told_when_it_is(ledger):
    ledger(ADA, json.dumps([_ask()]))
    _asked()
    said = ledger.calls()[1].split()
    assert datetime.fromisoformat(said[said.index("--now") + 1]) == NOW


def test_none_of_the_three_is_put_on_the_board(tmp_path):
    rows = [N._row(name, "people/ada/a1", title="secret") for name in R.SOURCES]
    data = N.needs_me(sources={"x": lambda now: rows}, now=NOW)
    assert data["total"] == 3
    assert "secret" not in N.write_board(tmp_path, data).read_text()


def _handed(holder, *, ago=28, then=(), **kw):
    """An ask whose move a round gave to *holder* by hand, looked at again *then*."""
    checks = [{"state": "open", "anchor": _at(days=-n)} for n in (ago, *then)]
    row = _ask(**{**OLD, **kw})
    move = {
        "requested": row["to"],
        "promised": row["from"] if row["kind"] == "promise" else row["to"],
        "delivered": row["to"] if row["kind"] == "promise" else row["from"],
    }[row["phase"]]
    history = [
        OPENED,
        *([] if row["phase"] == "requested" else [_moved(row["phase"], {"days": -29})]),
    ]
    return {
        **row,
        "next": holder,
        "view": {"phase": row["phase"], "move": move},
        "history": [*history, *checks],
    }


def test_looking_again_does_not_restart_the_wait_of_a_move_given_by_hand():
    for row in (_handed("bob", then=[1], **MINE), _handed("me", then=[1])):
        assert _one(row)[1]["at"] < _at(days=-20)
    confirmed = _handed("bob", ago=1, **MINE)
    confirmed["history"][-1]["note"] = "confirmed"  # given to bob when it was opened
    assert _one(confirmed)[1]["at"] < _at(days=-20)


def test_what_was_delivered_and_sent_back_waits_with_no_date():
    late = {"phase": "delivered", "complete_by": _due(days=-10)}
    source, row = _one(_handed("ada", **late))
    assert (source, row["tier"]) == ("awaited", "fired")
    source, row = _one(_handed("me", **late, **MINE))
    assert (source, row["tier"]) == ("owed", "decide")
    assert _report(_handed("ada", ago=1, **late))["awaited"] == []


@pytest.mark.parametrize(
    "row, to",
    [
        (_handed("me", kind="promise", phase="promised", **MINE), "you"),
        (_handed("me", phase="promised"), "you"),
        (_handed("bob", phase="promised"), "bob"),
        (_handed("me", phase="delivered", **MINE), "you"),
    ],
)
def test_a_move_given_by_hand_puts_no_words_in_a_mouth(row, to):
    whose = "yours" if to == "you" else f"with {to}"
    said = f"the move is {whose}, given by hand, and the ask has waited for 29 days"
    assert _one(row)[1]["why"] == said


def test_when_a_move_was_given_by_hand_is_not_guessed():
    """Looked at again 20 days ago, given by hand yesterday: the ledger does not say which."""
    row = _handed("me", ago=20, then=[1])
    said = "the move is yours, given by hand, and the ask has waited for 30 days"
    assert _one(row)[1]["why"] == said


def test_what_is_to_be_delivered_names_the_one_it_is_for():
    promise = {"kind": "promise", "phase": "promised", "complete_by": _due(days=-3)}
    row = _handed("me", sender="ada", to="bob", **promise)
    assert _one(row)[1]["why"] == "you were to deliver it to bob 3 days ago"
    asked = {"phase": "promised", "complete_by": _due(days=-3)}
    row = _ask(**MINE, **OLD, next="me", **asked)
    assert _one(row)[1]["why"] == "you were to deliver it to ada 3 days ago"


@pytest.mark.parametrize(
    "anchor",
    ["https://example.org/m/1", _at(days=-31), OLD["at"].replace("+00:00", "Z")],
)
def test_an_opening_is_known_however_its_time_is_written(anchor):
    first = _moved("promised", {}, recorded="2026-12-16") | {"anchor": anchor}
    row = _ask(**OLD, phase="promised", history=[first])
    assert _one(row)[1]["why"].endswith("nothing was said for 30 days: follow up")


def test_a_history_that_begins_later_has_no_opening():
    """A row written by hand, with no history, then promised yesterday."""
    promised = [_moved("promised", {"days": -1})]
    row = _ask(**OLD, phase="promised", history=promised)
    assert _report(row)["awaited"] == []
    old = [_moved("promised", {"days": -10})]
    row = _ask(**OLD, phase="promised", history=old)
    said = "ada promised it, and nothing was said for 10 days: follow up"
    assert _one(row)[1]["why"] == said
    # looked at again after a move by hand: the wait is counted from the first of the two
    checks = [{"state": "open", "anchor": _at(days=-n)} for n in (20, 1)]
    row = _handed("me")
    assert _one({**row, "history": checks})[1]["at"] < _at(days=-14)
    # one that was a promise from the start has its opening at the time it was made
    row = _ask(
        **OLD,
        kind="promise",
        phase="promised",
        next="me",
        history=[_moved("promised", {"days": -30})],
    )
    assert _one(row)[1]["why"].endswith("nothing was said for 30 days")


def test_a_guess_does_not_hide_a_stated_date_that_is_near():
    guess, stated = _due("inferred", days=-3), _due(hours=5)
    _, row = _one(_ask(**MINE, respond_by=guess, complete_by=stated))
    assert row["severity"] == "high" and "within 5 h" in row["why"]


def test_two_spellings_of_a_name_are_one_ask():
    row = _ask(**MINE, **OLD)
    rows = [(ADA, row), ("projects/engine", {**row, "from": "Ada"})]
    assert len(R.replies_report(rows, NOW)["owed"]) == 1


def test_one_message_that_asks_two_people_is_two_asks():
    row = _ask(**OLD, ref="slack:group")
    rows = [(ADA, row), ("people/bob", {**row, "to": "bob", "next": "bob"})]
    assert len(R.replies_report(rows, NOW)["awaited"]) == 2


def test_a_name_that_holds_nobody_is_a_name():
    assert "from nobody-jones" in _one(_ask(**OLD, next="nobody-jones"))[1]["why"]


def test_a_register_row_without_its_move_is_unread():
    made = R.replies_report([(ADA, _ask(**OLD, register="reg:1"))], NOW)
    assert made["bad"] == 1
