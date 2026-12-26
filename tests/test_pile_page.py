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
    # the board it serves is told so, and shows no link to a page that is not there (#536)
    path = tmp_path / "b" / "board.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text('{"title": "T"}', encoding="utf-8")
    ask = lambda app: TestClient(app).get("/board/board.json", headers={"x-test-who": "owner"})  # noqa: E731  # fmt: skip
    assert ask(off).json() == {"title": "T", "pile_page": False}
    assert client.get("/board/board.json", headers={"x-test-who": "owner"}).json() == {"title": "T"}  # fmt: skip
    path.write_text("not json", encoding="utf-8")
    assert ask(off).text == "not json"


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


# -- search, and copy in one tap (#536) --

COPIES = """() => { window.copied = []; document.execCommand = what => {
    window.copied.push(document.activeElement.value); return what === 'copy' } }"""


def _cards(page):
    ids = "[...document.querySelectorAll('.pl-card:not(.new)')].map(c => c.id.slice(5))"
    return [int(n) for n in page.evaluate(ids)]


def _search(page, words):
    page.locator("#pl-q").fill(words)
    page.wait_for_timeout(50)


@pytest.mark.parametrize(
    "words, shown",
    [
        ("lamp", [7]),
        ("LÁMP reading", [7]),  # any order, case and accents folded
        ("sticks", [7]),  # the words under the first line too
        ("#12", [12]),
        ("the", [7, 12, 15]),
        ("the 15", [15]),
        ("kite lamp", []),
    ],
)
def test_the_search_matches_words_and_numbers_folded(served, words, shown):
    page = ready(served())
    _search(page, words)
    assert _cards(page) == shown
    said = place(page).locator(".pl-found [role=status]")
    if shown:
        expect(said).to_have_text(f"{len(shown)} of 3 match")
    else:
        expect(said).to_have_text(f"Nothing on the pile matches “{words}”")
    expect(place(page).locator(".count").first).to_contain_text("3 open")
    place(page).get_by_role("button", name="Clear").tap()
    assert _cards(page) == [7, 12, 15]
    expect(place(page).locator(".pl-found")).to_be_hidden()
    assert page.locator("#pl-q").input_value() == ""


def test_the_search_keeps_the_caret_while_the_list_is_drawn_again(served):
    page = ready(served())
    page.locator("#pl-q").tap()
    page.keyboard.type("lmp")
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("ArrowLeft")
    page.evaluate("window.field = document.activeElement")
    served.board.pile["items"].append(
        {**_items()[1], "number": 21, "words": "a lamp for the hall", "key": "d" * 16}
    )
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")  # a read
    page.wait_for_function("document.querySelector('.count').textContent[0] === '4'")
    page.keyboard.type("a")
    assert page.locator("#pl-q").input_value() == "lamp"
    assert page.evaluate("document.activeElement === window.field")
    assert sorted(_cards(page)) == [7, 21]
    page.keyboard.press("Escape")
    assert page.locator("#pl-q").input_value() == ""
    page.keyboard.press("Enter")  # the phone's keyboard goes
    assert page.evaluate("document.activeElement === document.body")


def test_a_search_is_in_the_address_and_an_items_address_ends_it(served):
    page = ready(served())
    _search(page, "green tea")
    assert page.evaluate("location.hash") == "#q=green%20tea"
    page.reload()
    ready(page)
    assert page.locator("#pl-q").input_value() == "green tea" and _cards(page) == [15]
    page.evaluate("location.hash = '#7'")
    expect(place(page).locator("#pile-7.open")).to_have_count(1)
    assert page.locator("#pl-q").input_value() == ""
    page.evaluate("location.hash = '#q=%E0%A4%A'")  # broken: nothing is searched
    page.wait_for_timeout(100)
    assert _cards(page) == [7, 12, 15]


