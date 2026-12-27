"""The manual-task body validator (ADR-024): what is wrong with one body, and what repairs it.

Pure: no I/O, no model, no network. :func:`check_task` returns :class:`Finding` rows (a
stable ``code``, a ``level``, a one-line ``message`` that says the fix, who can ``repair``
it); :func:`repair_task` applies only the repairs that need no judgement and no words from
anyone (``repair == "auto"``) and says what it left. A body is *filed* when a ``ref`` is
given (the issue exists, so its Run line can be named); without one it is a draft.

What is checked, by code:

- ``verify-missing``, ``verify-refused``, ``verify-prose-condition``: the ``**Verify:**``
  predicate is run unattended, so it must exist, be read-only, and *exit* non-zero when the
  task is not done (``` `cmd` prints `3` ``` exits 0 whatever it prints).
- ``vacuous-verify``: the Verify command cannot fail (:mod:`openloops.vacuous`): an
  error when it is certain (``df -h /tmp``, ``... | head``, ``... || true``, a grep over
  the issue's own text), a warning when it is likely (``grep -q allowed`` also matches
  ``"allowed": false``; a device listing that shows simulators). Also a warning for a check
  that reads comments, which cannot tell the person's answer from an agent's (ADR-015 §1).
  ``ol done`` and ``ol owed`` refuse to read such a check at either level (#400).
- ``run-line-missing``: a shell block, or a task done by hand with a Verify command
  (:func:`openloops.obligations.done_by_hand`), so ``ol runbook-issue`` should be the
  first line. A task with neither (a decision, a step nobody can check) gets no line:
  the runbook would have nothing to run and nothing to close it by.
- ``fence-untagged``: a command in a fence that names no language, so the runbook never
  sees it (:func:`openloops.obligations.untagged_command_fences`); the repair tags it
  ``bash``, and the Run it line follows.
- ``run-line-inline``: the runbook command sits inline on the Run it line (the older form),
  not alone in a fenced block the owner can copy in one tap; the repair moves it.
- ``command-inline``: the step says "run this" but the command is not in a shell block.
  Not reported on a decision's own fields and Options list, in a quoted, struck or
  history section (a heading opening with a word of ``HISTORY_WORDS``), on a run that is
  a noun or a state, one an agent or a machine does, an index entry, a place in an app or
  a step on a device (#345).
- ``not-runnable``: ``ol runbook-issue`` would refuse the command the body hands out (a
  **Run it:** line over inline code only, a placeholder in a block, a step the risk floor
  refuses, a Verify that writes; :func:`openloops.obligations.not_runnable`). Only under
  a Run it line, which promises the run.
- ``goes-on``: a command block goes on after a command in it that failed, so a batch leaves
  the task out (:mod:`openloops.block_failures`). It says how to write the block instead.
  It does not find every such block, and looks only under a Run it line.
- ``browser-prompt-missing`` / ``browser-prompt-unsafe``: browser steps in a list item or
  the Ask line need a ``**Browser prompt:**`` for Claude in Chrome, with stop rules; the
  escape hatch is ``**Browser prompt:** none: <reason>``. Blocking (an error) only when a
  step holds a *console* URL; otherwise a warning, because a phone, a webcam or a decision
  text that says "button" is not browser work.
- ``run-line-inline``: the runbook command sits inline on the Run it line (the older
  form), not alone in a ``text`` block the owner can copy in one tap.
- ``expected-cost-missing``: the Ask or a step in a list asks to rotate, revoke, purge or
  harden something, and the body lacks one of the four lines that say what is at stake
  (:mod:`openloops.security_chore`). Always a warning: it never stops a filing. The escape
  hatch is ``**Expected cost:** none: <reason>``. The four lines themselves are no steps:
  no check here reads an ask in them.
- ``marker-not-last``, ``labels-differ`` (auto when the body gives a label the issue
  lacks: ``closer.repair_body`` adds it, and takes ``do/run`` off when the body gives
  ``do/hands``; any other task label the body does not give is the owner's to keep or
  remove).

Repairs are additive (every old line survives except a stale ``**Run it:**`` section:
its field line, its ``text`` block holding only the runbook command, its fallback line)
and idempotent. The drafted Browser prompt hands the issue's own step lines verbatim to Claude
in Chrome inside fixed guard rails; no model writes it. The lists that drive detection are
module data (``CONSOLE_HOSTS``, ``UI_VERBS`` ...): a miss is one entry and one test row.

>>> body = "**Ask:** x\\n**Verify:** `echo 3` prints `3`"
>>> [f.code for f in check_task(body)]
['verify-prose-condition']
>>> repair_task("```bash\\nls\\n```\\n**Verify:** `test -f x`", "a/b#1").applied
('run-line-missing',)
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from typing import Literal

from openloops.browser_ask import browser_ask
from openloops.browser_prompt import STOP_RULES, render_prompt
from openloops.browser_text import (
    CODE_SPAN as _CODE_SPAN,
    CONSOLE_NAMES,
    DEVICE_WORDS,
    EVIDENCE_URLS,
    FENCE_LINE as _FENCE_LINE,
    NEGATED as _NEGATED,
    SHELL as _SHELL,
    URL as _URL,
    block_end as _block_end,
    fence_for as _fence_for,
    fence_left_open as _fence_left_open,
    fence_mask,
    has_stop_rule,
    is_console_url as _is_console_url,
    lf as _lf,
    prompt_field as _browser_prompt,
    prompt_line as _prompt_line,
    prose_lines as _prose_lines,
)
from openloops.security_chore import chore_of, missing_lines, without_cost_lines

__all__ = [
    "AUTO_REPAIRS",
    "BrowserStep",
    "Finding",
    "Repair",
    "browser_prompt_draft",
    "browser_steps",
    "check_task",
    "repair_task",
]

# ----------------------------------------------------------------------------- data

UI_VERBS = (
    "click", "tap", "tick", "toggle", "log in", "login", "sign in", "sign up", "enrol",
    "enroll", "go to", "navigate to", "fill in", "fill out", "create an app",
    "create an account", "create an api key", "create a token", "generate a token",
    "generate an api key", "open the",
)  # fmt: skip
UI_NOUNS = (
    "button", "tab", "menu", "dropdown", "checkbox", "toggle", "field", "page",
    "settings", "dashboard", "console", "sidebar", "form",
)  # fmt: skip
_AGENT_SUBJECT = re.compile(
    r"^\W*(?:an agent|the agent|i|we|claude|a session|the session)\b", re.IGNORECASE
)
_TERMINAL = re.compile(r"\b(terminal|shell|command line|cli)\b", re.IGNORECASE)
_COMMENT_DONE = re.compile(r"\bcomment\b[^.\n]*\bdone\b", re.IGNORECASE)

#: Words that, right after a Verify code span, make the answer a printed value.
_PROSE_CONDITION = re.compile(
    r"^\s*(?:(?:prints?|returns?|outputs?|shows?|lists?|gives?|reports?|says?|"
    r"equals?|contains?|at least|more than|less than|should (?:be|print|show))\b"
    r"|(?:==|=)(?=\s|$))",
    re.IGNORECASE,
)
#: A bare "is"/"are" after the span is often ordinary prose: a warning, not an error.
_PROSE_BARE = re.compile(r"^\s*(?:is|are)\b", re.IGNORECASE)
#: A step that handles a secret or a payment: the drafted prompt hands it over, never runs it.
_SECRET_STEP = re.compile(
    r"\b(?:password|2fa|two-factor|code|token|key|secret|card|pay\w*|purchase|captcha|sign[ -]?in)\b",
    re.IGNORECASE,
)
#: A line that points at evidence rather than asking for a step.
_EVIDENCE_LABEL = re.compile(
    r"^\W*(?:verify|evidence|see|source|sources|reference|ref)\b", re.IGNORECASE
)
#: The marker alone on its own line (the only form that counts).
_MARKER_LINE = re.compile(r"^\s*<!--\s*needs-human\s*-->\s*$")
_MARKER = "<!-- needs-human -->"
_MARKER_RE = re.compile(r"<!--\s*needs-human\s*-->")
_LIST_ITEM = re.compile(
    r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+(?:\[[ xX]\][ \t]+)?(?P<text>\S.*)$"
)
_ASK = re.compile(r"^[ \t]*\*\*Ask:\*\*[ \t]*(?P<text>.*)$", re.IGNORECASE)
#: The verbs that ask someone to run inline code (``command-inline``); ``re-run`` and
#: ``rerun`` count too.
RUN_VERBS = ("run", "paste", "execute", "type")
#: A word right before the verb that makes it a noun: "a run", "its other run", "a dry
#: run `x`" (#345). Whatever else comes before it (a line start, "then", "On the Mac")
#: leaves it a verb: missing an ask costs more than one extra warning.
#: Words that also open a clause ("first run", "after that run") are not in it.
NOUN_MARKERS = (
    "a", "an", "the", "its", "their", "his", "her", "our", "your", "my", "each",
    "every", "another", "other", "same", "dry", "test", "print", "ci", "full",
    "previous", "background", "nightly", "second",
)  # fmt: skip
#: ... but a place is no noun's marker where it opens the sentence or ends the clause before
#: the ask, and the code follows the verb: "while we run `a` in the background run `b`"
#: (not "in the background run of `make`", nor "we will in the background run `b`").
_IN_BACKGROUND = re.compile(
    r"(?:(?:^|[.!?;]\s)\W*|\b(?:if|when|while|once|after|before|until)\b[^,;.!?]*)"
    r"\b(?P<place>in\s+the\s+background)\s+$",
    re.IGNORECASE,
)
#: A word right before the verb that makes it a state, not an ask: "has run",
#: "at run time", "was run". ``have`` after ``you`` is still the owner's ask ("once you
#: have run `x`"; "you had run" tells the past), and ``not`` only after an auxiliary (#353):
#: "has not run" is a state, "why not run `x`" an ask.
NOT_AN_ASK_BEFORE = ("has", "have", "had", "be", "been", "was", "were", "at")
#: The auxiliaries and modals that make ``not`` + verb a state or a prohibition ("has
#: not run", "must not run"); their ``n't`` forms count the same ("hasn't run").
NOT_AFTER = (
    "has", "have", "had", "was", "were", "is", "are", "do", "does", "did",
    "will", "would", "should", "shall", "must", "can", "could", "may", "might",
)  # fmt: skip
#: ``n't`` forms whose stem is not the auxiliary itself.
_NT_STEMS = {"won't": "will", "can't": "can", "shan't": "shall"}
#: Before ``<verb> of``, these make the verb a noun as well (#353): "the last run of
#: `x` took 3 min", "no run of `pytest` has passed". Without ``of`` they open a clause.
NOUN_BEFORE_OF = ("last", "first", "that", "this", "no")
#: A verb followed by these words is no ask to run code ("run out of"); ``of`` only after
#: ``type`` ("type of"), since "a run of `tests/x.py`" is one.
NOT_AN_ASK_AFTER = ("'s", "out")
#: Read with code spans masked, so a word inside the code is not the verb; the gap to the
#: code may hold a ``.`` that ends no sentence (``~/.config``).
_INLINE_RUN = re.compile(
    rf"(?<![\w'-])(?P<verb>(?:re-?)?(?:{'|'.join(RUN_VERBS)}))\b"
    rf"(?!{'|'.join(map(re.escape, (NOT_AN_ASK_AFTER[0], *(' ' + w for w in NOT_AN_ASK_AFTER[1:]))))}\b)"
    r"(?<!type(?= of\b))"
    r"(?:[^\n`.!?]|\b(?:e\.g|i\.e|vs)\.|\betc\.(?!\s+(?-i:[A-Z]))|[.!?](?!\s|$)){0,60}`[^`\n]+`",
    re.IGNORECASE,
)
# What ``command-inline`` does not count (#345): the owner has no command to run there.
#: The fields of a decision: their own lines (and the list under Options) are answered,
#: then an agent acts; the rest of the body, a Recommendation's steps included, is read.
DECISION_FIELDS = (
    "Options", "Options now", "Recommendation", "Default", "Default if no answer",
)  # fmt: skip
_DECISION_FIELD = re.compile(
    rf"^[ \t]*(?:[-*+][ \t]+)?\*\*(?P<field>{'|'.join(map(re.escape, DECISION_FIELDS))})\s*:?\*\*",
    re.IGNORECASE,
)
_LIST_LINE = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+")
#: A heading: ``#`` with its level, or a bold-only line (level 7, the lowest).
_HEADING = re.compile(
    r"^[ \t]*(?:(?P<hashes>#{1,6})[ \t]+(?P<h>.+)|\*\*(?P<b>[^*\n]+)\*\*[ \t]*:?[ \t]*)$"
)
#: A heading that opens with one of these keeps a record (until a heading of its level
#: or higher): "## History", "**Previous ask:**". A word later in it does not count
#: ("## Current ask (supersedes the earlier one)").
HISTORY_WORDS = (
    "history", "previous", "earlier", "old ask", "original ask", "superseded",
    "what was tried", "changelog",
)  # fmt: skip
# a plural counts too: "## Old asks" (#353)
_HISTORY = re.compile(rf"(?:{'|'.join(map(re.escape, HISTORY_WORDS))})s?\b")
#: Who, as the verb's own subject, runs the command instead of the owner ("the agent
#: will run `x`"); ``I`` only as a capital.
AGENT_NAMES = (
    "agent", "agents", "claude", "the session", "this session", "bot",
    "worker", "lane", "we", "ci", "cron", "hook", "job", "workflow",
)  # fmt: skip
#: The words allowed between the agent and the verb ("we can then run"); ``then`` only
#: after one of the others ("open a session then run" is the owner's).
AGENT_MODALS = (
    "will",
    "would",
    "can",
    "could",
    "should",
    "must",
    "also",
    "just",
    "now",
    "later",
    "'ll",
    "'d",
)
_AGENT_RUNS = re.compile(
    rf"(?:\b(?i:{'|'.join(map(re.escape, AGENT_NAMES))})|\bI)"
    rf"(?:\s*(?i:{'|'.join(map(re.escape, AGENT_MODALS))})(?:\s+then)?)*\s+$"
    # a pronoun cannot be the object of the owner's verb, so ``then`` may follow it
    # directly: "we then run `x`" (#353)
    r"|(?:\b(?i:we)|\bI)\s+then\s+$"
)
_AGENT_NAMED = re.compile(rf"\b(?:(?i:{'|'.join(map(re.escape, AGENT_NAMES))})|I)\b")
#: A line that is an index entry: it opens with another issue (``owner/repo#N``, an
#: issue URL, in a list item, a link or bold). A bare ``#2`` is a step number.
_ISSUE_ENTRY = re.compile(
    r"^[ \t]*(?:(?:[-*+]|\d+[.)])[ \t]+)?(?:\[[ xX]\][ \t]+)?(?:\*\*|\[)?"
    r"(?:[\w-]+/[\w.-]+#\d+\b|https?://github\.com/[^/\s]+/[^/\s]+/(?:issues|pull)/\d+)"
)
#: Inline code that names a place in an app (``Settings > Privacy``): capitalised words
#: joined by ``>``, ``→`` or ``›``, and no shell character.
_UI_PATH = re.compile(r"`[A-Z][\w '&-]*(?:\s(?:>|→|›)\s[A-Z][\w '&-]*)+`")
#: Device words for inline code (``DEVICE_WORDS`` less the ones a command line says too).
INLINE_DEVICE_WORDS = tuple(
    w.strip() for w in DEVICE_WORDS if w.strip() not in ("listen", "mic")
)
#: A step done on a device, said before the verb in its sentence ("on the iPhone, type").
_ON_DEVICE = re.compile(
    rf"\b(?:on|in|from|with)\s+(?:the|your|an?|this)\s+(?:{'|'.join(map(re.escape, INLINE_DEVICE_WORDS))})\b",
    re.IGNORECASE,
)

Level = Literal["error", "warning"]
Who = Literal["auto", "author", ""]
#: What :func:`repair_task` may do with no judgement and no words from anyone.
AUTO_REPAIRS = frozenset(
    {"run-line-missing", "run-line-inline", "marker-not-last", "browser-prompt-unsafe",
     "browser-prompt-missing", "labels-differ", "fence-untagged"}
)  # fmt: skip


@dataclass(frozen=True)
class Finding:
    """One thing wrong with a body. ``repair`` says who can fix it: ``auto``
    (:func:`repair_task`), ``author`` (only a writer), ``""`` (nothing to do here)."""

    code: str
    level: Level
    message: str
    repair: Who = ""
    evidence: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, object]:
        """The finding as a flat JSON-ready dict."""
        return {
            "code": self.code,
            "level": self.level,
            "message": self.message,
            "repair": self.repair,
            "evidence": list(self.evidence),
        }


@dataclass(frozen=True)
class BrowserStep:
    """A line that asks for work in a web console: ``url`` its first console URL (``""``
    for none), ``console`` whether it has one, ``source`` ``"ask"`` or ``"list"``."""

    text: str
    url: str = ""
    console: bool = False
    source: str = "list"
    line: int = 0


@dataclass(frozen=True)
class Repair:
    """The outcome of :func:`repair_task`: the new ``body``, the codes ``applied`` and the
    error/warning codes ``left`` for a writer."""

    body: str
    applied: tuple[str, ...] = ()
    left: tuple[str, ...] = ()


# ------------------------------------------------------------------------- helpers


def marker_lines(lines: list[str]) -> list[int]:
    """Indexes of the marker alone on its own line, outside fenced code."""
    mask = fence_mask(lines)
    return [i for i, ln in enumerate(lines) if not mask[i] and _MARKER_LINE.match(ln)]


def _ev(*lines: str) -> tuple[str, ...]:
    return tuple(ln.strip()[:120] for ln in lines if ln.strip())[:3]


def _step_of(text: str, source: str, line: int) -> BrowserStep | None:
    if _EVIDENCE_LABEL.match(text):
        return None
    text = _CODE_SPAN.sub(" ", text)  # a URL in a code span is quoted, not a step
    low = text.lower()
    if _NEGATED.search(text) or _AGENT_SUBJECT.match(text):
        return None
    if any(w in low for w in DEVICE_WORDS):
        return None
    urls = [u.rstrip(".,;:") for u in _URL.findall(text)]
    consoles = [u for u in urls if _is_console_url(u)]
    verb = any(v in low for v in UI_VERBS)
    if consoles and verb:
        return BrowserStep(text.strip(), consoles[0], True, source, line)
    others = [u for u in urls if not EVIDENCE_URLS.match(u)]
    thing = (
        any(n in low for n in CONSOLE_NAMES)
        or any(re.search(rf"\b{n}\b", low) for n in UI_NOUNS)
        or bool(others)
    )
    if verb and thing:
        return BrowserStep(
            text.strip(), others[0] if others else "", False, source, line
        )
    return None


def browser_steps(body: str) -> tuple[BrowserStep, ...]:
    """The lines of *body* that ask for work in a web console: list items and the Ask line,
    outside code and ``<details>``, minus negated lines, the agent's own steps and device
    steps.

    >>> s = browser_steps("**Ask:** x\\n1. Go to https://dash.cloudflare.com/profile and click Save")
    >>> [(x.console, x.url) for x in s]
    [(True, 'https://dash.cloudflare.com/profile')]
    >>> browser_steps("- Tap the button on your iPhone")
    ()
    """
    steps = []
    for i, line in _prose_lines(without_cost_lines(body)):
        ask = _ASK.match(line)
        item = _LIST_ITEM.match(line)
        text = ask.group("text") if ask else item.group("text") if item else ""
        if text and (step := _step_of(text, "ask" if ask else "list", i)):
            steps.append(step)
    return tuple(steps)


def _verify_findings(body: str, ref: str | None = None) -> list[Finding]:
    from openloops.obligations import TWO_COMMANDS, names_two_commands, parse_verify
    from openloops.predicate_safety import write_effect
    from openloops.vacuous import cannot_fail

    command, text = parse_verify(body)
    if not text:
        return [Finding("verify-missing", "error", "no **Verify:** field", "author")]
    out = []
    if names_two_commands(command, text):
        out.append(
            Finding(
                "verify-two-commands",
                "error",
                f"{TWO_COMMANDS}: running one would answer for both, so none is run",
                "author",
                _ev(text),
            )
        )
    if command and (effect := write_effect(command)):
        out.append(
            Finding(
                "verify-refused",
                "error",
                f"the Verify command is refused as a check: {effect}",
                "author",
                _ev(text),
            )
        )
    span = re.search(r"`([^`]+)`", text)
    after = text[span.end() :] if span else ""
    strong = bool(_PROSE_CONDITION.match(after))
    if command and span and (strong or _PROSE_BARE.match(after)):
        out.append(
            Finding(
                "verify-prose-condition",
                "error" if strong else "warning",
                "the Verify's answer is in prose, and the command exits 0 whatever it prints: "
                'make the command fail when not done, e.g. test "$(CMD)" = VALUE or CMD | grep -qx VALUE',
                "author",
                _ev(text),
            )
        )
    prose_error = any(
        f.code == "verify-prose-condition" and f.level == "error" for f in out
    )
    if command and not prose_error and (vacuity := cannot_fail(command, ref=ref)):
        # One fault said once: a prose answer already says the command cannot fail.
        out.append(
            Finding(
                "vacuous-verify",
                vacuity.level,
                f"Verify: {vacuity.fault}, so a pass would not count and the task "
                f"stays open: {vacuity.reason}",
                "author",
                _ev(text),
            )
        )
    return out


def _run_line_findings(body: str, ref: str | None) -> list[Finding]:
    from openloops.obligations import (
        run_line_inline,
        run_line_missing,
        untagged_command_fences,
    )

    if untagged_command_fences(body):
        return [
            Finding(
                "fence-untagged",
                "error",
                "a command in a fence with no language: ol runbook-issue only runs a "
                "```bash block" + (f" (ol task-lint {ref} --fix)" if ref else ""),
                "auto",
            )
        ]
    if ref and run_line_missing(body, ref):
        return [
            Finding(
                "run-line-missing",
                "error",
                f"no **Run it:** line (ol task-lint {ref} --fix, or ol run-line-fix {ref})",
                "auto",
            )
        ]
    if ref and run_line_inline(body):
        return [
            Finding(
                "run-line-inline",
                "warning",
                f"the Run it command is inline, not alone in a block to copy (ol task-lint {ref} --fix)",
                "auto",
            )
        ]
    return []


def _runnable_findings(body: str) -> list[Finding]:
    from openloops.obligations import has_run_line, not_runnable

    # only a Run it line promises a run; a raw block handed over is not checked here
    problems = not_runnable(body) if has_run_line(body) else []
    if not problems:
        return []
    return [
        Finding(
            "not-runnable",
            "error",
            f"not runnable yet: {'; '.join(problems)}",
            "author",
        )
    ]


def _goes_on_findings(body: str) -> list[Finding]:
    from openloops.block_failures import goes_on_text
    from openloops.obligations import command_blocks, has_run_line

    if not has_run_line(body):
        return []
    marks = [goes_on_text(block) for block in command_blocks(body)]
    return [
        Finding("goes-on", "warning", f"s{n} {mark}", "author")
        for n, mark in enumerate(marks, 1)
        if mark
    ]


def _current_lines(body: str) -> list[str]:
    """The prose lines that may ask something now: not quoted (``>``), not under a
    heading that keeps a record (:data:`HISTORY_WORDS`, until a heading of its level or
    higher), not a decision field's own line or the Options list under it; struck text
    (``~~...~~``) is removed."""
    out: list[str] = []
    record_level = 0  # 0: not in a record
    in_decision = False
    for _, line in _prose_lines(without_cost_lines(body)):
        if not record_level and (field := _DECISION_FIELD.match(line)):
            # an Options list is the choices; a Recommendation's steps are still asks
            in_decision = field.group("field").lower().startswith("options")
            continue
        heading = _HEADING.match(line)
        if heading:
            level = len(heading.group("hashes") or "") or 7
            if record_level and level <= record_level:
                record_level = 0
            title = (
                (heading.group("h") or heading.group("b") or "").strip(" *:#").lower()
            )
            if not record_level and _HISTORY.match(title):
                record_level = level
            in_decision = False
            continue
        if record_level:
            continue
        if in_decision and _LIST_LINE.match(line):
            continue
        in_decision = False
        text = re.sub(r"~~.*?~~", "", line)
        if _LIST_LINE.sub("", text).lstrip().startswith(">"):
            continue
        out.append(text)
    return out


#: The text between an agent's verb and the next one when that next verb has the same
#: doer: no sentence ends, and the verb follows ``and``/a comma (``then`` after them, or
#: after at most one object word: "run it then paste"); "and you then" is a new doer.
#: A ``.``, ``!`` or ``?`` before a lowercase letter, a digit or ``_`` is inside a word
#: ("tests.sh", "setup.py", "v1.2") and ends no sentence (#364); before anything else (a
#: space, a capital, a closing ``**``, ``)`` or quote) it ends one, as it did.
_IN_WORD = r"[.!?](?=(?-i:[a-z0-9_]))"
_NOT_END = rf"(?:[^.!?;]|{_IN_WORD})"
_WORD_CHAR = rf"(?:[^.!?;,\s]|{_IN_WORD})"
# The space between the first word and the object word is not optional: with nothing
# between them, a long run without a space was split at each of its characters.
_SAME_DOER = re.compile(
    rf"^(?:{_NOT_END}*(?:,|\band)\s+(?:then\s+)?"
    rf"|{_WORD_CHAR}*(?:\s+(?:{_WORD_CHAR}+\s+)?)?then\s+)$",
    re.IGNORECASE,
)
#: The agent's command is said to fail: what follows is no longer the agent's ("we will
#: run `a` and it will fail, then run `b`"). Any other remark on it changes nothing.
_AGENT_FAILS = re.compile(
    r"\b(?:and|but)\s+(?:it|this|that|they)"
    r"(?:(?:\s+(?:will|may|might|could|can|should)|['\u2019]ll)?\s+(?:fail|break|stop|crash)"
    r"|\s+(?:won['\u2019]t|will\s+not|may\s+not|might\s+not)\s+(?:pass|work|finish))"
    r"(?:s|es|ed)?(?=\s*(?:,|$|then\b))",  # "will stop the old server" is no failure
    re.IGNORECASE,
)
#: Right after the code: the command is the reader's, whoever acted before ("run `b`
#: yourself", "run `b` on tw yourself"; not "run `b`, so you need not do it yourself").
_YOURSELF = re.compile(
    r"\s+(?:(?!(?:and|or|so|you|unless|to|not|than|of|without)\b)\w+\s+){0,2}yourself\b",
    re.IGNORECASE,
)
#: An open subordinate clause: the agent's verb in it does not make the main clause the
#: agent's ("if we run `a` and it fails, run `b`").
_SUBORDINATE = re.compile(
    r"\b(?:if|when|whenever|once|after|before|until|unless|while|as soon as)\b[^,;.!?]*$",
    re.IGNORECASE,
)


def _place_before_ask(before: str) -> bool:
    """Whether *before*, the text up to a verb, ends in an "in the background" that says
    where, with no agent for the verb's subject."""
    place = _IN_BACKGROUND.search(before)
    return bool(place) and not _AGENT_RUNS.search(before[: place.start("place")])


