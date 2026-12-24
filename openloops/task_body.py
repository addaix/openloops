"""The body of a ``manual-task`` issue as a record, and the labels that index it (ADR-015 §7).

A body is written from one template (``**Ask:**``, ``**Verify:**``, ``**Evidence:**``,
``**Blocks:**`` and, for a task with more to it, ``**Options:**``, ``**Recommendation:**``,
``**Default if no answer:**``, ``**Confidence:**``, ``**Impact:**``, ``**Command:**``,
``**Risk:**``, ``**Browser prompt:**``, ``**Due:**``). :func:`parse_task_body` reads those
fields and :func:`labels_of` maps them to the labels agents file under, so two of them
cannot disagree about a task. Both are pure: no model, no network, no write. Applying a label
is the caller's; this module only says which.

>>> body = "**Ask:** Publish v1\\n\\n**Verify:** `true`\\n\\n**Command:**\\n```bash\\nnpm publish\\n```\\n"
>>> record = parse_task_body(body)
>>> record.command, labels_of(record)
('npm publish', ('do/hands',))
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

from openloops.command_risk import interactive_reasons, risk_floor

__all__ = [
    "CONFIDENCES",
    "GIVES_WAY_TO",
    "IMPACTS",
    "LABELS",
    "TaskBody",
    "due_date",
    "labels_of",
    "parse_task_body",
]

#: The ordinal words of a decision's recommendation, lowest first (ADR-015 §7).
CONFIDENCES = ("low", "moderate", "high")
IMPACTS = ("reversible", "costly", "irreversible")
#: Every label :func:`labels_of` can return, in the order it returns them.
LABELS = (
    "do/decide",
    "do/hands",
    "do/run",
    "do/browse",
    "needs/secret",
    "needs/money",
    "irreversible",
)

#: A label that gives way to another. ``do/run`` and ``do/hands`` are the two values of one
#: answer, and the mistake that costs is the owner not being called: ``do/hands`` wins,
#: whether the body or a person gave it (only the first command and known patterns are
#: read, so a body that seems to run unattended proves little).
GIVES_WAY_TO = {"do/run": "do/hands"}

#: Each label's description on GitHub, in the owner's words (``closer.repair_body`` makes a
#: missing label with it). ``do/run`` and ``do/hands`` are the board's "You needed" facet
#: (``unattended``, ``attended``): both read from the same body, through the same rule.
LABEL_DESCRIPTIONS = {
    "do/decide": "Asks you to choose between options",
    "do/hands": "One command finishes it, but you must be at the terminal (login, 2FA, a prompt)",
    "do/run": "One command finishes it, without you (ol runbook-issue)",
    "do/browse": "Needs you in a browser (a Browser prompt is given)",
    "needs/secret": "Reads, sets or creates a credential",
    "needs/money": "Spends money or changes a paid plan",
    "irreversible": "Cannot be undone",
}
#: Their colours on GitHub.
LABEL_COLORS = {"do": "0e8a16", "needs": "d93f0b", "irreversible": "b60205"}

#: Field name (as written, case-insensitive) to the attribute it fills.
_FIELDS = {
    "ask": "ask",
    "verify": "verify",
    "evidence": "evidence",
    "blocks": "blocks",
    "options": "options",
    "recommendation": "recommendation",
    "default if no answer": "default",
    "confidence": "confidence",
    "impact": "impact",
    "command": "command",
    "risk": "risk",
    "browser prompt": "browser_prompt",
    "due": "due",
}
_FIELD_LINE = re.compile(
    r"^\*\*(?P<name>[A-Za-z][A-Za-z ]*?):\*\*[ \t]*(?P<rest>.*)$", re.MULTILINE
)
_FENCED = re.compile(
    r"^(?P<fence>`{3,}|~{3,})[^\n]*\n(?P<code>.*?)^(?P=fence)[ \t]*$",
    re.DOTALL | re.MULTILINE,
)
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?P<item>.+?)\s*$")
_DUE = re.compile(
    r"[*_`]*(?:(?:by|before|on)\s+)?[*_`]*(?P<date>\d{4}-\d{2}-\d{2})(?![\d-])",
    re.IGNORECASE | re.ASCII,
)
_SECRET_ASK = re.compile(r"\b(api[ -]?key|secret|token|password|passphrase)\b", re.I)
_MONEY_ASK = re.compile(
    r"\b(pay|purchase|buy|subscribe|subscription|billing|invoice|upgrade (?:the )?plan)\b",
    re.I,
)


@dataclass(frozen=True)
class TaskBody:
    """What a body says, field by field; an absent field is ``""`` (``[]`` for options)."""

    ask: str = ""
    verify: str = ""
    evidence: str = ""
    blocks: str = ""
    options: list[str] = field(default_factory=list)
    recommendation: str = ""
    default: str = ""
    confidence: str = ""
    impact: str = ""
    command: str = ""
    risk: str = ""
    browser_prompt: str = ""
    due: str = ""


def _fenced_or_inline(value: str) -> str:
    """A field's text without its code fence or backticks: the code itself."""
    value = value.strip()
    if fenced := _FENCED.search(value):
        return fenced.group("code").strip("\n")
    if len(value) > 1 and value.startswith("`") and value.endswith("`"):
        return value.strip("`").strip()
    return value


def _one_of(value: str, allowed: Sequence[str]) -> str:
    """The first allowed word the text starts with (``"High, because ..."`` is ``high``)."""
    word = re.match(r"[A-Za-z]+", value.strip().strip("*_`"))
    return word.group(0).lower() if word and word.group(0).lower() in allowed else ""


