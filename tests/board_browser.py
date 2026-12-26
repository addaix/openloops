"""The phone board in a real browser: a made-up board, served from memory, and one finger.

Not a test module: ``test_board_sheets`` and the other browser tests of the board import
it. Every request the page makes is answered here (no network), with invented tasks. The
page is the shipped template, wrapped as a self-hosted board serves it
(:func:`openloops.board.as_document`).
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from openloops import facets
from openloops.board import as_document, board_dir

ORIGIN = "http://board.test"
PHONE = {"width": 390, "height": 844}


def a_task(n: int, **more) -> dict:
    """An invented task, as a line of ``tasks.json``."""
    task = {
        "id": f"o/r#{n}",
        "org": "o",
        "repo": "r",
        "url": f"https://github.com/o/r/issues/{n}",
        "kind": "issue",
        "title": f"Task {n}",
        "ask": f"Do thing {n}",
        "tier": "tap",
        "minutes": 5,
        "status": "open",
        "created": "2026-11-01",
        "blocked_by": [],
        **more,
    }
    return {"facets": facets.task_facets(task), **task}


class FakeBoard:
    """The board's files and store, in memory: what the page reads and what it wrote."""

    def __init__(self, tasks, *, read_only_orgs=(), pile=None, poll_ms=60_000):
        self.files = {
            "tasks.json": tasks,
            "runs.json": [],
            "board.json": {
                "session": "a-session",
                "read_only_orgs": list(read_only_orgs),
                "facets": facets.families_payload(),
                "store": {
                    "kind": "http",
                    "api": "../board-store",
                    "poll_ms": poll_ms,
                },
            },
            "pile.json": pile,
        }
        now = datetime.now(timezone.utc).isoformat()
        self.docs = {"outbox": {}, "receipts": {}, "drafts": {}, "questions": {}}
        self.docs["meta"] = {"receiver": {"at": now}}

    @property
    def events(self) -> list[dict]:
        """What the page wrote, oldest first."""
        return [self.docs["outbox"][k] for k in sorted(self.docs["outbox"])]

    def handle(self, route):
        path = re.sub(r"[?#].*", "", route.request.url)[len(ORIGIN) :]
        if path == "/board/":
            page = (board_dir() / "index.html").read_text(encoding="utf-8")
            return route.fulfill(content_type="text/html", body=as_document(page))
        if path == "/board/kit.html":
            return route.fulfill(content_type="text/html", body="<p>kit</p>")
        name = path.removeprefix("/board/")
        if self.files.get(name) is not None:
            return self._json(route, self.files[name])
        listing = re.fullmatch(r"/board-store/(\w+)", path)
        if listing and listing.group(1) in self.docs:
            docs = self.docs[listing.group(1)]
            return self._json(
                route, {"docs": [{"id": k, "data": v} for k, v in docs.items()]}
            )
        one = re.fullmatch(r"/board-store/(\w+)/([^/]+)", path)
        if one and route.request.method == "PUT":
            body = json.loads(route.request.post_data or "{}")
            self.docs[one.group(1)][one.group(2)] = body
            return self._json(route, {"created": True})
        return route.fulfill(status=404, body="")

    @staticmethod
    def _json(route, body):
        route.fulfill(content_type="application/json", body=json.dumps(body))


def open_board(context, board: FakeBoard, address: str = "#tasks"):
    """A page of ``context`` with the board open and its store read."""
    page = context.new_page()
    page.errors = []
    page.on("pageerror", lambda exc: page.errors.append(str(exc)))
    page.route("**/*", lambda route: route.abort())  # no request leaves
    page.route(ORIGIN + "/**", board.handle)
    page.goto(ORIGIN + "/board/" + address)
    page.wait_for_function("server.loaded")
    return page


def drag(page, start, end, *, steps: int = 12, step_ms: int = 16, during=None):
    """Drag one finger, with Chromium's own touch input (scrolling included).

    ``during`` is called with the finger still down; its answer is returned.
    """
    cdp = page.context.new_cdp_session(page)

    def send(kind, *points):
        touches = [{"x": x, "y": y} for x, y in points]
        cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": touches})

    send("touchStart", start)
    for i in range(1, steps + 1):
        x, y = (a + (b - a) * i / steps for a, b in zip(start, end))
        send("touchMove", (x, y))
        page.wait_for_timeout(step_ms)
    seen = during() if during else None
    send("touchEnd")
    cdp.detach()
    return seen
