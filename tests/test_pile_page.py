"""The Pile app: the owner's captures on a page of their own, beside the phone board.

What it pins: the page lists the open captures oldest first with their age and words;
every tap is the board's own Pile-tab event, built by the board's script (ADR-023); a
tap that the Mac has not yet carried out says so on its card, with a mark that explains
itself; each item links to the issue that keeps it; the page can lead back to the page
that sent the owner there; and the address names the item that is open.

A real browser at phone width against a made-up board (every request to the page's origin
is answered here, with invented captures). Skipped where Playwright or its Chromium is not
installed. The server half runs without a browser.
"""

from __future__ import annotations

import json
import re

import pytest

from openloops.pile_page import PAGE_HEADERS, render

ORIGIN = "http://pile.test"
BOARD = "/api/board"
PAGE = ORIGIN + BOARD + "/pile/"
PHONE = {"width": 390, "height": 844}
TARGET = 44


def _now():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def _items():
    """Three invented captures, out of order: the place must list them oldest first."""
    return [
        {
            "number": 12,
            "title": "buy string",
            "words": "buy string for the kite",
            "hint": None,
            "source": "voice",
            "created": "2025-12-30T09:00:00Z",
            "copy": "Pile item 12: buy string for the kite",
            "key": "a" * 16,
        },
        {
            "number": 7,
            "title": "lamp",
            "words": "fix the reading lamp\nthe switch sticks",
            "hint": "home",
            "source": "voice",
            "created": "2025-12-20T09:00:00Z",
            "copy": "Pile item 7: fix the reading lamp",
            "key": "b" * 16,
        },
        {
            "number": 15,
            "title": "tea",
            "words": "try the green tea from the market",
            "hint": None,
            "source": "typed",
            "created": "2026-01-01T08:00:00Z",
            "copy": "Pile item 15: try the green tea",
            "key": "c" * 16,
        },
    ]


# ---------------------------------------------------------------- without a browser


def test_the_page_is_one_document_with_the_boards_own_pile_rules():
    from openloops.board import pile_kit

    html = render()
    kit = pile_kit()
    assert kit["script"] in html  # the board's own rules, never a copy
    config = json.loads(
        re.search(r'id="pile-config">(.*?)</script>', html, re.DOTALL).group(1)
    )
    assert config["schema"] == kit["schema"] and config["api"] == "../"
    assert "http://" not in html.split("<body>")[1].replace("http://www.w3.org", "")


def test_the_board_server_hands_out_the_page_to_its_owner_only(tmp_path):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from openloops.board_server import mk_app

    def role_of(request):
        return "viewer" if request.headers.get("x-test-who") == "owner" else None

    app = mk_app(board_dir=tmp_path / "b", store_root=tmp_path / "s", role_of=role_of)
    client = TestClient(app)
    assert client.get("/pile/").status_code == 403
    got = client.get("/pile/", headers={"x-test-who": "owner"})
    assert got.status_code == 200 and "olPileKit" in got.text
    for name, value in PAGE_HEADERS.items():
        assert got.headers[name] == value
    moved = client.get(
        "/pile?back=/home/", headers={"x-test-who": "owner"}, follow_redirects=False
    )
    assert moved.headers["location"] == "pile/?back=/home/"
    off = mk_app(
        board_dir=tmp_path / "b",
        store_root=tmp_path / "s",
        role_of=role_of,
        pile_page=False,
    )
    assert (
        TestClient(off).get("/pile/", headers={"x-test-who": "owner"}).status_code
        == 404
    )


# ---------------------------------------------------------------------- in a browser

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect
expect.set_options(timeout=20_000)


class FakeBoard:
    """The board's files and store, in memory: what the page reads and what it wrote."""

    def __init__(self):
        self.pile = {"repo": "someone/inbox", "items": _items(), "held": 0}
        self.outbox: dict[str, dict] = {}
        self.receipts: dict[str, dict] = {}
        self.meta: dict[str, dict] = {"receiver": {"at": _now()}}
        self.status = 200
        self.written: list[dict] = []

    def handle(self, route):
        request = route.request
        path = re.sub(r"^https?://[^/]+", "", request.url).split("?")[0]
        if self.status != 200:
            return route.fulfill(status=self.status, body="")
        if path == BOARD + "/board/pile.json":
            return route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(self.pile),
                headers={"Last-Modified": "Thu, 01 Jan 2026 11:00:00 GMT"},
            )
        listing = re.fullmatch(
            re.escape(BOARD) + r"/board-store/(outbox|receipts|meta)", path
        )
        if listing and request.method == "GET":
            docs = {
                "outbox": self.outbox,
                "receipts": self.receipts,
                "meta": self.meta,
            }[listing.group(1)]
            body = {"docs": [{"id": k, "data": v} for k, v in docs.items()]}
            return route.fulfill(
                status=200, content_type="application/json", body=json.dumps(body)
            )
        put = re.fullmatch(re.escape(BOARD) + r"/board-store/outbox/([^/]+)", path)
        if put and request.method == "PUT":
            data = json.loads(request.post_data or "{}")
            self.outbox[data["id"]] = data
            self.written.append(data)
            return route.fulfill(
                status=200, content_type="application/json", body='{"created": true}'
            )
        return route.fulfill(status=404, body="")


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as play:
        try:
            found = play.chromium.launch(args=["--mute-audio"])
        except Exception as exc:  # noqa: BLE001 -- no browser on this machine
            pytest.skip(f"no Chromium for Playwright here: {exc}")
        yield found
        found.close()


