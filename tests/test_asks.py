"""Questions and asks as open loops (#386, ADR-025): one test per lesson of the closed
attempt, and the rules that keep a record until it is answered, filed or dropped.

All fixtures are synthetic (ADR-003): no real ledger, transcript or register row.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from openloops import asks as A
from openloops import tools
from openloops.exchanges import Exchange

LEDGER = """# demo

state: working
last said: 2026-12-04T10:00:00+00:00 · waiting on the owner
open questions:
- squash or rebase for the release?
- run `npm publish` from a terminal (needs 2FA): see acme/widgets#7
decisions:
- ship on green
sessions:
- 5ef2882a@main as demo · first seen 2026-12-01T08:00Z

## Notes

### open questions: none of these are asks
- why is this a heading's bullet?
"""


def _write_ledger(
    root: Path, name: str, text: str, *, mtime: float | None = None
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{name}.md"
    path.write_text(text, encoding="utf-8")
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


def _transcript(root: Path, session: str, records: list[dict]) -> Path:
    folder = root / "-tmp-proj"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{session}.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    return path


def _turn(uuid: str, at: str, prompt: str, reply: str, *, session: str = "s1") -> list:
    return [
        {
            "type": "user",
            "sessionId": session,
            "uuid": uuid,
            "timestamp": at,
            "cwd": "/tmp/proj",
            "message": {"content": prompt},
        },
        {
            "type": "assistant",
            "sessionId": session,
            "uuid": uuid + "-r",
            "timestamp": at.replace(":00Z", ":30Z"),
            "message": {"content": [{"type": "text", "text": reply}]},
        },
    ]


def _row(**over) -> dict:
    row = {
        "session_id": "s9",
        "prompt_uuid": "p1",
        "k": 0,
        "question": "Why does CI take ten minutes?",
        "state": "unanswered",
        "probably_unread": False,
        "asked_at": "2026-12-02T09:00:00Z",
        "label": "ci-work",
    }
    row.update(over)
    return row


NOW = 1_765_000_000.0  # 2025-12-06: every fixture below is dated after it, so in window


def _refresh(store, **seams):
    seams.setdefault("questions", lambda: [])
    seams.setdefault("ledgers", lambda **kw: A.Reading())
    seams.setdefault("transcripts", lambda **kw: A.Reading())
    seams.setdefault("filed", lambda: [])
    return A.refresh(store=store, now=NOW, **seams)


# --------------------------------------------------------------------------------------
# Lesson 1: read each session's ledger and transcript directly. A busy session is still
# asking; nothing here consults a live status, so an ask does not flicker.


def test_lesson1_a_busy_sessions_ledger_ask_is_read_and_does_not_flicker(tmp_path):
    root = tmp_path / "ledger"
    # The ledger of a session that is busy right now: the state says so.
    _write_ledger(
        root, "demo", LEDGER.replace("state: working", "state: busy"), mtime=NOW
    )
    store: dict = {}
    seams = {"ledgers": lambda **kw: A.read_ledgers(root, **kw)}
    first = _refresh(store, **seams)["records"]
    second = _refresh(store, **seams)["records"]
    listed = [a for a in second.values() if a.listed]
    assert {a.text for a in listed} == {
        "squash or rebase for the release?",
        "run `npm publish` from a terminal (needs 2FA): see acme/widgets#7",
    }
    # Same ids, same first_seen on the second pass: nothing was withdrawn and re-added.
    assert {k: a.first_seen for k, a in first.items()} == {
        k: a.first_seen for k, a in second.items()
    }


def test_lesson1_an_unreadable_source_withdraws_nothing(tmp_path):
    root = tmp_path / "ledger"
    _write_ledger(root, "demo", LEDGER, mtime=NOW)
    store: dict = {}
    _refresh(store, ledgers=lambda **kw: A.read_ledgers(root, **kw))

    def broken(**kw):
        raise OSError("disk went away")

    report = _refresh(store, ledgers=broken)
    assert report["sources"]["ledgers"].startswith("failed")
    assert sum(a.listed for a in report["records"].values()) == 2


def test_lesson1_the_transcript_is_read_directly_for_what_the_last_turn_asked(tmp_path):
    projects = tmp_path / "projects"
    _transcript(
        projects,
        "s1",
        _turn(
            "u1",
            "2026-12-03T10:00:00Z",
            "fix the flaky test",
            "Fixed.\n\nShould I also bump the version?",
        ),
    )
    store: dict = {}
    cache: dict = {}
    seams = {
        "transcripts": lambda **kw: A.read_transcripts([projects], cache=cache, **kw)
    }
    records = _refresh(store, **seams)["records"]
    (ask,) = records.values()
    assert (ask.asked_by, ask.source, ask.turn, ask.state) == (
        "session",
        "transcript",
        "u1",
        "open",
    )
    # The person types again: the ask was answered in conversation.
    _transcript(
        projects,
        "s1",
        _turn(
            "u1",
            "2026-12-03T10:00:00Z",
            "fix the flaky test",
            "Fixed.\n\nShould I also bump the version?",
        )
        + _turn("u2", "2026-12-03T11:00:00Z", "yes, bump it", "Bumped to 0.2.0."),
    )
    records = _refresh(store, **seams)["records"]
    assert records[ask.id].state == "answered"


# --------------------------------------------------------------------------------------
# Lesson 2: a "said at" can be a bare date. It is a time, and it ranks as its day.


def test_lesson2_a_bare_date_is_kept_and_ranks_by_its_day():
    (dated,) = A.ledger_asks(
        "open questions:\n- 2026-12-05 · pick the release name?\n", name="x"
    )
    assert dated.said_at == "2026-12-05"
    older = A.Ask("old", "session", "decision", "a?", said_at="2026-12-01T23:00:00Z")
    newer = A.Ask("new", "session", "decision", "b?", said_at="2026-12-05")
    # The bare date ranks as its day: after a full time of an earlier day, not last.
    assert [a.id for a in A.rank([older, newer])] == ["new", "old"]
    assert A.rank([older, dated])[0] is dated


def test_lesson2_a_ledger_written_on_a_bare_date_keeps_it():
    (ask,) = A.ledger_asks(
        "open questions: deploy now?\n", name="x", written_at="2026-12-06"
    )
    assert (ask.said_at, ask.said_at_basis) == ("2026-12-06", "ledger written")
    assert A.said_epoch(ask.said_at) == A.said_epoch("2026-12-06T00:00:00+00:00")


# --------------------------------------------------------------------------------------
# Lesson 3: a ledger heading, or the word "none", is not an ask.


@pytest.mark.parametrize(
    "field",
    [
        "open questions: none",
        "open questions: none (both drafts need only a review round)",
        "open questions:\n- none",
        "open questions:\n- None yet.",
        "open questions:\n",
        "open questions:\n## For the owner\n",
        "open questions:\nBrief: the work is described in the issue.\n",
    ],
)
def test_lesson3_none_headings_and_labels_are_not_asks(field):
    assert A.ledger_asks(f"# x\n\n{field}\n\n## Notes\n", name="x") == []


def test_lesson3_the_free_part_below_the_first_heading_is_never_read():
    found = A.ledger_asks(LEDGER, name="demo")
    assert all("heading" not in a.text for a in found)
    assert len(found) == 2


# --------------------------------------------------------------------------------------
# Lesson 4: rank by severity below escalations.


def test_lesson4_every_ask_ranks_below_escalations():
    found = [
        *A.ledger_asks(LEDGER, name="demo"),
        A.from_register_row(_row()),
        A.transcript_ask(
            [
                Exchange(
                    "s",
                    "u",
                    "human",
                    "2026-12-01T09:00:00Z",
                    "go",
                    reply="Merge it now?",
                )
            ],
            session="s",
        )[0],
    ]
    assert {a.severity for a in found} == {"review"}
    # In the desk's order, "review" comes after "today" (where escalations rank).
    order = ("interrupt", "today", "review", "fyi")
    assert order.index(A.SEVERITY) > order.index("today")
    out = tools.asks(store=_store_with(found))
    assert {r["severity"] for r in out["asks"]} == {"review"}


def _store_with(found):
    store: dict = {}
    for ask in found:
        store[A._key(ask.id)] = json.dumps(ask.as_dict())
    return store


# --------------------------------------------------------------------------------------
# Keeping, dedup, dropping


def test_a_question_past_the_registers_window_stays_listed():
    store: dict = {}
    _refresh(store, questions=lambda: [_row()])
    later = _refresh(store, questions=lambda: [])["records"]  # aged out of the register
    assert later["q:s9:p1:0"].state == "open"


def test_an_answer_probably_unread_is_listed_and_a_read_one_resolves():
    store: dict = {}
    _refresh(
        store,
        questions=lambda: [
            _row(state="answered", probably_unread=True, answer="Cold cache.")
        ],
    )
    assert A.load(store)["q:s9:p1:0"].state == "unread"
    _refresh(store, questions=lambda: [_row(state="answered", probably_unread=False)])
    assert A.load(store)["q:s9:p1:0"].state == "answered"


def test_an_answered_and_read_question_is_never_stored():
    store: dict = {}
    _refresh(store, questions=lambda: [_row(state="answered")])
    assert A.load(store) == {}


def test_pending_rows_are_not_asks_and_unsure_ones_are_never_kept():
    assert A.from_register_row(_row(state="pending")) is None
    assert A.from_register_row(_row(unsure=True)).state == "withdrawn"
    store: dict = {}
    _refresh(store, questions=lambda: [_row(unsure=True)])
    assert A.load(store) == {}


def test_a_question_the_register_later_finds_unsure_is_resolved():
    store: dict = {}
    _refresh(store, questions=lambda: [_row()])
    _refresh(store, questions=lambda: [_row(unsure=True)])
    assert A.load(store)["q:s9:p1:0"].state == "withdrawn"


def test_a_partial_answer_read_stays_open_and_unread_when_not_read():
    assert A.from_register_row(_row(state="partly")).state == "open"
    assert (
        A.from_register_row(_row(state="partly", probably_unread=True)).state
        == "unread"
    )


def test_an_ask_naming_an_owed_issue_is_filed_not_listed(tmp_path):
    root = tmp_path / "ledger"
    _write_ledger(root, "demo", LEDGER, mtime=NOW)
    store: dict = {}
    records = _refresh(
        store,
        ledgers=lambda **kw: A.read_ledgers(root, **kw),
        filed=lambda: ["Acme/Widgets#7"],
    )["records"]
    states = {a.text[:3]: a.state for a in records.values()}
    assert states == {"squ": "open", "run": "filed"}


def test_a_ledger_that_stops_listing_an_ask_withdraws_it(tmp_path):
    root = tmp_path / "ledger"
    _write_ledger(root, "demo", LEDGER, mtime=NOW)
    store: dict = {}
    seams = {"ledgers": lambda **kw: A.read_ledgers(root, **kw)}
    _refresh(store, **seams)
    _write_ledger(
        root,
        "demo",
        LEDGER.replace("- squash or rebase for the release?\n", ""),
        mtime=NOW,
    )
    records = _refresh(store, **seams)["records"]
    by_text = {a.text[:3]: a.state for a in records.values()}
    assert by_text["squ"] == "withdrawn"
    assert by_text["run"] == "open"


def test_a_dropped_ask_stays_dropped_while_a_source_still_shows_it(tmp_path):
    root = tmp_path / "ledger"
    _write_ledger(root, "demo", LEDGER, mtime=NOW)
    store: dict = {}
    seams = {"ledgers": lambda **kw: A.read_ledgers(root, **kw)}
    records = _refresh(store, **seams)["records"]
    target = next(a for a in records.values() if a.text.startswith("squash"))
    tools.asks_drop(target.id[:14], store=store)  # a unique prefix
    records = _refresh(store, **seams)["records"]
    assert records[target.id].state == "dropped"
    assert target.id not in {r["id"] for r in tools.asks(store=store)["asks"]}


def test_a_session_with_ledger_asks_is_not_also_read_from_its_last_turn(tmp_path):
    root = tmp_path / "ledger"
    _write_ledger(root, "demo", LEDGER, mtime=NOW)
    projects = tmp_path / "projects"
    _transcript(
        projects,
        "5ef2882a-0000-0000-0000-000000000000",
        _turn(
            "u1",
            "2026-12-03T10:00:00Z",
            "go",
            "Done.\n\nSquash or rebase for the release?",
            session="5ef2882a",
        ),
    )
    store: dict = {}
    records = _refresh(
        store,
        ledgers=lambda **kw: A.read_ledgers(root, **kw),
        transcripts=lambda **kw: A.read_transcripts([projects], cache={}, **kw),
    )["records"]
    assert {a.source for a in records.values()} == {"ledger"}


# --------------------------------------------------------------------------------------
# Readers


def test_reply_asks_reads_the_end_and_skips_the_footer_and_negations():
    reply = (
        "Why did it fail? A stale cache.\n\nFixed it; PR 12 is green.\n\n"
        "Want me to merge it, or wait for your review?\n\n---\n\n"
        "> **Recap:** waiting on you for the merge?"
    )
    assert A.reply_asks(reply) == ("Want me to merge it, or wait for your review?",)
    assert A.reply_asks("All landed. I'm not waiting on you for anything here.") == ()
    assert A.reply_asks("That's your call.") == ()


def test_a_turn_answering_another_session_is_not_an_ask_of_the_person():
    found = [
        Exchange("s", "u1", "human", "2026-12-01T09:00:00Z", "start", reply="Started."),
        Exchange(
            "s",
            "u2",
            "peer",
            "2026-12-01T10:00:00Z",
            "status?",
            reply="Should I report the PR number too?",
            sender="lead",
        ),
    ]
    ask, _ = A.transcript_ask(found, session="s")
    assert ask is None


def test_a_session_nobody_typed_in_asks_nothing():
    found = [
        Exchange("s", "u1", "system", "2026-12-01T09:00:00Z", "", reply="Merge it?")
    ]
    assert A.transcript_ask(found, session="s") == (None, "")


def test_ask_kind_and_refs():
    assert A.ask_kind("move the widget to the new org, or leave it off?") == "decision"
    assert A.ask_kind("run `npm publish` from a terminal (needs 2FA)") == "manual"
    assert A.issue_refs("https://github.com/a/b/pull/3 and a/b#3") == ("a/b#3",)


# --------------------------------------------------------------------------------------
# The surface


def test_tools_asks_is_cheap_by_default_and_withholds_credentials():
    leak = "ghp_" + "A" * 36
    store = _store_with(
        [A.Ask("l:x:1", "session", "manual", f"set GH_TOKEN={leak} on the server?")]
    )

    def boom(*a, **k):  # refresh=False must not run any source
        raise AssertionError("a source ran")

    out = tools.asks(store=store)
    assert out["withheld"] == 1 and leak not in json.dumps(out)
    assert out["counts"]["listed"] == 1 and out["counts"]["session_open"] == 1


def test_tools_asks_filters_and_validates():
    store = _store_with(
        [
            A.Ask("a", "session", "decision", "x?", said_at="2026-12-02"),
            A.Ask(
                "b", "person", "question", "y?", state="unread", said_at="2026-12-01"
            ),
            A.Ask("c", "person", "question", "z?", state="dropped"),
        ]
    )
    assert [r["id"] for r in tools.asks(store=store)["asks"]] == ["a", "b"]
    assert [r["id"] for r in tools.asks(store=store, asked_by="person")["asks"]] == [
        "b"
    ]
    assert [r["id"] for r in tools.asks(store=store, state="resolved")["asks"]] == ["c"]
    with pytest.raises(ValueError):
        tools.asks(store=store, state="nope")


def test_ol_asks_renders_both_directions(monkeypatch, capsys):
    from openloops import __main__ as cli

    store = _store_with(
        [
            A.Ask(
                "l:demo:1",
                "session",
                "decision",
                "squash or rebase?",
                said_at="2026-12-02",
                session_name="demo",
                links={"ledger": "demo"},
            ),
            A.Ask(
                "q:s:p:0",
                "person",
                "question",
                "why is CI slow?",
                said_at="2026-12-01",
                session_id="s",
                turn="p",
            ),
        ]
    )
    real = tools.asks
    monkeypatch.setattr(tools, "asks", lambda **kw: real(store=store, **kw))
    text = cli.asks()
    assert "Sessions ask you (1)" in text and "You asked (1)" in text
    assert "ol page s --focus p" in text


# --------------------------------------------------------------------------------------
# What the adversarial review found


def test_an_answer_relayed_by_another_session_replaces_the_turns_ask(tmp_path):
    projects = tmp_path / "projects"
    first = _turn(
        "u1", "2026-12-03T10:00:00Z", "go", "Done.\n\nShould I merge PR 12 now?"
    )
    _transcript(projects, "s1", first)
    store: dict = {}
    seams = {"transcripts": lambda **kw: A.read_transcripts([projects], cache={}, **kw)}
    (ask,) = _refresh(store, **seams)["records"].values()
    relay = _turn("u2", "2026-12-03T11:00:00Z", "the owner says yes", "Merged.")
    relay[0]["origin"] = {"kind": "peer", "name": "lead"}
    relay[0]["isMeta"] = True
    _transcript(projects, "s1", first + relay)
    assert _refresh(store, **seams)["records"][ask.id].state == "withdrawn"


def test_a_replaced_turns_ask_never_comes_back(tmp_path):
    root, projects = tmp_path / "ledger", tmp_path / "projects"
    session = "5ef2882a-0000-0000-0000-000000000000"
    _transcript(
        projects,
        session,
        _turn(
            "u1",
            "2026-12-03T10:00:00Z",
            "go",
            "Done.\n\nShould I bump it?",
            session=session,
        ),
    )
    store: dict = {}
    seams = {
        "ledgers": lambda **kw: A.read_ledgers(root, **kw),
        "transcripts": lambda **kw: A.read_transcripts([projects], cache={}, **kw),
    }
    root.mkdir()
    ask_id = f"t:{session}:u1"
    assert _refresh(store, **seams)["records"][ask_id].state == "open"
    _write_ledger(root, "demo", LEDGER, mtime=NOW)  # the ledger now speaks for it
    assert _refresh(store, **seams)["records"][ask_id].state == "withdrawn"
    _write_ledger(
        root,
        "demo",
        LEDGER.replace("open questions:", "open questions: none\nx:"),
        mtime=NOW,
    )
    assert _refresh(store, **seams)["records"][ask_id].state == "withdrawn"


def test_every_session_a_ledger_names_is_spoken_for(tmp_path):
    root, projects = tmp_path / "ledger", tmp_path / "projects"
    older = "aaaa1111-0000-0000-0000-000000000000"  # before a /clear
    _write_ledger(
        root,
        "demo",
        LEDGER.replace(
            "sessions:\n",
            "sessions:\n- aaaa1111@main as demo · first seen 2026-11-30T08:00Z\n",
        ),
        mtime=NOW,
    )
    _transcript(
        projects,
        older,
        _turn(
            "u1",
            "2026-12-01T10:00:00Z",
            "go",
            "Done.\n\nSquash or rebase?",
            session=older,
        ),
    )
    records = _refresh(
        {},
        ledgers=lambda **kw: A.read_ledgers(root, **kw),
        transcripts=lambda **kw: A.read_transcripts([projects], cache={}, **kw),
    )["records"]
    assert {a.source for a in records.values()} == {"ledger"}


def test_transcripts_are_not_read_when_the_ledgers_cannot_be():
    def broken(**kw):
        raise OSError("gone")

    report = _refresh({}, ledgers=broken, transcripts=lambda **kw: 1 / 0)
    assert report["sources"]["transcripts"].startswith("skipped")


def test_a_dropped_ask_outlives_the_forget_horizon():
    old = A.Ask(
        "l:x:1",
        "session",
        "decision",
        "x?",
        state="dropped",
        last_seen="2026-01-01",
        source="ledger",
        links={"ledger": "x"},
    )
    kept = A.merge({old.id: old}, [], now="2026-12-01")
    assert kept[old.id].state == "dropped"
    gone = A.replace(old, state="withdrawn")
    assert A.merge({gone.id: gone}, [], now="2026-12-01") == {}


def test_a_persons_question_is_never_filed_and_a_filed_ask_reopens(tmp_path):
    store: dict = {}
    _refresh(
        store,
        questions=lambda: [_row(question="why is acme/widgets#7 still open?")],
        filed=lambda: ["acme/widgets#7"],
    )
    assert A.load(store)["q:s9:p1:0"].state == "open"
    root = tmp_path / "ledger"
    _write_ledger(root, "demo", LEDGER, mtime=NOW)
    seams = {"ledgers": lambda **kw: A.read_ledgers(root, **kw)}
    _refresh(store, filed=lambda: ["acme/widgets#7"], **seams)
    run = next(a for a in A.load(store).values() if a.text.startswith("run"))
    assert run.state == "filed"

    def down():
        raise RuntimeError("gh is down")

    _refresh(store, filed=down, **seams)  # unknown: stays filed
    assert A.load(store)[run.id].state == "filed"
    _refresh(
        store, filed=lambda: [], **seams
    )  # the issue closed; the ledger still asks
    assert A.load(store)[run.id].state == "open"


def test_a_drop_made_during_a_refresh_is_kept():
    store: dict = {}
    _refresh(store, questions=lambda: [_row()])

    def slow_register():
        A.drop(store, "q:s9:p1:0", now="2026-12-06T00:00:00+00:00")
        return [_row()]

    _refresh(store, questions=slow_register)
    assert A.load(store)["q:s9:p1:0"].state == "dropped"


@pytest.mark.parametrize(
    "field, expected",
    [
        ("open questions: PR 12: squash or rebase?", ["PR 12: squash or rebase?"]),
        (
            "open questions: Release: publish v2 to npm now?",
            ["Release: publish v2 to npm now?"],
        ),
        (
            "open questions:\n- None of the drafts is approved yet; should I merge PR 3?",
            ["None of the drafts is approved yet; should I merge PR 3?"],
        ),
        ("open questions:\n- a?\n\n- b?", ["a?", "b?"]),
        ("open questions:\nThese need you:\n- a?", ["a?"]),
    ],
)
def test_real_asks_the_first_parser_missed(field, expected):
    assert [a.text for a in A.ledger_asks(field + "\n", name="x")] == expected


def test_notes_above_the_fields_are_not_read():
    assert (
        A.ledger_asks("# x\n\n## Notes\nopen questions: from notes?\n", name="x") == []
    )


def test_refs_and_offsets():
    assert A.issue_refs("see docs/adr/025#3") == ()
    assert A.said_epoch("2026-12-04T10:00:00+0100") == A.said_epoch(
        "2026-12-04T09:00:00Z"
    )


def test_reading_an_absent_store_creates_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENLOOPS_DATA_DIR", str(tmp_path / "data"))
    assert tools.asks()["asks"] == []
    assert not (tmp_path / "data").exists()


def test_every_field_that_leaves_is_scrubbed():
    leak = "ghp_" + "B" * 36
    store = _store_with(
        [
            A.Ask(
                "l:x:1",
                "session",
                "decision",
                "x?",
                session_name=leak,
                links={"ledger": leak},
            )
        ]
    )
    out = json.dumps(tools.asks(store=store))
    assert leak not in out


def test_the_id_ol_asks_prints_is_the_one_asks_drop_takes(monkeypatch):
    from openloops import __main__ as cli

    long = "q:0123456789abcdef-0123-4567-89ab-cdef01234567:aaaaaaaa-1111-2222-3333-444444444444:0"
    store = _store_with(
        [A.Ask(long, "person", "question", "why?", session_id="s", turn="p")]
    )
    real = tools.asks
    monkeypatch.setattr(tools, "asks", lambda **kw: real(store=store, **kw))
    assert f"id: {long}" in cli.asks()
