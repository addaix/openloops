"""A security chore asked of a person: which asks are one, and what a body leaves out (ADR-024).

Asking a person to rotate a key, revoke a token, purge a history or harden a server spends
their time against something that may never happen. Whether that is worth it depends on four
things (:data:`COST_LINES`): how likely it is in a year, the worst loss and what caps it,
whether it would be noticed, and what acting now costs against acting only if it happens.
:func:`chore_of` finds such an ask in a line of a task, :func:`missing_lines` names the
lines its body lacks, and :func:`without_cost_lines` takes them out for a reader of steps:
they say what is at stake and ask for nothing. :mod:`openloops.task_lint` reports a chore
without them, as a warning. Whether the numbers are right is the reader's to judge: only
that they are there is checked here.

Pure: no I/O, no model. What counts as such a chore is data (:data:`CHORES`): a miss is one
entry and one test row. An ask that matches and is none, or that has another reason (a key
that expires), is settled by one line: ``**Expected cost:** none: <reason>``.

>>> chore_of("Rotate the `DEPLOY_TOKEN` secret of the release job")
'Rotate'
>>> chore_of("Rotate the picture by 90 degrees")
''
>>> missing_lines("**Chance in a year:** 2 %\\n**Worst loss:** 30, capped\\n**Noticed:** same day")
('Now or later',)
>>> missing_lines("**Expected cost:** none: the key expires on 3 March")
()
"""

from __future__ import annotations

import re

from openloops.browser_text import URL, lf
from openloops.task_body import shown_text

__all__ = ["CHORES", "COST_LINES", "chore_of", "missing_lines", "without_cost_lines"]

#: The four lines, by their labels, in the order a body gives them.
COST_LINES = ("Chance in a year", "Worst loss", "Noticed", "Now or later")

#: A credential, alone or as the last part of a name (``DEPLOY_TOKEN``), but not one that
#: only describes something else ("the token usage report", "the arrow keys").
_CREDENTIAL = (
    r"(?<![a-z])(?<!arrow )(?:api)?(?:key|token|secret|password|passphrase|credential|"
    r"cert|certificate|cookie|pat|jwt)s?(?![a-z])(?![ ](?:usage|banner|report|page)s?\b)"
)
_LEAKED = r"\b(?:leaked|exposed|compromised)\b"
_KEPT = (
    r"\b(?:history|leak(?:s|ed)?|exposed|personal|private|sensitive|secrets?|"
    r"credentials?|tokens?|keys?|unreachable|refs?|commits?|transcripts?)\b"
)
#: "the old public key", "the leaked `WIDGET_API_KEY`"; not "the old page about tokens".
_OLD_CREDENTIAL = (
    r"\b(?:old|leaked|exposed|compromised)[ ]"
    r"(?:(?!(?:about|of|for|on|in|with)\b)[\w-]{1,40}[ ]){0,2}[`*\"']{0,3}[\w-]{0,40}?"
    + _CREDENTIAL
)
#: Up to this far after the verb, in the same sentence, its object is looked for.
_OBJECT_WITHIN = r"(?:[^.!?;\n]|[.!?](?=\w)){0,80}?"
#: The verbs of a security chore, and what one must be about to count (``""``: anything).
#: "Rotate" and "purge" are said of pictures and caches too, and "hardening" is more often
#: the name of a piece of work ("after the runner hardening") than an ask.
CHORES = (
    (r"rotat(?:e|ing|ion)|re-?generat(?:e|ing)|re-?issu(?:e|ing)|roll(?![ ](?:out|back)\b)",
     f"{_CREDENTIAL}|{_LEAKED}"),
    (r"revo(?:ke|king|cation)(?![ ](?:button|link|page|endpoint)\b)", ""),
    (r"purg(?:e|ing)|scrub(?:bing)?", _KEPT),
    (r"harden|hardening(?=[ ](?:the|our|your|of)\b)", ""),
    (r"delet(?:e|ing)|remov(?:e|ing)|replac(?:e|ing)", _OLD_CREDENTIAL),
)  # fmt: skip
#: "key rotation": the object comes first.
_NOUN_FIRST = re.compile(rf"{_CREDENTIAL}[ ]rotation\b", re.IGNORECASE)
_CHORES = tuple(
    re.compile(
        rf"(?<![\w-])(?P<verb>{verbs})(?![\w-])"
        + (rf"(?={_OBJECT_WITHIN}(?:{about}))" if about else ""),
        re.IGNORECASE,
    )
    for verbs, about in CHORES
)
#: Right before the verb: the chore is what is *not* asked. "Whether or not to rotate" and
#: "why not rotate" do ask.
_NOT_ASKED = re.compile(
    r"\b(?:never|(?<!\bor )(?<!\bwhy )not|(?:do|wo|ca)n['\u2019]t|cannot|no|no need to|"
    r"avoid|instead of|without|rather than)\s+(?:\w+\s+)?$",
    re.IGNORECASE,
)
#: How far back from the verb that is looked for: it takes the time of the line, not more.
_BEFORE = 40

