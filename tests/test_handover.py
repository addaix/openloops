"""What became of a tap handed to a session (#546): the record, the receipts, the choice."""

import json
import sys

import pytest

from openloops import __main__ as cli
from openloops import handover as ho
from openloops import receiver_tick
from tests.test_receiver_job import FakeBoard, board  # noqa: F401

NOW = ho._when("2026-12-26T12:00:00Z")
TAP = {"action": "answer", "task_id": "o/r#1", "answer": "Apply it"}


def _asked(worker, at, **more):
    return ho.entry("asked", worker=worker, at=f"2026-12-26T{at}:00Z", **more)


def _said(what, by, at, why=""):
    return ho.entry(what, by=by, why=why, at=f"2026-12-26T{at}:00Z")


def _moved(entries, *, status="dispatched", worker="w", tap=TAP, **more):
    receipts = {"e1": {"status": status, "result": {"worker": worker}}}
    outbox = {"e1": tap, **more}
    return ho.handover_receipts(outbox, receipts, {"e1": entries}, now=NOW).get("e1")


@pytest.mark.parametrize(
    "entries, status",
    [
        ([_asked("w", "11:30")], None),  # still within the hour
        ([_asked("w", "10:30")], "unanswered"),
        ([_asked("w", "10:30"), _said("accepted", "w", "10:31")], "accepted"),
        ([_asked("w", "10:30"), _said("done", "w", "11:31")], "done"),
        ([_asked("w", "10:30"), _said("declined", "w", "10:31", "no")], "queued"),
        ([_asked("w", "10:30", fresh=True), _said("declined", "w", "10:31", "no")], "declined"),
    ],
)  # fmt: skip
def test_the_receipt_follows_what_the_session_said(entries, status):
    new = _moved(entries)
    assert (new and new["status"]) == status
    if status:
        assert new["result"]["worker"] == "w"
        assert new["result"]["handover"]["worker"] == "w"


def test_a_second_decline_comes_back_to_the_person_with_its_reason():
    entries = [
        _asked("a", "10:00"),
        _said("declined", "a", "10:01", "cannot tell whose word it is"),
        _asked("b", "10:10", fresh=True),
        _said("declined", "b", "10:11", "out of scope"),
    ]
    new = _moved(entries, worker="b")
    assert new["status"] == "declined"
    assert new["result"]["handover"]["why"] == "out of scope"


def test_a_receipt_nobody_recorded_or_taken_back_or_of_another_kind_stays():
    old = [_asked("w", "08:00")]
    assert _moved(old, worker="another") is None  # the record is behind
    assert _moved(old, u={"action": "undo", "undoes": "e1"}) is None
    assert _moved(old, tap={"action": "runbook"}) is None
    assert _moved(old, status="posted") is None
    assert ho.handover_receipts({"e1": TAP}, {}, {}, now=NOW) == {}


def test_a_queued_receipt_moves_only_on_a_late_yes():
    no = [_asked("w", "10:00"), _said("declined", "w", "10:01", "no")]
    assert _moved(no, status="queued") is None
    late = [*no, _said("accepted", "w", "10:02")]
    assert _moved(late, status="queued")["status"] == "accepted"


def test_a_moved_receipt_is_not_written_again():
    entries = [_asked("w", "10:00"), _said("accepted", "w", "10:01")]
    new = _moved(entries)
    assert (
        ho.handover_receipts({"e1": TAP}, {"e1": new}, {"e1": entries}, now=NOW) == {}
    )


def test_asking_again_needs_work_that_came_back_on_the_same_task():
    back = {"status": "declined", "result": {"handover": {"worker": "w"}}}
    again = {"action": "again", "task_id": "o/r#1", "of": "e1"}
    new = ho.ask_again({"e1": TAP, "e2": again}, {"e1": back})
    assert (new["e1"]["status"], new["e2"]["status"]) == ("queued", "recorded")
    for outbox, receipt in (
        ({"e1": TAP, "e2": {**again, "task_id": "o/r#2"}}, back),
        ({"e1": TAP, "e2": again}, {"status": "accepted"}),
        ({"e1": TAP, "e2": again, "u": {"action": "undo", "undoes": "e1"}}, back),
        ({"e1": {**TAP, "action": "runbook"}, "e2": again}, back),
    ):
        new = ho.ask_again(outbox, {"e1": receipt})
        assert list(new) == ["e2"] and new["e2"]["result"]["reason"]


