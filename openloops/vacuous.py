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
  are judged by the command they carry.
- ``error``: **a grep over the issue's own text.** ``gh issue view N | grep -q WORD`` on
  this very issue: its body holds the Verify line, so WORD is always there.
- ``warning``: **a grep for a word both answers contain.** ``grep -q allowed`` also
  matches ``"allowed": false``; ``grep -q active`` matches ``inactive``.
- ``warning``: **a check that also accepts a stand-in.** A device listing that shows
  simulators and emulators too (``STAND_INS``), with nothing filtering them out.

Only what is certain from the text is judged: an unknown program is assumed able to
fail, and text that does not parse, or uses ``pipefail``, a subshell or a compound
command, is not judged (``None``). Judging is the cheap direction to be wrong in, but a
false "cannot fail" keeps an honest task open, so each rule stays narrow.

>>> cannot_fail("ssh host df -h /tmp").level
'error'
>>> cannot_fail("hatchway check x | grep -q allowed").level
'warning'
>>> cannot_fail("gh secret list -R o/r --json name -q '.[].name' | grep -qx NAME") is None
True
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

__all__ = [
    "BOTH_ANSWER_WORDS",
    "FILTERS",
    "REPORTERS",
    "STAND_INS",
    "Vacuity",
    "cannot_fail",
]

#: Programs whose exit status reports nothing about a condition: they print, and exit 0.
REPORTERS = frozenset(
    {
        ":", "true", "echo", "printf", "date", "uptime", "whoami", "hostname", "uname",
        "pwd", "df", "free", "ps", "w", "who", "nproc", "sw_vers", "vm_stat", "sleep",
        "cal", "env", "id", "groups", "locale", "tty",
    }
)  # fmt: skip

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

#: Words for which ``grep WORD`` also matches the other answer: ``"allowed": false``,
#: ``inactive``, ``not ready``, ``disabled``. Matched case-insensitively.
BOTH_ANSWER_WORDS = frozenset(
    {
        "allowed", "enabled", "ok", "success", "successful", "passed", "pass", "valid",
        "active", "ready", "exists", "present", "available", "installed", "running",
        "healthy", "granted", "approved", "verified", "authorized", "authenticated",
        "configured", "connected", "online", "up", "true", "false", "done", "complete",
        "completed", "found", "open", "set", "on",
    }
)  # fmt: skip

#: Listings that show a stand-in beside the real thing: ``(program words, stand-in)``.
#: A grep over one passes on the stand-in unless something filters it out.
STAND_INS = (
    (("xcrun", "xctrace", "list", "devices"), "simulators"),
    (("xctrace", "list", "devices"), "simulators"),
    (("instruments", "-s", "devices"), "simulators"),
    (("xcrun", "simctl", "list"), "simulators"),
    (("adb", "devices"), "emulators and its own 'List of devices attached' header"),
    (("flutter", "devices"), "simulators, emulators and the desktop"),
)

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
_TEXT_FIELDS = frozenset({"body", "comments", "title"})

_OPS = frozenset({"|", "&&", "||", ";", "&", "|&"})
_UNJUDGED = frozenset({"(", ")", "{", "}", "!", "if", "then", "else", "elif", "fi",
                       "for", "while", "until", "do", "done", "case", "esac", "function",
                       "[[", "]]", "select", "coproc"})  # fmt: skip
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_BARE_WORD = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_REF = re.compile(r"^(?P<repo>[\w.-]+/[\w.-]+)#(?P<number>\d+)$")


@dataclass(frozen=True)
class Vacuity:
    """Why a check cannot fail. ``level`` is ``error`` (certain) or ``warning`` (likely)."""

    level: Literal["error", "warning"]
    reason: str


# --------------------------------------------------------------------------- parsing


