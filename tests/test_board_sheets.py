"""The board's sheets under a finger (#466): the page behind an open one stays where it is.

What it pins, on a phone-sized touch screen with Chromium's own touch input: a drag over a
sheet, or beside it, never moves the page; a long sheet still scrolls; a swipe down closes
it and lets the page go; a redraw while a finger is on the sheet changes nothing for the
finger. Skipped where Playwright or its Chromium is not installed.
"""

from __future__ import annotations

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from board_browser import PHONE, FakeBoard, a_task, drag, open_board  # noqa: E402

SETTLE_MS = 450
SCROLLED = 120


def _tasks():
    command = {"command": "ls -l", "run": "cd ~ && ol runbook-issue o/r#1"}
    return [a_task(n, **command) for n in range(1, 41)]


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
    context = browser.new_context(
        viewport=PHONE, device_scale_factor=2, is_mobile=True, has_touch=True
    )
    pages = []

    def open_(address, **kw):
        page = open_board(context, FakeBoard(_tasks(), **kw), address)
        page.wait_for_selector("main .card")
        page.evaluate(f"scrollTo(0, {SCROLLED})")
        page.wait_for_timeout(400)  # past the tap guard
        pages.append(page)
        return page

    yield open_
    for page in pages:
        assert page.errors == []
    context.close()


def _scroll_y(page):
    return round(page.evaluate("scrollY"))


def _tasks_filter(page):
    page.locator("#fbtn").tap()


def _run_filter(page):
    page.evaluate("openRunSheet()")


def _run_plan(page):
    page.evaluate("selectTasks(TASKS.slice(0, 12).map(t => t.id)); reviewRunPlan()")


def _more(page):
    page.locator(".btn.more").nth(1).tap()


def _question(page):
    page.evaluate(
        "tsel.on = true; TASKS.slice(0, 3).forEach(t => tsel.ids.add(t.id)); render(); selRun('done', {}, '')"
    )


SHEETS = {
    "the Tasks filters": ("#tasks", _tasks_filter, ".sheetbody"),
    "the Run filters": ("#run", _run_filter, ".sheetbody"),
    "the plan": ("#run", _run_plan, ".sheetbody"),
    "a card's More": ("#tasks", _more, "#more"),
    "the selection's question": ("#tasks", _question, "#selask"),
}


@pytest.fixture(params=SHEETS, ids=lambda k: k.replace(" ", "-"))
def sheet(request, phone):
    """An open sheet: its page, its panel, and where the page behind it stood."""
    address, open_it, panel = SHEETS[request.param]
    page = phone(address)
    open_it(page)
    found = page.locator(panel)
    found.wait_for()
    page.wait_for_timeout(SETTLE_MS)
    return page, found, _scroll_y(page), lambda: open_it(page)


def test_a_drag_over_or_beside_a_sheet_leaves_the_page_where_it_was(sheet):
    page, panel, at, _ = sheet
    assert at > 0
    box = panel.bounding_box()
    low = box["y"] + box["height"] - 12
    # up on the panel, further than it can scroll; then both ways on what is left of the page
    for _i in range(4):
        drag(page, (195, low), (195, box["y"] + 30))
    drag(page, (60, box["y"] - 10), (60, 20))
    drag(page, (60, 20), (60, box["y"] - 10))
    page.wait_for_timeout(SETTLE_MS)
    assert _scroll_y(page) == at


def test_a_swipe_down_closes_a_sheet_and_gives_the_page_back(sheet):
    page, panel, at, _ = sheet
    box = panel.bounding_box()
    top = (195, box["y"] + 12)
    # a short slow pull springs back
    pulled = drag(page, top, (195, top[1] + 30), step_ms=50, during=panel.bounding_box)
    assert pulled["y"] > box["y"] + 20
    page.wait_for_timeout(SETTLE_MS)
    assert abs(panel.bounding_box()["y"] - box["y"]) <= 1
    drag(page, top, (195, top[1] + min(260, box["height"] - 20)))
    page.wait_for_timeout(SETTLE_MS)
    assert not panel.is_visible()
    assert _scroll_y(page) == at
    drag(page, (195, 600), (195, 300))
    page.wait_for_timeout(SETTLE_MS)
    assert _scroll_y(page) > at


