"""Checks that cannot fail: a ``**Verify:**`` command whose exit status says nothing (#400).

``ol done``, ``ol sweep-close`` and ``ol owed`` treat a Verify command's exit status as
the answer to "is this task done?". A command that exits 0 whatever the world looks like
answers "yes" before anything was done, so a task closes unfinished. This module finds
the shapes of that, from the command's text alone. Pure: no I/O, no model.

:func:`cannot_fail` returns one :class:`Vacuity` (a ``level`` and a ``reason``) or
``None``. The shapes, each a row of module data so that a miss is one entry and one test:

- ``error``: **no condition at all.** The exit status comes from a command that only
  reports (``REPORTERS``: ``df``, ``echo``, ``date`` ...), from a filter at the end of a
  pipeline (``FILTERS``: ``| head``, ``| wc -l``, ``| jq .x`` without ``-e``), or from an
  ``|| true`` fallback. ``ssh host CMD``, ``timeout N CMD``, ``sh -c '...'`` and the like
  are judged by the command they carry; behind ``ssh`` or ``sudo``, ``true`` and its kin
  are a real check of getting in (``REACH_CHECKS``), and are not judged.
- ``error``: **a value read and not tested.** ``gh issue view N --json state`` exits 0
  whatever the state is.
- ``error``: **a grep over the issue's own text.** ``gh issue view N | grep -q WORD`` on
  this very issue: its body holds the Verify line, so WORD is always there. (A
  ``warning`` when the pattern is anchored with ``^``, or when it reads who commented, or
  how many did; a value in the header ``gh`` prints, ``^state:.*CLOSED``, is not judged.)
- ``warning``: **a grep for a word both answers contain.** ``grep -q allowed`` also
  matches ``"allowed": false``; ``grep -q active`` matches ``inactive``.
- ``warning``: **a check that also accepts a stand-in.** A device listing that shows
  simulators and emulators too (``STAND_INS``), with nothing filtering them out.
- ``warning``: **a check that reads comments** (:data:`COMMENT_READS`). It can fail, but its
  pass says nothing about the person: agents comment under the person's own login, so no
  author, association, word or count tells whose answer it is (ADR-015 §1). Its
  :attr:`Vacuity.fault` is :data:`CANNOT_TELL`.

Only what is certain from the text is judged: an unknown program is assumed able to
fail, and text that does not parse, or uses ``pipefail``, a subshell or a compound
command, is not judged (``None``). Judging is the cheap direction to be wrong in, but a
false "cannot fail" keeps an honest task open, so each rule stays narrow. The rule on
comments is the exception, and is wide: a question that closes unanswered is lost, so it
looks at the whole text, substitutions and compound commands included.

>>> cannot_fail("ssh host df -h /tmp").level
'error'
>>> cannot_fail("hatchway check x | grep -q allowed").level
'warning'
>>> cannot_fail("gh secret list -R o/r --json name -q '.[].name' | grep -qx NAME") is None
True
>>> cannot_fail("gh issue view 12 -R o/r --comments | grep -q 'option A'").fault
'the check cannot tell who answered'
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

__all__ = [
    "BOTH_ANSWER_WORDS",
    "CANNOT_FAIL",
    "CANNOT_TELL",
    "COMMENT_READS",
    "FILTERS",
    "GATES",
    "NEGATED_WORDS",
    "REACH_CHECKS",
    "REPORTERS",
    "STAND_INS",
    "Vacuity",
    "cannot_fail",
]

#: Programs whose exit status reports nothing about a condition: they print, and exit 0.
REPORTERS = frozenset(
    {
        ":", "true", "echo", "printf", "date", "uptime", "whoami", "hostname", "uname",
        "pwd", "df", "free", "w", "who", "nproc", "sw_vers", "vm_stat", "sleep", "cal",
        "env", "locale",
    }
)  # fmt: skip

#: Reporters that are a real check behind ``ssh`` or ``sudo``: ``ssh host true`` exits 255
#: when the host refuses, ``sudo -n true`` exits 1 without the right. ``df`` and the like
#: stay reporters there: the task was about what they show, not about getting in.
REACH_CHECKS = frozenset(
    {":", "true", "echo", "printf", "hostname", "whoami", "pwd", "uname"}
)
#: The wrappers behind which a :data:`REACH_CHECKS` program checks access.
GATES = frozenset({"ssh", "sudo", "doas"})

#: Programs that read standard input and exit 0 whatever it held. At the end of a
#: pipeline they decide its status, so the pipeline cannot fail. (Given file arguments
#: they can fail on a missing file, so they are judged only after a ``|``.)
FILTERS = frozenset(
    {
        "head", "tail", "sort", "uniq", "wc", "cut", "tr", "cat", "tee", "column", "nl",
        "fold", "fmt", "rev", "tac", "sed", "awk", "gawk", "mawk", "jq", "yq", "less",
        "more", "paste", "expand", "unexpand", "base64", "xxd", "od", "strings",
    }
)  # fmt: skip

#: Words for which ``grep WORD`` also matches the other answer in a JSON-ish answer:
#: ``"allowed": false``. Matched case-insensitively. Not judged when the producer prints
#: one value (``--jq``, ``-q``, ``jq -r``): there is no key beside a value then.
BOTH_ANSWER_WORDS = frozenset({"allowed", "ok", "granted"})
#: Words a negation contains (``inactive``, ``unavailable``, ``not ready``): ``grep -q
#: active`` matches both answers whatever the producer prints.
NEGATED_WORDS = frozenset(
    {
        "active", "available", "valid", "authorized", "authenticated", "healthy",
        "connected", "installed", "verified", "configured", "ready", "approved",
        "successful", "complete", "found", "reachable", "allowed",
    }
)  # fmt: skip

#: Listings that show a stand-in beside the real thing: ``(program words, stand-in)``.
#: A grep over one passes on the stand-in unless something filters it out.
STAND_INS = (
    (("xcrun", "xctrace", "list", "devices"), "simulators"),
    (("xctrace", "list", "devices"), "simulators"),
    (("instruments", "-s", "devices"), "simulators"),
    (("adb", "devices"), "emulators and its own 'List of devices attached' header"),
    (("flutter", "devices"), "simulators, emulators and the desktop"),
)

_ASKS_GITHUB = (
    r"\bgh\s+(?:issue|pr|search|api|discussion|status)\b|\bapi\.github\.com\b"
)
#: What a check that reads comments holds, each row a set of patterns that its text matches
#: in any order. Wide on purpose: a GitHub read that names comments in any way counts, so
#: a variable, a computed number or another program's filter hides none.
COMMENT_READS = (
    (_ASKS_GITHUB, r"(?i)comment(?!ar)"),
    # a review, a timeline and a discussion's answer hold the words of a comment too
    (_ASKS_GITHUB, r"\b(?:reviews|latestReviews|timeline\w*|answer)\b", r"\bbody"),
    # the page of an issue shows its comments
    (
        r"\b(?:curl|wget)\b",
        r"(?<!api\.)\bgithub\.com/[^\s'\"]{1,200}/(?:issues|pull|discussions)/\d",
    ),
)
#: ``-c``, short for ``--comments``: these in this order, within one simple command, since
#: ``-c`` is another thing to ``grep`` and ``bash``.
_SHORT_COMMENT_READ = (r"\bgh\s+(?:issue|pr)\b", r"\bview\b", r"\s-cR?(?![\w-])")

#: Words that, inside a ``grep -v`` or a ``grep`` pattern, show a stand-in was excluded.
STAND_IN_WORDS = ("simulator", "emulator", "virtual")

#: Wrappers whose exit status is the status of the command they run, and how many
#: arguments each takes before that command (options are skipped as well).
WRAPPERS = {
    "timeout": 1, "gtimeout": 1, "nice": 0, "nohup": 0, "command": 0, "exec": 0,
    "sudo": 0, "doas": 0, "time": 0, "caffeinate": 0, "env": 0, "stdbuf": 0,
}  # fmt: skip
#: Options of a wrapper that take a value (``nice -n 10``, ``sudo -u x``).
_WRAPPER_VALUE_OPTS = {
    "nice": {"-n"},
    "sudo": {"-u", "-g", "-h", "-p"},
    "timeout": {"-s", "-k"},
}
_WRAPPER_VALUE_OPTS["gtimeout"] = _WRAPPER_VALUE_OPTS["timeout"]
#: Shells whose ``-c`` string is the command.
SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh"})
#: ``ssh`` options that take a value.
_SSH_VALUE_OPTS = set("BbcDEeFIiJLlmOoPpQRSWw")
#: ``gh`` reads that print an issue's (or a pull request's) own text.
_GH_VIEWS = (("issue", "view"), ("pr", "view"))
#: ``gh issue/pr view`` options that take a value.
_GH_VALUE_OPTS = frozenset({"-R", "--repo", "-q", "--jq", "--json", "-t", "--template"})
#: ``--json`` fields that carry the issue's own words.
_TEXT_FIELDS = frozenset({"body", "comments"})

_OPS = frozenset({"|", "&&", "||", ";", "&", "|&"})
_UNJUDGED = frozenset({"(", ")", "{", "}", "!", "if", "then", "else", "elif", "fi",
                       "for", "while", "until", "do", "done", "case", "esac", "function",
                       "[[", "]]", "select", "coproc"})  # fmt: skip
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
#: ``2>&1``, ``>&2``, ``&>file``, ``&>>file``: an ``&`` that is a redirection, not a list.
_DUP_REDIRECT = re.compile(r"\d*[<>]&\d*-?|&>>?")
_BARE_WORD = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_REF = re.compile(r"^(?P<repo>[\w.-]+/[\w.-]+)#(?P<number>\d+)$")


#: What is wrong with a check, as a surface says it: its exit 0 is no evidence, because
#: it always comes, or because it does not say whose answer it saw.
CANNOT_FAIL = "the check cannot fail"
CANNOT_TELL = "the check cannot tell who answered"


@dataclass(frozen=True)
class Vacuity:
    """Why a check's pass says nothing. ``level`` is ``error`` (certain) or ``warning``
    (likely); ``fault`` is the one line to show before the ``reason``. ``of_comments``: the
    check reads comments, so its pass, though no evidence that the task is done, may mean
    that a command which posts one has run."""

    level: Literal["error", "warning"]
    reason: str
    fault: str = CANNOT_FAIL
    of_comments: bool = False


# --------------------------------------------------------------------------- parsing


def _end_of_paren(text: str, j: int) -> int:
    """Where a ``$(`` body that starts at *j* ends (just past its ``)``), the shell's
    way: quotes, escapes, backticks and nested ``$(`` inside it are skipped whole."""
    depth, n = 1, len(text)
    while j < n:
        c = text[j]
        if c == "\\":
            j += 2
        elif text.startswith("$$", j):  # the shell's pid, then whatever follows
            j += 2
        elif text.startswith("$'", j):  # $'...': backslash escapes, \' too
            j += 2
            while j < n and text[j] != "'":
                j += 2 if text[j] == "\\" else 1
            j += 1
        elif c == "'":
            k = text.find("'", j + 1)
            j = n if k < 0 else k + 1
        elif c == '"':
            j = _end_of_dquote(text, j + 1)
        elif c == "`":
            j = _end_of_backtick(text, j + 1)
        elif c == "$" and text.startswith("(", j + 1):
            j = _end_of_paren(text, j + 2)
        else:
            depth += {"(": 1, ")": -1}.get(c, 0)
            j += 1
            if not depth:
                return j
    return n


def _end_of_dquote(text: str, j: int) -> int:
    """Where a double-quoted string whose body starts at *j* ends (past its ``"``)."""
    n = len(text)
    while j < n:
        c = text[j]
        if c == "\\":
            j += 2
        elif c == '"':
            return j + 1
        elif c == "$" and text.startswith("(", j + 1):
            j = _end_of_paren(text, j + 2)
        elif c == "`":
            j = _end_of_backtick(text, j + 1)
        else:
            j += 1
    return n


def _end_of_backtick(text: str, j: int) -> int:
    """Where a backtick body that starts at *j* ends (past its unescaped backtick)."""
    n = len(text)
    while j < n:
        if text[j] == "\\":
            j += 2
        elif text[j] == "`":
            return j + 1
        else:
            j += 1
    return n


def _mask_substitutions(command: str) -> str:
    """The command's top-level structure as plain text: ``$(...)``, ``<(...)``,
    ``>(...)`` and backtick bodies as one opaque word each, a newline outside quotes as
    ``;``, a line continuation and a ``# comment`` dropped, ``2>&1``-style redirections
    dropped.

    A substitution's content does not decide the outer exit status, and its parentheses
    would only confuse the split; a redirection's ``&`` is no background list. Quotes
    and backslashes are followed: this is for the top-level structure, not for judging
    what a body does.
    """
    command = _DUP_REDIRECT.sub(" ", command.replace("\r\n", "\n"))
    out, i, n, quote = [], 0, len(command), ""
    while i < n:
        c = command[i]
        if c == "\\" and quote != "'" and i + 1 < n:
            if (
                command[i + 1] != "\n"
            ):  # a line continuation goes; any other escape stays
                out.append(command[i : i + 2])
            i += 2
        elif quote and not (quote == '"' and (c == "`" or command.startswith("$(", i))):
            quote = "" if c == quote else quote
            out.append(c)
            i += 1
        elif c in "'\"":
            quote = c
            out.append(c)
            i += 1
        elif c == "\n":
            out.append(" ; ")
            i += 1
        elif c == "#" and (not out or out[-1][-1:] in (" ", "\t", ";", "")):
            while i < n and command[i] != "\n":  # a comment, to the end of its line
                i += 1
        elif c in "$<>" and command.startswith("(", i + 1):
            # also inside "...": the body's own quotes must not end the outer ones
            out.append("SUBST")
            i = _end_of_paren(command, i + 2)
        elif c == "`":
            out.append("SUBST")
            i = _end_of_backtick(command, i + 1)
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _tokens(command: str) -> list[str] | None:
    """The command's top-level words, or ``None`` (not judged) when it does not parse or
    nests substitutions past what the scanners follow: the write guard refuses such a
    check before it runs anyway."""
    try:
        masked = _mask_substitutions(command)
    except RecursionError:
        return None
    lexer = shlex.shlex(masked, posix=True, punctuation_chars=";&|")
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError:
        return None


def _is_errexit(option: str) -> bool:
    """Whether a shell option makes an earlier failure end the run (``-e``, ``errexit``)
    or decide a pipeline (``pipefail``)."""
    return option in ("errexit", "pipefail") or bool(
        re.fullmatch(r"-[a-zA-Z]*e[a-zA-Z]*", option)
    )


def _sets_errexit(tokens: Sequence[str]) -> bool:
    """``set -e``, ``set -o errexit``, ``shopt -so pipefail`` as a command of its own: the
    last command does not decide alone then. The words in a comment or an argument set
    nothing."""
    setting = first = False
    for before, token in zip(("", *tokens), tokens):
        first = not before or before in _OPS
        setting = token in ("set", "shopt", "setopt") if first else setting
        setting = setting and token != "--"  # after it, words and no option
        if setting and not first and _is_errexit(token):
            return True
    return False


def _parse(command: str) -> list[tuple[str, list[list[str]]]] | None:
    """The command as ``[(operator before it, pipeline)]``, a pipeline being its simple
    commands' words; ``None`` for what is not judged (see the module docstring). A list
    sent to the background by a final ``&`` ends in ``("&", [])``."""
    tokens = _tokens(command)
    if not tokens or _sets_errexit(tokens):
        return None
    lists: list[tuple[str, list[list[str]]]] = []
    op, pipeline, words = "", [], []
    for token in tokens:
        if token in _OPS:
            if not words:
                if token == ";" and not pipeline:
                    continue  # a blank line, or `;` twice: nothing between
                return None
            pipeline.append(words)
            words = []
            if token in ("|", "|&"):
                continue
            lists.append((op, pipeline))
            op, pipeline = token, []
        elif not words and (token in _UNJUDGED or token.startswith(("(", "[[", "{"))):
            return None  # a compound command or a negation: not judged
        else:
            words.append(token)
    if words:
        pipeline.append(words)
    elif pipeline:
        return None
    if pipeline:
        lists.append((op, pipeline))
    elif op == "&":
        lists.append(("&", []))
    return lists or None


def _past_ssh_options(words: list[str]) -> list[str]:
    k = 0
    while k < len(words) and words[k].startswith("-"):
        flag = words[k]
        if flag == "--":
            return words[k + 1 :]
        k += 2 if len(flag) == 2 and flag[1] in _SSH_VALUE_OPTS else 1
    return words[k:]


def _unwrap(words: Sequence[str]) -> tuple[list[str], str | None, bool]:
    """The words of the command that decides the status, past ``VAR=x``, wrappers and
    ``ssh host``; or ``([], text, ...)`` when the deciding command is a string to reparse.
    The flag says a :data:`GATES` wrapper was passed."""
    words, gated = list(words), False
    while words:
        while words and _ASSIGNMENT.match(words[0]):
            words = words[1:]
        if not words:
            return [], None, gated
        name = words[0].rsplit("/", 1)[-1]
        if name == "command" and len(words) > 1 and words[1] in ("-v", "-V"):
            return words, None, gated  # a lookup, which fails on a missing program
        gated = gated or name in GATES
        if name in WRAPPERS:
            rest, takes = words[1:], WRAPPERS[name]
            value_opts = _WRAPPER_VALUE_OPTS.get(name, set())
            while rest and (rest[0].startswith("-") or _ASSIGNMENT.match(rest[0])):
                rest = rest[2:] if rest[0] in value_opts else rest[1:]
            words = rest[takes:]
            continue
        if name in SHELLS:
            for k, word in enumerate(words[1:], 1):
                flags = word.lstrip("-") if word.startswith("-") else ""
                if "c" in flags and k + 1 < len(words):
                    if any(_is_errexit(option) for option in words[1 : k + 1]):
                        return words, None, gated  # errexit: not judged
                    return [], words[k + 1], gated
            return words, None, gated
        if name == "ssh":
            # options may stand before the host and after it, then maybe a `--`
            remote = _past_ssh_options(_past_ssh_options(words[1:])[1:])
            if not remote:
                return words, None, gated
            return [], " ".join(remote), gated
        return words, None, gated
    return [], None, gated


# --------------------------------------------------------------------------- judging


def _grep_parts(words: Sequence[str]) -> tuple[set[str], list[str]] | None:
    """``(flags, patterns)`` of a grep, or ``None`` when *words* is no grep."""
    if not words or words[0].rsplit("/", 1)[-1] not in ("grep", "egrep", "fgrep", "rg"):
        return None
    flags: set[str] = set()
    patterns: list[str] = []
    rest = list(words[1:])
    while rest:
        word = rest.pop(0)
        if word in ("-e", "--regexp") and rest:
            patterns.append(rest.pop(0))
        elif word.startswith("--"):
            flags.add(word)
        elif word.startswith("-") and len(word) > 1:
            flags.update("-" + c for c in word[1:])
        else:
            if not patterns:
                patterns.append(word)
            break
    return flags, patterns


def _filter_can_fail(name: str, args: Sequence[str]) -> bool:
    """Whether a :data:`FILTERS` program is used in a form whose status is a condition:
    ``jq -e``, a jq ``error``, ``sort -c``, an ``awk``/``sed`` program that exits with a
    status, or a program read from a file (not seen, so not judged)."""
    short = "".join(w[1:] for w in args if w.startswith("-") and not w.startswith("--"))
    program = " ".join(args)
    if name in ("jq", "yq"):
        return "e" in short or "--exit-status" in args or "error" in program
    if name == "sort":
        return bool(set(short) & set("cC")) or "--check" in program
    if name in ("awk", "gawk", "mawk"):
        return "f" in short or "exit" in program
    if name == "sed":
        return "f" in short or bool(re.search(r"[qQ]\s*\d", program))
    return False


def _reports_only(words: Sequence[str], *, piped: bool, gated: bool = False) -> str:
    """Why this simple command, at the end of a pipeline, cannot fail ('' when it can).
    ``gated``: it runs behind ``ssh`` or ``sudo`` directly, where getting in is the check."""
    name = words[0].rsplit("/", 1)[-1]
    if name == "exit":
        if not gated and words[1:] == ["0"]:
            return "`exit 0` exits 0 whatever the task's state"
        return ""
    if name in REPORTERS and not (gated and name in REACH_CHECKS):
        return f"`{name}` exits 0 whatever the task's state: it shows, it does not test"
    if piped and name in FILTERS and not _filter_can_fail(name, words[1:]):
        return f"the pipeline ends in `{name}`, which exits 0 whatever it reads"
    if name == "gh" and _reads_a_value(words):
        return (
            f"this `gh {words[1]}` read exits 0 whatever the value is: nothing tests "
            "what it prints (e.g. | grep -qx VALUE)"
        )
    return ""


def _reads_a_value(words: Sequence[str]) -> bool:
    """Whether *words* is a ``gh`` read of a field of something that is there: an issue, a pull
    request or a run by number, or a repository when its name is not what is asked.
    (``gh repo view o/r --json name``, ``gh pr view BRANCH`` and ``gh release view TAG``
    fail when it is not there, which may be the check.)"""
    jq = _jq_filter(words) or ""
    if "error" in jq or "--exit-status" in words or len(words) < 3:
        return False
    if words[1] == "api":
        return any(_API_ISSUE.match(w) for w in words[2:])
    if words[2] != "view":
        return False
    target, _, json_fields = _view_args(words)
    if words[1] == "repo":
        asked = set(re.findall(r"\w+", jq)) or json_fields or _NAME_FIELDS
        return not asked & _NAME_FIELDS
    if json_fields is None or words[1] not in ("issue", "pr", "run"):
        return False
    return bool(_NUMBERED.search(target))


def _one_reach_check(command: str, *, depth: int = 0) -> bool:
    """Whether *command* is a single :data:`REACH_CHECKS` command (or an ``exit``), and
    nothing else but wrappers (``timeout 5``) and a leading ``cd DIR &&``: the whole of
    what ``ssh host`` or ``sudo`` runs, when getting in is the check. ``ssh host 'df -h;
    true'`` is not one."""
    lists = _parse(command) or []
    while len(lists) > 1 and _moves(lists[0][1]) and lists[1][0] == "&&":
        lists = [("", lists[1][1]), *lists[2:]]
    if depth > 3 or len(lists) != 1 or len(lists[0][1]) != 1:
        return False
    words, inner, _ = _unwrap(lists[0][1][0])
    if inner is not None:
        return _one_reach_check(inner, depth=depth + 1)
    if not words:
        return False
    name = words[0].rsplit("/", 1)[-1]
    return name in REACH_CHECKS or name == "exit"


def _moves(pipeline: list[list[str]]) -> bool:
    return len(pipeline) == 1 and pipeline[0][0] in ("cd", "pushd")


def _status_vacuity(command: str, *, depth: int = 0) -> str:
    """Why *command*'s exit status cannot be non-zero ('' when it can, or is unjudged)."""
    if depth > 3:
        return ""
    lists = _parse(command)
    if lists is None:
        return ""
    if lists[-1] == ("&", []):
        return "it ends in `&`, which sends it to the background and exits 0 at once"

    def pipeline_reason(pipeline: list[list[str]]) -> str:
        words, inner, through = _unwrap(pipeline[-1])
        if inner is not None:
            if through and _one_reach_check(inner):
                return ""
            return _status_vacuity(inner, depth=depth + 1)
        if not words:
            return ""
        return _reports_only(words, piped=len(pipeline) > 1, gated=through)

    # `;` and `&` lists: the last one decides. Within an and-or list, `A && B` cannot
    # fail only if neither can; `A || B` cannot fail if either cannot. A leading `cd`
    # (every command handed to the owner starts with one) decides nothing.
    last_start = max((k for k, (op, _) in enumerate(lists) if op in ("", ";", "&")))
    reason, started = "", False
    for op, pipeline in lists[last_start:]:
        if not started and _moves(pipeline):
            continue
        here = pipeline_reason(pipeline)
        if not started:
            reason, started = here, True
        elif op == "&&":
            reason = reason if (reason and here) else ""
        elif op == "||":
            if here and not reason:
                reason = (
                    f"a fallback after `||` succeeds whenever the check fails ({here})"
                )
            reason = reason or here
    return reason


def _pipelines(
    command: str, *, all_feed: bool = False, depth: int = 0
) -> list[list[list[str]]]:
    """Every pipeline of *command* with wrappers taken off. A carried command (``ssh h
    'CMD' | grep x``) is judged on its own, and its last pipeline stands in its place in
    the outer one. With ``all_feed`` every pipeline of it does, where it feeds a ``|``:
    each prints into it."""
    if depth > 3:
        return []
    lists = _parse(command) or []
    out: list[list[list[str]]] = []
    for _, pipeline in lists:
        unwrapped: list[list[str]] = []
        for k, words in enumerate(pipeline, 1):
            inner_words, inner, _ = _unwrap(words)
            if inner is not None:
                carried = _pipelines(inner, all_feed=all_feed, depth=depth + 1)
                out.extend(carried)
                feeds = all_feed and k < len(pipeline)
                for fed in carried if feeds else carried[-1:]:
                    unwrapped.extend(fed)
            elif inner_words:
                unwrapped.append(inner_words)
        if unwrapped:
            out.append(unwrapped)
    return out


def _jq_filter(words: Sequence[str]) -> str | None:
    for k, word in enumerate(words):
        if word in ("-q", "--jq") and k + 1 < len(words):
            return words[k + 1]
        if word.startswith("--jq="):
            return word.split("=", 1)[1]
    return None


#: A jq filter over the comments that ends in a count or in another of their fields
#: (``.comments | length``, ``.comments[].author.login``): not their words.
_NOT_THE_WORDS = re.compile(r"\|\s*length\b[^|]*$|\.(?!comments\b)\w+\s*$")


def _prints_text(json_fields: set[str] | None, jq: str | None) -> bool:
    """Whether a ``gh`` read prints the issue's own words, given its ``--json`` and ``--jq``."""
    if jq is not None and jq.strip() != ".":
        if re.search(r"\bbody\b", jq):
            return True
        return bool(re.search(r"\bcomments\b", jq))
    return json_fields is None or bool(json_fields & _TEXT_FIELDS)


_API_ISSUE = re.compile(
    r"^/?repos/(?P<repo>[^/]+/[^/]+)/issues/(?P<number>\d+)(?:/comments)?/?(?:\?.*)?$"
)


#: An issue or a pull request named by its number, or by its address.
_NUMBERED = re.compile(r"(?:^#?|/(?:issues|pull)/)(\d+)$")
#: ``gh repo view --json`` fields that say no more than that the repository is there.
_NAME_FIELDS = frozenset({"name", "nameWithOwner", "url", "id", "owner"})


def _view_args(words: Sequence[str]) -> tuple[str, str, set[str] | None]:
    """``(what is viewed, --repo, --json fields)`` of a ``gh THING view`` command."""
    target, repo, json_fields, k = "", "", None, 3
    while k < len(words):
        word = words[k]
        if word in _GH_VALUE_OPTS and k + 1 < len(words):
            if word in ("-R", "--repo"):
                repo = words[k + 1]
            elif word == "--json":
                json_fields = set(words[k + 1].split(","))
            k += 2
            continue
        if word.startswith("--repo="):
            repo = word.split("=", 1)[1]
        elif word.startswith("--json="):
            json_fields = set(word.split("=", 1)[1].split(","))
        elif not word.startswith("-") and not target:
            target = word
        k += 1
    return target, repo, json_fields


def _gh_view_target(words: Sequence[str]) -> tuple[str, str] | None:
    """``(repo or '', number)`` when *words* is a ``gh`` read that prints an issue's (or a
    pull request's) own text: ``gh issue view N``, ``gh pr view N``, ``gh api
    repos/O/R/issues/N[/comments]``."""
    if len(words) < 3 or words[0] != "gh":
        return None
    jq = _jq_filter(words)
    if words[1] == "api":
        for word in words[2:]:
            if match := _API_ISSUE.match(word):
                if not _prints_text(None, jq):
                    return None
                return match["repo"], match["number"]
        return None
    if tuple(words[1:3]) not in _GH_VIEWS:
        return None
    target, repo, json_fields = _view_args(words)
    number = ""
    if match := _NUMBERED.search(target):
        number = match.group(1)
        url = re.match(r"https?://github\.com/([^/]+/[^/]+)/", target)
        repo = repo or (url.group(1) if url else "")
    if not _prints_text(json_fields, jq if json_fields is not None else None):
        return None
    return (repo, number) if number else None


def _greps_own_text(pipeline: list[list[str]], ref: str, *, moved: bool) -> bool:
    """Whether *pipeline* greps the text of issue *ref* itself. ``moved``: the command
    changes folder, so a read with no ``-R`` may be another repository's issue."""
    match = _REF.match(ref or "")
    if not match or len(pipeline) < 2 or _grep_parts(pipeline[-1]) is None:
        return False
    for words in pipeline[:-1]:
        target = _gh_view_target(words)
        if target and target[1] == match["number"]:
            if target[0].lower() == match["repo"].lower() or not (target[0] or moved):
                return True
    return False


_SCALAR_FLAGS = frozenset(
    {"-q", "--jq", "-r", "--raw-output", "-j", "-t", "--template"}
)


def _prints_one_value(producers: list[list[str]]) -> bool:
    """Whether the producer projects one value (``gh ... --jq .x``, ``jq -r``): then
    there is no ``"key": false`` beside it to match."""
    return any(
        w in _SCALAR_FLAGS or w.startswith(("--jq=", "--template="))
        for p in producers
        for w in p
    )


#: What `gh issue view` prints above the body: a value of the issue, not its words.
_HEADER_KEY = re.compile(r"\^(?P<key>[a-z]+):(?P<value>.*)", re.DOTALL)
_HEADER_KEYS = frozenset(
    "title state author labels comments assignees milestone projects number".split()
)
#: The ones that the task may change (`ol done` comments, and who wrote it is known).
_HEADER_TESTS = frozenset("state labels assignees milestone projects".split())


def _says_a_value(pattern: str) -> bool:
    """Whether what follows the key in a header *pattern* holds a word that must be there.

    >>> _says_a_value("\\\\s+CLOSED"), _says_a_value("\\\\s+[A-Z]+"), _says_a_value("")
    (True, False, False)
    """
    literal = re.sub(r"\\.|\[[^\]]*\]|\([^)]*\)[?*{]", " ", pattern)
    return bool(re.search(r"\w\w(?![?*{])", literal))


_OWN_TEXT = (
    "the grep reads this issue's own text, which holds the Verify line, so it always "
    "matches: check the world, not the issue"
)
_OWN_LINE = (
    "the grep reads this issue's own text, where any line may start so: check the "
    "world, not the issue"
)


def _prints_comments_alone(words: list[str]) -> bool:
    """Whether the `gh` read *words* prints an issue's comments and not its text: piped,
    ``gh issue view 7 --comments`` prints nothing else.

    >>> _prints_comments_alone(["gh", "issue", "view", "7", "--comments"])
    True
    >>> _prints_comments_alone(["gh", "issue", "view", "7", "--json=body,comments"])
    False
    """
    text = " ".join(words)
    if re.search(r"/issues/\d+/comments\b", text):
        return True
    if jq := _jq_filter(words):
        alone = re.match(r"\s*\[?\s*\.comments\b", jq)
        return bool(alone) and not re.search(r",\s*\.body\b", jq)
    if fields := re.search(r"\s--json[ =](\S+)", text):
        return "comments" in (names := fields[1].split(",")) and "body" not in names
    return bool(re.search(r"\s(?:--comments|-cR?)(?![\w-])", text))


def _own_text_vacuity(pipeline: list[list[str]]) -> Vacuity | None:
    """What a grep over the issue's own text is worth: ``None`` when it tests a value of
    the header `gh` prints, a ``warning`` when it is anchored to a line's start (the
    Verify line does not start so, another line may) or reads who commented."""
    for words in pipeline[:-1]:
        jq = _jq_filter(words) or ""
        if _NOT_THE_WORDS.search(jq) and not re.search(r"\bbody\b", jq):
            return Vacuity("warning", _ANY_COMMENT, CANNOT_TELL, of_comments=True)
    alone = any(_prints_comments_alone(words) for words in pipeline[:-1])
    flags, patterns = _grep_parts(pipeline[-1]) or (set(), [])
    anchored = patterns and all(p.startswith("^") and "|" not in p for p in patterns)
    literal = {"-F", "--fixed-strings", "-v", "--invert-match"} & flags
    if not anchored or literal or pipeline[-1][0].endswith("fgrep"):
        return Vacuity("error", _OWN_TEXT, of_comments=alone)
    keys = [m for p in patterns if (m := _HEADER_KEY.match(p))]
    keys = [m for m in keys if m["key"] in _HEADER_KEYS]
    if any(not _says_a_value(m["value"]) and m["key"] != "comments" for m in keys):
        return Vacuity("error", _OWN_TEXT, of_comments=alone)
    tested = len(keys) == len(patterns) and all(m["key"] in _HEADER_TESTS for m in keys)
    plain = not any("json" in w or w == "api" for p in pipeline[:-1] for w in p)
    return None if tested and plain else Vacuity("warning", _OWN_LINE)


#: ``systemctl`` questions answered in one word: under ``grep -w`` no negation holds it.
_ONE_WORD_ANSWERS = frozenset({"is-active", "is-enabled", "is-failed"})


def _both_answers(pipeline: list[list[str]], *, fed: list[list[str]]) -> str:
    """Why a grep for one word also matches the other answer (``fed``: every command that
    prints into it, a carried list's earlier ones included)."""
    parts = _grep_parts(pipeline[-1])
    if parts is None or len(pipeline) < 2:
        return ""
    flags, patterns = parts
    if "-v" in flags or "-x" in flags or "--line-regexp" in flags or len(patterns) != 1:
        return ""
    word = patterns[0]
    if not _BARE_WORD.match(word):
        return ""
    if {"-w", "--word-regexp"} & flags and all(
        p[0] == "cd" or (p[0] == "systemctl" and _ONE_WORD_ANSWERS & set(p))
        for p in fed[:-1]
    ):
        return ""
    # A negation holds the word whatever its case (`NotReady`); a JSON key is lower case,
    # so a capitalised word is a table's (`Running`), and a projected value has no key.
    json_key = (
        word.lower() in BOTH_ANSWER_WORDS
        and not _prints_one_value(pipeline[:-1])
        and (word[0].islower() or bool({"-i", "--ignore-case"} & flags))
    )
    if word.lower() in NEGATED_WORDS or json_key:
        return (
            f'`grep {word}` also matches the other answer (such as `"{word}": false` '
            f"or `not {word}`): match the whole value, e.g. "
            f"grep -q '\"{word}\": *true' or grep -qx {word}"
        )
    return ""


def _stand_in(pipeline: list[list[str]]) -> str:
    if len(pipeline) < 2 or _grep_parts(pipeline[-1]) is None:
        return ""
    for program, stand_in in STAND_INS:
        if any(tuple(w[: len(program)]) == program for w in pipeline[:-1]):
            rest = " ".join(" ".join(w) for w in pipeline[1:]).lower()
            if any(word in rest for word in STAND_IN_WORDS):
                return ""
            return (
                f"`{' '.join(program)}` also lists {stand_in}, so the grep can pass with "
                "no real device: filter them out (e.g. | grep -vi simulator) or match the device's id"
            )
    return ""


_ANY_COMMENT = (
    "it reads comments, and agents comment under the person's own login: check what the "
    "answer changed, or write `none possible — a judgement call`; if you have answered, "
    "close the task yourself"
)


def _holds_all(text: str, patterns: Sequence[str]) -> bool:
    return all(re.search(pattern, text) for pattern in patterns)


def _holds_in_order(text: str, patterns: Sequence[str]) -> bool:
    at = 0
    for pattern in patterns:
        found = re.compile(pattern).search(text, at)
        if not found:
            return False
        at = found.end()
    return True


def _reads_comments(command: str) -> bool:
    """Whether *command* reads comments, anywhere in its text.

    >>> _reads_comments('test "$(gh issue view 7 --json comments -q .comments)" != "[]"')
    True
    >>> _reads_comments("gh issue view 7 -c | grep -q yes")
    True
    >>> _reads_comments("gh issue view 7 --json state -q .state | grep -c CLOSED")
    False
    """
    command = command.replace("\\\n", " ")
    if any(_holds_all(command, row) for row in COMMENT_READS):
        return True
    texts = [command]
    try:
        texts.append(_mask_substitutions(command))  # `gh issue view "$(...)" -c`
    except RecursionError:
        pass  # the write guard refuses it anyway
    return any(
        _holds_in_order(part, _SHORT_COMMENT_READ)
        for text in texts
        for part in re.split(r"[|;&\n)]", text)
    )


def cannot_fail(command: str, *, ref: str | None = None) -> Vacuity | None:
    """Why a pass of the check *command* says nothing, or ``None`` when it does (or is not
    judged): it cannot fail, or it cannot tell who answered (:data:`CANNOT_TELL`).

    ``ref`` (``owner/repo#N``) is the issue the check belongs to: with it, a grep over
    that issue's own text is caught.

    >>> cannot_fail("df -h /tmp").reason
    "`df` exits 0 whatever the task's state: it shows, it does not test"
    >>> cannot_fail("test -f x || true").level
    'error'
    >>> cannot_fail("gh issue view 7 -R a/b | grep -q deployed", ref="a/b#7").level
    'error'
    >>> cannot_fail("xcrun xctrace list devices | grep -q iPhone").level
    'warning'
    >>> cannot_fail("test -f x && echo ok") is None
    True
    """
    command = (command or "").strip()
    if not command:
        return None
    if reason := _status_vacuity(command):
        return Vacuity("error", reason)
    pipelines, fed = _pipelines(command), _pipelines(command, all_feed=True)
    moved = any(p[0][0] in ("cd", "pushd") for p in pipelines)
    own = [
        found
        for p in fed
        if ref
        and _greps_own_text(p, ref, moved=moved)
        and (found := _own_text_vacuity(p))
    ]
    if any(found.level == "error" for found in own):
        return min(own, key=lambda found: found.level != "error")
    if _reads_comments(command):
        return Vacuity("warning", _ANY_COMMENT, CANNOT_TELL, of_comments=True)
    if own:
        return own[0]
    for pipeline, whole in zip(pipelines, fed):
        if reason := _both_answers(pipeline, fed=whole) or _stand_in(pipeline):
            return Vacuity("warning", reason)
    return None
