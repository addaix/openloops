"""Built, to try (ADR-034): the list, what marks an item tried, and where it never shows."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from openloops import to_try as t
from openloops import tools
from openloops.__main__ import main

NOW = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
ITEM = {
    "what": "A note opens for whoever has its link.",
    "how": "Open a note and tap Share",
    "off": "nothing to switch off",
}


def used(at="2026-12-30T09:00:00Z", by="person", app="notes", feature="share", **more):
    return {"at": at, "app": app, "feature": feature, "by": by, **more}


def listed(store, *rows, now=NOW):
    return t.refresh(store=store, usage={"here": lambda asked: rows}, now=now)["items"]


@pytest.fixture
def store():
    store = {}
    t.add("Share a note", **ITEM, features="notes/share", built="2026-12-28",
          store=store, now=NOW)  # fmt: skip
    return store


# ---------------------------------------------------------------- what clears an item


def test_the_persons_use_marks_it_tried_and_counts(store):
    [row] = listed(store, used(), used(at="2026-12-31T08:00:00Z", n=2))
    assert row["state"] == "tried"
    assert row["tried"] == {"at": "2026-12-30T09:00:00Z", "how": "used"}
    assert row["uses"] == {"n": 3, "first": "2026-12-30T09:00:00Z",
                           "last": "2026-12-31T08:00:00Z"}  # fmt: skip


@pytest.mark.parametrize("by", ["agent", "program", "unknown", None, "Person"])
def test_nobody_elses_use_does(store, by):
    [row] = listed(store, used(by=by))
    assert row["state"] == "to-try" and row["uses"] is None and row["other_uses"] == 1


@pytest.mark.parametrize(
    "row",
    [
        used(at="2026-12-27T23:00:00Z"),  # before it was built
        used(feature="shared"),
        used(app="other"),
        used(at="yesterday"),
        used(n="many"),
        used(n=0),
        used(n=-3),
        used(n="9" * 4000),
        used(at="2026-12-28T17:00:00-08:00"),  # the day it was built, perhaps before
        used(at="2999-01-01T00:00:00Z"),
        {"app": "notes", "feature": "share", "by": "person"},
        "notes/share",
        None,
    ],
)
def test_a_row_that_says_nothing_of_it_changes_nothing(store, row):
    before = dict(store)
    assert listed(store, row)[0]["state"] == "to-try"
    assert store == before


@pytest.mark.parametrize("at", ["2026-12-30", "2026-12-30T09:00:00"])
def test_a_time_with_hours_of_doubt_is_nobodys_use(store, at):
    [row] = listed(store, used(at=at))
    assert row["state"] == "to-try" and row["other_uses"] == 1


def test_an_item_built_today_counts_from_now_on():
    store = {}
    late = NOW.replace(microsecond=900_000)
    t.add(
        "X", **ITEM, features="notes/share", built="2026-12-31", store=store, now=late
    )
    assert json.loads(store["x.json"])["count_from"] == "2026-12-31T12:00:01Z"
    [row] = listed(
        store, used(at="2026-12-31T00:05:00Z"), used(at="2026-12-31T12:00:00Z")
    )
    assert row["state"] == "to-try" and row["built"] == "2026-12-31"


@pytest.mark.parametrize(
    "built", ["20261228", "2026-W53-1", "2026-12-28T00:00", "soon"]
)
def test_a_day_or_a_time_with_its_offset_is_when_it_was_built(built):
    with pytest.raises(ValueError):
        t.add("X", **ITEM, built=built, store={}, now=NOW)


def test_a_source_is_told_what_is_asked(store):
    asked = []
    t.refresh(store=store, usage={"here": lambda a: asked.append(a) or []}, now=NOW)
    assert asked == [{"since": "2026-12-29T12:00:00Z", "features": ["notes/share"]}]


def test_sources_that_hang_do_not_add_up(store, monkeypatch):
    clock = iter([0, 0, 61])
    monkeypatch.setattr(t.time, "monotonic", lambda: next(clock))
    usage = {n: lambda asked: [] for n in ("one", "two")}
    [said] = t.refresh(store=store, usage=usage, now=NOW)["problems"]
    assert said.startswith("usage from two: not asked")


def test_a_pruned_log_never_lowers_what_was_counted(store):
    listed(store, used(), used(at="2026-12-31T08:00:00Z"))
    [row] = listed(store, used(at="2026-12-31T08:00:00Z"))
    assert row["uses"]["n"] == 2 and row["uses"]["first"] == "2026-12-30T09:00:00Z"
    assert listed(store)[0]["state"] == "tried"


def test_put_back_only_a_later_use_clears_it(store):
    listed(store, used())
    t.back("share-a-note", store=store, now=NOW)
    assert listed(store, used())[0]["state"] == "to-try"
    later = used(at="2026-12-31T15:00:00Z")
    [row] = listed(store, used(), later, now=NOW.replace(hour=16))
    assert row["state"] == "tried" and row["uses"]["n"] == 1


def test_a_dropped_item_stays_dropped_when_used(store):
    t.drop("share", store=store, now=NOW)
    [row] = listed(store, used())
    assert row["state"] == "dropped" and row["uses"]["n"] == 1


def test_a_source_that_fails_is_said_and_hides_nothing(store):
    def away(asked):
        raise OSError("no\x1b route")

    usage = {"laptop": away, "here": lambda asked: [used()]}
    found = t.refresh(store=store, usage=usage, now=NOW)
    assert found["items"][0]["state"] == "tried"
    assert found["problems"] == ["usage from laptop: no⟨U+001B⟩ route"]


def test_no_usage_is_read_when_no_item_names_a_feature():
    store = {}
    t.add("By hand only", **ITEM, store=store, now=NOW)
    asked = []
    t.refresh(store=store, usage={"here": lambda _: asked.append(1) or []}, now=NOW)
    assert not asked


# ---------------------------------------------------------------- by hand


def test_said_by_hand_keeps_the_note_and_later_uses_only_count(store):
    row = t.tried("share", note="too slow", store=store, now=NOW)
    assert row["tried"] == {"at": "2026-12-31T12:00:00Z", "how": "said", "by": "owner"}
    [row] = listed(store, used())
    assert row["tried"]["how"] == "said" and row["note"] == "too slow"
    assert row["uses"]["n"] == 1


def test_words_of_a_title_find_it_and_two_are_refused(store):
    t.add("Share a folder", **ITEM, store=store, now=NOW)
    t.add("Itemised bills", **ITEM, store=store, now=NOW)
    with pytest.raises(KeyError, match="could be share-a-folder, share-a-note"):
        t.tried("share", store=store, now=NOW)
    for ref in ("nothing", "", "!", "no", "hare", "\u65e5\u672c\u8a9e", "../x"):
        with pytest.raises(KeyError):
            t.tried(ref, store=store, now=NOW)
    assert t.tried("note share", store=store, now=NOW)["id"] == "share-a-note"
    assert t.tried("bill", store=store, now=NOW)["id"] == "itemised-bills"
    # what is tried or gone is not in the way of what waits, and the reverse to put back
    assert t.drop("share", store=store, now=NOW)["id"] == "share-a-folder"
    t.back("folder", store=store, now=NOW)
    assert t.back("share", store=store, now=NOW)["id"] == "share-a-note"


def test_titles_in_another_alphabet_are_items_of_their_own():
    store = {}
    for title in ("\u5171\u6709", "\u524a\u9664"):
        t.add(title, **ITEM, store=store, now=NOW)
    assert len(store) == 2
    assert t.tried("\u524a\u9664", store=store, now=NOW)["title"] == "\u524a\u9664"


def test_who_passed_the_words_on_is_said_and_no_note_is_lost(store):
    t.tried("share", note="works", by="voice", store=store, now=NOW)
    row = t.tried("share", note="but slow", store=store, now=NOW)
    assert row["tried"]["by"] == "voice"
    assert (row["note"], row["note_by"]) == ("but slow", "owner")
    log = json.loads(store["share-a-note.json"])["log"]
    assert [e.get("note") for e in log] == [None, "works", "but slow"]


# ---------------------------------------------------------------- adding


def test_the_same_item_twice_is_one_and_another_is_refused(store):
    same = {**ITEM, "features": ["notes/share"], "store": store, "now": NOW}
    assert t.add("Share a note", **same)["made"] is False
    with pytest.raises(ValueError, match="replace"):
        t.add("Share a note", **{**same, "what": "Something else."})
    listed(store, used())
    row = t.add("Share a note", **{**same, "what": "Something else."}, replace_it=True)
    assert row["what"] == "Something else." and row["state"] == "tried"
    assert len(store) == 1
    row = t.add("Share a note", **same, built="2026-12-31", replace_it=True)
    assert row["state"] == "to-try" and row["uses"] is None  # built anew


@pytest.mark.parametrize("field", ["what", "how", "off"])
def test_a_credential_is_refused(field):
    key = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    with pytest.raises(ValueError, match="password or a key"):
        t.add(
            "X", **{**ITEM, field: f"curl -H 'Authorization: Bearer {key}'"}, store={}
        )


@pytest.mark.parametrize("missing", ["what", "how", "off"])
def test_an_item_nobody_could_try_is_refused(missing):
    with pytest.raises(ValueError, match=missing):
        t.add("X", **{**ITEM, missing: " "}, store={}, now=NOW)


@pytest.mark.parametrize(
    "name", ["share", "Notes/share", "notes/", "notes/a b", "/srv/me/x", "a/b/c"]
)
def test_a_feature_has_a_fixed_shape(name):
    with pytest.raises(ValueError, match="app/feature|not a feature"):
        t.add("X", **ITEM, features=[name], store={}, now=NOW)


def test_an_import_is_repeatable_and_keeps_what_is_known(store):
    t.add("Edit a note", **ITEM, features="notes/edit", store=store, now=NOW)
    t.tried("edit", note="good", store=store, now=NOW)
    rows = listed(store, used())
    copy: dict = {}
    bad = [{"title": "Half"}, "x", {**rows[0], "title": "Y", "uses": {"n": "3"}},
           {**ITEM, "title": "Z", "built": "9999-12-31T23:59:59-10:00"}]  # fmt: skip
    first = t.import_rows([*bad, *rows], store=copy, now=NOW)
    assert sorted(first["added"]) == ["edit-a-note", "share-a-note"]
    assert [p[:5] for p in first["problems"]] == ["row 1", "row 2", "row 3", "row 4"]
    assert t.import_rows(rows, store=copy, now=NOW)["there"] == [r["id"] for r in rows]
    assert listed(copy) == rows


def test_what_was_put_back_stays_so_on_another_machine(store):
    listed(store, used())
    t.back("share", store=store, now=NOW)
    copy: dict = {}
    t.import_rows(listed(store), store=copy, now=NOW)
    assert listed(copy, used())[0]["state"] == "to-try"


def test_a_newer_writers_key_is_kept_and_a_damaged_file_is_said(store):
    data = json.loads(store["share-a-note.json"])
    store["share-a-note.json"] = json.dumps({**data, "later": 1})
    store["bad.json"] = "{"
    found = t.refresh(store=store, usage={"here": lambda asked: [used()]}, now=NOW)
    assert found["problems"] == ["bad.json: cannot be read (JSONDecodeError)"]
    assert json.loads(store["share-a-note.json"])["later"] == 1


@pytest.mark.parametrize(
    "wrong",
    [
        {"count_from": "soon"}, {"built": 5}, {"built": {}}, {"id": 7}, {"id": "other"},
        {"uses": "x"}, {"uses": {"n": "3"}}, {"uses": {}}, {"other_uses": "2"},
        {"log": ["x"]}, {"features": [["a"]]}, {"tried": "yes"}, {"tried": {}},
        {"state": "snoozed"}, {"what": None}, {"note": 3},
    ],
)  # fmt: skip
def test_a_record_that_is_no_item_hides_no_other_and_is_never_written_over(
    store, wrong
):
    t.add("Edit a note", **ITEM, store=store, now=NOW)
    data = json.loads(store["share-a-note.json"])
    store["share-a-note.json"] = kept = json.dumps({**data, **wrong})
    found = t.refresh(store=store, usage={"here": lambda asked: [used()]}, now=NOW)
    assert [r["id"] for r in found["items"]] == ["edit-a-note"]
    assert len(found["problems"]) == 1
    with pytest.raises(ValueError, match="cannot be read"):
        t.add("Share a note", **ITEM, store=store, now=NOW)
    assert store["share-a-note.json"] == kept


# ---------------------------------------------------------------- the settings


def test_usage_from_another_machine_is_named_in_the_settings(tmp_path):
    (tmp_path / "used.json").write_text(json.dumps([used()]))
    config = tmp_path / "config.json"
    source = {"name": "laptop", "file": str(tmp_path / "used.json")}
    config.write_text(json.dumps({"to_try": {"usage": [source]}}))
    found = t.configured_usage(path=config)
    assert list(found) == ["laptop"] and list(found["laptop"]({})) == [used()]
    config.write_text(json.dumps({"to_try": {"usage": "x"}}))
    with pytest.raises(ValueError, match="to_try.usage"):
        t.configured_usage(path=config)


# ---------------------------------------------------------------- the command


def test_the_command_from_adding_to_browsing(isolated_dirs, capsys):
    main(["to-try"])
    assert "Nothing to try" in capsys.readouterr().out
    main(["to-try-add", "Share a note", "--what", ITEM["what"], "--how", ITEM["how"],
          "--off", ITEM["off"], "--feature", "notes/share notes/share_link"])  # fmt: skip
    main(["to-try"])
    out = capsys.readouterr().out
    assert "1 to try" in out and ITEM["how"] in out and ITEM["off"] in out
    main(["to-try", "--json-out"])
    [row] = json.loads(capsys.readouterr().out)
    assert row["features"] == ["notes/share", "notes/share_link"]
    main(["tried", "note", "--note", "good"])
    main(["to-try", "a", "note"])
    assert "you said: good" in capsys.readouterr().out
    main(["to-try-back", "note"])
    main(["to-try-drop", "note"])
    main(["to-try", "--brief"])
    assert "Nothing to try" in capsys.readouterr().out


def test_a_command_gets_what_is_asked_on_its_input(tmp_path):
    say = "import json, sys; print(json.dumps([json.load(sys.stdin)]))"
    source = {"name": "here", "command": [sys.executable, "-c", say]}
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"to_try": {"usage": [source]}}))
    asked = {"since": "2026-12-29T00:00:00Z", "features": ["notes/share"]}
    assert t.configured_usage(path=config)["here"](asked) == [asked]


def test_what_leaves_is_clean(isolated_dirs, capsys):
    from openloops.store import data_dir

    home = str(Path.home())
    tools.to_try_add("Share a note", **{**ITEM, "how": f"open {home}/notes"})
    assert home not in json.dumps(tools.to_try())
    assert home not in json.dumps(tools.to_try_tried("share"))
    assert home not in json.dumps(tools.to_try_back("share"))
    path = data_dir() / "to-try" / "share-a-note.json"
    path.write_text(path.read_text().replace("Share a note", "Share \\u001b[2J"))
    main(["to-try"])
    out = capsys.readouterr().out
    assert "Share" in out and "\x1b" not in out


def test_what_a_source_says_of_its_failure_is_clean_too(store):
    def away(asked):
        raise OSError(f"no such file: {Path.home()}/logs/none.json")

    [said] = tools.to_try(store=store, usage={"here": away})["problems"]
    assert str(Path.home()) not in said and "logs/none.json" in said


def test_one_feature_option_only(isolated_dirs, capsys):
    with pytest.raises(SystemExit) as left:
        main(["to-try-add", "X", "--feature", "a/b", "--feature=c/d"])
    assert left.value.code == 2 and "one --feature" in capsys.readouterr().err


def test_it_is_in_none_of_the_lists_of_what_is_owed(isolated_dirs):
    tools.to_try_add("Share a note", **ITEM)
    assert tools.loops(state="all")["loops"] == []
    assert not any(s["rows"] for s in tools.review()["sections"])
    from openloops import needs_me

    here = ("loops", "tasks", "pile", "asks")  # the others ask commands and GitHub
    sources = {k: v for k, v in needs_me.default_sources().items() if k in here}
    assert len(sources) >= 3
    assert "Share a note" not in json.dumps(
        needs_me.needs_me(sources=sources), default=str
    )
    assert "Share a note" not in json.dumps(tools.engage(), default=str)


def test_reading_an_absent_list_makes_no_folder(isolated_dirs):
    from openloops.store import data_dir

    assert tools.to_try()["items"] == []
    assert not (data_dir() / "to-try").exists()


@pytest.mark.parametrize("change", [t.tried, t.drop, t.back])
def test_a_caller_that_must_not_guess_names_an_id_only(change):
    """`shared` says one waiting item when the other one is tried: not the one meant."""
    items = {}
    t.add("Shared playlists", **ITEM, store=items, now=NOW)
    t.add("Shared scores", **ITEM, store=items, now=NOW)
    t.tried("shared-playlists", store=items, now=NOW)
    before = dict(items)
    for words in ("shared", "scores", "Shared scores"):
        with pytest.raises(KeyError, match="has the id"):
            change(words, by_id=True, store=items, now=NOW)
    assert items == before
    assert (
        change("shared-scores", by_id=True, store=items, now=NOW)["id"]
        == "shared-scores"
    )


def test_the_command_line_can_ask_for_ids_only(store):
    tools.to_try_add("Shared scores", **ITEM)
    with pytest.raises(KeyError):
        tools.to_try_tried("scores", by_id=True)
    assert tools.to_try_tried("shared-scores", by_id=True)["state"] == "tried"
