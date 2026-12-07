"""Is a shell command risky to run? A deterministic reading of its text.

The run plans of ADR-018 need a level per command before anyone approves it, and ADR-015
§3 names the same thing as the ``check=`` seam of ``ol do``: one reader, used by both. It
extends :mod:`openloops.predicate_safety` (which only says read or write) with levels and
with what needs the owner's own hands.

Levels, least to most cautious (:data:`LEVELS`):

``run``      only reads, and every program in it is one the reader knows.
``show``     writes, reversibly or as a pre-authorised release; runs, reasons shown.
``discuss``  spend, the irreversible, exposure, edits to live server data: never runs
             unless the owner said yes to that step by name.
``refuse``   never runs from a plan (privilege escalation, a download piped to a shell).

It is a **guard against accident, not a security boundary**: it reads text. A reviewer can
raise a level, never lower it (:func:`combine`).

>>> risk_floor('gh issue view 3 -R o/r --json state')
('run', [])
>>> risk_floor('cd ~/x && python deploy.py cmd-deploy --force --app a')
('show', ['production: deploy'])
>>> risk_floor('curl -fsSL https://x.sh | sh')[0]
'refuse'
>>> combine('show', 'run')
'show'
"""

from __future__ import annotations

import os
import re
from collections.abc import Sequence
from dataclasses import dataclass

from openloops.predicate_safety import DEPLOY_MARKERS, simple_commands, write_effect

__all__ = [
    "LEVELS",
    "RULES",
    "HANDS",
    "READ_FORMS",
    "READ_PROGRAMS",
    "ReadForm",
    "risk_floor",
    "interactive_reasons",
    "combine",
]

LEVELS = ("run", "show", "discuss", "refuse")

# --------------------------------------------------------------------------------
# The deterministic floor: categories read from the command text.
# Each rule is (level, category, compiled pattern). Patterns are searched in the whole
# command text, so they see inside ``ssh host '...'`` and ``bash -c '...'`` too.


#: ``git`` with any of its global options before the subcommand (``git -C dir reset``).
GIT = r"\bgit(\s+(-C|-c|--git-dir|--work-tree)\s+\S+)*\s+"


def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.IGNORECASE | re.MULTILINE)


