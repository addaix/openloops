"""A note sent from the phone board (#546): the card says that no agent acts on it, and
offers to have one do it."""

from openloops import board
from openloops.skills import skills_dir


def test_the_receiver_takes_the_note_from_the_issue_never_from_the_event():
    page = (board.board_dir() / "index.html").read_text(encoding="utf-8")
    assert "note_of: note.id" in page  # the event names the note, and does not hold it
    path = skills_dir() / "openloops-phone-board" / "references" / "receiver.md"
    said = path.read_text(encoding="utf-8")
    rule = next(x for x in said.splitlines() if x.startswith("**A `run` with `note_of`**"))  # fmt: skip
    for words in ("same `task_id`", "not taken back", "from the receipt", "Never copy"):
        assert words in rule
