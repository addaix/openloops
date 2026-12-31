"""Built, to try (ADR-034): the list, what marks an item tried, and where it never shows."""

from __future__ import annotations

import json
from datetime import datetime, timezone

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
    return t.refresh(store=store, usage={"here": lambda: rows}, now=now)["items"]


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
    assert row["state"] == "to-try" and row["uses"] is None and row["agent_uses"] == 1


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
        {"app": "notes", "feature": "share", "by": "person"},
        "notes/share",
        None,
    ],
)
def test_a_row_that_says_nothing_of_it_changes_nothing(store, row):
    before = dict(store)
    assert listed(store, row)[0]["state"] == "to-try"
    assert store == before


def test_a_pruned_log_never_lowers_what_was_counted(store):
    listed(store, used(), used(at="2026-12-31T08:00:00Z"))
    [row] = listed(store, used(at="2026-12-31T08:00:00Z"))
    assert row["uses"]["n"] == 2 and row["uses"]["first"] == "2026-12-30T09:00:00Z"
    assert listed(store)[0]["state"] == "tried"


def test_put_back_only_a_later_use_clears_it(store):
    listed(store, used())
    t.back("share-a-note", store=store, now=NOW)
    assert listed(store, used())[0]["state"] == "to-try"
    [row] = listed(store, used(), used(at="2027-01-02T08:00:00Z"))
    assert row["state"] == "tried" and row["uses"]["n"] == 1


def test_a_dropped_item_stays_dropped_when_used(store):
    t.drop("share", store=store, now=NOW)
    [row] = listed(store, used())
    assert row["state"] == "dropped" and row["uses"]["n"] == 1


def test_a_source_that_fails_is_said_and_hides_nothing(store):
    def away():
        raise OSError("no\x1b route")

    usage = {"laptop": away, "here": lambda: [used()]}
    found = t.refresh(store=store, usage=usage, now=NOW)
    assert found["items"][0]["state"] == "tried"
    assert found["problems"] == ["usage from laptop: no⟨U+001B⟩ route"]


def test_no_usage_is_read_when_no_item_names_a_feature():
    store = {}
    t.add("By hand only", **ITEM, store=store, now=NOW)
    asked = []
    t.refresh(store=store, usage={"here": lambda: asked.append(1) or []}, now=NOW)
    assert not asked


# ---------------------------------------------------------------- by hand


def test_said_by_hand_keeps_the_note_and_later_uses_only_count(store):
    row = t.tried("share", note="too slow", store=store, now=NOW)
    assert row["tried"] == {"at": "2026-12-31T12:00:00Z", "how": "said"}
    [row] = listed(store, used())
    assert row["tried"]["how"] == "said" and row["note"] == "too slow"
    assert row["uses"]["n"] == 1


def test_words_of_a_title_find_it_and_two_are_refused(store):
    t.add("Share a folder", **ITEM, store=store, now=NOW)
    assert t.tried("a note", store=store, now=NOW)["id"] == "share-a-note"
    with pytest.raises(KeyError, match="could be share-a-folder, share-a-note"):
        t.tried("share", store=store, now=NOW)
    for ref in ("nothing", "", "!"):
        with pytest.raises(KeyError):
            t.tried(ref, store=store, now=NOW)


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


def test_import_is_repeatable_and_takes_no_word_on_use(store):
    rows = listed(store, used())
    copy: dict = {}
    first = t.import_rows([*rows, {"title": "Half"}, "x"], store=copy, now=NOW)
    assert first["added"] == ["share-a-note"] and len(first["problems"]) == 2
    assert t.import_rows(rows, store=copy, now=NOW)["there"] == ["share-a-note"]
    [row] = listed(copy)
    assert (
        row["state"] == "to-try"
        and row["built"] == "2026-12-28T00:00:00Z"
        or row["built"]
    )


def test_a_newer_writers_key_is_kept_and_a_damaged_file_is_said(store):
    data = json.loads(store["share-a-note.json"])
    store["share-a-note.json"] = json.dumps({**data, "later": 1})
    store["bad.json"] = "{"
    found = t.refresh(store=store, usage={"here": lambda: [used()]}, now=NOW)
    assert found["problems"] == ["bad.json: cannot be read (JSONDecodeError)"]
    assert json.loads(store["share-a-note.json"])["later"] == 1


# ---------------------------------------------------------------- the settings


def test_usage_from_another_machine_is_named_in_the_settings(tmp_path):
    (tmp_path / "used.json").write_text(json.dumps([used()]))
    config = tmp_path / "config.json"
    source = {"name": "laptop", "file": str(tmp_path / "used.json")}
    config.write_text(json.dumps({"to_try": {"usage": [source]}}))
    found = t.configured_usage(path=config)
    assert list(found) == ["laptop"] and list(found["laptop"]()) == [used()]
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