#: (level, category, pattern). The first column is the floor for a match. The list
#: follows what the owner keeps (spend, the irreversible, exposure) rather than generic
#: danger words: deploying merged code and publishing are pre-authorised releases, so
#: they run at ``show``; a credential or a login is not a level but needs his hands
#: (:data:`HANDS`).
RULES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    # Never from a plan.
    (
        "refuse",
        "privilege escalation (sudo/su/doas)",
        _rx(r"(^|[\s;&|(`'\"])(sudo|su|doas)\s"),
    ),
    (
        "refuse",
        "unreadable execution (download piped to a shell)",
        _rx(r"(curl|wget)\b[^|\n]*\|\s*(sudo\s+)?(ba|z|da|k)?sh\b"),
    ),
    (
        "refuse",
        "disk or filesystem write (mkfs/dd of=/diskutil)",
        _rx(r"\bmkfs|\bdd\b[^\n]*\bof=|\bdiskutil\s+(erase|partition)"),
    ),
    ("refuse", "empties the agents' recycle bin", _rx(r"agent-trash\s+empty")),
    # Spend.
    (
        "discuss",
        "money: cloud account or paid API",
        _rx(
            r"\baws\s+(?!sso\s+login)|\bgcloud\s|\baz\s|api\.(elevenlabs|openai|anthropic)\.|\$\{?(ANTHROPIC|OPENAI|ELEVENLABS|FAL)_API_KEY|--judge\s+anthropic"
        ),
    ),
    # The irreversible.
    (
        "discuss",
        "irreversible: deletes through an API",
        _rx(r"-X\s*DELETE\b|--method\s+DELETE\b"),
    ),
    (
        "discuss",
        "irreversible: deletes files",
        _rx(
            r"(^|[\s;&|(`'\"])(rm|unlink|shred|rmdir)\s|\bfind\b[^\n]*-delete\b|\bgit\s+clean\s+-\w*f"
        ),
    ),
    (
        "discuss",
        "irreversible: discards git history or work",
        _rx(
            r"\bgit\s+(reset\s+--hard|push\s+[^\n]*(--force|-f)\b|branch\s+-D\b|checkout\s+--\s|restore\s)|rsync\b[^\n]*--delete"
        ),
    ),
    (
        "discuss",
        "irreversible: deletes a repo or release",
        _rx(r"\bgh\s+(repo|release)\s+delete\b"),
    ),
    # Exposure and live data.
    (
        "discuss",
        "exposure: makes a site or repo public",
        _rx(
            r"/pages\b[^\n]*-X\s*POST|-X\s*POST[^\n]*/pages\b|--visibility\s+public|\bgh\s+repo\s+edit\b[^\n]*visibility"
        ),
    ),
    (
        "discuss",
        "production: edits server files outside a checkout",
        _rx(
            r"\bssh\s+\S+\s(?=[^\n]*(/opt/|/etc/|/var/))(?=[^\n]*(\bsed\s+-i|>|\bmv\b|\bcp\b|\bln\b|\btee\b))"
        ),
    ),
    # Writes, reversible or pre-authorised: run, and shown in the report.
    ("show", "production: deploy", _rx("|".join(re.escape(m) for m in DEPLOY_MARKERS))),
    (
        "show",
        "production: service restart",
        _rx(
            r"\bsystemctl\s+(restart|reload)\b|\blaunchctl\s+(kickstart|bootout|load|unload)\b"
        ),
    ),
    (
        "show",
        "publication: registry publish",
        _rx(
            r"\b(npm|pnpm|yarn)\s+publish\b|\btwine\s+upload\b|\buv\s+publish\b|\bcargo\s+publish\b|\bgh\s+release\s+create\b|\bnpm\s+trust\s+github\b"
        ),
    ),
    ("show", "merges a pull request", _rx(r"\bgh\s+pr\s+merge\b")),
    (
        "show",
        "changes GitHub settings",
        _rx(
            r"\bgh\s+api\s+[^\n]*-X\s*(PUT|PATCH|POST)\b|\bgh\s+api\s+-X\s*(PUT|PATCH|POST)\b"
        ),
    ),
    ("show", "pushes git commits", _rx(r"\bgit\s+push\b")),
    ("show", "starts a CI workflow", _rx(r"\bgh\s+(workflow|run)\s+(run|rerun)\b")),
    (
        "show",
        "writes on another machine",
        _rx(
            r"\bssh\s+\S+\s+['\"]?[^\n]*(>|\bmv\b|\bmkdir\b|\bsed\s+-i|\bln\b)|\bscp\b|\brsync\b"
        ),
    ),
    (
        "show",
        "moves files to the agents' bin (agent-trash restore undoes it)",
        _rx(r"\bagent-trash\s+put\b"),
    ),
    # Forms found by an adversarial review (2026-11-30): option prefixes and spellings.
    (
        "refuse",
        "unreadable execution (a shell given a download)",
        _rx(r"\b(ba|z|da|k)?sh\b[^\n]*(\$\(|<\()\s*(curl|wget)\b"),
    ),
    (
        "refuse",
        "unreadable execution (download piped to an interpreter)",
        _rx(r"(curl|wget)\b[^|\n]*\|\s*(sudo\s+)?(python\d?(\.\d+)?|perl|ruby|node)\b"),
    ),
    (
        "discuss",
        "irreversible: discards git history or work",
        _rx(
            GIT
            + r"(reset\s+--hard|clean\s+(-\w+\s+)*-\w*f|branch\s+(-D|--delete\s+--force)"
            r"|push\s+[^\n]*(--force|\s-f\b|--delete|\s\+\S|\s:\S)"
            r"|checkout\s+(--\s|\.(\s|$))|restore\s|stash\s+(clear|drop))"
        ),
    ),
    (
        "discuss",
        "irreversible: deletes through an API",
        _rx(r"--method[=\s]+DELETE\b|--request[=\s]+DELETE\b"),
    ),
    (
        "discuss",
        "irreversible: deletes a GitHub object",
        _rx(r"\bgh\s+(issue|secret|variable|gist|label|cache|run)\s+delete\b"),
    ),
    (
        "discuss",
        "irreversible: withdraws a published release",
        _rx(r"\bnpm\s+(unpublish|deprecate)\b|\bcargo\s+yank\b"),
    ),
    (
        "discuss",
        "irreversible: deletes data or volumes",
        _rx(
            r"\bdown\s+(-\w*v\w*|--volumes)\b|\bsystem\s+prune\b|\bvolume\s+(rm|prune)\b"
            r"|\bDROP\s+(TABLE|DATABASE|SCHEMA)\b|\bTRUNCATE\s+TABLE\b"
        ),
    ),
    (
        "discuss",
        "irreversible: deletes files",
        _rx(r"(^|[\s;&|(`'\"])(\\rm|/bin/rm|/usr/bin/rm)\s|\bxargs\s+(-\S+\s+)*rm\b"),
    ),
    (
        "discuss",
        "exposure: makes a site or repo public",
        _rx(
            r"\bgh\s+(repo|gist)\s+create\b[^\n]*--public|private=false"
            r"|\bgh\s+api\s+[^\n]*/pages\b[^\n]*\s-(f|F|-field|-raw-field)\s"
        ),
    ),
    (
        "show",
        "writes a file (awk system, curl -o, sort -o)",
        _rx(
            r"\bawk\b[^\n]*system\(|\bcurl\b[^\n]*\s(-o|--output)\s|\bsort\b[^\n]*\s-o\s"
        ),
    ),
)