def test_a_selection_names_the_picks_the_search_hides(served):
    page = ready(served())
    place(page).locator(".pl-select").tap()
    place(page).locator("#pile-7 .pl-head").tap()
    place(page).locator("#pile-12 .pl-head").tap()
    bar = place(page).locator(".pl-selbar")
    expect(bar.locator(".pl-hidden")).to_have_count(0)
    _search(page, "tea")
    expect(bar.locator(".pl-k")).to_have_text("2 selected")
    expect(bar.locator(".pl-hidden")).to_have_text("Hidden by the search: #7, #12")
    bar.get_by_role("button", name="All", exact=True).tap()  # what is shown joins
    expect(bar.locator(".pl-k")).to_have_text("3 selected")
    bar.get_by_role("button", name="None", exact=True).tap()  # and only that leaves
    expect(bar.locator(".pl-k")).to_have_text("2 selected")
    bar.get_by_role("button", name="Drop 2…").tap()
    expect(bar.locator(".pl-hidden")).to_have_text("Hidden by the search: #7, #12")
    bar.get_by_role("button", name="Back").tap()
    bar.get_by_role("button", name="Delete 2").tap()
    page.get_by_role("button", name="Undo").first.wait_for()
    deletes = list(served.board.written)
    assert sorted(e["task_id"] for e in deletes) == ["pile:12", "pile:7"]
    assert {e["words"].split()[0] for e in deletes} == {"fix", "buy"}
    page.get_by_role("button", name="Undo").first.tap()
    place(page).get_by_role("button", name="Clear").tap()
    assert _cards(page) == [7, 12, 15]


def test_one_tap_copies_a_closed_card(served):
    page = ready(served())
    page.evaluate(COPIES)
    icon = (
        place(page)
        .locator("#pile-12")
        .get_by_role("button", name="Copy #12 for a session")
    )
    box = icon.bounding_box()
    assert min(box["width"], box["height"]) >= TARGET
    icon.tap()
    expect(place(page).get_by_role("button", name="Copied #12")).to_have_count(1)
    assert page.evaluate("window.copied") == ["Pile item 12: buy string for the kite"]
    assert place(page).locator(".pl-card.open").count() == 0
    expect(icon).to_have_count(1)  # it says Copy again
    place(page).locator("#pile-12 .pl-head").tap()  # open, its own Copy is there
    expect(place(page).locator("#pile-12 .pl-copy")).to_have_count(0)


def test_copy_all_takes_what_is_shown(served):
    page = ready(served())
    page.evaluate(COPIES)
    button = place(page).locator(".pl-findrow .btn")
    expect(button).to_have_text("Copy all (3)")
    button.tap()
    button.tap()  # twice at once: it still goes back to its own words
    expect(button).to_have_text("Copy all (3)")
    served.board.pile["items"].pop(0)
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(button).to_have_text("Copy all (2)")
    button.tap()
    texts = [
        "Pile item 7: fix the reading lamp",
        "Pile item 15: try the green tea",
    ]
    assert page.evaluate("window.copied.at(-1)") == "\n—\n\n".join(texts)
    _search(page, "lamp")
    expect(button).to_be_hidden()  # one card has its own Copy


def test_a_pile_of_one_has_no_search(served):
    served.board.pile["items"] = _items()[:1]
    page = ready(served())
    expect(page.locator("#pl-q")).to_have_count(0)


@pytest.mark.parametrize("width", [320, 390])
def test_the_search_row_fits_and_the_list_starts_high(served, width):
    page = ready(served("?back=/home/&from=Home"))
    page.set_viewport_size({"width": width, "height": 844})
    page.wait_for_timeout(100)
    row = [page.locator(s).bounding_box() for s in ("#pl-q", ".pl-findrow .btn")]
    assert row[0]["y"] == row[1]["y"] and row[1]["x"] + row[1]["width"] <= width - 16
    assert min(b["height"] for b in row) >= TARGET
    room = """() => { const q = document.getElementById('pl-q'), s = getComputedStyle(q), c = document.createElement('canvas').getContext('2d');
        c.font = `${s.fontWeight} ${s.fontSize} ${s.fontFamily}`;
        return [q.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight) - c.measureText(q.placeholder).width, parseFloat(s.fontSize)] }"""
    spare, size = page.evaluate(room)
    assert spare >= 0 and size >= 16  # under 16 px, iOS zooms into the field
    assert page.evaluate("document.documentElement.scrollWidth") == width
    assert place(page).locator(".pl-card").first.bounding_box()["y"] < 844 * 0.3


def test_what_is_added_or_edited_during_a_search_stays_in_sight(served):
    page = ready(served())
    _search(page, "lamp")
    place(page).locator(".pl-capture textarea").fill("call the plumber")
    place(page).get_by_role("button", name="Add", exact=True).tap()
    expect(place(page).locator(".pl-card.new")).to_contain_text("call the plumber")
    place(page).locator("#pile-7 .pl-head").tap()
    place(page).get_by_role("button", name="Edit", exact=True).tap()
    place(page).locator("#pile-7 textarea").fill("fix the light")
    place(page).get_by_role("button", name="Save").tap()
    expect(place(page).locator("#pile-7")).to_contain_text("fix the light")
    # a new search is a new question
    _search(page, "tea")
    assert _cards(page) == [15]
    expect(place(page).locator(".pl-card.new")).to_have_count(0)


