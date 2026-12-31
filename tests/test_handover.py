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
    own, target = ho.ask_again({"e1": TAP, "e2": again}, {"e1": back})["e2"]
    assert (own["status"], target["status"]) == ("recorded", "queued")
    for outbox, receipt in (
        ({"e1": TAP, "e2": {**again, "task_id": "o/r#2"}}, back),
        ({"e1": TAP, "e2": again}, {"status": "accepted"}),
        ({"e1": TAP, "e2": again, "u": {"action": "undo", "undoes": "e1"}}, back),
        ({"e1": {**TAP, "action": "runbook"}, "e2": again}, back),
    ):
        new = ho.ask_again(outbox, {"e1": receipt})
        assert list(new) == ["e2"] and new["e2"][0]["result"]["reason"]
        assert new["e2"][1] is None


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
    chosen = ho.choose_worker("o/r", [_row("a"), _row("b")], asked=["a"])
    assert chosen["worker"] == "b"
    assert ho.choose_worker("o/r", [], asked=["desk-r"])["worker"] == "desk-r-2"


def test_the_ledger_beside_the_roster_decides(tmp_path, monkeypatch):
    monkeypatch.setenv("CROWSNEST_DATA_DIR", str(tmp_path))
    (tmp_path / "ledger").mkdir()
    (tmp_path / "ledger" / "a.md").write_text("# a\n\nstate: done, merged\n")
    (tmp_path / "ledger" / "fix-the-parser.md").write_text("state: done\n")
    (tmp_path / "ledger" / "b.md").write_text("# b\n\nstate: working\n")
    rows = [_row("a"), _row("b"), _row("c", archive={"archivable": True}), _row("d")]
    rows.append(_row("fix the parser"))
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
        ("fix the parser", True),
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
    # after a decline a new session, though another idle one is there
    monkeypatch.setattr(ho, "live_sessions", lambda: [_row("a"), _row("b")])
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
    text = ho.brief(["e1", "e2"], worker="desk r")
    assert "It is not a permission" in text
    for event in ("e1", "e2"):
        assert f"ol handover-say {event} declined --by 'desk r' --why" in text


# --- what two sweeps, two sessions or two machines may not do ---------------------------


def _choose(*events):
    return json.loads(cli.handover_worker("o/r", *events))


def test_a_sweep_that_stopped_halfway_asks_no_second_session(
    isolated_dirs, monkeypatch
):
    monkeypatch.setattr(ho, "live_sessions", lambda: [_row("desk-r", status="busy")])
    cli.handover_asked("desk-r", "e1", fresh=True)
    chosen = _choose("e1", "e2")
    assert chosen["already"] == {"e1": "desk-r"} and chosen["events"] == ["e2"]
    assert chosen["do"] == "wait"  # e2 waits for the same worker, still busy
    cli.handover_say("e1", "accepted", by="desk-r")
    assert _choose("e1")["do"] == "none" and "brief" not in _choose("e1")
    # it declined one of two and is busy with the other: no second worker beside it
    ho.append("e2", ho.entry("asked", worker="desk-r"))
    cli.handover_say("e2", "declined", by="desk-r", why="not here")
    monkeypatch.setattr(ho, "live_sessions", lambda: [_row("desk-r", status="busy")])
    chosen = ho.choose_worker("o/r", ho.live_sessions(), asked=["desk-r"])
    assert (chosen["do"], chosen["worker"]) == ("wait", "desk-r")


def test_a_late_session_is_told_the_work_is_anothers(isolated_dirs):
    cli.handover_asked("a", "e1")
    cli.handover_asked("b", "e1", fresh=True)
    for said in (("accepted", ""), ("declined", "no")):
        with pytest.raises(SystemExit, match="is with b now, not with a: do nothing"):
            cli.handover_say("e1", said[0], by="a", why=said[1])
    assert [e["what"] for e in ho.read("e1")] == ["asked", "asked"]
    cli.handover_asked("fix  it", "e2")
    cli.handover_say("e2", "accepted", by="fix  it")  # as the brief spells it
    assert ho.read("e2")[-1]["what"] == "accepted"