@pytest.fixture
def served(browser):
    board = FakeBoard()
    context = browser.new_context(
        viewport=PHONE, device_scale_factor=2, is_mobile=True, has_touch=True
    )
    context.grant_permissions(["clipboard-read", "clipboard-write"], origin=ORIGIN)
    html = render()
    pages = []

    def open_(after=""):
        page = context.new_page()
        page.errors = []
        page.on("pageerror", lambda exc: page.errors.append(str(exc)))
        page.route(ORIGIN + "/**", board.handle)
        page.route(
            re.compile(re.escape(PAGE) + r"(\?.*)?$"),
            lambda route: route.fulfill(
                status=200, content_type="text/html", body=html
            ),
        )
        page.goto(PAGE + after)
        pages.append(page)
        return page

    open_.board = board
    yield open_
    for page in pages:
        assert page.errors == [], page.errors
    context.close()


def place(page):
    return page.locator("#pile")


def ready(page):
    expect(place(page).locator(".pl-card").first).to_be_visible()
    return page


def test_the_captures_are_listed_oldest_first_with_age_and_words(served):
    page = ready(served())
    firsts = place(page).locator(".pl-card .pl-first").all_inner_texts()
    assert firsts == [
        "fix the reading lamp",
        "buy string for the kite",
        "try the green tea from the market",
    ]
    meta = (
        place(page)
        .locator(".pl-card .row-meta")
        .first.inner_text()
        .replace("\u00a0", " ")
    )
    assert (
        meta.startswith("#7 · captured ") and " d ago" in meta and "hint: home" in meta
    )
    head = place(page).locator(".ap-head").inner_text()
    assert "3 open" in head and "oldest" in head
    top = place(page).locator(".pl-card").first.bounding_box()["y"]
    assert top < PHONE["height"] * 0.3, top


def test_a_card_opens_to_its_actions_and_its_issue(served):
    page = ready(served())
    card = place(page).locator("#pile-7")
    card.locator(".pl-head").tap()
    expect(card.locator(".pl-rest")).to_have_text("the switch sticks")
    names = [t.strip() for t in card.locator(".pl-acts .btn").all_inner_texts()]
    assert names == ["Edit", "Drop…", "Copy for a session", "On GitHub", "Delete"]
    link = card.get_by_role("link", name="On GitHub")
    assert link.get_attribute("href") == "https://github.com/someone/inbox/issues/7"
    assert link.get_attribute("target") == "_blank"
    for box in card.locator(".pl-acts .btn").evaluate_all(
        "bs => bs.map(b => b.getBoundingClientRect().height)"
    ):
        assert box >= TARGET
    assert page.evaluate("location.hash") == "#7"  # the address names what is open
    card.locator(".pl-head").tap()
    assert page.evaluate("location.hash") == ""


def test_an_address_opens_its_item(served):
    page = ready(served("#12"))
    expect(place(page).locator("#pile-12 .pl-head")).to_have_attribute(
        "aria-expanded", "true"
    )


def test_a_capture_is_one_board_event(served):
    page = ready(served())
    place(page).locator(".pl-capture textarea").fill("call the plumber about the tap")
    place(page).locator(".pl-capture .btn").tap()
    expect(place(page).locator(".pl-card.new")).to_have_count(1)
    page.wait_for_function("() => document.querySelector('.pl-card.new .row-meta')")
    (event,) = served.board.written
    assert event["action"] == "pile_capture" and event["task_id"] == "pile:new"
    assert event["text"] == "call the plumber about the tap"
    assert event["kind"] == "pile" and event["schema"] >= 3 and event["device"]
    assert re.fullmatch(r"\d+-[0-9a-f]{8}-[0-9a-z]{6}", event["id"])
    expect(place(page).locator(".pl-capture textarea")).to_have_value("")


