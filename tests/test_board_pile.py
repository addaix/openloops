"""The board's pile view (#268, slice 2): a read-only list of the open captures, each
with the paste-ready text Copy puts on the clipboard.

What it pins: the pile is on the board only when the refresh scope asks for it
(``pile``, off by default: without it no ``pile.json`` is written and nothing published
changes); each record carries the words without the hidden key, its source, and the copy
text, home paths scrubbed and an item that looks like it holds a credential left out;
turning the view off empties the published file rather than leaving the old captures; a
failed pile read keeps the last file; the page shows the tab only when ``pile.json`` has
items, and Copy is its only action (no event, no write).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from openloops import board, board_refresh, capture

ITEM = {"id": "a/b#1", "url": "https://github.com/a/b/issues/1", "repo": "a/b",
        "title": "Add a key", "src": "label:manual-task"}  # fmt: skip


def _sweep(**kw):
    return {"listed": True, "candidates": [ITEM], "error": None}


def _item(n, words, *, source="voice", created="2026-12-06T10:00:00Z"):
    marker = capture.capture_marker(capture.capture_key(words), source=source)
    return {"number": n, "title": words.splitlines()[0], "body": f"{words}\n\n{marker}",
            "labels": [{"name": "pile"}], "createdAt": created,
            "url": f"https://github.com/me/_pile/issues/{n}"}  # fmt: skip


def _pile(*raw):
    from openloops.pile import parse_item

    return lambda: {"repo": "me/_pile", "items": [parse_item(r).as_dict() for r in raw]}


def _refresh(tmp, **kw):
    return board_refresh.refresh_board(
        tmp, gather=_sweep, settings={"title": "Mine"}, edges=lambda *a, **k: None, **kw
    )


# --------------------------------------------------------------------- records


def test_a_record_has_the_words_its_source_and_the_copy_text():
    from openloops.pile import parse_item

    item = parse_item(_item(4, "call Bob\nabout zodal", source="notes")).as_dict()
    (rec,) = board.pile_records([item], repo="me/_pile")["items"]
    assert rec["number"] == 4 and rec["words"] == "call Bob\nabout zodal"
    assert rec["source"] == "notes" and rec["created"] == "2026-12-06T10:00:00Z"
    assert "openloops-capture" not in json.dumps(rec)
    assert (
        rec["copy"].startswith("call Bob\nabout zodal\n")
        and "me/_pile#4" in rec["copy"]
    )
    assert "url" not in rec


def test_home_paths_are_scrubbed_and_credentials_left_out():
    from pathlib import Path

    from openloops.pile import parse_item

    home = str(Path.home())
    items = [
        parse_item(_item(1, f"look at {home}/notes/x.md")).as_dict(),
        parse_item(_item(2, "token ghp_" + "A" * 36)).as_dict(),
    ]
    got = board.pile_records(items, repo="me/_pile")
    assert [r["number"] for r in got["items"]] == [1]
    assert home not in json.dumps(got) and got["held"] == 1


# --------------------------------------------------------------------- refresh


def test_without_the_scope_no_pile_file_is_written(tmp_path):
    def never():
        raise AssertionError("the pile is not read unless asked")

    _refresh(tmp_path, pile_items=never)
    assert not (tmp_path / "board" / "pile.json").exists()


def test_with_the_scope_the_pile_is_written_and_published(tmp_path):
    sent = []
    out = _refresh(
        tmp_path,
        pile=True,
        pile_items=_pile(_item(1, "a"), _item(2, "b")),
        publish=lambda d: sent.append(sorted(p.name for p in d.iterdir())),
    )
    data = json.loads((tmp_path / "board" / "pile.json").read_text())
    assert [r["number"] for r in data["items"]] == [1, 2] and out["pile"] == 2
    assert out["published"] and "pile.json" in sent[0]
    assert (
        board_refresh.load_state(tmp_path)["pile"] is True
    )  # remembered for the timer


def test_a_changed_pile_alone_republishes(tmp_path):
    sent = []
    pub = lambda d: sent.append(1)  # noqa: E731
    _refresh(tmp_path, pile=True, pile_items=_pile(_item(1, "a")), publish=pub)
    out = _refresh(
        tmp_path, pile_items=_pile(_item(1, "a"), _item(2, "b")), publish=pub
    )
    assert out["status"] == "unchanged" and out["published"] and len(sent) == 2
    out = _refresh(
        tmp_path, pile_items=_pile(_item(1, "a"), _item(2, "b")), publish=pub
    )
    assert not out["published"]  # same pile, same board: nothing sent


def test_turning_it_off_empties_the_file(tmp_path):
    _refresh(tmp_path, pile=True, pile_items=_pile(_item(1, "a")))
    _refresh(tmp_path, pile=False)
    assert json.loads((tmp_path / "board" / "pile.json").read_text())["items"] == []


def test_a_failed_pile_read_keeps_the_last_file(tmp_path):
    _refresh(tmp_path, pile=True, pile_items=_pile(_item(1, "a")))

    def broken():
        raise RuntimeError("HTTP 502")

    out = _refresh(tmp_path, pile_items=broken)
    assert "502" in out["pile"]
    data = json.loads((tmp_path / "board" / "pile.json").read_text())
    assert [r["number"] for r in data["items"]] == [1]


def test_the_scope_must_be_true_or_false(tmp_path):
    (tmp_path / "refresh.json").write_text(json.dumps({"pile": "yes"}))
    with pytest.raises(ValueError, match="pile"):
        board_refresh.load_state(tmp_path)


def test_the_board_server_hands_out_the_pile_file():
    import inspect

    from openloops import board_server

    default = inspect.signature(board_server.mk_app).parameters["files"].default
    assert "pile.json" in default


# ------------------------------------------------------------------------ page


def _page():
    return (board.board_dir() / "index.html").read_text(encoding="utf-8")


def test_the_tab_is_hidden_until_the_pile_has_items():
    page = _page()
    assert re.search(r'<a href="#pile" id="v-pile"[^>]*hidden', page)


def test_the_pile_view_only_copies():
    page = _page()
    block = page[
        page.index("/* ---------- pile view") : page.index(
            "/* ---------- end pile view"
        )
    ]
    assert "copy(" in block
    for write in ("newEvent", "db.", "outbox", "flush("):
        assert write not in block


def test_the_pile_rows_are_newest_first_with_age_and_source():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed: the behaviour check needs it")
    page = _page()
    block = page[
        page.index("/* ---------- pile view") : page.index(
            "/* ---------- end pile view"
        )
    ]
    stubs = "const el = () => null; const copy = () => null;\n"
    script = (
        stubs
        + block
        + """
const now = Date.parse("2026-12-07T10:00:00Z");
const rows = pileRows([
  {number: 1, words: "old\\nsecond line", source: "voice", created: "2026-12-01T10:00:00Z"},
  {number: 2, words: "new", source: null, created: "2026-12-07T07:00:00Z"},
], now);
console.log(JSON.stringify(rows.map(r => [r.number, r.first, r.more, r.meta])));
"""
    )
    out = subprocess.run(
        [node, "-e", script], capture_output=True, text=True, check=True
    )
    assert json.loads(out.stdout) == [
        [2, "new", False, "3 h"],
        [1, "old", True, "6 d · voice"],
    ]
