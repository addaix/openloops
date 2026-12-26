"""Approve or decline a run plan from its page (#254, option C): a one-shot loopback server.

``ol runbook-issue --page`` at a terminal, where a browser can show a page, serves the plan
from :class:`ApprovalServer` and opens it; :func:`confirm_on_page` then waits for the first
answer, from the page's Approve or Decline, or from a line typed in the terminal (which
still counts, so a page that never loads costs nothing). No answer in time declines.

What can answer, and why nothing else can:

- the server listens on ``127.0.0.1`` only, on a port the system picks, and serves one
  plan;
- every path carries a one-time token of 256 bits (:data:`TOKEN_BYTES`), compared in
  constant time; a request without it gets 404, so another local process or a web page
  that finds the port learns nothing and changes nothing;
- the answer is a ``POST`` of the page's own form: ``Host`` must be ``127.0.0.1:<port>``
  (a DNS-rebinding page sends its own name), ``Origin`` must be the page's own origin
  (a browser always sends it on a form post; a missing or ``null`` one is refused),
  ``Sec-Fetch-Site``, when sent, must be ``same-origin``, the body must be a small form;
- the answer carries the hash of the plan the page shows, and the run that follows
  approves the plan on disk by its full hash (ADR-018): a plan changed since it was shown
  is refused, whichever surface said yes;
- a ``GET`` changes nothing; the first answer wins and every later one gets 409; the
  server stops when the question ends.

Responses forbid framing and caching; the referrer policy is ``same-origin`` because a
``no-referrer`` page makes a browser post ``Origin: null``, which is refused (found in
Chromium, WebKit and Firefox). The token never reaches a process's arguments: the browser
is opened on a 0600 launcher file that redirects to the page, the way Jupyter does it. When
the question ends the file loses the token and becomes a page that says it has expired and
how to get a new one (:func:`openloops.plan_page.ended_page`), since a browser may load it
late, or again; a run never touches the file once another run of the same plan has taken
it. (A tab already on the served page shows the note as long as it stays loaded: reloaded
after the command has ended, it can only get the browser's own connection error.) A
dropped connection prints nothing; anything typed in the terminal while the page
answered is discarded, so it cannot answer the first step's own prompt. So is anything
typed before the question was asked (an Enter pressed during the review used to decline at
once, and the browser found no file). An Enter alone is not an answer; any other text but
a yes declines.

Two scripts, each allowed by its response's nonce: the page's own asks ``GET .../state``
(200 and ``open`` while the question is open, else 410) and swaps the buttons for the same "expired"
note when nobody listens any more; it sends no answer by itself. The "answered" page has
one line, ``window.close()``, which browsers honour only for a tab a script opened, so it
says to go back to the terminal either way.

This module opens a network socket: nothing in the core imports it; ``__main__`` loads it
only for ``--page`` at a terminal.
"""

from __future__ import annotations

import contextlib
import hmac
import os
import secrets
import select
import signal
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from openloops.leave_out import MAX_REASON, parse_leave_out, tasks_of
from openloops.plan_page import (
    DFLT_PAGES_DIR,
    HASH_SHOWN,
    STATE_OPEN,
    Answer,
    _e,
    approve_phrase,
    ended_page,
    page_file_name,
    plan_page,
    write_private,
)
from openloops.runbook_run import flush_stdin
from openloops.stake_cues import normal_phrase

__all__ = ["ApprovalServer", "confirm_on_page", "DFLT_TIMEOUT_S"]

#: The only address the server listens on.
LOOPBACK = "127.0.0.1"
#: Bytes of randomness in the one-time token (256 bits).
TOKEN_BYTES = 32
#: How long the question waits for an answer before it declines (seconds).
DFLT_TIMEOUT_S = 600
#: The largest answer body accepted (the form sends a few
#: bytes per ticked task, and a short reason).
MAX_BODY = 16384
#: How much of a refused request's body is read and dropped, and for how long (seconds):
#: closing on what is unread resets the connection, and Windows then loses the answer.
MAX_DROPPED = 1 << 20
MAX_DROP_S = 1.0
#: The answers the form can give.
DECISIONS = ("approve", "decline")

