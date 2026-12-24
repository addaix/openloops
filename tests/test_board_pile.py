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
import os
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


def test_the_pile_view_writes_only_through_one_event_per_tap():
    """Slice 3 (ADR-023): the view writes, but only through ``newEvent`` inside
    ``pileWrite``/``pileWriteMany`` (one immutable outbox event per item, a batch
    being one per selected item, #300); it never reaches the store another way."""
    page = _page()
    block = page[
        page.index("/* ---------- pile view") : page.index(
            "/* ---------- end pile view"
        )
    ]
    assert "copy(" in block
    assert block.count("newEvent(") == 1
    write_fn = block[
        block.index("function pileWrite") : block.index("function pileBox")
    ]
    assert "newEvent(" in write_fn and "canWrite()" in write_fn
    for write in ("db.", "outbox/", "flush(", "put("):
        assert write not in block
    for action in ("pile_capture", "pile_edit", "pile_drop", "pile_delete", '"undo"'):
        assert action in block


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
console.log(JSON.stringify(rows.map(r => [r.number, r.first, r.rest, r.meta])));
"""
    )
    out = subprocess.run(
        [node, "-e", script], capture_output=True, text=True, check=True
    )
    assert json.loads(out.stdout) == [
        [2, "new", "", ["captured 3 h ago"]],
        [1, "old", "second line", ["captured 6 d ago", "voice"]],
    ]


# ------------------------------------------------------------- review findings


def test_an_artifact_board_is_told_to_republish_when_the_pile_changes(tmp_path):
    out = _refresh(tmp_path, pile=True, pile_items=_pile(_item(1, "a")))
    assert out["needs_republish"]
    out = _refresh(tmp_path, pile_items=_pile(_item(1, "a")))
    assert out["status"] == "unchanged" and not out["needs_republish"]
    out = _refresh(tmp_path, pile=False)
    assert out["needs_republish"]  # the emptied file must reach the Artifact too


def test_turning_it_off_publishes_the_empty_file(tmp_path):
    sent = []

    def pub(d):
        sent.append(json.loads((d / "pile.json").read_text())["items"])

    _refresh(tmp_path, pile=True, pile_items=_pile(_item(1, "a")), publish=pub)
    _refresh(tmp_path, pile=False, publish=pub)
    assert [len(x) for x in sent] == [1, 0]


def test_a_pile_file_deleted_by_hand_is_published_empty(tmp_path):
    _refresh(tmp_path, pile=True, pile_items=_pile(_item(1, "a")))
    _refresh(tmp_path, pile=False)
    (tmp_path / "board" / "pile.json").unlink()
    _refresh(tmp_path)
    assert json.loads((tmp_path / "board" / "pile.json").read_text())["items"] == []


def test_one_bad_item_is_held_not_the_whole_pile():
    from openloops.pile import parse_item

    good = parse_item(_item(1, "a")).as_dict()
    got = board.pile_records([good, {"title": "no number"}], repo="me/_pile")
    assert [r["number"] for r in got["items"]] == [1] and got["held"] == 1


def test_a_credential_in_the_title_alone_is_held():
    got = board.pile_records(
        [{"number": 5, "title": "ghp_" + "A" * 36, "said": "", "created": None}],
        repo="me/_pile",
    )
    assert got["items"] == [] and got["held"] == 1


def test_the_hint_is_scrubbed():
    from pathlib import Path

    home = str(Path.home())
    got = board.pile_records(
        [{"number": 5, "title": "t", "said": "w", "hint": f"{home}/x"}], repo="me/_pile"
    )
    assert home not in json.dumps(got)


def test_a_failed_pile_write_still_publishes_the_board(tmp_path, monkeypatch):
    sent = []

    def broken(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(board, "write_pile", broken)
    out = _refresh(
        tmp_path,
        pile=True,
        pile_items=_pile(_item(1, "a")),
        publish=lambda d: sent.append(1),
    )
    assert out["pile"].startswith("error") and sent == [1]


def test_the_pile_file_has_the_boards_mode(tmp_path):
    import os
    import stat

    if os.name == "nt":
        pytest.skip("POSIX file modes")
    board.write_pile(tmp_path, {"items": []})
    assert stat.S_IMODE(os.stat(tmp_path / "pile.json").st_mode) == 0o644


def test_a_remote_publish_sends_the_pile_before_tasks(monkeypatch, tmp_path):
    ran = []
    monkeypatch.setattr(
        board_refresh.subprocess, "run", lambda args, **kw: ran.append(args)
    )
    for name in (*board.BOARD_FILES, board.PILE_FILE):
        (tmp_path / name).write_text("{}")
    board_refresh.dir_publisher("me@host:/srv/board/")(tmp_path)
    assert any(str(a).replace("\\", "/").endswith("/pile.json") for a in ran[1])
    moves = ran[2][-1]
    assert moves.index("/pile.json /srv/board/pile.json") < moves.index(
        "/tasks.json /srv/board/tasks.json"
    )


def test_the_cli_says_when_the_pile_failed_and_exits_1(monkeypatch, capsys):
    from openloops import __main__ as cli
    from openloops import tools

    row = {"status": "unchanged", "reason": "r", "rebuilt": False, "withheld": 0,
           "published": True, "needs_republish": False, "saturated": [],
           "pile": "error: HTTP 502 (the last pile.json is kept)", "pile_held": 0}  # fmt: skip
    monkeypatch.setattr(tools, "board_refresh", lambda **kw: row)
    with pytest.raises(SystemExit) as exit_:
        cli.board_refresh("w")
    assert exit_.value.code == 1 and "502" in capsys.readouterr().err
    with pytest.raises(SystemExit, match="on or off"):
        cli.board_refresh("w", pile="yes")


def test_the_page_hides_the_tab_without_items_and_drops_bad_rows():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed: the behaviour check needs it")
    page = _page()
    block = page[
        page.index("/* ---------- pile view") : page.index(
            "/* ---------- end pile view"
        )
    ]
    script = (
        "const el = () => null; const copy = () => null;\n"
        + block
        + """