def test_the_grabber_is_at_the_top_and_covers_no_control(sheet):
    page, panel, _at, _ = sheet
    grabber = panel.locator("[data-sheet-grabber]").bounding_box()
    assert abs(grabber["y"] - panel.bounding_box()["y"]) <= 1
    for button in panel.locator(".sheethead button").all():
        box = button.bounding_box()
        # its whole height answers a tap: the grabber may touch its edge, not lie over it
        assert box["y"] + 2 >= grabber["y"] + grabber["height"] - 10
        x, y = box["x"] + box["width"] / 2, box["y"] + 3
        assert button.evaluate(
            "(b, [x, y]) => b.contains(document.elementFromPoint(x, y))", [x, y]
        )


def test_a_sheet_opens_again_after_a_swipe(sheet):
    page, panel, _at, open_it = sheet
    box = panel.bounding_box()
    drag(page, (195, box["y"] + 12), (195, box["y"] + min(270, box["height"])))
    page.wait_for_timeout(SETTLE_MS)
    open_it()
    page.wait_for_timeout(SETTLE_MS)
    again = panel.bounding_box()
    assert panel.is_visible() and abs(again["y"] - box["y"]) <= 1


def _press_beside(page, panel):
    page.touchscreen.tap(195, 30)


WAYS = {
    "its button": lambda page, panel: panel.locator(
        ".sheethead button, .askrow button"
    ).first.tap(),
    "a press beside it": _press_beside,
    "Escape": lambda page, panel: page.keyboard.press("Escape"),
}


@pytest.mark.parametrize("way", WAYS)
def test_every_way_to_close_a_sheet_gives_the_page_back(sheet, way):
    page, panel, at, _ = sheet
    WAYS[way](page, panel)
    page.wait_for_timeout(SETTLE_MS)
    assert not panel.is_visible()
    assert _scroll_y(page) == at
    assert page.evaluate(
        "[document.body.style.overflow, document.querySelector('.wrap').inert]"
    ) == ["", False]


@pytest.mark.parametrize("dialog", ["more", "selask"])
def test_back_from_under_a_dialog_returns_to_the_place_left(phone, dialog):
    page = phone("#run")
    page.evaluate("scrollTo(0, 300)")
    page.evaluate("location.hash = '#tasks'")
    page.wait_for_selector("#fbtn:visible")
    page.evaluate("scrollTo(0, 1500)")
    page.wait_for_timeout(400)
    ask = "selAsk(selPlan('done', TASKS.slice(0, 2), new Set()), {})"
    page.evaluate("openMore(TASKS[0])" if dialog == "more" else ask)
    page.wait_for_timeout(SETTLE_MS)
    page.evaluate("history.back()")
    page.wait_for_timeout(SETTLE_MS)
    assert not page.locator("#" + dialog).is_visible()
    assert abs(_scroll_y(page) - 300) <= 2


def test_the_page_behind_a_sheet_takes_no_key_and_another_list_starts_at_its_top(phone):
    page = phone("#tasks")
    _tasks_filter(page)
    page.wait_for_timeout(SETTLE_MS)
    assert page.evaluate("document.activeElement.className") == "sheetbody"
    page.locator(".sheetfoot .btn.primary").focus()  # the sheet's last control
    for _ in range(12):
        page.keyboard.press("Tab")
        assert page.evaluate(
            "!document.querySelector('.wrap').contains(document.activeElement)"
        )
    page.evaluate("setTasksFilter('kind', ['command'], false)")
    page.locator(".sheetfoot .btn.primary").tap()
    page.wait_for_timeout(SETTLE_MS)
    assert _scroll_y(page) == 0


def test_a_long_sheet_scrolls_and_keeps_its_place_when_a_box_is_ticked(phone):
    for address, open_it in (("#tasks", _tasks_filter), ("#run", _run_filter)):
        page = phone(address)
        open_it(page)
        panel = page.locator(".sheetbody")
        panel.wait_for()
        page.evaluate("run.more = tq.more = true; render()")
        page.wait_for_timeout(SETTLE_MS)
        drag(page, (195, 700), (195, 400), step_ms=30)
        page.wait_for_timeout(SETTLE_MS)
        down = panel.evaluate("e => Math.round(e.scrollTop)")
        assert down > 100
        # the box in view, with the focus on it, as a finger or a key leaves it
        page.evaluate(
            """() => { const p = document.querySelector('.sheetbody'), foot = p.querySelector('.sheetfoot').getBoundingClientRect().top;
            const box = [...p.querySelectorAll('input[type=checkbox]')].filter(b => b.getBoundingClientRect().bottom < foot).pop();
            box.focus({ preventScroll: true }); box.click() }"""
        )
        page.wait_for_timeout(100)
        assert panel.evaluate("e => Math.round(e.scrollTop)") == down
        assert panel.locator("[data-sheet-grabber]").count() == 1  # a redraw keeps it
        # and from there a drag down scrolls it back, it does not close it
        drag(page, (195, 400), (195, 480), step_ms=30)
        page.wait_for_timeout(SETTLE_MS)
        assert panel.is_visible()
        assert panel.evaluate("e => Math.round(e.scrollTop)") < down