_PAGE_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
    "base-uri 'none'; frame-ancestors 'none'"
)
_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "same-origin",  # no-referrer: the form posts Origin: null
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Resource-Policy": "same-origin",
}


#: The form's answer that approves a batch without its ticked tasks.
REST = "rest"
TICK_SOME = "Tick the tasks to leave out: at least one, and not all of them."
TICKED = (
    "Some tasks are ticked to be left out, or a reason to leave some out is written. "
    "Approve them all with none ticked and no reason, or press “Leave out the ticked, "
    "approve the rest”."
)


def _again_page(why: str) -> str:
    """What an answer that says two things gets: nothing was decided, go back."""
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>Not answered yet</title><style>body{font:16px/1.5 system-ui,sans-serif;"
        "margin:0 auto;max-width:36em;padding:24px}@media (prefers-color-scheme:dark)"
        "{body{background:#0e0e10;color:#ededf0}}</style></head><body><main>"
        f"<h1>Not answered yet</h1><p>{_e(why)}</p><p>Nothing was approved. Go back to "
        "the plan and answer again.</p></main></body></html>"
    )


def _answered_page(decision: str, via: str, *, nonce: str, left: int = 0) -> str:
    said = {
        ("approve", "page"): f"Approved, {left} left out" if left else "Approved",
        ("decline", "page"): "Declined",
    }.get((decision, via), "Already answered")
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{_e(said)}</title><style>body{{font:16px/1.5 system-ui,sans-serif;"
        "margin:0;display:grid;place-items:center;min-height:100vh;background:#fbfbfb;"
        "color:#18181b}@media (prefers-color-scheme:dark){body{background:#0e0e10;"
        "color:#ededf0}}</style></head><body><main>"
        f"<h1>{_e(said)}</h1><p>Back to your terminal: it carries on from here. "
        "You can close this tab.</p></main>"
        f'<script nonce="{nonce}">window.close()</script></body></html>'
    )


class _QuietServer(ThreadingHTTPServer):
    """A server that never prints: a dropped or garbled connection (any local process can
    make one, without the token) must not write a traceback over the owner's prompt."""

    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        return


class ApprovalServer:
    """One plan's page and its one answer, on ``127.0.0.1`` (a context manager).

    ``url`` is the page (with its one-time token), ``decision`` is ``None`` until the
    first answer (``"approve"`` or ``"decline"``), ``via`` says who gave it
    (``"page"``, ``"terminal"`` or ``"timeout"``), :meth:`answer` records one from
    elsewhere (the first wins), :meth:`wait` waits for it.
    """

    def __init__(self, row: Mapping[str, Any], *, host: str = LOOPBACK):
        if host != LOOPBACK:
            raise ValueError(f"the approval server listens on {LOOPBACK} only")
        self.row = row
        self.host = host
        self._hash = str(row["hash"])
        self._token = secrets.token_urlsafe(TOKEN_BYTES)
        self._lock = threading.Lock()
        self._answered = threading.Event()
        self.decision: str | None = None
        self.via: str | None = None
        self.leave: tuple[str, ...] = ()
        self.reason = ""
        tasks = tasks_of(row) if "issues" in row else []
        self._keys = {t["key"] for t in tasks}
        self._httpd = _QuietServer((host, 0), self._handler())
        self.port = self._httpd.server_address[1]
        self._path = f"/p/{self._token}"
        self.url = f"http://{host}:{self.port}{self._path}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._closed = False

    def __enter__(self) -> ApprovalServer:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        """Stop listening (idempotent)."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
        if self._thread.is_alive():
            self._httpd.shutdown()
        self._httpd.server_close()

    def answer(
        self, decision: str, *, via: str, leave: Sequence[str] = (), reason: str = ""
    ) -> bool:
        """Record *decision* if the question is still open; True if it was the first.
        *leave*: the tasks (their keys) that are left out of what is approved."""
        if decision not in DECISIONS:
            raise ValueError(f"decision must be one of {DECISIONS}, not {decision!r}")
        with self._lock:
            if self.decision is not None or self._closed:
                return False
            self.decision, self.via = decision, via
            self.leave, self.reason = tuple(leave), reason
        self._answered.set()
        return True

    @property
    def waiting(self) -> bool:
        """Is the question still open? Not once it is answered, nor once the server is
        closed: a connection a browser opened ahead of time outlives the listening."""
        return self.decision is None and not self._closed

    def wait(self, timeout: float | None) -> bool:
        """Wait up to *timeout* seconds for an answer; True once there is one."""
        return self._answered.wait(timeout)

    # -- HTTP -------------------------------------------------------------------------

    def _is(self, path: str, expected: str) -> bool:
        return hmac.compare_digest(path.encode(), expected.encode())

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        server = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "openloops"
            sys_version = ""
            _body_read = 0

            def log_message(self, *args: object) -> None:  # nothing on the terminal
                return

            def _send(self, status: int, body: str = "", *, csp: str = _PAGE_CSP):
                data = body.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Content-Security-Policy", csp)
                for key, value in _HEADERS.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(data)
                self._drop_unread()

            def _drop_unread(self) -> None:
                """Read and drop what is left of the request's body, within bounds."""
                try:
                    said = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    said = 0
                left = min(said - self._body_read, MAX_DROPPED)
                until = time.monotonic() + MAX_DROP_S
                with contextlib.suppress(OSError):
                    self.wfile.flush()
                    while left > 0 and (wait := until - time.monotonic()) > 0:
                        self.connection.settimeout(wait)
                        chunk = self.rfile.read1(min(left, 65536))
                        if not chunk:
                            break
                        left -= len(chunk)

            def _send_answered(self, status: int) -> None:
                if server.via in (None, "timeout"):  # closed, or out of time
                    return self._send(status, ended_page(server.row))
                nonce = secrets.token_urlsafe(16)
                csp = (
                    f"default-src 'none'; style-src 'unsafe-inline'; "
                    f"script-src 'nonce-{nonce}'; form-action 'none'; base-uri 'none'; "
                    "frame-ancestors 'none'"
                )
                page = _answered_page(
                    server.decision or "",
                    server.via or "",
                    nonce=nonce,
                    left=len(server.leave),
                )
                self._send(status, page, csp=csp)

            def _host_ok(self) -> bool:
                return self.headers.get("Host", "") == f"{LOOPBACK}:{server.port}"

            def do_GET(self) -> None:
                if not self._host_ok():
                    return self._send(HTTPStatus.NOT_FOUND)
                if server._is(self.path, server._path + "/state"):
                    if server.waiting:
                        return self._send(HTTPStatus.OK, STATE_OPEN)
                    return self._send(HTTPStatus.GONE)
                if not server._is(self.path, server._path):
                    return self._send(HTTPStatus.NOT_FOUND)
                if not server.waiting:
                    return self._send_answered(HTTPStatus.OK)
                nonce = secrets.token_urlsafe(16)
                page = plan_page(
                    server.row, answer_action=server._path + "/answer", nonce=nonce
                )
                csp = f"{_PAGE_CSP}; script-src 'nonce-{nonce}'; connect-src 'self'"
                return self._send(HTTPStatus.OK, page, csp=csp)

            def do_POST(self) -> None:
                if not server._is(self.path, server._path + "/answer"):
                    return self._send(HTTPStatus.NOT_FOUND)
                if not self._host_ok():
                    return self._send(HTTPStatus.FORBIDDEN)
                if self.headers.get("Origin") != f"http://{LOOPBACK}:{server.port}":
                    return self._send(HTTPStatus.FORBIDDEN)
                if self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin":
                    return self._send(HTTPStatus.FORBIDDEN)
                kind = self.headers.get("Content-Type", "").split(";")[0].strip()
                if kind != "application/x-www-form-urlencoded":
                    return self._send(HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
                try:
                    length = int(self.headers.get("Content-Length", ""))
                except ValueError:
                    return self._send(HTTPStatus.LENGTH_REQUIRED)
                if length < 0 or length > MAX_BODY:
                    return self._send(HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
                form = parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
                self._body_read = length
                decision = form.get("decision", [""])
                sent_hash = form.get("hash", [""])
                if (
                    len(decision) != 1
                    or decision[0] not in (*DECISIONS, REST)
                    or len(sent_hash) != 1
                    or not hmac.compare_digest(
                        sent_hash[0].encode(), server._hash.encode()
                    )
                ):
                    return self._send(HTTPStatus.BAD_REQUEST)
                some = decision[0] == REST
                out = list(dict.fromkeys(form.get("out", [])))
                if not server._keys.issuperset(out):
                    return self._send(HTTPStatus.BAD_REQUEST)
                if some and not 0 < len(out) < len(server._keys):
                    return self._send(HTTPStatus.BAD_REQUEST, _again_page(TICK_SOME))
                reason = " ".join(form.get("reason", [""])[0].split())[:MAX_REASON]
                if decision[0] == "approve" and (out or reason):
                    return self._send(HTTPStatus.BAD_REQUEST, _again_page(TICKED))
                typed = normal_phrase(form.get("typed", [""])[0])
                phrase = approve_phrase(server.row)
                if decision[0] != "decline" and phrase and typed != phrase:
                    return self._send(HTTPStatus.BAD_REQUEST)
                if not server.answer(
                    "approve" if some else decision[0],
                    via="page",
                    leave=out if some else (),
                    reason=reason if some else "",
                ):
                    return self._send_answered(HTTPStatus.CONFLICT)
                return self._send_answered(HTTPStatus.OK)

            def _refuse(self) -> None:
                self._send(HTTPStatus.METHOD_NOT_ALLOWED)

            do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _refuse

        return Handler


def _stdin_ready(timeout: float) -> bool:
    return bool(select.select([sys.stdin], [], [], timeout)[0])


def _stdin_line() -> str:
    return sys.stdin.readline()


def _launcher(url: str) -> str:
    return (
        '<!DOCTYPE html><html><head><meta charset="utf-8">'
        '<meta name="referrer" content="no-referrer">'
        f'<meta http-equiv="refresh" content="0;url={_e(url)}"></head></html>'
    )


def _retire(launcher: Path, text: str, row: Mapping[str, Any]) -> None:
    """Take the token out of *launcher*, a file this run wrote with *text*: it becomes
    the page that says it has expired and how to get a new one, so a browser that loads
    it late never finds it missing (removed when *row* does not say how). Left alone when
    another run of the same plan has written its own since."""
    with contextlib.suppress(OSError):
        if launcher.read_text(encoding="utf-8") != text:
            return
        if row.get("page_line"):
            try:
                write_private(launcher.parent, launcher.name, ended_page(row))
                return
            except OSError:
                pass
        launcher.unlink()


@contextlib.contextmanager
def _hang_up_unwinds():
    """While the question is open, a closed terminal window (SIGHUP) or a SIGTERM ends the
    process as an exception does, so the token is taken off the disk on the way out. Only
    the main thread may set a handler; a signal that is ignored (``nohup``) stays so."""
    before = {}

    def leave(number: int, frame: Any) -> None:
        for armed in before:  # a window may hang up twice: the way out is not cut short
            signal.signal(armed, signal.SIG_IGN)
        raise SystemExit(128 + number)

    if threading.current_thread() is threading.main_thread():
        for name in ("SIGHUP", "SIGTERM"):
            number = getattr(signal, name, None)
            if number is not None and signal.getsignal(number) == signal.SIG_DFL:
                before[number] = signal.signal(number, leave)
    try:
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


def _typed_answer(line: str) -> str | None:
    r"""The answer a typed *line* gives: a yes approves, an Enter alone is not an answer
    (None), and anything else declines, the end of the input included. A stray text is
    never asked about again: the next line of the same paste could be a yes.

    >>> [_typed_answer(t) for t in ("yes\n", "N\n", "\n", "what\n", "")]
    ['approve', 'decline', None, 'decline', 'decline']
    """
    said = line.strip().lower()
    if line and not said:
        return None
    return "approve" if said in ("y", "yes") else "decline"


def confirm_on_page(
    row: Mapping[str, Any],
    *,
    what: str,
    timeout: float = DFLT_TIMEOUT_S,
    opener: Callable[[str], bool] | None = None,
    read_ready: Callable[[float], bool] = _stdin_ready,
    read_line: Callable[[], str] = _stdin_line,
    flush: Callable[[], Any] = flush_stdin,
    drop_typed_ahead: Callable[[], Any] = flush_stdin,
    say: Callable[[str], Any] = print,
    pages_dir: str | os.PathLike | None = None,
    poll: float = 0.2,
) -> tuple[bool, str]:
    """Serve *row*'s page with Approve and Decline, open it, and wait for the first
    answer: the page's, or a line typed here (``yes`` approves, an Enter alone is
    asked again, anything else declines; what was typed before the question is dropped). No answer within *timeout* seconds declines. *row* may carry ``page_line``,
    the command that opens a new page, for the page to give once it has expired. Returns ``(approved, via)``, *via* being
    ``"page"``, ``"terminal"`` or ``"timeout"``: a ``confirm=`` strategy of
    ``ol runbook-issue``. Raises ``OSError`` when no server can listen (the caller asks in
    the terminal instead). Its ``leave`` names the tasks of a batch that are left out:
    approved on the page, the yes is to the rest; typed here (``leave out 12 34``), it is
    no yes yet."""
    from openloops.plan_page import _open

    short = str(row["hash"])[:HASH_SHOWN]
    folder = pages_dir or DFLT_PAGES_DIR
    with _hang_up_unwinds(), ApprovalServer(row) as server:
        launcher = None
        redirect = _launcher(server.url)
        try:
            try:
                name = page_file_name(row, suffix="-open")
                launcher = write_private(folder, name, redirect)
                opened = (opener or _open)(launcher.resolve().as_uri())
            except OSError:
                opened = False
            if opened:
                where = "on the page just opened, or"
            elif launcher:
                where = f"on the page (open {launcher}), or"
            else:
                where = "(no page could be opened)"
            drop_typed_ahead()  # last thing before the question: the browser took a while
            say(
                f"Run {what} now? Plan {row['plan']} at hash {short}: Approve or Decline "
                f"{where} type yes here. No answer in {int(timeout)} s declines."
            )
            deadline = time.monotonic() + timeout
            while not server.wait(0):
                left = deadline - time.monotonic()
                if left <= 0:
                    server.answer("decline", via="timeout")
                    break
                if read_ready(min(poll, left)):
                    line = read_line()
                    if "issues" in row and (asked := parse_leave_out(line)):
                        server.answer(
                            "decline", via="terminal", leave=asked[0], reason=asked[1]
                        )
                        break
                    typed = _typed_answer(line)
                    if typed is None:
                        drop_typed_ahead()  # the rest of what came with that Enter
                        say("Type yes or no, or answer on the page.")
                        continue
                    server.answer(typed, via="terminal")
                    break
            decision, via = server.decision, str(server.via)
        finally:
            if launcher is not None:
                _retire(launcher, redirect, row)  # it holds the token
    if via in ("page", "timeout"):
        flush()
        said = (
            (f"{len(server.leave)} left out, the rest " if server.leave else "")
            + f"{'approved' if decision == 'approve' else 'declined'} on the page"
            if via == "page"
            else f"no answer in {int(timeout)} s: declined"
        )
        say(f"{said} (anything typed here meanwhile was discarded)")
    return Answer(decision == "approve", via, leave=server.leave, reason=server.reason)
