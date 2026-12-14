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
is opened on a 0600 launcher file that redirects to the page, the way Jupyter does it, and
the file is removed when the question ends. A dropped connection prints nothing; anything
typed in the terminal while the page answered is discarded, so it cannot answer the first
step’s own prompt. The page itself has no script; the
“answered” page has one nonced line, `window.close()`, which browsers honour only for a
tab a script opened, so it says to go back to the terminal either way.

This module opens a network socket: nothing in the core imports it; `__main__` loads it
only for `--page` at a terminal.

### Module Attributes

| [`DFLT_TIMEOUT_S`](#openloops.plan_approval.DFLT_TIMEOUT_S)   | How long the question waits for an answer before it declines (seconds).   |
|-------------------------------------------------------------------|---------------------------------------------------------------------------|

### Functions

| [`confirm_on_page`](#openloops.plan_approval.confirm_on_page)(row, \*, what[, timeout, ...])   | Serve *row*'s page with Approve and Decline, open it, and wait for the first answer: the page's, or a line typed here (`yes` approves, anything else declines).   |
|---------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------|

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

#### answer(decision, `*`, via)

Record *decision* if nothing answered yet; True if it was the first.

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

### openloops.plan_approval.DFLT_TIMEOUT_S *= 600*

How long the question waits for an answer before it declines (seconds).

### openloops.plan_approval.confirm_on_page(row, \*, what, timeout=600, opener=None, read_ready=<function \_stdin_ready>, read_line=<function \_stdin_line>, flush=<function \_flush_stdin>, say=<built-in function print>, pages_dir=None, poll=0.2)

Serve *row*’s page with Approve and Decline, open it, and wait for the first
answer: the page’s, or a line typed here (`yes` approves, anything else declines).
No answer within *timeout* seconds declines. Returns `(approved, via)`, *via* being
`"page"`, `"terminal"` or `"timeout"`: a `confirm=` strategy of
`ol runbook-issue`. Raises `OSError` when no server can listen (the caller asks in
the terminal instead).

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
