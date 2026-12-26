"""The Run view's summary on a phone (#544): every control and every filter that is on is
in sight, and the order is in the filter sheet. Skipped where Playwright is not installed."""

from __future__ import annotations

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from test_board_leftovers import MANY, SETTLE_MS, browser, phone  # noqa: E402, F401

WIDTHS = [320, 360, 390, 430]
BOXES = """s => [...document.querySelectorAll(s)].filter(e => e.getClientRects().length).map(e => {
    const r = e.getBoundingClientRect(); return { said: e.textContent, name: e.getAttribute('aria-label'),
        left: r.left, right: r.right, top: r.top, height: r.height, cut: e.scrollWidth > e.clientWidth + 1 } })"""
LINE = "main .sumline > *"
PILLS = "main .summary .pill"


def _run(phone, width, *, height=844, more=88, address="#run"):  # noqa: F811
    page = phone(address, size={"width": width, "height": height})
    page.evaluate(MANY % more)
    page.wait_for_timeout(100)
    return page


@pytest.mark.parametrize("more", [0, 88, 1100])
@pytest.mark.parametrize("width", WIDTHS)
def test_the_line_and_every_filter_are_in_sight(phone, width, more):  # noqa: F811
    page = _run(phone, width, more=more)
    line, pills = page.evaluate(BOXES, LINE), page.evaluate(BOXES, PILLS)
    count = "40 tasks" if not more else f"{40 + more} tasks"
    assert [b["said"] for b in line] == ["Filters ▾ (2)", count, "Select all"]
    middles = [b["top"] + b["height"] / 2 for b in line]
    assert max(middles) - min(middles) <= 1  # one line
    assert [b["said"] for b in pills] == ["Ready or Not read", "Runs or Shows first"]
    for box in line + pills:
        assert box["left"] >= 16 and box["right"] <= width - 16, box
        assert not box["cut"], box
    assert min(b["height"] for b in pills + [line[0], line[2]]) >= 44
    if width >= 390:
        assert pills[0]["top"] == pills[1]["top"]
    assert page.evaluate("document.documentElement.scrollWidth") == width


def test_a_pill_says_its_full_words_to_a_screen_reader(phone):  # noqa: F811
    page = _run(phone, 390)
    names = [b["name"] for b in page.evaluate(BOXES, PILLS)]
    assert names == [
        "Remove the filter Ready: Ready or Not read",
        "Remove the filter Risk: Runs or Shows first",
    ]
    page.evaluate("setRunFilter('checked', ['recent'])")
    assert page.evaluate(BOXES, PILLS)[-1]["said"] == "Last checked: This week"
    # one value alone, or what a command touches, says which filter it is
    page.evaluate("setRunFilter('risk', ['run'])")
    page.evaluate("setRunFilter('touches', ['secret', 'network'])")
    said = [b["said"] for b in page.evaluate(BOXES, PILLS)]
    assert [s.split(":")[0] for s in said[1:]] == ["Risk", "Last checked", "Changes"], (
        said
    )


def test_a_filter_with_every_value_stays_on_the_screen(phone):  # noqa: F811
    page = _run(phone, 320)
    page.evaluate("setRunFilter('touches', famOf('touches').values.map(v => v.value))")
    page.evaluate("setRunFilter('ready', famOf('ready').values.map(v => v.value))")
    for box in page.evaluate(BOXES, PILLS):
        assert box["left"] >= 16 and box["right"] <= 304 and not box["cut"], box
    assert page.evaluate("document.documentElement.scrollWidth") == 320


def _order(page, value):
    page.locator(".sheetbody .sortby select").select_option(value)
    page.wait_for_timeout(100)
    # the redrawn menu keeps the focus
    assert page.evaluate("document.activeElement.matches('.sheetbody .sortby select')")


def test_the_order_is_in_the_sheet_and_back_takes_it_back(phone):  # noqa: F811
    page = _run(phone, 390)
    assert page.locator("main .sortby").count() == 0
    page.locator("#run-filters").tap()
    page.wait_for_timeout(SETTLE_MS)
    sheet = page.locator(".sheet[aria-label='Filter and sort the commands']")
    assert "Filter and sort" in sheet.inner_text()
    _order(page, "oldest")
    page.locator(".sheetfoot .btn.primary").tap()
    page.wait_for_timeout(SETTLE_MS)
    assert "s=oldest" in page.evaluate("location.hash")
    assert page.evaluate(BOXES, PILLS)[-1]["said"] == "Sort: Oldest"
    assert page.locator("#run-filters").text_content() == "Filters ▾ (2)"
    page.go_back()
    page.wait_for_timeout(SETTLE_MS)
    assert page.evaluate("[run.sort, location.hash]") == ["suggested", "#run"]
    assert page.locator("main .sortpill").count() == 0


def test_an_order_put_back_in_the_sheet_leaves_no_step(phone):  # noqa: F811
    page = _run(phone, 390, address="#tasks")
    page.evaluate("location.hash = '#run'")
    page.wait_for_selector("#run-filters")
    page.evaluate("openRunSheet()")
    page.wait_for_timeout(SETTLE_MS)
    _order(page, "oldest")
    _order(page, "suggested")
    page.evaluate("closeRunSheet()")
    page.wait_for_timeout(SETTLE_MS)
    assert page.evaluate("location.hash.split('?')[0]") == "#run"
    page.go_back()  # the view before, not the sheet's own step
    page.wait_for_timeout(SETTLE_MS)
    assert page.evaluate("location.hash.split('?')[0]") == "#tasks"


def test_the_sort_pill_and_reset_go_back_to_the_suggested_order(phone):  # noqa: F811
    page = _run(phone, 390, address="#run?s=checked")
    pill = page.locator("main .sortpill")
    assert pill.text_content() == "Sort: Least recently checked"
    pill.tap()
    page.wait_for_timeout(SETTLE_MS)
    assert page.evaluate("run.sort") == "suggested" and pill.count() == 0
    page.go_back()  # taking a pill off is a step, as for a filter
    page.wait_for_timeout(SETTLE_MS)
    assert page.evaluate("run.sort") == "checked"
    page.evaluate("openRunSheet()")
    page.locator(".sheetfoot .btn", has_text="Reset").tap()
    page.wait_for_timeout(100)
    assert page.evaluate("run.sort") == "suggested"
