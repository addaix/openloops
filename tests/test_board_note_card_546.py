"""The card of a note that was sent (#546), in a real browser at phone width."""

import pytest

pytest.importorskip("playwright.sync_api")

from board_browser import FakeBoard, a_task  # noqa: E402
from test_board_leftovers import browser, phone  # noqa: E402, F401

E1 = "20261226090000000-d-a"
NOTE = {
    "id": E1,
    "schema": 3,
    "task_id": "o/r#1",
    "action": "note",
    "note": "do it this way, without X",
    "createdAt": "2026-12-26T09:00:00.000Z",
}


def _board(status="posted", *, read_only=(), later=None, **task):
    fake = FakeBoard([a_task(1, **task), a_task(2)], read_only_orgs=read_only)
    fake.docs["outbox"][E1] = dict(NOTE)
    if status:
        fake.docs["receipts"][E1] = {"status": status, "at": "2026-12-26T09:05:00Z"}
    if later:
        e2 = "20261226091000000-d-b"
        fake.docs["outbox"][e2] = {**NOTE, "id": e2, "note": None, **later}
    return fake


@pytest.mark.parametrize("width", [320, 390])
@pytest.mark.parametrize("status, said", [("posted", "is on"), (None, "goes on")])
def test_a_sent_note_says_no_agent_acts_on_it_and_offers_one(
    phone,  # noqa: F811
    width,
    status,
    said,
):
    fake = _board(status)
    page = phone("#tasks", board=fake, size={"width": width, "height": 700})
    line = page.locator(".alone")
    assert line.count() == 1  # the other task has no note
    assert f"Your note {said} the issue. No agent acts on it." in line.inner_text()
    assert page.evaluate("document.documentElement.scrollWidth") == width
    page.wait_for_timeout(500)
    line.get_by_role("button", name="Have an agent do it").tap()
    page.wait_for_timeout(500)
    [_, run] = fake.events
    assert (run["action"], run["note_of"], run["task_id"]) == ("run", E1, "o/r#1")
    assert "without X" not in str(run)
    assert page.locator(".alone").count() == 0


@pytest.mark.parametrize(
    "board",
    [
        _board(later={"action": "undo", "undoes": E1}),
        _board(later={"action": "run"}),
        _board(later={"action": "done"}),
        _board("failed"),
        _board(read_only=["o"]),
    ],
    ids=["taken back", "agent asked", "done", "failed", "read only"],
)
def test_nothing_is_said_where_it_would_not_be_true(phone, board):  # noqa: F811
    page = phone("#tasks", board=board)
    page.locator("article.card").first.wait_for()
    assert page.locator(".alone").count() == 0


def test_the_words_after_sending_a_note_promise_no_agent(phone):  # noqa: F811
    fake = FakeBoard([a_task(1), a_task(2)])
    page = phone("#tasks", board=fake)
    page.evaluate("setDraft(docId('o/r#1'), 'use the small one', false); render()")
    page.wait_for_timeout(500)
    page.get_by_role("button", name="Post note").tap()
    page.get_by_text("no agent acts on it", exact=False).first.wait_for()
    assert [e["action"] for e in fake.events] == ["note"]
