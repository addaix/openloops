"""Where the focus goes on the board's Tasks view, in a real browser (#446).

The question of a selection and the filter sheet, closed in the ways that used to lose the
focus: a click that focuses nothing (Safari's buttons), a redraw under the open question, a
step back that nobody hears, the app left while the count line holds the focus. Skipped
where Playwright or its Chromium is not installed; ``test_board_tasks_select`` checks the
same rules under node.
"""

from __future__ import annotations

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from board_browser import PHONE, FakeBoard, a_task, open_board  # noqa: E402

HOLDER = "() => document.activeElement.dataset.selfocus || document.activeElement.id || document.activeElement.tagName"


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
def page(browser):
    context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
    page = open_board(context, FakeBoard([a_task(n) for n in range(1, 13)]))
    page.wait_for_selector("main .card")
    page.wait_for_timeout(400)  # past the tap guard
    yield page
    assert page.errors == []
    context.close()


def _pick(page, *rows):
    page.locator('[data-selfocus="select"]').tap()
    page.wait_for_timeout(400)  # past the tap guard
    for row in rows:
        page.locator(".selrow").nth(row).tap()
    page.wait_for_timeout(400)


def _as_safari(page):
    """A press focuses no button."""
    page.evaluate(
        "addEventListener('mousedown', e => { if (e.target.closest('button')) { e.preventDefault(); document.activeElement.blur() } }, true)"
    )


@pytest.mark.parametrize("redrawn", [False, True])
def test_cancel_gives_the_focus_back_to_the_action(page, redrawn):
    _as_safari(page)
    _pick(page, 0, 1)
    page.locator('[data-selfocus="done"]').tap()
    assert page.locator("#selask").is_visible()
    if redrawn:
        page.evaluate("render()")
    page.locator("#selask .btn", has_text="Cancel").tap()
    page.wait_for_function(f"({HOLDER})() === 'done'", timeout=3000)


def test_a_step_back_nobody_hears_still_closes_the_sheet(page):
    page.evaluate("history.back = () => {}")
    page.locator("#fbtn").tap()
    page.locator(".sheethead button").tap()
    page.wait_for_function("!document.querySelector('.sheet')", timeout=3000)
    assert page.evaluate("tq.sheetClosing") is False
    assert page.evaluate(HOLDER) == "fbtn"


def test_the_count_line_keeps_the_focus_while_the_app_is_away(page):
    page.evaluate("tsel.focus = 'gone'; selRefocus(document.querySelector('#main'))")
    count = page.locator(".summary .count")
    assert count.evaluate("c => c === document.activeElement")
    # the app is left: the line is told, and stays the page's active element
    count.evaluate("c => c.dispatchEvent(new FocusEvent('focusout'))")
    page.wait_for_timeout(50)
    assert count.get_attribute("tabindex") == "-1"
    # a real move of the focus
    page.locator("#q").focus()
    page.wait_for_timeout(50)
    assert count.get_attribute("tabindex") is None
