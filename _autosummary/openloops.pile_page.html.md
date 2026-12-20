# openloops.pile_page

The Pile app: one page for the owner’s captures, served beside the phone board.

The page reads the board’s `pile.json` and store and writes the board’s own Pile-tab
events (ADR-023), so it needs no server of its own: [`openloops.board_server.mk_app()`](openloops.board_server.html.md#openloops.board_server.mk_app)
hands it out at `pile/`, next to `board/` and `board-store/`, and every request the
page makes is relative to that, on its own origin. The pile’s state rules are the board
page’s own ([`openloops.board.pile_kit()`](openloops.board.html.md#openloops.board.pile_kit)), inlined, so this page, the board’s Pile tab
and any other page that shows the pile agree on every item.

```pycon
>>> html = render()
>>> html.startswith("<!doctype html>") and "olPileKit" in html and "__" not in html.split("<body>")[1][:200]
True
```

### Module Attributes

| [`PAGE_HEADERS`](#openloops.pile_page.PAGE_HEADERS)   | never cached, and framed only by this site's own pages (the app's shell at `/pile/`), unlike the board, which no page may frame.   |
|-----------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------|

### Functions

| [`render`](#openloops.pile_page.render)(\*[, api, poll, receiver_stale_minutes])   | The Pile page, whole: one HTML document that fetches nothing from elsewhere.   |
|----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------|

### openloops.pile_page.PAGE_HEADERS *= {'Cache-Control': 'no-store', 'Content-Security-Policy': "frame-ancestors 'self'", 'Referrer-Policy': 'same-origin', 'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'SAMEORIGIN'}*

never cached, and framed only by this site’s own pages (the
app’s shell at `/pile/`), unlike the board, which no page may frame.

* **Type:**
  The headers of the page

### openloops.pile_page.render(`*`, api='../', poll=20, receiver_stale_minutes=15)

The Pile page, whole: one HTML document that fetches nothing from elsewhere.

`api` is where the board’s `board/` and `board-store/` are, relative to the page
(default: the folder above it, as [`openloops.board_server.mk_app()`](openloops.board_server.html.md#openloops.board_server.mk_app) serves it).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
