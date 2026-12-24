"""#344: loops kept somewhere else, what the person waits on other people for. Two sources
on fixtures (a file, a command), off until the settings name one.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone

import pytest

from openloops import __main__ as cli
from openloops import needs_me as N
from openloops import outside as O
from openloops import remind as R
from openloops import tools

NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
ROWS = [
    {
        "id": "ADA-12",
        "title": "Which export has the trip dates?",
        "state": "open",
        "waiting_on": "ada-lovelace",
        "since": "2026-12-01T09:00:00+00:00",
        "due": "2026-12-15",
        "url": "https://github.com/example/asks/issues/12",
        "source": {"kind": "ask", "ref": "github:example/asks#12"},
    },
    {
        "id": "BOB-3",
        "title": "Is the column a duration?",
        "state": "open",
        "waiting_on": "bob",
        "since": "2026-12-19",
        "due": "2026-12-20",
    },
    {
        "id": "EVE-1",
        "title": "Send the sample",
        "state": "answered",
        "due": "2026-12-01",
    },
]


@pytest.fixture
def settings(tmp_path):
    """Write the settings file: ``settings(entry, ...)`` names these sources."""

    def write(*entries, text=None):
        path = tmp_path / "config" / "config.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(text or json.dumps({"loops": {"sources": list(entries)}}))
        return path

    return write


@pytest.fixture
def register(tmp_path):
    """The two fixture sources' settings entries, over the same rows."""
    path = tmp_path / "rows.json"
    path.write_text(json.dumps(ROWS))
    show = "import sys; print(open(sys.argv[1]).read())"
    return {
        "file": {"name": "form", "file": str(path)},
        "command": {
            "name": "my-asks",
            "command": [sys.executable, "-c", show, str(path)],
        },
    }


def _sources(rows=ROWS):
    return {"asks": lambda: rows}


def _ids(rows):
    return [r["id"] for r in rows]


def test_nothing_is_read_until_a_setting_names_a_source(monkeypatch):
    monkeypatch.setattr(O, "hear", lambda *a, **k: pytest.fail("started a command"))
    assert O.configured() == {} and not O.is_set()
    assert O.gather() == {"loops": [], "sources": [], "problems": []}
    assert "outside" not in N.default_sources()
    assert "people" not in tools.blocked(issues_source=[], blockers_source={})
    assert "problems" not in tools.review()


@pytest.mark.parametrize("kind", ["file", "command"])
def test_a_named_source_gives_its_loops(settings, register, kind):
    settings(register[kind])
    name = register[kind]["name"]
    found = O.gather(now=NOW)
    assert found["problems"] == [] and found["sources"] == [name]
    assert [loop.id for loop in found["loops"]] == [
        f"{name}:ADA-12",
        f"{name}:BOB-3",
        f"{name}:EVE-1",
    ]
    ada, bob, eve = found["loops"]
    assert ada.list == "waiting" and ada.waiting["on"] == "ada-lovelace"
    assert ada.links == ({"url": "https://github.com/example/asks/issues/12"},)
    ends = datetime(2026, 12, 20, 23, 59, 59).astimezone()  # when that day ends here
    assert datetime.fromisoformat(bob.due.replace("Z", "+00:00")) == ends
    assert eve.list == "next" and eve.waiting is None and eve.due is None


def test_what_is_owed_has_its_person_and_its_days():
    found = O.gather(_sources(), now=NOW)["loops"]
    ada, bob = O.waiting_rows(found, now=NOW)
    assert (ada["on"], ada["days"], ada["overdue"]) == ("ada-lovelace", 19, True)
    assert (bob["on"], bob["days"], bob["overdue"]) == ("bob", 1, False)
    undated = [{"id": "x", "title": "x"}]
    [row] = O.waiting_rows(O.gather(_sources(undated), now=NOW)["loops"], now=NOW)
    assert (row["on"], row["days"], row["overdue"]) == ("someone", None, False)


def test_blocked_lists_them_under_the_repositories():
    report = tools.blocked(
        issues_source=[], blockers_source={}, loops_sources=_sources()
    )
    assert _ids(report["people"]["rows"]) == ["asks:ADA-12", "asks:BOB-3"]
    said = cli._blocked_report(report)
    assert "waiting on people: 2" in said and "ada-lovelace" in said
    assert "(was due 2026-12-15)" in said
    failed = {**report, "listed": False, "error": "no gh"}
    assert "no gh" in cli._blocked_report(failed)
    assert "ada-lovelace" in cli._blocked_report(failed)