def _mask_substitutions(command: str) -> str:
    """``$(...)``, ``<(...)``, ``>(...)`` and backtick bodies as one opaque word each.

    Their content does not decide the outer exit status; their parentheses would only
    confuse the split. Quotes are respected around them, roughly: this is for the
    top-level structure, not for judging what the body does.
    """
    out, i, n = [], 0, len(command)
    while i < n:
        c = command[i]
        if c in "$<>" and command.startswith("(", i + 1):
            depth, j = 1, i + 2
            while j < n and depth:
                depth += {"(": 1, ")": -1}.get(command[j], 0)
                j += 1
            out.append("SUBST")
            i = j
        elif c == "`":
            j = command.find("`", i + 1)
            out.append("SUBST")
            i = n if j < 0 else j + 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _tokens(command: str) -> list[str] | None:
    lexer = shlex.shlex(
        _mask_substitutions(command), posix=True, punctuation_chars=";&|"
    )
    lexer.whitespace_split = True
    try:
        return list(lexer)
    except ValueError:
        return None


def _parse(command: str) -> list[tuple[str, list[list[str]]]] | None:
    """The command as ``[(operator before it, pipeline)]``, a pipeline being its simple
    commands' words; ``None`` for what is not judged (see the module docstring)."""
    tokens = _tokens(command)
    if not tokens or "pipefail" in command:
        return None
    lists: list[tuple[str, list[list[str]]]] = []
    op, pipeline, words = "", [], []
    for token in tokens:
        if token in _OPS:
            if not words:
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
    return lists or None


def _unwrap(words: Sequence[str]) -> tuple[list[str], str | None]:
    """The words of the command that decides the status, past ``VAR=x``, wrappers and
    ``ssh host``; or ``([], text)`` when the deciding command is a string to reparse."""
    words = list(words)
    while words:
        while words and _ASSIGNMENT.match(words[0]):
            words = words[1:]
        if not words:
            return [], None
        name = words[0].rsplit("/", 1)[-1]
        if name in WRAPPERS:
            rest, takes = words[1:], WRAPPERS[name]
            value_opts = _WRAPPER_VALUE_OPTS.get(name, set())
            while rest and (rest[0].startswith("-") or _ASSIGNMENT.match(rest[0])):
                rest = rest[2:] if rest[0] in value_opts else rest[1:]
            words = rest[takes:]
            continue
        if name in SHELLS:
            for k, word in enumerate(words[1:], 1):
                if (
                    word.startswith("-")
                    and "c" in word.lstrip("-")
                    and k + 1 < len(words)
                ):
                    return [], words[k + 1]
            return words, None
        if name == "ssh":
            k = 1
            while k < len(words) and words[k].startswith("-"):
                flag = words[k]
                k += 2 if len(flag) == 2 and flag[1] in _SSH_VALUE_OPTS else 1
            remote = words[k + 1 :]
            if not remote:
                return words, None
            return [], " ".join(remote)
        return words, None
    return [], None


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


def _reports_only(words: Sequence[str], *, piped: bool) -> str:
    """Why this simple command, at the end of a pipeline, cannot fail ('' when it can)."""
    name = words[0].rsplit("/", 1)[-1]
    if name in REPORTERS:
        return f"`{name}` exits 0 whatever the task's state: it shows, it does not test"
    if piped and name in FILTERS:
        if name == "jq" and any(
            w in ("-e", "--exit-status")
            or (w.startswith("-") and not w.startswith("--") and "e" in w)
            for w in words[1:]
        ):
            return ""
        program = " ".join(words[1:])
        if name in ("awk", "gawk", "mawk") and "exit" in program:
            return ""
        if name == "sed" and re.search(r"[qQ]\s*\d", program):
            return ""
        return f"the pipeline ends in `{name}`, which exits 0 whatever it reads"
    return ""


