"""The card of a tap handed to a session (#546): who took it, or that nobody did."""

import pytest

pytest.importorskip("playwright.sync_api")

from board_browser import FakeBoard, a_task  # noqa: E402
from test_board_leftovers import browser, phone  # noqa: E402, F401

DECISION = {
    "question": "Ship it?",
    "options": ["Apply it", "Leave it"],
    "recommendation": "Apply it",
}
E1 = "20261226090000000-d-a"  # the page reads events in the order of their ids
TAP = {
    "id": E1,
    "schema": 3,
    "task_id": "o/r#1",
    "action": "answer",
    "answer": "Apply it",
    "createdAt": "2026-12-26T09:00:00.000Z",
}


def _handed(status, *, why="", tap=None, runs=()):
    """A board with one answered decision whose receipt has this status."""
    fake = FakeBoard([a_task(1, decision=DECISION), a_task(2)])
    fake.files["runs.json"] = list(runs)
    fake.docs["outbox"][E1] = {**TAP, **(tap or {})}
    fake.docs["receipts"][E1] = {
        "status": status,
        "at": "2026-12-26T09:05:00Z",
        "result": {"worker": "desk-r", "handover": {"worker": "desk-r", "why": why}},
    }
    return fake


@pytest.mark.parametrize("width", [320, 390])
def test_a_declined_answer_is_back_in_to_do_with_its_reason(phone, width):  # noqa: F811
    fake = _handed("declined", why="cannot tell <b>whose</b> word it is")
    page = phone("#tasks", board=fake, size={"width": width, "height": 700})
    card = page.locator("article.card", has_text="Task 1")
    box = card.locator(".back")
    assert "Not done: desk-r declined" in box.inner_text()
    assert "cannot tell <b>whose</b> word it is" in box.inner_text()
    assert "Your answer: Apply it" in box.inner_text()
    assert card.locator(".receipt").count() == 0  # said once
    assert card.locator(".opts").count() == 0  # one question at a time
    assert page.evaluate("document.documentElement.scrollWidth") == width
    box.get_by_role("button", name="Give it to a new agent").tap()
    page.wait_for_timeout(500)
    [_, again] = fake.events
    assert (again["action"], again["of"], again["task_id"]) == ("again", E1, "o/r#1")
    # asked again: not to do any more, and no second button for the same thing
    assert page.locator(".back").count() == 0
    assert page.evaluate("stOf(TASKS[0])") == "done"


def test_an_answer_taken_back_can_be_given_anew(phone):  # noqa: F811
    fake = _handed("unanswered")
    page = phone("#tasks", board=fake)
    box = page.locator(".back")
    assert "Not done: no answer from desk-r" in box.inner_text()
    box.get_by_role("button", name="Take my answer back").tap()
    page.locator(".opts").wait_for()
    page.wait_for_timeout(300)
    assert fake.events[-1]["action"] == "undo" and fake.events[-1]["undoes"] == E1
    assert page.locator(".back").count() == 0


@pytest.mark.parametrize(
    "status, said",
    [
        ("accepted", "Taken by desk-r"),
        ("done", "desk-r says it is done"),
        ("dispatched", "Sent to a worker: desk-r"),
    ],
)
def test_what_somebody_took_stays_answered_and_says_who(phone, status, said):  # noqa: F811
    page = phone("#tasks", board=_handed(status))
    assert page.evaluate("stOf(TASKS[0])") == "done"
    assert said in page.evaluate("receipt('o/r#1').textContent")


def test_a_run_that_came_back_can_be_given_to_a_new_agent(phone):  # noqa: F811
    run = {"key": "k", "tier": "tap", "title": "A run", "prompt": "Do it", "ids": ["o/r#2"], "minutes_each": 2}  # fmt: skip
    tap = {"task_id": "run:k", "action": "run", "run": "k", "answer": None}
    fake = _handed("declined", why="no checkout here", tap=tap, runs=[run])
    page = phone("#runs", board=fake)
    assert page.get_by_role("button", name="Run requested").count() == 0
    page.get_by_role("button", name="Give it to a new agent").tap()
    page.wait_for_timeout(500)
    assert fake.events[-1]["of"] == E1 and fake.events[-1]["task_id"] == "run:k"
    assert page.locator(".back").count() == 0


def test_the_card_follows_the_work_after_a_new_agent_was_asked(phone):  # noqa: F811
    fake = _handed("accepted")
    e2 = "20261226091000000-d-b"
    fake.docs["outbox"][e2] = {**TAP, "id": e2, "action": "again", "of": E1}
    fake.docs["receipts"][e2] = {"status": "recorded", "at": "2026-12-26T09:11:00Z"}
    page = phone("#tasks", board=fake)
    assert "Taken by desk-r" in page.evaluate("receipt('o/r#1').textContent")


def test_accepting_every_recommendation_leaves_the_persons_own_answer(phone):  # noqa: F811
    fake = _handed("declined", why="no", tap={"answer": "Leave it"})
    page = phone("#tasks", board=fake)
    offered = """() => { const t = TASKS[0];
      Object.assign(t, {manual_task: true, impact: "reversible", confidence: "high"});
      return [bulkAcceptable(t), stOf(t), bulkBar([t]).textContent]; }"""
    assert page.evaluate(offered) == [True, "todo", "Nothing to accept"]