def _agent_failed(gap: str) -> bool:
    """Whether *gap*, the text after an agent's command, says that it fails and names no
    agent again for what follows ("and it will fail, then we'll fix it and run `b`")."""
    failed = _AGENT_FAILS.search(gap)
    return bool(failed) and not _AGENT_NAMED.search(gap, failed.end())


def _owner_runs(line: str) -> bool:
    """Whether some inline command on *line* is the owner's to run (#345): its verb is no
    noun, its subject is no agent, the line is no index entry, the code is no place in an
    app, and its sentence does not put the step on a device before the verb."""
    if "Verify" in line or _ISSUE_ENTRY.match(line):
        return False
    masked = _CODE_SPAN.sub(lambda m: "`" + "x" * (len(m.group(0)) - 2) + "`", line)
    # each verb is tried in turn: a skipped one must not swallow a later ask in its gap
    pos, agent_end = 0, -1
    while match := _INLINE_RUN.search(masked, pos):
        pos = match.start("verb") + 1
        before = masked[max(0, match.start("verb") - 200) : match.start("verb")]
        # a verb joined to an agent's ("we will run it and paste `x`") is the agent's too;
        # a new subject ("and you run `x`") or a new sentence ends that
        gap = masked[agent_end : match.start("verb")] if agent_end >= 0 else ""
        if (
            _SAME_DOER.search(gap)
            and not _agent_failed(gap)
            and not _YOURSELF.match(masked, match.end())
        ):
            agent_end = match.end("verb")
            continue
        agent_end = -1
        words = [
            w.lower()
            for w in re.findall(r"[\w']+", before[-80:].replace("\u2019", "'"))
        ]
        prev = words[-1] if words and re.search(r"[\w'][ \t]+$", before) else ""
        prev2 = words[-2] if len(words) > 1 else ""
        after = masked[match.end("verb") : match.end("verb") + 4].lower()
        stem = _NT_STEMS.get(prev, prev[:-3] if prev.endswith("n't") else "")
        if (
            (
                prev in NOUN_MARKERS
                and not (after.startswith(" `") and _place_before_ask(before))
            )
            or (prev in NOT_AN_ASK_BEFORE and not (prev == "have" and prev2 == "you"))
            or (prev == "not" and prev2 in NOT_AFTER)
            or stem in NOT_AFTER
            or (prev in NOUN_BEFORE_OF and after == " of ")
        ):
            continue
        sentence = re.split(r"[.!?;]\s+", before)[-1]
        code = line[masked.rindex("`", 0, match.end() - 1) : match.end()]
        if _AGENT_RUNS.search(before.replace("\u2019", "'")):
            if not _SUBORDINATE.search(sentence):
                agent_end = match.end("verb")
            continue
        if _ON_DEVICE.search(sentence) or _UI_PATH.fullmatch(code):
            continue
        return True
    return False