def test_an_edit_waits_for_the_mac_and_says_so(served):
    """The owner edited an item and saw nothing change where it is kept: until the Mac
    has run it, the card carries a mark that says so, and tapping it says why."""
    page = ready(served())
    card = place(page).locator("#pile-15")
    card.locator(".pl-head").tap()
    card.get_by_role("button", name="Edit").tap()
    card.locator("textarea").fill("try the green tea from the corner shop")
    card.get_by_role("button", name="Save").tap()
    (edit,) = served.board.written
    assert edit["action"] == "pile_edit" and edit["base_key"] == "c" * 16
    expect(card.locator(".pl-first")).to_have_text(
        "try the green tea from the corner shop"
    )
    mark = card.locator(".pl-mark")
    expect(mark).to_have_attribute("aria-label", "Edit requested: waiting for the Mac")
    note = card.locator(".pl-whynote")  # opened at once after a save
    expect(note).to_contain_text("The Mac picks up taps every few minutes")
    expect(note.get_by_role("link")).to_have_attribute(
        "href", "https://github.com/someone/inbox/issues/15"
    )
    expect(place(page).locator("#pl-pending")).to_contain_text(
        "1 change waits for the Mac"
    )
    mark.tap()
    expect(note).to_have_count(0)
    served.board.receipts[edit["id"]] = {
        "status": "posted",
        "at": _now(),
        "result": {
            "number": 15,
            "key": "d" * 16,
            "url": "https://github.com/someone/inbox/issues/15#c1",
        },
    }
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(mark).to_have_attribute("aria-label", "Edited on GitHub")
    expect(place(page).locator("#pl-pending")).to_have_count(0)


def test_a_delete_offers_undo_and_says_where_it_stands(served):
    page = ready(served())
    card = place(page).locator("#pile-7")
    card.locator(".pl-head").tap()
    card.get_by_role("button", name="Delete").tap()
    expect(place(page).locator("#pile-7")).to_have_count(0)
    removed = place(page).locator(".pl-removed")
    removed.locator("summary").tap()
    expect(removed.locator(".pl-mark")).to_have_attribute(
        "aria-label", "Delete requested: waiting for the Mac"
    )
    (gone,) = served.board.written
    served.board.receipts[gone["id"]] = {
        "status": "posted",
        "at": _now(),
        "result": {"closed": True, "number": 7},
    }
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(removed.locator(".pl-mark")).to_have_attribute(
        "aria-label", "Deleted on GitHub"
    )
    page.get_by_role("button", name="Undo").first.tap()
    actions = [e["action"] for e in served.board.written]
    assert actions == ["pile_delete", "undo"]


def test_a_drop_takes_a_reason_and_can_be_undone(served):
    page = ready(served())
    card = place(page).locator("#pile-12")
    card.locator(".pl-head").tap()
    card.get_by_role("button", name="Drop…").tap()
    card.get_by_role("button", name="Not needed").tap()
    expect(place(page).locator("#pile-12")).to_have_count(0)
    (drop,) = served.board.written
    assert (drop["action"], drop["task_id"], drop["reason"]) == (
        "pile_drop",
        "pile:12",
        "Not needed",
    )
    removed = place(page).locator(".pl-removed")
    removed.locator("summary").tap()
    removed.get_by_role("button", name="Undo").tap()
    undo = served.board.written[-1]
    assert (undo["action"], undo["undoes"], undo["undoes_action"]) == (
        "undo",
        drop["id"],
        "pile_drop",
    )
    expect(place(page).locator("#pile-12")).to_have_count(1)


def test_a_sleeping_mac_is_said(served):
    served.board.meta = {"receiver": {"at": "2025-12-01T00:00:00Z"}}
    page = ready(served())
    place(page).locator(".pl-capture textarea").fill("another thought")
    place(page).locator(".pl-capture .btn").tap()
    expect(place(page).locator("#pl-pending")).to_have_class(re.compile(r"\bdown\b"))


def test_several_items_go_at_once_with_one_undo(served):
    page = ready(served())
    place(page).locator(".pl-select").tap()
    place(page).locator("#pile-7 .pl-head").tap()
    place(page).locator("#pile-15 .pl-head").tap()
    expect(place(page).locator(".pl-k")).to_have_text("2 selected")
    place(page).locator(".pl-selbar").get_by_role("button", name="Delete").tap()
    expect(place(page).locator(".pl-card:not(.new)")).to_have_count(1)
    deletes = list(served.board.written)
    assert [e["action"] for e in deletes] == ["pile_delete", "pile_delete"]
    assert deletes[0]["batch"] and deletes[0]["batch"] == deletes[1]["batch"]
    page.get_by_role("button", name="Undo").first.tap()
    expect(place(page).locator(".pl-card:not(.new)")).to_have_count(3)
    undos = served.board.written[2:]
    assert sorted(u["undoes"] for u in undos) == sorted(e["id"] for e in deletes)