const d = pileData({items: [null, 3, [], {number: 1, words: "a", created: "nonsense"}], held: 0});
console.log(JSON.stringify({
  n: d.items.length, meta: pileRows(d.items)[0].meta,
  hidden: [pileTabHidden([], 0), pileTabHidden([], 2), pileTabHidden(d.items, 0)],
  bad: pileData("x").items.length,
}));
"""
    )
    out = json.loads(
        subprocess.run(
            [node, "-e", script], capture_output=True, text=True, check=True
        ).stdout
    )
    assert out == {"n": 1, "meta": [], "hidden": [True, False, False], "bad": 0}


def _run_view(script):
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
    out = subprocess.run(
        [node, "-e", stubs + block + script], capture_output=True, text=True, check=True
    )
    return json.loads(out.stdout)


def test_a_capture_shows_at_once_then_its_number_then_leaves_for_the_row():
    got = _run_view("""
const now = Date.parse("2026-12-08T10:00:00Z");
const ev = (id, extra) => ({id, task_id: "pile:new", action: "pile_capture", createdAt: "2026-12-08T09:59:00Z", ...extra});
const st = (evs, receipts, items = []) => pileRows(items, now, evs, receipts).captures.map(c => c.status);
console.log(JSON.stringify([
  st([ev("1", {text: "a\\nb", _local: true})], {}),
  st([ev("1", {text: "a"})], {}),
  st([ev("1", {text: "a"})], {"1": {status: "processing"}}),
  st([ev("1", {text: "a"})], {"1": {status: "posted", at: "2026-12-08T09:59:30Z", result: {number: 12}}}),
  st([ev("1", {text: "a"})], {"1": {status: "posted", at: "2026-12-08T09:59:30Z", result: {number: 12}}}, [{number: 12, words: "a"}]),
  st([ev("1", {text: "a"})], {"1": {status: "failed", result: {error: "no words", transient: false}}}),
]));
""")
    assert got == [
        ["on this phone"],
        ["waiting for the Mac"],
        ["the Mac is on it"],
        ["#12"],
        [],
        ["failed: no words"],
    ]


def test_an_edit_shows_its_words_and_a_delete_moves_the_row_under_removed():
    got = _run_view("""