def test_a_due_date_in_the_year_1_stops_nothing(monkeypatch):
    rows = [{"id": "x", "title": "x", "due": "0001-01-01T00:00:00Z"}]
    found = _sources(rows)
    report = tools.blocked(issues_source=[], blockers_source={}, loops_sources=found)
    monkeypatch.setattr("openloops.loops.to_utc", lambda at: _Raises())
    assert "(was due 0001-01-01)" in cli._blocked_report(report)


class _Raises:
    def astimezone(self):
        raise OverflowError("date value out of range")


def test_the_review_has_them_by_the_method_s_rules():
    found = O.gather(_sources(), now=NOW)["loops"]
    packet = R.review(store={}, now=NOW, outside=found)
    rows = {s["name"]: _ids(s["rows"]) for s in packet["sections"] if s["rows"]}
    assert rows["waiting_to_chase"] == rows["overdue"] == ["asks:ADA-12"]
    said = [r["why"] for s in packet["sections"] for r in s["rows"]]
    assert "waiting on ada-lovelace for 19 days" in said


def test_needs_me_lists_what_was_answered_and_what_is_late():
    found = O.gather(_sources(), now=NOW)["loops"]
    rows = N.outside_rows(found, NOW)
    assert [r["ref"] for r in rows] == ["asks:ADA-12", "asks:EVE-1"]
    assert rows[0]["why"] == "waiting on ada-lovelace, was due 4 days ago"
    assert rows[1]["why"].startswith("answered")


def test_a_loop_is_gone_when_its_source_stops_returning_it(
    settings, register, tmp_path
):
    settings(register["file"])
    assert len(O.gather(now=NOW)["loops"]) == 3
    (tmp_path / "rows.json").write_text("[]")
    assert O.gather(now=NOW)["loops"] == []
    assert not (tmp_path / "data").exists()  # nothing was stored


def test_what_leaves_the_machine_has_only_the_sources_that_say_so(settings, register):
    settings(register["file"], {**register["command"], "publish": True})
    assert [*O.configured(published_only=True)] == ["my-asks"]
    data = N.default_sources(board_only=True)["outside"](NOW)
    assert {r["ref"].partition(":")[0] for r in data["rows"]} == {"my-asks"}
    settings(register["file"])
    assert "outside" not in N.default_sources(board_only=True)
    assert "outside" in N.default_sources()
    packet = N.review_packet(needs={}, now=NOW)
    assert "ADA-12" not in json.dumps(packet)
    packet = N.review_packet(needs={}, now=NOW, board_only=False)
    assert "ADA-12" in json.dumps(packet)


def _raises():
    raise OSError("away")


@pytest.mark.parametrize(
    "read, said",
    [
        (_raises, "a: away"),
        (O.command_source(["no-such-command"]), "a: no-such-command: not found"),
        (
            O.command_source([sys.executable, "-c", "raise SystemExit(3)"]),
            "exit 3",
        ),
        (O.command_source([sys.executable, "-c", "print('{}')"]), "not a list"),
        (O.command_source([sys.executable, "-c", "print('oops')"]), "Expecting value"),
        (O.file_source("/no/such/file.json"), "No such file"),
        (lambda: [5], "1 row could not be read (not a record)"),
        (lambda: [{"id": "x"}], "no title"),
        (lambda: [{"title": "x"}], "no id"),
        (lambda: [{"id": 1, "title": "x", "state": "done"}], "state is not one of"),
        (lambda: [{"id": 1, "title": "x", "since": "soon"}], "since is not a time"),
        (lambda: [{"id": 1, "title": "x", "due": "9999-12-30"}], "ok"),
        (lambda: [{"id": 1, "title": "x"}] * 2, "(an id that another row has)"),
        (lambda: [{"id": 1, "title": "x", "due": ["x"]}], "due is not a time"),
        (lambda: [{"id": n, "title": "x"} for n in range(501)], "the first 500"),
    ],
)
def test_a_source_or_a_row_that_fails_is_said_and_stops_nothing(read, said):
    found = O.gather({"a": read, "good": lambda: ROWS}, now=NOW)
    assert [loop for loop in found["loops"] if loop.id == "good:ADA-12"]
    assert said == "ok" or any(said in p for p in found["problems"]), found["problems"]
    N.outside_rows(found["loops"], NOW), O.waiting_rows(found["loops"], now=NOW)
    R.review(store={}, now=NOW, outside=found["loops"])


