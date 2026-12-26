r"""Does a shell block go on after a command in it that failed?

A run-plan step is one shell block, run by ``bash -c`` as it is written. Bash goes on to the
next line after a line that failed, so in ``cd ts`` / ``npm publish`` a failed ``cd`` publishes
from the wrong folder. :func:`goes_on_after_failure` says so, with the reason and how to
write the block instead. It is said of the step before the yes, and a batch leaves such a
task out. The block itself is never changed: what text is safe to add depends on what its
author meant (``try && break`` in a loop, ``grep -q x f || exit 0``).

The mark is a help, and does not see everything: no mark does not say that a block is safe.
The block is read (:func:`_read`, a small strict reader of shell lists) as ``set -e`` would
run it. In doubt the answer is that it goes on. It does where:

- a command that can fail has another one after it, with no ``set -e`` before it;
- ``set -e`` passes over the failure: ``a && b`` with a command after it, ``! a``, ``a &``,
  ``export X=$(a)``, ``X=$(a) b``, ``X=$(a)$(b)``, ``b $(a)``, ``$(a; b)``, ``a; b`` in a condition
  or left of ``&&``, and ``( ... )`` or ``[[ ... ]]`` with a command after it (bash 3.2, the one
  of macOS, goes on);
- a pipe starts with a command that can fail, with no ``pipefail``;
- a script given in quotes or a here-document to ``ssh``, ``bash`` or the like goes on itself;
- the reader does not know what it does (``set +e``, ``eval``, a function other than one like
  ``die() { echo no; exit 1; }``).

What the author asks may fail: ``if a``, and ``a || b``, also where ``b`` only reports it
(``a || echo failed``). A failed ``echo``, ``X=1`` or ``$(date)`` is nothing, and a ``grep`` that a
failed command feeds finds nothing. Not looked at: a file that is sourced or
run, what a ``trap`` does as a cleanup, a script in another language, a text that a program not
known here runs as a script, a command whose name a variable holds, and what a program itself
does after a failure (``find -exec``). Pure: no I/O.

>>> goes_on_after_failure("cd ts && npm publish")
''
>>> goes_on_after_failure("set -e\ncd ts\nnpm publish")
''
>>> print(goes_on_after_failure("cd ts\nnpm publish"))
`cd ts` has a command after it: chain them with `&&`, or make `set -e` the first line
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

__all__ = ["goes_on_after_failure", "goes_on_text"]

#: How deep lists may nest, and how long a block may be, before it counts as unreadable.
MAX_DEPTH = 40
MAX_CHARS = 20_000


class _Unreadable(ValueError):
    """The reader does not know what this text does."""


class _FromInput(_Unreadable):
    """A script that comes from the input. *own*: what its shell is told to be."""

    def __init__(self, name: str, own: str = "") -> None:
        super().__init__(
            f"a script that `{name}` reads from its input: give it in single quotes"
        )
        self.own = own


# --------------------------------------------------------------------------------
# Words and operators.


@dataclass(frozen=True)
class _Token:
    text: str
    kind: (
        # "word", "op" (an operator, ``\n`` too), "text" (a here-document), "quoted" (one
        # that bash does not expand) or "end"
        str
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
                kind = "quoted" if quoted else "text"
                out.append(_Token(text[start:i], kind, start, i))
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


# --------------------------------------------------------------------------------
# Lists: ``a && b; c | d``, and the compound commands that hold them.


@dataclass
class _Command:
    kind: str  # "simple", "group" ({ }), "subshell", "if", "loop" or "test" ([[ ]])
    start: int
    end: int = 0
    words: list[str] = field(default_factory=list)
    redirects: list[tuple[str, str]] = field(default_factory=list)  # operator, target
    conditions: list[list[_Chain]] = field(default_factory=list)
    bodies: list[list[_Chain]] = field(default_factory=list)
    script: str | None = (
        None  # the here-document it reads, where bash changes nothing in it
    )


@dataclass
class _Pipeline:
    commands: list[_Command]
    negated: bool = False


@dataclass
class _Chain:
    """Pipelines joined by ``&&`` and ``||``, up to a ``;``, ``&`` or a newline."""

    pipelines: list[_Pipeline]
    joins: list[str]
    start: int
    end: int = 0
    background: bool = False


_WRITE_INSTEAD = "leave it out, write it with `if`, or put it in a script file"
_CLOSERS = {"then", "do", "done", "fi", "elif", "else", "}", "esac"}
_UNKNOWN = {"function", "select", "coproc", "time"}
_REDIRECTS = {"<<", "<", ">", ">>", "<>", ">|", ">&", "<&", "&>", "&>>"}


class _Reader:
    def __init__(self, text: str) -> None:
        self.text = text
        read = _tokens(text)
        self.tokens = [t for t in read if t.kind not in ("text", "quoted")]
        self.heredocs = [t.text for t in read if t.kind == "text"]
        self.bodies = iter([t for t in read if t.kind in ("text", "quoted")])
        self.leaves: set[str] = set()  # functions that end in `exit 1`: `die() {...}`
        self.at = 0
        self.depth = 0

    @property
    def token(self) -> _Token:
        return self.tokens[self.at]

    def is_op(self, *texts: str) -> bool:
        return self.token.kind == "op" and self.token.text in texts

    def is_word(self, *texts: str) -> bool:
        return self.token.kind == "word" and self.token.text in texts

    def take(self) -> _Token:
        token = self.token
        self.at += 1
        return token

    def expect(self, text: str) -> _Token:
        if self.token.text != text or self.token.kind == "end":
            raise _Unreadable(f"`{text}` expected, not {self.token.text!r}")
        return self.take()

    def newlines(self) -> None:
        while self.is_op("\n"):
            self.at += 1

    def list(self) -> list[_Chain]:
        """Chains up to a closing word, a ``)`` or the end."""
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise _Unreadable("it nests too deep")
        chains: list[_Chain] = []
        while True:
            self.newlines()
            if self.token.kind == "end" or self.is_op(")") or self.is_word(*_CLOSERS):
                break
            chains.append(self.chain())
            if self.is_op("&"):
                chains[-1].background = True
                self.take()
            elif self.is_op(";", "\n"):
                self.take()
            else:
                break
        self.depth -= 1
        return chains

    def body(self) -> list[_Chain]:
        if not (chains := self.list()):
            raise _Unreadable("an empty list")
        return chains

    def chain(self) -> _Chain:
        found = _Chain([self.pipeline()], [], self.tokens[self.at - 1].start)
        while self.is_op("&&", "||"):
            found.joins.append(self.take().text)
            self.newlines()
            found.pipelines.append(self.pipeline())
        found.start = found.pipelines[0].commands[0].start
        found.end = self.tokens[self.at - 1].end
        return found

    def pipeline(self) -> _Pipeline:
        negated = False
        while self.is_word("!", "time"):
            if self.take().text == "!":
                negated = True
            elif self.is_word("-p"):
                self.take()
        commands = [self.command()]
        while self.is_op("|", "|&"):
            self.take()
            self.newlines()
            commands.append(self.command())
        return _Pipeline(commands, negated)

    def command(self) -> _Command:
        found = _Command("simple", self.token.start)
        if self.is_op("("):
            self.take()
            found.kind, found.bodies = "subshell", [self.body()]
            self.expect(")")
        elif self.is_word("{"):
            self.take()
            found.kind, found.bodies = "group", [self.body()]
            self.expect("}")
        elif self.is_word("if"):
            self.if_(found)
        elif self.is_word("for", "while", "until"):
            self.loop(found)
        elif self.is_word("case"):
            self.case(found)
        elif self.is_function():
            self.function(found)
            return found
        elif self.is_word("[["):
            found.kind = "test"
            first = self.at
            while not self.is_word("]]"):
                if self.token.kind == "end":
                    raise _Unreadable("a `[[` that nothing closes")
                found.words.append(self.take().text)
            self.take()
            inside = self.tokens[first : self.at]
            if any(
                "#" in self.text[a.end : b.start] for a, b in zip(inside, inside[1:])
            ):
                raise _Unreadable("a `#` inside `[[ ... ]]`")
        elif self.is_word(*_UNKNOWN) or self.is_word(*_CLOSERS):
            raise _Unreadable(f"`{self.token.text}` here: {_WRITE_INSTEAD}")
        else:
            self.simple(found)
            found.end = self.tokens[self.at - 1].end
            return found
        while self.redirect(found):
            pass
        if self.token.kind == "word" and not self.is_word(*_CLOSERS):
            raise _Unreadable(f"{self.token.text!r} after a compound command")
        found.end = self.tokens[self.at - 1].end
        return found

    def if_(self, found: _Command) -> None:
        found.kind = "if"
        while self.is_word("if", "elif"):
            self.take()
            found.conditions.append(self.body())
            self.expect("then")
            found.bodies.append(self.body())
        if self.is_word("else"):
            self.take()
            found.bodies.append(self.body())
        self.expect("fi")

    def case(self, found: _Command) -> None:
        """``case WORD in a | b) list ;; ... esac``: its lists are as those of an ``if``."""
        found.kind = "if"
        self.take()
        if self.token.kind != "word":
            raise _Unreadable("a `case` of nothing")
        found.words = [self.take().text]
        self.newlines()
        self.expect("in")
        self.newlines()
        while not self.is_word("esac"):
            if self.is_op("("):
                self.take()
            while True:
                if self.token.kind != "word":
                    raise _Unreadable("a `case` whose pattern is not plain")
                self.take()
                if not self.is_op("|"):
                    break
                self.take()
            self.expect(")")
            self.newlines()
            if not self.is_op(";;") and (body := self.list()):
                found.bodies.append(body)
            if not self.is_word("esac"):
                self.expect(";;")
            self.newlines()
        self.take()

    def is_function(self) -> bool:
        after = self.tokens[self.at + 1 : self.at + 3]
        return self.token.kind == "word" and [t.text for t in after] == ["(", ")"]

    def function(self, found: _Command) -> None:
        """``die() { echo "$1" >&2; exit 1; }``: from here on ``die`` is an ``exit 1``. Any
        other function is not read: what stops in it depends on where it is called."""
        name = self.take().text
        self.expect("(")
        self.expect(")")
        self.newlines()
        body = self.command()
        if (
            body.kind != "group"
            or body.redirects
            or not re.fullmatch(r"[\w-]+", name)
            or not all(map(_cannot_fail, body.bodies[0][:-1]))
            or not _exits(body.bodies[0][-1], bare=False)
        ):
            raise _Unreadable(f"a function: {_WRITE_INSTEAD}")
        self.leaves.add(name)
        found.words, found.end = [":"], body.end

    def loop(self, found: _Command) -> None:
        found.kind = "loop"
        if self.take().text == "for":
            found.words = self.words(found)
            if self.is_op(";"):
                self.take()
            self.newlines()
        else:
            found.conditions.append(self.body())
        self.expect("do")
        found.bodies.append(self.body())
        self.expect("done")

    def simple(self, found: _Command) -> None:
        first = self.at
        found.words = self.words(found)
        if self.is_op("("):
            raise _Unreadable(
                "a function or a `(` where no command starts: " + _WRITE_INSTEAD
            )
        if found.words and found.words[0] in self.leaves:
            found.words[:1] = ["exit", "1"]
        if self.at == first:
            raise _Unreadable(f"{self.token.text!r} where a command should start")

    def words(self, command: _Command) -> list[str]:
        found: list[str] = []
        while True:
            if self.redirect(command):
                continue
            if self.token.kind != "word":
                return found
            word = self.take()
            text = word.text
            if (
                self.is_op("(")
                and _ASSIGNS.fullmatch(text)
                and self.token.start == word.end
            ):
                text += self.array()
            found.append(text)

    def array(self) -> str:
        """The ``(a b)`` of ``X=(a b)``, as a part of its word."""
        start = self.take().start
        while self.token.kind == "word" or self.is_op("\n"):
            self.take()
        self.expect(")")
        return self.text[start : self.tokens[self.at - 1].end]

    def redirect(self, command: _Command) -> bool:
        if not self.is_op(*_REDIRECTS):
            return False
        operator = self.take().text
        if self.token.kind != "word":
            raise _Unreadable("a redirect to nothing")
        command.redirects.append((operator, self.take().text))
        if operator == "<<":
            body = next(self.bodies)
            plain = body.kind == "quoted" or not re.search(r"[$`\\]", body.text)
            lines = body.text.rstrip("\n").split("\n")[:-1]
            command.script = "\n".join(lines) if plain else None
        return True


def _read(text: str) -> tuple[list[_Chain], list[str]]:
    """The lists of *text* and its here-documents that bash expands, or
    :class:`_Unreadable`."""
    reader = _Reader(text)
    chains = reader.list()
    if reader.token.kind != "end":
        raise _Unreadable(f"{reader.token.text!r} where nothing should follow")
    return chains, reader.heredocs


# --------------------------------------------------------------------------------
# What a failure does.

_KEEPS_NO_STATUS = {"export", "declare", "typeset", "local", "readonly"}
_ASSIGNS = re.compile(r"[A-Za-z_]\w*(\[[^]]*\])?\+?=")
#: The options a block may set, by letter and by name (``set -o``); `+e` is none of them.
_LETTERS = {
    "e": "errexit",
    "u": "nounset",
    "x": "xtrace",
    "v": "verbose",
    "f": "noglob",
    "a": "allexport",
    "E": "errtrace",
    "T": "functrace",
}
_NAMES = {*_LETTERS.values(), "pipefail"}
_HARMLESS = {
    "nullglob",
    "globstar",
    "dotglob",
    "nocaseglob",
    "failglob",
    "inherit_errexit",
}


def _literal(word: str) -> str:
    """*word* without its quotes: ``'se't`` runs ``set``."""
    return re.sub(r"\\\n|[\\'\"]", "", word)


def _called(words: list[str]) -> tuple[list[str], list[str]]:
    """The assignments *words* start with, and the command after them, without a
    ``command`` or ``builtin`` before its name."""
    n = 0
    while n < len(words) and _ASSIGNS.match(words[n]):
        n += 1
    rest = words[n:]
    while rest:
        if re.search(r"\$['\"]|(?<!\$)\{", rest[0]):
            raise _Unreadable("a command whose name is not plain")
        rest = [_literal(rest[0]), *rest[1:]]
        if rest[0] not in ("command", "builtin") or len(rest) == 1:
            break
        after = rest[1:]
        while after and re.match(r"-", _literal(after[0])):
            option = _literal(after.pop(0))
            if re.fullmatch(r"-p?[vV]+p?", option):
                return words[:n], rest  # `command -v x` asks, and runs nothing
            if option not in ("-p", "--"):
                raise _Unreadable(f"a `{rest[0]} {option}`")
        rest = after
    return words[:n], rest


def _options_set(args: list[str]) -> set[str]:
    """What a ``set`` with *args* turns on. :class:`_Unreadable` where that is not plain, or
    where it turns the stop off."""
    on: set[str] = set()
    rest = list(args)
    while rest:
        word = rest.pop(0)
        if word == "--":
            break  # what follows are the block's own arguments
        if match := re.fullmatch(r"-([euxvfaET]*)(o?)", word):
            on |= {_LETTERS[c] for c in match[1]}
            if match[2]:
                if not rest or rest[0] not in _NAMES:
                    raise _Unreadable("a `set -o` that is not known here")
                on.add(rest.pop(0))
            elif not match[1]:
                raise _Unreadable("a `set` that is not plain")
        elif not re.fullmatch(r"\+[xvuaf]+", word):
            raise _Unreadable("a `set +e`, or one that may be: it turns the stop off")
    return on


class _Judge:
    """Reads lists as ``set -e`` runs them. ``why``: what goes on under it too; ``errexit``
    and ``pipes``: what goes on without it, and without ``pipefail``."""

    def __init__(self, text: str, *, is_value: bool = False) -> None:
        self.text = text
        self.is_value = is_value  # of a `$(...)`: what it writes is used
        self.why: list[str] = []
        self.errexit: list[str] = []
        self.pipes: list[str] = []

    def list(
        self, chains: list[_Chain], *, more: bool, unseen: bool, asked: bool
    ) -> None:
        """*more*: another command may run after this list. *unseen*: ``set -e`` is off in
        all of it. *asked*: it is a condition, its failure an answer (so unseen too).

        A ``set -e`` or ``set -o pipefail`` of the list mends what comes after it here."""
        mended: dict[str, int] = {}
        for n, chain in enumerate(chains):
            after = chains[n + 1 :]
            follows = bool(after) and not (len(after) == 1 and _hands_on(after[0]))
            for option in _set_here(chain):
                found = self.pipes if option == "pipefail" else self.errexit
                mended.setdefault(option, len(found))
            if follows and not _cannot_fail(chain) and not _ends_in_exit(chain):
                self.errexit.append(
                    self.shown(chain)
                    + " has a command after it: chain them with `&&`, "
                    "or make `set -e` the first line"
                )
                if unseen:
                    self.say(
                        chain,
                        "is in a condition or a `( ... )`, where `set -e` is off: join "
                        "its commands with `&&`",
                    )
            self.chain(chain, more=more or follows, unseen=unseen, asked=asked)
        if "errexit" in mended and not unseen:
            del self.errexit[mended["errexit"] :]
        if "pipefail" in mended:
            del self.pipes[mended["pipefail"] :]

    def chain(self, chain: _Chain, *, more: bool, unseen: bool, asked: bool) -> None:
        if chain.background:
            self.say(
                chain,
                "runs beside the rest (`&`), so its failure is not seen: take the `&` out",
            )
        if _ends_as_if_well(chain):
            self.say(
                chain,
                "ends with the status of its message, as if all went well: write `exit 1`",
            )
        # what stands left of the last `||` is asked, not relied on
        joins = chain.joins[:-1] if _ends_in_exit(chain) else chain.joins
        last_or = max((n for n, j in enumerate(joins) if j == "||"), default=-1)
        for n, pipeline in enumerate(chain.pipelines):
            answers = asked or n <= last_or
            off = unseen or n + 1 < len(chain.pipelines)  # set -e is off in it
            self.pipeline(
                pipeline, chain, more=more or off, asked=answers, unseen=off or answers
            )
        if more and not unseen and chain.joins and chain.joins[-1] == "&&":
            self.say(
                chain,
                "is passed over by `set -e` when a part before the last fails, and has a "
                "command after it: write a test or a retry as `if ...; then ...; fi`, and "
                "end any other with `|| exit 1`",
            )

    def pipeline(
        self,
        pipeline: _Pipeline,
        chain: _Chain,
        *,
        more: bool,
        asked: bool,
        unseen: bool,
    ) -> None:
        if pipeline.negated and more and not asked:
            self.say(
                chain,
                "starts with `!`, so its failure is not seen: write it as "
                "`if ...; then exit 1; fi`",
            )
        asked, unseen = asked or pipeline.negated, unseen or pipeline.negated
        if not (
            asked
            or all(map(_talks, pipeline.commands[:-1]))
            or _finds(pipeline.commands[-1])
        ):
            self.pipes.append(
                self.shown(chain)
                + " is a pipe that goes on when its first part fails: "
                + (
                    "write that part's output to a file first (`set -o pipefail` would "
                    "also stop where the reader has enough and ends the pipe early)"
                    if any(map(_ends_early, pipeline.commands[1:]))
                    else "make `set -eo pipefail` the first line"
                )
            )
        piped = len(pipeline.commands) > 1
        for n, command in enumerate(pipeline.commands):
            self.command(command, chain, more=more, asked=asked, unseen=unseen)
            self.words(command, chain, more=more, asked=asked, piped=piped, fed=n > 0)

    def command(
        self, command: _Command, chain: _Chain, *, more: bool, asked: bool, unseen: bool
    ) -> None:
        if command.kind in ("subshell", "test") and more and not unseen:
            self.say(
                chain,
                "is passed over by the `set -e` of an older bash: end it with `|| exit 1`",
            )
        for part in command.conditions:
            self.list(part, more=False, unseen=True, asked=True)
        for body in command.bodies:
            again = command.kind == "loop"  # the next round follows the last command
            goes_on = again or (more and command.kind != "subshell")
            self.list(body, more=goes_on, unseen=unseen, asked=asked)
            if again and not (_cannot_fail(body[-1]) or _ends_in_exit(body[-1])):
                if unseen:
                    self.say(
                        chain,
                        "has a loop that goes on to its next round, where `set -e` is off: "
                        "end its last command with `|| exit 1`",
                    )
                self.errexit.append(
                    self.shown(chain) + " goes on to its next round: make `set -e` the "
                    "first line"
                )

    def words(
        self,
        command: _Command,
        chain: _Chain,
        *,
        more: bool,
        asked: bool,
        piped: bool,
        fed: bool,
    ) -> None:
        given, called = (
            _called(command.words) if command.kind == "simple" else ([], command.words)
        )
        name = called[0] if called else ""
        if name == "set":
            _options_set(called[1:])  # one that may turn the stop off is not read
        if name == "trap" and any(map(_HIDES_A_FAILURE.search, called[1:])):
            raise _Unreadable("a `trap` that may hide a failure")
        fed = fed or any(operator in ("<<", "<") for operator, _ in command.redirects)
        try:
            script = _script_of(called, fed=fed)
        except _FromInput as exc:
            if command.script is None:
                raise
            script = exc.own + command.script
        if script:
            self.script(script, chain)
        if name == "shopt" and not (
            called[1:2] in (["-s"], ["-u"]) and _HARMLESS.issuperset(called[2:])
        ):
            raise _Unreadable("a `shopt` that may turn the stop off")
        if name == "eval":
            raise _Unreadable("an `eval`, whose text is not read")
        inner = [body for word in command.words for body in _relied_on(word)]
        for body in inner:
            self.substitution(body, chain, asked=asked)
        if any(_relied_on(target) for _, target in command.redirects):
            self.say(
                chain,
                "has a `$(...)` after a `<` or `>`, whose failure is not seen: give the "
                "value first (`X=$(...)`)",
            )
        values = sum(len(_relied_on(word)) for word in given)
        if inner and name in _KEEPS_NO_STATUS and (more or not asked):
            self.say(
                chain,
                f"is `{name} X=$(...)`, whose failure is not seen: give the "
                "value first (`X=$(...)`), then the name",
            )
        elif values and called:
            self.say(
                chain,
                "is `X=$(...) command`, where the failure of `$(...)` is not seen: give "
                "the value first, on a line of its own",
            )
        elif values > 1:
            self.say(
                chain,
                "has more than one `$(...)`, and only the last one's failure is seen: "
                "give each a line of its own",
            )
        elif (
            inner
            and called
            and not asked
            and (piped or self.is_value or not _only_shows(command))
            and not _fails_for_nothing(command.words)
        ):
            self.say(
                chain,
                "goes on with what a `$(...)` gave, also when that failed: give the value "
                f"first (`X=$(...) && ... {_as_quoted(command.words)}`)",
            )

    def script(self, script: str, chain: _Chain) -> None:
        """A shell script that another shell runs: judged as a block of its own."""
        if why := goes_on_after_failure(script):
            self.say(chain, f"runs a script that goes on after a failure ({why})")

    def substitution(self, body: str, chain: _Chain, *, asked: bool) -> None:
        """What runs in a ``$(...)``: ``set -e`` is off in it."""
        inner = _Judge(body, is_value=True)
        chains, heredocs = _read(body)
        inner.list(chains, more=False, unseen=True, asked=asked)
        if inner.why or heredocs:
            self.say(
                chain,
                "has a `$(...)` in which a failure is not seen (`$(a; b)`): take it out, "
                "or join its commands with `&&`",
            )
        self.pipes += inner.pipes

    def say(self, chain: _Chain, what: str) -> None:
        self.why.append(f"{self.shown(chain)} {what}")

    def shown(self, chain: _Chain) -> str:
        text = " ".join(
            self.text[chain.start : min(chain.end, chain.start + 500)].split()
        )
        return f"`{text if len(text) <= 60 else text[:59] + '…'}`"


#: In the text of a `trap`: it may turn the stop off, or end the block as if all went well.
_HIDES_A_FAILURE = re.compile(r"\b(?:set|shopt|eval|source|exit\s+0)\b")
#: What runs a script that it is given after ``-c``, in a file, or from its input.
_SHELLS = frozenset("bash sh zsh dash ksh ash fish su runuser flock script npx".split())
#: What runs a quoted text among its arguments as a script.
_RUN_TEXT = {"ssh", "tmux", "foreach"}
_BASH_LIKE = {"bash", "zsh", "ksh"}
#: How many ``ssh`` one line may hold inside each other.
MAX_INSIDE = 3
_ONLY_NAME = {"echo", "printf", ":", "command", "which", "type"}
#: The options of ``ssh`` that take a value.
_SSH_VALUE = re.compile(r"-\w*[bcDEeFIiJLlmOopQRSWw]")
_SEVERAL = re.compile(r"[;&|\n`]|\$\(")


def _script_of(called: list[str], *, fed: bool, depth: int = 0) -> str:
    """The shell script that ``ssh``, a shell or the like in *called* (``sudo bash -c '...'``)
    is given in quotes; ``""`` for none, or for a file. :class:`_Unreadable` for one that is
    not read. *fed*: it has an input, a pipe or a here-document."""
    if not called or called[0] in _ONLY_NAME:
        return ""
    names = [_literal(word).rpartition("/")[2] for word in called]
    at = next((n for n, x in enumerate(names) if x in _RUN_TEXT | _SHELLS), None)
    if at is None:
        if fed and names[0] == "sudo" and any(re.match(r"-\w*[si]", a) for a in names):
            raise _FromInput("sudo")
        return ""
    name, args = names[at], called[at + 1 :]
    own: list[str] = []  # what the shell is told to be, `bash -e -c '...'`
    if name in _RUN_TEXT:
        if depth > MAX_INSIDE:
            raise _Unreadable("`ssh` inside `ssh`, too deep")
        if name == "ssh":
            args = _after_host(args)
        scripts = [a for a in args if _SEVERAL.search(a)]
        if scripts and name == "ssh" and len(args) > 1:
            raise _Unreadable("a script in several parts for `ssh`")
        reads = name == "ssh" and not args
        if name == "ssh" and args and not scripts:
            # raises for a shell that reads its input, `ssh h 'bash -s'` too
            plain = [part for word in args for part in _literal(word).split()]
            _script_of(plain, fed=fed, depth=depth + 1)
    else:
        flags = [n for n, a in enumerate(args) if re.fullmatch(r"-\w*c", _literal(a))]
        before = args[: flags[0] + 1] if flags else args
        after = args[flags[0] + 1 :] if flags else []
        scripts = [a for a in after if not a.startswith("-")][:1]
        files = [
            a
            for n, a in enumerate(args)
            if not a.startswith("-") and not (n and re.fullmatch(r"-\w*o", args[n - 1]))
        ]
        file = files and "-s" not in args
        reads = not flags and not file and "--version" not in args and (fed or not at)
        if name in _BASH_LIKE:
            own = [
                option
                for option, on in (
                    ("e", any(re.fullmatch(r"-[a-z]*e[a-z]*", a) for a in before)),
                    ("o pipefail", "pipefail" in before),
                )
                if on
            ]
    told = "".join(f"set -{option}\n" for option in own)
    if reads:
        raise _FromInput(name, told)
    if not scripts:
        return ""
    if len(scripts) > 1:
        raise _Unreadable(f"a script in several parts for `{name}`")
    word = scripts[0]
    if re.fullmatch(r"'[^']*'", word) or re.fullmatch(
        r'"([^"\\`$]|\$\w|\$\{\w+\})*"', word
    ):
        return told + word[1:-1]
    if "$'" not in word and not _SEVERAL.search(word):
        return ""  # one command, whatever it is
    raise _Unreadable(f"the script for `{name}`: put it in single quotes")


def _after_host(args: list[str]) -> list[str]:
    """What ``ssh`` with *args* runs on the host."""
    rest = list(args)
    while rest and rest[0].startswith("-"):
        if _SSH_VALUE.fullmatch(rest.pop(0)) and rest:
            rest.pop(0)
    return rest[1:]


def _exits(chain: _Chain, *, bare: bool) -> bool:
    """``exit 1``, alone; or, when *bare*, an ``exit`` that gives the failure on."""
    if chain.joins or chain.background or len(chain.pipelines[0].commands) != 1:
        return False
    command = chain.pipelines[0].commands[0]
    if command.words[:1] != ["exit"] or not _MESSAGE.issuperset(command.redirects):
        return False
    if len(command.words) == 1 or command.words[1] in ("$?", '"$?"'):
        return bare
    return bool(re.fullmatch(r"0*[1-9]\d?", command.words[1]))


def _hands_on(chain: _Chain) -> bool:
    """Is it a bare ``exit``, which ends with the status of the command before it?"""
    return _exits(chain, bare=True) and not _exits(chain, bare=False)


def _ends_in_exit(chain: _Chain) -> bool:
    """Is it ``... || exit``, ``... || exit 1`` or ``... || { echo why; exit 1; }``? It stops
    by itself, and what stands left of it is relied on, not asked. After ``|| exit 0`` that
    is a question, and an ``exit`` after an ``echo`` ends as if all went well."""
    if chain.joins[-1:] != ["||"] or chain.background:
        return False
    last = chain.pipelines[-1]
    if last.negated or len(last.commands) != 1:
        return False
    command = last.commands[0]
    if command.kind == "group":
        *before, end = command.bodies[0]
        return (
            _MESSAGE.issuperset(command.redirects)
            and _exits(end, bare=not before)
            and all(map(_cannot_fail, before))
        )
    return _exits(_Chain([last], [], chain.start, chain.end), bare=True)


def _ends_as_if_well(chain: _Chain) -> bool:
    """Is it ``... || { echo why; exit; }``? That ``exit`` gives the status of the ``echo``."""
    last = chain.pipelines[-1].commands[0]
    if chain.joins[-1:] != ["||"] or last.kind != "group":
        return False
    *before, end = last.bodies[0]
    return bool(before) and _cannot_fail(before[-1]) and _hands_on(end)


def _finds(command: _Command) -> bool:
    """Is it a ``grep``? What reaches it of a part that failed is nothing, and it fails too,
    or holds what was looked for."""
    return command.words[:1] in (["grep"], ["egrep"], ["fgrep"], ["rg"]) and not any(
        re.match(r"-\w*L|--files-without", word) for word in command.words[1:]
    )


#: Programs that do not fail as they are used in a value.
_ALWAYS_WORK = frozenset(
    "date id whoami uname hostname pwd seq echo printf basename dirname".split()
)


def _always_works(body: str) -> bool:
    """Is the ``$(...)`` with *body* one plain command like ``date +%F``?"""
    try:
        chains, _ = _read(body)
    except _Unreadable:
        return False
    commands = [c for chain in chains for p in chain.pipelines for c in p.commands]
    return (
        len(commands) == 1
        and commands[0].kind == "simple"
        and not commands[0].redirects
        and commands[0].words[:1] != []
        and commands[0].words[0] in _ALWAYS_WORK
        and not any(map(_relied_on, commands[0].words))
    )


def _relied_on(word: str) -> list[str]:
    """:func:`_substitutions` whose command may fail."""
    return [body for body in _substitutions(word) if not _always_works(body)]


def _fails_for_nothing(words: list[str]) -> bool:
    """Is it a test that says no to an empty value, ``[ "$(a)" = main ]`` or
    ``[ -n "$(a)" ]``? Then it says no when ``a`` failed."""
    if words[:1] not in (["["], ["[["], ["test"]):
        return False
    match words[1:-1] if words[0] == "[" else words[1:]:
        case ["-n", value]:
            return value.startswith('"$(') and value.endswith(')"')
        case [value, "=" | "==", wanted]:
            return bool(
                re.fullmatch(r'"\$\(.*\)"', value, re.S)
                and re.fullmatch(r"""["']?[\w./:@-]+["']?""", wanted)
            )
    return False


