"""A note sent from the phone board (#546): the card says that no agent acts on it, and
offers to have one do it. The page names the note; the receiver finds it on the issue."""

import re

from openloops import board
from openloops.skills import skills_dir


def test_the_receiver_finds_the_note_on_the_issue_and_trusts_no_address():
    page = (board.board_dir() / "index.html").read_text(encoding="utf-8")
    assert "note_of: notes" in page
    path = skills_dir() / "openloops-phone-board" / "references" / "receiver.md"
    said = path.read_text(encoding="utf-8")
    [rule] = [x for x in said.splitlines() if x.startswith("**A `run` with `note_of`**")]  # fmt: skip
    for words in (
        "on the task's own issue",
        "carries a `note` of its own",
        "written by the receiver's own `gh` login",
        "nothing for this comes from a receipt",
        "never widen it",
        "Never copy",
    ):
        assert words in rule
    # the field is among those the procedure may read, and in what it may dispatch
    fields = next(x for x in said.splitlines() if "only event fields used are" in x)
    assert "`note_of`" in fields
    assert re.search(r"What is dispatched is fixed.*`note_of`.*Nothing else", said)