@pytest.mark.parametrize(
    "entry, said",
    [
        ("asks", "each source is a record"),
        ({"name": "a b", "file": "x"}, "one word"),
        ({"file": "x"}, "one word"),
        ({"name": "a"}, "a command or a file"),
        ({"name": "a", "file": "x", "command": "y"}, "a command or a file"),
        ({"name": "a", "file": 5}, "file is a path"),
        ({"name": "a", "command": "'open"}, "No closing quotation"),
        ({"name": "a", "command": [5]}, "a: command is one command"),
    ],
)
def test_a_setting_that_cannot_be_read_is_said_everywhere(settings, entry, said):
    path = settings(entry)
    with pytest.raises(ValueError, match="cannot read loops.sources"):
        O.configured()
    [problem] = O.gather(now=NOW)["problems"]
    assert said in problem and path.name in problem
    assert said in tools.review()["problems"][0]
    assert "could not read" in cli.review()
    report = tools.blocked(issues_source=[], blockers_source={})
    assert "could not read" in cli._blocked_report(report)
    needs = N.needs_me(sources={"outside": N.default_sources()["outside"]}, now=NOW)
    assert needs["listed"] is False and needs["sources"]["outside"]["error"]


def test_an_unpublished_source_is_not_named_on_the_board(settings, register):
    bad = {"name": "secret-client", "file": "x", "command": "y"}
    settings(bad, {**register["file"], "publish": True})
    assert [*O.configured(published_only=True)] == ["form"]
    assert "secret-client" in O.gather(now=NOW)["problems"][0]
    settings(bad)
    assert "outside" not in N.default_sources(board_only=True)
    settings(text="{not json")
    [problem] = O.gather(now=NOW, published_only=True)["problems"]
    assert problem == "the settings file cannot be read"


def test_no_row_stops_the_board_or_the_weekly_page(settings, tmp_path):
    from openloops import weekly_review as W

    rows = [{"id": "s", "title": "cut \ud83d here", "state": "answered"}, ROWS[0]]
    path = tmp_path / "rows.json"
    path.write_text(json.dumps(rows))
    settings({"name": "form", "file": str(path), "publish": True})
    needs = N.needs_me(sources={"o": N.default_sources(board_only=True)["outside"]})
    written = N.write_board(tmp_path / "board", needs).read_text(encoding="utf-8")
    assert "cut ⟨U+D83D⟩ here" in written and "ADA-12" in written
    W.render_html(N.review_packet(needs=needs, now=NOW)).encode("utf-8")


def test_a_review_asks_each_source_once(settings, tmp_path, monkeypatch):
    asked = []
    read = O.gather
    monkeypatch.setattr(O, "gather", lambda *a, **k: asked.append(1) or read(*a, **k))
    settings({"name": "form", "file": str(tmp_path / "none.json")})
    packet = tools.weekly_review(work_dir=str(tmp_path))
    assert packet["needs_me"]["sources"]["outside"]["error"] and len(asked) == 1


def test_all_the_sources_together_have_a_limit(monkeypatch):
    monkeypatch.setattr(O, "MAX_SECONDS", -1.0)
    found = O.gather(_sources(), now=NOW)
    assert found["loops"] == [] and "asks: not asked" in found["problems"][0]


def test_two_sources_of_one_name_are_refused(settings, register):
    settings(register["file"], {**register["command"], "name": "form"})
    with pytest.raises(ValueError, match="two sources are named 'form'"):
        O.configured()


def test_a_row_s_words_are_data_on_one_line():
    row = {
        "id": "x\n1",
        "title": "Send\x1b[31m it\nnow " + "a" * 400,
        "waiting_on": "eve\x07",
        "url": "javascript:alert(1)",
    }
    [loop] = O.gather(_sources([row]), now=NOW)["loops"]
    assert "\n" not in loop.title + loop.id and "\x1b" not in loop.title
    assert len(loop.title) < 320 and loop.links == ()
    assert "\x07" not in loop.waiting["on"]
    long = {**row, "url": "https://example.com/" + "a" * 400}
    assert O.gather(_sources([long]), now=NOW)["loops"][0].links == ()


def test_a_command_that_hangs_is_ended():
    slow = O.command_source(
        [sys.executable, "-c", "import time; time.sleep(60)"], timeout=0.5
    )
    began = datetime.now()
    found = O.gather({"slow": slow}, now=NOW)
    assert "no answer in 0.5 s" in found["problems"][0]
    assert datetime.now() - began < timedelta(seconds=20)
