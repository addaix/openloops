"""Small things of the phone board, in a real browser at phone width (#535).

Back closes a Run sheet and stays in the view; a task just answered never reads "To do"
again; a long sheet keeps its title and its ✕; the Order menu, an unticked box in the dark
theme and the selection's row on a small phone. Skipped where Playwright or its Chromium
is not installed.
"""

from __future__ import annotations

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from board_browser import PHONE, FakeBoard, a_task, open_board  # noqa: E402

SETTLE_MS = 700  # past a sheet's closing and the tap guard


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
    """Open the board at an address, on a phone; the page's errors fail the test."""
    contexts, pages = [], []

    def open_(address="#tasks", *, size=PHONE, scheme="light", board=None):
        context = browser.new_context(
            viewport=size, is_mobile=True, has_touch=True, color_scheme=scheme
        )
        contexts.append(context)
        board = board or FakeBoard(
            [
                a_task(n, command="ls -l", run=f"cd ~ && ol runbook-issue o/r#{n}")
                for n in range(1, 41)
            ]
        )
        page = open_board(context, board, address)
        page.wait_for_selector("main .card")
        page.wait_for_timeout(SETTLE_MS)
        pages.append(page)
        return page

    yield open_
    for page in pages:
        assert page.errors == []
    for context in contexts:
        context.close()


RUN_SHEETS = {
    "filters": ("openRunSheet()", "run-filters"),
    "plan": ("selectTasks(['o/r#1', 'o/r#2']); reviewRunPlan()", "run-send"),
}


def _on_run(phone, which):
    """The Run view, come to from the Tasks view, scrolled, with one of its sheets open."""
    page = phone("#tasks")
    page.evaluate("location.hash = '#run'")
    page.wait_for_selector("#run-filters")
    page.evaluate("scrollTo(0, 200)")
    page.wait_for_timeout(SETTLE_MS)
    entries = page.evaluate("history.length")
    page.evaluate(RUN_SHEETS[which][0])
    page.wait_for_selector(".sheetbody")
    page.wait_for_timeout(SETTLE_MS)
    return page, entries


@pytest.mark.parametrize("which", RUN_SHEETS)
def test_back_closes_a_run_sheet_and_stays_in_the_view(phone, which):
    page, _ = _on_run(phone, which)
    page.go_back()
    page.wait_for_timeout(SETTLE_MS)
    assert page.locator(".sheetbody").count() == 0
    assert page.evaluate("location.hash").startswith("#run")
    assert page.evaluate("scrollY") == 200
    assert page.evaluate("document.activeElement.id") == RUN_SHEETS[which][1]
    page.go_back()  # and the next one leaves, as before a sheet was opened
    page.wait_for_function("location.hash === '#tasks'")


@pytest.mark.parametrize("which", RUN_SHEETS)
@pytest.mark.parametrize("way", ["the ✕", "Escape"])
def test_closing_a_run_sheet_leaves_no_step_behind(phone, which, way):
    page, _ = _on_run(phone, which)
    if way == "Escape":
        page.keyboard.press("Escape")
    else:
        page.locator(".sheethead button").tap()
    page.wait_for_timeout(SETTLE_MS)
    assert page.locator(".sheetbody").count() == 0
    assert page.evaluate("[scrollY, document.activeElement.id]") == [
        200,
        RUN_SHEETS[which][1],
    ]
    page.go_back()
    page.wait_for_function("location.hash === '#tasks'")


def test_a_changed_run_filter_is_one_step_and_back_undoes_it(phone):
    page, _ = _on_run(phone, "filters")
    page.evaluate("setRunFilter('ready', ['ready'], false)")
    page.locator(".sheetfoot .btn.primary").tap()
    page.wait_for_timeout(SETTLE_MS)
    changed = page.evaluate("location.hash")
    assert "ready" in changed and page.locator(".sheetbody").count() == 0
    page.go_back()
    page.wait_for_timeout(SETTLE_MS)
    assert page.evaluate("location.hash") == "#run"
    page.go_back()
    page.wait_for_function("location.hash === '#tasks'")