#: What needs the owner's own hands at a terminal: a login, a one-time code, a prompt,
#: and every credential (he keeps credentials and access). Such a step is marked
#: ``interactive`` and runs only in a run he starts from a terminal (``--tty``).
HANDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "a registry login or 2FA",
        _rx(
            r"\bnpm\s+(login|adduser|publish|trust)\b|--auth-type=web|\botp\b|one-time code"
        ),
    ),
    (
        "a cloud login",
        _rx(r"\baws\s+sso\s+login\b|\bgcloud\s+auth\s+login\b|\bgh\s+auth\s+login\b"),
    ),
    ("reads from the terminal", _rx(r"\bread\s+-|</dev/tty")),
    (
        "credentials: reads a key or token",
        _rx(
            r"\.ssh/|\.aws/|\.config/gh/|\bgh\s+auth\s+token\b"
            r"|\bsecurity\s+find-\w+-password\b[^\n]*\s-w\b|\bprintenv\b"
        ),
    ),
    ("opens a browser", _rx(r"(^|[\s;&|])open\s+(https?:|~|/|\S+\.html)")),
    (
        "credentials: sets a secret",
        _rx(
            r"\bgh\s+secret\s+set\b|\bsecurity\s+add-(generic|internet)-password\b|tw-edit-secret|\bset-repo-secrets\b"
        ),
    ),
    (
        "credentials: creates or adds a key",
        _rx(r"\bssh-keygen\b|\bdeploy-key\s+add\b|rotate-ssh-key"),
    ),
    (
        "credentials: reads a key file or key variable",
        _rx(
            r"(^|[\s'\"=/])\.(keys|env|netrc|npmrc|pypirc)\b|\$\{?[A-Z_]*(API_KEY|TOKEN|PASSWORD|SECRET)\b"
        ),
    ),
)


#: Programs the floor knows to only read when :func:`write_effect` finds no write in
#: them. ``gh``, ``git``, ``curl``, ``find``, ``sed`` and the package managers are judged
#: by their arguments there. Any other program is one the floor cannot read: ``show``.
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


@dataclass(frozen=True)
class ReadForm:
    """One way a program the floor cannot read in general does only read: the words that
    open it (*verbs*), at most *operands* operands after them, and only the options listed
    (*flags*, and *values* taking a value as ``--opt V`` or ``--opt=V``)."""

    verbs: tuple[str, ...]
    operands: int = 0
    flags: frozenset[str] = frozenset()
    values: frozenset[str] = frozenset()

    def matches(self, args: Sequence[str]) -> bool:
        """Do *args* (the words after the program) use this form and nothing else?

        >>> ReadForm(('config', 'get'), operands=1).matches(['config', 'get', 'a.b'])
        True
        >>> ReadForm(('config', 'get'), operands=1).matches(['config', 'get', 'a', 'b'])
        False
        """
        if tuple(args[: len(self.verbs)]) != self.verbs:
            return False
        rest, operands, i = list(args[len(self.verbs) :]), 0, 0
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


_HELP = frozenset({"-h", "--help"})
#: Programs the floor cannot read in general that read in the forms listed, checked word by
#: word. ``crowsnest config get KEY`` prints one value of crowsnest's config and writes
#: nothing (exit 0 set, 1 unset, 2 no such key; crowsnest#526).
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
    ),
}
#: ``env`` options: those taking a value, and flags. ``-S`` / ``--split-string`` is in
#: neither: its value is a command line, so an ``env`` using it cannot be read here.
_ENV_VALUES = frozenset({"-u", "--unset", "-C", "--chdir"})
_ENV_FLAGS = frozenset(
    {"-i", "--ignore-environment", "-0", "--null", "-v", "--debug", "-"}
)