def asks_inline_command(body: str) -> bool:
    """Whether *body* asks its reader to run a command that is not in a shell block
    (the ``command-inline`` finding).

    >>> asks_inline_command("Run `x set --to 3` on the server."), asks_inline_command("Click Save.")
    (True, False)
    """
    return bool(_inline_findings(body))


def _inline_findings(body: str) -> list[Finding]:
    from openloops.obligations import command_blocks

    if command_blocks(body):
        return []
    hits = [ln for ln in _current_lines(body) if _owner_runs(ln)]
    if not hits:
        return []
    return [
        Finding(
            "command-inline",
            "warning",
            "the step says to run a command that is not in a ```bash block, so no Run line can exist: put it in one",
            "author",
            _ev(*hits),
        )
    ]


def _has_console(steps: Iterable[BrowserStep]) -> bool:
    return any(s.console for s in steps)


def _browser_findings(body: str, ref: str | None) -> list[Finding]:
    state, prompt, _ = _browser_prompt(body)
    steps = browser_steps(body)
    out = []
    if not steps and state in ("absent", "empty"):
        read = browser_ask(without_cost_lines(body), place="issue")
        if (
            read.decision == "ask"
        ):  # a warning: a hook that denies on errors keeps its reach
            out.append(
                Finding(
                    "browser-prompt-missing",
                    "warning",
                    "browser steps but no **Browser prompt:** block for Claude in Chrome "
                    "(or `**Browser prompt:** none: <reason>`)",
                    "author",
                    _ev(*(s.text for s in read.steps)),
                )
            )
    if steps and state in ("absent", "empty"):
        console = _has_console(steps)
        left_open = _fence_left_open(_lf(body).split("\n"))
        auto = (
            bool(ref) and console and not left_open and bool(browser_prompt_draft(body))
        )
        out.append(
            Finding(
                "browser-prompt-missing",
                "error" if console else "warning",
                "browser steps but no **Browser prompt:** block for Claude in Chrome "
                "(or `**Browser prompt:** none: <reason>`)"
                + ("; a code block above is never closed" if left_open else ""),
                "auto" if auto else "author",
                _ev(*(s.text for s in steps)),
            )
        )
    if state == "present":
        if not re.search(r"https://", prompt):
            out.append(
                Finding("browser-prompt-unsafe", "error",
                        "the Browser prompt names no https:// URL to start from", "author")
            )  # fmt: skip
        if _find_credentials(prompt):
            out.append(
                Finding("browser-prompt-unsafe", "error",
                        "the Browser prompt holds something shaped like a credential", "author")
            )  # fmt: skip
        if not has_stop_rule(prompt):
            out.append(
                Finding("browser-prompt-unsafe", "error",
                        "the Browser prompt has no stop rule (password, 2FA code, security key, payment)", "auto")
            )  # fmt: skip
    return out