def test_a_redraw_under_the_finger_does_not_lose_the_swipe(phone):
    """The store is read every few seconds, and each reading redraws the view."""
    page = phone("#tasks", poll_ms=60)
    page.evaluate("openTasksSheet()")
    panel = page.locator(".sheetbody")
    panel.wait_for()
    page.wait_for_timeout(SETTLE_MS)
    y = panel.bounding_box()["y"]
    # from the panel's words, which a redraw replaces
    drag(page, (120, y + 100), (120, y + 360), step_ms=40)
    page.wait_for_timeout(SETTLE_MS)
    assert not panel.is_visible()


@pytest.mark.parametrize("view", [(744, 1133), (844, 390)], ids=["tablet", "sideways"])
def test_a_sheet_narrower_than_a_touch_screen_closes_on_a_swipe_too(browser, view):
    context = browser.new_context(
        viewport=dict(zip(("width", "height"), view)), is_mobile=True, has_touch=True
    )
    page = open_board(context, FakeBoard(_tasks()))
    page.wait_for_selector("main .card")
    page.evaluate("openTasksSheet()")
    panel = page.locator(".sheetbody")
    panel.wait_for()
    page.wait_for_timeout(SETTLE_MS)
    assert panel.locator("[data-sheet-grabber]").is_visible()
    x, y = view[0] / 2, panel.bounding_box()["y"]
    drag(page, (x, y + 12), (x, y + 300))
    page.wait_for_timeout(SETTLE_MS)
    assert not panel.is_visible()
    assert page.errors == []
    context.close()


def test_on_a_wide_window_a_dialog_is_no_sheet_and_the_page_still_holds(browser):
    context = browser.new_context(viewport={"width": 1000, "height": 700})
    page = open_board(context, FakeBoard(_tasks()))
    page.wait_for_selector("main .card")
    page.evaluate("scrollTo(0, 120)")
    page.wait_for_timeout(400)
    at = _scroll_y(page)
    page.evaluate("openTasksSheet()")
    page.locator(".sheetbody").wait_for()
    assert not page.locator("[data-sheet-grabber]").is_visible()
    page.mouse.move(30, 300)
    page.mouse.wheel(0, 400)
    page.wait_for_timeout(300)
    assert _scroll_y(page) == at
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    assert not page.locator(".sheetbody").is_visible()
    page.mouse.move(994, 300)  # beside the list, which scrolls by itself
    page.mouse.wheel(0, 400)
    page.wait_for_timeout(300)
    assert _scroll_y(page) > at
    assert page.errors == []
    context.close()


def test_a_grabber_is_drawn_only_by_the_code_that_answers_it():
    """No grabber in the page's own css or markup: sheetgrab draws it with its swipe."""
    from openloops.board import board_dir

    page = (board_dir() / "index.html").read_text(encoding="utf-8")
    assert page.count("SheetGrab.attachSheet(") == 1
    assert "data-sheet-grabber] {" in page  # its place in the panel, no look of its own
    # vendored inside the page's MIT snippet, whose licence and copyright line are its own
    mit = page[page.index("<script>") : page.index("/* SPDX-SnippetEnd */\n</script>")]
    assert "sheetgrab 0.1.0" in mit and "var SheetGrab=" in mit and "MIT License" in mit


def test_the_run_filters_give_the_focus_back_and_another_list_starts_at_its_top(phone):
    page = phone("#run")
    _run_filter(page)
    page.wait_for_timeout(SETTLE_MS)
    page.keyboard.press("Escape")
    page.wait_for_timeout(SETTLE_MS)
    assert page.evaluate("document.activeElement.id") == "run-filters"
    assert _scroll_y(page) == SCROLLED  # the same list: the same place
    _run_filter(page)
    page.wait_for_timeout(SETTLE_MS)
    page.evaluate("setRunFilter('ready', ['ready'], false)")
    page.locator(".sheetfoot .btn.primary").tap()
    page.wait_for_timeout(SETTLE_MS)
    assert _scroll_y(page) == 0
