"""The selection's More on the board's Tasks view, in a real browser (#373).

On a phone-sized touch screen: the row keeps four actions and More; Have an agent do it and
Done & close issues say how many picks they apply to, ask first with the count, and write
one event per task; ten issues or more ask for the count typed; one pick alone also offers
what means something for one task. Skipped where Playwright or its Chromium is not
installed; ``test_board_tasks_select`` checks the rules under node.
"""

from __future__ import annotations

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from board_browser import PHONE, FakeBoard, a_task, drag, open_board  # noqa: E402

GUARD_MS = 400  # the page's tap guard, after a redraw
READ_MS = 800  # past the time a new question hears no yes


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
def board():
    prompts = {n: {"prompt": f"Do {n}"} for n in (1, 2, 3)}
    return FakeBoard([a_task(n, **prompts.get(n, {})) for n in range(1, 16)])


@pytest.fixture
def page(browser, board):
    context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
    page = open_board(context, board)
    page.wait_for_selector("main .card")
    page.wait_for_timeout(GUARD_MS)
    yield page
    assert page.errors == []
    context.close()


def _pick(page, *numbers):
    page.locator('[data-selfocus="select"]').tap()
    page.wait_for_timeout(GUARD_MS)
    for n in numbers:
        page.locator(f'.selrow[data-id="o/r#{n}"]').tap()
    page.wait_for_timeout(GUARD_MS)


def _more(page, row=None):
    page.locator('[data-selfocus="more"]').tap()
    page.locator("#more").wait_for()
    if row:
        page.locator("#more .mrow", has_text=row).tap()


def _rows(page):
    return page.locator("#more .mrow").all_inner_texts()


def test_the_phone_row_has_four_actions_and_more(page):
    _pick(page, 1, 2)
    row = page.locator(".seldock .btn")
    assert row.all_inner_texts() == ["Done", "Skip", "Snooze…", "Copy", "More"]
    assert all(b.bounding_box()["height"] >= 44 for b in row.all())


def test_agents_start_after_a_question_that_counts_them(page, board):
    _pick(page, 1, 2, 3, 4, 5)
    _more(page, "Have an agent do 3 of 5")
    ask = page.locator("#selask")
    assert ask.locator("h2").inner_text() == "Have agents do 3 tasks?"
    assert "2 picks are left as they are: no prompt" in ask.inner_text()
    assert page.evaluate("document.activeElement.textContent") == "Cancel"
    page.wait_for_timeout(READ_MS)
    ask.get_by_role("button", name="Start 3 tasks").tap()
    page.wait_for_timeout(GUARD_MS)
    wrote = sorted((e["task_id"], e["action"], e["prompt"]) for e in board.events)
    assert wrote == [(f"o/r#{n}", "run", f"Do {n}") for n in (1, 2, 3)]
    assert len({e["batch"] for e in board.events}) == 1


def test_ten_issues_or_more_close_only_with_the_count_typed(page, board):
    _pick(page, *range(1, 13))
    _more(page, "Done & close issues")
    ask = page.locator("#selask")
    assert ask.locator("h2").inner_text() == "Close 12 issues on GitHub?"
    yes = ask.get_by_role("button", name="Close 12 issues")
    count = ask.get_by_label("Type 12 to close them")
    assert count.get_attribute("inputmode") == "numeric" and yes.is_disabled()
    count.fill("11")
    assert yes.is_disabled()
    count.fill("12")
    page.wait_for_timeout(READ_MS)
    yes.tap()
    page.wait_for_timeout(GUARD_MS)
    assert [e["action"] for e in board.events] == ["done_close"] * 12


def test_fewer_issues_close_with_the_count_on_the_button(page, board):
    _pick(page, 4, 5)
    _more(page, "Done & close issues")
    assert page.locator("#selask input").count() == 0
    page.evaluate(
        "render()"
    )  # as a poll does: the button that asked is another one now
    page.locator("#selask .btn", has_text="Cancel").tap()
    page.wait_for_function("document.activeElement.dataset.selfocus === 'more'")
    assert board.events == []


def test_one_pick_alone_offers_what_means_something_for_one_task(page):
    _pick(page, 1)
    _more(page)
    assert _rows(page) == [
        "Have an agent do it",
        "Add note",
        "Copy prompt",
        "Open on GitHub",
        "Ask the session about it",
        "Check it",
        "Done & close issue",
    ]
    page.locator("#more .mrow", has_text="Add note").tap()
    page.wait_for_function("document.activeElement.id.startsWith('note-')")
    assert page.evaluate("tsel.on") is False


def test_two_picks_do_not(page):
    _pick(page, 1, 2)
    _more(page)
    assert _rows(page) == ["Have an agent do it", "Check 0 of 2", "Done & close issues"]


