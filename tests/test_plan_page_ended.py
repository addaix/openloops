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


def test_an_enter_alone_is_not_an_answer(tmp_path):
    got, said, _ = _confirm(tmp_path, ["\n", "  \n", "yes\n"])
    assert got == (True, "terminal")
    assert sum("Type yes or no" in s for s in said) >= 1
    assert _confirm(tmp_path, ["\n", "no\n"])[0] == (False, "terminal")
    assert _confirm(tmp_path, ["\n", "N\n"])[0] == (False, "terminal")
    assert _confirm(tmp_path, ["\n", ""])[0] == (False, "terminal")  # EOF
    assert _confirm(tmp_path, ["\n"], timeout=0.3)[0] == (False, "timeout")


@pytest.mark.parametrize("text", ["what\n", "cancel\n", "q\n", "no thanks\n"])
def test_any_other_text_declines_at_once_and_a_yes_after_it_is_not_read(tmp_path, text):
    assert _confirm(tmp_path, [text, "yes\n"])[0] == (False, "terminal")


def _at_a_real_terminal(tmp_path, typed, *, review=0.5, opening=0.0, timeout=1.5):
    """Ask in a child process at its own terminal, where *typed* is ``(seconds, bytes)``
    from its start; returns the child's exit status (10 + how it was answered)."""
    import pty

    pid, fd = pty.fork()
    if pid == 0:  # pragma: no cover - the child
        code = 3
        try:
            sys.stdin = os.fdopen(0)  # pytest put its own in its place
            time.sleep(review)
            got = pa.confirm_on_page(
                ROW,
                what="it",
                timeout=timeout,
                opener=lambda uri: time.sleep(opening) or True,
                say=lambda s: None,
                pages_dir=tmp_path,
            )
            code = 10 + [(True, "terminal"), (False, "terminal")].index(got)
        except ValueError:
            code = 12  # nothing typed answered: the time ran out
        except SystemExit as gone:
            code = gone.code
        finally:
            os._exit(code)
    start = time.monotonic()
    for at, data in typed:
        time.sleep(max(0, start + at - time.monotonic()))
        if isinstance(data, bytes):
            os.write(fd, data)
        else:
            os.kill(pid, data)
    done, deadline = (0, 0), time.monotonic() + 30
    while done[0] == 0 and time.monotonic() < deadline:
        done = os.waitpid(pid, os.WNOHANG)
        time.sleep(0.05)
    os.close(fd)
    return os.waitstatus_to_exitcode(done[1]) if done[0] else None


APPROVED, DECLINED, NOBODY = 10, 11, 12


@pytest.mark.skipif(sys.platform == "win32", reason="the live page is POSIX-only")
@pytest.mark.parametrize(
    "typed, opening, expected",
    [
        ([(0.1, b"yes\n\n")], 0, NOBODY),  # during the review
        ([(1.0, b"yes\n")], 1.5, NOBODY),  # while the browser is being opened
        ([(1.2, b"\nyes\n")], 0, NOBODY),  # pasted: an Enter, then a yes
        ([(1.2, b"some text\nyes\nmore\n")], 0, DECLINED),  # pasted text
        ([(1.0, b"\n"), (1.4, b"yes\n")], 0, APPROVED),  # a person, twice
    ],
)
def test_only_a_yes_typed_to_the_question_approves(tmp_path, typed, opening, expected):
    got = _at_a_real_terminal(tmp_path, typed, opening=opening, timeout=2)
    assert got == expected


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
@pytest.mark.parametrize("opening, at", [(0, 1.5), (3, 1.5)])  # asking; opening
def test_closing_the_terminal_takes_the_token_off_the_disk(tmp_path, opening, at):
    import signal

    for number in (signal.SIGHUP, signal.SIGTERM):
        code = _at_a_real_terminal(
            tmp_path, [(at, number), (at, number)], opening=opening, timeout=20
        )
        assert code == 128 + number
        (left,) = tmp_path.iterdir()
        text = left.read_text(encoding="utf-8")
        assert "This page has expired" in text and "/p/" not in text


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


@pytest.mark.parametrize(
    "argv",
    [
        ["o/r#1"],
        ["https://github.com/o/r/issues/1", "a/b#2", "--no-review"],
        ["--from-owed", "--org", "a b", "--page-timeout", "30"],
        ["o/r#1", "--also", "make 'all' $HOME `x` | cat", "ls"],
        ["o/r#1", "--also=-x"],
    ],
)
def test_the_command_for_a_new_page_asks_for_the_same_thing(monkeypatch, argv):
    """Through the real command line, both ways."""
    import shlex

    from openloops import __main__ as cli
    from openloops import tools

    asked, waits = [], []
    row = {**ROW, "already_done": False}
    batch = {**row, "steps": [], "issues": [], "skipped": [], "truncated": False}

    def one(ref, **kw):
        asked.append(([ref], kw))
        return row

    def many(refs, **kw):
        asked.append((list(refs), {**kw, "also": list(kw["also"])}))
        return batch

    def live(row, *, timeout):
        waits.append((row["page_line"], timeout))
        return lambda row, *, what: (False, "timeout")

    monkeypatch.setattr(tools, "runbook_issue", one)
    monkeypatch.setattr(tools, "runbook_issues", many)
    monkeypatch.setattr(cli, "_at_terminal", lambda: True)
    monkeypatch.setattr(cli, "_live_page_confirm", live)
    cli.main(["runbook-issue", "--page", *argv])
    line = waits[0][0]
    assert line.startswith("cd ~ && ol runbook-issue ")
    cli.main(shlex.split(line.split("&& ol ", 1)[1]))
    assert asked[0] == asked[1] and waits[0] == waits[1]


def _browsers():
    sync_api = pytest.importorskip("playwright.sync_api")
    ran = 0
    with sync_api.sync_playwright() as p:
        for name in ("chromium", "webkit", "firefox"):
            try:
                browser = getattr(p, name).launch()
            except Exception:
                continue
            yield name, browser
            ran += 1
            browser.close()
    if not ran:
        pytest.skip("no Playwright browser installed")


def test_a_failed_check_is_not_the_end_and_another_server_is_not_ours():
    """The buttons come back when the server answers again; a different server that later
    takes the port does not bring them back."""
    for name, browser in _browsers():
        with pa.ApprovalServer(ROW) as srv:
            page = browser.new_page()
            page.goto(srv.url)
            approve = page.get_by_role("button", name="Approve")
            ended = page.get_by_text("This page has expired")
            page.route("**/state", lambda route: route.abort())
            ended.wait_for(state="visible", timeout=10_000)
            page.unroute("**/state")
            approve.wait_for(state="visible", timeout=10_000)
            assert not ended.is_visible(), name
            page.route("**/state", lambda route: route.fulfill(status=200, body="hi"))
            ended.wait_for(state="visible", timeout=10_000)
            page.unroute("**/state")
            page.wait_for_timeout(3500)
            assert ended.is_visible() and not approve.is_visible(), name


def test_a_decline_pressed_right_after_an_approve_wins():
    for name, browser in _browsers():
        for first, then in (("Approve", "Decline"), ("Decline", "Approve")):
            with pa.ApprovalServer(ROW) as srv:
                page = browser.new_page()
                page.goto(srv.url)
                page.evaluate(
                    "const f = window.fetch; window.fetch = (...a) =>"
                    " new Promise(r => setTimeout(r, 800)).then(() => f(...a))"
                )
                page.get_by_role("button", name=first).click()
                page.get_by_role("button", name=then).click()
                assert srv.wait(10) and srv.decision == "decline", (name, first)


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
