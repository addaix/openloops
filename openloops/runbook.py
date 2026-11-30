"""Run plans: the owner's command-line manual tasks, planned by an agent, run without one.

A ``manual-task`` issue often ends in a shell command the owner is asked to paste. With
dozens of them, pasting becomes mindless, and the safety of running a command yourself
is lost. A **run plan** puts the judgement back (ADR-018):

- an agent (the ``openloops-runbook`` skill) re-checks each issue, orders the commands,
  has an independent reviewer rate each one, rewrites them to lower the risk, and
  writes a :class:`Plan`;
- the owner approves the plan **once**, by its :func:`plan_hash`;
- :mod:`openloops.runbook_run` runs exactly the approved commands, with no model in the
  loop, and closes each issue only on its passing check (ADR-015).

This module is the pure part: the plan record, its hash, the deterministic risk floor
(:func:`risk_floor`) and the checks a plan must pass before it can be approved
(:func:`validate`). No I/O, no network, no model.

Risk levels, least to most cautious (:data:`LEVELS`):

``run``      a pure read, or a local change that is undone by itself (a dry run).
``show``     writes, reversibly; runs, and the reasons are printed in the report.
``discuss``  spend, the irreversible, exposure, edits to live server data: never runs
             unless the owner said yes to that step by name.
``refuse``   never runs from a plan (privilege escalation, a download piped to a shell).

The floor is a **guard against accident, not a security boundary** (ADR-015 §3): it
reads the command text. A reviewer can raise a step's level, never lower it below the
floor (:func:`combine`).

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

import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, fields
from typing import Any

from openloops.predicate_safety import DEPLOY_MARKERS, command_names, write_effect

__all__ = [
    "LEVELS",
    "Step",
    "Plan",
    "risk_floor",
    "combine",
    "interactive_reasons",
    "HANDS",
    "RULES",
    "plan_hash",
    "validate",
    "command_blocks",
    "is_runnable",
]

LEVELS = ("run", "show", "discuss", "refuse")

#: Plan schema version; a reader refuses a newer one rather than guess.
SCHEMA = 1

#: A step's default time limit, in seconds. Deploys and installs take minutes.
DFLT_STEP_TIMEOUT = 900

# --------------------------------------------------------------------------------
# The deterministic floor: categories read from the command text.
# Each rule is (level, category, compiled pattern). Patterns are searched in the whole
# command text, so they see inside ``ssh host '...'`` and ``bash -c '...'`` too.


def _rx(pattern: str) -> re.Pattern:
    return re.compile(pattern, re.IGNORECASE | re.MULTILINE)


#: (level, category, pattern). The first column is the floor for a match. The list
#: follows what the owner keeps (spend, the irreversible, exposure) rather than generic
#: danger words: deploying merged code and publishing are pre-authorised releases, so
#: they run at ``show``; a credential or a login is not a level but needs his hands
#: (:data:`HANDS`).
RULES: tuple[tuple[str, str, re.Pattern], ...] = (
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
)

#: What needs the owner's own hands at a terminal: a login, a one-time code, a prompt,
#: and every credential (he keeps credentials and access). Such a step is marked
#: ``interactive`` and runs only in a run he starts from a terminal (``--tty``).
HANDS = (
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
        unknown = sorted({n for n in command_names(text) if n not in READ_PROGRAMS})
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


# --------------------------------------------------------------------------------
# The plan record.


@dataclass
class Step:
    """One command of a plan, for one issue.

    ``command`` runs as written, in ``cwd`` (``~`` expanded), with ``bash``. ``check`` is
    the read-only command whose exit 0 means the issue's ask is done (the issue's
    ``**Verify:**`` field, or one the planner wrote, which the owner approves with the
    plan); it is run before the command (already done: skip it) and after. ``expect`` is
    a regular expression the command's output must contain. ``after`` names the steps
    that must have succeeded first. ``close`` says this is the issue's last step, so a
    passing check closes the issue. ``rewrites`` records each risk-lowering change as
    ``{before, after, why}``. ``review`` is the independent reviewer's
    ``{level, reasons}``; ``level`` and ``reasons`` are the combined verdict.
    """

    id: str
    issue: str
    command: str
    cwd: str | None = None
    check: str | None = None
    expect: str | None = None
    after: list[str] = field(default_factory=list)
    close: bool = True
    timeout: int = DFLT_STEP_TIMEOUT
    interactive: bool = False
    level: str = "show"
    reasons: list[str] = field(default_factory=list)
    review: dict[str, Any] | None = None
    rewrites: list[dict[str, str]] = field(default_factory=list)
    note: str = ""

    @classmethod
    def from_mapping(cls, record: Mapping[str, Any]) -> Step:
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in record.items() if k in known})


@dataclass
class Plan:
    """A run plan: the steps that will run, and everything kept out of them.

    ``discuss`` holds what is not in ``steps`` because it needs the owner's word
    (``{issue, why, recommendation, command}``); ``skipped`` holds what needs nothing
    (``{issue, why}``: already done, closed, no command). ``page`` is where the owner reads
    it (a link). Only ``steps`` is hashed: the approval binds to what runs.
    """

    id: str
    created: str
    steps: list[Step] = field(default_factory=list)
    discuss: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    made_by: str = ""
    title: str = ""
    page: str = ""
    schema: int = SCHEMA

    @classmethod
    def from_mapping(cls, record: Mapping[str, Any]) -> Plan:
        schema = int(record.get("schema", SCHEMA))
        if schema > SCHEMA:
            raise ValueError(
                f"plan schema {schema} is newer than this openloops ({SCHEMA}); upgrade it"
            )
        known = {f.name for f in fields(cls)}
        values = {k: v for k, v in record.items() if k in known}
        values["steps"] = [Step.from_mapping(s) for s in values.get("steps") or ()]
        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


#: The step fields an approval binds to. A note or a review text can change without
#: changing what runs; these cannot.
HASHED_FIELDS = (
    "id",
    "issue",
    "command",
    "cwd",
    "check",
    "expect",
    "after",
    "close",
    "timeout",
    "interactive",
)


def plan_hash(plan: Plan | Mapping[str, Any]) -> str:
    """sha256 over what runs: each step's :data:`HASHED_FIELDS`, in order.

    >>> p = Plan('p', '2026-11-30', steps=[Step('s1', 'o/r#1', 'true')])
    >>> h = plan_hash(p); len(h)
    64
    >>> p.steps[0].note = 'reworded'; plan_hash(p) == h
    True
    >>> p.steps[0].command = 'true && false'; plan_hash(p) == h
    False
    """
    if not isinstance(plan, Plan):
        plan = Plan.from_mapping(plan)
    canon = [{k: getattr(s, k) for k in HASHED_FIELDS} for s in plan.steps]
    raw = json.dumps(canon, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


_ISSUE_REF = re.compile(r"^[\w.-]+/[\w.-]+#\d+$")


def validate(plan: Plan, *, discussed: Iterable[str] = ()) -> list[str]:
    """What is wrong with *plan*, as messages; ``[]`` when it may be approved and run.

    The floor is recomputed here, from the text, so a plan that claims ``run`` for a
    deploy is caught. A ``discuss`` step is allowed only if its id is in *discussed*
    (the owner said yes to that step by name); ``refuse`` never is.

    >>> ok = Plan('p', 'd', steps=[Step('s1', 'o/r#1', 'gh issue view 1 -R o/r', check='true')])
    >>> validate(ok)
    []
    >>> bad = Plan('p', 'd', steps=[Step('s1', 'o/r#1', 'rm -rf ~/x', after=['s9'])])
    >>> for m in validate(bad): print(m)
    s1: needs the owner's yes by name (irreversible: deletes files)
    s1: runs after s9, which is not an earlier step
    """
    problems: list[str] = []
    allowed = set(discussed)
    seen: set[str] = set()
    for step in plan.steps:
        if step.id in seen:
            problems.append(f"{step.id}: duplicate step id")
        if not _ISSUE_REF.match(step.issue or ""):
            problems.append(f"{step.id}: issue {step.issue!r} is not owner/repo#number")
        if not (step.command or "").strip():
            problems.append(f"{step.id}: empty command")
        level, reasons = risk_floor(step.command)
        level = combine(level, step.level, (step.review or {}).get("level", "run"))
        why = ", ".join(reasons) or "the reviewer's level"
        if level == "refuse":
            problems.append(f"{step.id}: refused ({why})")
        elif level == "discuss" and step.id not in allowed:
            problems.append(f"{step.id}: needs the owner's yes by name ({why})")
        if step.close and (step.review or {}).get("weak_check"):
            problems.append(
                f"{step.id}: the reviewer calls its check weak; it may not close the issue"
            )
        if step.check and (effect := write_effect(step.check)):
            problems.append(
                f"{step.id}: its check writes ({effect}); a check must only read"
            )
        if step.expect:
            try:
                re.compile(step.expect)
            except re.error as exc:
                problems.append(
                    f"{step.id}: expect is not a regular expression ({exc})"
                )
        for dep in step.after:
            if dep not in seen:
                problems.append(
                    f"{step.id}: runs after {dep}, which is not an earlier step"
                )
        if interactive_reasons(step.command) and not step.interactive:
            problems.append(
                f"{step.id}: needs the owner's hands ({', '.join(interactive_reasons(step.command))})"
                " but is not marked interactive"
            )
        seen.add(step.id)
    return problems


# --------------------------------------------------------------------------------
# Finding the command in an issue body.

_FENCE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<fence>`{3,}|~{3,})[ \t]*(?P<lang>[\w+-]*)[^\n]*\n(?P<code>.*?)^(?P=indent)(?P=fence)[ \t]*$",
    re.MULTILINE | re.DOTALL,
)
_SHELL_LANGS = frozenset({"bash", "sh", "shell", "zsh", "console", "shell-session"})
_DETAILS = re.compile(r"<details>.*?</details>", re.DOTALL | re.IGNORECASE)


def command_blocks(body: str) -> list[str]:
    """The shell code blocks of an issue body, outside any ``<details>`` section.

    A block counts when its fence names a shell (``bash``, ``sh``, ``zsh``, ...). What is
    folded under "What I found" is evidence, not the ask.

    >>> body = "**Ask:** run it\\n\\n```bash\\necho hi\\n```\\n<details>\\n```bash\\nrm x\\n```\\n</details>"
    >>> command_blocks(body)
    ['echo hi']
    """
    visible = _DETAILS.sub("", body or "")
    return [
        m.group("code").strip()
        for m in _FENCE.finditer(visible)
        if m.group("lang").lower() in _SHELL_LANGS and m.group("code").strip()
    ]


def is_runnable(body: str) -> bool:
    """Whether an issue body asks for something a shell command does.

    >>> is_runnable("```bash\\ngh secret set X\\n```")
    True
    >>> is_runnable("Click Save in the console.")
    False
    """
    return bool(command_blocks(body))


def counts(plan: Plan) -> dict[str, int]:
    """The one-line summary: steps that run unattended, need hands, wait for a yes; held items.

    >>> counts(Plan('p', 'd', steps=[Step('s1', 'o/r#1', 'npm login', interactive=True)], skipped=[{}]))
    {'runs': 0, 'hands': 1, 'decide': 0, 'skipped': 1}
    """
    return {
        "runs": sum(1 for s in plan.steps if not s.interactive),
        "hands": sum(1 for s in plan.steps if s.interactive),
        "decide": len(plan.discuss),
        "skipped": len(plan.skipped),
    }


def steps_by_issue(steps: Sequence[Step]) -> dict[str, list[Step]]:
    """Steps grouped by issue, in plan order."""
    grouped: dict[str, list[Step]] = {}
    for step in steps:
        grouped.setdefault(step.issue, []).append(step)
    return grouped
