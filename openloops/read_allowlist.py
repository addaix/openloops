"""The programs known to only read, and the forms in which they do: the one allowlist both
the predicate guard (:func:`openloops.predicate_safety.write_effect`, in its
``unknown_program="allowlist"`` mode) and the run plans' floor
(:func:`openloops.command_risk.risk_floor`) consult (#289).

A program is read in one of two ways here:

- by name (:data:`READ_PROGRAMS`, :data:`SYSTEM_READS`): any use of it only reads, once
  the guard has found no write in its arguments (a redirect, an output option);
- by form (:data:`READ_FORMS`): it reads only in the forms listed (``whenthen ls``,
  ``ruff check`` without ``--fix``), because the same program also writes.

Pure: no I/O.

>>> reads_by_allowlist('seq', ['1', '3']), reads_by_allowlist('whenthen', ['ls'])
(True, True)
>>> reads_by_allowlist('whenthen', ['add', 'x']), reads_by_allowlist('ruff', ['check', '--fix'])
(False, False)
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

__all__ = [
    "READ_FORMS",
    "PROJECT_CHECKS",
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
    "seq ps readlink uptime pgrep lsof dig du df host nslookup id groups whoami uname "
    "sw_vers vm_stat iostat netstat column xxd od hexdump strings nm otool mdls mdfind "
    "comm join paste fold nl expand unexpand numfmt factor expr getconf locale "
    "printenv lpstat pdfinfo system_profiler ioreg top pg_isready".split()
)
#: Tools that run the project's own tests and checks, accepted as the project's own code
#: is (``python x.py``): judged by name even when run from ``.venv/bin/``.
PROJECT_CHECKS = frozenset({"pytest", "mypy", "pyright"})


@dataclass(frozen=True)
class ReadForm:
    """One way a program that also writes does only read: the words that open it
    (*verbs*), at most *operands* operands after them, and only the options listed
    (*flags*, and *values* taking a value as ``--opt V`` or ``--opt=V``). With
    *any_args*, any operands and options follow the verbs except those in *refused*
    (``ruff check`` but not ``ruff check --fix``), and one of *requires* if it is set.
    A ``*`` among the verbs stands for any one word that is no option (``service * status``).
    With *operand_pattern*, every operand and option value must match it whole: a
    program that reads a path given as ``local:/x`` (and sources it) only reads when its
    values are plain names."""

    verbs: tuple[str, ...]
    operands: int = 0
    flags: frozenset[str] = frozenset()
    values: frozenset[str] = frozenset()
    any_args: bool = False
    refused: frozenset[str] = frozenset()
    requires: frozenset[str] = frozenset()
    single_dash_long: bool = False
    operand_pattern: str | None = None

    def matches(self, args: Sequence[str]) -> bool:
        """Do *args* (the words after the program) use this form and nothing else?

        >>> ReadForm(('config', 'get'), operands=1).matches(['config', 'get', 'a.b'])
        True
        >>> ReadForm(('config', 'get'), operands=1).matches(['config', 'get', 'a', 'b'])
        False
        >>> f = ReadForm(('check',), any_args=True, refused=frozenset({'--fix', '-o'}))
        >>> f.matches(['check', '-q', 'src']), f.matches(['check', '--fix=true']), f.matches(['check', '-oout'])
        (True, False, False)
        >>> ReadForm(('*', 'status')).matches(['nginx', 'status'])
        True
        """
        head = tuple(args[: len(self.verbs)])
        if len(head) != len(self.verbs) or not all(
            word == verb or (verb == "*" and not word.startswith("-"))
            for word, verb in zip(head, self.verbs)
        ):
            return False
        rest = list(args[len(self.verbs) :])
        if self.any_args:
            if self.requires and not any(
                w.split("=")[0] in self.requires for w in rest
            ):
                return False
            if self.single_dash_long:  # `-show_format` is one option, not a group
                return not any(w.split("=")[0] in self.refused for w in rest)
            return not any(_names_refused(word, self.refused) for word in rest)

        def plain(value: str) -> bool:
            return self.operand_pattern is None or bool(
                re.fullmatch(self.operand_pattern, value)
            )

        operands, i = 0, 0
        while i < len(rest):
            word = rest[i]
            if word.startswith("-"):
                if word.split("=", 1)[0] in self.values:
                    if "=" not in word and i + 1 >= len(rest):
                        return False
                    value = word.split("=", 1)[1] if "=" in word else rest[i + 1]
                    if not plain(value):
                        return False
                    i += 1 if "=" in word else 2
                    continue
                if word not in self.flags:
                    return False
            elif "=" in word:
                return False  # `sysctl -n name=value` sets it
            elif not plain(word):
                return False
            else:
                operands += 1
            i += 1
        return operands <= self.operands


def _names_refused(word: str, refused: frozenset[str]) -> bool:
    """Is *word* one of the *refused* options, as ``--opt`` or ``--opt=V``, an
    abbreviation of one (``--pu`` for ``--push``: argparse and getopt_long take them), or
    a group of short options holding one (``-rd``, ``-ofile``: any letter counts)?

    >>> _names_refused('-rd', frozenset({'-d'})), _names_refused('-l', frozenset({'-d'}))
    (True, False)
    >>> _names_refused('--vacuum-s=1G', frozenset({'--vacuum-size'}))
    True
    """
    if not word.startswith("-"):
        return False
    name = word.split("=", 1)[0]
    if name in refused:
        return True
    if name.startswith("--") and len(name) > 2:
        if any(long.startswith(name) for long in refused if long.startswith("--")):
            return True
    letters = set(word[1:]) if not word.startswith("--") else set()
    return any(len(short) == 2 and short[1] in letters for short in refused)


_HELP = frozenset({"-h", "--help"})
#: A machine or a variable name, as `priv secrets` takes them: no path, no `local:`.
_BARE_NAME = r"[A-Za-z_][A-Za-z0-9_-]{0,63}"
#: ... and as `priv secrets check` takes them: its source `prompt` waits at the terminal
#: for a pasted value (#443), so a check with it is no read a program can make alone.
_BARE_NAME_NOT_PROMPT = rf"(?!prompt\Z){_BARE_NAME}"
#: How many machines (after `--on`'s first) and names a `priv secrets` read may list.
_PRIV_MACHINES, _PRIV_NAMES = 8, 32
_RUFF_WRITES = frozenset(
    {"--fix", "--unsafe-fixes", "--fix-only", "--add-noqa", "--watch", "-w"}
    | {"--output-file", "-o", "--cache-dir", "--config"}
)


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
        # Traced in crowsnest's source (#298 review). `overlap` fetches, `pace` can
        # message sessions, `digest`/`live`/`relations` take an output file: not here.
        ReadForm(  # the roster from the registry alone
            ("--brief",),
            flags=frozenset({"-a", "--all-homes", "-j", "--json", "--links"}),
        ),
        ReadForm(("ledger",), any_args=True, refused=frozenset({"-p", "--push"})),
        ReadForm(("usage",), any_args=True, refused=frozenset({"--probe"})),
        ReadForm(("standing", "ls"), any_args=True),
        *_verbs("show", "turns", "recap")[:-2],
    ),
    # annals: `ls`/`show` may apply a pending store swap (renames files), so no form.
    "whenthen": _verbs("ls", "show", "runs", "log", "status", "intents"),
    # astern: `grep` syncs (rsync --delete) and `recall` builds an index: not here.
    "astern": _verbs(
        "status", "candidates", "sessions", "show", "lenses", "items", "item-stats"
    )
    + _verbs("why", "entire-status"),
    # ir: `search` builds corpora and `find` appends to a query log: not here.
    "ir": _verbs("ls", "coverage", "info", "misses"),
    # xa reaches hosts (rsync, ssh) when its cache is stale: no form.
    # `ol owed` runs issue predicates, and `--owners` widens who is trusted: not here.
    "ol": _verbs("blocked", "ls", "show", "status", "in-flight", "unblocks")
    + _verbs("review", "engage", "method", "pile-show", "runbook-candidates")
    + _verbs("last-check", "check-brief", "runbook-plans", "runbook-floor", "published")
    + _verbs(
        "refresh-status", "job-status", "receiver-job-status", "loops", "who-made"
    ),
    "log": _verbs("show", "stream", "stats"),  # macOS unified log; `log erase` writes
    "launchctl": _verbs("list", "print", "print-disabled", "blame", "version"),
    "crontab": (ReadForm(("-l",)),),
    "ssh-add": (ReadForm(("-l",)), ReadForm(("-L",))),
    "scutil": tuple(
        ReadForm((verb,), any_args=True, refused=frozenset({"--set", "--renew"}))
        for verb in ("--dns", "--proxy", "--nwi", "--get", "-r")
    ),
    "defaults": _verbs("read", "read-type", "domains", "find"),
    "systemctl": _verbs("status", "show", "cat", "list-units", "list-timers")
    + _verbs("list-unit-files", "is-active", "is-enabled", "is-failed")
    + tuple(  # the user's own units: `systemctl --user is-active x`
        ReadForm(("--user", verb), any_args=True)
        for verb in ("status", "show", "cat", "list-units", "list-timers")
        + ("list-unit-files", "is-active", "is-enabled", "is-failed")
    ),
    "ffmpeg": (ReadForm(("-version",)), ReadForm(("-hide_banner", "-version"))),
    "ffprobe": (ReadForm(("-version",)),),
    "yt-dlp": (ReadForm(("--version",)),),
    "tailscale": (
        # `--web --listen` serves the status page to the network
        ReadForm(("status",), any_args=True, refused=frozenset({"--web", "--listen"})),
        ReadForm(("version",)),
        ReadForm(("ip",), any_args=True),
    ),
    # socket statistics; `-K` / `--kill` closes the sockets it lists, `-D` dumps into a file
    "ss": (
        ReadForm(
            (), any_args=True, refused=frozenset({"-K", "--kill", "-D", "--diag"})
        ),
    ),
    "journalctl": (
        ReadForm(
            (),
            any_args=True,
            refused=frozenset(
                {"--rotate", "--vacuum-size", "--vacuum-time", "--vacuum-files"}
                | {"--flush", "--sync", "--relinquish-var", "--setup-keys"}
                | {"--update-catalog", "--cursor-file"}
            ),
        ),
    ),
    "xattr": (ReadForm((), any_args=True, refused=frozenset({"-w", "-d", "-c"})),),
    "docker": _verbs("version", "info", "ps", "images", "inspect", "logs")
    + _verbs(
        "compose ps", "compose ls", "compose images", "compose logs", "compose top"
    )
    + (ReadForm(("--version",)),),
    "docker-compose": _verbs("ps", "ls", "images", "logs", "top", "version"),
    "service": (ReadForm(("*", "status")), ReadForm(("--status-all",))),
    # a certificate's text; -out writes it, -req/-signkey/-CA sign a new one
    "openssl": (
        ReadForm(
            ("x509",),
            any_args=True,
            refused=frozenset({"-out", "-req", "-signkey", "-CA", "-CAkey", "-key"}),
            single_dash_long=True,
        ),
        ReadForm(("version",), any_args=True),
    ),
    "agent-trash": _verbs("list", "where"),
    # read verbs the open manual tasks' Verify lines use (#289's flip)
    "correspond": _verbs("channels", "requirements", "capabilities"),
    # each channel's setup check, one notice's copies, which channels a notice would get;
    # `channels` may start Reminders/Calendar and raise a macOS prompt once. `poll` and
    # `hook` write (ledger state, a send): never reads.
    "notices": _verbs("channels", "status", "route"),
    "keeptabs": _verbs("pending"),
    # `secrets names` lists names and lengths, never a value (#402); `secrets check` says
    # where a name is visible; `push` writes. Both source the env files they read, so a
    # location they are given (`--file`, `--on local:/x`) would run that file: only
    # registered machines and variable names, as bare words, and the flags listed.
    "priv": (
        ReadForm(
            ("secrets", "names"),
            operands=_PRIV_MACHINES,
            flags=_HELP,
            values=frozenset({"--on", "-o"}),
            operand_pattern=_BARE_NAME,
        ),
        ReadForm(
            ("secrets", "check"),
            operands=_PRIV_MACHINES + _PRIV_NAMES,
            flags=_HELP | {"--no-compare", "-n"},
            values=frozenset({"--on", "-o", "--source", "-s"}),
            operand_pattern=_BARE_NAME_NOT_PROMPT,
        ),
        ReadForm(("--help",)),
        ReadForm(("-h",)),
    ),
    "hatchway": _verbs("check"),
    "projreg": (
        ReadForm(("search",), any_args=True, refused=frozenset({"--sem"})),
        *_verbs("show"),
    ),
    "sysctl": (  # an operand `name=value` sets it: only flags and names, no operand
        ReadForm(("-a",)),
        ReadForm(("-n",), operands=4),
    ),
    "hostname": (ReadForm((), flags=frozenset({"-s", "-f", "-d", "-i", "-I"})),),
    "pmset": (ReadForm(("-g",), any_args=True),),
    "plutil": (ReadForm(("-lint",), any_args=True), ReadForm(("-p",), any_args=True)),
    "tree": (ReadForm((), any_args=True, refused=frozenset({"-o", "--fromfile"})),),
    "ffprobe": (
        ReadForm(
            (),
            any_args=True,
            refused=frozenset({"-report", "-o"}),
            single_dash_long=True,
        ),
    ),
    "claude": (ReadForm(("--version",)), ReadForm(("-v",)), ReadForm(("--help",))),
    "ruff": (
        # A project's `fix = true` makes a plain `ruff check` rewrite: only with
        # `--no-fix` or `--diff`, and never `--config` (#298 review).
        ReadForm(
            ("check",),
            any_args=True,
            requires=frozenset({"--no-fix", "--diff"}),
            refused=_RUFF_WRITES,
        ),
        ReadForm(("format", "--check"), any_args=True, refused=_RUFF_WRITES),
        ReadForm(("format", "--diff"), any_args=True, refused=_RUFF_WRITES),
        ReadForm(("--version",)),
        ReadForm(("version",)),
    ),
}


def reads_by_allowlist(name: str, args: Sequence[str]) -> bool:
    """Is *name* with *args* a read this allowlist knows: a program read by name, or one
    used in a form of :data:`READ_FORMS`?"""
    if name in READ_PROGRAMS or name in SYSTEM_READS or name in PROJECT_CHECKS:
        return True
    return any(form.matches(args) for form in READ_FORMS.get(name, ()))
