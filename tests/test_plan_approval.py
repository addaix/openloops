"""Approving a run plan from its page (#254, option C): a one-shot loopback server.

Every test talks to a real server on 127.0.0.1 the way a browser, a hostile web page or
another local process would. What it pins: only the page's own form, posted from the
page's own origin with the one-time token and the plan's full hash, can answer; nothing
else changes anything; the first answer wins; no answer declines.
"""

from __future__ import annotations

import http.client
import socket
import sys
import threading
import time
from urllib.parse import urlencode, urlsplit

import pytest

from openloops import plan_approval as pa

HASH = "3f9c0a71b2e4" + "5" * 52
ROW = {
    "issue": "o/r#1",
    "title": "Publish",
    "plan": "issue-o-r-1",
    "hash": HASH,
    "reviewed": True,
    "closes": True,
    "keep_open": "",
    "discuss": [],
    "steps": [
        {
            "id": "s1",
            "level": "show",
            "interactive": False,
            "command": "make all",
            "check": "test -f x",
            "floor_reasons": ["builds"],
            "review": {},
        }
    ],
}


@pytest.fixture
def server():
    with pa.ApprovalServer(ROW) as srv:
        yield srv


def _request(srv, method, path, *, body=None, headers=None, host=None):
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5)
    sent = {"Host": host or f"127.0.0.1:{srv.port}"}
    sent.update(headers or {})
    conn.request(method, path, body=body, headers=sent)
    resp = conn.getresponse()
    out = resp.status, dict(resp.getheaders()), resp.read().decode("utf-8", "replace")
    conn.close()
    return out


def _raw_post(srv, path, size):
    """A POST with no ``Origin`` when small (refused), else with the page's own."""
    lines = [
        f"POST {_path(srv)}{path} HTTP/1.0",
        f"Host: 127.0.0.1:{srv.port}",
        "Content-Type: application/x-www-form-urlencoded",
        f"Content-Length: {size}",
    ]
    if size > 1000:
        lines.append(f"Origin: http://127.0.0.1:{srv.port}")
    return "\r\n".join([*lines, "", ""]).encode() + b"a" * size


def _path(srv):
    return urlsplit(srv.url).path


def _post(srv, *, decision="approve", hash_=HASH, origin="self", path=None, **kw):
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    if origin == "self":
        headers["Origin"] = f"http://127.0.0.1:{srv.port}"
    elif origin is not None:
        headers["Origin"] = origin
    headers.update(kw.pop("headers", {}))
    body = urlencode({"decision": decision, "hash": hash_})
    return _request(
        srv, "POST", path or _path(srv) + "/answer", body=body, headers=headers, **kw
    )


def test_it_listens_on_loopback_only_with_a_long_one_time_token(server):
    assert server.url.startswith(f"http://127.0.0.1:{server.port}/p/")
    assert server.host == "127.0.0.1"
    token = _path(server).rsplit("/", 1)[1]
    assert len(token) >= 43  # 256 bits, url-safe base64
    with pa.ApprovalServer(ROW) as other:
        assert _path(other) != _path(server)


def test_the_page_is_served_only_with_its_token(server):
    status, headers, body = _request(server, "GET", _path(server))
    assert status == 200 and HASH[:12] in body and "make all" in body
    assert 'name="decision" value="approve"' in body
    assert 'name="decision" value="decline"' in body
    assert f'name="hash" value="{HASH}"' in body
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert "form-action 'self'" in headers["Content-Security-Policy"]
    assert headers["Cache-Control"] == "no-store"
    for path in ("/", "/p/", "/p/x", _path(server)[:-1], _path(server) + "x"):
        assert _request(server, "GET", path)[0] == 404
    for host in ("evil.example", "localhost", f"evil.example:{server.port}"):
        assert _request(server, "GET", _path(server), host=host)[0] == 404
    assert server.decision is None


def test_a_get_changes_nothing(server):
    _request(server, "GET", _path(server) + "/answer?decision=approve&hash=" + HASH)
    assert server.decision is None


def test_the_page_form_approves_and_the_server_is_one_shot(server):
    status, _, body = _post(server)
    assert status == 200 and "Approved" in body
    assert server.decision == "approve" and server.via == "page"
    assert server.wait(0)
    status, _, _ = _post(server, decision="decline")
    assert status == 409 and server.decision == "approve"


def test_decline(server):
    assert _post(server, decision="decline")[0] == 200
    assert server.decision == "decline"


