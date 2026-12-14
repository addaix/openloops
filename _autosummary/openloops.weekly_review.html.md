# openloops.weekly_review

The weekly review, built on a schedule and delivered (#387): one page, one notice.

[`deliver_review()`](#openloops.weekly_review.deliver_review) builds the packet ([`openloops.needs_me.review_packet()`](openloops.needs_me.html.md#openloops.needs_me.review_packet): what
needs you, ranked, and the method’s review of your reminders), then:

1. keeps it: `<data dir>/reviews/<date>.html` and `.json` (owner-only);
2. puts it on the board: `needs-me.json` in the board’s folder, so the board’s Needs me
   view shows the same rows (the board’s refresh publishes it to its host);
3. publishes the page through `publish` (a seam: by default the command named in the
   settings file’s `review.publish`, a template with `{path}`, e.g. a document
   publisher that prints a link; none set, nothing is published beyond the board);
4. sends one notice through the reminder runner: a reminder loop due now, “Weekly
   review: N need you”, with the page’s link when there is one. Marking it done is the
   review done; left open, it comes back like any reminder (#389). One per ISO week.

Nothing imports this module but the CLI and `tools`: it writes files and, through the
reminder runner, reaches the delivery channel. [`render_html()`](#openloops.weekly_review.render_html) is pure.

### Module Attributes

| [`DFLT_LIMIT`](#openloops.weekly_review.DFLT_LIMIT)   | Rows the packet's page lists (the rest are counted).   |
|---------------------------------------------------------------|--------------------------------------------------------|

### Functions

| [`render_html`](#openloops.weekly_review.render_html)(packet, \*[, limit])             | One script-free page for a packet (or a bare [`openloops.needs_me.needs_me()`](openloops.needs_me.html.md#openloops.needs_me.needs_me) result): the ranked rows by tier, then the reminders' review sections.   |
|-----------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`review_settings`](#openloops.weekly_review.review_settings)(\*[, path])                  | The `review` section of the openloops settings file (`{}` when absent).                                                                                                                                                          |
| [`reviews_dir`](#openloops.weekly_review.reviews_dir)()                                | Where packets are kept: `reviews/` beside the digests and loops.                                                                                                                                                                 |
| [`command_publisher`](#openloops.weekly_review.command_publisher)(template, \*[, timeout])   | A publisher that runs `template` (`{path}` replaced, quoted) and returns the first `https://` link it prints, or `None`.                                                                                                         |
| [`deliver_review`](#openloops.weekly_review.deliver_review)(\*[, packet, board_dir, ...]) | Build, keep, put on the board, publish and announce the weekly review.                                                                                                                                                           |
| [`last_review`](#openloops.weekly_review.last_review)(\*[, out_dir])                   | The date of the last packet kept (`YYYY-MM-DD`), or `None`.                                                                                                                                                                      |

### openloops.weekly_review.DFLT_LIMIT *= 40*

Rows the packet’s page lists (the rest are counted).

### openloops.weekly_review.command_publisher(template, `*`, timeout=120)

A publisher that runs `template` (`{path}` replaced, quoted) and returns the
first `https://` link it prints, or `None`. A non-zero exit raises.

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)]

### openloops.weekly_review.deliver_review(`*`, packet=None, board_dir=None, out_dir=None, publish=None, notify=None, settings=None, now=None)

Build, keep, put on the board, publish and announce the weekly review.

Each seam has a working default: `packet` ([`openloops.needs_me.review_packet()`](openloops.needs_me.html.md#openloops.needs_me.review_packet)),
`board_dir` (the board’s folder, when it exists), `out_dir` ([`reviews_dir()`](#openloops.weekly_review.reviews_dir)),
`publish` (the settings’ `review.publish` command, else none), `notify`
([`openloops.remind.remind()`](openloops.remind.html.md#openloops.remind.remind), a reminder due now, keyed by the ISO week so a
second run in the same week sends nothing new), `settings`
([`review_settings()`](#openloops.weekly_review.review_settings)). A failed publish is reported and the notice still goes,
naming the board instead. Returns what was done, for a scheduler’s log.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.weekly_review.last_review(`*`, out_dir=None)

The date of the last packet kept (`YYYY-MM-DD`), or `None`.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.weekly_review.render_html(packet, `*`, limit=40)

One script-free page for a packet (or a bare [`openloops.needs_me.needs_me()`](openloops.needs_me.html.md#openloops.needs_me.needs_me)
result): the ranked rows by tier, then the reminders’ review sections. Every value
is escaped; the page loads nothing (CSP `default-src 'none'`).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.weekly_review.review_settings(`*`, path=None)

The `review` section of the openloops settings file (`{}` when absent).

Keys: `publish` (a command template with `{path}`), `link` (a page to name in
the notice when nothing is published, such as the board’s address), `limit`.
An unreadable file is an error, never a silent default.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.weekly_review.reviews_dir()

Where packets are kept: `reviews/` beside the digests and loops.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)
