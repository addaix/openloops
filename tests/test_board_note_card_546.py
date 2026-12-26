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
@pytest.mark.parametrize(
    "status, said", [("posted", "is on"), ("queued", "goes on"), (None, "goes on")]
)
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
    assert (run["action"], run["note_of"], run["task_id"]) == ("run", [E1], "o/r#1")
    assert "without X" not in str(run)
    assert page.locator(".alone").count() == 0


@pytest.mark.parametrize(
    "board, view",
    [
        (_board(later={"action": "undo", "undoes": E1}), "todo"),
        (_board(later={"action": "run"}), "done"),
        (_board(later={"action": "done"}), "done"),
        (_board("failed"), "todo"),
        (_board("recorded"), "todo"),  # the issue was closed: nothing was posted
        (_board("cancelled"), "todo"),
        (_board(read_only=["o"]), "todo"),
    ],
    ids=["taken back", "agent asked", "done", "failed", "not posted", "undone", "read only"],
)  # fmt: skip
def test_nothing_is_said_where_it_would_not_be_true(phone, board, view):  # noqa: F811
    page = phone("#tasks?st=" + view, board=board)
    page.locator("article.card", has_text="Task 1").wait_for()
    assert page.locator(".alone").count() == 0


def test_a_run_since_or_a_run_plan_ends_the_line(phone):  # noqa: F811
    """An undone Done after a run: back in To do, and an agent was told already."""
    fake = _board(later={"action": "run"})
    fake.docs["receipts"]["20261226091000000-d-b"] = {"status": "failed", "result": {}}
    page = phone("#tasks", board=fake)
    assert page.evaluate("notesAlone(TASKS[0])") == []
    page = phone("#tasks", board=_board())
    assert len(page.evaluate("notesAlone(TASKS[0])")) == 1
    page.evaluate("requestOf = () => ({ live: true })")
    assert page.evaluate("noteLine(TASKS[0], false)") is None
    assert page.evaluate("agentArgs(TASKS[0]).note_of") == [E1]  # still told of it


def test_after_a_snooze_the_line_is_back(phone):  # noqa: F811
    over = {"action": "snooze", "until": "2026-01-01T00:00:00Z"}
    page = phone("#tasks", board=_board(later=over))
    assert page.locator(".alone").count() == 1


def test_every_way_to_ask_an_agent_names_every_note(phone):  # noqa: F811
    fake = _board(later={"action": "note", "note": "and keep it small"}, prompt="Do it")
    page = phone("#tasks", board=fake)
    both = [E1, "20261226091000000-d-b"]
    assert "Your notes go on the issue" in page.locator(".alone").inner_text()
    assert page.evaluate("agentArgs(TASKS[0])") == {
        "prompt": "Do it",
        "machine": None,
        "note_of": both,
    }
    assert "note_of" not in page.evaluate("agentArgs(TASKS[1])")


def test_an_open_question_keeps_the_button_away_and_a_pull_request_too(phone):  # noqa: F811
    decision = {"question": "Which?", "options": ["A", "B"], "recommendation": "A"}
    page = phone("#tasks", board=_board(decision=decision))
    assert "No agent acts on it" in page.locator(".alone").inner_text()
    assert page.locator(".alone button").count() == 0
    only = {"question": "Which?", "recommendation": "A"}
    page = phone("#tasks", board=_board(decision=only))
    assert page.get_by_role("button", name="Do what").count() == 1
    assert page.locator(".alone button").count() == 0
    page = phone("#tasks", board=_board(kind="pr"))
    assert "on the pull request" in page.locator(".alone").inner_text()
    assert page.locator(".alone button").count() == 0


def test_the_words_after_sending_a_note_promise_no_agent(phone):  # noqa: F811
    fake = FakeBoard([a_task(1), a_task(2)])
    page = phone("#tasks", board=fake)
    page.evaluate("setDraft(docId('o/r#1'), 'use the small one', false); render()")
    page.wait_for_timeout(500)
    page.get_by_role("button", name="Post note").tap()
    page.locator("#toast", has_text="no agent acts on it").wait_for()
    assert [e["action"] for e in fake.events] == ["note"]
