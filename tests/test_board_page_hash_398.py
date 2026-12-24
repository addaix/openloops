"""#398: a release that changes the packaged board page rebuilds the board, items unchanged."""

from __future__ import annotations

import json
import shutil

from test_board import _item, _seeded, _sweep

from openloops import board
from openloops import board_refresh as refresh


def _packaged_copy(tmp_path, monkeypatch):
    """The packaged board files, copied where a test can change them."""
    pkg = tmp_path / "pkg"
    shutil.copytree(board.board_dir(), pkg)
    monkeypatch.setattr(board, "board_dir", lambda: pkg)
    return pkg


def _state(work):
    return json.loads((work / "refresh.json").read_text())


def test_a_build_records_the_page_hash_and_an_unchanged_page_rebuilds_nothing(tmp_path):
    work = _seeded(tmp_path / "w")
    refresh.refresh_board(work, gather=_sweep(_item(1)))
    assert _state(work)["page_hash"] == refresh.packaged_page_hash()
    again = refresh.refresh_board(work, gather=_sweep(_item(1)))
    assert again["status"] == "unchanged" and again["rebuilt"] is False


def test_a_changed_packaged_page_rebuilds_with_the_same_items(tmp_path, monkeypatch):
    pkg = _packaged_copy(tmp_path, monkeypatch)
    work = _seeded(tmp_path / "w")
    refresh.refresh_board(work, gather=_sweep(_item(1), _item(2)))
    before = refresh.packaged_page_hash()

    page = pkg / "index.html"
    page.write_text(page.read_text() + "\n<!-- a new release -->\n")
    out = refresh.refresh_board(work, gather=_sweep(_item(1), _item(2)))

    assert out["status"] == "rebuilt" and out["rebuilt"] is True
    assert out["added"] == out["closed"] == 0
    assert "packaged page changed" in out["reason"]
    assert (work / "board" / "index.html").read_text() == page.read_text()
    assert _state(work)["page_hash"] == refresh.packaged_page_hash() != before
    # and only once: the next run with nothing new is unchanged again
    assert refresh.refresh_board(work, gather=_sweep(_item(1), _item(2)))["status"] == (
        "unchanged"
    )


def test_changed_run_specs_rebuild_too(tmp_path, monkeypatch):
    pkg = _packaged_copy(tmp_path, monkeypatch)
    work = _seeded(tmp_path / "w")
    refresh.refresh_board(work, gather=_sweep(_item(1)))
    specs = pkg / "runs.json"
    specs.write_text(specs.read_text().rstrip() + "\n\n")
    assert refresh.refresh_board(work, gather=_sweep(_item(1)))["rebuilt"] is True


def test_a_board_from_before_the_hash_rebuilds_once(tmp_path):
    """A board built by an older release has no `page_hash`: one rebuild records it."""
    work = _seeded(tmp_path / "w")
    refresh.refresh_board(work, gather=_sweep(_item(1)))
    state = _state(work)
    del state["page_hash"]
    (work / "refresh.json").write_text(json.dumps(state))
    assert refresh.refresh_board(work, gather=_sweep(_item(1)))["rebuilt"] is True
    assert refresh.refresh_board(work, gather=_sweep(_item(1)))["rebuilt"] is False


def test_an_enrich_records_the_page_it_installed(tmp_path, monkeypatch):
    """#398 review: after `ol board-enrich` installs a new page, the timer does not rebuild again."""
    pkg = _packaged_copy(tmp_path, monkeypatch)
    work = _seeded(tmp_path / "w")
    refresh.refresh_board(work, gather=_sweep(_item(1)))
    page = pkg / "index.html"
    page.write_text(page.read_text() + "\n<!-- a new release -->\n")
    refresh.enrich_board(work, [])
    assert _state(work)["page_hash"] == refresh.packaged_page_hash()
    assert refresh.refresh_board(work, gather=_sweep(_item(1)))["status"] == "unchanged"


def test_a_page_change_under_a_refused_mass_close_keeps_the_closes_back(
    tmp_path, monkeypatch
):
    pkg = _packaged_copy(tmp_path, monkeypatch)
    work = _seeded(tmp_path / "w")
    items = [_item(n) for n in range(1, 13)]
    refresh.refresh_board(work, gather=_sweep(*items))
    page = pkg / "index.html"
    page.write_text(page.read_text() + "\n<!-- a new release -->\n")
    out = refresh.refresh_board(work, gather=_sweep(_item(1)))
    assert out["status"] == "partial" and out["refused_closes"] == 11
    assert len(json.loads((work / "board" / "tasks.json").read_text())) == 12


