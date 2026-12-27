"""The body of a ``manual-task`` issue as a record, and the labels that index it (ADR-015 §7).

A body is written from one template (``**Ask:**``, ``**Verify:**``, ``**Evidence:**``,
``**Blocks:**`` and, for a task with more to it, ``**Options:**``, ``**Recommendation:**``,
``**Default if no answer:**``, ``**Confidence:**``, ``**Impact:**``, ``**Command:**``,
``**Risk:**``, ``**Browser prompt:**``, ``**Due:**``, ``**Expected cost:**``).
:func:`parse_task_body` reads those fields and :func:`labels_of` maps them to the labels
agents file under, so two of them cannot disagree about a task. Both are pure: no model, no
network, no write. Applying a label is the caller's; this module only says which.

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

from openloops.browser_text import fence_mask, fenced_blocks
from openloops.command_risk import interactive_reasons, risk_floor

__all__ = [
    "CONFIDENCES",
    "GIVES_WAY_TO",
    "IMPACTS",
    "LABELS",
    "TaskBody",
    "due_date",
    "due_lines",
    "labels_of",
    "parse_task_body",
    "shown_text",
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
    "expected cost": "expected_cost",
}
_FIELD_LINE = re.compile(
    r"^\*\*(?P<name>[A-Za-z][A-Za-z ]*?):\*\*[ \t]*(?P<rest>.*)$", re.MULTILINE
)
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?P<item>.+?)\s*$")
_DUE_LINE = re.compile(
    r"^\*\*due:\*\*[ \t]*(?P<rest>[^\n]*)\n?", re.IGNORECASE | re.MULTILINE
)
_DUE = re.compile(
    r"[*_`]*(?:(?:by|before|on)\s+[*_`]*)?(?P<date>\d{4}-\d{2}-\d{2})(?![\d-])",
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
    expected_cost: str = ""


def _fenced_or_inline(value: str) -> str:
    """A field's text without its code fence or backticks: the code itself."""
    value = value.strip()
    lines = value.split("\n")
    for block in fenced_blocks(lines):
        if block.end is not None and block.plain:
            return block.code(lines).strip("\n")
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


def _lf(body: str) -> str:
    """The body with LF line ends: one saved in the web editor has CRLF."""
    return (body or "").replace("\r\n", "\n").replace("\r", "\n")


def _blank_fences(text: str) -> str:
    """*text*, as long, with each fenced block blanked: nothing in one is a field."""
    lines = text.split("\n")
    return "\n".join(
        "\x00" * len(line) if fenced else line
        for line, fenced in zip(lines, fence_mask(lines))
    )


def _blank_comments(text: str) -> str:
    """*text*, as long, with each HTML comment blanked (line ends kept): a page shows none."""
    out, at = [], 0
    while (start := text.find("<!--", at)) >= 0:
        end = text.find("-->", start)
        end = len(text) if end < 0 else end + 3
        out += [text[at:start], re.sub(r"[^\n]", "\x00", text[start:end])]
        at = end
    return "".join([*out, text[at:]])


def shown_text(body: str) -> str:
    """The body as long as it is, with code blocks and HTML comments blanked: where a
    field, or a line that should have been one, can stand."""
    return _blank_comments(_blank_fences(_lf(body)))


def _take_due(text: str) -> tuple[str, list[str]]:
    """*text* without its ``**Due:**`` lines, and what each says: the field is one line, so
    one written in the middle of another field does not cut it short."""
    if not _DUE_LINE.search(text):  # most bodies: nothing to look for outside code
        return text, []
    kept, said, at = [], [], 0
    for line in _DUE_LINE.finditer(shown_text(text)):
        said.append(text[line.start("rest") : line.end("rest")].strip())
        kept.append(text[at : line.start()])
        at = line.end()
    return "".join([*kept, text[at:]]), said


def due_lines(body: str) -> list[str]:
    """What each ``**Due:**`` line of a body says, in order, outside code and comments.

    >>> due_lines("**Ask:** x\\n**Due:** next week\\n\\n2027-01-15 was a Friday")
    ['next week']
    """
    return _take_due(_lf(body))[1]


def parse_task_body(body: str) -> TaskBody:
    """Read the template's fields out of an issue body. Pure; an older body, with none of
    the newer fields, gives the same record it always did (those fields empty).

    ``Command`` is the one fenced (or inline) command, else the first shell block of the body
    (:func:`openloops.obligations.command_blocks`, what ``tasks.command`` reads); ``Browser prompt`` the one fenced
    block; ``Options`` the bullets under it (or one line); ``Confidence`` and ``Impact``
    only if their first word is one of :data:`CONFIDENCES` and :data:`IMPACTS`; ``Due``
    only if its line opens with a date (:func:`due_date`), wherever that line is.

    >>> r = parse_task_body("**Ask:** pick\\n**Options:**\\n- A\\n- B\\n**Confidence:** High")
    >>> r.options, r.confidence, r.impact
    (['A', 'B'], 'high', '')
    >>> parse_task_body("") == TaskBody()
    True
    """
    text, due = _take_due(_lf(body))
    # Fields are read outside fenced code: a `**Ask:**` inside a block is not a field.
    shadow = _blank_fences(text)
    marks = [
        m for m in _FIELD_LINE.finditer(shadow) if m.group("name").lower() in _FIELDS
    ]
    raw: dict[str, str] = {}
    for n, mark in enumerate(marks):
        end = marks[n + 1].start() if n + 1 < len(marks) else len(text)
        start = mark.start("rest")
        attr = _FIELDS[mark.group("name").lower()]
        raw.setdefault(attr, text[start:end].strip("\n"))
    values: dict[str, object] = {"due": due_date(due[0])} if due else {}
    for attr, value in raw.items():
        if attr in ("command", "browser_prompt"):
            code = _fenced_or_inline(value)
            unread = code == value.strip() and any(fence_mask(code.split("\n")))
            # a block that is quoted, or left open, is no command
            values[attr] = "" if unread and attr == "command" else code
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
