"""`ol board-enrich` (#388): fold classifier-brief records into the live board in one step."""

import json
import sys

import pytest

from openloops import board_refresh as _refresh
from openloops import tools

URL = "https://github.com/a/b/issues/{n}"


def _item(n, **extra):
    return {
        "id": f"a/b#{n}",
        "url": URL.format(n=n),
        "repo": "a/b",
        "title": f"T{n}",
        **extra,
    }


@pytest.fixture
def work(tmp_path):
    """A work folder whose live board holds #1 and #2 (heuristic records), both waiting."""
    gathered = [_item(1, src="label:manual-task"), _item(2, src="label:manual-task")]
    sweep = lambda **kw: {"listed": True, "candidates": gathered, "error": None}  # noqa: E731
    _refresh.refresh_board(tmp_path, gather=sweep, settings={"title": "Mine"})
    return tmp_path


def _live(work):
    return {t["id"]: t for t in json.loads((work / "board" / "tasks.json").read_text())}


def _brief(work, name, records):
    path = work / "batches" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(records))


def test_a_classifier_record_wins_over_the_heuristic_one(work):
    before = _live(work)["a/b#1"]
    _brief(work, "out_01.json", [_item(1, ask="Say yes to the deploy", tier="tap")])
    out = tools.board_enrich(
        work_dir=str(work), enriched=[str(work / "batches" / "out_*.json")]
    )
    after = _live(work)["a/b#1"]
    assert after["ask"] == "Say yes to the deploy" and after["tier"] == "tap"
    assert after["ask"] != before.get("ask")
    assert out["folded"] == ["a/b#1"] and out["tasks"] == 2


def test_the_folded_ids_leave_new_items_and_the_others_stay(work):
    assert {i["id"] for i in json.loads((work / "new-items.json").read_text())} == {
        "a/b#1",
        "a/b#2",
    }
    _brief(work, "out_01.json", [_item(1, ask="x", tier="tap")])
    out = tools.board_enrich(
        work_dir=str(work), enriched=[str(work / "batches" / "out_01.json")]
    )
    waiting = json.loads((work / "new-items.json").read_text())
    assert [i["id"] for i in waiting] == ["a/b#2"] and out["remaining"] == 1


def test_a_record_for_a_card_that_closed_meanwhile_is_not_brought_back(work):
    _brief(
        work,
        "out_01.json",
        [_item(1, ask="x", tier="tap"), _item(9, ask="y", tier="tap")],
    )
    out = tools.board_enrich(
        work_dir=str(work), enriched=[str(work / "batches" / "out_01.json")]
    )
    assert "a/b#9" not in _live(work)
    assert out["folded"] == ["a/b#1"] and out["skipped"] == ["a/b#9"]


def test_an_edited_kit_html_is_kept_and_unfolded_cards_are_untouched(work):
    kit = work / "board" / "kit.html"
    kit.write_text(kit.read_text() + "<!-- edited -->")
    untouched = _live(work)["a/b#2"]
    _brief(work, "out_01.json", [_item(1, ask="x", tier="tap")])
    tools.board_enrich(
        work_dir=str(work), enriched=[str(work / "batches" / "out_01.json")]
    )
    assert "<!-- edited -->" in kit.read_text()
    assert _live(work)["a/b#2"] == untouched


def test_it_publishes_like_a_refresh(work):
    published = []
    _brief(work, "out_01.json", [_item(1, ask="x", tier="tap")])
    out = _refresh.enrich_board(
        work,
        [str(work / "batches" / "out_01.json")],
        publish=lambda d: published.append(d),
    )
    assert out["published"] is True and published == [work / "board"]


def test_there_must_be_a_live_board(tmp_path):
    with pytest.raises(ValueError, match="no live board"):
        tools.board_enrich(work_dir=str(tmp_path), enriched=[])


def test_the_cli_says_what_it_folded(work, capsys):
    from openloops import __main__ as cli

    _brief(work, "out_01.json", [_item(1, ask="x", tier="tap"), _item(9, tier="tap")])
    out = cli.board_enrich(str(work), enriched=str(work / "batches" / "out_01.json"))
    assert "folded 1 classifier records" in out and "skipped 1" in out


def test_a_record_is_keyed_by_the_id_merge_records_derives(work):
    only_url = {"url": URL.format(n=2), "ask": "FROM-URL", "tier": "tap"}
    wrong_id = {
        **_item(1, ask="WRONG", tier="tap"),
        "url": URL.format(n=7),
    }  # id #7 by url
    _brief(work, "out_01.json", [only_url, wrong_id])
    out = tools.board_enrich(
        work_dir=str(work), enriched=[str(work / "batches" / "out_01.json")]
    )
    assert _live(work)["a/b#2"]["ask"] == "FROM-URL"
    assert out["folded"] == ["a/b#2"] and out["skipped"] == ["a/b#7"]
    assert [i["id"] for i in json.loads((work / "new-items.json").read_text())] == [
        "a/b#1"
    ]


def test_an_enrich_does_not_overwrite_the_timers_last_tick(work):
    state = json.loads((work / "refresh.json").read_text())
    _brief(work, "out_01.json", [_item(1, ask="x", tier="tap")])
    tools.board_enrich(
        work_dir=str(work), enriched=[str(work / "batches" / "out_01.json")]
    )
    after = json.loads((work / "refresh.json").read_text())
    assert (after["last_run"], after["last_status"]) == (
        state["last_run"],
        state["last_status"],
    )


@pytest.mark.skipif(sys.platform == "win32", reason="the lock is POSIX fcntl")
def test_enrich_and_refresh_take_the_same_lock(work):
    import fcntl

    with open(work / "board.lock", "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        with open(work / "board.lock", "w") as other:
            with pytest.raises(BlockingIOError):  # a second holder cannot get it
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
    assert _refresh.enrich_board.__wrapped__ and _refresh.refresh_board.__wrapped__


def test_the_documented_flag_form_parses(work, capsys):
    from openloops.__main__ import main

    _brief(work, "out_01.json", [_item(1, ask="x", tier="tap")])
    main(
        ["board-enrich", str(work), "--enriched", str(work / "batches" / "out_01.json")]
    )
    assert _live(work)["a/b#1"]["ask"] == "x"
    with pytest.raises(SystemExit):
        main(["board-enrich", str(work)])