def _as_quoted(words: list[str]) -> str:
    """``$X``, in quotes when the ``$(...)`` of *words* are: without them it may be several
    words, as in ``for i in $(seq 3)``."""
    return '"$X"' if all('"' in w for w in words if _relied_on(w)) else "$X"


def _ends_early(command: _Command) -> bool:
    """Does it stop reading a pipe before its end (``head``, ``grep -q``)?"""
    return command.words[:1] == ["head"] or (
        command.words[:1] == ["grep"]
        and any(re.match(r"-\w*[qm]", w) for w in command.words[1:])
    )


#: The redirects of a message, which cannot fail.
_MESSAGE = {(">&", "2"), (">&", "1"), (">", "/dev/null")}


def _talks(command: _Command) -> bool:
    """An ``echo`` (``a || { echo no >&2; exit 1; }``): nothing rests on it. One that writes
    a file can fail."""
    return command.words[:1] in (["echo"], ["printf"], [":"]) and (
        _MESSAGE.issuperset(command.redirects)
    )


def _only_shows(command: _Command) -> bool:
    """One of :func:`_talks` that gives no variable a value (``printf -v X``, ``${X:=...}``)."""
    return _talks(command) and not (
        "-v" in command.words or any(re.search(r"\$\{\w+:?=", w) for w in command.words)
    )


