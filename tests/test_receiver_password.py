"""The receiver's password change: unseen, whole or resumable, and never half done.

The host is a real HTTP server on the loopback with enlace_auth's three calls, and a copy is
rewritten by the real shell script, run here with another home folder.
"""

import json
import stat
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from openloops import receiver_password as rp
from openloops.receiver_tick import read_env_file

OLD, NEW = "old-pw-not-real", "new-pw-not-real-0123456789"


class Host(BaseHTTPRequestHandler):
    """``/auth/csrf``, ``/auth/login``, ``/auth/me/password`` and one board collection."""

    def log_message(self, *args):
        pass

    def _say(self, code, body, cookie=None):
        self.send_response(code)
        if cookie:
            self.send_header("Set-Cookie", f"session={cookie}; Path=/")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def _signed_in(self):
        return f"session={self.server.password}" in (self.headers.get("Cookie") or "")

    def do_GET(self):
        if self.path == "/auth/csrf":
            return self._say(200, {"csrf": "tok"})
        if not self._signed_in():
            return self._say(401, {})
        self._say(200, {"docs": [{"id": "r1", "data": {}}]})

    def do_POST(self):
        s = self.server
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.headers.get("X-CSRF-Token") != "tok":
            return self._say(403, {})
        if self.path == "/auth/login":
            ok = body["password"] in {s.password, *s.also}
            return self._say(200 if ok else 401, {}, cookie=ok and s.password)
        s.changes += 1
        if s.refuse:
            return self._say(s.refuse, {"detail": body})
        if not self._signed_in() or body["old_password"] != s.password:
            return self._say(401, {})
        s.password = body["new_password"]
        if s.lose_answer:
            return self.connection.close()
        self._say(200, {"ok": True})


@pytest.fixture
def host():
    server = HTTPServer(("127.0.0.1", 0), Host)
    server.password, server.also = OLD, set()
    server.changes, server.refuse, server.lose_answer = 0, 0, False
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def world(tmp_path, monkeypatch, host):
    """This machine's settings, and ``box``'s copy under a home folder of its own."""

    class World:
        here, there = tmp_path / "here", tmp_path / "there"
        said: list = []
        sent: list = []

        def files(self, home):
            folder = home / ".config" / "openloops"
            return folder / "board-receiver.env", folder / "board-receiver.cookies"

        def remote(self, box, script, stdin):
            self.sent.append(script)
            done = subprocess.run(
                ["sh", "-c", script],
                input=stdin,
                capture_output=True,
                text=True,
                env={"HOME": str(self.there), "PATH": "/usr/bin:/bin"},
            )
            if done.returncode:
                raise rp.ChangeError(f"{box}: ssh failed")
            return done.stdout

        def run(self, **kwargs):
            kwargs = {"remote": self.remote, "generate": lambda: NEW, **kwargs}
            rp.change_password(self.env, copies=["box"], say=self.said.append, **kwargs)

        def passwords(self):
            return [
                read_env_file(self.files(h)[0])["BOARD_PASSWORD"]
                for h in (self.here, self.there)
            ]

    w = World()
    w.said, w.sent = [], []
    text = (
        "# the receiver\n"
        f"export BOARD_ORIGIN=http://127.0.0.1:{host.server_port}\n"
        "export BOARD_API=/api/board\nexport BOARD_EMAIL=me@example.org\n"
        f"export BOARD_PASSWORD={OLD}\n"
    )
    for home, extra in ((w.here, ""), (w.there, "export ONLY_THERE=1\n")):
        env, cookies = w.files(home)
        env.parent.mkdir(parents=True)
        env.write_text(text + extra)
        cookies.write_text("an old sign-in")
    w.env = w.files(w.here)[0]
    w.pending = w.env.with_name(w.env.name + ".pending")
    monkeypatch.setenv("HOME", str(w.here))
    monkeypatch.setattr("openloops.receiver_tick.RESTART_WAITS", ())
    return w


def test_it_changes_the_password_everywhere_and_never_shows_it(world, host):
    world.run()
    assert host.password == NEW
    assert world.passwords() == [NEW, NEW]
    for home in (world.here, world.there):
        env, _ = world.files(home)
        assert stat.S_IMODE(env.stat().st_mode) == 0o600
        assert [p.name for p in env.parent.iterdir() if "env" in p.name] == [env.name]
    assert "export ONLY_THERE=1" in world.files(world.there)[0].read_text()
    assert world.env.read_text().startswith("# the receiver\n")
    assert not world.files(world.there)[1].exists()  # its saved sign-in is gone
    shown = "\n".join(world.said + world.sent)
    assert OLD not in shown and NEW not in shown