def due_date(value: str) -> str:
    """The date a ``**Due:**`` field opens with, as ``YYYY-MM-DD``, or ``""``: only that
    form is read, so no reader has to guess a year or an order of day and month.

    >>> due_date("2027-01-15 (the offer ends)"), due_date("by 2027-01-15"), due_date("15 Jan")
    ('2027-01-15', '2027-01-15', '')
    >>> due_date("2027-02-30"), due_date("not before 2027-01-15")
    ('', '')
    """
    found = _DUE.match(value.strip())
    if not found:
        return ""
    try:
        return date.fromisoformat(found.group("date")).isoformat()
    except ValueError:  # a day that does not exist
        return ""


def _fields_of(body: str) -> tuple[str, dict[str, str]]:
    """The body with LF line ends, and each field's text as written, the first of a name."""
    text = (
        (body or "").replace("\r\n", "\n").replace("\r", "\n")
    )  # web-editor bodies are CRLF
    # Fields are read outside fenced code: a `**Ask:**` inside a block is not a field.
    shadow = _FENCED.sub(lambda m: "\x00" * len(m.group(0)), text)
    marks = [
        m for m in _FIELD_LINE.finditer(shadow) if m.group("name").lower() in _FIELDS
    ]
    raw: dict[str, str] = {}
    for n, mark in enumerate(marks):
        end = marks[n + 1].start() if n + 1 < len(marks) else len(text)
        start = mark.start("rest")
        attr = _FIELDS[mark.group("name").lower()]
        raw.setdefault(attr, text[start:end].strip("\n"))
    return text, raw


def field_text(body: str, attr: str) -> str:
    """One field's text as the body has it, before anything is read from it.

    >>> field_text("**Due:** next week\\n\\n**Ask:** x", "due")
    'next week'
    """
    return _fields_of(body)[1].get(attr, "").strip()


def parse_task_body(body: str) -> TaskBody:
    """Read the template's fields out of an issue body. Pure; an older body, with none of
    the newer fields, gives the same record it always did (those fields empty).

    ``Command`` is the one fenced (or inline) command, else the first shell block of the body
    (:func:`openloops.obligations.command_blocks`, what ``tasks.command`` reads); ``Browser prompt`` the one fenced
    block; ``Options`` the bullets under it (or one line); ``Confidence`` and ``Impact``
    only if their first word is one of :data:`CONFIDENCES` and :data:`IMPACTS`; ``Due``
    only if it opens with a date (:func:`due_date`).

    >>> r = parse_task_body("**Ask:** pick\\n**Options:**\\n- A\\n- B\\n**Confidence:** High")
    >>> r.options, r.confidence, r.impact
    (['A', 'B'], 'high', '')
    >>> parse_task_body("") == TaskBody()
    True
    """
    text, raw = _fields_of(body)
    values: dict[str, object] = {}
    for attr, value in raw.items():
        if attr in ("command", "browser_prompt"):
            values[attr] = _fenced_or_inline(value)
        elif attr == "options":
            items = [
                m.group("item")
                for line in value.splitlines()
                if (m := _BULLET.match(line))
            ]
            values[attr] = items or ([value.strip()] if value.strip() else [])
        elif attr == "confidence":
            values[attr] = _one_of(value, CONFIDENCES)
        elif attr == "impact":
            values[attr] = _one_of(value, IMPACTS)
        elif attr == "due":
            values[attr] = due_date(value)
        else:
            values[attr] = value.strip()
    if not values.get("command"):
        # The shipped template puts the command in a plain shell block, with no field: the
        # one reader of those blocks (`obligations.command_blocks`) is the one used here.
        from openloops.obligations import command_blocks

        blocks = command_blocks(text)
        if blocks:
            values["command"] = blocks[0]
    return TaskBody(**values)  # type: ignore[arg-type]


def labels_of(record: TaskBody) -> tuple[str, ...]:
    """The labels a task's fields give it, in :data:`LABELS` order; total and deterministic.

    - ``do/decide``: it offers options or a recommendation.
    - ``do/run``: it has a command that can run unattended; ``do/hands``: it has one that
      needs the owner at a terminal (a login, a code, a prompt). Never both.
    - ``do/browse``: it has a browser prompt.
    - ``needs/secret``: the command reads, sets or creates a credential, or the ask names
      a key, token, secret or password.
    - ``needs/money``: the command spends (the floor's ``money``) or the ask says to pay,
      buy, subscribe or upgrade a plan.
    - ``irreversible``: ``Impact: irreversible``, or the command's floor says it is.

    >>> labels_of(TaskBody(ask="Set the token", impact="irreversible"))
    ('needs/secret', 'irreversible')
    >>> labels_of(TaskBody())
    ()
    """
    found: set[str] = set()
    floor_reasons: list[str] = []
    hands: list[str] = []
    if record.command:
        _, floor_reasons = risk_floor(record.command)
        hands = interactive_reasons(record.command)
        found.add("do/hands" if hands else "do/run")
    if record.options or record.recommendation:
        found.add("do/decide")
    if record.browser_prompt:
        found.add("do/browse")
    if _SECRET_ASK.search(record.ask) or any(
        r.startswith("credentials") for r in (*hands, *floor_reasons)
    ):
        found.add("needs/secret")
    if _MONEY_ASK.search(record.ask) or any(
        r.startswith("money") for r in floor_reasons
    ):
        found.add("needs/money")
    if record.impact == "irreversible" or any(
        r.startswith("irreversible") for r in floor_reasons
    ):
        found.add("irreversible")
    return tuple(label for label in LABELS if label in found)