const now = Date.parse("2026-12-08T10:00:00Z");
const items = [{number: 4, words: "old words", created: "2026-12-07T10:00:00Z"}, {number: 5, words: "five", created: "2026-12-06T10:00:00Z"}];
const evs = [
  {id: "1", task_id: "pile:4", action: "pile_edit", text: "new words", createdAt: "2026-12-08T09:00:00Z"},
  {id: "2", task_id: "pile:5", action: "pile_delete", words: "five", createdAt: "2026-12-08T09:00:00Z"},
];
const rows = pileRows(items, now, evs, {});
const undone = pileRows(items, now, [...evs, {id: "3", task_id: "pile:5", action: "undo", undoes: "2"}], {});
const gone = pileRows([items[0]], now, evs, {"2": {status: "posted", result: {number: 5, closed: true}}});
console.log(JSON.stringify({
  rows: rows.map(r => [r.number, r.first, r.meta]),
  removed: rows.removed.map(x => [x.number, x.action, x.ev.id]),
  undone: undone.map(r => r.number), undoneRemoved: undone.removed.length,
  gone: gone.removed.map(x => [x.number, x.first]),
}));
""")
    assert got == {
        "rows": [[4, "new words", ["captured 1 d ago", "edit waiting for the Mac"]]],
        "removed": [[5, "pile_delete", "2"]],
        "undone": [4, 5],
        "undoneRemoved": 0,
        "gone": [[5, "five"]],
    }


def test_a_failed_delete_leaves_the_row_and_an_applied_edit_is_dropped_when_caught_up():
    got = _run_view("""
const now = Date.parse("2026-12-08T10:00:00Z");
const items = [{number: 4, words: "new  words", created: "2026-12-07T10:00:00Z"}];
const evs = [
  {id: "1", task_id: "pile:4", action: "pile_edit", text: "new words", createdAt: "2026-12-08T09:00:00Z"},
  {id: "2", task_id: "pile:4", action: "pile_delete", createdAt: "2026-12-08T09:00:00Z"},
];
const rows = pileRows(items, now, evs, {"1": {status: "posted", at: "2026-12-08T09:01:00Z", result: {number: 4}},
                                         "2": {status: "failed", result: {error: "x", transient: false}}});
console.log(JSON.stringify(rows.map(r => [r.number, r.meta])));
""")
    assert got == [[4, ["captured 1 d ago"]]]


def test_the_tab_shows_while_the_pile_is_on_even_when_empty():
    got = _run_view("""
const d = pileData({repo: "me/_pile", items: [], held: 0}), off = pileData({repo: null, items: [], held: 0});
console.log(JSON.stringify([d.on, pileTabHidden(d.items, d.held, d.on), off.on, pileTabHidden(off.items, off.held, off.on)]));
""")
    assert got == [True, False, False, True]


def test_a_refused_undo_or_an_already_delete_does_not_mislead():
    got = _run_view("""
const now = Date.parse("2026-12-08T10:00:00Z");
const items = [{number: 4, words: "four", created: "2026-12-07T10:00:00Z"}, {number: 5, words: "five", created: "2026-12-06T10:00:00Z"}];
const evs = [
  {id: "1", task_id: "pile:4", action: "pile_delete", createdAt: "2026-12-08T09:00:00Z"},
  {id: "2", task_id: "pile:4", action: "undo", undoes: "1", createdAt: "2026-12-08T09:10:00Z"},
  {id: "3", task_id: "pile:5", action: "pile_drop", reason: "dup", createdAt: "2026-12-08T09:00:00Z"},
];
const rows = pileRows(items, now, evs, {
  "1": {status: "posted", result: {number: 4, closed: true}},
  "2": {status: "failed", result: {error: "no receipt says this board closed that item", transient: false}},
  "3": {status: "recorded", result: {number: 5, reason: "#5 is closed"}},
});
console.log(JSON.stringify({rows: rows.map(r => r.number), removed: rows.removed.map(x => x.number)}));
""")
    assert got == {"rows": [5], "removed": [4]}


def test_an_edit_names_its_base_without_hashing_on_the_page():
    got = _run_view("""
