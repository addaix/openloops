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
  ``"allowed": false``; a device listing that shows simulators). ``ol done`` and ``ol
  owed`` refuse to read such a check at either level (#400).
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
- ``browser-prompt-missing`` / ``browser-prompt-unsafe``: browser steps in a list item or
  the Ask line need a ``**Browser prompt:**`` for Claude in Chrome, with stop rules; the
  escape hatch is ``**Browser prompt:** none: <reason>``. Blocking (an error) only when a
  step holds a *console* URL; otherwise a warning, because a phone, a webcam or a decision
  text that says "button" is not browser work.
- ``run-line-inline``: the runbook command sits inline on the Run it line (the older
  form), not alone in a ``text`` block the owner can copy in one tap.
- ``marker-not-last``, ``labels-differ`` (auto when the body gives a label the issue
  lacks: ``closer.repair_body`` adds it; a task label the body does not give is the
  owner's to keep or remove).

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

#: Hosts whose pages are consoles: a step that opens one is browser work.
CONSOLE_HOSTS = frozenset(
    {
        "developer.apple.com",
        "appstoreconnect.apple.com",
        "console.cloud.google.com",
        "dash.cloudflare.com",
        "ap.www.namecheap.com",
        "dashboard.stripe.com",
        "platform.openai.com",
        "console.anthropic.com",
        "create.roblox.com",
        "api.slack.com",
        "console.aws.amazon.com",
        "portal.azure.com",
        "app.netlify.com",
        "play.google.com",
    }
)
#: A URL path segment that marks a page of settings, tokens or an account.
CONSOLE_PATHS = frozenset(
    {
        "settings", "account", "console", "dashboard", "admin", "billing", "manage",
        "tokens", "api-keys", "credentials", "developers",
    }
)  # fmt: skip
#: Console products named in words (a step with a verb and one of these is a step).
CONSOLE_NAMES = (
    "app store connect", "apple developer", "google cloud console", "cloudflare",
    "namecheap", "stripe dashboard", "openai platform", "roblox creator",
    "github settings", "npm token", "api key", "developer portal",
)  # fmt: skip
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
#: Evidence, not a console: an issue, a pull request, a commit, a run, a blob, a local
#: address, an example host, a published page.
EVIDENCE_URLS = re.compile(
    r"https?://(?:"
    r"github\.com/[^/\s]+/[^/\s]+/(?:issues|pull|pulls|commit|commits|actions|blob|tree|discussions|compare)\b"
    r"|[^/\s]*annals[^/\s]*/"
    r"|(?:www\.)?example\.(?:com|org|net)\b|localhost\b|127\.0\.0\.1\b|\[::1\]"
    r")",
    re.IGNORECASE,
)
#: A step about a device or a sense: Claude in Chrome cannot hold a phone.
DEVICE_WORDS = (
    "iphone", "phone", "ipad", "android", "webcam", "camera", "microphone", "mic ",
    "lock screen", "face id", "listen", "speaker", "headphone",
)  # fmt: skip
_NEGATED = re.compile(
    r"\b(never|do not|don't|no need to|instead of|not necessary|without)\b",
    re.IGNORECASE,
)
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
_CODE_SPAN = re.compile(r"`[^`\n]*`")
#: The marker alone on its own line (the only form that counts).
_MARKER_LINE = re.compile(r"^\s*<!--\s*needs-human\s*-->\s*$")
_MARKER = "<!-- needs-human -->"
_MARKER_RE = re.compile(r"<!--\s*needs-human\s*-->")
_URL = re.compile(r"https?://[^\s)>\]`\"']+")
_LIST_ITEM = re.compile(
    r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+(?:\[[ xX]\][ \t]+)?(?P<text>\S.*)$"
)
_ASK = re.compile(r"^[ \t]*\*\*Ask:\*\*[ \t]*(?P<text>.*)$", re.IGNORECASE)
_BP_FIELD = re.compile(
    r"^[ \t]*\*\*Browser prompt:\*\*[ \t]*(?P<text>.*)$", re.IGNORECASE
)
_BP_NONE = re.compile(r"^none\s*:\s*\S", re.IGNORECASE)
_FENCE_LINE = re.compile(r"^[ \t]*(?P<fence>`{3,}|~{3,})[ \t]*(?P<lang>[\w+-]*)")
_STOP_RULE = re.compile(
    r"stop[^\n]{0,200}(?:password|2fa|code|security key|payment)"
    r"|(?:password|2fa|security key|payment)[^\n]{0,200}\bstop\b",
    re.IGNORECASE,
)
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
_SHELL = frozenset({"bash", "sh", "shell", "zsh", "console", "shell-session"})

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

#: Appended to a Browser prompt that lacks them (and part of every drafted one).
STOP_RULES = (
    "Rules:\n"
    "- Stop and hand over to me when the site asks for a password, a 2FA code, a security key, "
    "a payment, a CAPTCHA, or to accept terms. Wait until I say continue.\n"
    "- Never type, paste, read out, copy or download a token, a key or a password. When a page "
    "shows one, stop: I copy it myself.\n"
    "- Do only these steps. Do not create an account, buy anything, or change any other setting.\n"
    "- When you finish or get stuck, say which step you reached and what the page shows."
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


def _lf(text: str | None) -> str:
    return (text or "").replace("\r\n", "\n").replace("\r", "\n")


def fence_mask(lines: list[str]) -> list[bool]:
    """For each line, whether it is fenced code (a fence line or inside one).

    >>> fence_mask(["a", "```", "b", "```", "c"])
    [False, True, True, True, False]
    """
    out, fence = [], ""
    for line in lines:
        st = line.strip()
        if fence:
            out.append(True)
            if st.startswith(fence) and st.strip(fence[0]) == "":
                fence = ""
        elif m := _FENCE_LINE.match(line):
            fence = m.group("fence")
            out.append(True)
        else:
            out.append(False)
    return out


def marker_lines(lines: list[str]) -> list[int]:
    """Indexes of the marker alone on its own line, outside fenced code."""
    mask = fence_mask(lines)
    return [i for i, ln in enumerate(lines) if not mask[i] and _MARKER_LINE.match(ln)]


def _ev(*lines: str) -> tuple[str, ...]:
    return tuple(ln.strip()[:120] for ln in lines if ln.strip())[:3]


def _prose_lines(body: str) -> list[tuple[int, str]]:
    """``(line number, line)`` outside fenced code and ``<details>``."""
    out, fence, details = [], "", False
    for i, line in enumerate(_lf(body).split("\n")):
        low = line.strip().lower()
        if fence:
            if line.strip().startswith(fence) and line.strip(fence) == "":
                fence = ""
            continue
        m = _FENCE_LINE.match(line)
        if m:
            fence = m.group("fence")
            continue
        if low.startswith("<details"):
            details = True
        if not details:
            out.append((i, line))
        if "</details>" in low:
            details = False
    return out


def _is_console_url(url: str) -> bool:
    if EVIDENCE_URLS.match(url):
        return False
    m = re.match(r"https?://([^/\s?#]+)(/[^?#\s]*)?", url, re.IGNORECASE)
    if not m:
        return False
    host, path = m.group(1).lower(), (m.group(2) or "").lower()
    if host in CONSOLE_HOSTS and (host != "play.google.com" or "/console" in path):
        return True
    return any(seg in CONSOLE_PATHS for seg in path.split("/") if seg)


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
    for i, line in _prose_lines(body):
        ask = _ASK.match(line)
        item = _LIST_ITEM.match(line)
        text = ask.group("text") if ask else item.group("text") if item else ""
        if text and (step := _step_of(text, "ask" if ask else "list", i)):
            steps.append(step)
    return tuple(steps)


def _browser_prompt(body: str) -> tuple[str, str, int]:
    """``(state, prompt, field line)``: ``absent``, ``none`` (the escape hatch), ``empty``
    (a field with no fenced block) or ``present``."""
    lines = _lf(body).split("\n")
    fence = ""
    for i, line in enumerate(lines):
        if fence:
            if line.strip().startswith(fence) and line.strip(fence) == "":
                fence = ""
            continue
        if m := _FENCE_LINE.match(line):
            fence = m.group("fence")
            continue
        field = _BP_FIELD.match(line)
        if not field:
            continue
        if _BP_NONE.match(field.group("text").strip()):
            return "none", field.group("text").strip(), i
        for j in range(i + 1, len(lines)):
            if m := _FENCE_LINE.match(lines[j]):
                end = next(
                    (
                        k
                        for k in range(j + 1, len(lines))
                        if lines[k].strip().startswith(m.group("fence"))
                        and lines[k].strip(m.group("fence")[0]) == ""
                    ),
                    len(lines),
                )
                return "present", "\n".join(lines[j + 1 : end]), i
            if lines[j].strip() and not lines[j].lstrip().startswith("("):
                break
        return "empty", "", i
    return "absent", "", -1


def _verify_findings(body: str, ref: str | None = None) -> list[Finding]:
    from openloops.obligations import parse_verify
    from openloops.predicate_safety import write_effect
    from openloops.vacuous import cannot_fail

    command, text = parse_verify(body)
    if not text:
        return [Finding("verify-missing", "error", "no **Verify:** field", "author")]
    out = []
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
                "the Verify check cannot fail, so `ol done` would close the task undone: "
                + vacuity.reason,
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


def _current_lines(body: str) -> list[str]:
    """The prose lines that may ask something now: not quoted (``>``), not under a
    heading that keeps a record (:data:`HISTORY_WORDS`, until a heading of its level or
    higher), not a decision field's own line or the Options list under it; struck text
    (``~~...~~``) is removed."""
    out: list[str] = []
    record_level = 0  # 0: not in a record
    in_decision = False
    for _, line in _prose_lines(body):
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
_SAME_DOER = re.compile(
    rf"^(?:{_NOT_END}*(?:,|\band)\s+(?:then\s+)?"
    rf"|{_WORD_CHAR}*\s*(?:{_WORD_CHAR}+\s+)?then\s+)$",
    re.IGNORECASE,
)
#: An open subordinate clause: the agent's verb in it does not make the main clause the
#: agent's ("if we run `a` and it fails, run `b`").
_SUBORDINATE = re.compile(
    r"\b(?:if|when|whenever|once|after|before|until|unless|while|as soon as)\b[^,;.!?]*$",
    re.IGNORECASE,
)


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
        if agent_end >= 0 and _SAME_DOER.search(
            masked[agent_end : match.start("verb")]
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
            prev in NOUN_MARKERS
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
    if steps and state in ("absent", "empty"):
        console = _has_console(steps)
        auto = bool(ref) and console and bool(browser_prompt_draft(body))
        out.append(
            Finding(
                "browser-prompt-missing",
                "error" if console else "warning",
                "browser steps but no **Browser prompt:** block for Claude in Chrome "
                "(or `**Browser prompt:** none: <reason>`)",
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
        if not _STOP_RULE.search(prompt):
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
    from openloops.task_body import LABELS, labels_of, parse_task_body

    expected = set(labels_of(parse_task_body(_lf(body))))
    actual = {lab for lab in (str(x).casefold() for x in labels) if lab in LABELS}
    if expected == actual:
        return []
    return [
        Finding(
            "labels-differ",
            "warning",
            "labels the body gives that it lacks: "
            f"{', '.join(sorted(expected - actual)) or 'none'}; labels it has that the "
            f"body does not give: {', '.join(sorted(actual - expected)) or 'none'}",
            # closer.repair_body adds the missing ones; an extra one may be the owner's
            "auto" if expected - actual else "author",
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
        *_inline_findings(body),
        *_browser_findings(body, ref),
        *_marker_findings(body),
        *(_label_findings(body, labels) if labels is not None else []),
    ]
    if any(f.code == "not-runnable" for f in found):  # the same fault, said once
        found = [f for f in found if f.code != "command-inline"]
    return tuple(found)


# ------------------------------------------------------------------------- repair


def _fence_for(text: str) -> str:
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


def _draft_steps(body: str) -> list[BrowserStep]:
    """The list items of every list that holds a detected browser step (a flow's steps need
    not each name a button), minus terminal steps, "comment done" and steps that own a
    shell block."""
    lines = _lf(body).split("\n")
    hits = {s.line for s in browser_steps(body) if s.source == "list"}
    items = [
        (i, m.group("text"))
        for i, ln in _prose_lines(body)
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
    numbered = "\n".join(
        f"{i}. "
        + (
            f"Stop and hand over to me for: {s.text}"
            if _SECRET_STEP.search(s.text)
            else s.text
        )
        for i, s in enumerate(steps, 1)
    )
    prompt = (
        f"Help me with one task in my own browser: {goal}.\n"
        f"Start at: {start}\n"
        "Do these steps in order, with exactly the values given:\n"
        f"{numbered}\n{STOP_RULES}"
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
    lines = _lf(body).split("\n")
    fence, field_at = "", None
    for i, line in enumerate(lines):
        if fence:
            if line.strip().startswith(fence) and line.strip(fence) == "":
                fence = ""
            continue
        if m := _FENCE_LINE.match(line):
            fence = m.group("fence")
            continue
        if _BP_FIELD.match(line):
            field_at = i
            break
    if field_at is None:
        return body
    for j in range(field_at + 1, len(lines)):
        if m := _FENCE_LINE.match(lines[j]):
            close = next(
                (
                    k
                    for k in range(j + 1, len(lines))
                    if lines[k].strip().startswith(m.group("fence"))
                    and lines[k].strip(m.group("fence")[0]) == ""
                ),
                None,
            )
            if close is None:
                return body
            return "\n".join([*lines[:close], STOP_RULES, *lines[close:]])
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
    if has("browser-prompt-missing"):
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