def test_an_answer_changed_since_is_never_carried_on():
    first = {**TAP, "createdAt": "2026-12-26T09:00:00Z"}
    newer = {**TAP, "answer": "Leave it", "createdAt": "2026-12-26T09:10:00Z"}
    record = [
        ho.entry("asked", worker="a", at="2026-12-26T09:05:00Z"),
        ho.entry("declined", by="a", why="no", at="2026-12-26T09:12:00Z"),
    ]
    receipts = {"e1": {"status": "dispatched", "result": {"worker": "a"}}}
    now = ho._when("2026-12-26T09:15:00Z")
    move = lambda box, rc: ho.handover_receipts(box, rc, {"e1": record}, now=now)  # noqa: E731
    assert move({"e1": first}, receipts)["e1"]["status"] == "queued"
    for action in ("answer", "run", "done", "skip"):
        box = {"e1": first, "e2": {**newer, "action": action}}
        assert move(box, receipts) == {}, action
        again = {
            **box,
            "e3": {"action": "again", "task_id": TAP["task_id"], "of": "e1"},
        }
        came_back = {"e1": {"status": "declined", "result": {}}}
        own, target = ho.ask_again(again, came_back)["e3"]
        assert target is None and "since" in own["result"]["reason"]
    # waiting for a new session when it was changed, or taken back: it waits no more
    waiting = {"e1": {"status": "queued", "result": {"handover": {"again": True}}}}
    undo = {"action": "undo", "undoes": "e1", "task_id": TAP["task_id"]}
    for later in (newer, undo):
        new = move({"e1": first, "e2": later}, waiting)["e1"]
        assert new["status"] == "cancelled"
        assert new["result"]["replaced"] is (later is newer)
        assert move({"e1": first, "e2": later}, {"e1": new}) == {}
        # the later tap undone, the first one stands again and waits again
        assert move({"e1": first}, {"e1": new})["e1"]["status"] == "queued"


@pytest.mark.parametrize(
    "result",
    [
        {"status": "posted", "result": {"task": "attempted"}},
        {"status": "recorded", "result": {"task": "refused"}},
        {"status": "failed", "result": {"error": "gone"}},
    ],
)
def test_a_done_that_left_the_task_open_drops_no_answer(result):
    entries = [_asked("w", "10:30", fresh=True), _said("declined", "w", "10:31", "no")]
    done = {"action": "done", "task_id": TAP["task_id"], "createdAt": "2026-12-26T10:40:00Z"}  # fmt: skip
    first = {**TAP, "createdAt": "2026-12-26T10:00:00Z"}
    receipts = {"e1": {"status": "dispatched", "result": {"worker": "w"}}}
    move = lambda rc: ho.handover_receipts({"e1": first, "e2": done}, rc, {"e1": entries}, now=NOW)  # noqa: E731  # fmt: skip
    assert move({**receipts, "e2": result})["e1"]["status"] == "declined"
    assert "e1" not in move(receipts)
    closed = {"status": "posted", "result": {"task": "closed"}}
    assert "e1" not in move({**receipts, "e2": closed})


def test_two_taps_on_one_button_ask_one_new_session():
    again = {"action": "again", "task_id": TAP["task_id"], "of": "e1"}
    back = {"e1": {"status": "declined", "result": {}}}
    new = ho.ask_again({"e1": TAP, "e2": again, "e3": again}, back)
    assert new["e2"][1]["result"]["handover"]["since"] == "e2" and new["e3"][1] is None


def test_an_older_ask_of_another_machine_changes_nothing():
    """Two machines name their session alike: the newer ask is the one that counts."""
    here = [_asked("w", "10:00", fresh=True), _said("declined", "w", "10:01", "no")]
    seen = {"worker": "w", "handover": {"worker": "w", "asked": "2026-12-26T10:30:00Z"}}
    for status in ("accepted", "unanswered"):
        receipts = {"e1": {"status": status, "result": seen}}
        assert ho.handover_receipts({"e1": TAP}, receipts, {"e1": here}, now=NOW) == {}


def test_an_ask_again_that_was_taken_back_moves_nothing():
    box = {
        "e1": TAP,
        "e2": {"action": "again", "task_id": TAP["task_id"], "of": "e1"},
        "e3": {"action": "undo", "undoes": "e2", "task_id": TAP["task_id"]},
    }
    own, target = ho.ask_again(box, {"e1": {"status": "declined"}})["e2"]
    assert target is None and own["result"]["reason"] == "taken back"


