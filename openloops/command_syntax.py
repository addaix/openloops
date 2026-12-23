"""Does each command of a run plan use only flags its program knows? (ADR-018)

A plan is checked before it is saved, so a step that would die on its first word
(``unrecognized arguments: --trust``) is caught by the planner, not by the owner at run
time. The check is cheap and read-only: for every simple command that passes long flags,
it asks the program for its help text (``<program> [<subcommand>...] --help``, no stdin,
pagers off, a short timeout) and reports the long flags the help never mentions.

It is a warning, not a proof. Help text that cannot be had (a program that does not
answer ``--help``, BSD tools) is reported as such, and a program whose help omits some
flags gives false alarms; the planner reads each one. What it cannot see at all is a
requirement that depends on run-time state ("revive requires --cwd" when there is
nothing to resume): the runbook skill covers that by asking for every argument the
fallback path needs.

One seam: ``help_of=``, ``(argv) -> str`` (empty when no help could be had), default
:func:`help_text`.
"""

from __future__ import annotations

import os
import posixpath
import re
import subprocess
from collections.abc import Callable, Iterator, Sequence
from typing import Any

from openloops.predicate_safety import simple_commands

__all__ = [
    "LAUNCHERS",
    "LEAD_OPTIONS",
    "SKIP_PROGRAMS",
    "command_help",
    "help_text",
    "long_flags",
    "subcommand_path",
    "unknown_flags",
]

#: Shell builtins and small tools whose flags are not worth a ``--help`` round trip
#: (and whose BSD versions answer ``--help`` with an error).
SKIP_PROGRAMS = frozenset(
    "cd test [ [[ echo printf read export unset true false exit return set shift source . "
    "eval exec command type wait sleep ls cp mv mkdir rmdir touch cat head tail wc grep sort "
    "uniq tr cut sed awk tee xargs find date env basename dirname seq ln chmod stat".split()
)
DFLT_HELP_TIMEOUT = 20.0
_WORD = re.compile(r"^[a-z][a-z0-9_-]*$")
_OVERSTRIKE = re.compile(r".\x08")  # man pages' bold and underline
#: Options a program takes before its subcommand, each with how many values follow it.
LEAD_OPTIONS: dict[str, dict[str, int]] = {
    "git": {"-C": 1, "-c": 1, "--no-pager": 0, "-P": 0},
    "gh": {"-R": 1, "--repo": 1},
}
#: Programs that run the command after them (``nohup x --flag``): the flags are the wrapped
#: command's, so it is checked instead. Each maps to its own options that take a value.
WRAPPERS: dict[str, frozenset[str]] = {
    "nohup": frozenset(),
    "time": frozenset(),
    "exec": frozenset(),
    "command": frozenset(),
    "nice": frozenset({"-n"}),
    "caffeinate": frozenset({"-w", "-t"}),
    "env": frozenset({"-u", "-C", "-S"}),
}


def unwrapped(words: Sequence[str]) -> list[str]:
    """*words* without the wrappers in front (their options and ``VAR=value`` words too).

    >>> unwrapped(['nohup', '.venv/bin/python', '-m', 'tube', 'serve', '--origin', 'x'])
    ['.venv/bin/python', '-m', 'tube', 'serve', '--origin', 'x']
    >>> unwrapped(['env', 'A=1', 'nice', '-n', '5', 'prog', '--flag'])
    ['prog', '--flag']
    >>> unwrapped(['git', 'pull'])
    ['git', 'pull']
    """
    words = list(words)
    while words and os.path.basename(words[0]) in WRAPPERS:
        takes_value, rest = WRAPPERS[os.path.basename(words[0])], words[1:]
        while rest and (rest[0].startswith("-") or "=" in rest[0]):
            option = rest.pop(0)
            if option in takes_value and rest:
                rest.pop(0)
        words = rest
    return words


#: Programs that run a script or module named next, whose own subcommands follow it.
LAUNCHERS = frozenset({"python", "python3", "node", "bun", "deno"})
_PYTHON = re.compile(r"^python[0-9.]*$")


def _is_launcher(program: str) -> bool:
    name = os.path.basename(program).lower().removesuffix(".exe")
    return name in LAUNCHERS or bool(_PYTHON.match(name))


_PAGERLESS = {"PAGER": "cat", "MANPAGER": "cat", "GIT_PAGER": "cat", "GH_PAGER": "cat"}

HelpOf = Callable[..., str]  # (argv, cwd) -> help text, "" when none


def long_flags(words: Sequence[str]) -> list[str]:
    """The ``--long`` options in *words* (values after ``=`` dropped), in order, once each.

    >>> long_flags(['crowsnest', 'revive', 'x', '--trust', '--cwd=/a', '--', '--not'])
    ['--trust', '--cwd']
    """
    out: list[str] = []
    for word in words[1:]:
        if word == "--":
            break
        if word.startswith("--") and len(word) > 2:
            flag = word.split("=", 1)[0]
            if flag not in out:
                out.append(flag)
    return out