def _find_credentials(text: str) -> bool:
    from openloops.egress import find_credentials

    return bool(find_credentials(text))


def _marker_findings(body: str) -> list[Finding]:
    lines = _lf(body).split("\n")
    at = marker_lines(lines)
    last = max((i for i, ln in enumerate(lines) if ln.strip()), default=-1)
    if at and last not in at:
        return [
            Finding(
                "marker-not-last",
                "warning",
                f"{_MARKER} must be the last line",
                "auto",
                _ev(lines[last]),
            )
        ]
    return []


def _label_findings(body: str, labels: Iterable[str]) -> list[Finding]:
    from openloops.task_body import GIVES_WAY_TO, LABELS, labels_of, parse_task_body

    expected = set(labels_of(parse_task_body(_lf(body))))
    actual = {lab for lab in (str(x).casefold() for x in labels) if lab in LABELS}
    if expected == actual:
        return []
    held = {n for n, other in GIVES_WAY_TO.items() if other in actual - expected}
    swap = any(n in actual and o in expected for n, o in GIVES_WAY_TO.items())
    return [
        Finding(
            "labels-differ",
            "warning",
            "labels the body gives that it lacks: "
            f"{', '.join(sorted(expected - actual)) or 'none'}; labels it has that the "
            f"body does not give: {', '.join(sorted(actual - expected)) or 'none'}",
            # closer.repair_body adds the missing ones and takes do/run off for do/hands;
            # any other extra one may be the owner's
            "auto" if expected - actual - held or swap else "author",
        )
    ]


