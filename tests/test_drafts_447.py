"""#447, first source: an unsent draft needs the person on a symptom only, on this machine."""

from __future__ import annotations

import sys
import types
from datetime import datetime, timedelta, timezone

import pytest

from openloops import needs_me as N
from openloops.drafts import draft_rows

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


@pytest.mark.parametrize(
    "record, tier, why",
    [
        ({"send_by": _at(days=-3)}, "escalated", "was to go out 3 days ago"),
        ({"send_by": _at(hours=-2)}, "escalated", "was to go out less than a day ago"),
        ({"send_by": _at(days=-3), "state": "stale"}, "escalated", "3 days ago"),
        ({"send_by": _at(hours=5)}, "decide", "to go out within 5 h"),
        ({"send_by": _at(minutes=5), "state": "held"}, "decide", "within 1 h"),
        (
            {"state": "stale", "stale_when": "conversation_moved"},
            "decide",
            "others wrote since",
        ),
        ({"stale_when": _at(days=-1)}, "decide", "its date has passed"),
        ({"send_by": "2026-12-19"}, "escalated", "less than a day ago"),
        ({"origin": "adopted", "check": BLOCKED}, "decide", "attachment.missing"),
    ],
)
def test_a_symptom_puts_a_draft_on_the_list(record, tier, why):
    [row] = draft_rows([_draft(**record)], NOW)
    assert row["tier"] == tier and why in row["why"]
    assert (row["id"], row["title"]) == ("drafts:d1", "The export")
    assert N.rank([row])[0]["rank"] == 1


@pytest.mark.parametrize(
    "record",
    [
        {},
        {"state": "drafted"},
        {"send_by": _at(days=3)},
        {"stale_when": "conversation_moved"},
        {"stale_when": _at(days=1)},
        {"check": BLOCKED},  # made here: its writer was told at once
        {"origin": "adopted", "check": {"outcome": "warn"}},
        {"state": "sent", "send_by": _at(days=-3)},
        {"state": "abandoned", "send_by": _at(days=-3)},
        {"send_by": "soon", "stale_when": ["x"], "check": "x"},
        {"send_by": "9999-12-31"},
    ],
)
def test_a_draft_that_merely_exists_is_silent(record):
    assert draft_rows([_draft(**record)], NOW) == []


def test_a_bare_date_is_late_only_once_the_day_is_over():
    [row] = draft_rows([_draft(send_by="2026-12-20")], NOW)
    assert "to go out within" in row["why"]


def test_the_source_reads_correspond_s_records_and_says_when_there_is_none(monkeypatch):
    source = N.default_sources()["drafts"]
    monkeypatch.setitem(sys.modules, "correspond", None)
    monkeypatch.setitem(sys.modules, "correspond.drafts", None)
    data = N.needs_me(sources={"drafts": source}, now=NOW)
    assert data["listed"] and data["sources"]["drafts"]["missing"]
    fake = types.ModuleType("correspond.drafts")
    fake.drafts = lambda: [_draft(send_by=_at(days=-3)), 5, _draft(id="d2")]
    monkeypatch.setitem(sys.modules, "correspond", types.ModuleType("correspond"))
    monkeypatch.setitem(sys.modules, "correspond.drafts", fake)
    data = N.needs_me(sources={"drafts": source}, now=NOW)
    assert [r["ref"] for r in data["rows"]] == ["d1"]


def test_drafts_stay_off_what_is_published():
    assert "drafts" not in N.default_sources(board_only=True)