def test_a_plan_that_was_sent_leaves_the_run_view_in_place(phone):
    page, _ = _on_run(phone, "plan")
    page.locator(".sheetfoot .btn.primary, .sheetbody .btn.primary").last.tap()
    page.wait_for_selector("#requests")
    page.wait_for_timeout(SETTLE_MS)
    assert page.locator(".sheetbody").count() == 0
    assert page.evaluate("location.hash").startswith("#run")
    page.go_back()
    page.wait_for_function("location.hash === '#tasks'")


def test_a_task_just_answered_never_reads_to_do_again(phone):
    """The store has the event; the page's next reading of it is a minute away."""
    board = FakeBoard([a_task(1), a_task(2)], poll_ms=60_000)
    page = phone(board=board)
    page.evaluate("act(TASKS[0], 'done')")
    page.wait_for_function("Object.keys(pending).length === 0")
    page.evaluate("render()")
    assert len(board.events) == 1
    assert page.evaluate("stOf(TASKS[0])") == "done"


def test_an_event_the_store_lists_is_read_from_the_store(phone):
    board = FakeBoard(
        [a_task(1), a_task(2)], poll_ms=1500
    )  # each reading redraws, and a tap just after one is refused
    page = phone(board=board)
    page.wait_for_function("Date.now() - lastRender > 500")
    page.evaluate("act(TASKS[0], 'done')")
    page.wait_for_function("Object.keys(server.outbox).length === 1")
    assert page.evaluate("Object.keys(landed).length") == 0


@pytest.mark.parametrize("which", ["tasks", "run"])
def test_a_long_sheet_keeps_its_title_and_its_close_button(phone, which):
    page = phone("#" + which)
    page.evaluate("openTasksSheet()" if which == "tasks" else "openRunSheet()")
    page.wait_for_timeout(SETTLE_MS)
    head = page.locator(".sheethead")
    at = head.bounding_box()
    page.evaluate("document.querySelector('.sheetbody').scrollTop = 400")
    page.wait_for_timeout(100)
    assert page.evaluate("document.querySelector('.sheetbody').scrollTop") > 100
    now = head.bounding_box()
    assert abs(now["y"] - at["y"]) <= 2
    seen = """([x, y]) => document.elementFromPoint(x, y)?.closest('.sheethead, [data-sheet-grabber]') !== null"""
    for y in (now["y"] - 6, now["y"] + 4, now["y"] + now["height"] - 4):
        assert page.evaluate(seen, [120, y]), y  # nothing of the list shows through
    head.locator("button").tap()
    page.wait_for_timeout(SETTLE_MS)
    assert page.locator(".sheetbody").count() == 0


def test_order_stands_clear_of_its_menu(phone):
    page = phone()
    page.evaluate("openTasksSheet()")
    gap = page.evaluate(
        """() => { const label = document.querySelector('.sheetbody .sortby'), range = document.createRange();
        range.selectNodeContents(label.firstChild);
        return label.querySelector('select').getBoundingClientRect().left - range.getBoundingClientRect().right }"""
    )
    assert 8 <= gap <= 16


def test_the_run_views_order_menu_is_whole(phone):
    page = phone("#run")
    box = page.locator("main .sortby select").bounding_box()
    assert box["x"] + box["width"] <= PHONE["width"] - 16


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_an_unticked_box_is_empty_and_a_ticked_one_is_filled(phone, scheme):
    page = phone("#run", scheme=scheme)
    page.evaluate("openRunSheet()")
    fill = "getComputedStyle(document.querySelector('.sheetbody .pick input%s')).backgroundColor"
    accent = "getComputedStyle(document.querySelector('.sheetfoot .btn.primary')).backgroundColor"
    assert page.evaluate(fill % ":not(:checked)") == "rgba(0, 0, 0, 0)"
    assert page.evaluate(fill % ":checked") == page.evaluate(accent)


@pytest.mark.parametrize("width", [320, 360, 390])
def test_each_label_of_the_selections_row_fits_its_button(phone, width):
    page = phone(size={"width": width, "height": 640})
    page.evaluate("tsel.on = true; tsel.ids = new Set(['o/r#1']); render()")
    over = page.evaluate(
        """() => [...document.querySelectorAll('.selacts .btn')].map(b => { const r = document.createRange();
        r.selectNodeContents(b.lastChild); return [b.textContent, r.getBoundingClientRect().width - b.clientWidth] }).filter(x => x[1] > 0)"""
    )
    assert over == []
