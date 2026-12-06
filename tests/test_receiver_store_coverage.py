"""Coverage for the receiver's HTTP client of the board store: sign-in, retry, refusals.

The receiver is the one module that reaches the network, so each way the host can answer
is pinned: a restart (retried), a bad sign-in (a configuration error that names itself),
an expired session (signed in once more), a role the account lacks, a lost write (412).
No socket is opened: the client's opener is replaced by a script of answers.
"""

import io
import json
import urllib.error

import pytest

from openloops import receiver_tick as rt

ENV = {
    "BOARD_ORIGIN": "https://board.example.org",
    "BOARD_API": "/api/",
    "BOARD_EMAIL": "me@example.org",
    "BOARD_PASSWORD": "pw-not-real",
}


def _http_error(code):
    return urllib.error.HTTPError("u", code, "msg", {}, io.BytesIO(b""))


class _Response:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self.data


class Scripted:
    """An opener that answers each call from a list: bytes, or an HTTP status to raise."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.urls = []

    def open(self, req, timeout=None):
        self.urls.append(req.full_url)
        answer = self.answers.pop(0)
        if isinstance(answer, int):
            raise _http_error(answer)
        return _Response(answer)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(rt.time, "sleep", lambda s: None)
    return rt._Store(ENV, tmp_path / "jar.txt")


def _signed_in(store, *answers):
    store.has_session = True
    store.opener = Scripted(*answers)
    return store


def test_a_corrupt_cookie_jar_is_ignored_and_the_client_signs_in_fresh(tmp_path):
    jar = tmp_path / "jar.txt"
    jar.write_text("this is not a cookie jar")
    assert rt._Store(ENV, jar).has_session is False


def test_a_host_restart_is_retried_and_a_lasting_outage_is_raised(store):
    store.opener = Scripted(503, 502, b"ok")
    assert store._open(rt.urllib.request.Request("https://x/")) == b"ok"
    store.opener = Scripted(503, 503, 503, 503)
    with pytest.raises(urllib.error.HTTPError):
        store._open(rt.urllib.request.Request("https://x/"))
    store.opener = Scripted(404)
    with pytest.raises(urllib.error.HTTPError):
        store._open(rt.urllib.request.Request("https://x/"))


def test_signing_in_saves_the_session_and_a_refusal_names_the_credentials(store):
    store.opener = Scripted(json.dumps({"csrf": "t"}).encode(), b"{}")
    store.sign_in()
    assert store.has_session and store.opener.urls[-1].endswith("/auth/login")
    store.opener = Scripted(json.dumps({"csrf": "t"}).encode(), 401)
    with pytest.raises(rt.ConfigError, match="sign-in refused \\(401\\)"):
        store.sign_in()
    store.opener = Scripted(json.dumps({"csrf": "t"}).encode(), 500)
    with pytest.raises(urllib.error.HTTPError):
        store.sign_in()


def test_a_session_that_cannot_be_saved_is_not_an_error(store, monkeypatch):
    def cannot_save(*a, **k):
        raise OSError("read-only")

    monkeypatch.setattr(store.jar, "save", cannot_save)
    store.opener = Scripted(json.dumps({"csrf": "t"}).encode(), b"{}")
    store.sign_in()
    assert store.has_session


def test_an_expired_session_signs_in_once_more_then_the_account_without_the_role_is_refused(
    store,
):
    csrf = json.dumps({"csrf": "t"}).encode()
    _signed_in(store, 401, csrf, b"{}", b"fresh")
    assert store._request(lambda: rt.urllib.request.Request("https://x/")) == b"fresh"
    _signed_in(store, 403, csrf, b"{}", 403)
    with pytest.raises(rt.ConfigError, match="refused this account"):
        store._request(lambda: rt.urllib.request.Request("https://x/"))
    _signed_in(store, 500)
    with pytest.raises(urllib.error.HTTPError):
        store._request(lambda: rt.urllib.request.Request("https://x/"))


def test_a_client_with_no_session_signs_in_before_the_first_call(store):
    store.opener = Scripted(json.dumps({"csrf": "t"}).encode(), b"{}", b"data")
    assert store._request(lambda: rt.urllib.request.Request("https://x/")) == b"data"


def test_collection_get_and_put_speak_the_store_api(store):
    docs = {"docs": [{"id": "a", "data": {"n": 1}}]}
    _signed_in(store, json.dumps(docs).encode())
    assert store.collection("outbox") == {"a": {"n": 1}}
    assert store.opener.urls == ["https://board.example.org/api/outbox"]
    assert _signed_in(store, 404).get("receipts", "x") is None
    got = {"id": "x", "data": {}, "version": "v1"}
    assert _signed_in(store, json.dumps(got).encode()).get("receipts", "x") == got
    with pytest.raises(urllib.error.HTTPError):
        _signed_in(store, 500).get("receipts", "x")
    assert _signed_in(store, b"{}").put("receipts", "x", {"a": 1}, version="v1") is True
    assert _signed_in(store, 412).put("receipts", "x", {"a": 1}, version=None) is False
    with pytest.raises(urllib.error.HTTPError):
        _signed_in(store, 500).put("receipts", "x", {}, version=None)