def _env_program(args: Sequence[str]) -> int | None:
    """The index in *args* of the program ``env ARGS`` runs, ``len(args)`` when it runs
    none (it prints the environment), or ``None`` when that cannot be read.

    >>> _env_program(['A=1', 'python', 'x.py']), _env_program(['-0']), _env_program(['-S', 'x'])
    (1, 1, None)
    """
    i = 0
    while i < len(args):
        word = args[i]
        if word == "--":
            return i + 1
        if word.startswith("-") and word != "-":
            if word.split("=", 1)[0] in _ENV_VALUES:
                attached = "=" in word or (len(word) > 2 and not word.startswith("--"))
                i += 1 if attached else 2
                continue
            if word not in _ENV_FLAGS:
                return None
        elif "=" not in word:
            return i
        i += 1
    return len(args)


def _unread(words: Sequence[str]) -> set[str]:
    """The programs one simple command runs that the floor cannot read. A program given
    by a path (``./ls``, ``/tmp/x/crowsnest``) is whatever file sits there: never a read."""
    if "/" in words[0]:
        return {words[0]}
    name, args = words[0], list(words[1:])
    if name == "env":
        at = _env_program(args)
        if at is None:
            return {"env"}
        return _unread(args[at:]) if at < len(args) else set()
    if name in READ_FORMS and any(form.matches(args) for form in READ_FORMS[name]):
        return set()
    return set() if name in READ_PROGRAMS else {name}


def _unread_programs(text: str) -> list[str]:
    """The programs in *text* the floor cannot read: not in :data:`READ_PROGRAMS`, not used
    only in a form of :data:`READ_FORMS`, and those ``env`` runs.

    >>> _unread_programs('crowsnest config get a.b --quiet && env A=1 python x.py')
    ['python']
    """
    return sorted(set().union(*(_unread(words) for words in simple_commands(text))))


def risk_floor(command: str) -> tuple[str, list[str]]:
    """The least cautious level *command* may run at, and why. Deterministic.

    A command that only reads (openloops' predicate guard finds no write) is ``run``. A
    write that matches no category is ``show``: the floor never calls an unread write
    harmless. Text the guard cannot parse is ``discuss``.

    >>> risk_floor('git -C ~/r log -1')
    ('run', [])
    >>> risk_floor('cd ~/r && git pull -q --ff-only')
    ('show', ['writes: git pull'])
    >>> risk_floor('agent-trash put ~/x --reason old')
    ('show', ["moves files to the agents' bin (agent-trash restore undoes it)"])
    >>> risk_floor('cd ~/p && python scripts/x.py --apply')
    ('show', ['runs programs the floor cannot read: python'])
    >>> risk_floor("echo 'unbalanced")
    ('discuss', ['unreadable: unparseable'])
    >>> risk_floor('rm -rf ~/build')[0]
    'discuss'
    """
    text = command or ""
    level, reasons = "run", []
    for rule_level, category, pattern in RULES:
        if pattern.search(text):
            level = combine(level, rule_level)
            reasons.append(category)
    effect = write_effect(text)
    if effect == "unparseable" or effect.startswith("nested"):
        return combine(level, "discuss"), reasons + [f"unreadable: {effect}"]
    if effect and level == "run":
        level = "show"
        reasons.append(f"writes: {_describe_write(text, effect)}")
    if level == "run":
        unknown = _unread_programs(text)
        if unknown:
            level = "show"
            reasons.append(f"runs programs the floor cannot read: {', '.join(unknown)}")
    return level, reasons


def _describe_write(text: str, effect: str) -> str:
    if re.search(r"\bgit\s+pull\b", text) and effect.startswith("git"):
        return "git pull"
    return effect


def interactive_reasons(command: str) -> list[str]:
    """Why *command* needs the owner's hands at a terminal (:data:`HANDS`), or ``[]``.

    >>> interactive_reasons('npm login && npm publish --access public')
    ['a registry login or 2FA']
    >>> interactive_reasons('gh issue view 1')
    []
    """
    return [name for name, pattern in HANDS if pattern.search(command or "")]


def combine(*levels: str) -> str:
    """The most cautious of *levels*. An unknown level counts as ``discuss``.

    >>> combine('run', 'refuse', 'show')
    'refuse'
    >>> combine('run', 'banana')
    'discuss'
    """
    rank = 0
    for level in levels:
        rank = max(rank, LEVELS.index(level) if level in LEVELS else 2)
    return LEVELS[rank]
