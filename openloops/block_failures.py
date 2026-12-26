r"""Lines of a shell block that nothing chains: a failed one does not stop the next.

A run-plan step is one shell block, run by ``bash -c`` as it is written. Bash goes on to the
next line after a line that failed, so in ``cd ts`` / ``npm publish`` a failed ``cd`` publishes
from the wrong folder. :func:`goes_on_after_failure` says so of the plainest blocks. It is
said of the step before the yes, and a batch leaves such a task out. The block itself is
never changed: what text is safe to add depends on what its author meant.

**The mark is a help and does not see everything.** No mark does not say that a block stops
at a failure, or is safe. Only a block made of plain command lines is looked at. One with a
``set``, ``||``, an ``exit``, a ``trap``, an ``if``, a loop, a group, a here-document, a
``$(...)`` or a ``&`` in it gets no mark, whatever it does: there a failure may be an answer.
In a plain block two things are marked:

- a line that can fail with a line after it that can fail too (``git pull`` / ``make``), and
- a ``cd`` with another command after it, also on its own line (``cd ts; npm publish``).

A line that only says, shows or tidies up something (``echo``, ``X=1``, ``git status``, ``rm``)
does not count, and one with a test in it (``[ -f x ] && a``, ``grep -q x f``) asks something. A pipe is not marked: ``&&`` after it sees
the last part alone.
Pure: no I/O.

>>> goes_on_after_failure("cd ts && npm publish")
''
>>> print(goes_on_after_failure("cd ts\nnpm publish"))
`cd ts` has a command after it: chain them with `&&`, or make `set -e` the first line
"""

from __future__ import annotations

import re

__all__ = ["goes_on_after_failure", "goes_on_text"]

_TOKEN = re.compile(
    r"""
    (?P<space>[ \t]+|\\\n|(?<![^\s;&|])\#[^\n]*)
    | (?P<redirect>\d*(?:&>>?|>>|>&|<&|>\||[<>](?![<(])))
    | (?P<op>\n|&&|;(?!;)|\|(?![|&]))
    | (?P<word>(?:\\.|'[^']*'|"(?:\\.|[^"\\])*"|[^\s;&|()<>'"\\`])+)
    """,
    re.VERBOSE | re.DOTALL,
)
#: A block with one of these words where a command starts is not looked at.
_NOT_PLAIN = frozenset(
    "set shopt trap exit exec eval return break continue if then else elif fi for while "
    "until do done case esac select function coproc time { } ! [[".split()
)
#: Nothing rests on these: they do not fail, wait, only show something, or tidy up what may
#: not be there.
_QUIET = frozenset(
    "echo printf : true clear sleep wait read export unset umask pwd date stty open ls cat "
    "head tail wc du df ps rm rmdir mkdir kill killall pkill launchctl".split()
)
#: Nor on a command with one of these (``git status``, ``gh pr view 3``, ``uv --version``).
_LOOKS = frozenset("status log diff show view list ls checks --version --help".split())
#: Nor on one that takes away what may not be there (``docker rm x``, ``x delete-key``).
_TAKES_AWAY = re.compile(r"(?:rm|delete|remove|uninstall|unload|stop|down|logout)\b")
#: Whose failure is an answer.
_ASKS = frozenset("[ test grep egrep fgrep rg diff cmp command which type".split())
_ASSIGNS = re.compile(r"[A-Za-z_]\w*\+?=")


def _commands(block: str) -> list[tuple[list[str], str, int]] | None:
    """Each command of *block*: its words, the operator after it, and where it starts;
    ``None`` when the block is not plain."""
    if "$(" in block or "`" in block:
        return None
    found: list[tuple[list[str], str, int]] = []
    words: list[str] = []
    at = start = 0
    while at < len(block):
        if not (m := _TOKEN.match(block, at)):
            return None
        if m["word"]:
            start = start if words else at
            words.append(m["word"])
        elif m["op"]:
            if words:
                found.append((words, m["op"], start))
            elif m["op"] != "\n":
                return None
            words = []
        at = m.end()
    if words:
        found.append((words, "", start))
    for words, _, _ in found:
        while words and _ASSIGNS.match(words[0]):
            del words[0]
        if words and (words[0] in _NOT_PLAIN or re.search(r"[$'\"\\]", words[0])):
            return None
    return found


def _counts(words: list[str]) -> bool:
    """Can this command fail, and does something rest on it?"""
    if not words or words[0] in _QUIET:
        return False
    first = words[1:4]
    return _LOOKS.isdisjoint(first) and not any(map(_TAKES_AWAY.match, first))


def goes_on_after_failure(block: str) -> str:
    """Why *block*, plain lines alone, goes on after a command in it that failed, and how to
    write it instead; ``""`` when nothing was found, which does not say that it stops.

    >>> goes_on_after_failure("git pull\\nmake")
    '`git pull` has a command after it: chain them with `&&`, or make `set -e` the first line'
    >>> goes_on_after_failure("cd a; make")[:32]
    '`cd a` has a command after it: c'
    >>> goes_on_after_failure("echo start\\nmake\\necho done")
    ''
    """
    commands = _commands(block)
    if commands is None:
        return ""
    names = [words[0] if words else "" for words, _, _ in commands]
    counts = [_counts(words) for words, _, _ in commands]
    line = 0  # the command its line, or its part up to a `;`, starts with
    for n, (_, after, start) in enumerate(commands[:-1]):
        if after not in ("\n", ";"):
            continue
        first, line = line, n + 1
        if _ASKS.intersection(names[first : n + 1]) or not any(counts[n + 1 :]):
            continue
        if any(op == "|" for _, op, _ in commands[first : n + 1]):
            continue  # its status is that of the last part: `&&` would not mend it
        end = commands[n + 1][2]
        said = " ".join(block[commands[first][2] : end].strip(" \t\n;").split())
        said = said if len(said) <= 60 else said[:59] + "…"
        if names[first] == "cd" and first == n:
            return _said(said, one=True)
        if after == "\n" and any(counts[first : n + 1]):
            return _said(said, one=first == n)
    return ""


def _said(line: str, *, one: bool) -> str:
    # `set -e` passes over the first part of `a && b`
    also = ", or make `set -e` the first line" if one else ""
    return f"`{line}` has a command after it: chain them with `&&`{also}"


def goes_on_text(block: str) -> str:
    """:func:`goes_on_after_failure` as a step is marked with it; ``""`` for no mark.

    >>> goes_on_text("cd ts && npm publish")
    ''
    >>> goes_on_text("cd ts\\nnpm publish")[:52]
    'goes on after a failed command: `cd ts` has a comman'
    """
    from openloops.runbook import visible

    why = goes_on_after_failure(block)
    return f"goes on after a failed command: {visible(why)}" if why else ""