# --- which session ----------------------------------------------------------------------


def _row(name, *, status="idle", repo="o/r", **more):
    return {"name": name, "status": status, "repo_url": f"https://github.com/{repo}", **more}  # fmt: skip


def test_a_session_whose_ledger_says_done_is_never_chosen():
    chosen = ho.choose_worker("o/r", [_row("desk-r", done=True), _row("b", done=True)])
    assert (chosen["do"], chosen["worker"], chosen["fresh"]) == ("spawn", "desk-r-2", True)  # fmt: skip
    assert {p["why"] for p in chosen["passed_over"]} == {"its ledger says done"}


def test_the_repositorys_own_worker_comes_first_and_a_busy_one_is_waited_for():
    assert ho.choose_worker("o/r", [_row("a"), _row("desk-r")])["worker"] == "desk-r"
    assert ho.choose_worker("o/r", [_row("desk-r", status="busy")])["do"] == "wait"
    assert ho.choose_worker("o/r", [_row("a", status="waiting")])["do"] == "spawn"
    assert ho.choose_worker("o/r", [_row("a", repo="o/other")])["do"] == "spawn"


def test_a_session_that_declined_is_not_asked_twice():
    chosen = ho.choose_worker("o/r", [_row("a"), _row("b")], declined=["a"])
    assert chosen["worker"] == "b"
    assert ho.choose_worker("o/r", [], declined=["desk-r"])["worker"] == "desk-r-2"


def test_the_ledger_beside_the_roster_decides(tmp_path, monkeypatch):
    monkeypatch.setenv("CROWSNEST_DATA_DIR", str(tmp_path))
    (tmp_path / "ledger").mkdir()
    (tmp_path / "ledger" / "a.md").write_text("# a\n\nstate: done, merged\n")
    (tmp_path / "ledger" / "b.md").write_text("# b\n\nstate: working\n")
    rows = [_row("a"), _row("b"), _row("c", archive={"archivable": True}), _row("d")]
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "crowsnest"
    (tmp_path / "rows.json").write_text(json.dumps({"sessions": rows}))
    fake.write_text(f'#!/bin/sh\ncat "{tmp_path}/rows.json"\n')
    fake.chmod(0o755)
    if sys.platform == "win32":
        pytest.skip("a shell script stands in for crowsnest")
    monkeypatch.setenv("PATH", f"{tmp_path}/bin:/usr/bin:/bin")
    assert [(r["name"], r["done"]) for r in ho.live_sessions()] == [
        ("a", True),
        ("b", False),
        ("c", True),
        ("d", False),
    ]


# --- the commands -----------------------------------------------------------------------


def test_the_commands_ask_answer_and_pick_a_new_session(isolated_dirs, monkeypatch):
    monkeypatch.setattr(ho, "live_sessions", lambda: [_row("a")])
    chosen = json.loads(cli.handover_worker("o/r", "e1"))
    assert (chosen["do"], chosen["worker"]) == ("send", "a")
    assert chosen["first"] == "ol handover-asked a e1"
    assert "ol board-event e1" in chosen["brief"]
    assert ho.read("e1") == []  # choosing writes nothing

    cli.handover_asked("a", "e1")
    with pytest.raises(SystemExit, match="--why"):
        cli.handover_say("e1", "declined")
    cli.handover_say("e1", "declined", why="cannot tell\nwhose word")
    assert [(e["what"], e.get("why")) for e in ho.read("e1")] == [
        ("asked", None),
        ("declined", "cannot tell whose word"),
    ]
    chosen = json.loads(cli.handover_worker("o/r", "e1"))
    assert (chosen["do"], chosen["worker"]) == ("spawn", "desk-r")
    assert chosen["first"] == "ol handover-asked desk-r e1 --fresh"