# ------------------------------------------------------------------- #445: what is built


def _own_specs(tmp_path):
    """The owner's own run specs file: the packaged ones, retitled."""
    path = tmp_path / "my-runs.json"
    specs = board.run_specs()
    specs[0]["title"] = "My clean-up"
    path.write_text(json.dumps(specs))
    return path


def test_the_owners_specs_are_watched_and_the_packaged_ones_then_are_not(
    tmp_path, monkeypatch
):
    pkg = _packaged_copy(tmp_path, monkeypatch)
    work, specs = _seeded(tmp_path / "w"), _own_specs(tmp_path)
    refresh.refresh_board(work, gather=_sweep(_item(1)), run_specs=specs)

    packaged = pkg / "runs.json"
    packaged.write_text(packaged.read_text().replace('"title": "', '"title": "New '))
    out = refresh.refresh_board(work, gather=_sweep(_item(1)))
    assert out["status"] == "unchanged" and out["needs_republish"] is False

    specs.write_text(specs.read_text().replace("My clean-up", "Our clean-up"))
    assert refresh.refresh_board(work, gather=_sweep(_item(1)))["rebuilt"] is True
    assert refresh.refresh_board(work, gather=_sweep(_item(1)))["rebuilt"] is False


def test_an_edit_of_the_owners_extras_rebuilds(tmp_path):
    work, extras = _seeded(tmp_path / "w"), tmp_path / "extras.json"
    extras.write_text("{}")
    refresh.refresh_board(work, gather=_sweep(_item(1)), run_extras=extras)
    extras.write_text('{"cleanup": {"title": "Mine"}}')
    assert refresh.refresh_board(work, gather=_sweep(_item(1)))["rebuilt"] is True


def test_a_change_in_the_code_that_builds_the_page_rebuilds(tmp_path, monkeypatch):
    work = _seeded(tmp_path / "w")
    refresh.refresh_board(work, gather=_sweep(_item(1)))
    payload = board.families_payload()
    monkeypatch.setattr(board, "families_payload", lambda: payload[1:])
    out = refresh.refresh_board(work, gather=_sweep(_item(1)))
    assert out["rebuilt"] is True and out["needs_republish"] is True
    shown = json.loads((work / "board" / "board.json").read_text())["facets"]
    assert shown == payload[1:]


def test_a_change_in_how_runs_are_grouped_rebuilds(tmp_path, monkeypatch):
    work = _seeded(tmp_path / "w")
    refresh.refresh_board(work, gather=_sweep(_item(1)))
    group_runs = board.group_runs
    monkeypatch.setattr(
        board, "group_runs", lambda *a, **kw: list(reversed(group_runs(*a, **kw)))
    )
    assert refresh.refresh_board(work, gather=_sweep(_item(1)))["rebuilt"] is True


def test_a_rebuild_that_changes_no_file_asks_for_no_republish(tmp_path, monkeypatch):
    pkg = _packaged_copy(tmp_path, monkeypatch)
    work = _seeded(tmp_path / "w")
    first = refresh.refresh_board(work, gather=_sweep(_item(1)))
    assert first["needs_republish"] is True
    specs = pkg / "runs.json"
    specs.write_text(specs.read_text().rstrip() + "\n\n")
    out = refresh.refresh_board(work, gather=_sweep(_item(1)))
    assert out["rebuilt"] is True and out["needs_republish"] is False
    assert refresh.enrich_board(work, [])["needs_republish"] is False


def test_force_records_the_hash(tmp_path):
    """#439 review: a forced rebuild is not followed by another."""
    work = _seeded(tmp_path / "w")
    refresh.refresh_board(work, gather=_sweep(_item(1)))
    state = _state(work)
    (work / "refresh.json").write_text(json.dumps({**state, "page_hash": "old"}))
    out = refresh.refresh_board(work, gather=_sweep(_item(1)), force=True)
    assert out["rebuilt"] is True
    assert _state(work)["page_hash"] == state["page_hash"]
    assert refresh.refresh_board(work, gather=_sweep(_item(1)))["rebuilt"] is False


def test_the_hash_is_the_same_at_every_call():
    assert refresh.packaged_page_hash() == refresh.packaged_page_hash()
    runs = board.group_runs(refresh._sample_records())
    assert {r["key"] for r in runs} == {s["key"] for s in board.run_specs()}