#: A date as people write one: ``2027-01-15``, ``15/1``, ``15 January``, ``Jan 15th``.
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_A_DATE = (
    rf"(?<!\d)(?:\d{{4}}-\d\d?-\d\d?|\d\d?[/.]\d\d?(?:[/.]\d{{2,4}})?"
    rf"|\d\d?(?:st|nd|rd|th)?[ ]{_MONTH}|{_MONTH}[ ]\d\d?(?:st|nd|rd|th)?)(?!\w)"
)
#: A deadline written another way than ``**Due:**`` at the start of its own line. One that
#: says there is none ("Deadline: none; valid to 2027-03-18") is no deadline.
_DUE_LIKE = re.compile(
    r"^[ ]{0,3}(?:(?:[-*+>]|\d+[.)]|#{1,6}|\[[ xX]\])[ \t]+)*[*_]{0,3}"
    r"(?:due(?: date| by)?|deadline)\b(?:[ ]?[*_]{0,3}:|(?=[*_ ]{1,5}\d{4}-))[*_]{0,3}"
    rf"(?![ \t]*(?:none|no|n/a|not)\b)[^\n]*?{_A_DATE}[^\n]*$",
    re.IGNORECASE | re.MULTILINE | re.ASCII,
)
_ISO_DATE = re.compile(r"(?<![\d-])\d{4}-\d{2}-\d{2}(?![\d-])", re.ASCII)