const now = Date.parse("2026-12-08T10:00:00Z");
const item = {number: 4, words: "old", key: "k-old", created: "2026-12-01T00:00:00Z"};
const ed = (extra) => ({id: "e1", task_id: "pile:4", action: "pile_edit", text: "new", base_key: "k-old", createdAt: "2026-12-08T09:00:00Z", ...extra});
const row = (evs, receipts, it = item) => { const r = pileRows([it], now, evs, receipts)[0]; return [r.words, r.base, r.retry, r.meta.filter(m => m.startsWith("edit")), r.editing] };
console.log(JSON.stringify([
  row([], {}),
  row([ed()], {}),
  row([ed()], {e1: {status: "posted", at: "2026-12-08T09:01:00Z", result: {number: 4, key: "k-new"}}}),
  row([ed()], {e1: {status: "posted", at: "2026-12-08T09:01:00Z", result: {number: 4, key: "k-new"}}}, {...item, words: "mac", key: "k-mac"}),
  row([ed()], {e1: {status: "failed", result: {error: "edited elsewhere"}}}),
]));
""")
    assert got[0] == ["old", "k-old", None, [], False]
    # its own edit waits: shown, and no other edit until it lands
    assert got[1] == ["new", None, None, ["edit waiting for the Mac"], True]
    assert got[2] == [
        "new",
        "k-new",
        None,
        ["edited"],
        False,
    ]  # pile.json behind: the receipt's key
    assert got[3] == [
        "mac",
        "k-mac",
        None,
        [],
        False,
    ]  # edited on the Mac since: pile.json wins
    assert got[4] == [
        "old",
        "k-old",
        "new",
        ["edit not saved: edited elsewhere"],
        False,
    ]


def test_a_capture_taken_back_leaves_the_list_with_the_item_it_filed():
    got = _run_view("""
const now = Date.parse("2026-12-08T10:00:00Z");
const cap = {id: "1", task_id: "pile:new", action: "pile_capture", text: "milk", createdAt: "2026-12-08T09:59:00Z"};
const back = {id: "2", task_id: "pile:new", action: "undo", undoes: "1", createdAt: "2026-12-08T09:59:30Z"};
const items = [{number: 9, words: "milk", created: "2026-12-08T09:59:10Z"}, {number: 3, words: "old", created: "2026-12-01T00:00:00Z"}];
const filed = {"1": {status: "posted", result: {number: 9}}};
const view = (evs, receipts, its = []) => { const r = pileRows(its, now, evs, receipts); return [r.map(x => x.number), r.captures.map(c => [c.status, c.canTakeBack])] };
console.log(JSON.stringify([
  view([cap], {}),
  view([cap], {"1": {status: "recorded", result: {number: 3}}}),
  view([cap, back], {}),
  view([cap, back], filed, items),
  view([cap, back], {...filed, "2": {status: "recorded"}}, items),
  view([cap, back], {...filed, "2": {status: "failed", result: {error: "still being filed"}}}, items),
  view([cap, back, {...back, id: "3"}], {...filed, "2": {status: "failed", result: {error: "x"}}, "3": {status: "recorded"}}, items),
]));
""")
    assert got[0] == [[], [["waiting for the Mac", True]]]
    assert got[1][1][0][1] is False  # found on the pile already: nothing to take back
    assert got[2] == [[], []]
    assert got[3] == [[3], []]
    assert got[4] == [[9, 3], []]  # the receiver kept it (changed since)
    assert got[5] == [[9, 3], []]  # the undo failed: the item stays
    assert got[6] == [[9, 3], []]  # a failed take-back, then a retry the receiver kept


def test_a_batch_is_listed_once_under_removed_and_undone_as_one():
    got = _run_view("""