def test_several_items_dropped_share_one_batch_and_one_reason(served):
    page = ready(served())
    place(page).locator(".pl-select").tap()
    place(page).locator("#pile-7 .pl-head").tap()
    place(page).locator("#pile-15 .pl-head").tap()
    bar = place(page).locator(".pl-selbar")
    bar.get_by_role("button", name="Drop…").tap()
    bar.get_by_role("button", name="Not needed").tap()
    expect(place(page).locator(".pl-card:not(.new)")).to_have_count(1)
    one, two = served.board.written
    assert {one["action"], two["action"]} == {"pile_drop"}
    assert one["batch"] and one["batch"] == two["batch"]
    assert one["reason"] == two["reason"] == "Not needed"


def test_a_way_back_to_the_page_it_came_from(served):
    page = ready(served("?back=/home/%23inbox&from=Home"))
    back = page.locator("#back")
    expect(back).to_be_visible()
    expect(back).to_have_text("Home")
    assert back.locator("svg").count() == 1  # an icon, not a glyph
    assert back.get_attribute("href") == "/home/#inbox"
    assert back.get_attribute("target") == "_top"
    assert back.bounding_box()["height"] >= TARGET
    # with a bar, Select sits at its end: the list starts high on a phone
    expect(page.locator("#top-end .pl-select")).to_be_visible()
    top = place(page).locator(".pl-card").first.bounding_box()["y"]
    assert top < PHONE["height"] * 0.3, top


@pytest.mark.parametrize(
    "bad",
    ["https://elsewhere.example/", "//elsewhere.example/x", "javascript:alert(1)"],
)
def test_a_way_back_never_leaves_the_site(served, bad):
    from urllib.parse import quote

    page = ready(served("?back=" + quote(bad, safe="")))
    expect(page.locator("#back")).to_be_hidden()


def test_words_typed_and_not_sent_are_there_after_the_page_was_left(served):
    page = ready(served())
    page.locator("#pl-capture").fill("half a thought")
    page.reload()
    ready(page)
    assert page.locator("#pl-capture").input_value() == "half a thought"
    place(page).get_by_role("button", name="Add").tap()
    expect(place(page).locator(".pl-card.new")).to_have_count(1)
    page.reload()
    ready(page)
    assert page.locator("#pl-capture").input_value() == ""  # sent: not kept


def test_an_edit_begins_with_the_words_of_now_after_the_page_was_left(served):
    """A kept edit would write old words over newer ones."""
    page = ready(served("#7"))
    place(page).get_by_role("button", name="Edit").tap()
    page.locator("#pl-edit-7").fill("an old thought")
    served.board.pile["items"][1]["words"] = "the lamp is fixed"
    page.reload()
    ready(page)
    place(page).get_by_role("button", name="Edit").tap()
    assert page.locator("#pl-edit-7").input_value() == "the lamp is fixed"


def test_a_repaint_waits_for_the_end_of_a_press(served):
    """A reading of the store lands while a mouse button is down on Delete (#359)."""
    page = ready(served("#7"))
    delete = place(page).get_by_role("button", name="Delete").first
    box = delete.bounding_box()
    page.mouse.move(box["x"] + 8, box["y"] + 8)
    page.mouse.down()
    page.evaluate("window.dispatchEvent(new Event('hashchange'))")  # it repaints
    page.mouse.up()
    page.wait_for_function("n => n > 0", arg=len(served.board.written) + 1)
    page.wait_for_timeout(300)
    assert [w["action"] for w in served.board.written] == ["pile_delete"]


def test_signed_out_is_said_never_an_empty_pile(served):
    served.board.status = 401
    page = served()
    warn = place(page).locator(".ap-warn")
    expect(warn).to_contain_text("you are signed out")
    expect(warn.get_by_role("button", name="Sign in")).to_be_visible()
    assert place(page).locator(".calm").count() == 0


def test_an_edit_waits_before_another(served):
    """While an edit waits for the Mac, Edit says why it cannot be used yet, on a phone
    too (no tooltip): one edit at a time, so none is made over words GitHub has not seen."""
    page = ready(served())
    card = place(page).locator("#pile-15")
    card.locator(".pl-head").tap()
    card.get_by_role("button", name="Edit", exact=True).tap()
    card.locator("textarea").fill("try the green tea at home")
    card.get_by_role("button", name="Save").tap()
    card.locator(".pl-mark").tap()  # close the note the save opened
    card.get_by_role("button", name="Edit", exact=True).tap()
    expect(place(page).locator("#pl-said")).to_contain_text("waits for the Mac")
    expect(card.locator(".pl-whynote")).to_contain_text(
        "Edit it again once this one is on GitHub"
    )
    assert len(served.board.written) == 1