def _due_findings(body: str) -> list[Finding]:
    """A deadline no reader can use, so nothing would rank by it, or more than one."""
    from openloops.task_body import due_date, due_lines, shown_text

    lines = due_lines(body)
    if not lines:
        if not _DUE_LIKE.search(body):
            return []
        if not (like := _DUE_LIKE.search(shown_text(body))):
            return []
        message = "a deadline is read only from its own line, **Due:** YYYY-MM-DD"
        return [
            Finding(
                "due-unreadable",
                "warning",
                message,
                "author",
                _ev(body[like.start() : like.end()]),
            )
        ]
    if not due_date(lines[0]):
        message = "the **Due:** line does not open with a date written YYYY-MM-DD"
        return [Finding("due-unreadable", "warning", message, "author", _ev(lines[0]))]
    shown = [shown_text(line) for line in lines]  # a date in a comment is not shown
    if len({d for line in shown for d in _ISO_DATE.findall(line)}) > 1:
        message = "more than one date on **Due:**; the first is the one that is read"
        found = _ev(" / ".join(lines))
        return [Finding("due-ambiguous", "warning", message, "author", found)]
    return []


#: A step already ticked off.
_TICKED = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+\[[xX]\]")


def _cost_findings(body: str) -> list[Finding]:
    """A security chore asked with no word on what is at stake."""
    asked = []
    for line in _current_lines(body):
        step = _ASK.match(line) or _LIST_ITEM.match(line)
        if not step or _TICKED.match(line):
            continue
        text = step.group("text")
        if _AGENT_SUBJECT.match(text) or _EVIDENCE_LABEL.match(text):
            continue
        if chore := chore_of(text):
            asked.append((chore, line))
    if not asked or not (missing := missing_lines(body)):
        return []
    return [
        Finding(
            "expected-cost-missing",
            "warning",
            f'"{asked[0][0]}" is asked without its expected cost; missing: '
            f"{', '.join(missing)} (one line each, as `**{missing[0]}:** ...`, or "
            "`**Expected cost:** none: <reason>`)",
            "author",
            _ev(*(line for _, line in asked)),
        )
    ]