def subcommand_path(words: Sequence[str], *, depth: int = 2) -> list[str]:
    """The program and up to *depth* subcommand-looking words after it.

    >>> subcommand_path(['crowsnest', 'revive', 'yoga', '--trust'])
    ['crowsnest', 'revive', 'yoga']
    >>> subcommand_path(['gh', 'issue', 'comment', '46', '-R', 'o/r'])
    ['gh', 'issue', 'comment']
    >>> subcommand_path(['git', '-C', 'x', 'pull', '-q', '--ff-only'])
    ['git', 'pull']
    >>> subcommand_path(['python', '-m', 'desk', 'pin-passkeys', '--name', 'jobs'])
    ['python', '-m', 'desk', 'pin-passkeys']
    >>> subcommand_path(['python', 'deploy.py', 'cmd-deploy', '--app', 'x'])
    ['python', 'deploy.py', 'cmd-deploy']
    """
    program = os.path.basename(words[0])
    path, rest = [words[0]], list(words[1:])
    lead = LEAD_OPTIONS.get(program, {})
    while rest and rest[0] in lead:  # git -C dir pull: the subcommand is after -C dir
        rest = rest[1 + lead[rest[0]] :]
    if _is_launcher(program) and rest:  # python -m mod sub / python script.py sub
        take = 2 if rest[0] == "-m" and len(rest) > 1 else 1
        if rest[0].startswith("-") and rest[0] != "-m":
            return path
        path, rest = path + rest[:take], rest[take:]
    for word in rest[:depth]:
        if not _WORD.match(word):
            break
        path.append(word)
    return path


#: Options a program accepts everywhere but lists only in its top-level help.
GLOBAL_FLAGS: dict[str, frozenset[str]] = {
    "aws": frozenset(
        "--profile --region --output --query --debug --endpoint-url --no-cli-pager "
        "--no-verify-ssl --no-paginate --color --no-sign-request --cli-read-timeout "
        "--cli-connect-timeout".split()
    ),
}
#: Programs whose plain ``--help`` lists only some options.
HELP_ARGS: dict[str, tuple[str, ...]] = {"curl": ("--help", "all")}
#: What a script must mention for ``--help`` to be safe to ask: a script that ignores
#: the flag would simply run.
_CLI_MARKERS = ("argparse", "click", "typer", "argh", "fire", "--help")


def _answers_help(argv: Sequence[str], cwd: str | None) -> bool:
    """Whether asking *argv* for help cannot run it: a launcher (``python x.py``) only
    when the script reads its arguments with a CLI library; ``python -m mod`` never."""
    if not _is_launcher(argv[0]):
        return True
    if len(argv) < 2 or argv[1] == "-m":
        return False
    script = os.path.join(os.path.expanduser(cwd or "."), os.path.expanduser(argv[1]))
    try:
        with open(script, encoding="utf-8", errors="replace") as handle:
            head = handle.read(200_000)
    except OSError:
        return False
    return any(marker in head for marker in _CLI_MARKERS)


