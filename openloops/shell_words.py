"""The commands of a shell block and their words, as they are written.

:func:`commands_in` is for a reader that asks what a command is given, such as a value nobody
filled in (:func:`openloops.runbook.placeholder_hits`). It says nothing about what a command
does: what may run is judged in :mod:`openloops.predicate_safety` and
:mod:`openloops.command_risk`, which read a block their own way. A text it does not follow is
a ``ValueError``. Pure: no I/O.

>>> commands_in("cd a && b --to 'c d'")
[['cd', 'a'], ['b', '--to', "'c d'"]]
"""

from __future__ import annotations

import re
from dataclasses import dataclass

__all__ = ["commands_in"]


class _Unreadable(ValueError):
    """The reader does not know what this text does."""


@dataclass(frozen=True)
class _Token:
    text: str
    kind: (
        str  # "word", "op" (an operator, ``\n`` too), "text" (a here-document) or "end"
    )
    start: int
    end: int


_OPERATORS = ("&&", "||", "|&", ";;", "&>>", "&>", ">&", "<&", ">>", "<>", ">|", ";", "&", "|", "(", ")", "<", ">")  # fmt: skip
#: What ends a word (``""``: the end of the text).
_WORD_ENDS = ("", *" \t\n;&|()<>")
_HEREDOC = re.compile(
    r"<<(?P<dash>-?)[ \t]*(?P<word>(?:[\w.-]|\\.|'[^'\n]*'|\"[^\"\n]*\")+)"
)


def _tokens(text: str) -> list[_Token]:
    """*text* as bash splits it: comments, line continuations and here-document bodies are
    left out, a quoted or substituted stretch belongs to its word."""
    out: list[_Token] = []
    # here-documents whose text starts at the newline: end word, dash, quoted
    bodies: list[tuple[str, bool, bool]] = []
    if re.search(r"[$(<{`]\\\n", text):
        raise _Unreadable("a line that breaks off inside a `$(`, `<<` or `{`")
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in " \t":
            i += 1
        elif text.startswith("\\\n", i):
            i += 2
        elif c == "\n":
            out.append(_Token("\n", "op", i, i + 1))
            i += 1
            for word, dash, quoted in bodies:
                start, i = i, _after_heredoc(text, i, word, dash=dash, quoted=quoted)
                out.append(_Token(text[start:i], "text", start, i))
            bodies = []
        elif c == "#":
            i = _line_end(text, i)
        elif text.startswith("<<<", i):
            out.append(_Token("<", "op", i, i + 3))
            i += 3
        elif text.startswith("<<", i):
            if not (m := _HEREDOC.match(text, i)):
                raise _Unreadable("a here-document that cannot be read")
            if text[m.end() : m.end() + 1] not in _WORD_ENDS:
                raise _Unreadable("a here-document whose end word is not plain")
            out.append(_Token("<<", "op", i, m.start("word")))
            out.append(_Token(m["word"], "word", m.start("word"), m.end()))
            word = re.sub(r"[\\'\"]", "", m["word"])
            bodies.append((word, bool(m["dash"]), word != m["word"]))
            i = m.end()
        elif text.startswith(("<(", ">("), i):
            raise _Unreadable(
                "a process substitution `<(...)`: its failure is not seen"
            )
        elif text.startswith("((", i):
            raise _Unreadable("`((`: write a test with `[ ... ]`")
        elif op := next((o for o in _OPERATORS if text.startswith(o, i)), ""):
            out.append(_Token(op, "op", i, i + len(op)))
            i += len(op)
        else:
            end = _word_end(text, i)
            word = text[i:end]
            if "\\\n" in word and not ("'" in word or '"' in word):
                raise _Unreadable("a word broken over two lines")
            # the 2 of `2>&1` is of the redirect, and no word
            if not (word.isdecimal() and text[end : end + 1] in ("<", ">")):
                out.append(_Token(word, "word", i, end))
            i = end
    if bodies:
        raise _Unreadable("a here-document with no end")
    out.append(_Token("", "end", n, n))
    return out


def _line_end(text: str, i: int) -> int:
    end = text.find("\n", i)
    return len(text) if end < 0 else end


def _after_heredoc(text: str, i: int, word: str, *, dash: bool, quoted: bool) -> int:
    joined = False  # the line before ends in a `\`, so bash reads the two as one
    while i < len(text):
        end = _line_end(text, i)
        line = text[i:end]
        i = min(end + 1, len(text))
        if (line.lstrip("\t") if dash else line) == word and not joined:
            return i
        slashes = len(line) - len(line.rstrip("\\"))
        if joined and line.strip() and word.endswith(line.strip()):
            raise _Unreadable("a here-document whose end word is broken over lines")
        joined = not quoted and slashes % 2 == 1
        if joined and line.strip("\t\\") and word.startswith(line.strip("\t\\")):
            raise _Unreadable("a here-document whose end word is broken over lines")
    raise _Unreadable("a here-document with no end")


def _word_end(text: str, i: int) -> int:
    """Where the word that starts at *i* ends."""
    n = len(text)
    while i < n and text[i] not in " \t\n;&|()<>":
        i = _piece_end(text, i)
    return i


