"""The programs known to only read, and the forms in which they do: the one allowlist both
the predicate guard (:func:`openloops.predicate_safety.write_effect`, in its
``unknown_program="allowlist"`` mode) and the run plans' floor
(:func:`openloops.command_risk.risk_floor`) consult (#289).

A program is read in one of two ways here:

- by name (:data:`READ_PROGRAMS`, :data:`SYSTEM_READS`): any use of it only reads, once
  the guard has found no write in its arguments (a redirect, an output option);
- by form (:data:`READ_FORMS`): it reads only in the forms listed (``annals ls``,
  ``ruff check`` without ``--fix``), because the same program also writes.

Pure: no I/O.

>>> reads_by_allowlist('seq', ['1', '3']), reads_by_allowlist('annals', ['ls'])
(True, True)
>>> reads_by_allowlist('annals', ['trash', 'x']), reads_by_allowlist('ruff', ['check', '--fix'])
(False, False)
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

__all__ = [
    "READ_FORMS",
    "READ_PROGRAMS",
    "SYSTEM_READS",
    "ReadForm",
    "reads_by_allowlist",
]

#: Programs the floor knows to only read when the guard finds no write in them. ``gh``,
#: ``git``, ``curl``, ``find``, ``sed`` and the package managers are judged by their
#: arguments there.
READ_PROGRAMS = frozenset(
    {"cd", "pwd", "echo", "printf", "test", "[", "[[", "true", "false", "exit", "sleep"}
    | {"grep", "egrep", "fgrep", "rg", "ls", "cat", "head", "tail", "wc", "jq", "sort"}
    | {
        "uniq",
        "tr",
        "cut",
        "awk",
        "sed",
        "date",
        "which",
        "type",
        "basename",
        "dirname",
    }
    | {"stat", "file", "diff", "cmp", "shasum", "sha256sum", "md5", "realpath", "env"}
    | {"gh", "git", "curl", "find", "npm", "pnpm", "uv", "pip", "pip3", "brew"}
)
#: System tools that report and write nothing (#289's seed): what a replay of a day of
#: agent commands found read only because no rule named them.
SYSTEM_READS = frozenset(
    "seq ps readlink uptime sysctl pgrep lsof dig du df ffprobe memory_pressure pmset "
    "host nslookup id groups whoami hostname uname sw_vers vm_stat iostat netstat "
    "column xxd od hexdump strings nm otool mdls mdfind tree comm join paste fold nl "
    "expand unexpand numfmt factor expr getconf locale printenv lpstat pdfinfo "
    "system_profiler ioreg plutil top".split()
)


@dataclass(frozen=True)
class ReadForm:
    """One way a program that also writes does only read: the words that open it
    (*verbs*), at most *operands* operands after them, and only the options listed
    (*flags*, and *values* taking a value as ``--opt V`` or ``--opt=V``). With
    *any_args*, any operands and options follow the verbs except those in *refused*
    (``ruff check`` but not ``ruff check --fix``)."""

    verbs: tuple[str, ...]
    operands: int = 0
    flags: frozenset[str] = frozenset()
    values: frozenset[str] = frozenset()
    any_args: bool = False
    refused: frozenset[str] = frozenset()

    def matches(self, args: Sequence[str]) -> bool:
        """Do *args* (the words after the program) use this form and nothing else?

        >>> ReadForm(('config', 'get'), operands=1).matches(['config', 'get', 'a.b'])
        True
        >>> ReadForm(('config', 'get'), operands=1).matches(['config', 'get', 'a', 'b'])
        False
        >>> f = ReadForm(('check',), any_args=True, refused=frozenset({'--fix', '-o'}))
        >>> f.matches(['check', '-q', 'src']), f.matches(['check', '--fix=true']), f.matches(['check', '-oout'])
        (True, False, False)
        """
        if tuple(args[: len(self.verbs)]) != self.verbs:
            return False
        rest = list(args[len(self.verbs) :])
        if self.any_args:
            return not any(_names_refused(word, self.refused) for word in rest)
        operands, i = 0, 0
        while i < len(rest):
            word = rest[i]
            if word.startswith("-"):
                if word.split("=", 1)[0] in self.values:
                    if "=" not in word and i + 1 >= len(rest):
                        return False
                    i += 1 if "=" in word else 2
                    continue
                if word not in self.flags:
                    return False
            else:
                operands += 1
            i += 1
        return operands <= self.operands


def _names_refused(word: str, refused: frozenset[str]) -> bool:
    """Is *word* one of the *refused* options, as ``--opt`` or ``--opt=V``, or a group of
    short options holding one (``-rd``, ``-ofile``: any letter of the group counts)?

    >>> _names_refused('-rd', frozenset({'-d'})), _names_refused('-l', frozenset({'-d'}))
    (True, False)
    """
    if not word.startswith("-"):
        return False
    if word.split("=", 1)[0] in refused:
        return True
    letters = set(word[1:]) if not word.startswith("--") else set()
    return any(len(short) == 2 and short[1] in letters for short in refused)


_HELP = frozenset({"-h", "--help"})


def _verbs(*verbs: str) -> tuple[ReadForm, ...]:
    """Each verb as a form with any arguments after it, and the program's help."""
    return (
        *(ReadForm(tuple(verb.split()), any_args=True) for verb in verbs),
        ReadForm(("--help",)),
        ReadForm(("-h",)),
    )


