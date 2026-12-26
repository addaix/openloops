"""The board's link to the Pile page, in a real browser at phone width (#463).

The link carries the count and the way back to what was shown; an address of the tab that
was there goes on to the Pile page; a board with no page beside it shows no link. Skipped
where Playwright or its Chromium is not installed.
"""

from __future__ import annotations

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from board_browser import ORIGIN, PHONE, FakeBoard, a_task, open_board  # noqa: E402

from openloops.pile_page import render  # noqa: E402


def _capture(n, words):
    return {"number": n, "words": words, "created": "2026-12-01T10:00:00Z"}


PILE = {
    "repo": "o/pile",
    "items": [_capture(4, "Buy a lamp"), _capture(9, "Call the bank")],
    "held": 0,
}


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as play:
        try:
            found = play.chromium.launch()
        except Exception as exc:  # noqa: BLE001 -- no browser on this machine
            pytest.skip(f"no Chromium for Playwright here: {exc}")
        yield found
        found.close()


@pytest.fixture
def phone(browser):
    context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
    yield context
    context.close()


def _open(context, address="#tasks", board=None):
    board = board or FakeBoard([a_task(1)], pile=PILE)
    page = open_board(context, board, address)
    page.route(
        ORIGIN + "/pile/**",
        lambda route: route.fulfill(content_type="text/html", body="<p>the pile</p>"),
    )
    return page


def test_the_link_has_the_count_and_the_way_back(phone):
    page = _open(phone, "#run")
    page.locator("#navtoggle").tap()
    link = page.locator("#v-pile")
    assert link.inner_text() == "Pile · 2"
    assert link.bounding_box()["height"] >= 44
    link.tap()
    page.wait_for_url(ORIGIN + "/pile/?back=%2Fboard%2F%23run&from=Board")
    assert page.errors == []


def test_an_item_dropped_on_the_pile_page_is_not_counted(phone):
    board = FakeBoard([a_task(1)], pile=PILE)
    drop = {"id": "20261226-a", "schema": 3, "task_id": "pile:4", "kind": "pile"}
    drop |= {"action": "pile_drop", "reason": "Not needed", "words": "Buy a lamp"}
    board.docs["outbox"][drop["id"]] = drop | {"createdAt": "2026-12-26T10:00:00Z"}
    page = _open(phone, board=board)
    page.wait_for_function(
        "document.querySelector('#v-pile').textContent === 'Pile · 1'"
    )


def test_an_old_address_of_the_tab_goes_to_the_item(phone):
    page = _open(phone)
    page.evaluate("location.hash = '#pile?q=9'")
    sync_api.expect(page).to_have_url(ORIGIN + "/pile/?back=%2Fboard%2F&from=Board#9")


def test_the_way_back_from_an_old_address_is_the_board_not_the_page_before(phone):
    """The real Pile page, whose back link steps back in the history."""
    page = _open(phone)
    page.route(
        ORIGIN + "/pile/**",
        lambda route: route.fulfill(content_type="text/html", body=render()),
    )
    page.route(
        ORIGIN + "/elsewhere",
        lambda route: route.fulfill(
            content_type="text/html", body="<a href='/board/#pile?q=9'>the pile</a>"
        ),
    )
    page.goto(ORIGIN + "/elsewhere")
    page.locator("a").tap()
    page.wait_for_url(ORIGIN + "/pile/?back=%2Fboard%2F&from=Board#9")
    page.locator("#back").tap()
    page.wait_for_url(ORIGIN + "/board/")
    page.wait_for_selector("main .card")


def test_the_switcher_is_closed_on_the_way_back(phone):
    page = _open(phone)
    page.locator("#navtoggle").tap()
    page.locator("#v-pile").tap()
    page.wait_for_url(ORIGIN + "/pile/**")
    page.go_back()
    page.wait_for_selector("main .card")
    assert not page.locator("#navpanel").is_visible()


def test_a_board_with_no_page_beside_it_shows_no_link(phone):
    board = FakeBoard([a_task(1)], pile=PILE)
    del board.files["board.json"]["store"]
    page = phone.new_page()
    page.route(ORIGIN + "/**", board.handle)
    page.goto(ORIGIN + "/board/#pile")
    page.wait_for_selector("main .card")
    assert page.locator("#v-pile").get_attribute("hidden") is not None


def test_an_empty_pile_that_is_on_keeps_its_link(phone):
    empty = FakeBoard([a_task(1)], pile={"repo": "o/pile", "items": [], "held": 0})
    page = _open(phone, board=empty)
    page.locator("#navtoggle").tap()
    link = page.locator("#v-pile")
    assert link.inner_text() == "Pile"
    assert link.get_attribute("href").startswith("../pile/?back=")