def help_text(
    argv: Sequence[str],
    cwd: str | None = None,
    *,
    timeout: float = DFLT_HELP_TIMEOUT,
) -> str:
    """``argv --help``'s output (run in *cwd*), or ``""`` when the program gives none
    (missing, an error without a usage line, a timeout, no option named) or when asking
    could run it (:func:`_answers_help`)."""
    if not argv or not _answers_help(argv, cwd):
        return ""
    where = os.path.expanduser(cwd) if cwd else None
    if where and not os.path.isdir(where):
        return ""
    flag = HELP_ARGS.get(os.path.basename(argv[0]), ("--help",))
    try:
        done = subprocess.run(
            [*argv, *flag],
            cwd=where,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            env={**os.environ, **_PAGERLESS},
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    text = _OVERSTRIKE.sub("", (done.stdout or "") + (done.stderr or ""))
    answered = done.returncode == 0 or "usage:" in text.lower()
    return text if answered and "--" in text else ""


def _placed_commands(
    command: str, *, cwd: str | None, skip: frozenset[str]
) -> Iterator[tuple[list[str], str | None]]:
    """Each simple command worth asking for help, with the folder it would be in: *cwd*,
    then each ``cd DIR`` met along the way (``None``: a computed path)."""
    here = cwd
    for words in map(unwrapped, simple_commands(command)):
        if words and words[0] == "cd":
            target = words[1] if len(words) > 1 else "~"
            here = (
                None
                if "$" in target
                # the commands are bash: join the POSIX way on every platform
                else posixpath.join(
                    os.path.expanduser(here or "~"), os.path.expanduser(target)
                )
            )
            continue
        if not words or os.path.basename(words[0]) in skip:
            continue
        yield words, here


def command_help(
    command: str,
    *,
    cwd: str | None = None,
    help_of: HelpOf = help_text,
    skip: frozenset[str] = SKIP_PROGRAMS,
) -> dict[str, str]:
    """What each program in *command* says of itself: ``{"<program subcommand>": help}``,
    the ones with no help to be had left out.

    >>> helps = {('ol', 'done'): 'usage: ol done REF'}
    >>> command_help('cd ~ && ol done x && ls', help_of=lambda a, c: helps.get(tuple(a), ''))
    {'ol done': 'usage: ol done REF'}
    """
    out: dict[str, str] = {}
    for words, here in _placed_commands(command, cwd=cwd, skip=skip):
        answered, text = _deepest_help(subcommand_path(words), here, help_of)
        if text:
            out[" ".join(answered)] = text
    return out


def unknown_flags(
    command: str,
    *,
    cwd: str | None = None,
    help_of: HelpOf = help_text,
    skip: frozenset[str] = SKIP_PROGRAMS,
) -> list[dict[str, Any]]:
    """Per simple command with long flags: the flags its help text never mentions.

    Help is asked in the folder the command would be in: *cwd*, then each ``cd DIR``
    met along the way (a ``cd`` to a computed path leaves the folder unknown).

    Each finding is ``{"command": "<program subcommand>", "unknown": [...]}``, or
    ``{"command": ..., "unknown": [], "no_help": True}`` when no help could be had.

    >>> helps = {('crowsnest', 'revive', 'yoga'): 'usage: revive [--cwd CWD] [--home HOME]'}
    >>> unknown_flags('crowsnest revive yoga --trust', help_of=lambda a, c: helps.get(tuple(a), ''))
    [{'command': 'crowsnest revive yoga', 'unknown': ['--trust']}]
    >>> unknown_flags('crowsnest revive yoga --cwd x', help_of=lambda a, c: helps.get(tuple(a), ''))
    []
    >>> unknown_flags('cd ~/x && ls --color', help_of=lambda a, c: '')
    []
    >>> unknown_flags('nohup crowsnest revive yoga --cwd x &', help_of=lambda a, c: helps.get(tuple(a), ''))
    []
    """
    findings: list[dict[str, Any]] = []
    for words, here in _placed_commands(command, cwd=cwd, skip=skip):
        flags = long_flags(words)
        if not flags:
            continue
        path = subcommand_path(words)
        text = _help_for(path, here, help_of)
        label = " ".join(path)
        if not text:
            findings.append({"command": label, "unknown": [], "no_help": True})
            continue
        known = GLOBAL_FLAGS.get(os.path.basename(path[0]), frozenset())
        missing = [
            f
            for f in flags
            if f not in known and not re.search(re.escape(f) + r"(?![\w-])", text)
        ]
        if missing:
            # A global option written before the subcommand (``pnpm --filter x run build``)
            # is often missing from the short top-level help and listed in the
            # subcommand's: look there too, without knowing which words are values.
            for alt in _without_lead_options(words):
                alt_text = _help_for(subcommand_path(alt), here, help_of)
                missing = [
                    f
                    for f in missing
                    if not re.search(re.escape(f) + r"(?![\w-])", alt_text)
                ]
        if missing:
            findings.append({"command": label, "unknown": missing})
    return findings


def _deepest_help(
    path: Sequence[str], cwd: str | None, help_of: HelpOf
) -> tuple[list[str], str]:
    """The deepest prefix of *path* that answers, and its help (a positional value read as
    a subcommand gives nothing or an error, so fall back to the shorter ones)."""
    floor = 1
    if len(path) > 1 and _is_launcher(path[0]):
        floor = 3 if path[1] == "-m" else 2
    for n in range(len(path), floor - 1, -1):
        if text := help_of(list(path[:n]), cwd):
            return list(path[:n]), text
    return [], ""


def _help_for(path: Sequence[str], cwd: str | None, help_of: HelpOf) -> str:
    """The help text :func:`_deepest_help` finds."""
    return _deepest_help(path, cwd, help_of)[1]


def _without_lead_options(words: Sequence[str], *, limit: int = 3) -> list[list[str]]:
    """*words* with the options written right after the program removed, as each way of
    reading them: a flag alone, or an option followed by its value (``--filter x``).

    >>> _without_lead_options(['pnpm', '--filter', 'x', 'run', 'build'])
    [['pnpm', 'x', 'run', 'build'], ['pnpm', 'run', 'build']]
    >>> _without_lead_options(['pnpm', 'run', '--x'])
    []
    """
    out: list[list[str]] = []

    def walk(rest: list[str], dropped: int) -> None:
        if not rest or not rest[0].startswith("-") or dropped >= limit:
            if dropped and rest:
                out.append([words[0], *rest])
            return
        walk(rest[1:], dropped + 1)
        if "=" not in rest[0] and len(rest) > 1 and not rest[1].startswith("-"):
            walk(rest[2:], dropped + 1)

    walk(list(words[1:]), 0)
    seen: list[list[str]] = []
    for alt in out:
        if alt not in seen:
            seen.append(alt)
    return seen
