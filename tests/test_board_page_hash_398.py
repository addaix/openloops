"""#398: a release that changes the packaged board page rebuilds the board, items unchanged."""

from __future__ import annotations

import json
import shutil

import pytest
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
    specs.write_text('[{"key": "other", "title": "New", "min_items": 1}]')
    assert refresh.refresh_board(work, gather=_sweep(_item(1)))["rebuilt"] is True


def test_a_board_from_before_the_hash_rebuilds_once(tmp_path):
    """A board built by an older release has no `page_hash`: one rebuild records it."""
    work = _seeded(tmp_path / "w")
    refresh.refresh_board(work, gather=_sweep(_item(1)))
    state = _state(work)
    del state["page_hash"], state["built_digest"]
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


def _refresh(work, *items, **kwargs):
    return refresh.refresh_board(work, gather=_sweep(*(items or (_item(1),))), **kwargs)


def _own_specs(tmp_path):
    """The owner's own run specs file: one run, for the items with no pattern."""
    path = tmp_path / "my-runs.json"
    path.write_text(json.dumps([{"key": "other", "title": "Own", "min_items": 1}]))
    return path


def _titles(work):
    return [r["title"] for r in json.loads((work / "board" / "runs.json").read_text())]


def test_the_owners_specs_are_watched_and_the_packaged_ones_then_are_not(
    tmp_path, monkeypatch
):
    pkg = _packaged_copy(tmp_path, monkeypatch)
    work, specs = _seeded(tmp_path / "w"), _own_specs(tmp_path)
    _refresh(work, run_specs=specs)
    assert _titles(work) == ["Own"]

    packaged = pkg / "runs.json"
    packaged.write_text(packaged.read_text().replace('"title": "', '"title": "New '))
    out = _refresh(work)
    assert out["status"] == "unchanged" and out["needs_republish"] is False

    specs.write_text(specs.read_text().replace("Own", "Mine"))
    out = _refresh(work)
    assert out["rebuilt"] is True and out["needs_republish"] is True
    assert _titles(work) == ["Mine"]
    assert _refresh(work)["rebuilt"] is False


def test_an_edit_of_the_owners_extras_or_settings_rebuilds(tmp_path):
    work, extras = _seeded(tmp_path / "w"), tmp_path / "extras.json"
    extras.write_text("{}")
    _refresh(work, run_specs=_own_specs(tmp_path), run_extras=extras)
    extras.write_text(json.dumps({"other": {"title": "From the extras"}}))
    assert _refresh(work)["rebuilt"] is True
    assert _titles(work) == ["From the extras"]

    settings = work / "board" / "board.json"
    settings.write_text(
        json.dumps({**json.loads(settings.read_text()), "session": "s"})
    )
    assert _refresh(work)["needs_republish"] is True
    assert _refresh(work)["rebuilt"] is False


def test_a_specs_file_that_cannot_be_read_stops_nothing(tmp_path, monkeypatch):
    """No item changed: the run says so, publishes what waits and moves on, also on the
    first run after an upgrade and after a release that changed the page."""
    pkg = _packaged_copy(tmp_path, monkeypatch)
    work, specs = _seeded(tmp_path / "w", store="http", api="/x"), _own_specs(tmp_path)
    _refresh(work, run_specs=specs)
    published = []
    page = pkg / "index.html"
    page.write_text(page.read_text() + "\n<!-- a new release -->\n")
    state = _state(work)
    del state["built_digest"]
    (work / "refresh.json").write_text(json.dumps(state))
    bad = ('[{"key": "clean', '{"key": 1}', '[{"min_items": 1}]', "[" * 200_000, None)
    for text in bad:
        if text is None:
            specs.unlink()
        else:
            specs.write_text(text)
        out = _refresh(work, publish=published.append)
        assert out["status"] == "unchanged" and "my-runs.json" in out["not_compared"]
    assert len(published) == 1
    _own_specs(tmp_path)
    out = _refresh(work)
    assert out["rebuilt"] is True and "not_compared" not in out
    assert _refresh(work)["rebuilt"] is False


def test_the_command_says_that_the_board_was_not_compared(
    tmp_path, monkeypatch, capsys
):
    from openloops import tools
    from openloops.__main__ import board_refresh

    work, specs = _seeded(tmp_path / "w"), _own_specs(tmp_path)
    _refresh(work, run_specs=specs)
    specs.write_text('[{"key": "clean')
    monkeypatch.setattr(tools, "board_refresh", lambda **_: _refresh(work))
    with pytest.raises(SystemExit) as stop:
        board_refresh(str(work))
    said = capsys.readouterr()
    assert stop.value.code == 1
    assert "my-runs.json" in said.out and "my-runs.json" in said.err


