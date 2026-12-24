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

import json
import shlex
import shutil
import subprocess
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from openloops.visible_text import visible

__all__ = ["DFLT_TIMEOUT", "MAX_ANSWER", "look_up", "look_up_all", "names_command"]

#: Seconds the command has for one capture.
DFLT_TIMEOUT = 20.0
#: Characters of one answer that are kept.
MAX_ANSWER = 4000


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
    if not isinstance(words, list) or not all(isinstance(w, str) for w in words):
        raise ValueError(
            f"{path}: pile.names is one command, a string or a list of them"
        )
    return words


def look_up(
    text: str, *, command: Sequence[str], timeout: float = DFLT_TIMEOUT
) -> dict[str, str]:
    """What *command* answers to *text* on its standard input: ``answer``, with control
    characters spelled out, or ``problem``, why there is none. Never raises for either."""

    def failed(why: str) -> dict[str, str]:
        return {"answer": "", "problem": visible(f"{command[0]}: {why}")}

    program = shutil.which(command[0])
    if program is None:
        return failed("not found")
    try:
        done = subprocess.run(
            [program, *command[1:]],
            input=text,
            capture_output=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired:
        return failed(f"no answer in {timeout:g} s")
    except OSError as exc:
        return failed(exc.strerror or str(exc))
    if done.returncode != 0:
        said = done.stderr.strip().splitlines()[-1:]
        return failed(": ".join([f"exit {done.returncode}", *(s[:200] for s in said)]))
    answer = visible(done.stdout.strip())
    if len(answer) > MAX_ANSWER:
        answer = answer[:MAX_ANSWER] + "\n(cut here)"
    return {"answer": answer, "problem": ""}


def look_up_all(
    captures: Iterable[Mapping[str, Any]],
    *,
    command: Sequence[str],
    timeout: float = DFLT_TIMEOUT,
) -> dict[str, Any]:
    """:func:`look_up` for each capture (``number``, ``words``): ``answers``, each with its
    ``number``, and the ``problem`` that ended it. A command that fails once is not tried
    on the rest, so it is said once.

    >>> look_up_all([{"number": 1, "words": "a"}, {"number": 2, "words": "b"}], command=["nope-x"])
    {'answers': [], 'problem': 'nope-x: not found'}
    """
    answers = []
    for capture in captures:
        found = look_up(capture["words"], command=command, timeout=timeout)
        if found["problem"]:
            return {"answers": answers, "problem": found["problem"]}
        answers.append({"number": capture["number"], "answer": found["answer"]})
    return {"answers": answers, "problem": ""}
