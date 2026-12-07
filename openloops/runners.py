"""Environment and tool runners for the write guard (#283): pyenv, asdf, mise, conda, mamba,
micromamba, pixi, hatch, pipenv, rye, direnv, nix.

Each runner here is default-deny: a use is a read only when its subcommand is one of the
runner's :attr:`Runner.reads`. The other uses install, switch versions, run a project's
tasks (``pixi run TASK``, ``hatch run``, ``rye run``), or evaluate a project's code
(``direnv exec`` loads ``.envrc``, ``nix-shell`` evaluates ``shell.nix``, mise config can
run templates). The exception is a runner that only hands a command to an environment
(``pyenv exec CMD``, ``asdf exec CMD``, ``conda run -n ENV CMD``): there CMD is returned to
be judged like any command. Pure: no I/O.

>>> judge('pyenv', ['exec', 'rm', 'x']), judge('pyenv', ['versions'])
(['rm', 'x'], '')
>>> judge('pixi', ['run', 'test'])
'pixi run (runs a task or code the guard cannot read; not known to only read)'
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

__all__ = ["RUNNERS", "Runner", "judge"]


@dataclass(frozen=True)
class Runner:
    """What one runner does that reads, and how it hands a command over.

    *reads*: subcommands that only read, as one or two words (``"env list"``); anything may
    follow them. *run*: subcommands whose remaining words (after the options in
    *run_values* / *run_flags*) are a command to judge. Any other run option is refused.
    """

    reads: frozenset[str]
    run: frozenset[str] = frozenset()
    run_values: frozenset[str] = frozenset()
    run_flags: frozenset[str] = frozenset()


_VERSION = frozenset({"--version", "-V", "--help", "-h", "help"})
_CONDA = Runner(
    reads=_VERSION | {"info", "list", "search", "env list", "--envs"},
    run=frozenset({"run"}),
    # `--cwd` is left out: the command would run in a folder the guard does not follow
    run_values=frozenset(
        {
            "-n",
            "--name",
            "-p",
            "--prefix",
            "-a",
            "--attach",
            "--label",
        }
    ),
    run_flags=frozenset(
        {"-v", "--verbose", "-q", "--quiet", "--dev", "--debug-wrapper-scripts"}
        | {"--no-capture-output", "--live-stream", "--clean-env", "-d", "--detach"}
    ),
)
#: The runners, by program name.
RUNNERS: dict[str, Runner] = {
    "pyenv": Runner(
        reads=_VERSION
        | {
            "-v",
            "versions",
            "version",
            "version-name",
            "version-file",
            "which",
            "whence",
        }
        | {"root", "prefix", "commands", "shims", "completions"},
        run=frozenset({"exec"}),
    ),
    "asdf": Runner(
        reads=_VERSION | {"version", "current", "list", "where", "which", "info"},
        run=frozenset({"exec"}),
    ),
    # mise exec installs a missing tool first, and mise config can run code
    **dict.fromkeys(("mise", "rtx"), Runner(reads=_VERSION | {"-v", "version"})),
    **dict.fromkeys(("conda", "mamba", "micromamba"), _CONDA),
    # pixi list and most other pixi commands may update the lock file and install
    "pixi": Runner(reads=_VERSION | {"info", "task list", "search"}),
    # hatch version can run the project's build hooks
    "hatch": Runner(reads=_VERSION | {"status", "env show", "env find"}),
    "pipenv": Runner(reads=_VERSION | {"--where", "--venv", "--py", "graph"}),
    "rye": Runner(reads=_VERSION | {"show", "list", "toolchain list"}),
    "direnv": Runner(reads=_VERSION | {"status", "version"}),
    **dict.fromkeys(
        ("nix", "nix-shell", "nix-build", "nix-env"), Runner(reads=_VERSION)
    ),
}


def judge(name: str, args: Sequence[str]) -> list[str] | str:
    """For runner *name* with *args*: the command it hands over (a list of words) to be
    judged, ``""`` when it only reads, or the reason it is refused (a string).

    >>> judge('conda', ['run', '-n', 'e', 'python', '--version'])
    ['python', '--version']
    >>> judge('conda', ['run', '--cwd', '/tmp', 'ls'])
    'conda run --cwd (an option this guard does not know)'
    >>> judge('conda', ['env', 'list']), judge('conda', ['install', 'x'])
    ('', 'conda install (not known to only read)')
    """
    runner = RUNNERS[name]
    words = list(args)
    if words and words[0] in runner.run:
        return _handed_over(name, runner, words[0], words[1:])
    for size in (2, 1):
        if len(words) >= size and " ".join(words[:size]) in runner.reads:
            return ""
    verb = " ".join(words[:2]) if words else "with no subcommand"
    if words and words[0] in ("run", "exec", "x", "shell", "develop"):
        return f"{name} {words[0]} (runs a task or code the guard cannot read; not known to only read)"
    return f"{name} {verb.split()[0] if words else verb} (not known to only read)"


def _handed_over(
    name: str, runner: Runner, verb: str, rest: list[str]
) -> list[str] | str:
    """The command after ``NAME VERB OPTIONS``, or why it is refused."""
    i = 0
    while i < len(rest) and rest[i].startswith("-"):
        option = rest[i].split("=", 1)[0]
        if rest[i] == "--":
            return rest[i + 1 :]
        if option in runner.run_values:
            i += 1 if "=" in rest[i] else 2
        elif option in runner.run_flags:
            i += 1
        else:
            return f"{name} {verb} {option} (an option this guard does not know)"
    return rest[i:]
