"""A page whose question is over says so, and running the command again gives a page that
works.

What it pins: keys pressed before the question was asked never answer it; an Enter alone
is not an answer; the file the browser was opened on is never missing afterwards (it
turns into a page that says it has expired and how to get a new one, without the token);
one run never takes away another run's page; the live page notices, in a real browser,
that nobody is listening any more.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

import pytest

from openloops import plan_approval as pa
from openloops import plan_page as pp

AGAIN = "cd ~ && ol runbook-issue o/r#1 --page"
RUN = "cd ~ && ol runbook-run issue-o-r-1 --tty --approve 3f9c0a71b2e4"
ROW = {
    "issue": "o/r#1",
    "title": "Publish",
    "plan": "issue-o-r-1",
    "hash": "3f9c0a71b2e4" + "5" * 52,
    "reviewed": True,
    "closes": True,
    "keep_open": "",
    "discuss": [],
    "run_line": RUN,
    "page_line": AGAIN,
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


def _file_of(uri):
    return Path(url2pathname(urlsplit(uri).path))


def _confirm(tmp, lines=(), *, timeout=5.0, on_open=None, row=ROW, **kw):
    """Ask, with *lines* typed one after the other; returns the answer, what was said and
    the file the browser was opened on."""
    typed, said, opened = list(lines), [], []

    def ready(wait):
        if typed:
            return True
        time.sleep(min(wait, 0.02))
        return False

    def opener(uri):
        opened.append(_file_of(uri))
        if on_open:
            on_open(_file_of(uri))
        return True

    got = pa.confirm_on_page(
        row,
        what="it",
        timeout=timeout,
        opener=opener,
        read_ready=ready,
        read_line=lambda: typed.pop(0),
        flush=lambda: None,
        say=said.append,
        pages_dir=tmp,
        **kw,
    )
    return got, said, opened[0]


def test_an_enter_alone_or_a_stray_word_is_not_an_answer(tmp_path):
    got, said, _ = _confirm(tmp_path, ["\n", "  \n", "what\n", "yes\n"])
    assert got == (True, "terminal")
    assert sum("Type yes or no" in s for s in said) >= 1
    assert _confirm(tmp_path, ["\n", "no\n"])[0] == (False, "terminal")
    assert _confirm(tmp_path, ["\n", "N\n"])[0] == (False, "terminal")
    assert _confirm(tmp_path, ["\n", ""])[0] == (False, "terminal")  # EOF
    assert _confirm(tmp_path, ["\n"], timeout=0.3)[0] == (False, "timeout")


def test_what_was_typed_before_the_question_is_dropped_before_the_page_opens(tmp_path):
    order = []
    _confirm(
        tmp_path,
        ["no\n"],
        on_open=lambda path: order.append("opened"),
        drop_typed_ahead=lambda: order.append("dropped"),
    )
    assert order == ["dropped", "opened"]


@pytest.mark.skipif(sys.platform == "win32", reason="the live page is POSIX-only")
def test_keys_pressed_during_the_review_do_not_answer_at_a_real_terminal(tmp_path):
    import pty

    pid, fd = pty.fork()
    if pid == 0:  # pragma: no cover - the child, at its own terminal
        code = 3
        try:
            sys.stdin = os.fdopen(0)  # pytest put its own in its place
            time.sleep(0.5)  # the review, while "yes" and Enter are typed
            got = pa.confirm_on_page(
                ROW,
                what="it",
                timeout=1,
                opener=lambda uri: True,
                say=lambda s: None,
                pages_dir=tmp_path,
            )
            code = 0 if got == (False, "timeout") else 1
        finally:
            os._exit(code)
    os.write(fd, b"yes\n\n")
    deadline = time.monotonic() + 30
    done = (0, 0)
    while done[0] == 0 and time.monotonic() < deadline:
        done = os.waitpid(pid, os.WNOHANG)
        time.sleep(0.05)
    os.close(fd)
    assert done[0] == pid and os.waitstatus_to_exitcode(done[1]) == 0


@pytest.mark.parametrize("lines", [["no\n"], ["yes\n"], []])
def test_the_opened_file_ends_as_a_page_that_says_so_without_the_token(tmp_path, lines):
    tokens = []

    def on_open(path):
        text = path.read_text(encoding="utf-8")
        tokens.append(text.split("/p/", 1)[1].split('"', 1)[0])

    _, _, opened = _confirm(tmp_path, lines, timeout=0.3, on_open=on_open)
    text = opened.read_text(encoding="utf-8")
    assert "expired" in text and AGAIN.replace("&", "&amp;") in text
    assert len(tokens[0]) >= 43 and tokens[0] not in text
    assert 'http-equiv="refresh"' not in text and "127.0.0.1" not in text
    assert "<script" not in text and "<form" not in text
    if sys.platform != "win32":
        assert opened.stat().st_mode & 0o777 == 0o600


def test_ctrl_c_leaves_a_page_that_says_so(tmp_path):
    def interrupt(wait):
        raise KeyboardInterrupt

    opened = []
    with pytest.raises(KeyboardInterrupt):
        pa.confirm_on_page(
            ROW,
            what="it",
            opener=lambda uri: opened.append(_file_of(uri)) or True,
            read_ready=interrupt,
            say=lambda s: None,
            pages_dir=tmp_path,
        )
    assert "expired" in opened[0].read_text(encoding="utf-8")


def test_one_run_ending_leaves_another_runs_page_alone(tmp_path):
    """The first run is still waiting when the command is run again."""
    second_open, first_done = threading.Event(), threading.Event()
    seen = {}

    def second_opened(path):
        second_open.set()
        assert first_done.wait(10)
        seen["text"] = path.read_text(encoding="utf-8")

    second = threading.Thread(
        target=lambda: _confirm(tmp_path, ["no\n"], on_open=second_opened)
    )

    def first_opened(path):
        second.start()
        assert second_open.wait(10)

    _confirm(tmp_path, ["no\n"], on_open=first_opened)
    first_done.set()
    second.join(10)
    assert "url=http://127.0.0.1:" in seen["text"]


def test_running_it_again_opens_a_page_that_is_served(tmp_path):
    import urllib.request

    served = []

    def load(path):
        url = path.read_text(encoding="utf-8").split("url=", 1)[1].split('"', 1)[0]
        with urllib.request.urlopen(url, timeout=5) as page:  # noqa: S310
            served.append(page.read().decode())

    for _ in range(2):
        _confirm(tmp_path, [], timeout=0.3, on_open=load)
    assert len(served) == 2 and all('value="approve"' in page for page in served)


def test_the_page_named_after_a_no_is_the_page_again(monkeypatch):
    from openloops import __main__ as cli

    monkeypatch.setattr(cli, "_at_terminal", lambda: True)
    out = cli._approve_and_run(
        ROW, what="it", via="x", confirm=lambda row, what: (False, "timeout")
    )
    assert RUN in out and out.endswith(AGAIN)
    monkeypatch.setattr("builtins.input", lambda prompt: "no")
    assert cli._approve_and_run(ROW, what="it", via="x").endswith(RUN)


def test_the_written_page_still_has_no_script_and_an_issues_text_gets_no_nonce():
    assert "<script" not in pp.plan_page(ROW) and "<form" not in pp.plan_page(ROW)
    hostile = {**ROW, "title": "<script>alert(1)</script>", "page_line": "<b>x</b>"}
    live = pp.plan_page(hostile, answer_action="/p/t/answer", nonce="N0")
    assert live.count("<script") == 1 and '<script nonce="N0">' in live
    assert "<b>x</b>" not in live and "<b>x</b>" not in pp.ended_page(hostile)


def test_a_connection_opened_early_finds_the_question_closed():
    """A browser may connect ahead of time: that connection is still answered after the
    server stopped listening, and must not say that the question is open."""
    import socket
    from urllib.parse import urlencode

    with pa.ApprovalServer(ROW) as srv:
        path, host = urlsplit(srv.url).path, f"127.0.0.1:{srv.port}"
        early = [socket.create_connection(("127.0.0.1", srv.port)) for _ in range(3)]
        time.sleep(0.7)  # each accepted
    form = urlencode({"decision": "approve", "hash": ROW["hash"]})
    asked = [
        f"GET {path}/state HTTP/1.0\r\nHost: {host}\r\n\r\n",
        f"GET {path} HTTP/1.0\r\nHost: {host}\r\n\r\n",
        f"POST {path}/answer HTTP/1.0\r\nHost: {host}\r\nOrigin: http://{host}\r\n"
        "Content-Type: application/x-www-form-urlencoded\r\n"
        f"Content-Length: {len(form)}\r\n\r\n{form}",
    ]
    replies = []
    for sock, text in zip(early, asked, strict=True):
        sock.settimeout(5)
        sock.sendall(text.encode())
        got = b""
        while more := sock.recv(65536):
            got += more
        sock.close()
        replies.append(got.decode())
    state, page, answer = replies
    assert " 410 " in state.splitlines()[0]
    assert "This page has expired" in page and "<form" not in page
    assert " 409 " in answer.splitlines()[0] and "Approved" not in answer
    assert srv.decision is None


def test_the_state_of_a_question_needs_its_token_and_its_host():
    import http.client

    def ask(srv, path, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5)
        conn.request("GET", path, headers={"Host": host or f"127.0.0.1:{srv.port}"})
        status = conn.getresponse().status
        conn.close()
        return status

    with pa.ApprovalServer(ROW) as srv:
        path = urlsplit(srv.url).path + "/state"
        assert ask(srv, path) == 200
        assert ask(srv, "/p/x/state") == 404 and ask(srv, "/state") == 404
        assert ask(srv, path, host="evil.example") == 404
        srv.answer("decline", via="timeout")
        assert ask(srv, path) == 410


def test_the_live_page_notices_that_its_question_is_over():
    """In real browsers (skipped where Playwright is absent): the buttons go and the page
    says how to get a new one, by itself and when a button is pressed first; and while
    the question is open they stay."""
    sync_api = pytest.importorskip("playwright.sync_api")
    ran = 0
    with sync_api.sync_playwright() as p:
        for name in ("chromium", "webkit", "firefox"):
            try:
                browser = getattr(p, name).launch()
            except Exception:
                continue
            for press in (False, True):
                srv = pa.ApprovalServer(ROW).__enter__()
                page = browser.new_page()
                refused = []
                page.on(
                    "console",
                    lambda m: "Content Security" in m.text and refused.append(m.text),
                )
                page.goto(srv.url)
                approve = page.get_by_role("button", name="Approve")
                ended = page.get_by_text("This page has expired")
                page.wait_for_timeout(300)
                assert approve.is_visible() and not ended.is_visible(), name
                srv.close()
                if press:
                    approve.click()
                ended.wait_for(state="visible", timeout=10_000)
                assert not approve.is_visible() and page.url == srv.url, name
                assert AGAIN in page.inner_text("main")
                assert not refused, name
                page.close()
                ran += 1
            browser.close()
    if not ran:
        pytest.skip("no Playwright browser installed")