def test_a_new_capture_counts_among_what_a_search_finds(served):
    page = ready(served())
    place(page).locator(".pl-capture textarea").fill("a zebra crossing")
    place(page).get_by_role("button", name="Add", exact=True).tap()
    _search(page, "zebra")
    said = place(page).locator(".pl-found [role=status]")
    expect(said).to_have_text("1 of 4 match")
    _search(page, "tea")
    expect(place(page).locator(".pl-card.new")).to_have_count(0)


def test_before_the_first_read_a_search_says_nothing(served):
    served.board.status = 401
    page = served("#q=zzz")
    expect(place(page).locator(".ap-warn")).to_contain_text("you are signed out")
    assert place(page).locator(".pl-found [role=status]").inner_text() == ""


def test_an_items_link_finds_it_and_long_or_broken_words_do_no_harm(served):
    page = ready(served())
    repo = served.board.pile["repo"]
    _search(page, f"https://github.com/{repo}/issues/12")
    assert _cards(page) == [12]
    page.evaluate(
        "location.hash = 'q=' + encodeURIComponent('a'.repeat(199) + '\\u{1F600}b')"
    )
    page.wait_for_function("document.getElementById('pl-q').value.length > 190")
    place(page).locator(".pl-clear").tap()
    _search(page, "tea")
    assert page.locator("#pl-q").get_attribute("maxlength") == "200"
    page.evaluate("location.hash = ''")
    page.wait_for_function("document.getElementById('pl-q').value === ''")
    assert _cards(page) == [7, 12, 15]
    place(page).locator("#pile-7 .pl-head").tap()
    expect(place(page).locator("#pile-7 .pl-head")).to_have_attribute("aria-expanded", "true")  # fmt: skip


def test_a_batch_drop_reaches_the_hidden_picks_with_their_own_words(served):
    page = ready(served())
    place(page).get_by_role("button", name="Select", exact=True).tap()
    place(page).locator("#pile-7 .pl-head").tap()
    place(page).locator("#pile-12 .pl-head").tap()
    _search(page, "tea")
    expect(place(page).locator(".pl-findrow .btn")).to_be_hidden()  # Copy is the bar's
    place(page).get_by_role("button", name="Drop 2").tap()
    place(page).get_by_role("button", name="Done already").tap()
    expect(place(page).locator(".pl-removed")).to_have_count(1)
    said = {e["task_id"]: json.dumps(e) for e in served.board.written}
    assert sorted(said) == ["pile:12", "pile:7"]
    assert "buy string" in said["pile:12"] and "reading lamp" in said["pile:7"]


def test_a_copy_after_an_edit_has_the_new_words(served):
    page = ready(served())
    page.evaluate(COPIES)
    place(page).locator("#pile-7 .pl-head").tap()
    place(page).get_by_role("button", name="Edit", exact=True).tap()
    place(page).locator("#pile-7 textarea").fill("fix the light $& now")
    place(page).get_by_role("button", name="Save").tap()
    place(page).locator("#pile-7 .pl-head").tap()
    place(page).get_by_role("button", name="Copy #7 for a session").tap()
    assert "fix the light $& now" in page.evaluate("window.copied.at(-1)")


def test_a_copy_that_fails_says_so_on_the_card(served):
    page = ready(served())
    page.evaluate(
        "Object.defineProperty(navigator, 'clipboard', { value: undefined });"
        "document.execCommand = () => false"
    )
    place(page).get_by_role("button", name="Copy #12 for a session").tap()
    expect(place(page).get_by_role("button", name="Could not copy #12")).to_be_visible()


# -- an address of an item that is gone, a finger, and rules no test held (#536) --


def test_an_address_of_an_item_not_in_the_list_says_so(served):
    page = ready(served("#77"))
    lost = place(page).locator(".pl-lost")
    expect(lost).to_contain_text("#77 is not in this list, written at ")
    assert "held back" not in lost.inner_text()
    href = lost.get_by_role("link", name="See it on GitHub").get_attribute("href")
    assert href == "https://github.com/someone/inbox/issues/77"
    assert lost.get_by_role("link").bounding_box()["height"] >= TARGET
    place(page).locator("#pile-7 .pl-head").tap()
    assert lost.count() == 0  # an item opened since answers the question
    assert page.evaluate("location.hash") == "#7"  # and the address follows it
    page.evaluate("location.hash = '#12'")
    expect(place(page).locator("#pile-12.open")).to_be_visible()
    assert lost.count() == 0


