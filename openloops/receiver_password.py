"""Change the board receiver's password, unseen: ``ol receiver-password``.

The receiver (:mod:`openloops.receiver_tick`) signs in to the board's host with an account
of its own, whose password lives in its settings file and in any copy kept on another
machine. :func:`change_password` replaces it everywhere in one go, and nobody reads or
types it: it is generated here, set through the host's own "change my password" call, and
written to the settings file and then to the copies. It is never printed, and never on a
command line (a copy is written over ``ssh``'s standard input).

**It can be stopped anywhere and run again.** The new password is kept in a file beside the
settings (``.pending``, readable by its owner only) *before* the host is asked, so there is no
moment at which the host has a password that no file holds. That file also names the copies to
write. A second run finds it, asks the host which password is in force, and goes on from
there. The file is removed, and a receipt (``.changed``: when, and which copies; no secret)
written, only when the settings, every copy and the last check are done. The settings on this machine
come before the copies: a copy that cannot be reached must not leave the receiver signed out.
One run at a time: a lock beside the settings turns a second one away.

``--dry-run`` does everything that changes nothing: it reads the settings and the copies and
signs in with the password in force. Imported by nothing in the core.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import secrets
import shlex
import subprocess
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from openloops.receiver_tick import (
    _REQUIRED,
    DFLT_ENV_FILE,
    ConfigError,
    _checked_origin,
    _Store,
    parse_env,
)

#: Random bytes in a new password: 43 characters of letters, digits, ``-`` and ``_``.
PASSWORD_BYTES = 32
#: The receiver's saved sign-in, beside its settings file.
COOKIES_NAME = "board-receiver.cookies"
#: The host's "change my password" call (enlace_auth).
CHANGE_PATH = "/auth/me/password"
_KEY = "BOARD_PASSWORD"
_LINE = re.compile(rf"^(\s*(?:export\s+)?{_KEY}\s*=).*$", re.MULTILINE)
#: ``HOST`` or ``HOST:PATH``; a host never starts with a dash (ssh would read an option).
_COPY = re.compile(r"^([A-Za-z0-9_][\w.@-]*)(?::(.+))?$")
_SSH_TIMEOUT = 60
_AGAIN = "Run the same command again: it goes on from where this one stopped"
#: The pending file's line naming the copies still to write: a comment to every reader.
_OWED = "# ol receiver-password, copies to write: "
#: Printed before a copy's text, so what the machine's shell says on start is left out.
_MARK = "--- ol receiver-password ---"
#: Said instead of the mark, and what each means.
_NOT_A_FILE = {
    "--- ol receiver-password: link ---": "is a link: name the file it points to",
    "--- ol receiver-password: none ---": "does not exist",
}

#: What a change whose outcome is unknown can raise.
_NO_ANSWER = (OSError, ValueError, KeyError, TypeError, http.client.HTTPException)

#: ``(host, shell script, standard input) -> standard output``; raises on a failure.
Remote = Callable[[str, str, str], str]


class ChangeError(RuntimeError):
    """The change stopped. The message says what is in force and what to do next."""


def with_password(text: str, password: str) -> str:
    """*text*, an env file, with its one password line's value replaced; the rest as it was.

    >>> with_password("export A=1\\nexport BOARD_PASSWORD='old'\\n# end\\n", 'new')
    'export A=1\\nexport BOARD_PASSWORD=new\\n# end\\n'
    >>> with_password('A=1\\n', 'new')
    Traceback (most recent call last):
    ...
    openloops.receiver_password.ChangeError: expected one BOARD_PASSWORD line, found 0
    """
    before = parse_env(text)
    text, n = _LINE.subn(lambda m: m.group(1) + password, text)
    if n != 1:
        raise ChangeError(f"expected one {_KEY} line, found {n}")
    if parse_env(text) != {**before, _KEY: password}:
        raise ChangeError(f"the {_KEY} line is not one that can be replaced alone")
    return text


def parse_copy(copy: str, *, default_path: str) -> tuple[str, str]:
    """``HOST[:PATH]`` as ``(host, path)``; a path is absolute or under the home folder.

    >>> parse_copy('box', default_path='~/.config/x.env')
    ('box', '~/.config/x.env')
    >>> parse_copy('me@box:/etc/x.env', default_path='')
    ('me@box', '/etc/x.env')
    >>> parse_copy('-oProxyCommand=x', default_path='~/x')
    Traceback (most recent call last):
    ...
    openloops.receiver_password.ChangeError: not a HOST or HOST:PATH: '-oProxyCommand=x'
    """
    match = _COPY.match(copy)
    path = (match.group(2) or default_path) if match else ""
    if not path.startswith(("/", "~/")):
        raise ChangeError(f"not a HOST or HOST:PATH: {copy!r}")
    return match.group(1), path


def _remote_path(path: str) -> str:
    """*path* quoted for the remote shell, its ``~/`` as ``"$HOME"/``.

    >>> _remote_path('~/a b')
    '"$HOME"/\\'a b\\''
    """
    if path.startswith("~/"):
        return '"$HOME"/' + shlex.quote(path[2:])
    return shlex.quote(path)


def ssh(host: str, script: str, stdin: str) -> str:
    """Run *script* on *host*, by ``sh`` whatever its login shell. Its output is never
    shown: it can be the settings file."""
    script = f"sh -c {shlex.quote(script)}"
    try:
        done = subprocess.run(  # noqa: S603 - fixed scripts, host checked by parse_copy
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", host, script],
            input=stdin.encode(),
            capture_output=True,
            timeout=_SSH_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ChangeError(f"{host}: ssh failed ({type(exc).__name__})") from None
    if done.returncode:
        raise ChangeError(f"{host}: ssh failed (exit status {done.returncode})")
    try:
        return done.stdout.decode()
    except UnicodeDecodeError:
        raise ChangeError(f"{host}: the copy is not a text file") from None


def _flush(fd: int) -> None:
    """Down to the disk: macOS keeps ``fsync``'s data in the drive's cache."""
    try:
        import fcntl

        fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
    except (ImportError, AttributeError, OSError):
        os.fsync(fd)


def _write_private(path: Path, text: str) -> None:
    """Write *path* whole, readable by its owner only, through a file beside it."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")  # mode 0600
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode())
            f.flush()
            _flush(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    try:  # the new name too: a power cut must not lose it (Windows opens no folder)
        folder = os.open(path.parent, os.O_RDONLY)
    except OSError:
        return
    try:
        _flush(folder)
    except OSError:
        pass
    finally:
        os.close(folder)


@contextmanager
def _one_at_a_time(path: Path) -> Iterator[None]:
    """Hold the lock beside *path*, or say that another run holds it."""
    from openloops.remind import _try_lock

    with open(path, "a") as handle:
        try:
            _try_lock(handle)
        except OSError:
            raise ChangeError(
                "another run of this command is at work. Nothing was changed"
            ) from None
        yield


class _Account:
    """The receiver's account on the host. Its sign-ins are kept nowhere."""

    def __init__(self, env: Mapping[str, str]):
        self.env = dict(env)

    def _store(self, password: str, folder: str) -> _Store:
        return _Store({**self.env, _KEY: password}, Path(folder) / "jar")

    def signs_in(self, password: str) -> bool:
        """Whether the host takes *password*. Only a 401 is a no: anything else it says
        (a limit, a proxy, an error, nothing) tells nothing of the password, and raises."""
        with tempfile.TemporaryDirectory() as folder:
            try:
                self._store(password, folder).sign_in()
                return True
            except ConfigError as exc:  # 401 or 403
                code = getattr(exc.__context__, "code", None)
            except urllib.error.HTTPError as exc:
                code = exc.code
            except _NO_ANSWER as exc:
                raise ChangeError(
                    f"no answer from the server to a sign-in ({type(exc).__name__}). "
                    f"{_AGAIN}"
                ) from None
        if code == 401:
            return False
        if code == 429:
            raise ChangeError(
                "the server had too many sign-ins from here. Wait five minutes, then run "
                "the same command again: it goes on from where this one stopped"
            )
        raise ChangeError(f"the server refused to say (HTTP {code}). {_AGAIN}")

    def change(self, old: str, new: str) -> int | None:
        """Ask the host to replace *old* by *new*: the HTTP status, ``None`` if no answer
        came. The caller finds out by signing in: an answer can be lost after the change.
        Nothing of the answer's text is kept: a refusal can quote what it was sent."""
        with tempfile.TemporaryDirectory() as folder:
            store = self._store(old, folder)
            try:
                store.sign_in()
                csrf = json.loads(
                    store._open(urllib.request.Request(f"{store.origin}/auth/csrf"))
                )["csrf"]
                req = urllib.request.Request(
                    f"{store.origin}{CHANGE_PATH}",
                    data=json.dumps(
                        {"old_password": old, "new_password": new}
                    ).encode(),
                    headers={"X-CSRF-Token": csrf, "Content-Type": "application/json"},
                )
                with store.opener.open(req, timeout=20) as resp:  # once: never repeated
                    return resp.status
            except urllib.error.HTTPError as exc:
                return exc.code
            except (ConfigError, *_NO_ANSWER):
                return None


def _read_settings(path: Path) -> tuple[str, dict[str, str]]:
    """The file's text and its settings, refused unless the receiver could use them."""
    try:
        text = path.read_bytes().decode()
    except UnicodeDecodeError:
        raise ChangeError(f"{path} is not a text file") from None
    env = parse_env(text)
    if missing := [k for k in _REQUIRED if not env.get(k)]:
        raise ChangeError(f"{path} lacks {', '.join(missing)}")
    with_password(text, "x")  # it can be rewritten
    return text, env


def _check_receiver(path: Path) -> int:
    """Read the board as the receiver does, from the file on disk; how many receipts."""
    store = _Store(_read_settings(path)[1], path.with_name(COOKIES_NAME))
    return len(store.collection("receipts"))


def change_password(
    env_file: str | Path = DFLT_ENV_FILE,
    *,
    copies: Iterable[str] = (),
    forget: Iterable[str] = (),
    dry_run: bool = False,
    say: Callable[[str], None] = print,
    remote: Remote = ssh,
    account: Callable[[Mapping[str, str]], _Account] = _Account,
    generate: Callable[[], str] = lambda: secrets.token_urlsafe(PASSWORD_BYTES),
    check: Callable[[Path], int] = _check_receiver,
) -> None:
    """Give the receiver's account a new password, here and in each of *copies*
    (``HOST[:PATH]``, over ``ssh``). *forget* names hosts whose copy an earlier run still owes
    and that no longer matter. Raises :class:`ChangeError` with what to do next."""
    path = Path(env_file).expanduser()
    if not path.is_file():
        raise ChangeError(f"{env_file} does not exist")
    default_path = _under_home(path)
    where = [parse_copy(c, default_path=default_path) for c in copies]
    forget = set(forget)
    if dry_run:
        _, env = _read_settings(path)
        pending = _read_pending(path)
        where = _with_owed(where, pending[1] if pending else [], forget)
        say(f"[1/5] Checking the settings file and {_count(where)}")
        _read_copies(where, env, remote=remote)
        _in_force(_account(account, env), env[_KEY], pending[0] if pending else "")
        say("      the account signs in")
        say("Dry run: nothing was changed.")
        return
    with _one_at_a_time(path.with_name(path.name + ".lock")):
        _change(
            path,
            where,
            forget,
            say=say,
            remote=remote,
            account=account,
            generate=generate,
            check=check,
        )


def _change(
    path: Path,
    where: list[tuple[str, str]],
    forget: set[str],
    *,
    say: Callable[[str], None],
    remote: Remote,
    account: Callable[[Mapping[str, str]], _Account],
    generate: Callable[[], str],
    check: Callable[[Path], int],
) -> None:
    """:func:`change_password` once it holds the lock."""
    text, env = _read_settings(path)
    old = env[_KEY]
    pending_file = _pending_file(path)
    new, owed = _read_pending(path) or ("", [])
    where = _with_owed(where, owed, forget)
    say(f"[1/5] Checking the settings file and {_count(where)}")
    host = _account(account, env)
    # Reached and of this account before anything changes or is promised to them.
    _read_copies([w for w in where if w not in owed], env, remote=remote)
    if new:
        say("      an earlier run stopped halfway: going on from there")
        _write_pending(pending_file, text, new, where)  # with the copies named now
    if new == old:
        say("[2/5] The server and the settings file have the new password")
    else:
        if _in_force(host, old, new) == old:
            say("[2/5] Setting a new password on the server (made here, not shown)")
            if not new:
                new = generate()
                # The receipt there is, if any, speaks of the change before.
                _receipt_file(path).unlink(missing_ok=True)
                _write_pending(pending_file, text, new, where)
            status = host.change(old, new)
            if not host.signs_in(new):
                if status is not None and 400 <= status < 500:
                    pending_file.unlink()  # refused: the next run makes another one
                raise ChangeError(
                    "the server did not take the new password "
                    f"({f'HTTP {status}' if status else 'no answer'}), and no file was "
                    f"changed. {_AGAIN}"
                )
        else:
            say("[2/5] The server already has the new password")
        say("[3/5] Checking that the old password is refused")
        if host.signs_in(old):
            raise ChangeError(
                "the server takes the new password and still takes the old one. The "
                "settings file keeps the old one for now: tell the agent that gave you "
                "this command"
            )
    say(f"[4/5] Writing it to the settings file, then to {_count(where)}")
    if new != old:
        path.with_name(COOKIES_NAME).unlink(missing_ok=True)  # the old sign-in, void
        text, _ = _read_settings(path)  # as they are now: the run took a while
        _write_private(path.resolve(), with_password(text, new))  # a link is followed
    failed = _write_copies(where, env, new, remote=remote)
    say("[5/5] Signing in with the settings file, as the receiver does")
    try:
        seen = check(path)
    except Exception as exc:  # said, whatever it is: the change itself is done
        code = getattr(exc, "code", None)
        what = f"HTTP {code}" if code else type(exc).__name__
        failed.append(f"the receiver's own check failed ({what})")
    else:
        say(f"      it reads the board ({seen} receipts)")
    if failed:
        raise ChangeError(
            "the server and this machine's settings file have the new password, but "
            f"{'; '.join(failed)}. {_AGAIN}. A copy that no longer matters is dropped "
            "with --forget-copy HOST"
        )
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    receipt = {"changed": now, "copies": [host for host, _ in where]}
    _write_private(_receipt_file(path), json.dumps(receipt) + "\n")
    pending_file.unlink(missing_ok=True)
    say(f"Done: a new password of {len(new)} characters, in {1 + len(where)} place(s).")


def _account(make: Callable[[Mapping[str, str]], _Account], env: Mapping[str, str]):
    """The account at a host that may be sent a password."""
    try:
        _checked_origin(env["BOARD_ORIGIN"])
    except ConfigError as exc:
        raise ChangeError(f"{exc}. Nothing was changed") from None
    return make(env)


def _pending_file(path: Path) -> Path:
    return path.with_name(path.name + ".pending")


def _receipt_file(path: Path) -> Path:
    return path.with_name(path.name + ".changed")


def _with_owed(
    named: Iterable[tuple[str, str]], owed: Iterable[tuple[str, str]], forget: set[str]
) -> list[tuple[str, str]]:
    """The copies to write: those an earlier run still owes, then the others named now.

    >>> _with_owed([('a', '~/x'), ('b', '~/x')], [('a', '~/x'), ('gone', '~/x')], {'gone'})
    [('a', '~/x'), ('b', '~/x')]
    """
    owed = list(owed)
    if unknown := forget - {host for host, _ in owed}:
        raise ChangeError(
            f"no copy is owed to {', '.join(sorted(unknown))}: run it without --forget-copy"
        )
    kept = [w for w in owed if w[0] not in forget]
    return [*kept, *(w for w in named if w not in kept)]


def _write_pending(
    pending: Path, text: str, new: str, where: Sequence[tuple[str, str]]
) -> None:
    """Keep *new* and the copies it is owed to, before anything else has it."""
    owed = _OWED + json.dumps([list(w) for w in where]) + "\n"
    _write_private(pending, owed + with_password(text, new))


def _read_pending(path: Path) -> tuple[str, list[tuple[str, str]]] | None:
    """What a run that stopped had kept: its new password and the copies to write."""
    pending = _pending_file(path)
    if not pending.exists():
        return None
    text, env = _read_settings(pending)
    first = text.partition("\n")[0]
    try:
        owed = (
            json.loads(first.removeprefix(_OWED)) if first.startswith(_OWED) else None
        )
        return env[_KEY], [(str(host), str(place)) for host, place in owed]
    except (ValueError, TypeError):
        raise ChangeError(f"{pending} is not a file this command wrote") from None


def _count(where: Sequence[tuple[str, str]]) -> str:
    """
    >>> _count([]), _count([('a', '~/x'), ('b', '~/x')])
    ('no copy', '2 copies (a, b)')
    """
    if not where:
        return "no copy"
    names = ", ".join(host for host, _ in where)
    return f"{len(where)} {'copy' if len(where) == 1 else 'copies'} ({names})"


def _under_home(path: Path) -> str:
    """The same place under another machine's home folder (``~/...``), else as it is."""
    try:
        return f"~/{path.relative_to(Path.home()).as_posix()}"
    except ValueError:
        return path.as_posix()


def _in_force(host: _Account, old: str, new: str) -> str:
    """Which of the two passwords the host takes now (*new* is empty on a first run)."""
    if new and host.signs_in(new):
        return new
    if host.signs_in(old):
        return old
    raise ChangeError(
        "the server refuses the password in the settings file, so it cannot be changed "
        "from here. Nothing was changed"
    )


def _read_copy(host: str, path: str, env: Mapping[str, str], *, remote: Remote) -> str:
    """A copy's text, refused unless it is of the same account on the same host. Its
    password is not compared: only one is ever in force, so another one is just old."""
    file = _remote_path(path)
    link, none = _NOT_A_FILE
    said = remote(
        host,
        f"if [ -L {file} ]; then echo '{link}'; elif [ ! -f {file} ]; then echo '{none}'; "
        f"else echo '{_MARK}' && cat -- {file}; fi",
        "",
    )
    _, mark, text = said.partition(_MARK + "\n")
    if not mark:
        why = next((w for m, w in _NOT_A_FILE.items() if m in said), "gave no answer")
        raise ChangeError(f"{host}: the copy {why}")
    theirs = parse_env(text)
    if any(theirs.get(k) != env[k] for k in ("BOARD_ORIGIN", "BOARD_EMAIL")):
        raise ChangeError(
            f"the file on {host} is not a copy of this account's settings"
        )
    with_password(text, "x")  # it can be rewritten
    return text


def _read_copies(
    where: Iterable[tuple[str, str]], env: Mapping[str, str], *, remote: Remote
) -> None:
    """Refuse to start unless every copy can be read and is of this account."""
    for host, path in where:
        try:
            _read_copy(host, path, env, remote=remote)
        except ChangeError as exc:
            raise ChangeError(f"{exc}. Nothing was changed") from None


def _write_copies(
    where: Iterable[tuple[str, str]],
    env: Mapping[str, str],
    new: str,
    *,
    remote: Remote,
) -> list[str]:
    """Write every copy that can be written; what went wrong with the others."""
    failed = []
    for host, path in where:
        try:
            _write_copy(host, path, env, new, remote=remote)
        except ChangeError as exc:
            failed.append(f"the copy was not written ({exc})")
    return failed


def _write_copy(
    host: str, path: str, env: Mapping[str, str], new: str, *, remote: Remote
) -> None:
    """Replace one copy whole, drop the sign-in saved beside it, and read it back.

    The new text goes to a file of its own (made 0600, removed on any way out) and takes
    the copy's place only at its full length: a lost connection reads as its end."""
    text = with_password(_read_copy(host, path, env, remote=remote), new)
    file = _remote_path(path)
    cookies = _remote_path(path.rpartition("/")[0] + "/" + COOKIES_NAME)
    remote(
        host,
        f"umask 077; [ ! -L {file} ] || exit 1; t=$(mktemp {file}.XXXXXX) || exit 1; "
        "trap 'rm -f -- \"$t\"' EXIT; trap 'exit 1' HUP INT TERM; "
        f'cat > "$t" && [ $(wc -c < "$t") -eq {len(text.encode())} ] '
        f'&& mv -f -- "$t" {file} && rm -f -- {cookies}',
        text,
    )
    if _read_copy(host, path, env, remote=remote) != text:
        raise ChangeError(f"{host}: the copy reads back different")