def check_task(
    body: str, *, ref: str | None = None, labels: Iterable[str] | None = None
) -> tuple[Finding, ...]:
    """Everything wrong with one manual-task body. Pure.

    ``ref=None`` means a draft: the Run line cannot be checked yet. ``labels=None`` skips
    the label check.

    >>> [f.code for f in check_task("**Ask:** x")]
    ['verify-missing']
    >>> check_task("**Verify:** `test -f x`")
    ()
    >>> [f.code for f in check_task("```bash\\nls\\n```\\n**Verify:** `test -f x`", ref="a/b#1")]
    ['run-line-missing']
    """
    body = _lf(body)
    found = [
        *_verify_findings(body, ref),
        *_run_line_findings(body, ref),
        *_runnable_findings(body),
        *_goes_on_findings(body),
        *_inline_findings(body),
        *_browser_findings(body, ref),
        *_due_findings(body),
        *_cost_findings(body),
        *_marker_findings(body),
        *(_label_findings(body, labels) if labels is not None else []),
    ]
    if any(f.code == "not-runnable" for f in found):  # the same fault, said once
        found = [f for f in found if f.code != "command-inline"]
    return tuple(found)


# ------------------------------------------------------------------------- repair


def _draft_steps(body: str) -> list[BrowserStep]:
    """The list items of every list that holds a detected browser step (a flow's steps need
    not each name a button), minus terminal steps, "comment done" and steps that own a
    shell block."""
    lines = _lf(body).split("\n")
    hits = {s.line for s in browser_steps(body) if s.source == "list"}
    items = [
        (i, m.group("text"))
        for i, ln in _prose_lines(without_cost_lines(body))
        if (m := _LIST_ITEM.match(ln))
    ]
    groups, current, last = [], [], -1
    for i, text in items:
        gap = [ln for ln in lines[last + 1 : i] if ln.strip()] if last >= 0 else []
        if current and gap:
            groups.append(current)
            current = []
        current.append((i, text))
        last = i
    if current:
        groups.append(current)
    chosen = []
    for group in groups:
        if not any(i in hits for i, _ in group):
            continue
        for i, text in group:
            nxt = next((ln for ln in lines[i + 1 :] if ln.strip()), "")
            m = _FENCE_LINE.match(nxt)
            if (
                _TERMINAL.search(text)
                or _COMMENT_DONE.search(text)
                or _NEGATED.search(text)
                or _AGENT_SUBJECT.match(text)
                or (m and m.group("lang").lower() in _SHELL)
            ):
                continue
            chosen.append(BrowserStep(text.strip(), "", False, "list", i))
    return chosen


_DRAFT_HEADER = (
    "**Browser prompt:** (drafted from the steps above by `ol task-lint`; edit freely)"
)


