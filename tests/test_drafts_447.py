"""#447, first source: an unsent draft needs the person on a symptom only, on this machine."""

from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime, timedelta, timezone

import pytest

from openloops import needs_me as N
from openloops import drafts as D

NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)


def _draft(**kw):
    made = {
        "id": "d1",
        "ref": "email:ada@example.com",
        "subject": "The export",
        "state": "ready",
        "created_at": "2026-12-10T09:00:00+00:00",
    }
    return {**made, **kw}


def _at(**kw):
    return (NOW + timedelta(**kw)).isoformat()


BLOCKED = {"outcome": "block", "line": "block: attachment.missing"}
MOVED = "others wrote in the conversation after the draft was made"
SEND = "correspond send-draft d1 --dry-run"


def _rows(*records):
    found = D.drafts_report(records, NOW)
    assert found["partial"] is None
    return found["rows"]


@pytest.mark.parametrize(
    "record, tier, why, act",
    [
        ({"send_by": _at(days=-3)}, "escalated", "was to go out 3 days ago", SEND),
        ({"send_by": _at(hours=-2)}, "escalated", "less than a day ago", SEND),
        ({"send_by": "2026-12-19"}, "escalated", "less than a day ago", SEND),
        ({"send_by": _at(days=-3), "state": "stale"}, "escalated", "3 days ago", SEND),
        ({"send_by": _at(days=-3), "state": "held"}, "escalated", "for your appr", ""),
        ({"send_by": _at(hours=5)}, "decide", "to go out within 5 h", SEND),
        ({"send_by": _at(minutes=84)}, "decide", "within 2 h", SEND),
        ({"state": "stale", "stale_reason": MOVED}, "decide", f"({MOVED})", ""),
        ({"state": "stale", "stale_when": "2027-01-01"}, "decide", "marked stale", ""),
        (
            {"state": "stale", "send_by": _at(hours=2)},
            "decide",
            "within 2 h; stale",
            "",
        ),
        ({"stale_when": _at(days=-1)}, "decide", "its date has passed", ""),
        ({"state": "failed"}, "decide", "may have gone out already", ""),
        ({"state": "failed", "stale_when": _at(days=-1)}, "decide", "look there", ""),
        ({"state": "failed", "send_by": _at(days=-3)}, "escalated", "look there", ""),
        ({"mailbox": {"copies": ["m1"]}}, "decide", "look there", ""),
        ({"origin": "adopted", "check": BLOCKED}, "decide", "attachment.missing", ""),
        (
            {"origin": "adopted", "send_by": _at(days=-3)},
            "escalated",
            "mail client",
            "",
        ),
    ],
)
def test_a_symptom_puts_a_draft_on_the_list(record, tier, why, act):
    [row] = _rows(_draft(**record))
    assert (row["tier"], row["act"]) == (tier, act) and why in row["why"]
    assert (row["id"], row["title"]) == ("drafts:d1", "The export")


@pytest.mark.parametrize(
    "record",
    [
        {},
        {"state": "drafted"},
        {"state": "held"},  # its approval surface shows it
        {"state": "held", "stale_when": _at(days=-1)},
        {"send_by": _at(days=3)},
        {"stale_when": "conversation_moved"},
        {"stale_when": _at(days=1)},
        {"check": BLOCKED},  # made here: its writer was told at once
        {"origin": "adopted", "check": {"outcome": "warn"}},
        {"mailbox": {"copies": ["m1"], "dismissed": ["m1"]}},
        {"state": "sent", "send_by": _at(days=-3)},
        {"state": "abandoned", "send_by": _at(days=-3)},
        {"send_by": "soon", "stale_when": ["x"], "check": "x"},
        {"send_by": "9999-12-31"},
    ],
)
def test_a_draft_that_merely_exists_is_silent(record):
    assert _rows(_draft(**record)) == []


def test_a_bare_date_is_late_only_once_the_day_is_over():
    [row] = _rows(_draft(send_by="2026-12-20"))
    assert "to go out within 12 h" in row["why"]


def test_a_row_says_since_when_it_needs_the_person():
    changed = "2026-11-01T00:00:00Z"
    [late] = _rows(_draft(send_by=_at(hours=-1), state_at=changed))
    assert late["at"] == "2026-12-20T11:00:00Z"
    [stale] = _rows(_draft(state="stale", state_at=changed))
    assert stale["at"] == changed