def test_a_change_in_the_code_that_builds_the_page_rebuilds(tmp_path, monkeypatch):
    work = _seeded(tmp_path / "w")
    _refresh(work)
    payload = board.families_payload()
    monkeypatch.setattr(board, "families_payload", lambda: payload[1:])
    out = _refresh(work)
    assert out["rebuilt"] is True and out["needs_republish"] is True
    shown = json.loads((work / "board" / "board.json").read_text())["facets"]
    assert shown == payload[1:]
    assert _refresh(work)["rebuilt"] is False


def test_a_change_in_how_a_card_is_judged_rebuilds(tmp_path, monkeypatch):
    work = _seeded(tmp_path / "w")
    _refresh(work, _item(1), _item(2))
    monkeypatch.setattr(board, "task_facets", lambda task: {"risk": ["refuse"]})
    assert _refresh(work, _item(1), _item(2))["rebuilt"] is True
    cards = json.loads((work / "board" / "tasks.json").read_text())
    assert [c["facets"] for c in cards] == [{"risk": ["refuse"]}] * 2


def test_the_order_of_the_sweep_rebuilds_nothing(tmp_path):
    work = _seeded(tmp_path / "w")
    _refresh(work, _item(1), _item(2), _item(3))
    assert _refresh(work, _item(3), _item(1), _item(2))["rebuilt"] is False


def test_a_packaged_change_this_board_does_not_show_rebuilds_nothing(
    tmp_path, monkeypatch
):
    pkg = _packaged_copy(tmp_path, monkeypatch)
    work = _seeded(tmp_path / "w")
    _refresh(work)
    specs = pkg / "runs.json"
    specs.write_text(specs.read_text().replace('"title": "', '"title": "New '))
    out = _refresh(work)  # no run on this board, so no title of one
    assert out["status"] == "unchanged" and out["needs_republish"] is False
    # asked for by hand, the artifact may be behind an earlier rebuild nobody read about
    assert _refresh(work, force=True)["needs_republish"] is True
    assert refresh.enrich_board(work, [])["needs_republish"] is True


def test_a_check_that_grows_old_rebuilds_once_and_says_why(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from openloops import facets

    work = _seeded(tmp_path / "w")
    at = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=1)
    item = {**_item(1), "checked_at": at.isoformat()}
    _refresh(work, item)  # a new card takes its check at the next refresh
    _refresh(work, item)
    assert _refresh(work, item)["rebuilt"] is False
    monkeypatch.setattr(facets, "CHECKED_RECENT", timedelta(hours=1))
    out = _refresh(work, item)
    assert out["rebuilt"] is True and "no longer recent" in out["reason"]
    assert _refresh(work, item)["rebuilt"] is False


def test_a_build_whose_run_died_still_asks_for_its_republish(tmp_path, monkeypatch):
    """The files were replaced, then the state could not be written."""
    pkg = _packaged_copy(tmp_path, monkeypatch)
    work = _seeded(tmp_path / "w")
    _refresh(work)
    before = (work / "refresh.json").read_text()
    page = pkg / "index.html"
    page.write_text(page.read_text() + "\n<!-- a new release -->\n")
    _refresh(work)
    (work / "refresh.json").write_text(before)
    out = _refresh(work)
    assert out["rebuilt"] is True and out["needs_republish"] is True


def test_force_records_the_hash(tmp_path):
    """#439 review: a forced rebuild is not followed by another."""
    work = _seeded(tmp_path / "w")
    _refresh(work)
    state = _state(work)
    stale = {**state, "page_hash": "old", "built_digest": "old"}
    (work / "refresh.json").write_text(json.dumps(stale))
    assert _refresh(work, force=True)["rebuilt"] is True
    for key in ("page_hash", "built_digest"):
        assert _state(work)[key] == state[key]
    assert _refresh(work)["rebuilt"] is False


def test_a_release_this_board_does_not_show_is_not_blamed_later(tmp_path, monkeypatch):
    pkg = _packaged_copy(tmp_path, monkeypatch)
    work, specs = _seeded(tmp_path / "w"), _own_specs(tmp_path)
    _refresh(work, run_specs=specs)
    (pkg / "runs.json").write_text("[]")
    assert _refresh(work)["status"] == "unchanged"
    specs.write_text(specs.read_text().replace('"title": "', '"title": "New '))
    out = _refresh(work)
    assert out["rebuilt"] is True and "built otherwise" in out["reason"]


def test_an_item_with_no_date_is_not_rebuilt_at_every_run(tmp_path):
    work, item = _seeded(tmp_path / "w"), {**_item(1), "created": ""}
    assert [_refresh(work, item)["rebuilt"] for _ in range(3)] == [True, False, False]