@pytest.mark.parametrize("status", ["dispatched", "accepted", "declined", "unanswered"])
def test_another_machines_record_never_moves_this_hand_over(status):
    record = [
        ho.entry("asked", worker="here", fresh=True, at="2026-12-26T09:05:00Z"),
        ho.entry("declined", by="here", why="no", at="2026-12-26T09:06:00Z"),
    ]
    receipts = {"e1": {"status": status, "result": {"worker": "there"}}}
    now = ho._when("2026-12-26T09:15:00Z")
    assert ho.handover_receipts({"e1": TAP}, receipts, {"e1": record}, now=now) == {}


def test_a_session_of_another_owners_repository_is_not_ours():
    rows = [_row("desk-r", repo="someone/r")]
    assert ho.choose_worker("o/r", rows)["do"] == "spawn"
    assert ho.choose_worker("O/R", [_row("a")])["worker"] == "a"  # case says nothing
    assert ho.choose_worker("o/r", [_row("a", repo="O/R")])["worker"] == "a"
    assert ho.choose_worker("o/r", [{**_row("desk-r"), "repo_url": None}])["do"] == "send"  # fmt: skip
    assert ho.choose_worker("o/r", [_row("a")], fresh=True)["do"] == "spawn"


def test_a_line_cut_short_costs_only_itself(isolated_dirs):
    ho.append("e1", ho.entry("asked", worker="a"))
    path = ho.handovers_dir() / "e1.jsonl"
    path.write_text(path.read_text() + '{"what": "acc')
    ho.append("e1", ho.entry("accepted", by="a"))
    assert [e["what"] for e in ho.read("e1")] == ["asked", "accepted"]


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


def test_a_receipt_changed_since_the_listing_is_left_for_the_next_tick(board):  # noqa: F811
    old = {"status": "dispatched", "result": {"worker": "a"}}
    FakeBoard.collections = {"outbox": {"e1": TAP}, "receipts": {"e1": {"status": "failed"}}}  # fmt: skip
    ho.append("e1", ho.entry("asked", worker="a"))
    ho.append("e1", ho.entry("declined", by="a", why="no"))

    class Store:
        def get(self, collection, key):
            return {"data": {"status": "posted"}, "version": 7}

        def put(self, *args, **kwargs):
            raise AssertionError("written over somebody's change")

    now = ho._when("2026-12-26T09:15:00Z")
    receipts = {"e1": dict(old)}
    said = receiver_tick._sync_handovers(Store(), {"e1": TAP}, receipts, now=now)
    assert said == "hand-overs: nothing new" and receipts["e1"] == old
    # nor is an "ask again" marked as applied when its target could not be written
    box = {"e1": TAP, "e2": {"action": "again", "task_id": TAP["task_id"], "of": "e1"}}
    back = {"e1": {"status": "declined", "result": {"worker": "x"}}}
    receiver_tick._sync_handovers(Store(), box, back, now=now)
    assert "e2" not in back


def test_one_ask_again_starts_one_session_not_one_a_tick(board):  # noqa: F811
    asked = {"status": "queued", "result": {"handover": {"again": True, "since": "e2"}}}
    keys = set()
    for minute in (1, 9):  # the session rewrote the receipt and kept `handover`
        asked = {**asked, "at": f"2026-12-26T09:0{minute}:00Z"}
        FakeBoard.collections = {"outbox": {"e1": TAP}, "receipts": {"e1": asked}}
        keys.add(receiver_tick.check(board).keys)
    assert len(keys) == 1


def test_work_for_a_new_session_does_not_wait_for_the_next_retry(board):  # noqa: F811
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc).isoformat()
    waits = {"status": "queued", "at": now, "result": {}}
    FakeBoard.collections = {"outbox": {"e1": TAP}, "receipts": {"e1": waits}}
    assert receiver_tick.check(board) == []
    waits["result"] = {"handover": {"again": True, "since": "x"}}
    assert receiver_tick.check(board) == ["1 queued receipt(s) due a retry"]


def test_a_later_yes_takes_the_old_reason_away():
    entries = [_asked("w", "10:30"), _said("accepted", "w", "10:31")]
    old = {"status": "unanswered", "result": {"worker": "w", "reason": "no answer"}}
    new = ho.handover_receipts({"e1": TAP}, {"e1": old}, {"e1": entries}, now=NOW)["e1"]
    assert new["status"] == "accepted" and "reason" not in new["result"]