def test_the_line_claims_no_more_than_the_page_knows(served):
    served.board.pile["held"] = 1
    page = ready(served("#77"))
    expect(place(page).locator(".pl-lost")).to_contain_text("may be held back")
    served.board.pile = {"items": [], "held": 0, "repo": None}  # the pile turned off
    page = served("#77")
    expect(place(page)).to_contain_text("does not list the pile")
    assert place(page).locator(".pl-lost").count() == 0


def test_an_item_that_arrives_later_is_brought_into_view(served):
    page = ready(served("#77"))
    expect(place(page).locator(".pl-lost")).to_be_visible()
    more = [{**_items()[0], "number": 100 + i} for i in range(20)]
    late = {**_items()[0], "number": 77}
    served.board.pile = {**served.board.pile, "items": [*more, late]}
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    card = place(page).locator("#pile-77.open")
    expect(card).to_be_in_viewport()
    # an address followed from down there brings its line into view
    page.evaluate("location.hash = '#5'")
    expect(place(page).locator(".pl-lost")).to_be_in_viewport()


def _again(page):
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_timeout(300)


def test_a_reading_never_pulls_the_page_from_where_it_is_read(served):
    many = [{**_items()[0], "number": 100 + i} for i in range(20)]
    served.board.pile = {**served.board.pile, "items": [*_items(), *many]}
    page = ready(served("#12"))
    page.evaluate("scrollTo(0, 1000)")
    here = page.evaluate("scrollY")
    served.board.pile = {**served.board.pile, "items": many}
    _again(page)
    expect(place(page).locator(".pl-lost")).to_have_count(1)  # said, not shown off
    assert place(page).locator("#pile-12").count() == 0 and here > 500
    assert page.evaluate("scrollY") > 500
    # nor a failed reading, nor an item that arrives after words were typed
    page.evaluate("location.hash = '#300'")
    page.wait_for_timeout(200)
    page.evaluate("scrollTo(0, 1000)")
    page.route("**/pile.json", lambda route: route.abort())
    _again(page)
    page.unroute("**/pile.json")
    _again(page)
    assert page.evaluate("scrollY") > 500
    page.locator("#pl-capture").fill("water the plants")
    late = {**_items()[0], "number": 300}
    served.board.pile = {**served.board.pile, "items": [*many, late]}
    _again(page)
    place(page).get_by_role("button", name="Add", exact=True).tap()
    expect(place(page).locator("#pile-300")).to_have_count(1)
    expect(place(page).locator(".pl-card.new")).to_be_in_viewport()


def test_the_page_draws_again_after_any_order_of_two_fingers(served):
    page = ready(served())
    page.evaluate("""() => { const f = (type, id, first) => dispatchEvent(new PointerEvent(type,
        {pointerType: 'touch', pointerId: id, isPrimary: first}));
      f('pointerdown', 1, true); f('pointerdown', 2, false); f('pointerup', 1, true);
      f('pointerdown', 3, false); f('pointerup', 3, false); f('pointerup', 2, false) }""")
    served.board.pile = {**served.board.pile, "items": _items()[:1]}
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(place(page).locator(".pl-card")).to_have_count(1)


def test_an_address_of_an_item_removed_today_points_at_its_undo(served):
    page = ready(served())
    place(page).locator("#pile-7 .pl-head").tap()
    place(page).get_by_role("button", name="Delete").tap()
    page.evaluate("location.hash = '#7'")
    lost = place(page).locator(".pl-lost")
    expect(lost).to_contain_text("see “Removed today”")
    place(page).get_by_role("button", name="Select", exact=True).tap()
    assert lost.count() == 0  # what it points at is not shown while selecting


def test_a_delete_of_the_item_the_address_named_is_not_news(served):
    page = ready(served("#12"))
    place(page).get_by_role("button", name="Select", exact=True).tap()
    place(page).locator("#pile-12 .pl-head").tap()
    place(page).get_by_role("button", name="Delete").tap()
    expect(place(page).locator("#pile-12")).to_have_count(0)
    assert place(page).locator(".pl-lost").count() == 0