_FIELD = re.compile(
    r"^[ \t]*(?:[-*+][ \t]+)?\*\*Expected cost(?::\*\*|\*\*[ ]?:)[ \t]*(?P<text>[^\n]*)$",
    re.IGNORECASE | re.MULTILINE,
)
_NONE = re.compile(r"^none\b\s*[:,\u2013\u2014-]\s*(?P<reason>\S.*)$", re.IGNORECASE)
#: A line of the four, as a field, a list item or a table row (the label, ``(...)`` at most,
#: then its colon or bar), and what it says: on the line, or on the next one when that opens
#: nothing of its own.
_LINES = {
    label: re.compile(
        rf"^[^\w\n]*(?:\d+[.)][^\w\n]*)?{label}[*_]{{0,3}}(?:[ ]\([^)\n]{{0,40}}\))?[*_ \t]{{0,6}}[:|](?P<value>[^\n]*"
        r"(?:\n(?![ \t]*(?:[-*+>|#]|\d+[.)]))[^\n]*)?)",
        re.IGNORECASE | re.MULTILINE,
    )
    for label in COST_LINES
}
#: This many of the four labels, one after the other, are a block of cost lines.
_ENOUGH = 3
#: What may stand between two of them: nothing, a table's rule, or an indented line (the
#: rest of a long value; it is kept, since it may as well be a step).
_BETWEEN = re.compile(r"^(?:[ \t|:-]*$|[ ]{2}|\t)")
#: The template's ``<placeholder>``; an address in angle brackets is a value.
_PLACEHOLDER = re.compile(r"<(?!https?:)[^<>\n]*>")


def chore_of(line: str) -> str:
    """The word that makes *line* ask for a security chore, as written, or ``""``.

    >>> chore_of("Approve the key rotation"), chore_of("Do not revoke the grant")
    ('key rotation', '')
    """
    line = URL.sub(" ", line)
    for pattern in (*_CHORES, _NOUN_FIRST):
        for match in pattern.finditer(line):
            before = line[max(0, match.start() - _BEFORE) : match.start()]
            if not _NOT_ASKED.search(before):
                return match.group(0)
    return ""


def _says_something(value: str) -> bool:
    """Whether a line has a value: not empty, and not the template's ``<placeholder>``."""
    return bool(re.search(r"\w", _PLACEHOLDER.sub("", value)))


def missing_lines(body: str) -> tuple[str, ...]:
    """The labels of :data:`COST_LINES` that *body* does not give, outside code and
    comments; none when it says ``**Expected cost:** none: <reason>``."""
    shown = shown_text(body)
    for field in _FIELD.finditer(shown):
        none = _NONE.match(field.group("text").strip())
        if none and _says_something(none.group("reason")):
            return ()
    return tuple(
        label
        for label, line in _LINES.items()
        if not any(_says_something(m.group("value")) for m in line.finditer(shown))
    )


def _label_of(line: str) -> str:
    """Which of :data:`COST_LINES` *line* opens with, ``"field"`` for the field's own line,
    or ``""``."""
    if _FIELD.match(line):
        return "field"
    return next((label for label, p in _LINES.items() if p.match(line)), "")


def without_cost_lines(body: str) -> str:
    """*body* with its block of cost lines left empty, line for line: what they name (a
    billing page, a command) is no step.

    A block is a run of such lines, the field's line first and each label once, with
    nothing but blank lines, a table's rule and indented lines between them. It holds the
    field's line or at least three of the four: a step that only starts like one stays one,
    and no other line is ever emptied.

    >>> without_cost_lines("**Expected cost:** (estimates)\\n- **Noticed:** no, log in to see it\\n- Click Save")
    '\\n\\n- Click Save'
    >>> without_cost_lines("- Noticed: the alert is off, log in and click Save")
    '- Noticed: the alert is off, log in and click Save'
    """
    lines = lf(body).split("\n")
    out = list(lines)
    block: list[int] = []
    labels: set[str] = set()

    def close() -> None:
        if "field" in labels or len(labels) >= _ENOUGH:
            for i in block:
                out[i] = "</details>" if "</details>" in lines[i].lower() else ""
        block.clear()
        labels.clear()

    for i, line in enumerate(lines):
        if label := _label_of(line):
            if label == "field" or label in labels:
                close()
            block.append(i)
            labels.add(label)
        elif block and not _BETWEEN.match(line):
            close()
    close()
    return "\n".join(out)