const rm = (n, batch) => ({number: n, first: "w" + n, action: "pile_delete", ev: {id: "e" + n, action: "pile_delete", ...(batch ? {batch} : {})}});
const g = pileGroups([rm(1, "b1"), rm(2), rm(3, "b1"), rm(4, "b2"), rm(5, ""), rm(6, "b2")]);
console.log(JSON.stringify(g.map(x => [x.batch, x.items.map(y => y.number)])));
""")
    assert got == [["b1", [1, 3]], [None, [2]], ["b2", [4, 6]], [None, [5]]]


def test_batch_actions_write_one_event_per_item_with_a_shared_batch():
    page = _page()
    block = page[
        page.index("if (pileSelecting) {") : page.index("for (const r of rows) {")
    ]
    assert "batch }]" in block and "pileWriteMany(each(" in block
    assert "pile_edit" not in block  # Edit stays a single-item action


# ---------------------------------------------------------------------- the kit


def _node():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed: the behaviour check needs it")
    return node


def test_the_pile_kit_runs_alone_and_names_what_it_defines():
    """Another page (crowsnest's Pile place) embeds the block wrapped in a function:
    it must need nothing from the board page, and define every name it promises."""
    kit = board.pile_kit()
    names = ", ".join(f"{n}: {n}" for n in kit["names"])
    script = (
        '"use strict";\nconst K = (function () {\n'
        + kit["script"]
        + f"\nreturn {{ {names} }};\n}})();\n"
        + """
const now = Date.parse("2026-12-07T10:00:00Z");
const items = [
  {number: 2, words: "new", created: "2026-12-07T07:00:00Z"},
  {number: 1, words: "old", created: "2026-12-01T10:00:00Z"},
];
console.log(JSON.stringify({
  missing: Object.entries(K).filter(([, v]) => v === undefined).map(([k]) => k),
  oldest: K.pileRows(items, now, [], {}, {oldestFirst: true}).map(r => r.number),
  newest: K.pileRows(items, now, [], {}).map(r => r.number),
  id: K.eventIdOf("2026-12-07T10:00:00.123Z", "abcd1234", "ffeeddccbbaa"),
}));
"""
    )
    out = json.loads(
        subprocess.run(
            [_node(), "-e", script], capture_output=True, text=True, check=True
        ).stdout
    )
    assert out == {
        "missing": [],
        "oldest": [1, 2],
        "newest": [2, 1],
        "id": "20261207100000123-abcd1234-ffeedd",
    }
    assert kit["schema"] == int(re.search(r"const SCHEMA = (\d+);", _page()).group(1))


def test_a_kit_event_is_the_event_the_board_writes():
    """``pileEvent`` must build what ``newEvent`` puts in the outbox for a pile item,
    so the receiver cannot tell which page a tap came from."""
    page = _page()
    new_event = page[page.index("function newEvent(") :]
    new_event = new_event[: new_event.index("\n}\n") + 3]
    kit = board.pile_kit()
    script = (
        kit["script"]
        + "\nconst SCHEMA = 3, DEVICE = 'abcd1234'; let written = null;\n"
        + "const now = () => '2026-12-07T10:00:00.000Z', rid = () => 'ffeeddccbbaa';\n"
        + "const put = (path, body) => { written = [path, body] };\n"
        + new_event
        + """
newEvent({ id: "pile:4", kind: "pile", org: null }, "pile_drop", { reason: "Not needed", words: "w" });
const mine = pileEvent("pile:4", "pile_drop", { reason: "Not needed", words: "w" },
  { id: eventIdOf(now(), DEVICE, rid()), at: now(), device: DEVICE, schema: SCHEMA });
console.log(JSON.stringify([written[0], written[1], mine]));
"""
    )
    path, board_event, kit_event = json.loads(
        subprocess.run(
            [_node(), "-e", script], capture_output=True, text=True, check=True
        ).stdout
    )
    assert board_event == kit_event and path == "outbox/" + kit_event["id"]


# ------------------------------------------------------- the pile alone (#461)


def _http_board(tmp, *raw, **kw):
    """A self-hosted board that shows the pile, built and published once."""
    board_refresh.refresh_board(
        tmp,
        gather=_sweep,
        settings={"title": "Mine", "store": {"kind": "http", "api": "/x"}},
        edges=lambda *a, **k: None,
        pile=True,
        pile_items=_pile(*raw),
        **kw,
    )


def _files(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir()}


def test_a_new_capture_is_published_with_no_sweep_and_no_rebuild(tmp_path, monkeypatch):
    work, site = tmp_path / "w", tmp_path / "site"
    site.mkdir()
    _http_board(work, _item(1, "a"), publish_to=str(site))
    before, state = _files(work / "board"), board_refresh.load_state(work)
    old = (site / "tasks.json").stat().st_mtime - 3 * 86400
    os.utime(site / "tasks.json", (old, old))

    def never(*a, **k):
        raise AssertionError("a pile-only refresh neither sweeps nor builds")

    monkeypatch.setattr(board_refresh, "_build", never)
    monkeypatch.setattr(board_refresh._tasks, "gather", never)
    two = _pile(_item(1, "a"), _item(2, "b"))
    out = board_refresh.refresh_pile(work, pile_items=two)
    assert out == {"status": "changed", "pile": 2, "pile_held": 0, "published": True}
    after = _files(work / "board")
    assert {n for n in after if after[n] != before.get(n)} == {"pile.json"}
    assert (site / "pile.json").read_bytes() == after["pile.json"]
    # what the refresh job's own record says stays the refresh's
    now = board_refresh.load_state(work)
    changed = {k for k in now if now[k] != state.get(k)}
    assert changed == {"last_published", "last_published_pile"}
    # nor the date from which the page says when the board was gathered
    assert (site / "tasks.json").stat().st_mtime == pytest.approx(old)

    again = board_refresh.refresh_pile(work, pile_items=two)
    assert again["status"] == "unchanged" and again["published"] is False


def test_a_failed_publish_of_the_pile_is_tried_again(tmp_path):
    _http_board(tmp_path, _item(1, "a"), publish=lambda folder: None)
    sent = []
    board_refresh.refresh_pile(
        tmp_path, pile_items=_pile(_item(1, "a")), publish=sent.append
    )
    assert sent == []  # the full refresh sent it already
    two = _pile(_item(1, "a"), _item(2, "b"))

    def down(folder):
        raise OSError("no route")

    with pytest.raises(board_refresh.PublishError, match="no route"):
        board_refresh.refresh_pile(tmp_path, pile_items=two, publish=down)
    out = board_refresh.refresh_pile(tmp_path, pile_items=two, publish=sent.append)
    assert out["status"] == "unchanged" and out["published"] is True and len(sent) == 1


def test_a_pile_that_cannot_be_read_keeps_the_last_file(tmp_path):
    _http_board(tmp_path, _item(1, "a"))
    before = _files(tmp_path / "board")

    def broken():
        raise RuntimeError("HTTP 502")

    out = board_refresh.refresh_pile(tmp_path, pile_items=broken)
    assert out["status"] == "error" and "502" in out["pile"]
    assert _files(tmp_path / "board") == before


def test_the_pile_alone_is_left_out_where_it_has_no_place(tmp_path):
    def never():
        raise AssertionError("the pile is not read")

    def reason(work):
        out = board_refresh.refresh_pile(work, pile_items=never)
        assert out["status"] == "skipped" and out["published"] is False
        return out["reason"]

    assert "not on this board" in reason(tmp_path / "none")
    assert not (tmp_path / "none").exists()
    off = tmp_path / "off"
    _http_board(off, _item(1, "a"))
    board_refresh.remember_scope(off, pile=False)
    assert "not on this board" in reason(off)
    early = tmp_path / "early"
    early.mkdir()
    board_refresh.remember_scope(early, pile=True)
    assert "no board yet" in reason(early)
    # an Artifact board: the full refresh must be the one to see the change and ask
    artifact = tmp_path / "artifact"
    _refresh(artifact, pile=True, pile_items=_pile(_item(1, "a")))
    assert "Artifact" in reason(artifact)
    two = _pile(_item(1, "a"), _item(2, "b"))
    assert _refresh(artifact, pile_items=two)["needs_republish"] is True


@pytest.mark.parametrize("name", ["tasks.json", "board.json"])
def test_a_board_that_is_not_whole_never_goes_out_with_the_pile(tmp_path, name):
    work, site = tmp_path / "w", tmp_path / "site"
    _http_board(work, _item(1, "a"), publish_to=str(site))
    good = (site / name).read_bytes()
    broken = (work / "board" / name).read_text()
    broken = broken.replace("Mine", "New") if name == "board.json" else broken[:40]
    (work / "board" / name).write_text(broken)
    two = _pile(_item(1, "a"), _item(2, "b"))
    assert board_refresh.refresh_pile(work, pile_items=two)["published"] is True
    assert (site / name).read_bytes() == good
    assert len(json.loads((site / "pile.json").read_text())["items"]) == 2
    # and the full refresh still knows that the rest is not there
    state = board_refresh.load_state(work)
    digest = board_refresh._board_digest(work / "board")
    assert state["last_published"] != digest


def test_a_setting_saved_while_the_board_is_published_is_kept(tmp_path):
    def slow(folder):
        board_refresh.remember_scope(tmp_path, exclude_repos=["client/*"])

    _http_board(tmp_path, _item(1, "a"), publish=slow)
    state = board_refresh.load_state(tmp_path)
    assert state["exclude_repos"] == ["client/*"] and state["last_published"]

    def slower(folder):
        board_refresh.remember_scope(tmp_path, checks=True)

    two = _pile(_item(1, "a"), _item(2, "b"))
    out = board_refresh.refresh_pile(tmp_path, pile_items=two, publish=slower)
    state = board_refresh.load_state(tmp_path)
    assert out["published"] and state["checks"] is True
    assert state["exclude_repos"] == ["client/*"]


def test_a_file_written_during_a_publish_goes_out_with_the_next(tmp_path):
    """`needs-me.json` is written by other commands, which take no lock."""
    import shutil

    work, site = tmp_path / "w", tmp_path / "site"

    def publisher(note):
        def publish(folder):
            shutil.copytree(folder, site, dirs_exist_ok=True)
            if note:
                (folder / "needs-me.json").write_text(json.dumps({"n": note}))

        return publish

    def refresh(note=None):
        _http_board(work, _item(1, "a"), publish=publisher(note), publish_to="x:y")
        return json.loads((site / "needs-me.json").read_text())["n"]

    work.joinpath("board").mkdir(parents=True)
    (work / "board" / "needs-me.json").write_text(json.dumps({"n": 1}))
    assert refresh(note=2) == 1  # written during a full publish
    two = _pile(_item(1, "a"), _item(2, "b"))
    board_refresh.refresh_pile(work, pile_items=two, publish=publisher(None))
    assert not board_refresh.refresh_status(work)["published"]
    assert refresh() == 2
    assert board_refresh.refresh_status(work)["published"]
    three = _pile(_item(3, "c"))
    board_refresh.refresh_pile(work, pile_items=three, publish=publisher(3))
    assert not board_refresh.refresh_status(work)["published"]
    assert refresh() == 3


@pytest.mark.parametrize("whole", [False, True])
def test_a_send_that_arrived_but_failed_is_sent_again(tmp_path, whole):
    """The host did it and the answer was lost: what is there is unknown."""
    import shutil

    work, site = tmp_path / "w", tmp_path / "site"

    def publish(folder):
        shutil.copytree(folder, site, dirs_exist_ok=True)

    def lost(folder):
        publish(folder)
        raise subprocess.TimeoutExpired(["ssh"], 20)

    _http_board(work, _item(1, "a"), publish=publish)
    with pytest.raises(board_refresh.PublishError):
        two = _pile(_item(1, "a"), _item(2, "b"))
        board_refresh.refresh_pile(work, pile_items=two, publish=lost)
    # dropped before the next run: the pile is what it was before the lost send
    if whole:
        _http_board(work, _item(1, "a"), publish=publish)
    else:
        one = _pile(_item(1, "a"))
        board_refresh.refresh_pile(work, pile_items=one, publish=publish)
    assert len(json.loads((site / "pile.json").read_text())["items"]) == 1


def test_a_lost_send_of_the_whole_board_is_not_made_good_by_the_pile(tmp_path):
    import shutil

    work, site = tmp_path / "w", tmp_path / "site"
    note = work / "board" / "needs-me.json"

    def publish(folder):
        shutil.copytree(folder, site, dirs_exist_ok=True)

    def lost(folder):
        publish(folder)
        raise subprocess.TimeoutExpired(["ssh"], 20)

    note.parent.mkdir(parents=True)
    note.write_text("1")
    _http_board(work, _item(1, "a"), publish=publish)
    note.write_text("2")
    with pytest.raises(board_refresh.PublishError):
        _http_board(work, _item(1, "a"), publish=lost)
    note.write_text("1")  # back to what the last good send carried; the site has 2
    two = _pile(_item(1, "a"), _item(2, "b"))
    board_refresh.refresh_pile(work, pile_items=two, publish=publish_pile(site))
    assert not board_refresh.refresh_status(work)["published"]
    _http_board(work, _item(1, "a"), publish=publish)
    assert (site / "needs-me.json").read_text() == "1"


def publish_pile(site):
    """A publisher of the pile alone, as the tick's is."""
    return board_refresh.dir_publisher(str(site), names=("pile.json",))


@pytest.mark.skipif(os.name != "posix", reason="stand-ins for ssh and scp")
def test_what_a_host_says_is_read_whatever_its_encoding(tmp_path, monkeypatch):
    says = tmp_path / "bin"
    says.mkdir()
    for name in ("ssh", "scp"):
        (says / name).write_text(
            "#!/bin/sh\nprintf 'Acc\\350s\\n' >&2\nexit ${FAKE:-0}\n"
        )
        (says / name).chmod(0o755)
    monkeypatch.setenv("PATH", str(says), prepend=os.pathsep)
    _http_board(tmp_path / "w", _item(1, "a"), publish_to="tw:/srv/b")
    assert board_refresh.refresh_status(tmp_path / "w")["published"]


def test_one_failure_reads_the_same_each_time():
    def said(folder):
        name = f"{board_refresh.REMOTE_STAGING}-{folder}"
        text = f"a\nb\nscp: {name}/pile.json: No space left\nscp: failed\n"
        return board_refresh._why(
            subprocess.CalledProcessError(1, ["scp", "x"], stderr=text)
        )

    assert said("4596e84dc546") == said("2b303f4cbe5e")
    assert "b / scp: .board-incoming/pile.json: No space left / scp" in said("1" * 12)


def test_a_pile_turned_off_while_the_run_waited_is_not_written(tmp_path, monkeypatch):
    import contextlib

    _http_board(tmp_path, _item(1, "a"))

    @contextlib.contextmanager
    def lock(work, *, wait=True):
        board_refresh.remember_scope(work, pile=False)
        yield

    monkeypatch.setattr(board_refresh, "_work_lock", lock)
    out = board_refresh.refresh_pile(tmp_path, pile_items=lambda: 1 / 0)
    assert out["status"] == "skipped" and "not on this board" in out["reason"]


def test_a_pile_sent_to_a_host_is_one_file_and_its_failure_one_short_line(
    tmp_path, monkeypatch
):
    _http_board(tmp_path, _item(1, "a"), publish=lambda folder: None)
    state = board_refresh.load_state(tmp_path)
    here = {**state, "publish_to": "tw:/srv/b", "last_published_to": "tw:/srv/b"}
    board_refresh._save_state(tmp_path, here)
    calls, fail = [], []

    def run(command, **kw):
        calls.append((command, kw["timeout"]))
        if fail:
            raise fail[0]

    monkeypatch.setattr(board_refresh.subprocess, "run", run)
    two = _pile(_item(1, "a"), _item(2, "b"))
    out = board_refresh.refresh_pile(tmp_path, pile_items=two, timeout=7)
    assert out["published"] and [t for _, t in calls] == [7, 7, 7]
    (scp,) = [c for c, _ in calls if c[0] == "scp"]
    assert [a for a in scp if a.endswith(".json")] == [
        str(tmp_path / "board" / "pile.json")
    ]
    three = _pile(_item(3, "c"))
    fail.append(
        subprocess.CalledProcessError(255, ["ssh", "x"], stderr="a\nNo route\n")
    )
    with pytest.raises(board_refresh.PublishError) as stop:
        board_refresh.refresh_pile(tmp_path, pile_items=three)
    assert str(stop.value).endswith("retries): ssh exited 255: a / No route")
    fail[0] = subprocess.TimeoutExpired(["ssh", "x"], 7)
    with pytest.raises(board_refresh.PublishError, match="ssh took over 7 s$"):
        board_refresh.refresh_pile(tmp_path, pile_items=three)


def test_the_pile_goes_only_where_the_board_went(tmp_path):
    _http_board(tmp_path / "w", _item(1, "a"))
    board_refresh.remember_scope(tmp_path / "w", publish_to=str(tmp_path / "site"))
    out = board_refresh.refresh_pile(tmp_path / "w", pile_items=lambda: 1 / 0)
    assert out["status"] == "skipped" and "not published there" in out["reason"]
    assert not (tmp_path / "site").exists()


def test_the_pile_alone_does_not_wait_for_a_refresh_at_work(tmp_path):
    pytest.importorskip("fcntl")
    _http_board(tmp_path, _item(1, "a"))
    with board_refresh._work_lock(tmp_path):
        out = board_refresh.refresh_pile(tmp_path, pile_items=_pile(), wait=False)
    assert out["status"] == "skipped" and "at work" in out["reason"]
    assert board_refresh.refresh_pile(tmp_path, pile_items=_pile())["pile"] == 0


def test_the_command_refreshes_the_pile_alone(tmp_path, monkeypatch):
    from openloops import __main__ as cli

    _http_board(tmp_path, _item(1, "a"))
    pile = _pile(_item(1, "a"), _item(2, "b"))
    monkeypatch.setattr(board_refresh, "_default_pile_items", lambda: pile())
    assert (
        cli.board_refresh(str(tmp_path), pile_only=True) == "pile changed: 2 captures"
    )
    with pytest.raises(SystemExit, match="alone"):
        cli.board_refresh(str(tmp_path), pile_only=True, force=True)
    with pytest.raises(SystemExit, match="not on this board"):
        cli.board_refresh(str(tmp_path / "none"), pile_only=True)
    pile = lambda: 1 / 0  # noqa: E731
    with pytest.raises(SystemExit, match="pile: error"):
        cli.board_refresh(str(tmp_path), pile_only=True)
