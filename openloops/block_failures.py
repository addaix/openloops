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

- ``! a``, ``a &``, ``export X=$(a)`` and ``$(a; b)``: their failure is not seen;
- ``a; b`` in a condition or left of ``&&``: ``set -e`` is off there;
- ``[ a ] && b`` with a command after it: a test that is false is no failure (``if`` says it);
- a pipe that must stop the block beside one in a condition: ``pipefail`` could turn the
  condition round (``a | grep -q x`` when ``a`` is cut short), and run the other branch;
- what the reader does not know (``case``, a function, ``set +e``): in doubt, no.

A condition (``if a``, ``a || b``) may fail: that is what it is for. Not read: a script in
quotes or in a here-document given to another program (``ssh host 'a; b'``, ``bash <<EOF``),
and a failed ``$(...)`` among a command's arguments. Pure: no I/O.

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
    kind: str  # "word", "op" (an operator, ``\n`` too) or "end"
    start: int
    end: int


_OPERATORS = ("&&", "||", "|&", ";;", "&>>", "&>", ">&", "<&", ">>", "<>", ">|", ";", "&", "|", "(", ")", "<", ">")  # fmt: skip
_HEREDOC = re.compile(
    r"<<(?P<dash>-?)[ \t]*(?P<word>(?:[\w.-]|\\.|'[^'\n]*'|\"[^\"\n]*\")+)"
)


def _tokens(text: str) -> list[_Token]:
    """*text* as bash splits it: comments, line continuations and here-document bodies are
    left out, a quoted or substituted stretch belongs to its word."""
    out: list[_Token] = []
    bodies: list[
        tuple[str, bool]
    ] = []  # here-documents whose text starts at the newline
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
            for word, dash in bodies:
                i = _after_heredoc(text, i, word, dash)
            bodies = []
        elif c == "#":
            i = _line_end(text, i)
        elif text.startswith("<<<", i):
            out.append(_Token("<", "op", i, i + 3))
            i += 3
        elif text.startswith("<<", i):
            if not (m := _HEREDOC.match(text, i)):
                raise _Unreadable("a here-document that cannot be read")
            bodies.append((re.sub(r"[\\'\"]", "", m["word"]), bool(m["dash"])))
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
            out.append(_Token(text[i:end], "word", i, end))
            i = end
    if bodies:
        raise _Unreadable("a here-document with no end")
    out.append(_Token("", "end", n, n))
    return out


def _line_end(text: str, i: int) -> int:
    end = text.find("\n", i)
    return len(text) if end < 0 else end


def _after_heredoc(text: str, i: int, word: str, dash: bool) -> int:
    while i < len(text):
        end = _line_end(text, i)
        line = text[i:end]
        i = min(end + 1, len(text))
        if (line.lstrip("\t") if dash else line) == word:
            return i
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
        close = _find(text, "))", i + 3)
        if re.search(r"[$`'\"\\]\(|`", text[i + 3 : close]):
            raise _Unreadable("a command inside `$((...))`")
        return close + 2
    if text.startswith("$(", i):
        return _substitution_end(text, i + 2)
    if text.startswith("${", i):
        return _until(text, "}", i + 2, inner="$`'\"")
    return i + 1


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
    while i < len(text):
        c = text[i]
        if c == ")" and not depth:
            return i + 1
        if c in "()":
            depth += 1 if c == "(" else -1
            i += 1
        elif c == "#" and text[i - 1] in " \t\n;&|(":
            i = _line_end(text, i)
        elif text.startswith("<<", i) and not text.startswith("<<<", i):
            raise _Unreadable("a here-document inside `$(...)`")
        elif re.compile(r"(?<![\w./-])case\s").match(text, i):
            raise _Unreadable("a `case` inside `$(...)`")
        else:
            i = _piece_end(text, i)
    raise _Unreadable("a `$(` that nothing closes")


# --------------------------------------------------------------------------------
# Lists: ``a && b; c | d``, and the compound commands that hold them.


@dataclass
class _Command:
    kind: str  # "simple", "group" ({ }), "subshell", "if", "loop" or "test" ([[ ]])
    start: int
    end: int = 0
    words: list[str] = field(default_factory=list)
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


_CLOSERS = {"then", "do", "done", "fi", "elif", "else", "}", "esac"}
_UNKNOWN = {"case", "function", "select", "coproc", "time"}
_REDIRECTS = {"<", ">", ">>", "<>", ">|", ">&", "<&", "&>", "&>>"}


