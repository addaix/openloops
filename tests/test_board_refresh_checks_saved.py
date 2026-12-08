"""`board-refresh --checks` is a saved setting: a later run (the timer's) keeps it."""

import json

import pytest

from openloops import tools
from openloops import board_refresh as _refresh


@pytest.fixture
def calls(monkeypatch):
    """Record what tools.board_refresh hands the refresh, without reading GitHub."""
    seen = []

    def fake_refresh(work_dir, **kw):
        seen.append(kw)
        return {"status": "unchanged"}

    monkeypatch.setattr(_refresh, "refresh_board", fake_refresh)
    monkeypatch.setattr(tools, "_owner_checks_reader", lambda: "checks-reader")
    monkeypatch.setattr(
        tools, "_owner_stale_reader", lambda verify=False: "stale-reader"
    )
    return seen


def test_checks_are_off_by_default(tmp_path, calls):
    tools.board_refresh(work_dir=str(tmp_path))
    assert calls[-1]["read_checks"] is None


def test_checks_once_are_kept_by_a_later_run(tmp_path, calls):
    tools.board_refresh(work_dir=str(tmp_path), checks=True)
    assert json.loads((tmp_path / "refresh.json").read_text())["checks"] is True
    tools.board_refresh(work_dir=str(tmp_path))  # the timer: no flag
    assert calls[-1]["read_checks"] == "checks-reader"
    assert calls[-1]["read_stale"] == "stale-reader"


def test_checks_false_turns_them_off_and_is_kept(tmp_path, calls):
    tools.board_refresh(work_dir=str(tmp_path), checks=True)
    tools.board_refresh(work_dir=str(tmp_path), checks=False)
    tools.board_refresh(work_dir=str(tmp_path))
    assert calls[-1]["read_checks"] is None


def test_a_wrong_shape_in_refresh_json_is_refused(tmp_path):
    (tmp_path / "refresh.json").write_text(json.dumps({"checks": "yes"}))
    with pytest.raises(Exception, match="checks"):
        _refresh.load_state(tmp_path)


def test_cli_refuses_both_flags(tmp_path):
    from openloops.__main__ import board_refresh

    with pytest.raises(SystemExit, match="pick one"):
        board_refresh(str(tmp_path), checks=True, no_checks=True)
