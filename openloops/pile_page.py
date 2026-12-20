"""The Pile app: one page for the owner's captures, served beside the phone board.

The page reads the board's ``pile.json`` and store and writes the board's own Pile-tab
events (ADR-023), so it needs no server of its own: :func:`openloops.board_server.mk_app`
hands it out at ``pile/``, next to ``board/`` and ``board-store/``, and every request the
page makes is relative to that, on its own origin. The pile's state rules are the board
page's own (:func:`openloops.board.pile_kit`), inlined, so this page, the board's Pile tab
and any other page that shows the pile agree on every item.

>>> html = render()
>>> html.startswith("<!doctype html>") and "olPileKit" in html and "__" not in html.split("<body>")[1][:200]
True
"""

from __future__ import annotations

import json
from functools import lru_cache
from importlib.resources import files
from typing import Any

DFLT_POLL_SECONDS = 20
#: Minutes after which the receiver's last check reads as "it may be asleep". The board
#: page has its own (``RECEIVER_STALE_MIN``); a caller can pass the same figure.
DFLT_RECEIVER_STALE_MINUTES = 15
#: The headers of the page: never cached, and framed only by this site's own pages (the
#: app's shell at ``/pile/``), unlike the board, which no page may frame.
PAGE_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "frame-ancestors 'self'",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
}


def _asset(name: str) -> str:
    return (files("openloops") / "data" / "pile" / name).read_text(encoding="utf-8")


def _inline(text: str, *, where: str, tag: str = "script") -> str:
    """Text that will sit inside a ``<script>`` or ``<style>`` element: it may not close it."""
    if ("</" + tag) in text.lower():
        raise ValueError(f"{where} holds '</{tag}': it would end its element early")
    return text


@lru_cache(maxsize=8)
def render(
    *,
    api: str = "../",
    poll: int = DFLT_POLL_SECONDS,
    receiver_stale_minutes: int = DFLT_RECEIVER_STALE_MINUTES,
) -> str:
    """The Pile page, whole: one HTML document that fetches nothing from elsewhere.

    ``api`` is where the board's ``board/`` and ``board-store/`` are, relative to the page
    (default: the folder above it, as :func:`openloops.board_server.mk_app` serves it).
    """
    from openloops.board import pile_kit
    from openloops.dashboard import CSS as dashboard_css

    if not isinstance(poll, int) or poll < 5:
        raise ValueError(f"poll is whole seconds, at least 5: {poll!r}")
    kit = pile_kit()
    config: dict[str, Any] = {
        "api": api,
        "schema": kit["schema"],
        "poll": poll,
        "receiver_stale_minutes": receiver_stale_minutes,
    }
    parts = {
        "__DASHBOARD_CSS__": _inline(
            dashboard_css, where="the dashboard's CSS", tag="style"
        ),
        "__UNDO_CSS__": _inline(
            _asset("undo-toast.css"), where="undo-toast.css", tag="style"
        ),
        "__PILE_CSS__": _inline(_asset("pile.css"), where="pile.css", tag="style"),
        "__CONFIG__": json.dumps(config).replace("</", "<\\/"),
        "__KIT_NAMES__": ", ".join(kit["names"]),
        "__KIT__": _inline(kit["script"], where="the board's pile kit"),
        "__UNDO_JS__": _inline(
            _asset("undo-toast.global.js"), where="undo-toast.global.js"
        ),
        "__PILE_JS__": _inline(_asset("pile.js"), where="pile.js"),
    }
    page = _asset("index.html")
    for (
        mark,
        text,
    ) in parts.items():  # one pass each, in this order: no part holds a mark
        page = page.replace(mark, text, 1)
    return page


__all__ = ["render", "PAGE_HEADERS", "DFLT_POLL_SECONDS"]