def test_a_list_that_moves_under_a_finger_waits_for_the_tap(served):
    """The oldest item goes while a finger is on the second one's Copy: the tap is still
    the second one's, and the list is drawn again after it."""
    page = ready(served())
    page.evaluate(COPIES)
    second = place(page).locator("#pile-12 .pl-copy").bounding_box()
    at = {"x": second["x"] + 10, "y": second["y"] + 10}
    touch = page.context.new_cdp_session(page)
    touch.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [at]})
    served.board.pile = {**served.board.pile, "items": _items()[:1] + _items()[2:]}
    with page.expect_response("**/pile.json"):
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_timeout(300)
    assert place(page).locator("#pile-7").count() == 1  # not redrawn under the finger
    touch.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    expect(place(page).locator("#pile-7")).to_have_count(0)
    got = page.evaluate("copied.concat([])") or [page.evaluate("navigator.clipboard.readText()")]  # fmt: skip
    assert got == [
        "Pile item 12: buy string for the kite"
    ]  # the tap was the second one's
    # a finger that leaves without a tap holds nothing up for long
    page.evaluate("dispatchEvent(new PointerEvent('pointerdown', {pointerType: 'pen', pointerId: 9, isPrimary: true}))")  # fmt: skip
    page.evaluate("dispatchEvent(new PointerEvent('pointerup', {pointerType: 'pen', pointerId: 9, isPrimary: true}))")  # fmt: skip
    served.board.pile = {**served.board.pile, "items": _items()}
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(place(page).locator("#pile-7")).to_have_count(1)


def test_an_empty_edit_is_refused_and_says_so(served):
    page = ready(served("#7"))
    place(page).get_by_role("button", name="Edit").tap()
    place(page).locator("textarea#pl-edit-7").fill("  ")
    place(page).get_by_role("button", name="Save").tap()
    expect(place(page).locator("#pl-said")).to_contain_text("cannot be empty")
    assert served.board.written == [] and page.locator("#pl-edit-7").count() == 1


def test_the_words_of_an_edit_that_failed_can_be_copied(served):
    page = ready(served("#7"))
    page.evaluate(COPIES)
    place(page).get_by_role("button", name="Edit").tap()
    place(page).locator("textarea#pl-edit-7").fill("the lamp needs a bulb")
    place(page).get_by_role("button", name="Save").tap()
    page.wait_for_timeout(200)
    (sent,) = served.board.written
    served.board.receipts[sent["id"]] = {"status": "failed", "at": _now(), "result": {"error": "changed since"}}  # fmt: skip
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    expect(place(page).locator("#pile-7 .pl-mark.failed")).to_have_count(1)
    place(page).get_by_role("button", name="Edit", exact=True).tap()
    place(page).get_by_role("button", name="Copy my unsaved words").tap()
    page.wait_for_timeout(200)
    copied = page.evaluate("copied.concat([])")
    if not copied:  # through the clipboard, not the old way
        copied = [page.evaluate("navigator.clipboard.readText()")]
    assert copied == ["the lamp needs a bulb"]


def test_a_capture_can_be_taken_back_while_it_waits(served):
    page = ready(served())
    page.locator("#pl-capture").fill("water the plants")
    place(page).get_by_role("button", name="Add", exact=True).tap()
    place(page).get_by_role("button", name="Take back").tap()
    expect(place(page).locator(".pl-card.new")).to_have_count(0)
    page.wait_for_timeout(200)
    capture, undo = served.board.written
    assert (undo["action"], undo["undoes"]) == ("undo", capture["id"])


@pytest.mark.parametrize("held, said", [(1, "1 item is"), (3, "3 items are")])
def test_the_items_held_back_are_counted(served, held, said):
    served.board.pile["held"] = held
    page = ready(served())
    expect(place(page)).to_contain_text(said + " not shown here because it looks like")


def test_no_repaint_while_words_are_typed(served):
    page = ready(served())
    box = page.locator("#pl-capture")
    box.tap()
    page.keyboard.type("water the")
    served.board.pile = {**served.board.pile, "items": _items()[:1]}
    with page.expect_response("**/pile.json"):
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_timeout(200)
    page.keyboard.type(" plants")
    assert box.input_value() == "water the plants"
    assert len(_cards(page)) == 3  # the new list waits
    box.blur()
    expect(place(page).locator(".pl-card")).to_have_count(1)


def test_a_write_the_store_refuses_is_marked_as_failed(served):
    page = ready(served("#7"))
    page.route("**/board-store/outbox/*", lambda route: route.fulfill(status=413))
    place(page).get_by_role("button", name="Edit").tap()
    place(page).locator("textarea#pl-edit-7").fill("too much")
    place(page).get_by_role("button", name="Save").tap()
    mark = place(page).locator("#pile-7 .pl-mark.failed")
    expect(mark).to_have_count(1)
    assert "the store refused it" in mark.get_attribute("aria-label")
