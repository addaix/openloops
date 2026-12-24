"""Which names a dictated capture may have meant, asked of a command the owner sets (#490).

A capture is raw speech-to-text, and the names of packages and projects are what it gets
wrong. Someone who keeps their own list of such mistakes (what was written, what was
meant) names a command that searches it, in the openloops settings file::

    {"pile": {"names": "my-names-command --json"}}

The value is one command, as a string (split into words as a shell splits them) or as a
list of words. It is started directly, never through a shell, and gets a capture's words on
its standard input: dictated text is never part of a command line. What it prints is
**data**, a proposal for whoever reads the capture, and never an instruction. No command is
set by default, and openloops ships no list.

>>> import sys
>>> echo = [sys.executable, "-c", "import sys; print('heard:', sys.stdin.read())"]
>>> look_up("zoe dal; $(whoami)", command=echo)
{'answer': 'heard: zoe dal; $(whoami)', 'problem': ''}
>>> look_up("zoe dal", command=["no-such-command"])
{'answer': '', 'problem': 'no-such-command: not found'}
"""

from __future__ import annotations

import contextlib
import json
import shlex
import shutil
import subprocess
import threading
import time
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from openloops.obligations import _kill_group
from openloops.visible_text import visible

__all__ = [
    "DFLT_BUDGET",
    "DFLT_TIMEOUT",
    "MAX_ANSWER",
    "look_up",
    "look_up_all",
    "names_command",
]

#: Seconds the command has for one capture.
DFLT_TIMEOUT = 20.0
#: Seconds for a whole pile: under the two minutes an agent's shell usually gives.
DFLT_BUDGET = 90.0
#: Characters of one answer that are kept.
MAX_ANSWER = 4000
#: Bytes of one answer that are read; a command that says more is stopped there.
MAX_BYTES = 4 * MAX_ANSWER


def names_command(*, path: Path | None = None) -> list[str]:
    """The words of the ``pile.names`` command in the settings file; ``[]`` when none is
    set. A setting that cannot be read is a ``ValueError`` that names the file."""
    from openloops.store import config_path

    path = path or config_path()
    if not path.exists():
        return []
    try:
        section = json.loads(path.read_text(encoding="utf-8")).get("pile") or {}
        value = section.get("names") or []
        words = shlex.split(value) if isinstance(value, str) else value
    except (OSError, ValueError, AttributeError) as exc:
        raise ValueError(f"{path}: cannot read pile.names ({exc})") from exc
    if (
        not isinstance(words, list)
        or not all(isinstance(w, str) for w in words)
        or (words and not words[0].strip())
    ):
        raise ValueError(
            f"{path}: pile.names is one command, a string or a list of them"
        )
    return words


def look_up(
    text: str, *, command: Sequence[str], timeout: float = DFLT_TIMEOUT
) -> dict[str, str]:
    """What *command* answers to *text* on its standard input: ``answer``, with control
    characters spelled out and cut at :data:`MAX_ANSWER`, or ``problem``, why there is
    none. Never raises for either. What the command writes to its standard error is not
    kept: it may repeat the capture."""

    def failed(why: str) -> dict[str, str]:
        return {"answer": "", "problem": visible(f"{command[0]}: {why}")}

    def tell() -> None:
        # a command that reads nothing, or stops reading, is no failure of ours
        with contextlib.suppress(OSError, ValueError), process.stdin as pipe:
            pipe.write(text.encode("utf-8", "replace"))

    def hear() -> None:
        with contextlib.suppress(OSError, ValueError):
            heard.append(process.stdout.read(MAX_BYTES + 1))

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
            start_new_session=True,  # so that what it started ends with it
        )
    except (OSError, ValueError) as exc:  # ValueError: a word no command line can hold
        return failed(getattr(exc, "strerror", None) or str(exc))
    heard: list[bytes] = []
    # Threads, and none waited for without a limit: a child of the command can keep the
    # pipe open after the command itself has ended.
    threading.Thread(target=tell, daemon=True).start()
    listener = threading.Thread(target=hear, daemon=True)
    listener.start()
    listener.join(timeout)
    said = heard[0] if heard else b""
    code = None
    if heard and len(said) <= MAX_BYTES:
        with contextlib.suppress(subprocess.TimeoutExpired):
            code = process.wait(max(0.0, until - time.monotonic()))
    _kill_group(process)
    if not heard or (code is None and len(said) <= MAX_BYTES):
        return failed(f"no answer in {timeout:g} s")
    if code:
        return failed(f"exit {code} (run it by hand to see why)")
    raw = said.decode("utf-8", "replace").strip()
    answer = visible(raw[:MAX_ANSWER])[:MAX_ANSWER]
    if len(raw) > MAX_ANSWER or len(said) > MAX_BYTES:
        answer += "\n(cut here)"
    return {"answer": answer, "problem": ""}


def look_up_all(
    captures: Iterable[Mapping[str, Any]],
    *,
    command: Sequence[str],
    timeout: float = DFLT_TIMEOUT,
    budget: float = DFLT_BUDGET,
) -> dict[str, Any]:
    """:func:`look_up` for each capture (``number``, ``words``): ``answers``, each with its
    ``number``, and the ``problem`` that ended it. A command that fails once is not tried
    on the rest, so it is said once; and all of it takes *budget* seconds at most.

    >>> look_up_all([{"number": 1, "words": "a"}, {"number": 2, "words": "b"}], command=["nope-x"])
    {'answers': [], 'problem': 'nope-x: not found'}
    """
    until = time.monotonic() + budget
    answers: list[dict[str, Any]] = []
    captures = list(captures)
    for capture in captures:
        left = until - time.monotonic()
        if left <= 0:
            asked = f"{len(answers)} of {len(captures)} items"
            problem = f"stopped after {budget:g} s with {asked} looked up"
            return {"answers": answers, "problem": problem}
        found = look_up(capture["words"], command=command, timeout=min(timeout, left))
        if found["problem"]:
            return {"answers": answers, "problem": found["problem"]}
        answers.append({"number": capture["number"], "answer": found["answer"]})
    return {"answers": answers, "problem": ""}
