r"""Lines of a shell block that nothing chains: a failed one does not stop the next.

A run-plan step is one shell block, run by ``bash -c`` as it is written. Bash goes on to the
next line after a line that failed, so in ``cd ts`` / ``npm publish`` a failed ``cd`` publishes
from the wrong folder. :func:`goes_on_after_failure` says so of the plainest blocks. It is
said of the step before the yes, and a batch leaves such a task out. The block itself is
never changed: what text is safe to add depends on what its author meant.

**The mark is a help and does not see everything.** No mark does not say that a block stops
at a failure, or is safe. Two things are marked, both only when a command that does something
comes after:

- a ``cd`` into a folder that may not be there, on its own line or before a ``;``, and
- a line made only of commands the next line rests on (:data:`_RELIED_ON`): ``git pull``,
  ``npm ci``, ``make``.

Any other command gets no mark: whether its failure matters, only the author knows. Nor does
a block that is more than plain command lines: one with a ``set``, ``||``, a ``trap``, an
``if``, a loop, a group, a here-document, a ``$(...)`` or a ``&`` in it. ``|| exit 1`` at the
end of a line is read, and that line stops the block. Pure: no I/O.

>>> goes_on_after_failure("cd ts && npm publish")
''
>>> goes_on_after_failure("cd ts || exit 1\nnpm publish")
''
>>> goes_on_after_failure("cd ts\nnpm publish")
'after `cd ts`: join it with `&&` to what needs it, or write `|| exit 1` at its end'
"""

from __future__ import annotations

import re

__all__ = ["goes_on_after_failure", "goes_on_text"]

_TOKEN = re.compile(
    r"""
    (?P<space>[ \t]+|\\\n|(?<![^\s;&|])\#[^\n]*)
    | (?P<exits>\|\|[ \t]*exit(?:[ \t]+\d+)?(?=[ \t]*(?:[\n;\#]|$)))
    | \d*(?:&>>?|>>|>&|<&|>\||[<>](?![<(]))[ \t]*(?P<file>(?=[^\s;&|()<>]))?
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
#: What the next line rests on: a line is one of these, options aside. Short on purpose: not
#: here is a command that may fail and be right (``docker rm x``, ``make stop``, ``git commit``
#: with nothing to commit), whose failure is an answer (a test, a check), that only shows
#: something, or that is often one of several with nothing to do with each other.
_RELIED_ON = re.compile(
    r"git (pull|checkout|switch)\b.*|npm (ci|run build)|uv (sync|build)"
    r"|make( all| build| install)?"
)
#: Folders that are always there.
_THERE = re.compile(r"~/?|\$HOME/?|\$\{HOME\}/?|(\.\.?/)*\.\.?/?|-|/|/tmp/?")
#: A command after a failure that these start does no harm: it says, waits or shows.
_QUIET = frozenset(
    "echo printf : true clear sleep wait read export unset pwd date open ls cat cd".split()
)
_LOOKS = frozenset(
    "status log diff show view list help --version --help --dry-run -h -n -v -V".split()
)
_ASSIGNS = re.compile(r"[A-Za-z_]\w*\+?=")


def _commands(block: str) -> list[tuple[list[str], str, int, int]] | None:
    """Each command of *block*: its words, what comes after it (an operator, ``|| exit`` or
    nothing), where it starts and ends; ``None`` when the block is not plain."""
    if "$(" in block or "`" in block:
        return None
    found: list[tuple[list[str], str, int, int]] = []
    words: list[str] = []
    at = start = end = 0
    is_file = stops = False  # the next word is a redirect's; a `|| exit` was just read
    while at < len(block):
        if not (m := _TOKEN.match(block, at)):
            return None
        if m["word"]:
            start, end = start if words else at, m.end()
            if not is_file:
                words.append(m["word"])
        elif m["op"] or m["exits"]:
            if words:
                found.append((words, m["op"] or "|| exit", start, end))
            elif m["exits"] or not (stops or m["op"] == "\n"):
                return None
            words, stops = [], bool(m["exits"])
        is_file = m["file"] is not None or (is_file and bool(m["space"]))
        at = m.end()
    if words:
        found.append((words, "", start, end))
    for words, *_ in found:
        while words and _ASSIGNS.match(words[0]):
            del words[0]
        if words and (words[0] in _NOT_PLAIN or re.search(r"[$'\"\\]", words[0])):
            return None
    return found


def _matters(words: list[str]) -> bool:
    """Does this command do something, when it runs after a failure?"""
    return bool(words) and words[0] not in _QUIET and _LOOKS.isdisjoint(words[1:4])


def _is_relied_on(words: list[str]) -> bool:
    if words[:1] == ["cd"]:
        return len(words) == 2 and not _THERE.fullmatch(words[1].strip("'\""))
    plain = " ".join(w for w in words if not w.startswith("-"))
    only = "--" in words  # `git checkout -- FILE` puts a file back
    return bool(_RELIED_ON.fullmatch(plain)) and _LOOKS.isdisjoint(words) and not only


def goes_on_after_failure(block: str) -> str:
    r"""After which line *block* goes on though it failed, and how to write it instead; ``""``
    when nothing was found, which does not say that it stops.

    >>> goes_on_after_failure("git pull\nmake")[:17]
    'after `git pull`:'
    >>> goes_on_after_failure("cd a; make")[:13]
    'after `cd a`:'
    >>> goes_on_after_failure("echo start\nmake\necho done")
    ''
    """
    commands = _commands(block) or []
    last = max((n for n, c in enumerate(commands) if _matters(c[0])), default=-1)
    # what was put away comes back whether the pull worked or not
    unstash = any(c[0][:2] == ["git", "stash"] for c in commands)
    first = 0  # of the line, or of the part of it up to a `;`
    for n, (_, after, _, end) in enumerate(commands[: max(last, 0)]):
        if after in ("&&", "|"):
            continue
        line, first = commands[first : n + 1], n + 1
        alone_cd = len(line) == 1 and line[0][0][:1] == ["cd"]
        if (after == "\n" or (after == ";" and alone_cd)) and all(
            _is_relied_on(c[0]) and not (unstash and c[0][0] == "git") for c in line
        ):
            said = " ".join(block[line[0][2] : end].split())
            said = said if len(said) <= 60 else said[:59] + "…"
            return (
                f"after `{said}`: join it with `&&` to what needs it, or write "
                "`|| exit 1` at its end"
            )
    return ""


def goes_on_text(block: str) -> str:
    r""":func:`goes_on_after_failure` as a step is marked with it; ``""`` for no mark.

    >>> goes_on_text("cd ts && npm publish")
    ''
    >>> goes_on_text("cd ts\nnpm publish")[:43]
    'goes on though a line failed, after `cd ts`'
    """
    from openloops.runbook import visible

    why = goes_on_after_failure(block)
    return f"goes on though a line failed, {visible(why)}" if why else ""
