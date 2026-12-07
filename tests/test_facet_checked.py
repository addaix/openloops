"""A `checked` facet family and a sort by last checked, derived from the card's checked_at (#264)."""

from datetime import datetime, timezone

from openloops import board
from openloops.facets import FAMILIES, families_payload, task_facets

NOW = datetime(2026, 12, 8, 12, tzinfo=timezone.utc)


def test_never_checked_old_and_recent():
    assert task_facets({}, now=NOW)["checked"] == ["never"]
    assert task_facets({"checked_at": "2026-12-05T00:00:00+00:00"}, now=NOW)[
        "checked"
    ] == ["recent"]
    assert task_facets({"checked_at": "2026-11-20T00:00:00+00:00"}, now=NOW)[
        "checked"
    ] == ["old"]
    # exactly a week is still this week; a time with no zone or junk is never a check
    assert task_facets({"checked_at": "2026-12-01T12:00:00+00:00"}, now=NOW)[
        "checked"
    ] == ["recent"]
    assert task_facets({"checked_at": "yesterday"}, now=NOW)["checked"] == ["never"]
    assert task_facets({"checked_at": "2026-12-05T00:00:00"}, now=NOW)["checked"] == [
        "never"
    ]


def test_the_family_is_declared_for_the_page():
    keys = [f[0] for f in FAMILIES]
    assert "checked" in keys
    payload = {f["key"]: f for f in families_payload()}
    assert [v["value"] for v in payload["checked"]["values"]] == [
        "never",
        "old",
        "recent",
    ]


def test_the_page_can_sort_by_last_checked():
    page = (board.board_dir() / "index.html").read_text(encoding="utf-8")
    assert '{ k: "checked", label: "Least recently checked" }' in page
    assert 'run.sort === "checked" ? byChecked' in page