def test_a_made_password_is_long_and_never_the_same_twice(world, host):
    world.run(generate=rp.change_password.__kwdefaults__["generate"])
    first = host.password
    world.run(generate=rp.change_password.__kwdefaults__["generate"])
    assert len(first) == 43 and host.password not in (first, OLD)
    assert world.passwords() == [host.password] * 2


def test_a_dry_run_changes_nothing(world, host):
    before = world.env.read_bytes(), world.env.stat().st_mtime_ns
    world.run(dry_run=True)
    assert (world.env.read_bytes(), world.env.stat().st_mtime_ns) == before
    assert host.changes == 0 and world.passwords() == [OLD, OLD]
    assert not world.pending.exists()
    assert world.files(world.here)[1].read_text() == "an old sign-in"


def test_an_answer_lost_after_the_change_is_not_taken_for_a_refusal(world, host):
    host.lose_answer = True
    world.run()
    assert world.passwords() == [NEW, NEW] == [host.password] * 2


@pytest.mark.parametrize("status, kept", [(400, False), (500, True)])
def test_a_refusal_leaves_the_old_password_everywhere(world, host, status, kept):
    host.refuse = status
    with pytest.raises(rp.ChangeError, match="old one is still in force") as err:
        world.run()
    assert NEW not in str(err.value)
    assert world.passwords() == [OLD, OLD] and host.password == OLD
    assert world.pending.exists() is kept
    host.refuse = 0
    world.run()
    assert world.passwords() == [NEW, NEW] == [host.password] * 2


def test_stopped_before_the_copy_is_written_it_goes_on_from_there(world, host):
    def broken(box, script, stdin):
        if stdin:
            raise rp.ChangeError(f"{box}: ssh failed")
        return world.remote(box, script, stdin)

    with pytest.raises(rp.ChangeError, match="Run the same command again"):
        world.run(remote=broken)
    assert host.password == NEW and world.passwords() == [OLD, OLD]
    assert stat.S_IMODE(world.pending.stat().st_mode) == 0o600
    world.run(generate=lambda: pytest.fail("a second password was made"))
    assert host.changes == 1 and world.passwords() == [NEW, NEW]
    assert not world.pending.exists()


def test_stopped_after_its_last_write_only_the_check_is_owed(world, host):
    world.run()
    world.pending.write_text(world.env.read_text())
    world.run()
    assert host.changes == 1 and not world.pending.exists()


def test_the_settings_file_waits_for_the_old_password_to_be_refused(world, host):
    host.also = {OLD}
    with pytest.raises(rp.ChangeError, match="still takes the old one"):
        world.run()
    assert world.passwords() == [OLD, OLD] and world.pending.exists()


def test_a_copy_with_another_password_stops_it_before_anything_changes(world, host):
    env = world.files(world.there)[0]
    env.write_text(env.read_text().replace(OLD, "someone-elses"))
    with pytest.raises(rp.ChangeError, match="does not hold the same password"):
        world.run()
    assert host.changes == 0 and not world.pending.exists()


def test_a_wrong_password_in_the_settings_file_changes_nothing(world, host):
    host.password = "changed-by-somebody"
    with pytest.raises(rp.ChangeError, match="Nothing was changed"):
        world.run()
    assert host.changes == 0 and not world.pending.exists()


def test_the_command_exits_1_with_one_line(world, host, capsys):
    from openloops.__main__ import main

    host.password = "changed-by-somebody"
    with pytest.raises(SystemExit) as stop:
        main(["receiver-password", "--dry-run"])
    assert stop.value.code == 1
    err = capsys.readouterr().err
    assert err.startswith("ol receiver-password: ") and err.count("\n") == 1


def test_the_command_takes_a_dry_run(world, host, capsys):
    from openloops.__main__ import main

    main(["receiver-password", "--dry-run"])
    assert "nothing was changed" in capsys.readouterr().out
    assert host.changes == 0


def test_ssh_shows_neither_the_file_nor_the_error_text(monkeypatch):
    def run(argv, **kwargs):
        assert argv[:1] == ["ssh"] and OLD not in " ".join(argv)
        return subprocess.CompletedProcess(argv, 1, stdout=OLD, stderr=OLD)

    monkeypatch.setattr(rp.subprocess, "run", run)
    with pytest.raises(rp.ChangeError) as err:
        rp.ssh("box", "cat > x", OLD)
    assert OLD not in str(err.value)