def _piece_end(text: str, i: int) -> int:
    """The end of one piece of a word: a character, or a quoted or substituted stretch."""
    c = text[i]
    if c == "\\":
        return min(i + 2, len(text))
    if c == "'":
        return _find(text, "'", i + 1) + 1
    if text.startswith("$'", i):
        return _until(text, "'", i + 2, inner="")
    if c == '"':
        return _until(text, '"', i + 1, inner="$`")
    if c == "`":
        return _until(text, "`", i + 1, inner="")
    if text.startswith("$((", i):
        return _sum_end(text, i + 3)
    if text.startswith("$(", i):
        return _substitution_end(text, i + 2)
    if text.startswith("${", i):
        if not re.match(r"[\w!#@*?$-]", text[i + 2 : i + 3]):
            raise _Unreadable("a `${` with no name after it")
        return _until(text, "}", i + 2, inner="$`'\"")
    return i + 1


def _sum_end(text: str, i: int) -> int:
    """Past the ``))`` of a ``$((`` whose sum starts at *i*. ``$((a; b) | (c))`` is a command,
    and no sum."""
    depth = 0
    while i < len(text) and text[i] not in ";`'\"\\\n" and text[i : i + 2] != "$(":
        if text[i] == ")" and not depth:
            if text[i : i + 2] == "))":
                return i + 2
            break
        depth += (text[i] == "(") - (text[i] == ")")
        i += 1
    raise _Unreadable("a `$((` that is no plain sum")


def _find(text: str, what: str, i: int) -> int:
    if (at := text.find(what, i)) < 0:
        raise _Unreadable(f"an open {what} that nothing closes")
    return at


def _until(text: str, closer: str, i: int, *, inner: str) -> int:
    """Past *closer*, from *i*; what opens with a character of *inner* is stepped over."""
    while i < len(text):
        if text[i] == closer:
            return i + 1
        if text[i] == "\\":
            i += 2
        elif text[i] in inner:
            i = _piece_end(text, i) if text[i] != "$" else _dollar_end(text, i)
        else:
            i += 1
    raise _Unreadable(f"an open {closer} that nothing closes")


def _dollar_end(text: str, i: int) -> int:
    return _piece_end(text, i) if text.startswith(("$(", "${"), i) else i + 1


def _substitution_end(text: str, i: int) -> int:
    """Past the ``)`` that closes the ``$(`` whose body starts at *i*."""
    depth = 0
    starts = True  # a word may start here, so a `#` is a comment
    while i < len(text):
        c = text[i]
        if c == ")" and not depth:
            return i + 1
        if c == "#" and starts:
            i = _line_end(text, i)
        elif text.startswith("\\\n", i):
            i += 2
        elif text.startswith("<<<", i):
            i, starts = i + 3, True
        elif text.startswith("<<", i):
            raise _Unreadable(
                "a here-document inside `$(...)`: write the text to a file first"
            )
        elif starts and re.compile(r"case\s").match(text, i):
            raise _Unreadable("a `case` inside `$(...)`")
        elif c in _WORD_ENDS:
            depth += (c == "(") - (c == ")")
            i, starts = i + 1, True
        else:
            i, starts = _piece_end(text, i), False
    raise _Unreadable("a `$(` that nothing closes")


_REDIRECTS = {"<<", "<", ">", ">>", "<>", ">|", ">&", "<&", "&>", "&>>"}


def _substitutions(word: str, *, quotes: bool = True) -> list[str]:
    """The bodies of the ``$(...)`` and backticks that run when *word* is read. Not
    *quotes*: a here-document, where a quote is a letter."""
    found: list[str] = []
    i = 0
    quoted = not quotes  # inside "...", where a ' is a letter
    while i < len(word):
        if word[i] == '"' and quotes:
            quoted = not quoted
            i += 1
        elif word.startswith("${", i):
            end = _piece_end(word, i)
            within = word[i + 2 : end - 1]
            if re.search(r"\$\(|`", within) and re.search(r"['\"\\]", within):
                raise _Unreadable("a `${...}` with quotes and a `$(...)` in it")
            found += _substitutions(within, quotes=False)
            i = end
        elif word.startswith("$(", i) and not word.startswith("$((", i):
            end = _substitution_end(word, i + 2)
            found.append(word[i + 2 : end - 1])
            i = end
        elif word[i] == "`":
            end = _until(word, "`", i + 1, inner="")
            found.append(re.sub(r"\\([`$\\])", r"\1", word[i + 1 : end - 1]))
            i = end
        elif word[i] == "\\":
            i += 2
        elif not quoted and (word[i] == "'" or word.startswith("$'", i)):
            i = _piece_end(word, i)
        else:
            i += 1
    return found


def commands_in(block: str) -> list[list[str]]:
    """The words of each command of *block*, as written, the files it reads and writes too;
    those of a ``$(...)`` are commands of their own. Comments and the text of a
    here-document are no words. ``ValueError`` when the block cannot be read.

    >>> commands_in("A=1 x y < f && z  # w")
    [['A=1', 'x', 'y', 'f'], ['z']]
    >>> commands_in("v=$(cat f)")
    [['cat', 'f'], ['v=$(cat f)']]
    """
    found: list[list[str]] = [[]]
    marker = False  # the next word ends a here-document
    try:
        for token in _tokens(block):
            if marker:
                marker = False
            elif token.kind == "word":
                for body in _substitutions(token.text):
                    found[-1:-1] = commands_in(body)
                found[-1].append(token.text)
            elif token.kind != "text" and token.text not in _REDIRECTS:
                found.append([])
            else:
                marker = token.text == "<<"
    except RecursionError:
        raise _Unreadable("it nests too deep") from None
    return [words for words in found if words]
