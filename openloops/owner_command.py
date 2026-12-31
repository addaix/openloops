"""One command of the owner's, named in the settings file, started and heard safely.

openloops asks a few things of programs only the owner has (:mod:`openloops.pile_names`,
:mod:`openloops.outside`). Each is started directly, never through a shell, with its input
on standard input and never on a command line; it has a time limit that ends everything it
started; its answer is kept up to a size; its standard error is not kept, since it may
repeat what it was given.

>>> import sys
>>> hear([sys.executable, "-c", "print('hi')"]).text.strip()
'hi'
>>> hear(["no-such-command"]).problem
'no-such-command: not found'
"""

from __future__ import annotations

import contextlib
import shlex
import shutil
import subprocess
import threading
import time
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any

from openloops.obligations import _kill_group
from openloops.visible_text import visible

__all__ = ["DFLT_TIMEOUT", "Heard", "hear", "words_of"]

#: Seconds a command has to answer.
DFLT_TIMEOUT = 20.0


@dataclass(frozen=True)
class Heard:
    """What a command answered: its ``text``, or ``problem``, why there is none."""

    text: str = ""
    problem: str = ""
    cut: bool = False  #: more was said than was kept
    took_all: bool = (
        True  #: all of its input was taken from us (a pipe holds some 64 KB)
    )


def words_of(value: Any, *, name: str) -> list[str]:
    """The words of one command written as a string (split as a shell splits it) or as a
    list of words; ``[]`` for none. *name* is the setting, for the ``ValueError``.

    >>> words_of("a 'b c'", name="x"), words_of(None, name="x")
    (['a', 'b c'], [])
    """
    words = shlex.split(value) if isinstance(value, str) else value or []
    if (
        not isinstance(words, list)
        or not all(isinstance(w, str) for w in words)
        or (words and not words[0].strip())
    ):
        raise ValueError(f"{name} is one command, a string or a list of them")
    return words


def hear(
    command: Sequence[str],
    *,
    text: str = "",
    timeout: float = DFLT_TIMEOUT,
    max_bytes: int = 1 << 20,
    codes: Collection[int] = (0,),
) -> Heard:
    """What *command* writes to its standard output when given *text* on its input. Never
    raises for a command that is missing, fails, or takes too long: ``problem`` says it.

    *codes*: the exit statuses that are no failure."""

    def failed(why: str) -> Heard:
        return Heard(problem=visible(f"{command[0]}: {why}"))

    def tell() -> None:
        # a command that reads nothing, or stops reading, is no failure of ours
        with contextlib.suppress(OSError, ValueError), process.stdin as pipe:
            pipe.write(text.encode("utf-8", "replace"))
            pipe.flush()
            taken.append(True)

    def listen() -> None:
        with contextlib.suppress(OSError, ValueError), process.stdout as pipe:
            heard.append(pipe.read(max_bytes + 1))
            while pipe.read(1 << 16):  # said for nothing, but its exit status counts
                pass
            heard.append(b"")  # it ended

    program = shutil.which(command[0])
    if program is None:
        return failed("not found")
    until = time.monotonic() + timeout
    try:
        process = subprocess.Popen(
            [program, *command[1:]],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,  # one group, to end what it started with it
        )
    except (OSError, ValueError) as exc:  # ValueError: a word no command line can hold
        return failed(getattr(exc, "strerror", None) or str(exc))
    heard: list[bytes] = []
    taken: list[bool] = []
    code = None
    try:
        # Threads, and none waited for without a limit: a child of the command can keep
        # the pipe open after the command itself has ended.
        teller = threading.Thread(target=tell, daemon=True)
        teller.start()
        listener = threading.Thread(target=listen, daemon=True)
        listener.start()
        listener.join(timeout)
        if len(heard) == 2:
            with contextlib.suppress(subprocess.TimeoutExpired):
                code = process.wait(max(0.0, until - time.monotonic()))
    finally:  # out of time, or interrupted: its session does not get the Ctrl-C
        if code is None:
            _kill_group(process)
    if code is None:
        return failed(f"no answer in {timeout:g} s")
    if code not in codes:
        return failed(f"exit {code} (run it by hand to see why)")
    teller.join(1)  # it ended: what it did not take by now, it never will
    return Heard(
        took_all=bool(taken),
        text=heard[0][:max_bytes].decode("utf-8", "replace"),
        cut=len(heard[0]) > max_bytes,
    )
