"""Change the board receiver's password, unseen: ``ol receiver-password``.

The receiver (:mod:`openloops.receiver_tick`) signs in to the board's host with an account
of its own, whose password lives in its settings file and in any copy kept on another
machine. :func:`change_password` replaces it everywhere in one go, and nobody reads or
types it: it is generated here, set through the host's own "change my password" call, and
written to the copies and then to the settings file. It is never printed, and never on a
command line (a copy is written over ``ssh``'s standard input).

**It can be stopped anywhere and run again.** The new password is kept in a file beside the
settings (readable by its owner only) *before* the host is asked, so there is no moment at
which the host has a password that no file holds. A second run finds that file, asks the
host which password is in force, and goes on from there. The settings file is replaced last,
once the new password signs in, the old one is refused and every copy is written, so its
date says the whole change is done.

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
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path

from openloops.receiver_tick import (
    _REQUIRED,
    DFLT_ENV_FILE,
    ConfigError,
    _Store,
    read_env_file,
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

#: What a change whose outcome is unknown can raise.
_NO_ANSWER = (OSError, ValueError, KeyError, ConfigError, http.client.HTTPException)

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
    text, n = _LINE.subn(lambda m: m.group(1) + password, text)
    if n != 1:
        raise ChangeError(f"expected one {_KEY} line, found {n}")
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
    """Run *script* on *host*. Its output is never shown: it can be the settings file."""
    try:
        done = subprocess.run(  # noqa: S603 - fixed scripts, host checked by parse_copy
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", host, script],
            input=stdin,
            capture_output=True,
            text=True,
            timeout=_SSH_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ChangeError(f"{host}: ssh failed ({type(exc).__name__})") from None
    if done.returncode:
        raise ChangeError(f"{host}: ssh failed (exit status {done.returncode})")
    return done.stdout


def _write_private(path: Path, text: str) -> None:
    """Write *path* whole, readable by its owner only, through a file beside it."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")  # mode 0600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class _Account:
    """The receiver's account on the host. Its sign-ins are kept nowhere."""

    def __init__(self, env: Mapping[str, str]):
        self.env = dict(env)

    def _store(self, password: str, folder: str) -> _Store:
        return _Store({**self.env, _KEY: password}, Path(folder) / "jar")

    def signs_in(self, password: str) -> bool:
        """Whether the host takes *password*. Raises when it does not say."""
        with tempfile.TemporaryDirectory() as folder:
            try:
                self._store(password, folder).sign_in()
            except ConfigError:  # 401 or 403
                return False
            except urllib.error.HTTPError as exc:
                raise ChangeError(
                    f"the host did not answer a sign-in (HTTP {exc.code}). {_AGAIN}"
                ) from None
            except (OSError, ValueError, http.client.HTTPException) as exc:
                raise ChangeError(
                    f"the host did not answer a sign-in ({type(exc).__name__}). {_AGAIN}"
                ) from None
        return True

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
            except _NO_ANSWER:
                return None


def _read_settings(path: Path) -> dict[str, str]:
    env = read_env_file(path)
    if missing := [k for k in _REQUIRED if not env.get(k)]:
        raise ChangeError(f"{path} lacks {', '.join(missing)}")
    return env


def _check_receiver(path: Path) -> int:
    """Read the board as the receiver does, from the file on disk; how many receipts."""
    store = _Store(_read_settings(path), path.with_name(COOKIES_NAME))
    return len(store.collection("receipts"))