def test_an_odd_record_hides_no_other_and_its_words_are_data():
    late = {"send_by": _at(days=-3)}
    odd = [
        5,
        _draft(state=[]),
        _draft(mailbox={"copies": 5}),
        _draft(**late, state_at=5),
        _draft(**late, state_at="0001-01-01T00:00:00+14:00"),
        _draft(**late, id="x; touch /tmp/p", subject="a\x1b[8mb"),
        _draft(**late),
    ]
    found = D.drafts_report(odd, NOW)
    assert found["rows"][-1]["ref"] == "d1"
    assert found["partial"] == "3 records could not be read"
    [hostile] = [r for r in found["rows"] if "touch" in r["ref"]]
    assert hostile["act"] == "" and "\x1b" not in hostile["title"]


@pytest.fixture
def correspond(monkeypatch):
    """Stand in for the command: ``correspond(text)`` makes it print that."""

    def prints(text, code=0):
        run = f"import sys; print({text!r}); sys.exit({code})"
        monkeypatch.setattr(D, "COMMAND", (sys.executable, "-c", run))

    return prints


def _asked():
    return N.needs_me(sources={"drafts": N.default_sources()["drafts"]}, now=NOW)


def test_the_source_asks_the_command(correspond):
    records = [_draft(send_by=_at(days=-3)), _draft(id="d2")]
    correspond(json.dumps({"ok": True, "drafts": records}))
    data = _asked()
    assert data["listed"] and [r["ref"] for r in data["rows"]] == ["d1"]


def test_a_record_correspond_could_not_read_is_named(correspond):
    late = _draft(send_by=_at(days=-3))
    damaged = ["d2.json", "d3\x1b[8m.json"]
    correspond(json.dumps({"ok": True, "drafts": [late], "unreadable": damaged}))
    data = _asked()
    assert [r["ref"] for r in data["rows"]] == ["d1"]
    said = data["sources"]["drafts"]["error"]
    assert "2 records could not be read by correspond: d2.json, d3" in said
    assert "\x1b" not in said


@pytest.mark.parametrize("unreadable", [{}, {"unreadable": []}, {"unreadable": None}])
def test_nothing_unreadable_is_the_whole_answer(correspond, unreadable):
    records = [_draft(send_by=_at(days=-3))]
    correspond(json.dumps({"ok": True, "drafts": records, **unreadable}))
    assert D.drafts_source(NOW)["partial"] is None


@pytest.mark.parametrize("odd", [5, True, "d2.json", {"d2": 1}, ["\x1b" * 500] * 90])
def test_an_odd_list_of_the_unreadable_hides_no_draft(correspond, odd):
    records = [_draft(send_by=_at(days=-3))]
    correspond(json.dumps({"ok": True, "drafts": records, "unreadable": odd}))
    found = D.drafts_source(NOW)
    assert len(found["rows"]) == 1 and "\x1b" not in found["partial"]
    assert "by correspond" in found["partial"] and len(found["partial"]) < 300


def test_what_neither_could_read_is_said_together(correspond):
    correspond(json.dumps({"ok": True, "drafts": [5], "unreadable": ["d2"]}))
    assert D.drafts_source(NOW)["partial"] == (
        "1 record could not be read; 1 record could not be read by correspond: d2"
    )


def test_years_of_sent_messages_do_not_stop_it(monkeypatch, tmp_path):
    sent = [_draft(id=f"s{n}", state="sent", intent="x" * 1500) for n in range(1500)]
    path = tmp_path / "all.json"
    path.write_text(json.dumps({"drafts": [*sent, _draft(send_by=_at(days=-3))]}))
    show = f"print(open({str(path)!r}).read())"
    monkeypatch.setattr(D, "COMMAND", (sys.executable, "-c", show))
    assert path.stat().st_size > 2 << 20
    assert [r["ref"] for r in _asked()["rows"]] == ["d1"]


def test_without_the_command_it_is_not_installed(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    data = _asked()
    assert data["listed"] and data["sources"]["drafts"]["missing"]


@pytest.mark.parametrize("text, code", [("{}", 0), ("[]", 0), ("x", 0), ("{}", 3)])
def test_a_command_that_fails_is_said(correspond, text, code):
    correspond(text, code)
    data = _asked()
    assert not data["listed"] and data["sources"]["drafts"]["error"]


def test_drafts_stay_off_what_is_published(correspond, tmp_path):
    assert "drafts" not in N.default_sources(board_only=True)
    correspond(json.dumps({"drafts": [_draft(send_by=_at(days=-3))]}))
    data = _asked()  # even when the whole list is handed to the board or the review
    assert "The export" not in N.write_board(tmp_path, data).read_text()
    packet = N.review_packet(needs=data, review={"sections": []}, now=NOW)
    assert "ada@example.com" not in json.dumps(N.scrubbed(packet))
