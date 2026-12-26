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
import time
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from openloops.obligations import _lf
from openloops.owner_command import DFLT_TIMEOUT, hear, words_of
from openloops.visible_text import visible

__all__ = [
    "DFLT_BUDGET",
    "DFLT_TIMEOUT",
    "MAX_ANSWER",
    "look_up",
    "look_up_all",
    "names_command",
]

#: Seconds for a whole pile: under the two minutes an agent's shell usually gives.
DFLT_BUDGET = 90.0
#: Characters of one answer that are kept.
MAX_ANSWER = 4000
#: Bytes of one answer that are kept in memory; the rest is read and dropped.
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
        return words_of(section.get("names"), name="pile.names")
    except (OSError, ValueError, AttributeError) as exc:
        raise ValueError(f"{path}: cannot read pile.names ({exc})") from exc


def look_up(
    text: str, *, command: Sequence[str], timeout: float = DFLT_TIMEOUT
) -> dict[str, str]:
    """What *command* answers to *text* on its standard input: ``answer``, with control
    characters spelled out and cut at :data:`MAX_ANSWER`, or ``problem``, why there is
    none. Never raises for either. What the command writes to its standard error is not
    kept: it may repeat the capture."""
    heard = hear(command, text=text, timeout=timeout, max_bytes=MAX_BYTES)
    if heard.problem:
        return {"answer": "", "problem": heard.problem}
    said = visible(_lf(heard.text).strip())
    cut = heard.cut or len(said) > MAX_ANSWER
    return {
        "answer": said[:MAX_ANSWER] + ("\n(cut here)" if cut else ""),
        "problem": "",
    }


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
        left = max(0.0, until - time.monotonic())
        found = look_up(capture["words"], command=command, timeout=min(timeout, left))
        if problem := found["problem"]:
            if left < timeout and time.monotonic() >= until:  # not the command's fault
                asked = f"{len(answers)} of {len(captures)} items"
                problem = f"stopped after {budget:g} s with {asked} looked up"
            return {"answers": answers, "problem": problem}
        answers.append({"number": capture["number"], "answer": found["answer"]})
    return {"answers": answers, "problem": ""}