def browser_prompt_draft(body: str, *, title: str = "") -> str:
    """A ``**Browser prompt:**`` field drafted from the body's own step lines, or ``""``
    when no step holds a console URL to start from (see :func:`_draft_block`).

    >>> d = browser_prompt_draft("**Ask:** make a page\\n1. Go to https://dash.cloudflare.com/profile and click Save")
    >>> "Start at: https://dash.cloudflare.com/profile" in d and "Stop and hand over" in d
    True
    >>> browser_prompt_draft("1. click the button")
    ''
    """
    block = _draft_block(body, title=title)
    return f"{_DRAFT_HEADER}\n\n{block}" if block else ""


def _draft_block(body: str, *, title: str = "") -> str:
    """The fenced prompt of :func:`browser_prompt_draft`, or ``""``. No model: the issue's
    own steps go in between fixed guard rails; a step that touches a secret or a payment is
    handed over to the person instead of being run."""
    body = _lf(body)
    all_steps = browser_steps(body)
    start = next((s.url for s in all_steps if s.console), "")
    if not start:
        return ""
    steps = _draft_steps(body) or [s for s in all_steps if s.source == "ask"]
    ask = next(
        (m.group("text").strip() for ln in body.split("\n") if (m := _ASK.match(ln))),
        "",
    )
    goal = (ask or title or "the task below").rstrip(".")
    prompt = render_prompt(
        goal,
        start,
        [
            f"Stop and hand over to me for: {s.text}"
            if _SECRET_STEP.search(s.text)
            else s.text
            for s in steps
        ],
    )
    fence = _fence_for(prompt)
    return f"{fence}text\n{prompt}\n{fence}"


def _insert_field(body: str, field: str) -> str:
    """*field* before the ``<details>`` block, else before the marker, else at the end;
    only lines outside fenced code are candidates."""
    lines = body.rstrip("\n").split("\n")
    mask = fence_mask(lines)
    at = next(
        (
            i
            for i, ln in enumerate(lines)
            if not mask[i] and ln.strip().lower().startswith("<details")
        ),
        None,
    )
    if at is None:
        at = next(iter(marker_lines(lines)), len(lines))
    head, tail = lines[:at], lines[at:]
    while head and not head[-1].strip():
        head.pop()
    parts = ["\n".join(head), field] if head else [field]
    return "\n\n".join(parts) + ("\n\n" + "\n".join(tail) if tail else "") + "\n"


def _fill_empty_field(body: str, block: str, at: int) -> str:
    """Put *block* under the empty ``**Browser prompt:**`` field on line *at*, keeping the
    field's own line (the repair is additive, and a second run sees a prompt)."""
    lines = _lf(body).split("\n")
    return "\n".join([*lines[: at + 1], "", *block.split("\n"), *lines[at + 1 :]])


def _add_stop_rules(body: str) -> str:
    """The stop rules as the last lines of the prompt's block, indented as the block is:
    under a list item, a line further left would end the item and the block with it."""
    lines = _lf(body).split("\n")
    field_at = _prompt_line(lines)
    if field_at is None:
        return body
    for j in range(field_at + 1, len(lines)):
        if m := _FENCE_LINE.match(lines[j]):
            close = _block_end(lines, j)
            if close is None:
                return body
            indent = lines[j][: m.start("fence")]
            rules = [indent + rule for rule in STOP_RULES.split("\n")]
            return "\n".join([*lines[:close], *rules, *lines[close:]])
    return body


def _marker_last(body: str) -> str:
    """The marker moved to the end: only a marker alone on its own line, outside fenced
    code, is the marker (one in a fence or an inline code span is text)."""
    lines = _lf(body).split("\n")
    drop = set(marker_lines(lines))
    kept = [ln for i, ln in enumerate(lines) if i not in drop]
    return "\n".join(kept).rstrip("\n") + "\n\n" + _MARKER + "\n"


def repair_task(
    body: str, ref: str, *, codes: Collection[str] = AUTO_REPAIRS, title: str = ""
) -> Repair:
    """*body* with every ``auto`` repair applied: the Run line put back, a drafted Browser
    prompt, stop rules appended to one that lacks them, the marker moved last. Additive
    and idempotent (a second run changes nothing); never touches the Verify, the Ask, a
    command or a label.

    >>> r = repair_task("```bash\\nls\\n```\\n**Verify:** `test -f x`\\n<!-- needs-human -->\\nmore", "a/b#1")
    >>> r.applied
    ('run-line-missing', 'marker-not-last')
    >>> repair_task(r.body, "a/b#1").body == r.body
    True
    """
    from openloops.obligations import with_run_line, with_shell_fences

    text = _lf(body)
    applied: list[str] = []

    def done(code: str, new: str) -> None:
        nonlocal text
        if new != text:
            text = new
            if code not in applied:
                applied.append(code)

    def has(code: str) -> bool:
        return code in codes and any(
            f.code == code and f.repair == "auto" for f in check_task(text, ref=ref)
        )

    if has("browser-prompt-unsafe"):
        done("browser-prompt-unsafe", _add_stop_rules(text))
    # With a block left open, a drafted prompt would land inside it: the author closes it.
    if has("browser-prompt-missing") and not _fence_left_open(text.split("\n")):
        state, _, at = _browser_prompt(text)
        if state == "empty":
            if block := _draft_block(text, title=title):
                done("browser-prompt-missing", _fill_empty_field(text, block, at))
        elif field := browser_prompt_draft(text, title=title):
            done("browser-prompt-missing", _insert_field(text, field))
    if has("fence-untagged"):
        done("fence-untagged", with_shell_fences(text))
    if has("run-line-missing"):
        done("run-line-missing", with_run_line(text, ref))
    if has("run-line-inline"):
        done("run-line-inline", with_run_line(text, ref, reformat=True))
    if has("marker-not-last"):
        done("marker-not-last", _marker_last(text))
    left = tuple(dict.fromkeys(f.code for f in check_task(text, ref=ref)))
    return Repair(text if applied else body, tuple(applied), left)
