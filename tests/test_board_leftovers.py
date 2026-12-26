"""Small things of the phone board, in a real browser at phone width (#535).

Back closes a Run sheet and stays in the view; a task just answered never reads "To do"
again; a long sheet keeps its title and its ✕; the Order menu, an unticked box in the dark
theme and the selection's row on a small phone. Skipped where Playwright or its Chromium
is not installed.
"""

from __future__ import annotations

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from board_browser import PHONE, FakeBoard, a_task, drag, open_board  # noqa: E402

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

    def open_(address="#tasks", *, size=PHONE, scheme="light", board=None, touch=True):
        context = browser.new_context(
            viewport=size, is_mobile=touch, has_touch=touch, color_scheme=scheme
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


@pytest.mark.parametrize("which", RUN_SHEETS)
@pytest.mark.parametrize("first", ["Back", "Escape"])
def test_a_press_that_ends_after_the_sheet_is_closed_takes_no_step(phone, which, first):
    """The pointer is down on the ✕ when Back or Escape closes the sheet, then it lifts."""
    page, _ = _on_run(phone, which)
    box = page.locator(".sheethead button").bounding_box()
    page.mouse.move(box["x"] + 20, box["y"] + 20)
    page.mouse.down()
    if first == "Back":
        page.go_back()
    else:
        page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    page.mouse.up()
    page.wait_for_timeout(SETTLE_MS)
    assert page.locator(".sheetbody").count() == 0
    assert page.evaluate("location.hash").startswith("#run")


@pytest.mark.parametrize("way", ["a swipe down", "a press beside it"])
def test_a_finger_closes_a_run_sheet_with_one_step(phone, way):
    page, _ = _on_run(phone, "filters")
    if way == "a swipe down":
        at = page.locator("[data-sheet-grabber]").bounding_box()
        x, y = at["x"] + at["width"] / 2, at["y"] + at["height"] / 2
        drag(page, (x, y), (x, y + 420))
    else:
        page.touchscreen.tap(195, 40)
    page.wait_for_timeout(SETTLE_MS)
    assert page.locator(".sheetbody").count() == 0
    assert page.evaluate("[location.hash, scrollY]") == ["#run", 200]
    page.go_back()
    page.wait_for_function("location.hash === '#tasks'")


@pytest.mark.parametrize("way", ["the ✕", "Back"])
def test_the_focus_returns_after_a_tick_was_taken_back(phone, way):
    """The step back then changes the address too, which drops the focus on its own."""
    page, _ = _on_run(phone, "filters")
    page.evaluate("setRunFilter('ready', ['ready'], false)")
    if way == "the ✕":
        page.evaluate("setRunFilter('ready', JSON.parse(run.sheetFrom).ready, false)")
        page.locator(".sheethead button").tap()
    else:
        page.go_back()
    page.wait_for_timeout(SETTLE_MS)
    assert page.locator(".sheetbody").count() == 0
    assert page.evaluate("document.activeElement.id") == "run-filters"


def test_a_control_reached_by_key_is_never_under_the_title_or_the_buttons(phone):
    page, _ = _on_run(phone, "filters")
    page.evaluate(
        "[...document.querySelectorAll('.sheetbody .pick input')].at(-1).focus()"
    )
    hidden = """() => { const a = document.activeElement; if (!a.closest('.pick')) return null;
        const r = a.getBoundingClientRect(), head = document.querySelector('.sheethead').getBoundingClientRect(),
          foot = document.querySelector('.sheetfoot').getBoundingClientRect();
        return r.top < head.bottom - 10 || r.bottom > foot.top }"""
    seen = []
    for key in ["Shift+Tab"] * 12 + ["Tab"] * 12:
        page.keyboard.press(key)
        page.wait_for_timeout(30)
        seen.append(page.evaluate(hidden))
    assert seen.count(False) > 15 and True not in seen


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


def test_an_event_listed_before_its_answer_came_is_not_kept(phone):
    page = phone(board=FakeBoard([a_task(1), a_task(2)], poll_ms=60_000))
    page.evaluate(
        """() => { const put = window.fetch; window.fetch = (url, how) => { if (how?.method === 'PUT') {
            const e = JSON.parse(how.body); server.outbox = { ...server.outbox, [e.id]: e } } return put(url, how) } }"""
    )
    page.evaluate("act(TASKS[0], 'done')")
    page.wait_for_function("Object.keys(pending).length === 0")
    assert page.evaluate("Object.keys(server.outbox).length") == 1
    assert page.evaluate("Object.keys(landed).length") == 0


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
    # the strip above it is covered by its shadow, which no point test sees
    css = "getComputedStyle(document.querySelector('.sheetbody > %s')).%s"
    ground = page.evaluate(css % (".sheethead", "backgroundColor"))
    shadow = page.evaluate(css % (".sheethead", "boxShadow"))
    assert ground in shadow and "0px -26px 0px 0px" in shadow
    over = [css % (s, "zIndex") for s in ("[data-sheet-grabber]", ".sheethead")]
    assert int(page.evaluate(over[0])) > int(page.evaluate(over[1]))
    seen = """([x, y]) => document.elementFromPoint(x, y)?.closest('.sheethead, [data-sheet-grabber]') !== null"""
    for y in (now["y"] - 6, now["y"] + 4, now["y"] + now["height"] - 4):
        assert page.evaluate(seen, [120, y]), y  # nothing of the list shows through
    head.locator("button").tap()
    page.wait_for_timeout(SETTLE_MS)
    assert page.locator(".sheetbody").count() == 0


@pytest.mark.parametrize("width", [390, 1000])
def test_the_title_covers_nothing_of_an_unscrolled_sheet(phone, width):
    """On a wide window the grabber is hidden, and the title needs no room under it."""
    page = phone(size={"width": width, "height": 800}, touch=width == 390)
    page.evaluate("openTasksSheet()")
    page.wait_for_timeout(SETTLE_MS)
    assert page.locator("[data-sheet-grabber]").is_visible() == (width == 390)
    hit = """() => { const m = document.querySelector('.sheetbody .sortby select'), r = m.getBoundingClientRect();
        return document.elementFromPoint(r.left + r.width / 2, r.top + 2) === m }"""
    assert page.evaluate(hit)


def test_order_stands_clear_of_its_menu(phone):
    page = phone()
    page.evaluate("openTasksSheet()")
    gap = page.evaluate(
        """() => { const label = document.querySelector('.sheetbody .sortby'), range = document.createRange();
        range.selectNodeContents(label.firstChild);
        return label.querySelector('select').getBoundingClientRect().left - range.getBoundingClientRect().right }"""
    )
    assert 8 <= gap <= 16


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_an_unticked_box_is_empty_and_a_ticked_one_is_filled(phone, scheme):
    page = phone("#run", scheme=scheme)
    page.evaluate("openRunSheet()")
    fill = "getComputedStyle(document.querySelector('.sheetbody .pick input%s')).backgroundColor"
    accent = "getComputedStyle(document.querySelector('.sheetfoot .btn.primary')).backgroundColor"
    assert page.evaluate(fill % ":not(:checked)") == "rgba(0, 0, 0, 0)"
    assert page.evaluate(fill % ":checked") == page.evaluate(accent)
    tick = "getComputedStyle(document.querySelector('.sheetbody .pick input%s'), '::before').content"
    assert page.evaluate(tick % ":checked") == '""'
    assert page.evaluate(tick % ":not(:checked)") == "none"
    ring = """() => { const b = document.querySelector('.sheetbody .pick input:checked'); b.focus({ focusVisible: true });
        const c = getComputedStyle(b); return [c.outlineStyle, c.outlineOffset] }"""
    assert page.evaluate(ring) == ["solid", "2px"]


@pytest.mark.parametrize("width", [320, 360, 390])
def test_each_label_of_the_selections_row_fits_its_button(phone, width):
    page = phone(size={"width": width, "height": 640})
    page.evaluate("tsel.on = true; tsel.ids = new Set(['o/r#1']); render()")
    over = page.evaluate(
        """() => [...document.querySelectorAll('.selacts .btn')].map(b => { const r = document.createRange();
        r.selectNodeContents(b.lastChild); return [b.textContent, r.getBoundingClientRect().width - b.clientWidth + 6] }).filter(x => x[1] > 0)"""
    )
    assert over == []  # with 3 px to spare on each side
    row = "[...document.querySelectorAll('.selacts')].map(r => r.scrollWidth - r.clientWidth)"
    assert page.evaluate(row) == [0]
    assert page.evaluate("document.documentElement.scrollWidth") == width


# -- three layout faults (#541) --


@pytest.mark.parametrize("sort", ["suggested", "checked"])
@pytest.mark.parametrize("width", [320, 360, 390])
def test_the_run_views_order_menu_is_whole(phone, width, sort):
    page = phone("#run", size={"width": width, "height": 844})
    page.evaluate(MANY % 88)
    page.evaluate("s => setRunSort(s)", sort)
    page.evaluate("openRunSheet()")
    page.wait_for_timeout(SETTLE_MS)
    box = page.locator(".sheetbody .sortby select").bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= width - 16
    assert box["height"] >= 44


@pytest.mark.parametrize("selecting", [False, True])
def test_the_filter_panel_stays_beside_a_list_that_matches_nothing(phone, selecting):
    page = phone(size={"width": 1280, "height": 800}, touch=False)
    page.evaluate("on => { tsel.on = on; render() }", selecting)
    before = page.locator(".fpanel").bounding_box()
    page.evaluate("setTasksQuery('nothing has these words')")
    page.wait_for_selector("main .empty")
    panel, empty = (page.locator(s).bounding_box() for s in (".fpanel", ".empty"))
    assert [panel["x"], panel["width"]] == [before["x"], before["width"]]
    assert empty["x"] >= panel["x"] + panel["width"]
    assert page.locator(".empty").count() == 1
    if not selecting:  # there it stands in the list's own column
        middle = (panel["x"] + panel["width"] + 1280) / 2
        assert abs(empty["x"] + empty["width"] / 2 - middle) < 20
        assert empty["width"] == 420
    page.locator(".empty button").first.click()  # and it can be widened again
    page.wait_for_selector(".lrow")


def test_an_empty_list_has_no_panel_where_there_is_no_room(phone):
    page = phone(size={"width": 1000, "height": 800}, touch=False)
    page.evaluate("setTasksQuery('nothing has these words')")
    page.wait_for_selector("main .empty")
    assert page.locator(".fpanel").count() == 0


def _cut(page):
    """Whether the field paints less than its words: it is drawn again with all its room."""
    was = page.locator("#q").screenshot()
    whole = """() => { const q = document.getElementById('q'), f = q.cloneNode(); f.id = 'whole'; f.type = 'text';
        f.style.cssText = `width:${q.clientWidth}px; flex:none`; q.after(f); q.style.display = 'none' }"""
    page.evaluate(whole)
    same = page.locator("#whole").screenshot() == was
    page.evaluate(
        "document.getElementById('whole').remove(); document.getElementById('q').style.display = ''"
    )
    return not same


def _hint(page):
    return page.locator("#q").get_attribute("placeholder")


ROOM = """() => { const q = document.getElementById('q'), c = document.createElement('canvas').getContext('2d'), s = getComputedStyle(q);
    c.font = `${s.fontWeight} ${s.fontSize} ${s.fontFamily}`; return q.clientWidth - c.measureText(q.placeholder).width }"""
MANY = "TASKS.push(...Array.from({ length: %d }, (_, n) => ({ ...TASKS[0], id: `o/r#${n + 100}` }))); render()"


@pytest.mark.parametrize("width", [320, 340, 360, 368, 375, 390])
def test_what_the_search_field_says_fits_it(phone, width):
    page = phone(size={"width": width, "height": 640})
    for more in (0, 88, 1100):
        page.evaluate(MANY % more)
        assert _hint(page).startswith("Search")
        assert page.evaluate(ROOM) >= 0 and not _cut(page), (more, _hint(page))
    page.locator("#q").fill("lamp")  # its clear button is there once there is a word
    page.evaluate("render()")
    assert page.locator("#q").input_value() == "lamp"


def test_the_search_field_says_as_much_as_it_can_after_a_turn_of_the_phone(phone):
    page = phone(size={"width": 740, "height": 360})
    assert _hint(page) == "Search 40 tasks"
    page.set_viewport_size({"width": 320, "height": 640})
    page.wait_for_function("document.getElementById('q').placeholder === 'Search'")
    page.set_viewport_size({"width": 640, "height": 320})
    page.wait_for_function(
        "document.getElementById('q').placeholder === 'Search 40 tasks'"
    )


@pytest.mark.parametrize("query", ["", "nothing has these words"])
def test_a_tick_in_the_filter_panel_keeps_its_place_and_the_focus(phone, query):
    page = phone(size={"width": 1280, "height": 600}, touch=False)
    page.evaluate("q => setTasksQuery(q)", query)
    page.evaluate("document.querySelector('.fpanel').scrollTop = 300")
    state = """() => { const p = document.querySelector('.fpanel'), a = document.activeElement;
        return [Math.round(p.scrollTop), p.contains(a) ? (a.closest('label') || a).textContent.replace(/\\d+$/, '') : null, a.checked ?? null] }"""
    boxes = page.locator(".fpanel .pick input")
    seen = "b => { const r = b.getBoundingClientRect(), p = b.closest('.fpanel').getBoundingClientRect(); return r.top > p.top + 40 && r.bottom < p.bottom - 40 }"
    n = next(i for i in range(boxes.count()) if boxes.nth(i).evaluate(seen))
    boxes.nth(n).focus()
    page.keyboard.press("Space")
    page.wait_for_timeout(100)
    scroll, name, ticked = page.evaluate(state)
    assert (scroll, ticked) == (300, True) and name
    page.keyboard.press("Space")
    page.wait_for_timeout(100)
    assert page.evaluate(state) == [300, name, False]
    page.locator(".fpanel .btn", has_text="More groups").focus()
    page.keyboard.press("Enter")
    page.wait_for_timeout(100)
    # the first of the groups it added, in sight
    assert page.evaluate(
        """() => { const a = document.activeElement, r = a.getBoundingClientRect(), p = a.closest('.fpanel').getBoundingClientRect();
        return a.type === 'checkbox' && r.top >= p.top && r.bottom <= p.bottom }"""
    )
    assert page.evaluate(
        "document.activeElement.closest('fieldset').querySelector('legend').textContent"
    ) not in page.evaluate(
        "(() => { tq.more = false; render(); return [...document.querySelectorAll('.fpanel legend')].map(l => l.textContent) })()"
    )


@pytest.mark.parametrize("key", ["/", "ControlOrMeta+k"])
def test_the_search_key_still_works_after_a_tick_in_the_filter_panel(phone, key):
    page = phone(size={"width": 1280, "height": 800}, touch=False)
    page.locator(".fpanel .pick input").first.click()
    page.wait_for_timeout(100)
    page.keyboard.press(key)
    assert page.evaluate("document.activeElement.id") == "q"


def test_the_search_key_after_a_choice_in_the_panels_order_menu(phone):
    page = phone(size={"width": 1280, "height": 800}, touch=False)
    page.locator(".fpanel select").focus()
    page.locator(".fpanel select").select_option(index=1)
    page.wait_for_timeout(100)
    page.keyboard.press("ControlOrMeta+k")
    assert page.evaluate("document.activeElement.id") == "q"


def test_one_draw_is_enough_for_the_search_fields_words(phone):
    page = phone(size={"width": 352, "height": 640})
    page.evaluate("location.hash = '#run'")
    page.wait_for_function("document.getElementById('navlabel').textContent === 'Run'")
    page.evaluate("history.replaceState(null, '', '#tasks'); render()")
    assert page.evaluate(ROOM) >= 0 and _hint(page).startswith("Search")