#: Programs that also write, in the forms in which they only read, checked word by word.
#: ``crowsnest config get KEY`` prints one value of crowsnest's config (crowsnest#526).
#: The fleet's own CLIs read in their listing and reporting verbs (#289).
READ_FORMS: dict[str, tuple[ReadForm, ...]] = {
    "crowsnest": (
        ReadForm(
            ("config", "get"),
            operands=1,
            flags=_HELP | {"--quiet", "--json"},
            values=frozenset({"--config"}),
        ),
        ReadForm(("--help",)),
        ReadForm(("-h",)),
        ReadForm(("--brief",), any_args=True),  # the roster from the registry alone
        ReadForm(("ledger",), any_args=True, refused=frozenset({"-p", "--push"})),
        ReadForm(("usage",), any_args=True, refused=frozenset({"--probe"})),
        ReadForm(("standing", "ls"), any_args=True),
        *_verbs("roster", "pace", "show", "link", "turns", "brief", "recap", "live")[
            :-2
        ],
        *_verbs("lineage", "relations", "digest", "groups", "synopsis")[:-2],
        *_verbs("questions", "overlap", "recent", "reaped", "attention")[:-2],
    ),
    "annals": _verbs("ls", "show", "groups", "aggregate", "references", "highlights"),
    "whenthen": _verbs("ls", "show", "runs", "log", "status", "intents"),
    "astern": _verbs(
        "status", "candidates", "sessions", "show", "lenses", "items", "item-stats"
    )
    + _verbs("recall", "why", "grep", "entire-status"),
    "ir": _verbs("ls", "search", "coverage", "info", "find", "misses"),
    "xa": _verbs("list", "info", "history"),
    "ol": _verbs("owed", "blocked", "ls", "show", "status", "in-flight", "unblocks")
    + _verbs("review", "engage", "method", "pile", "pile-show", "runbook-candidates")
    + _verbs("last-check", "check-brief", "runbook-plans", "runbook-floor", "published")
    + _verbs(
        "refresh-status", "job-status", "receiver-job-status", "loops", "who-made"
    ),
    "log": _verbs("show", "stream", "stats"),  # macOS unified log; `log erase` writes
    "launchctl": _verbs("list", "print", "print-disabled", "blame", "version"),
    "crontab": (ReadForm(("-l",)),),
    "ssh-add": (ReadForm(("-l",)), ReadForm(("-L",))),
    "scutil": _verbs("--dns", "--proxy", "--nwi", "--get", "-r"),
    "defaults": _verbs("read", "read-type", "domains", "find"),
    "systemctl": _verbs("status", "show", "cat", "list-units", "list-timers")
    + _verbs("list-unit-files", "is-active", "is-enabled", "is-failed"),
    "journalctl": (
        ReadForm(
            (),
            any_args=True,
            refused=frozenset(
                {"--rotate", "--vacuum-size", "--vacuum-time", "--vacuum-files"}
                | {"--flush", "--sync", "--relinquish-var", "--setup-keys"}
                | {"--update-catalog"}
            ),
        ),
    ),
    "xattr": (ReadForm((), any_args=True, refused=frozenset({"-w", "-d", "-c"})),),
    "docker": _verbs("version", "info", "ps", "images", "inspect", "logs")
    + (ReadForm(("--version",)),),
    "agent-trash": _verbs("list", "where"),
    "projreg": _verbs("search", "ls", "show"),
    "claude": (ReadForm(("--version",)), ReadForm(("-v",)), ReadForm(("--help",))),
    "ruff": (
        ReadForm(
            ("check",),
            any_args=True,
            refused=frozenset(
                {"--fix", "--unsafe-fixes", "--fix-only", "--add-noqa", "--watch", "-w"}
                | {"--output-file", "-o", "--cache-dir"}
            ),
        ),
        ReadForm(("format", "--check"), any_args=True, refused=frozenset({"--watch"})),
        ReadForm(("format", "--diff"), any_args=True, refused=frozenset({"--watch"})),
        ReadForm(("--version",)),
        ReadForm(("version",)),
    ),
}


def reads_by_allowlist(name: str, args: Sequence[str]) -> bool:
    """Is *name* with *args* a read this allowlist knows: a program read by name, or one
    used in a form of :data:`READ_FORMS`?"""
    if name in READ_PROGRAMS or name in SYSTEM_READS:
        return True
    return any(form.matches(args) for form in READ_FORMS.get(name, ()))