class _Reader:
    def __init__(self, text: str) -> None:
        self.text = text
        self.tokens = _tokens(text)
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
            while not self.is_word("]]"):
                if self.token.kind == "end":
                    raise _Unreadable("a `[[` that nothing closes")
                self.take()
            self.take()
        elif self.is_word(*_UNKNOWN) or self.is_word(*_CLOSERS):
            raise _Unreadable(f"`{self.token.text}` here")
        else:
            self.simple(found)
            found.end = self.tokens[self.at - 1].end
            return found
        while self.redirect():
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
            found.words = self.words()
            if self.is_op(";"):
                self.take()
            self.newlines()
        else:
            found.conditions.append(self.body())
        self.expect("do")
        found.bodies.append(self.body())
        self.expect("done")

    def simple(self, found: _Command) -> None:
        found.words = self.words()
        if self.is_op("("):
            raise _Unreadable("a function, or a `(` where no command starts")
        if not found.words and self.tokens[self.at - 1].end <= found.start:
            raise _Unreadable(f"{self.token.text!r} where a command should start")

    def words(self) -> list[str]:
        found: list[str] = []
        while True:
            if self.redirect():
                continue
            if self.token.kind != "word":
                return found
            found.append(self.take().text)

    def redirect(self) -> bool:
        if not self.is_op(*_REDIRECTS):
            return False
        self.take()
        if self.token.kind != "word":
            raise _Unreadable("a redirect to nothing")
        self.take()
        return True


def _read(text: str) -> list[_Chain]:
    """The lists of *text*, or :class:`_Unreadable`."""
    reader = _Reader(text)
    chains = reader.list()
    if reader.token.kind != "end":
        raise _Unreadable(f"{reader.token.text!r} where nothing should follow")
    return chains


# --------------------------------------------------------------------------------
# What a failure does.

_KEEPS_NO_STATUS = {"export", "declare", "typeset", "local", "readonly"}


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
                self.say(chain, "is in a condition, where nothing stops at a failure")
            self.chain(chain, more=more or follows, unseen=unseen, asked=asked)

    def chain(self, chain: _Chain, *, more: bool, unseen: bool, asked: bool) -> None:
        if chain.background:
            self.say(chain, "runs beside the rest (`&`), so its failure is not seen")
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
            if _is_test(chain.pipelines[last_or + 1]):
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
            self.say(chain, "starts with `!`, so its failure is not seen")
        asked = asked or pipeline.negated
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
        name = command.words[0] if command.words else ""
        if name == "set" and any(
            re.match(r"\+\w*e|\+o$", w) for w in command.words[1:]
        ):
            raise _Unreadable("`set +e`: it turns the stop off")
        for word in command.words:
            for body in _substitutions(word):
                inner = _read(body)
                if len(inner) > 1:
                    self.say(chain, "has a `$(a; b)`: a failed `a` in it is not seen")
                self.list(inner, more=False, unseen=unseen, asked=asked)
                if name in _KEEPS_NO_STATUS and (more or not asked):
                    self.say(
                        chain,
                        f"is `{name} X=$(...)`, whose failure is not seen: give the "
                        "value first (`X=$(...)`), then the name",
                    )

    def say(self, chain: _Chain, what: str) -> None:
        shown = " ".join(self.text[chain.start : chain.end].split())
        shown = shown if len(shown) <= 60 else shown[:59] + "…"
        self.why.append(f"`{shown}` {what}")


def _is_test(pipeline: _Pipeline) -> bool:
    first = pipeline.commands[0]
    return first.kind == "test" or first.words[:1] in (["["], ["test"])


def _ends_in_exit(chain: _Chain) -> bool:
    """Is it ``... || exit``? What stands left of it is relied on, not asked."""
    if chain.joins[-1:] != ["||"]:
        return False
    commands = chain.pipelines[-1].commands
    return len(commands) == 1 and commands[0].words[:1] == ["exit"]


def _only_talks(chain: _Chain) -> bool:
    """A lone ``echo`` (``a || { echo no; exit 1; }``): nothing rests on it."""
    commands = [c for p in chain.pipelines for c in p.commands]
    return len(commands) == 1 and commands[0].words[:1] in (["echo"], ["printf"], [":"])


def _substitutions(word: str) -> list[str]:
    """The bodies of the ``$(...)`` and backticks that run when *word* is read."""
    found: list[str] = []
    i = 0
    quoted = False  # inside "...", where a ' is a letter
    while i < len(word):
        if word[i] == '"':
            quoted = not quoted
            i += 1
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
    (first, *others) = chains[0].pipelines[0].commands
    words = first.words
    if others or words[:1] != ["set"] or not all(w[0] in "-p" for w in words[1:]):
        return False, False
    options = [w for w in words[1:] if w.startswith("-")]
    return (
        any("e" in w for w in options),
        "pipefail" in words and any(w.endswith("o") for w in options),
    )


def _judge(block: str) -> tuple[_Judge, tuple[bool, bool]]:
    chains = _read(block)
    judge = _Judge(block)
    judge.list(chains, more=False, unseen=False, asked=False)
    return judge, _set_already(chains)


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
    if pipefail and judge.pipes_in_conditions:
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