#: Commands that do not fail as they are written in a task: nothing rests on their status.
_NEVER_FAIL = frozenset("set shopt trap true unset umask sleep".split())
_EXIT = re.compile(r"\d+")


def _cannot_fail(chain: _Chain) -> bool:
    """One command that says something, gives a variable a plain value or sets an option; or
    a guard, ``if a; then echo no; exit 1; fi``, whose condition is asked."""
    commands = [c for p in chain.pipelines for c in p.commands]
    if len(commands) != 1 or chain.background:
        return False
    command = commands[0]
    if _talks(command):
        return True
    if not _MESSAGE.issuperset(command.redirects):
        return False
    if command.kind == "if":
        return all(
            _cannot_fail(part) or _leaves(part)
            for body in command.bodies
            for part in body
        )
    if command.kind != "simple" or any(
        "$((" in word or _relied_on(word) for word in command.words
    ):
        return False
    given, called = _called(command.words)
    if not called:
        return bool(given)
    if called[0] in ("export", "readonly"):
        return all(re.match(r"[A-Za-z_]\w*(=|$)", word) for word in called[1:])
    return called[0] in _NEVER_FAIL


def _leaves(chain: _Chain) -> bool:
    """Is it an ``exit`` with a number?"""
    words = chain.pipelines[0].commands[0].words
    return (
        len(chain.pipelines) == len(chain.pipelines[0].commands) == 1
        and not chain.background
        and len(words) > 1
        and words[0] == "exit"
        and bool(_EXIT.fullmatch(words[1]))
    )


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


