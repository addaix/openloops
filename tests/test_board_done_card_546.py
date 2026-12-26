"""The card of a Done the closer refused (#546), in a real browser at phone width."""

import pytest

pytest.importorskip("playwright.sync_api")

from board_browser import FakeBoard, a_task  # noqa: E402
from test_board_done_546 import OWNER, SHARED, _refusal  # noqa: E402
from test_board_leftovers import browser, phone  # noqa: E402, F401

E1 = "20261226090000000-d-a"
CARD = "article.card"


def _board(*, reason=None, owners=None, status="recorded", action="done", read_only=()):
    task = a_task(1, manual_task=True, title="Turn it on")
    fake = FakeBoard([task, a_task(2)], read_only_orgs=read_only)
    if owners is not None:
        fake.files["board.json"]["close_owners"] = list(owners)
    if reason is not None:
        fake.docs["outbox"][E1] = {
            "id": E1,
            "schema": 3,
            "task_id": "o/r#1",
            "action": action,
            "createdAt": "2026-12-26T09:00:00.000Z",
        }
        result = {"task": "refused", "reason": reason, "closed": False}
        if status == "failed":
            result = {"error": reason}
        fake.docs["receipts"][E1] = {"status": status, "at": "2026-12-26T09:05:00Z", "result": result}  # fmt: skip
    return fake


@pytest.mark.parametrize(
    "reason, ask",
    [
        (OWNER, "Others may see this repository. Close the issue?"),
        (SHARED, "Others can see this repository. Close the issue?"),
    ],
)
def test_a_refused_done_asks_once_and_the_second_tap_closes(phone, reason, ask):  # noqa: F811
    fake = _board(reason=reason)
    page = phone("#tasks", board=fake)
    card = page.locator(CARD, has_text="Turn it on")
    assert "closer.owners" not in card.inner_text()
    assert card.locator(".asked").inner_text().startswith(ask)
    assert card.get_by_role("button", name="Done", exact=True).count() == 0
    card.get_by_role("button", name="Close the issue").tap()
    page.wait_for_timeout(500)
    assert [e["action"] for e in fake.events] == ["done", "done_close"]
    assert page.locator(".asked").count() == 0
    assert page.evaluate("stOf(TASKS[0])") == "done"


def test_an_owner_the_board_knows_it_may_not_close_is_asked_before_anything_is_sent(
    phone,  # noqa: F811
):
    fake = _board(owners=["me"])
    page = phone("#tasks", board=fake)
    card = page.locator(CARD, has_text="Turn it on")
    done = card.get_by_role("button", name="Done", exact=True)
    done.tap()
    card.locator(".asked").wait_for()
    assert fake.events == []
    page.wait_for_timeout(500)
    card.get_by_role("button", name="Not now").tap()
    page.wait_for_timeout(500)
    assert page.locator(".asked").count() == 0 and fake.events == []
    done.tap()
    page.wait_for_timeout(500)
    card.get_by_role("button", name="Close the issue").tap()
    page.wait_for_timeout(500)
    assert [e["action"] for e in fake.events] == ["done_close"]


@pytest.mark.parametrize(
    "more", [{"owners": ["O"]}, {}, {"owners": ["me"], "read_only": ["o"]}]
)
def test_done_is_one_tap_where_the_check_may_close_or_nothing_is_written(phone, more):  # noqa: F811
    fake = _board(**more)
    page = phone("#tasks", board=fake)
    page.locator(CARD, has_text="Turn it on").get_by_role("button", name="Done", exact=True).tap()  # fmt: skip
    page.wait_for_timeout(500)
    assert [e["action"] for e in fake.events] == ["done"]
    assert page.locator(".asked").count() == 0


def test_another_refusal_is_said_in_plain_words_and_offers_no_close(phone):  # noqa: F811
    page = phone("#tasks", board=_board(reason=_refusal(author={"login": "someone"})))
    card = page.locator(CARD, has_text="Turn it on")
    said = "Not closed: somebody else opened this issue"
    assert said in card.locator(".receipt").inner_text()
    assert page.locator(".asked").count() == 0


def test_a_close_that_failed_leaves_the_task_to_do_with_its_reason(phone):  # noqa: F811
    fake = _board(reason="no permission", status="failed", action="done_close")
    page = phone("#tasks", board=fake)
    assert page.evaluate("stOf(TASKS[0])") == "todo"
    card = page.locator(CARD, has_text="Turn it on")
    assert "Failed: no permission" in card.locator(".receipt").inner_text()
