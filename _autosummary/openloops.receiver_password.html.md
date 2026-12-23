# openloops.receiver_password

Change the board receiver’s password, unseen: `ol receiver-password`.

The receiver ([`openloops.receiver_tick`](openloops.receiver_tick.html.md#module-openloops.receiver_tick)) signs in to the board’s host with an account
of its own, whose password lives in its settings file and in any copy kept on another
machine. [`change_password()`](#openloops.receiver_password.change_password) replaces it everywhere in one go, and nobody reads or
types it: it is generated here, set through the host’s own “change my password” call, and
written to the settings file and then to the copies. It is never printed, and never on a
command line (a copy is written over `ssh`’s standard input).

**It can be stopped anywhere and run again.** The new password is kept in a file beside the
settings (`.pending`, readable by its owner only) *before* the host is asked, so there is no
moment at which the host has a password that no file holds. That file also names the copies to
write. A second run finds it, asks the host which password is in force, and goes on from
there. The file is removed, and a receipt (`.changed`: when, and which copies; no secret)
written, only when the settings, every copy and the last check are done. The settings on this machine
come before the copies: a copy that cannot be reached must not leave the receiver signed out.
One run at a time: a lock beside the settings turns a second one away.

`--dry-run` does everything that changes nothing: it reads the settings and the copies and
signs in with the password in force. Imported by nothing in the core.

### Module Attributes

| [`PASSWORD_BYTES`](#openloops.receiver_password.PASSWORD_BYTES)   | 43 characters of letters, digits, `-` and `_`.                                  |
|-------------------------------------------------------------------|---------------------------------------------------------------------------------|
| [`COOKIES_NAME`](#openloops.receiver_password.COOKIES_NAME)     | The receiver's saved sign-in, beside its settings file.                         |
| [`CHANGE_PATH`](#openloops.receiver_password.CHANGE_PATH)      | The host's "change my password" call (enlace_auth).                             |
| [`Remote`](#openloops.receiver_password.Remote)           | `(host, shell script, standard input) -> standard output`; raises on a failure. |

### Functions

| [`change_password`](#openloops.receiver_password.change_password)([env_file, copies, forget, ...])   | Give the receiver's account a new password, here and in each of *copies* (`HOST[:PATH]`, over `ssh`).   |
|-----------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------|
| [`parse_copy`](#openloops.receiver_password.parse_copy)(copy, \*, default_path)                 | `HOST[:PATH]` as `(host, path)`; a path is absolute or under the home folder.                           |
| [`ssh`](#openloops.receiver_password.ssh)(host, script, stdin)                           | Run *script* on *host*, by `sh` whatever its login shell.                                               |
| [`with_password`](#openloops.receiver_password.with_password)(text, password)                      | *text*, an env file, with its one password line's value replaced; the rest as it was.                   |

### Exceptions

| [`ChangeError`](#openloops.receiver_password.ChangeError)   | The change stopped.   |
|----------------------------------------------------------------|-----------------------|

### openloops.receiver_password.CHANGE_PATH *= '/auth/me/password'*

The host’s “change my password” call (enlace_auth).

### openloops.receiver_password.COOKIES_NAME *= 'board-receiver.cookies'*

The receiver’s saved sign-in, beside its settings file.

### *exception* openloops.receiver_password.ChangeError

Bases: [`RuntimeError`](https://docs.python.org/3/builtins/exceptions.html#RuntimeError)

The change stopped. The message says what is in force and what to do next.

### openloops.receiver_password.PASSWORD_BYTES *= 32*

43 characters of letters, digits, `-` and `_`.

* **Type:**
  Random bytes in a new password

### openloops.receiver_password.Remote

`(host, shell script, standard input) -> standard output`; raises on a failure.

alias of [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.receiver_password.change_password(env_file=PosixPath('~/.config/openloops/board-receiver.env'), \*, copies=(), forget=(), dry_run=False, say=<built-in function print>, remote=<function ssh>, account=<class 'openloops.receiver_password._Account'>, generate=<function <lambda>>, check=<function \_check_receiver>)

Give the receiver’s account a new password, here and in each of *copies*
(`HOST[:PATH]`, over `ssh`). *forget* names hosts whose copy an earlier run still owes
and that no longer matter. Raises [`ChangeError`](#openloops.receiver_password.ChangeError) with what to do next.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.receiver_password.parse_copy(copy, `*`, default_path)

`HOST[:PATH]` as `(host, path)`; a path is absolute or under the home folder.

```pycon
>>> parse_copy('box', default_path='~/.config/x.env')
('box', '~/.config/x.env')
>>> parse_copy('me@box:/etc/x.env', default_path='')
('me@box', '/etc/x.env')
>>> parse_copy('-oProxyCommand=x', default_path='~/x')
Traceback (most recent call last):
...
openloops.receiver_password.ChangeError: not a HOST or HOST:PATH: '-oProxyCommand=x'
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.receiver_password.ssh(host, script, stdin)

Run *script* on *host*, by `sh` whatever its login shell. Its output is never
shown: it can be the settings file.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.receiver_password.with_password(text, password)

*text*, an env file, with its one password line’s value replaced; the rest as it was.

```pycon
>>> with_password("export A=1\nexport BOARD_PASSWORD='old'\n# end\n", 'new')
'export A=1\nexport BOARD_PASSWORD=new\n# end\n'
>>> with_password('A=1\n', 'new')
Traceback (most recent call last):
...
openloops.receiver_password.ChangeError: expected one BOARD_PASSWORD line, found 0
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