def _status_vacuity(command: str, *, depth: int = 0) -> str:
    """Why *command*'s exit status cannot be non-zero ('' when it can, or is unjudged)."""
    if depth > 3:
        return ""
    lists = _parse(command)
    if lists is None:
        return ""

    def pipeline_reason(pipeline: list[list[str]]) -> str:
        words, inner = _unwrap(pipeline[-1])
        if inner is not None:
            return _status_vacuity(inner, depth=depth + 1)
        if not words:
            return ""
        return _reports_only(words, piped=len(pipeline) > 1)

    # `;` and `&` lists: the last one decides. Within an and-or list, `A && B` cannot
    # fail only if neither can; `A || B` cannot fail if either cannot.
    last_start = max((k for k, (op, _) in enumerate(lists) if op in ("", ";", "&")))
    reason = ""
    for k, (op, pipeline) in enumerate(lists[last_start:]):
        here = pipeline_reason(pipeline)
        if k == 0:
            reason = here
        elif op == "&&":
            reason = reason if (reason and here) else ""
        elif op == "||":
            if here and not reason:
                reason = (
                    f"a fallback after `||` succeeds whenever the check fails ({here})"
                )
            reason = reason or here
    return reason


def _pipelines(command: str, *, depth: int = 0) -> list[list[list[str]]]:
    """Every pipeline of *command* with wrappers taken off, reparsing carried commands."""
    if depth > 3:
        return []
    lists = _parse(command) or []
    out: list[list[list[str]]] = []
    for _, pipeline in lists:
        unwrapped: list[list[str]] = []
        for words in pipeline:
            inner_words, inner = _unwrap(words)
            if inner is not None:
                out.extend(_pipelines(inner, depth=depth + 1))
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


def _prints_text(json_fields: set[str] | None, jq: str | None) -> bool:
    """Whether a ``gh`` read prints the issue's own words, given its ``--json`` and ``--jq``."""
    if jq is not None:
        return any(re.search(rf"\b{f}\b", jq) for f in _TEXT_FIELDS)
    return json_fields is None or bool(json_fields & _TEXT_FIELDS)


_API_ISSUE = re.compile(
    r"^/?repos/(?P<repo>[^/]+/[^/]+)/issues/(?P<number>\d+)(?:/comments)?/?(?:\?.*)?$"
)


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
    repo, number, json_fields, k = "", "", None, 3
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
        elif not word.startswith("-") and not number:
            match = re.search(r"(?:^|/(?:issues|pull)/)(\d+)$", word)
            if match:
                number = match.group(1)
                url = re.match(r"https?://github\.com/([^/]+/[^/]+)/", word)
                repo = repo or (url.group(1) if url else "")
        k += 1
    if not _prints_text(json_fields, jq if json_fields is not None else None):
        return None
    return (repo, number) if number else None


def _greps_own_text(pipeline: list[list[str]], ref: str) -> bool:
    match = _REF.match(ref or "")
    if not match or len(pipeline) < 2 or _grep_parts(pipeline[-1]) is None:
        return False
    for words in pipeline[:-1]:
        target = _gh_view_target(words)
        if target and target[1] == match["number"]:
            if not target[0] or target[0].lower() == match["repo"].lower():
                return True
    return False


def _both_answers(pipeline: list[list[str]]) -> str:
    parts = _grep_parts(pipeline[-1])
    if parts is None or len(pipeline) < 2:
        return ""
    flags, patterns = parts
    if "-v" in flags or "-x" in flags or "--line-regexp" in flags or len(patterns) != 1:
        return ""
    word = patterns[0]
    if _BARE_WORD.match(word) and word.lower() in BOTH_ANSWER_WORDS:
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


def cannot_fail(command: str, *, ref: str | None = None) -> Vacuity | None:
    """Why the check *command* cannot fail, or ``None`` when it can (or is not judged).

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
    pipelines = _pipelines(command)
    if ref and any(_greps_own_text(p, ref) for p in pipelines):
        return Vacuity(
            "error",
            "the grep reads this issue's own text, which holds the Verify line, so it "
            "always matches: check the world, not the issue",
        )
    for pipeline in pipelines:
        if reason := _both_answers(pipeline) or _stand_in(pipeline):
            return Vacuity("warning", reason)
    return None