@pytest.mark.parametrize("event", ["../x", "", "a/b", "x" * 300, "-e"])
def test_an_id_that_could_name_another_file_is_refused(isolated_dirs, event):
    for run in (
        lambda: cli.handover_say(event, "accepted", by="a"),
        lambda: cli.handover_asked("a", event),
        lambda: cli.handover_worker("o/r", event),
        lambda: cli.board_event(event),
    ):
        with pytest.raises(SystemExit, match="not a board event"):
            run()


def test_the_brief_says_a_tap_is_no_permission():
    text = ho.brief(["e1", "e2"])
    assert "It is not a permission" in text
    for event in ("e1", "e2"):
        assert f"ol handover-say {event} declined --why" in text


# --- against a store --------------------------------------------------------------------


def test_the_event_command_reads_the_tap_and_writes_nothing(board):  # noqa: F811
    tap = {**TAP, "note": "do it\nthis way", "createdAt": "2026-12-26T09:00:00Z"}
    FakeBoard.collections = {"outbox": {"e1": tap}, "receipts": {}}
    said = cli.board_event("e1", env_file=str(board))
    assert "Answer: Apply it" in said and "Note: do it this way" in said
    assert "not a permission" in said
    assert json.loads(cli.board_event("e1", env_file=str(board), json_out=True))["event"] == tap  # fmt: skip
    with pytest.raises(SystemExit, match="no event e9"):
        cli.board_event("e9", env_file=str(board))
    assert FakeBoard.writes == []


def test_a_tick_shows_a_decline_and_starts_the_receiver_for_a_new_session(board):  # noqa: F811
    done = {"status": "dispatched", "result": {"worker": "a"}, "at": "2026-12-26T09:00:00Z"}  # fmt: skip
    FakeBoard.collections = {"outbox": {"e1": TAP}, "receipts": {"e1": done}}
    assert receiver_tick.check(board) == []
    ho.append("e1", ho.entry("asked", worker="a"))
    ho.append("e1", ho.entry("declined", by="a", why="not mine"))
    out = receiver_tick.check(board)
    assert out == ["1 queued receipt(s) due a retry"]
    assert out.keys != frozenset({"e1"})  # not the work the last session left
    assert out.handovers == "hand-overs: 1 updated"
    [(coll, doc, data)] = FakeBoard.writes
    assert (coll, doc, data["status"]) == ("receipts", "e1", "queued")
    assert data["result"]["handover"]["why"] == "not mine"
    FakeBoard.writes.clear()
    assert receiver_tick.check(board).handovers == "hand-overs: nothing new"
    assert FakeBoard.writes == []


def test_ask_again_on_the_card_is_applied_by_the_tick(board):  # noqa: F811
    back = {"status": "declined", "result": {"worker": "b", "handover": {"worker": "b"}}}  # fmt: skip
    again = {"action": "again", "task_id": "o/r#1", "of": "e1"}
    FakeBoard.collections = {
        "outbox": {"e1": TAP, "e2": again},
        "receipts": {"e1": back},
    }
    assert receiver_tick.check(board) == ["1 queued receipt(s) due a retry"]
    assert [w[1] for w in FakeBoard.writes] == ["e1", "e2"]
    assert FakeBoard.collections["receipts"]["e2"]["status"] == "recorded"


def test_a_record_that_cannot_be_applied_never_stops_the_check(board, monkeypatch):  # noqa: F811
    FakeBoard.collections = {"outbox": {"e1": TAP}, "receipts": {}}
    monkeypatch.setattr(ho, "handover_receipts", lambda *a, **k: 1 / 0)
    out = receiver_tick.check(board)
    assert out == ["1 event(s) without a receipt"]
    assert "ZeroDivisionError" in out.handovers
