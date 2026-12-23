"""The receiver's password change: unseen, whole or resumable, and never half done.

The host is a real HTTP server on the loopback with enlace_auth's three calls, and a copy is
rewritten by the real shell script, run here with another home folder.
"""

import json
import os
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
        if self.path == "/auth/login" and s.login_answers and s.changes:
            return self._say(s.login_answers.pop(0), {})
        if self.path == "/auth/login":
            ok = body["password"] in {s.password, *s.also}
            return self._say(200 if ok else 401, {}, cookie=ok and s.password)
        s.changes += 1
        s.on_disk = s.look(body["new_password"])
        if s.refuse == "silent":
            return self.connection.close()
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
    server.login_answers, server.look = [], lambda new: None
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
        on_start = ""  # what the box's shell runs first

        def files(self, home):
            folder = home / ".config" / "openloops"
            return folder / "board-receiver.env", folder / "board-receiver.cookies"

        def remote(self, box, script, stdin):
            self.sent.append(script)
            done = subprocess.run(
                ["sh", "-c", self.on_start + script],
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
            if os.name == "nt" and kwargs.get("copies") != []:
                pytest.skip("the other machine is played by a POSIX shell")
            kwargs = {"copies": ["box"], "say": self.said.append, **kwargs}
            rp.change_password(self.env, **kwargs)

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
    monkeypatch.setenv("USERPROFILE", str(w.here))  # the home folder on Windows
    monkeypatch.setattr("openloops.receiver_tick.RESTART_WAITS", ())
    return w


def test_it_changes_the_password_everywhere_and_never_shows_it(world, host):
    world.run()
    assert host.password == NEW
    assert world.passwords() == [NEW, NEW]
    for home in (world.here, world.there):
        env, _ = world.files(home)
        assert stat.S_IMODE(env.stat().st_mode) == 0o600
        names = {p.name for p in env.parent.iterdir()} - {f"{env.name}.lock"}
        assert names <= {env.name, "board-receiver.cookies", f"{env.name}.changed"}
    assert "export ONLY_THERE=1" in world.files(world.there)[0].read_text()
    assert world.env.read_text().startswith("# the receiver\n")
    assert not world.files(world.there)[1].exists()  # its saved sign-in is gone
    assert "an old sign-in" not in world.files(world.here)[1].read_text()
    shown = "\n".join(world.said + world.sent)
    assert OLD not in shown and NEW not in shown


def test_with_no_copy_it_changes_the_password_here(world, host):
    world.run(copies=[])
    assert host.password == NEW and world.passwords() == [NEW, OLD]
    assert not world.pending.exists()
    world.run(copies=[], generate=lambda: NEW + "-2")
    assert host.password == NEW + "-2"


def test_the_receipt_is_written_only_when_all_is_done_and_says_no_secret(world, host):
    receipt = world.env.with_name(world.env.name + ".changed")

    def broken(box, script, stdin):
        if stdin:
            raise rp.ChangeError(f"{box}: ssh failed")
        return world.remote(box, script, stdin)

    world.run()
    assert json.loads(receipt.read_text())["copies"] == ["box"]
    assert NEW not in receipt.read_text()
    with pytest.raises(rp.ChangeError):
        world.run(remote=broken, generate=lambda: NEW + "-2")
    assert not receipt.exists()  # the last change is not whole: its receipt is gone
    world.run()
    assert receipt.exists()


def test_a_run_that_changes_nothing_leaves_the_last_receipt(world, host):
    world.run()
    host.login_answers = [429]
    with pytest.raises(rp.ChangeError, match="five minutes"):
        world.run()
    assert world.env.with_name(world.env.name + ".changed").exists()


def test_a_wrong_copy_named_while_resuming_is_refused_and_not_remembered(world, host):
    def picky(box, script, stdin):
        if box == "typo":
            raise rp.ChangeError(f"{box}: ssh failed")
        if stdin and world.offline:
            raise rp.ChangeError(f"{box}: ssh failed")
        return world.remote(box, script, stdin)

    world.offline = True
    with pytest.raises(rp.ChangeError):
        world.run(remote=picky)
    world.offline = False
    with pytest.raises(rp.ChangeError, match="typo"):
        world.run(remote=picky, copies=["typo"])
    world.run(remote=picky, copies=[])
    assert world.passwords() == [NEW, NEW] and not world.pending.exists()


def test_a_copy_that_is_gone_can_be_forgotten(world, host):
    def gone(box, script, stdin):
        if stdin:
            raise rp.ChangeError(f"{box}: ssh failed")
        return world.remote(box, script, stdin)

    with pytest.raises(rp.ChangeError, match="--forget-copy"):
        world.run(remote=gone)
    with pytest.raises(rp.ChangeError, match="no copy is owed to other"):
        world.run(copies=[], forget=["other"])
    world.run(copies=[], forget=["box"], remote=gone)
    assert world.passwords() == [NEW, OLD] and not world.pending.exists()


def test_a_setting_added_during_the_run_is_kept(world, host):
    def edit(new):
        world.env.write_text(world.env.read_text() + "export ADDED=1\n")

    host.look = edit
    world.run()
    assert "ADDED=1" in world.env.read_text() and world.passwords() == [NEW, NEW]


def test_no_answer_at_all_keeps_the_new_password(world, host):
    """The host goes away on the change itself: nobody knows, so nothing is thrown away."""
    host.look = lambda new: setattr(host, "login_answers", [500, 500])
    host.refuse = 500
    with pytest.raises(rp.ChangeError, match="refused to say"):
        world.run()
    assert read_env_file(world.pending)["BOARD_PASSWORD"] == NEW


def test_a_change_that_got_no_answer_may_still_come_so_its_password_is_kept(
    world, host
):
    host.refuse = "silent"
    with pytest.raises(rp.ChangeError, match="did not take .* no file was changed"):
        world.run()
    assert read_env_file(world.pending)["BOARD_PASSWORD"] == NEW
    host.password = NEW  # it came late
    host.refuse = 0
    world.run(generate=lambda: pytest.fail("a second password was made"))
    assert world.passwords() == [NEW, NEW]


def test_a_sign_in_with_no_answer_is_not_a_refusal():
    env = {"BOARD_ORIGIN": "http://127.0.0.1:9", "BOARD_API": "/a", "BOARD_EMAIL": "me"}
    with pytest.raises(rp.ChangeError, match="no answer from the server"):
        rp._Account(env).signs_in("x")


@pytest.mark.parametrize("ending", ["\r", "\x0c"])
def test_a_line_that_cannot_be_replaced_alone_is_refused(ending):
    with pytest.raises(rp.ChangeError, match="replaced alone"):
        rp.with_password(f"BOARD_PASSWORD=a{ending}OTHER=1\n", "b")


def test_a_missing_copy_says_so(world, host):
    world.files(world.there)[0].rename(world.there / "moved")
    with pytest.raises(rp.ChangeError, match="box: the copy does not exist. Nothing"):
        world.run()


def test_ssh_that_never_ends_is_a_failure(monkeypatch):
    def run(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, 1, output=OLD.encode())

    monkeypatch.setattr(rp.subprocess, "run", run)
    with pytest.raises(rp.ChangeError, match="box: ssh failed .TimeoutExpired"):
        rp.ssh("box", "cat", OLD)


def test_a_copy_that_reads_back_different_is_a_failure(world, host):
    def undone(box, script, stdin):
        if stdin:
            return ""  # it says yes and writes nothing
        return world.remote(box, script, stdin)

    with pytest.raises(rp.ChangeError, match="reads back different"):
        world.run(remote=undone)


def test_the_new_password_is_on_disk_before_the_host_is_asked(world, host):
    host.look = lambda new: (
        read_env_file(world.pending)["BOARD_PASSWORD"] == new
        and stat.S_IMODE(world.pending.stat().st_mode) == 0o600
    )
    world.run()
    assert host.on_disk is True


def test_a_second_run_at_once_is_turned_away(world, host):
    def meanwhile(new):
        with pytest.raises(rp.ChangeError, match="another run"):
            world.run()
        return True

    host.look = meanwhile
    world.run()
    assert host.on_disk and host.changes == 1 and world.passwords() == [NEW, NEW]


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
    with pytest.raises(rp.ChangeError, match="no file was changed") as err:
        world.run()
    assert NEW not in str(err.value)
    assert world.passwords() == [OLD, OLD] and host.password == OLD
    assert world.pending.exists() is kept
    host.refuse = 0
    world.run()
    assert world.passwords() == [NEW, NEW] == [host.password] * 2


def test_a_copy_that_cannot_be_written_is_owed_and_the_receiver_is_not_kept_out(
    world, host
):
    def broken(box, script, stdin):
        if stdin:
            raise rp.ChangeError(f"{box}: ssh failed")
        return world.remote(box, script, stdin)

    with pytest.raises(rp.ChangeError, match="Run the same command again"):
        world.run(remote=broken)
    assert host.password == NEW and world.passwords() == [NEW, OLD]
    # Run again without naming the copy: it is remembered, not forgotten.
    never = {"generate": lambda: pytest.fail("a second password was made")}
    with pytest.raises(rp.ChangeError, match="copy was not written"):
        world.run(copies=[], remote=broken, **never)
    world.run(copies=[], **never)
    assert host.changes == 1 and world.passwords() == [NEW, NEW]
    assert not world.pending.exists()


@pytest.mark.parametrize("answers", [[429], [503], [403]])
def test_no_clear_answer_after_the_change_is_not_a_refusal(world, host, answers):
    host.login_answers = answers
    with pytest.raises(rp.ChangeError) as err:
        world.run()
    assert "again" in str(err.value) and "did not take" not in str(err.value)
    assert world.passwords() == [OLD, OLD]
    assert read_env_file(world.pending)["BOARD_PASSWORD"] == NEW == host.password
    world.run(generate=lambda: pytest.fail("a second password was made"))
    assert host.changes == 1 and world.passwords() == [NEW, NEW]


def test_the_receivers_own_check_failing_is_said_and_owed(world, host):
    def refused(path):
        raise RuntimeError(NEW)

    with pytest.raises(rp.ChangeError, match="own check failed .RuntimeError") as err:
        world.run(check=refused)
    assert NEW not in str(err.value)
    assert world.passwords() == [NEW, NEW] and world.pending.exists()
    world.run()
    assert host.changes == 1 and not world.pending.exists()


def test_the_saved_sign_in_is_gone_before_the_receiver_signs_in_again(world, host):
    jar = world.files(world.here)[1]
    world.run(check=lambda path: pytest.fail("kept") if jar.exists() else 0)


def test_a_connection_lost_on_the_way_leaves_the_copy_whole(world, host):
    def cut(box, script, stdin):
        return world.remote(box, script, stdin[: len(stdin) // 2])

    env = world.files(world.there)[0]
    before = env.read_text()
    with pytest.raises(rp.ChangeError, match="copy was not written"):
        world.run(remote=cut)
    assert env.read_text() == before
    assert sorted(p.name for p in env.parent.iterdir()) == [
        "board-receiver.cookies",
        "board-receiver.env",
    ]


def test_what_the_other_shell_says_on_start_is_not_written(world, host):
    world.on_start = "echo welcome to the box; "
    world.run()
    assert "welcome" not in world.files(world.there)[0].read_text()
    assert world.passwords() == [NEW, NEW]


def test_a_copy_that_is_a_link_is_refused_before_anything_changes(world, host):
    env = world.files(world.there)[0]
    env.rename(env.with_name("elsewhere"))
    env.symlink_to("elsewhere")
    with pytest.raises(rp.ChangeError, match="is a link.*Nothing was changed"):
        world.run()
    assert host.changes == 0


def test_a_linked_settings_file_is_followed(world, host, tmp_path):
    real = tmp_path / "dotfiles" / "board.env"
    real.parent.mkdir()
    world.env.rename(real)
    world.env.symlink_to(real)
    world.run()
    assert world.env.is_symlink() and world.passwords() == [NEW, NEW]
    assert [p.name for p in real.parent.iterdir()] == ["board.env"]


def test_the_settings_file_waits_for_the_old_password_to_be_refused(world, host):
    host.also = {OLD}
    with pytest.raises(rp.ChangeError, match="still takes the old one"):
        world.run()
    assert world.passwords() == [OLD, OLD] and world.pending.exists()


def test_a_copy_of_another_account_stops_it_before_anything_changes(world, host):
    env = world.files(world.there)[0]
    env.write_text(env.read_text().replace("me@", "somebody@"))
    with pytest.raises(rp.ChangeError, match="not a copy of this account"):
        world.run()
    assert host.changes == 0 and not world.pending.exists()


def test_a_copy_left_with_an_older_password_is_repaired(world, host):
    env = world.files(world.there)[0]
    env.write_text(env.read_text().replace(OLD, "an-older-one"))
    world.run()
    assert world.passwords() == [NEW, NEW]


def test_a_dry_run_refuses_what_the_run_would_refuse(world, host):
    world.env.write_text(world.env.read_text() + f"BOARD_PASSWORD={OLD}\n")
    with pytest.raises(rp.ChangeError, match="expected one BOARD_PASSWORD line"):
        world.run(dry_run=True)


def test_a_host_without_https_is_never_sent_a_password(world, host):
    text = world.env.read_text()
    world.env.write_text(text.replace("http://127.0.0.1", "http://example.org"))
    there = world.files(world.there)[0]
    there.write_text(world.env.read_text())
    with pytest.raises(rp.ChangeError, match="not https.*Nothing was changed"):
        world.run()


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
        return subprocess.CompletedProcess(argv, 1, stdout=OLD.encode(), stderr=b'')

    monkeypatch.setattr(rp.subprocess, "run", run)
    with pytest.raises(rp.ChangeError) as err:
        rp.ssh("box", "cat > x", OLD)
    assert OLD not in str(err.value)
