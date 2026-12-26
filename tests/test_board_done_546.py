"""Done on a task the closer may not write to (#546): plain words, one question, and the
person's second tap closes it. The closer's own rules do not change."""

import json
import re

from openloops import board, closer

PAGE = (board.board_dir() / "index.html").read_text(encoding="utf-8")
OK = {
    "ref": "o/r#1",
    "state": "OPEN",
    "labels": [{"name": "manual-task"}],
    "author": {"login": "me"},
}


def _refusal(**more):
    return closer.refusal({**OK, **more}, owners=("me", "o"), login="me")


OWNER = closer.refusal(OK, owners=("me",), login="me")
SHARED = _refusal(outside_collaborators=2)


def test_the_page_knows_the_words_the_closer_refuses_with():
    """The page tells the refusals apart by their words: each is matched by its own line."""
    found = re.findall(r"\{ is: /(.+?)/, (ask|say): ", PAGE)
    checks = "the check writes (it moves a file); a check must only read"
    assert re.search(found.pop()[0], checks)
    # what a check says is never read as a reason to offer a close
    assert not any(re.search(is_, f"{checks} a is shared (2") for is_, _ in found)
    assert [kind for _, kind in found] == ["ask", "ask", "ask", "say", "say"]
    said = [
        OWNER,
        SHARED,
        _refusal(outside_collaborators=None),
        _refusal(author={"login": "someone"}),
        _refusal(labels=[]),
    ]
    for n, words in enumerate(said):
        hits = [i for i, (is_, _) in enumerate(found) if re.search(is_, words)]
        assert hits == [n], words
    assert not any(re.search(is_, _refusal(state="CLOSED")) for is_, _ in found)


def test_the_board_carries_the_closers_owners_when_they_are_set(tmp_path):
    board.build_board([], tmp_path / "a")
    board.build_board([], tmp_path / "b", close_owners=("me", "o"))
    read = lambda d: json.loads((tmp_path / d / "board.json").read_text())  # noqa: E731
    assert "close_owners" not in read("a")
    assert read("b")["close_owners"] == ["me", "o"]


def test_a_refresh_reads_the_owners_from_the_closers_settings(isolated_dirs, tmp_path):
    from openloops import board_refresh
    from openloops.store import config_path

    assert board_refresh._close_owners() == ()
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"closer": {"owners": ["me", "o"]}}', encoding="utf-8")
    assert board_refresh._close_owners() == ("me", "o")
    scope = {"run_specs": None, "run_extras": None}
    board_refresh._build([], tmp_path / "out", scope=scope, config={})
    built = json.loads((tmp_path / "out" / "board.json").read_text(encoding="utf-8"))
    assert built["close_owners"] == ["me", "o"]
    path.write_text("not json", encoding="utf-8")
    assert board_refresh._close_owners() == ()  # the page then asks after a Done