@pytest.mark.parametrize(
    "kw",
    [
        {"origin": None},  # no Origin: not a browser form from the page
        {"origin": "null"},  # a sandboxed frame or a file:// page
        {"origin": "http://evil.example"},
        {"origin": "http://localhost:1"},
        {"host": "evil.example"},  # DNS rebinding: the name, not 127.0.0.1
        {"host": "localhost"},
        {"hash_": HASH[:12]},  # the shown prefix is not the plan
        {"hash_": "0" * 64},  # another version of the plan
        {"decision": "yes"},
        {"path": "/p/wrong/answer"},
        {"headers": {"Sec-Fetch-Site": "cross-site"}},
        {"headers": {"Content-Type": "text/plain"}},
    ],
)
def test_nothing_but_the_pages_own_form_can_answer(server, kw):
    status = _post(server, **kw)[0]
    assert status in (400, 403, 404, 415)
    assert server.decision is None


def test_an_oversized_body_is_refused(server):
    status, _, _ = _request(
        server,
        "POST",
        _path(server) + "/answer",
        body="x=" + "a" * 100_000,
        headers={
            "Origin": f"http://127.0.0.1:{server.port}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    assert status == 413 and server.decision is None


@pytest.mark.parametrize(
    "path, size, status",
    [("/answer", 100_000, 413), ("/answer", 40, 403), ("/other", 100_000, 404)],
)
def test_a_refused_request_ends_in_its_answer_not_in_a_reset(
    server, path, size, status
):
    """What was sent is read before the connection closes: unread, it resets it, and on
    Windows the sender can lose the answer (#470)."""
    with socket.create_connection(("127.0.0.1", server.port), timeout=5) as sock:
        sock.sendall(_raw_post(server, path, size))
        got = b""
        while chunk := sock.recv(65536):
            got += chunk
        time.sleep(0.2)  # a reset would come right after the end
        assert sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR) == 0
    assert got.split()[1] == str(status).encode() and server.decision is None


def test_a_body_that_never_comes_does_not_hold_the_answer(server):
    started = time.monotonic()
    with socket.create_connection(("127.0.0.1", server.port), timeout=5) as sock:
        sock.sendall(_raw_post(server, "/other", 100_000)[:400])
        assert sock.recv(65536).split()[1] == b"404"
    assert time.monotonic() - started < 3


def test_other_methods_are_refused(server):
    for method in ("PUT", "DELETE", "PATCH"):
        assert _request(server, method, _path(server))[0] == 405
    assert server.decision is None


def test_the_first_answer_wins(server):
    assert server.answer("decline", via="terminal") is True
    assert _post(server)[0] == 409
    assert server.decision == "decline" and server.via == "terminal"


def test_the_answered_page_tries_to_close_itself_with_a_nonced_script(server):
    status, headers, body = _post(server)
    csp = headers["Content-Security-Policy"]
    nonce = csp.split("'nonce-", 1)[1].split("'", 1)[0]
    assert f'<script nonce="{nonce}">' in body and "window.close()" in body
    assert "back to your terminal" in body.lower()


def test_closing_stops_listening(server):
    port = server.port
    server.close()
    with pytest.raises(OSError):
        http.client.HTTPConnection("127.0.0.1", port, timeout=1).request("GET", "/")


class _Terminal:
    """A terminal whose line arrives after *after* seconds (None: never)."""

    def __init__(self, line=None, after=0.0):
        self.line, self.after, self.start = line, after, time.monotonic()
        self.prompts = []

    def ready(self, timeout):
        if self.line is None or time.monotonic() - self.start < self.after:
            time.sleep(min(timeout, 0.02))
            return False
        return True

    def read(self):
        return self.line


def _confirm(terminal, *, timeout=5.0, page=None, tmp=None, opens=True, **kw):
    said, flushed, opened = [], [], []

    def opener(uri):
        opened.append(uri)
        if page:
            threading.Thread(target=page, args=(uri,), daemon=True).start()
        return opens

    got = pa.confirm_on_page(
        ROW,
        what="it",
        timeout=timeout,
        opener=opener,
        read_ready=terminal.ready,
        read_line=terminal.read,
        flush=lambda: flushed.append(True),
        say=said.append,
        pages_dir=tmp,
        **kw,
    )
    return got, said, flushed, opened


def _file_of(file_uri):
    """The file a ``file://`` URI names (``/C:/...`` on Windows too)."""
    from pathlib import Path
    from urllib.request import url2pathname

    return Path(url2pathname(urlsplit(file_uri).path))


def _url_in(file_uri):
    """The page URL a launcher file redirects to."""
    text = _file_of(file_uri).read_text(encoding="utf-8")
    return text.split("url=", 1)[1].split('"', 1)[0].replace("&amp;", "&")


def _click(decision):
    def click(file_uri):
        parts = urlsplit(_url_in(file_uri))
        conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=5)
        conn.request(
            "POST",
            parts.path + "/answer",
            body=urlencode({"decision": decision, "hash": HASH}),
            headers={
                "Origin": f"http://{parts.netloc}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        conn.getresponse().read()

    return click


def test_approve_on_the_page_while_the_terminal_waits(tmp_path):
    got, said, flushed, _ = _confirm(_Terminal(), page=_click("approve"), tmp=tmp_path)
    assert got == (True, "page") and any("approved on the page" in s for s in said)
    assert flushed  # a half-typed yes in the terminal cannot reach the first step


def test_decline_on_the_page(tmp_path):
    got, said, flushed, _ = _confirm(_Terminal(), page=_click("decline"), tmp=tmp_path)
    assert got == (False, "page") and any("declined on the page" in s for s in said)
    assert flushed


def test_a_yes_typed_in_the_terminal_still_counts(tmp_path):
    got, _, flushed, _ = _confirm(_Terminal("yes\n"), tmp=tmp_path)
    assert got == (True, "terminal") and not flushed
    assert _confirm(_Terminal("no\n"), tmp=tmp_path)[0] == (False, "terminal")
    assert _confirm(_Terminal(""), tmp=tmp_path)[0] == (False, "terminal")  # EOF


def test_no_answer_declines(tmp_path):
    got, said, flushed, _ = _confirm(_Terminal(), timeout=0.3, tmp=tmp_path)
    assert got == (False, "timeout") and any("declined" in s for s in said)
    assert flushed


def test_the_question_names_the_plan_and_hash(tmp_path):
    _, said, _, _ = _confirm(_Terminal("no\n"), tmp=tmp_path)
    assert any(ROW["plan"] in s and HASH[:12] in s for s in said)


def test_the_token_never_reaches_a_process_argument(tmp_path):
    import os
    import stat

    seen = {}

    def page(file_uri):
        path = _file_of(file_uri)
        seen["mode"] = stat.S_IMODE(os.stat(path).st_mode)
        seen["url"] = _url_in(file_uri)
        _click("decline")(file_uri)

    _, _, _, opened = _confirm(_Terminal(), page=page, tmp=tmp_path)
    (uri,) = opened
    assert uri.startswith("file://") and "/p/" not in uri  # the opener sees a path only
    assert seen["url"].startswith("http://127.0.0.1:") and "/p/" in seen["url"]
    if sys.platform != "win32":
        assert seen["mode"] == 0o600
    assert list(tmp_path.iterdir()) == []  # the launcher, holding the token, is gone


def test_when_no_browser_opens_the_question_names_the_launcher(tmp_path):
    _, said, _, _ = _confirm(_Terminal("no\n"), tmp=tmp_path, opens=False)
    assert any("open " + str(tmp_path) in s for s in said)


def test_ctrl_c_while_waiting_stops_the_server_and_removes_the_launcher(tmp_path):
    ports = []

    class Interrupted(_Terminal):
        def ready(self, timeout):
            raise KeyboardInterrupt

    def opener_page(file_uri):
        ports.append(urlsplit(_url_in(file_uri)).port)

    with pytest.raises(KeyboardInterrupt):
        pa.confirm_on_page(
            ROW,
            what="it",
            opener=lambda uri: opener_page(uri) or True,
            read_ready=Interrupted().ready,
            say=lambda s: None,
            pages_dir=tmp_path,
        )
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(OSError):
        http.client.HTTPConnection("127.0.0.1", ports[0], timeout=1).request("GET", "/")


def test_a_dropped_connection_prints_nothing(server, capfd):
    import socket
    import struct

    sock = socket.create_connection(("127.0.0.1", server.port))
    sock.sendall(b"GET /x HTT")
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    sock.close()  # a reset, mid-request
    time.sleep(0.3)
    assert _request(server, "GET", "/")[0] == 404  # still serving
    out, err = capfd.readouterr()
    assert out == "" and err == ""


def test_real_browsers_post_the_pages_own_origin():
    """Click Approve and Decline in real browsers (skipped where Playwright is absent):
    pins that the page's form passes the server's own checks, which header-level tests
    cannot (a no-referrer page posts Origin: null)."""
    sync_api = pytest.importorskip("playwright.sync_api")
    ran = 0
    with sync_api.sync_playwright() as p:
        for name in ("chromium", "webkit", "firefox"):
            try:
                browser = getattr(p, name).launch()
            except Exception:
                continue
            for choice in ("Approve", "Decline"):
                with pa.ApprovalServer(ROW) as srv:
                    page = browser.new_page()
                    page.goto(srv.url)
                    page.get_by_role("button", name=choice).click()
                    assert srv.wait(10), name
                    assert srv.decision == choice.lower() and srv.via == "page"
                    ran += 1
            browser.close()
    if not ran:
        pytest.skip("no Playwright browser installed")


def test_the_served_page_lets_its_form_post_its_own_origin(server):
    # A real browser sends ``Origin: null`` on a form post from a no-referrer page, and
    # the server refuses null: found clicking Approve in Chromium, WebKit and Firefox.
    status, headers, body = _request(server, "GET", _path(server))
    assert headers["Referrer-Policy"] == "same-origin"
    assert '<meta name="referrer" content="same-origin">' in body
    assert "no-referrer" not in body
