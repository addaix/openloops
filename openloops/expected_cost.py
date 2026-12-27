"""The expected cost of a security chore: which asks need it, and what a body leaves out (ADR-024).

Asking a person to rotate a key, revoke a token, purge a history or harden a server spends
their time against something that may never happen. Whether that is worth it depends on four
things (:data:`COST_LINES`): how likely it is in a year, the worst loss and what caps it,
whether it would be noticed, and what acting now costs against acting only if it happens.
:func:`chore_of` finds such an ask in a line of a task, and :func:`missing_lines` names the
lines its body lacks; :mod:`openloops.task_lint` puts the two together as a warning. Whether
the numbers are right is the reader's to judge: only that they are there is checked here.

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

from openloops.browser_text import BP_NONE, URL
from openloops.task_body import shown_text

__all__ = ["CHORES", "COST_LINES", "chore_of", "missing_lines"]

#: The four lines, by their labels, in the order a body gives them.
COST_LINES = ("Chance in a year", "Worst loss", "Noticed", "Now or later")

_CREDENTIAL = (
    r"(?<![a-z])(?:api)?(?:key|token|secret|password|passphrase|credential|certificate|"
    r"cookie)s?(?![a-z])"
)
_LEAKED = r"\b(?:leaked|exposed|compromised)\b"
_KEPT = (
    r"\b(?:history|leak(?:s|ed)?|exposed|personal|private|sensitive|secrets?|"
    r"credentials?|tokens?|keys?|unreachable|refs?|commits?|transcripts?)\b"
)
#: Up to this far after the verb, in the same sentence, its object is looked for.
_OBJECT_WITHIN = r"(?:[^.!?;\n]|[.!?](?=\w)){0,80}?"
#: The verbs of a security chore, and what one must be about to count (``""``: anything).
#: "Rotate" and "purge" are said of pictures and caches too, and "hardening" is more often
#: the name of a piece of work ("after the runner hardening") than an ask.
CHORES = (
    (r"rotat(?:e|ing|ion)|re-?generat(?:e|ing)|re-?issu(?:e|ing)|roll",
     f"{_CREDENTIAL}|{_LEAKED}"),
    (r"revo(?:ke|king|cation)", ""),
    (r"purg(?:e|ing)|scrub(?:bing)?", _KEPT),
    (r"harden", ""),
    (r"delet(?:e|ing)|remov(?:e|ing)|replac(?:e|ing)",
     rf"\b(?:old|leaked|exposed|compromised)[ ](?:(?!(?:about|of|for|on|in|with)\b)[\w-]+[ ]){{0,2}}{_CREDENTIAL}"),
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
#: Right before the verb: the chore is what is *not* asked.
_NOT_ASKED = re.compile(
    r"\b(?:never|not|don['\u2019]t|no need to|instead of|without|rather than)\s+(?:\w+\s+)?$",
    re.IGNORECASE,
)

_FIELD = re.compile(
    r"^[ \t]*(?:[-*+][ \t]+)?\*\*Expected cost:\*\*[ \t]*(?P<text>[^\n]*)$",
    re.IGNORECASE | re.MULTILINE,
)
#: A line of the four, as a field, a list item or a table row, and what it says.
_LINES = {
    label: re.compile(
        rf"^[^\w\n]*{label}\b[^:|\n]{{0,40}}[:|](?P<value>[^\n]*)$",
        re.IGNORECASE | re.MULTILINE,
    )
    for label in COST_LINES
}


def chore_of(line: str) -> str:
    """The word that makes *line* ask for a security chore, as written, or ``""``.

    >>> chore_of("Approve the key rotation"), chore_of("Do not revoke the grant")
    ('key rotation', '')
    """
    line = URL.sub(" ", line)
    for pattern in (*_CHORES, _NOUN_FIRST):
        for match in pattern.finditer(line):
            if not _NOT_ASKED.search(line[: match.start()]):
                return match.group(0)
    return ""


def _says_something(value: str) -> bool:
    """Whether a line has a value: not empty, and not the template's ``<placeholder>``."""
    return bool(re.search(r"\w", re.sub(r"<[^>\n]*>", "", value)))


def missing_lines(body: str) -> tuple[str, ...]:
    """The labels of :data:`COST_LINES` that *body* does not give, outside code and
    comments; none when it says ``**Expected cost:** none: <reason>``."""
    shown = shown_text(body)
    for field in _FIELD.finditer(shown):
        said = field.group("text").strip()
        if BP_NONE.match(said) and _says_something(said.split(":", 1)[1]):
            return ()
    return tuple(
        label
        for label, line in _LINES.items()
        if not any(_says_something(m.group("value")) for m in line.finditer(shown))
    )
