"""The self-hosted board app: roles gate everything, the store rules hold over HTTP."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from openloops import board  # noqa: E402
from openloops.board_server import mk_app  # noqa: E402


@pytest.fixture
def client(tmp_path):
    board.build_board(
        [{"id": "a/b#1", "url": "https://github.com/a/b/issues/1"}],
        tmp_path / "board",
        store="http",
        api="board-store",
    )

    def role_of(request):
        # A test stand-in for the platform's login: real servers derive this from the
        # authenticated identity, never from a header the client controls.
        return {"owner": "viewer", "agent": "receiver"}.get(
            request.headers.get("x-test-who")
        )

    app = mk_app(
        board_dir=tmp_path / "board", store_root=tmp_path / "store", role_of=role_of
    )
    return TestClient(app)


OWNER, AGENT, NOBODY = {"x-test-who": "owner"}, {"x-test-who": "agent"}, {}


def test_nothing_is_served_without_a_role(client):
    for path in (
        "/board/",
        "/board/tasks.json",
        "/board-store/outbox",
        "/board-store/outbox/e1",
    ):
        assert client.get(path, headers=NOBODY).status_code == 403
    assert (
        client.put("/board-store/outbox/e1", json={"a": 1}, headers=NOBODY).status_code
        == 403
    )


def test_the_board_files_and_only_those(client):
    # A self-hosted board serves a full HTML document, not the Artifact's fragment.
    page = client.get("/board/", headers=OWNER).text
    assert page.lower().startswith("<!doctype html>") and "<title>" in page
    tasks = client.get("/board/tasks.json", headers=OWNER)
    assert tasks.json()[0]["id"] == "a/b#1"
    assert tasks.headers["cache-control"] == "no-store"
    assert client.get("/board/board.json", headers=OWNER).json()["store"] == {
        "kind": "http",
        "api": "board-store",
    }
    for name in ("../store/.lock", "secret.txt", "%2e%2e%2fboard.json"):
        assert client.get(f"/board/{name}", headers=OWNER).status_code == 404


def test_events_are_immutable_and_receipts_belong_to_the_receiver(client):
    assert client.put(
        "/board-store/outbox/e1", json={"action": "done"}, headers=OWNER
    ).json()["created"]
    assert (
        client.put(
            "/board-store/outbox/e1", json={"action": "done"}, headers=OWNER
        ).status_code
        == 200
    )
    assert (
        client.put(
            "/board-store/outbox/e1", json={"action": "undo"}, headers=OWNER
        ).status_code
        == 409
    )
    assert (
        client.put(
            "/board-store/receipts/e1", json={"status": "posted"}, headers=OWNER
        ).status_code
        == 403
    )
    made = client.put(
        "/board-store/receipts/e1",
        json={"status": "processing"},
        headers={**AGENT, "If-None-Match": "*"},
    )
    assert made.status_code == 200
    stale = client.put(
        "/board-store/receipts/e1",
        json={"status": "x"},
        headers={**AGENT, "If-Match": '"0000000000000000"'},
    )
    assert stale.status_code == 412
    pinned = client.put(
        "/board-store/receipts/e1",
        json={"status": "posted"},
        headers={**AGENT, "If-Match": made.json()["version"]},
    )
    assert pinned.status_code == 200


def test_listing_supports_a_conditional_poll(client):
    client.put("/board-store/outbox/e1", json={"action": "done"}, headers=OWNER)
    first = client.get("/board-store/outbox", headers=OWNER)
    assert [d["id"] for d in first.json()["docs"]] == ["e1"]
    again = client.get(
        "/board-store/outbox", headers={**OWNER, "If-None-Match": first.headers["etag"]}
    )
    assert again.status_code == 304
    client.put("/board-store/outbox/e2", json={"action": "skip"}, headers=OWNER)
    assert (
        client.get(
            "/board-store/outbox",
            headers={**OWNER, "If-None-Match": first.headers["etag"]},
        ).status_code
        == 200
    )


def test_bad_bodies_ids_and_collections_are_refused(client):
    assert (
        client.put(
            "/board-store/outbox/e1", content=b"{nope", headers=OWNER
        ).status_code
        == 400
    )
    assert (
        client.put(
            "/board-store/outbox/e1", content=b"x" * 70000, headers=OWNER
        ).status_code
        == 413
    )
    assert client.put("/board-store/outbox/..", json={}, headers=OWNER).status_code in (
        400,
        404,
    )
    assert client.get("/board-store/secrets", headers=OWNER).status_code == 404


def test_api_docs_are_not_served(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path, headers=NOBODY).status_code == 404


def test_imports_need_the_flag_file_on_the_server(client, tmp_path):
    body = {"action": "done"}
    assert (
        client.put("/board-store/outbox/old1", json=body, headers=AGENT).status_code
        == 403
    )
    (tmp_path / "store" / ".import-open").write_text("")
    assert (
        client.put("/board-store/outbox/old1", json=body, headers=AGENT).status_code
        == 200
    )
    (tmp_path / "store" / ".import-open").unlink()
    assert (
        client.put("/board-store/outbox/old2", json=body, headers=AGENT).status_code
        == 403
    )


def test_nan_bodies_never_reach_the_store(client):
    bad = client.put("/board-store/outbox/e1", content=b'{"x": NaN}', headers=OWNER)
    assert bad.status_code == 400
    assert client.get("/board-store/outbox", headers=OWNER).json()["docs"] == []


def test_a_weakened_etag_still_gets_a_304(client):
    client.put("/board-store/outbox/e1", json={"a": 1}, headers=OWNER)
    tag = client.get("/board-store/outbox", headers=OWNER).headers["etag"]
    assert (
        client.get(
            "/board-store/outbox", headers={**OWNER, "If-None-Match": "W/" + tag}
        ).status_code
        == 304
    )


def test_a_write_by_another_worker_invalidates_the_cached_listing(client, tmp_path):
    from openloops.board_store import put_doc
    from openloops.store import board_docs_store

    client.put("/board-store/outbox/e1", json={"a": 1}, headers=OWNER)
    assert len(client.get("/board-store/outbox", headers=OWNER).json()["docs"]) == 1
    # Another process writes straight to the store and raises the generation, as the
    # app's own write path does; the cached listing must not survive it.
    put_doc(
        board_docs_store(tmp_path / "store"), "outbox", "e2", {"a": 2}, role="viewer"
    )
    gen = tmp_path / "store" / ".gen-outbox"
    gen.write_text(str(int(gen.read_text()) + 1))
    assert len(client.get("/board-store/outbox", headers=OWNER).json()["docs"]) == 2


@pytest.mark.parametrize("writes", [1, 9])
def test_a_listing_a_write_overtakes_is_read_again(client, monkeypatch, writes):
    """Reading takes no lock: a listing read while documents land is never kept."""
    from openloops import board_server

    LIST, landed = board_server.list_docs, []

    def put(n):
        path = f"/board-store/outbox/e{n}"
        assert client.put(path, json={"n": n}, headers=OWNER).status_code == 200

    def overtaken(store, collection):
        listing = LIST(store, collection)
        if len(landed) < writes:
            landed.append(put(len(landed) + 1))
        return listing

    def listed():
        docs = client.get("/board-store/outbox", headers=OWNER).json()["docs"]
        return [d["id"] for d in docs]

    put(0)
    monkeypatch.setattr(board_server, "list_docs", overtaken)
    first = listed()
    if writes == 1:
        assert first == ["e0", "e1"]
    else:  # a store that never rests is answered, a write behind
        assert len(first) == len(landed) == board_server._LIST_TRIES
    monkeypatch.setattr(board_server, "list_docs", LIST)
    assert listed() == [f"e{n}" for n in range(len(landed) + 1)]


WORKER = """
import os, sys, time
from fastapi.testclient import TestClient
from openloops import store
from openloops.board_server import mk_app

