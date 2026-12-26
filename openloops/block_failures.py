r"""Does a shell block stop at its first failed command? What to put before it so that it does.

A run-plan step is one shell block, run by ``bash -c``. Bash goes on to the next line after
a line that failed, so in ``cd ts`` / ``npm publish`` a failed ``cd`` publishes from the wrong
folder. :func:`stop_at_failure` gives the block with what makes it stop, as text: it is
shown, hashed and approved with the step. Two things are added, each only where needed:

- a first line, ``set -e`` (``set -eo pipefail`` where the block holds a pipe);
- `` || exit`` after what ``set -e`` passes over: ``a && b`` with a command after it (a
  failed ``a`` skips ``b``, and the block goes on), and ``( ... )`` or ``[[ ... ]]`` with one
  (bash 3.2, the one of macOS, goes on).

The block is read first (:func:`_read`, a small strict reader of shell lists), and refused,
with the reason, where a failure would still be passed over:

- ``! a``, ``a &``, ``export X=$(a)``, ``X=$(a) b``, ``X=$(a)$(b)`` and ``$(a; b)``: their
  failure is not seen;
- ``a; b`` in a condition or left of ``&&``: ``set -e`` is off there;
- ``[ a ] && b`` and ``a && exit`` with a command after them: a test that is false is no
  failure (``if`` says it);
- a pipe that must stop the block beside one in a condition: ``pipefail`` could turn the
  condition round (``a | grep -q x`` when ``a`` is cut short), and run the other branch;
- what the reader does not know (``case``, a function, ``set +e``, ``eval 'a; b'``): in
  doubt, no.

A condition (``if a``, ``a || b``) may fail: that is what it is for. Not read: a script in
quotes or in a here-document given to another program (``ssh host 'a; b'``, ``bash <<EOF``),
a file that is sourced, the text an ``eval "$(...)"`` runs, a command whose name a variable
holds, and a failed ``$(...)`` where it gives a text and no status: among a
command's arguments, in ``for x in $(...)``, in ``[[ ]]`` or in a here-document. Pure: no I/O.

>>> print(stop_at_failure("cd ts\nnpm publish"))
set -e  # added: stop at the first failure
cd ts
npm publish
>>> stop_at_failure("cd ts && npm publish")  # one chain stops as it is
'cd ts && npm publish'
>>> print(stop_at_failure("cd ts && npm ci  # first\nnpm publish").split("\n", 1)[1])
cd ts && npm ci || exit  # first
npm publish
>>> stop_at_failure("export V=$(cat v)\nnpm publish")
Traceback (most recent call last):
...
ValueError: `export V=$(cat v)` is `export X=$(...)`, whose failure is not seen: give the value first (`X=$(...)`), then the name
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

__all__ = ["stop_at_failure", "goes_on_after_failure"]

#: What the added first line says of itself, where the step is shown.
ADDED = "  # added: stop at the first failure"
#: How deep lists may nest before a block counts as unreadable.
MAX_DEPTH = 40


class _Unreadable(ValueError):
    """The reader does not know what this text does."""


# --------------------------------------------------------------------------------
# Words and operators.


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
                if not quoted:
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
            if re.fullmatch(r"[^'\"]*\\\n[^'\"]*", text[i:end]):
                raise _Unreadable("a word broken over two lines")
            out.append(_Token(text[i:end], "word", i, end))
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
            raise _Unreadable("a here-document inside `$(...)`")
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
_UNKNOWN = {"case", "function", "select", "coproc", "time"}
_REDIRECTS = {"<<", "<", ">", ">>", "<>", ">|", ">&", "<&", "&>", "&>>"}


class _Reader:
    def __init__(self, text: str) -> None:
        self.text = text
        read = _tokens(text)
        self.tokens = [t for t in read if t.kind != "text"]
        self.heredocs = [t.text for t in read if t.kind == "text"]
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
        while self.is_word("!"):
            self.take()
            negated = True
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
        found.words = self.words(found)
        if self.is_op("("):
            raise _Unreadable(
                "a function, an array or a `(` where no command starts: "
                + _WRITE_INSTEAD
            )
        if not found.words and self.tokens[self.at - 1].end <= found.start:
            raise _Unreadable(f"{self.token.text!r} where a command should start")

    def words(self, command: _Command) -> list[str]:
        found: list[str] = []
        while True:
            if self.redirect(command):
                continue
            if self.token.kind != "word":
                return found
            found.append(self.take().text)

    def redirect(self, command: _Command) -> bool:
        if not self.is_op(*_REDIRECTS):
            return False
        operator = self.take().text
        if self.token.kind != "word":
            raise _Unreadable("a redirect to nothing")
        command.redirects.append((operator, self.take().text))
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
}
_NAMES = {*_LETTERS.values(), "pipefail"}
_GLOBS = {"nullglob", "globstar", "dotglob", "nocaseglob", "failglob"}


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
        if match := re.fullmatch(r"-([euxvfa]*)(o?)", word):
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
    """Reads lists as ``set -e`` runs them. ``errexit`` and ``pipefail`` say what the block
    needs; ``why`` what neither would catch."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.why: list[str] = []
        self.exits: set[int] = set()  # where an `|| exit` is needed
        self.errexit = False
        self.pipes = False  # a pipe whose failure must stop the block
        self.pipes_in_conditions = False
        self.sets_pipefail = False

    def list(
        self, chains: list[_Chain], *, more: bool, unseen: bool, asked: bool
    ) -> None:
        """*more*: another command may run after this list. *unseen*: ``set -e`` is off in
        all of it. *asked*: it is a condition, its failure an answer (so unseen too)."""
        for n, chain in enumerate(chains):
            follows = n + 1 < len(chains)
            matters = follows and not _only_talks(chain)
            self.errexit |= matters
            if matters and unseen:
                self.say(
                    chain,
                    "is in a condition or a `( ... )`, where nothing stops at a failure: join its commands with `&&`",
                )
            self.chain(chain, more=more or follows, unseen=unseen, asked=asked)

    def chain(self, chain: _Chain, *, more: bool, unseen: bool, asked: bool) -> None:
        if chain.background:
            self.say(
                chain,
                "runs beside the rest (`&`), so its failure is not seen: take the `&` "
                "out, or start it in a step of its own",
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
            relied = chain.pipelines[last_or + 1 :]
            if any(map(_is_test, relied[:-1])) or _exits(relied[-1]):
                self.say(
                    chain,
                    "stops the rest when its test is false: write it as "
                    "`if ...; then ...; fi`, or end it with `|| exit 1`",
                )
            self.exits.add(chain.end)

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
        if len(pipeline.commands) > 1:
            self.pipes_in_conditions |= asked
            self.pipes |= not asked
        for command in pipeline.commands:
            self.command(command, chain, more=more, asked=asked, unseen=unseen)

    def command(
        self, command: _Command, chain: _Chain, *, more: bool, asked: bool, unseen: bool
    ) -> None:
        if command.kind in ("subshell", "test") and more and not unseen:
            self.exits.add(chain.end)
        if command.kind == "loop" and unseen:
            self.say(chain, "has a loop where nothing stops it at a failure")
        for part in command.conditions:
            self.list(part, more=False, unseen=True, asked=True)
        for body in command.bodies:
            again = command.kind == "loop"  # the next round follows the last command
            # a subshell gives its status on, and what follows it is told by an `|| exit`
            goes_on = again or (more and command.kind != "subshell")
            self.list(body, more=goes_on, unseen=unseen, asked=asked)
            if again:
                self.errexit = True
        self.words(command, chain, more=more, asked=asked, unseen=unseen)

    def words(
        self, command: _Command, chain: _Chain, *, more: bool, asked: bool, unseen: bool
    ) -> None:
        given, called = (
            _called(command.words) if command.kind == "simple" else ([], command.words)
        )
        name = called[0] if called else ""
        if name == "set" and "pipefail" in _options_set(called[1:]):
            self.sets_pipefail = True
        if name == "shopt" and not (
            called[1:2] in (["-s"], ["-u"]) and _GLOBS.issuperset(called[2:])
        ):
            raise _Unreadable("a `shopt` that may turn the stop off")
        if name == "eval" and not _is_one_substitution(called[1:]):
            raise _Unreadable("an `eval`: write its commands as they are")
        inner = [body for word in command.words for body in _substitutions(word)]
        for body in inner:
            self.substitution(body, chain, asked=asked)
        if any(_substitutions(target) for _, target in command.redirects):
            self.say(
                chain,
                "has a `$(...)` after a `<` or `>`, whose failure is not seen: give the "
                "value first (`X=$(...)`)",
            )
        values = sum(len(_substitutions(word)) for word in given)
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

    def substitution(self, body: str, chain: _Chain, *, asked: bool) -> None:
        """What runs in a ``$(...)``: ``set -e`` is off in it, and nothing is added there."""
        inner = _Judge(body)
        chains, heredocs = _read(body)
        inner.list(chains, more=False, unseen=True, asked=asked)
        if inner.why or inner.exits or heredocs:
            self.say(
                chain,
                "has a `$(...)` in which a failure is not seen (`$(a; b)`): take it out, "
                "or join its commands with `&&`",
            )
        self.pipes |= inner.pipes
        self.pipes_in_conditions |= inner.pipes_in_conditions

    def say(self, chain: _Chain, what: str) -> None:
        shown = " ".join(self.text[chain.start : chain.end].split())
        shown = shown if len(shown) <= 60 else shown[:59] + "…"
        self.why.append(f"`{shown}` {what}")


def _is_one_substitution(args: list[str]) -> bool:
    """``eval "$(ssh-agent -s)"``: one argument, one ``$(...)`` from end to end."""
    if len(args) != 1:
        return False
    word = args[0]
    if word[:1] == '"' and word[-1:] == '"':
        word = word[1:-1]
    return word.startswith("$(") and _substitution_end(word, 2) == len(word)


def _is_test(pipeline: _Pipeline) -> bool:
    first = pipeline.commands[0]
    if first.kind == "test" or first.words[:1] in (["["], ["test"]):
        return True
    return first.words[:1] == ["grep"] and any(
        re.match(r"-\w*q", w) for w in first.words[1:]
    )


def _exits(pipeline: _Pipeline) -> bool:
    return pipeline.commands[0].words[:1] == ["exit"]


def _ends_in_exit(chain: _Chain) -> bool:
    """Is it ``... || exit``? What stands left of it is relied on, not asked."""
    if chain.joins[-1:] != ["||"]:
        return False
    commands = chain.pipelines[-1].commands
    return len(commands) == 1 and commands[0].words[:1] == ["exit"]


def _only_talks(chain: _Chain) -> bool:
    """A lone ``echo`` (``a || { echo no >&2; exit 1; }``): nothing rests on it. One that
    writes a file can fail."""
    commands = [c for p in chain.pipelines for c in p.commands]
    return (
        len(commands) == 1
        and commands[0].words[:1] in (["echo"], ["printf"], [":"])
        and set(commands[0].redirects) <= {(">&", "2"), (">&", "1"), (">", "/dev/null")}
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


def _set_already(chains: list[_Chain]) -> tuple[bool, bool]:
    """Whether the block's first command is a ``set`` that turns on (-e, pipefail)."""
    if not chains or chains[0].joins or chains[0].background:
        return False, False
    first, *others = chains[0].pipelines[0].commands
    if others or first.words[:1] != ["set"] or first.redirects:
        return False, False
    on = _options_set(first.words[1:])
    return "errexit" in on, "pipefail" in on


def _judge(block: str) -> tuple[_Judge, tuple[bool, bool]]:
    try:
        chains, heredocs = _read(block)
        judge = _Judge(block)
        judge.list(chains, more=False, unseen=False, asked=False)
        for text in heredocs:
            for body in _substitutions(text, quotes=False):
                judge.substitution(body, chains[0], asked=False)
        return judge, _set_already(chains)
    except RecursionError:
        raise _Unreadable("it nests too deep") from None


def stop_at_failure(block: str) -> str:
    r"""*block* as it must run to stop at its first failed command: as it is when it does so
    already, else with what makes it (the module's text says what). ``ValueError``, with the
    reason, when nothing added would do. What it gives is given back unchanged.

    >>> stop_at_failure("make build | tail -3").splitlines()[0]
    'set -eo pipefail  # added: stop at the first failure'
    >>> stop_at_failure("if a | grep -q x; then echo on; else b; fi")
    'if a | grep -q x; then echo on; else b; fi'
    """
    judge, already = _judge(block)
    if not judge.why and judge.exits:  # what stands left of an `|| exit` is read again
        if not judge.exits <= {t.end for t in _tokens(block) if t.kind != "text"}:
            raise ValueError(
                "it cannot be made to stop at a failure"
            )  # pragma: no cover
        for at in sorted(judge.exits, reverse=True):
            block = f"{block[:at]} || exit{block[at:]}"
        judge, already = _judge(block)
        if judge.exits:  # pragma: no cover - an `|| exit` answers for its chain
            raise ValueError("it cannot be made to stop at a failure")
    if judge.why:
        raise ValueError(judge.why[0])
    errexit, pipefail = already
    if judge.pipes and judge.pipes_in_conditions:
        raise ValueError(
            "it has a pipe in a condition and another outside one: bash cannot stop at a "
            "failure in the second without changing the first; make them two steps, or "
            "write the first one's output to a file"
        )
    if judge.sets_pipefail and judge.pipes_in_conditions:
        raise ValueError(
            "`pipefail` can turn its condition with a pipe round: take it out"
        )
    if (errexit or not (judge.errexit or judge.pipes)) and (
        pipefail or not judge.pipes
    ):
        return block
    line = "set -eo pipefail" if judge.pipes else "set -e"
    return f"{line}{ADDED}\n{block}"


def goes_on_after_failure(block: str) -> str:
    """Why *block*, run as it is, could go on after a failed command; ``""`` when it stops.

    >>> print(goes_on_after_failure("cd a; make"))
    it goes on after a failed command; one that stops:
    set -e  # added: stop at the first failure
    cd a; make
    >>> goes_on_after_failure("set -e; cd a; make"), goes_on_after_failure("cd a && make")
    ('', '')
    """
    try:
        stops = stop_at_failure(block)
    except ValueError as exc:
        return str(exc)
    if stops == block:
        return ""
    return f"it goes on after a failed command; one that stops:\n{stops}"