def _set_here(chain: _Chain) -> set[str]:
    """What a ``set`` at the start of *chain* turns on: ``errexit``, ``pipefail`` or both."""
    first, *others = chain.pipelines[0].commands
    if "||" in chain.joins or chain.background or others:
        return set()
    if first.words[:1] != ["set"] or first.redirects:
        return set()
    return {"errexit", "pipefail"} & _options_set(first.words[1:])


def goes_on_after_failure(block: str) -> str:
    """Why *block*, run as it is, goes on after a command in it that failed, or may, and how
    to write it instead; ``""`` when nothing was found (the module's text says what is not
    looked at), which does not say that it stops.

    >>> goes_on_after_failure("make build | tail -3")
    '`make build | tail -3` is a pipe that goes on when its first part fails: make `set -eo pipefail` the first line'
    >>> goes_on_after_failure("if grep -q x f; then echo on; else b; fi")
    ''
    """
    if len(block) > MAX_CHARS:
        return "it is too long to be read: put it in a script file"
    try:
        chains, heredocs = _read(block)
        judge = _Judge(block)
        judge.list(chains, more=False, unseen=False, asked=False)
        if any(
            not _always_works(body)
            for text in heredocs
            for body in _substitutions(text, quotes=False)
        ):
            return (
                "it has a `$(...)` in a here-document, whose failure is not seen: give "
                "the value first (`X=$(...)`)"
            )
    except RecursionError:
        return "it nests too deep to be read"
    except _Unreadable as exc:
        return f"it cannot be read for sure: {exc}"
    # what the first line would mend is said first only when it mends all
    return next(iter([*judge.why, *judge.pipes, *judge.errexit]), "")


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