app = mk_app(board_dir=sys.argv[1], store_root=sys.argv[2], role_of=lambda r: "viewer")
put = TestClient(app).put
assert put("/board-store/outbox/e1", json={"n": 1}).status_code == 200

if os.fork() == 0:  # a helper that outlives the worker
    time.sleep(60)
    os._exit(0)

def dies(self, key, value):
    print("writing", flush=True)
    time.sleep(60)

store.AtomicTextFiles.__setitem__ = dies
put("/board-store/outbox/e2", json={"n": 2})
"""


def test_a_helper_of_a_killed_worker_does_not_keep_the_lock(client, tmp_path):
    pytest.importorskip("fcntl")
    import os
    import signal
    import subprocess
    import sys
    import threading

    argv = [sys.executable, "-c", WORKER, tmp_path / "board", tmp_path / "store"]
    worker = subprocess.Popen(argv, stdout=subprocess.PIPE, start_new_session=True)
    try:
        assert worker.stdout.readline() == b"writing\n"
        worker.kill()
        worker.wait(10)
        done = []
        kwargs = dict(json={"n": 3}, headers=OWNER)
        path = "/board-store/outbox/e3"
        writer = threading.Thread(
            target=lambda: done.append(client.put(path, **kwargs).status_code),
            daemon=True,
        )
        writer.start()
        writer.join(10)
        assert done == [200]
    finally:
        os.killpg(worker.pid, signal.SIGKILL)
        worker.stdout.close()


def test_the_write_lock_is_the_one_the_version_before_took(client, tmp_path):
    fcntl = pytest.importorskip("fcntl")
    import threading

    with open(tmp_path / "store" / ".lock", "a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        done = []
        args = ("/board-store/outbox/e1",)
        kwargs = dict(json={"n": 1}, headers=OWNER)
        writer = threading.Thread(
            target=lambda: done.append(client.put(*args, **kwargs).status_code)
        )
        writer.start()
        writer.join(0.5)
        assert not done
    writer.join(10)
    assert done == [200]


def test_workers_that_create_one_event_at_once_create_it_once(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    (tmp_path / "board").mkdir()
    apps = [
        TestClient(
            mk_app(
                board_dir=tmp_path / "board",
                store_root=tmp_path / "store",
                role_of=lambda request: "viewer",
            )
        )
        for _ in range(4)
    ]

    def put(n):
        reply = apps[n % 4].put(
            f"/board-store/outbox/e{n // 8}",
            json={"n": n},
            headers={"If-None-Match": "*"},
        )
        return n // 8, reply.status_code

    with ThreadPoolExecutor(8) as pool:
        done = list(pool.map(put, range(80)))
    assert sorted(e for e, status in done if status == 200) == list(range(10))
    docs = [app.get("/board-store/outbox").json()["docs"] for app in apps]
    assert all(len(d) == 10 for d in docs)
    assert (tmp_path / "store" / ".gen-outbox").read_text() == "10"


def test_a_store_that_cannot_be_locked_refuses_a_write(client, monkeypatch):
    import dol.atomic

    monkeypatch.setattr(dol.atomic.FileLock, "_try_lock", lambda self: False)
    reply = client.put("/board-store/outbox/e1", json={"n": 1}, headers=OWNER)
    assert reply.status_code == 503 and "locked" in reply.json()["error"]
    assert client.get("/board-store/outbox", headers=OWNER).json()["docs"] == []


def test_board_responses_refuse_framing_and_sniffing(client):
    for path in ("/board/", "/board/tasks.json", "/board-store/outbox"):
        headers = client.get(path, headers=OWNER).headers
        assert headers["content-security-policy"] == "frame-ancestors 'none'"
        assert headers["x-frame-options"] == "DENY"
        assert headers["x-content-type-options"] == "nosniff"


def test_another_page_can_serve_its_own_files_with_the_same_store_rules(tmp_path):
    # A desk publishes snapshot.json; the board's own file list must not leak into it.
    desk = tmp_path / "desk"
    desk.mkdir()
    (desk / "index.html").write_text("<!doctype html><title>desk</title>")
    (desk / "snapshot.json").write_text('{"items": []}')
    (desk / "tasks.json").write_text("[]")
    app = mk_app(
        board_dir=desk,
        store_root=tmp_path / "store",
        role_of=lambda request: "viewer",
        files=("snapshot.json",),
    )
    c = TestClient(app)
    assert c.get("/board/snapshot.json").json() == {"items": []}
    assert c.get("/board/").text.startswith("<!doctype html>")
    assert c.get("/board/tasks.json").status_code == 404
    assert c.put("/board-store/outbox/e1", json={"verb": "later"}).status_code == 200


@pytest.mark.parametrize(
    "files, error",
    [
        (("../secret",), ValueError),
        (("..",), ValueError),
        ((".import-open",), ValueError),
        ((".lock",), ValueError),
        ("snapshot.json", TypeError),
    ],
)
def test_files_must_be_plain_names(tmp_path, files, error):
    with pytest.raises(error):
        mk_app(
            board_dir=tmp_path,
            store_root=tmp_path / "s",
            role_of=lambda r: "viewer",
            files=files,
        )


@pytest.mark.parametrize("damage", [b"", b"x", b"\xff\xfe", b"3 4", b"9" * 4300, b"9" * 5000])
def test_a_damaged_counter_does_not_refuse_a_write(client, tmp_path, damage):
    """The document is saved before the counter: a 500 would have the page send for ever."""
    client.put("/board-store/outbox/e1", json={"a": 1}, headers=OWNER)
    assert len(client.get("/board-store/outbox", headers=OWNER).json()["docs"]) == 1
    (tmp_path / "store" / ".gen-outbox").write_bytes(damage)
    for n, expected in ((2, 2), (3, 3)):
        path = f"/board-store/outbox/e{n}"
        assert client.put(path, json={"a": n}, headers=OWNER).status_code == 200
        listed = client.get("/board-store/outbox", headers=OWNER).json()["docs"]
        assert len(listed) == expected