def change_password(
    env_file: str | Path = DFLT_ENV_FILE,
    *,
    copies: Iterable[str] = (),
    dry_run: bool = False,
    say: Callable[[str], None] = print,
    remote: Remote = ssh,
    account: Callable[[Mapping[str, str]], _Account] = _Account,
    generate: Callable[[], str] = lambda: secrets.token_urlsafe(PASSWORD_BYTES),
    check: Callable[[Path], int] = _check_receiver,
) -> None:
    """Give the receiver's account a new password, here and in each of *copies*
    (``HOST[:PATH]``, over ``ssh``). Raises :class:`ChangeError` with what to do next."""
    path = Path(env_file).expanduser()
    if not path.is_file():
        raise ChangeError(f"{env_file} does not exist")
    path = path.resolve()  # a link is followed, not replaced
    pending = path.with_name(path.name + ".pending")
    env = _read_settings(path)
    old = env[_KEY]
    resumed = pending.exists()
    new = _read_settings(pending)[_KEY] if resumed else ""
    if resumed and new == old and not dry_run:
        # Stopped after its last write: that change is whole, only its check is owed.
        pending.unlink()
        say(
            "[5/5] The last run had changed it everywhere. Signing in, as the receiver does"
        )
        _finish(path, check=check, say=say)
        return
    known = {old, new} if resumed else {old}
    default_path = _under_home(Path(env_file))
    where = [parse_copy(c, default_path=default_path) for c in copies]

    say(f"[1/5] Checking the settings file and {_count(where)}")
    texts = _read_copies(where, known, remote=remote)
    host = account(env)
    in_force = _in_force(host, old, new)
    say("      the account signs in" + (" (resuming a change)" if resumed else ""))
    if dry_run:
        say("Dry run: nothing was changed.")
        return

    if in_force == old:
        say("[2/5] Setting a new password on the server (made here, not shown)")
        if not resumed:
            new = generate()
        _write_private(pending, with_password(path.read_text(encoding="utf-8"), new))
        status = host.change(old, new)
        if not host.signs_in(new):
            if status is not None and 400 <= status < 500:
                pending.unlink()  # refused: the next run makes another one
            raise ChangeError(
                "the server did not take the new password "
                f"({f'HTTP {status}' if status else 'no answer'}). The old one is still in "
                "force and nothing else was changed: run the same command again"
            )
    else:
        say("[2/5] The server already has the new password")
    say("[3/5] Checking that the old password is refused")
    if host.signs_in(old):
        raise ChangeError(
            "the server takes the new password and still takes the old one. The settings "
            "file keeps the old one for now: tell the agent that gave you this command"
        )
    say(f"[4/5] Writing it to {_count(where)}, then to the settings file")
    _write_copies(where, texts, new, remote=remote)
    path.with_name(COOKIES_NAME).unlink(missing_ok=True)  # the old sign-in, now void
    # Written again from the settings as they are now, so the file's date is the end's.
    _write_private(path, with_password(path.read_text(encoding="utf-8"), new))
    pending.unlink(missing_ok=True)
    say("[5/5] Signing in with the settings file, as the receiver does")
    _finish(path, check=check, say=say)
    say(f"Done: a new password of {len(new)} characters, in {1 + len(where)} place(s).")


def _finish(
    path: Path, *, check: Callable[[Path], int], say: Callable[[str], None]
) -> None:
    """Read the board with the settings on disk; a failure says the change itself is done."""
    try:
        seen = check(path)
    except Exception as exc:
        what = getattr(exc, "code", None)
        what = f"HTTP {what}" if what else type(exc).__name__
        raise ChangeError(
            "the new password is set and saved everywhere, but the receiver's own check "
            f"failed ({what}): run "
            "`python3 -m openloops.receiver_tick --check-only`"
        ) from None
    say(f"      it reads the board ({seen} receipts)")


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
    path = path.expanduser()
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


def _read_copies(
    where: Sequence[tuple[str, str]], known: set[str], *, remote: Remote
) -> list[str]:
    """Each copy's text, refused unless it holds a password this machine knows: another
    one means the copy is not of this account, or somebody changed it."""
    texts = []
    for host, path in where:
        text = remote(host, f"cat -- {_remote_path(path)}", "")
        with tempfile.TemporaryDirectory() as folder:
            probe = Path(folder) / "copy"
            _write_private(probe, text)
            held = read_env_file(probe).get(_KEY)
        if held not in known:
            raise ChangeError(
                f"the copy on {host} does not hold the same password as this machine's "
                "settings file. Nothing was changed"
            )
        with_password(text, "")  # it can be rewritten: one password line
        texts.append(text)
    return texts


def _write_copies(
    where: Sequence[tuple[str, str]], texts: Sequence[str], new: str, *, remote: Remote
) -> None:
    """Replace each copy whole, drop the sign-in saved beside it, and read it back."""
    for (host, path), text in zip(where, texts):
        wanted, target = with_password(text, new), _remote_path(path)
        cookies = _remote_path(path.rpartition("/")[0] + "/" + COOKIES_NAME)
        try:
            remote(
                host,
                f"umask 077 && cat > {target}.new && mv -f -- {target}.new {target} "
                f"&& rm -f -- {cookies}",
                wanted,
            )
            if remote(host, f"cat -- {target}", "") != wanted:
                raise ChangeError(f"{host}: the copy reads back different")
        except ChangeError as exc:
            raise ChangeError(
                f"the server has the new password, but the copy was not written: {exc}. "
                "Run the same command again: it goes on from here"
            ) from None
