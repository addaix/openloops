"""Approving a run plan from its page (#254, option C): a one-shot loopback server.

Every test talks to a real server on 127.0.0.1 the way a browser, a hostile web page or
another local process would. What it pins: only the page's own form, posted from the
page's own origin with the one-time token and the plan's full hash, can answer; nothing
else changes anything; the first answer wins; no answer declines.
"""

from __future__ import annotations

import http.client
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


def _confirm(terminal, *, timeout=5.0, page=None):
    said = []

    def opener(url):
        if page:
            threading.Thread(target=page, args=(url,), daemon=True).start()
        return True

    got = pa.confirm_on_page(
        ROW,
        what="it",
        timeout=timeout,
        opener=opener,
        read_ready=terminal.ready,
        read_line=terminal.read,
        say=said.append,
    )
    return got, said


def _click(decision):
    def click(url):
        parts = urlsplit(url)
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


def test_approve_on_the_page_while_the_terminal_waits():
    got, said = _confirm(_Terminal(), page=_click("approve"))
    assert got is True and any("approved on the page" in s for s in said)


def test_decline_on_the_page():
    got, said = _confirm(_Terminal(), page=_click("decline"))
    assert got is False and any("declined on the page" in s for s in said)


def test_a_yes_typed_in_the_terminal_still_counts():
    assert _confirm(_Terminal("yes\n"))[0] is True
    assert _confirm(_Terminal("no\n"))[0] is False
    assert _confirm(_Terminal(""))[0] is False  # end of input


def test_no_answer_declines():
    got, said = _confirm(_Terminal(), timeout=0.3)
    assert got is False and any("declined" in s for s in said)


def test_the_question_names_the_plan_and_hash():
    _, said = _confirm(_Terminal("no\n"))
    assert any(ROW["plan"] in s and HASH[:12] in s for s in said)


def test_the_served_page_lets_its_form_post_its_own_origin(server):
    # A real browser sends ``Origin: null`` on a form post from a no-referrer page, and
    # the server refuses null: found clicking Approve in Chromium, WebKit and Firefox.
    status, headers, body = _request(server, "GET", _path(server))
    assert headers["Referrer-Policy"] == "same-origin"
    assert '<meta name="referrer" content="same-origin">' in body
    assert "no-referrer" not in body