def test_a_later_done_ends_the_question(phone):  # noqa: F811
    fake = _handed("declined", why="no")
    e2 = "20261226091000000-d-b"
    fake.docs["outbox"][e2] = {**TAP, "id": e2, "action": "done"}
    page = phone("#tasks", board=fake)
    assert page.evaluate("stOf(TASKS[0])") == "done"
    assert page.evaluate("backBox(TASKS[0])") is None


def test_work_that_came_back_comes_first_and_its_row_says_so(phone):  # noqa: F811
    fake = _handed("declined", why="no")
    fake.files["tasks.json"].reverse()
    size = {"width": 1100, "height": 700}
    page = phone("#tasks", board=fake, size=size)
    row = page.locator(".lrow").first
    assert "Task 1" in row.inner_text() and "Not done" in row.inner_text()
    row.click()
    filled = page.locator("article.card .btn.primary")
    assert filled.all_inner_texts() == ["Give it to a new agent"]


@pytest.mark.parametrize("later", ["attempted", "snooze"])
def test_work_that_came_back_is_not_hidden_by_what_changed_nothing(phone, later):  # noqa: F811
    """A Done its check left open, or a snooze that ended."""
    fake = _handed("declined", why="no")
    fake.files["tasks.json"][0]["manual_task"] = True
    e2 = "20261226091000000-d-b"
    tap = {**TAP, "id": e2, "action": "done"}
    if later == "snooze":
        tap |= {"action": "snooze", "until": "2026-01-01T00:00:00Z"}
    else:
        result = {"status": "posted", "at": TAP["createdAt"], "result": {"task": later}}
        fake.docs["receipts"][e2] = result
    fake.docs["outbox"][e2] = tap
    page = phone("#tasks", board=fake)
    assert "Not done: desk-r declined" in page.locator(".back").inner_text()


def test_the_decide_view_asks_one_thing_too(phone):  # noqa: F811
    fake = _handed("declined", why="no")
    asked = {"task_id": "o/r#1", "question": "Ship it?", "options": ["Apply it", "Leave it"]}  # fmt: skip
    fake.docs["questions"]["o"] = {"items": {"q1": asked}}
    page = phone("#desk", board=fake)
    card = page.locator("article.card", has_text="Ship it?")
    card.locator(".back").wait_for()
    assert card.get_by_role("button", name="Leave it", exact=True).count() == 0
    assert card.locator("textarea").count() == 0 and card.locator(".receipt").count() == 0  # fmt: skip


def test_a_recommendation_is_not_offered_again_and_no_note_box_opens(phone):  # noqa: F811
    plain = {
        "recommendation": "Apply it"
    }  # no options: the card offers "Do what's recommended"
    fake = _handed("declined", why="no")
    fake.files["tasks.json"][0]["decision"] = plain
    page = phone("#tasks", board=fake)
    page.evaluate("noteOpen.add(docId('o/r#1')); render()")
    card = page.locator("article.card", has_text="Task 1")
    assert card.get_by_role("button", name="Do what").count() == 0
    assert card.locator("textarea").count() == 0
    assert card.locator(".btn.primary").all_inner_texts() == ["Give it to a new agent"]


def test_a_tap_taken_back_is_not_handed_over_any_more(phone):  # noqa: F811
    run = {"key": "k", "tier": "tap", "title": "A run", "prompt": "Do it", "ids": ["o/r#2"], "minutes_each": 2}  # fmt: skip
    tap = {"task_id": "run:k", "action": "run", "run": "k", "answer": None}
    fake = _handed("declined", why="no", tap=tap, runs=[run])
    e2 = "20261226091000000-d-b"
    fake.docs["outbox"][e2] = {**TAP, "id": e2, "task_id": "run:k", "action": "undo", "undoes": E1}  # fmt: skip
    page = phone("#runs", board=fake)
    assert page.locator(".back").count() == 0
    [again] = page.locator(".card.run .btn.primary").all()
    assert again.is_enabled()  # it can be asked for anew


def test_done_on_work_that_came_back_asks_in_place_of_it(phone):  # noqa: F811
    """One question a card, also where the closer may not write (#549 beside #548)."""
    fake = _handed("declined", why="no checkout here", tap={"action": "run"})
    fake.files["tasks.json"] = [a_task(1, manual_task=True), a_task(2)]
    fake.files["board.json"]["close_owners"] = ["me"]
    page = phone("#tasks", board=fake)
    card = page.locator("article.card", has_text="Task 1")
    assert card.locator(".back").count() == 1 and card.locator(".asked").count() == 0
    card.get_by_role("button", name="Done", exact=True).tap()
    card.locator(".asked").wait_for()
    assert card.locator(".back").count() == 0
    assert card.locator(".btn.primary").all_inner_texts() == ["Close the issue"]
    page.wait_for_timeout(500)
    card.get_by_role("button", name="Not now").tap()
    card.locator(".back").wait_for()
    assert card.locator(".btn.primary").all_inner_texts() == ["Give it to a new agent"]


def test_a_note_beside_work_that_came_back_asks_nothing_of_its_own(phone):  # noqa: F811
    fake = _handed("declined", why="no checkout here", tap={"action": "run"})
    note = "20261226091500000-d-b"
    fake.docs["outbox"][note] = {
        **TAP,
        "id": note,
        "action": "note",
        "note": "try the other one",
    }
    page = phone("#tasks", board=fake)
    card = page.locator("article.card", has_text="Task 1")
    assert card.locator(".back").count() == 1 and card.locator(".alone").count() == 0
    assert page.evaluate("agentArgs(TASKS[0]).note_of") == [note]