def test_an_action_no_pick_can_take_says_why(page, board):
    _pick(page, 4, 5)
    _more(page)
    page.locator("#more .mrow", has_text="Check 0 of 2").tap(
        force=True
    )  # aria-disabled
    toast = page.locator("#toast")
    page.wait_for_function(
        "document.querySelector('#toast').textContent.includes('None of them')"
    )
    assert "not a manual task" in toast.inner_text()
    assert not page.locator("#selask").is_visible() and board.events == []


def test_the_page_stays_held_from_more_to_the_question(page):
    _pick(page, 4, 5)
    _more(page, "Done & close issues")
    page.wait_for_timeout(GUARD_MS)
    at = page.evaluate("scrollY")
    top = page.locator("#selask").bounding_box()["y"]
    drag(page, (195, top - 40), (195, top - 300))
    page.wait_for_timeout(GUARD_MS)
    assert page.evaluate("scrollY") == at
    page.locator("#selask .btn", has_text="Cancel").tap()
    page.wait_for_timeout(GUARD_MS)
    drag(page, (195, 600), (195, 300))
    page.wait_for_timeout(GUARD_MS)
    assert page.evaluate("scrollY") > at


def test_a_redraw_of_the_open_menu_counts_again_and_keeps_the_focus(page):
    _pick(page, 4, 5)
    _more(page)
    page.locator("#more .mrow", has_text="Done & close").focus()  # not the first row
    page.evaluate("TASKS.find(t => t.id === 'o/r#5').kind = 'pr'; render()")
    assert page.evaluate("document.activeElement.textContent") == "Done & close 1 of 2"


@pytest.mark.parametrize("pause", [60, 300, 500])
def test_a_double_tap_on_close_does_not_answer_the_question(page, board, pause):
    _pick(page, 4, 5)
    _more(page)
    page.wait_for_timeout(GUARD_MS)
    box = page.locator("#more .mrow", has_text="Done & close").bounding_box()
    at = box["x"] + box["width"] * 0.7, box["y"] + box["height"] / 2
    page.touchscreen.tap(*at)
    page.wait_for_timeout(pause)
    yes = page.locator("#selask .btn.warn").bounding_box()
    assert yes["y"] < at[1] < yes["y"] + yes["height"]  # it does lie under the finger
    page.touchscreen.tap(*at)
    page.wait_for_timeout(GUARD_MS)
    assert board.events == [] and page.locator("#selask").is_visible()


def test_a_note_opens_on_the_picked_task_or_says_why_not(browser):
    board = FakeBoard([a_task(1), a_task(2, title="See r#1 first"), a_task(3)])
    context = browser.new_context(viewport={"width": 1000, "height": 800})
    page = open_board(context, board)
    page.wait_for_selector("main .card")
    note = page.locator("#more .mrow", has_text="Add note")
    in_mode = "tsel.on = true; tsel.ids = new Set(['o/r#%s']); render(); setTasksQuery('r#1'); render(); openSelMore()"
    page.evaluate(in_mode % 3)
    page.wait_for_timeout(GUARD_MS)
    note.click(force=True)  # aria-disabled
    assert "hidden by your search" in page.locator("#toast").inner_text()
    page.keyboard.press("Escape")
    page.evaluate("setTasksQuery('')")
    page.evaluate(
        in_mode % 2
    )  # the search names #1 by its ref, and finds #2 by its title
    page.wait_for_timeout(GUARD_MS)
    note.click()
    page.wait_for_function("document.activeElement.id === 'note-' + docId('o/r#2')")
    assert page.errors == []
    context.close()


def test_a_card_has_its_own_menu_again_after_the_selections(page):
    _pick(page, 1, 2)
    _more(page)
    page.evaluate("render()")  # the More under it is another button now
    page.keyboard.press("Escape")
    page.wait_for_function("document.activeElement.dataset.selfocus === 'more'")
    page.evaluate("selEnd(); render()")
    page.wait_for_timeout(GUARD_MS)
    page.locator(".btn.more").first.tap()
    page.evaluate("render()")
    assert page.locator("#more h2").inner_text() == "r#1"
    page.keyboard.press("Escape")
    page.wait_for_function("document.activeElement.classList.contains('more')")


def test_a_note_opens_on_a_task_past_the_first_page(browser):
    board = FakeBoard([a_task(n) for n in range(1, 91)])
    context = browser.new_context(viewport=PHONE, is_mobile=True, has_touch=True)
    page = open_board(context, board)
    page.wait_for_selector("main .card")
    page.evaluate(
        "tsel.on = true; tsel.ids = new Set(['o/r#85']); render(); openSelMore()"
    )
    page.wait_for_timeout(GUARD_MS)
    page.locator("#more .mrow", has_text="Add note").tap()
    page.wait_for_function("document.activeElement.id === 'note-' + docId('o/r#85')")
    context.close()


def test_the_yes_is_dim_while_it_hears_nothing(page):
    _pick(page, 4, 5)
    page.evaluate("selRun('done_close')")
    dim = "getComputedStyle(document.querySelector('#selask .yes')).opacity"
    assert float(page.evaluate(dim)) < 1
    page.wait_for_timeout(READ_MS)
    assert page.evaluate(dim) == "1"
