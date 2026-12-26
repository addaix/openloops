# openloops.plan_approval

Approve or decline a run plan from its page (#254, option C): a one-shot loopback server.

`ol runbook-issue --page` at a terminal, where a browser can show a page, serves the plan
from [`ApprovalServer`](#openloops.plan_approval.ApprovalServer) and opens it; [`confirm_on_page()`](#openloops.plan_approval.confirm_on_page) then waits for the first
answer, from the page’s Approve or Decline, or from a line typed in the terminal (which
still counts, so a page that never loads costs nothing). No answer in time declines.

What can answer, and why nothing else can:

- the server listens on `127.0.0.1` only, on a port the system picks, and serves one
  plan;
- every path carries a one-time token of 256 bits (`TOKEN_BYTES`), compared in
  constant time; a request without it gets 404, so another local process or a web page
  that finds the port learns nothing and changes nothing;
- the answer is a `POST` of the page’s own form: `Host` must be `127.0.0.1:<port>`
  (a DNS-rebinding page sends its own name), `Origin` must be the page’s own origin
  (a browser always sends it on a form post; a missing or `null` one is refused),
  `Sec-Fetch-Site`, when sent, must be `same-origin`, the body must be a small form;
- the answer carries the hash of the plan the page shows, and the run that follows
  approves the plan on disk by its full hash (ADR-018): a plan changed since it was shown
  is refused, whichever surface said yes;
- a `GET` changes nothing; the first answer wins and every later one gets 409; the
  server stops when the question ends.

Responses forbid framing and caching; the referrer policy is `same-origin` because a
`no-referrer` page makes a browser post `Origin: null`, which is refused (found in
Chromium, WebKit and Firefox). The token never reaches a process’s arguments: the browser
is opened on a 0600 launcher file that redirects to the page, the way Jupyter does it. When
the question ends the file loses the token and becomes a page that says it has expired and
how to get a new one ([`openloops.plan_page.ended_page()`](openloops.plan_page.html.md#openloops.plan_page.ended_page)), since a browser may load it
late, or again; a run never touches the file once another run of the same plan has taken
it. (A tab already on the served page shows the note as long as it stays loaded: reloaded
after the command has ended, it can only get the browser’s own connection error.) A
dropped connection prints nothing; anything typed in the terminal while the page
answered is discarded, so it cannot answer the first step’s own prompt. So is anything
typed before the question was asked (an Enter pressed during the review used to decline at
once, and the browser found no file). An Enter alone is not an answer; any other text but
a yes declines.

Two scripts, each allowed by its response’s nonce: the page’s own asks `GET .../state`
(200 and `open` while the question is open, else 410) and swaps the buttons for the same “expired”
note when nobody listens any more; it sends no answer by itself. The “answered” page has
one line, `window.close()`, which browsers honour only for a tab a script opened, so it
says to go back to the terminal either way.

This module opens a network socket: nothing in the core imports it; `__main__` loads it
only for `--page` at a terminal.

### Module Attributes

| [`DFLT_TIMEOUT_S`](#openloops.plan_approval.DFLT_TIMEOUT_S)   | How long the question waits for an answer before it declines (seconds).   |
|-------------------------------------------------------------------|---------------------------------------------------------------------------|

### Functions

| [`confirm_on_page`](#openloops.plan_approval.confirm_on_page)(row, \*, what[, timeout, ...])   | Serve *row*'s page with Approve and Decline, open it, and wait for the first answer: the page's, or a line typed here (`yes` approves, an Enter alone is asked again, anything else declines; what was typed before the question is dropped).   |
|---------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|

### Classes

| [`ApprovalServer`](#openloops.plan_approval.ApprovalServer)(row, \*[, host])   | One plan's page and its one answer, on `127.0.0.1` (a context manager).   |
|------------------------------------------------------------------------------------|---------------------------------------------------------------------------|

### *class* openloops.plan_approval.ApprovalServer(row, `*`, host='127.0.0.1')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One plan’s page and its one answer, on `127.0.0.1` (a context manager).

`url` is the page (with its one-time token), `decision` is `None` until the
first answer (`"approve"` or `"decline"`), `via` says who gave it
(`"page"`, `"terminal"` or `"timeout"`), [`answer()`](#openloops.plan_approval.ApprovalServer.answer) records one from
elsewhere (the first wins), [`wait()`](#openloops.plan_approval.ApprovalServer.wait) waits for it.

#### answer(decision, `*`, via, leave=(), reason='')

Record *decision* if the question is still open; True if it was the first.
*leave*: the tasks (their keys) that are left out of what is approved.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### close()

Stop listening (idempotent).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### wait(timeout)

Wait up to *timeout* seconds for an answer; True once there is one.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### *property* waiting *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

Is the question still open? Not once it is answered, nor once the server is
closed: a connection a browser opened ahead of time outlives the listening.

### openloops.plan_approval.DFLT_TIMEOUT_S *= 600*

How long the question waits for an answer before it declines (seconds).

### openloops.plan_approval.confirm_on_page(row, \*, what, timeout=600, opener=None, read_ready=<function \_stdin_ready>, read_line=<function \_stdin_line>, flush=<function flush_stdin>, drop_typed_ahead=<function flush_stdin>, say=<built-in function print>, pages_dir=None, poll=0.2)

Serve *row*’s page with Approve and Decline, open it, and wait for the first
answer: the page’s, or a line typed here (`yes` approves, an Enter alone is
asked again, anything else declines; what was typed before the question is dropped). No answer within *timeout* seconds declines. *row* may carry `page_line`,
the command that opens a new page, for the page to give once it has expired. Returns `(approved, via)`, *via* being
`"page"`, `"terminal"` or `"timeout"`: a `confirm=` strategy of
`ol runbook-issue`. Raises `OSError` when no server can listen (the caller asks in
the terminal instead). Its `leave` names the tasks of a batch that are left out:
approved on the page, the yes is to the rest; typed here (`leave out 12 34`), it is
no yes yet.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
