"""Does a text hand a person steps in a browser, and does it carry a prompt to paste? (ADR-029)

The rule: **steps in a browser come with a Browser prompt**, a block the person pastes into a
browsing agent (Claude in Chrome), wherever the steps are written: an issue, a comment, a chat
reply, a published page, a note. :mod:`openloops.task_lint` checks it on a ``manual-task`` body;
this module is the detector for any text, and :mod:`openloops.browser_prompt` the template.

Pure: no I/O, no model, no network, and linear in the text (lines and texts are capped). :func:`browser_ask` reads one text and returns a
:class:`BrowserAsk`:

- ``verdict``: ``sure`` (a step names a console page or a click path in a named console, or
  several steps do), ``maybe`` (one weaker sign) or ``none``;
- ``prompt``: ``absent``, ``none`` (``**Browser prompt:** none: <reason>``, the way to say that
  no prompt is due), ``unsafe`` (a prompt with no stop rule) or ``present``;
- ``decision``: what a caller should do, ``ask`` (stop once and say so), ``note`` (say so, stop
  nothing) or ``pass``. The costs behind it are data: ``openloops/data/costs/browser-ask.toml``.

What is *not* a step for the reader, on purpose: quoted text (a blockquote, a code span or
block, ``<details>``), a table row, a link to a page, what somebody else did or will do, a
negated step, a step on a device, the writer's own interface, and a flow that is only "open
this link and sign in", where a browsing agent would have to stop at every step. A pull request
speaks to reviewers, so there a step must also be addressed to its reader (``place="pr"``).

>>> a = browser_ask("In the Netlify dashboard: Forms → Spam filter → Turn on.")
>>> a.verdict, a.prompt, a.decision
('sure', 'absent', 'ask')
>>> browser_ask("The report is at https://example.com/report, see section 2.").decision
'pass'
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from typing import Literal

from openloops.browser_text import (
    BP_NONE,
    CODE_SPAN,
    CONSOLE_NAMES,
    DEVICE_WORDS,
    EVIDENCE_URLS,
    FENCE_LINE,
    NEGATED,
    SHELL,
    URL,
    has_stop_rule,
    is_console_url,
    lf,
    page_text,
    prompt_field,
    prose_lines,
)

__all__ = ["PLACES", "BrowserAsk", "Step", "browser_ask"]

Verdict = Literal["sure", "maybe", "none"]
PromptState = Literal["absent", "none", "unsafe", "present"]
Decision = Literal["ask", "note", "pass"]

#: Where a text is published. Only ``pr`` changes the reading (its readers are reviewers).
PLACES = ("reply", "issue", "comment", "page", "note", "pr")

#: Services whose settings are worked in a browser, beside ``task_lint.CONSOLE_NAMES``.
SERVICES = (
    *CONSOLE_NAMES,
    "google cloud", "google auth platform", "consent screen", "google account", "google admin",
    "play console", "search console", "hetzner", "aws", "azure", "azure devops", "vercel",
    "netlify", "supabase", "npmjs", "pypi", "docker hub", "hugging face", "slack app",
    "github.com", "github app", "claude.ai", "figma", "notion", "discord", "paypal", "ovh",
    "crates.io", "claude app", "google drive", "google takeout", "openrouter", "elevenlabs", "dropbox.com",
    "tailscale", "twilio", "sentry", "zapier", "app settings", "repo settings",
    "repository settings", "organization settings", "account settings", "claude console",
)  # fmt: skip
#: Paths of a named service that are settings under another word.
SERVICE_PAGES = (
    "https://claude.ai/customize", "https://claude.ai/admin", "https://www.npmjs.com/org/",
    "https://npmjs.com/org/",
)  # fmt: skip
#: A host named for what it is: ``console.example.com``, ``dash.example.com``.
CONSOLE_HOST_PREFIXES = ("console.", "dashboard.", "dash.", "admin.")
#: Products that name a console only as the root of a click path (``GitLab → Preferences → …``).
PATH_ROOTS = (
    "github",
    "gitlab",
    "npm",
    "slack",
    "google",
    "claude",
    "stripe",
    "youtube",
    "substack",
)
#: Verbs that only ever mean a control on a screen.
CLICKS = (
    "click", "tick", "untick", "toggle", "tap",
    "cliquez", "cochez", "décochez",
)  # fmt: skip
#: Verbs that are a browser step only beside a console page or product.
ACTS = (
    "open", "go to", "navigate to", "visit", "choose", "select", "press", "enable", "disable",
    "switch on", "switch off", "turn on", "turn off", "add", "create", "generate", "revoke",
    "delete", "remove", "rename", "set", "save", "upload", "fill in", "fill out", "confirm",
    "check", "change", "publish", "install", "configure", "sign up", "copy", "paste",
    "ouvrez", "allez", "choisissez", "ajoutez", "activez",
)  # fmt: skip
#: Settings of the machine itself: no browser reaches them.
MACHINE_WORDS = (
    "system settings",
    "system preferences",
    "privacy & security",
    "finder",
    "menu bar",
    "desktop app",
)

_MD_LINK = re.compile(r"\[([^\[\]\n]{0,300})\]\((\S{1,2000}?)\)")
_BARE_PAGE = re.compile(r"(?<![\w/.@-])(?:[a-z0-9-]+\.)+[a-z]{2,}/[\w./#?=&%-]+", re.I)
_ARROW = re.compile(r" ?(?:→|➜|›|-{1,3}>|&gt;|>) ?")
_MARKUP = re.compile(r"[*_]{1,3}(?=\S)|(?<=\S)[*_]{1,3}")
_ITEM = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+(?:\[[ xX]\][ \t]+)?")
_DONE_ITEM = re.compile(r"^[ \t]*[-*+][ \t]+\[[xX]\]")
_LABEL = re.compile(
    r"^(?:ask|do|step \d+|you|now|first|next|then|fix|action|option \w)\s*[:.]\s*", re.I
)
#: Where a clause may start: the line, after a stop, a comma or an arrow, after "and"/"then".
_CLAUSE = r"(?:^|[.:;,!?(]\s+|[→›]\s*|\b(?:and|then|or|please|to|you)\s+)"
_PAST_FRAME = re.compile(
    r"\b(?:i|we|it|they|he|she|session|agent|claude)\b(?:'ve|'ll|'d)?\s+(?:\w+\s+){0,3}$",
    re.I,
)
_TO_READER = re.compile(
    r"\b(?:you|your|yourself|owner|vous|votre)\b|\*\*ask:\*\*", re.I
)
#: The prompt is said to be elsewhere ("the browser prompt above", or beside a link).
_POINTER = re.compile(
    r"\b(?:chrome|browser)\s+prompts?\b.{0,60}(?:\babove\b|\bbelow\b|https?://)"
    r"|https?://\S{1,300}.{0,40}\b(?:chrome|browser)\s+prompts?\b"
    r"|\bprompt\s+for\s+claude\s+in\s+chrome\b",
    re.I,
)
#: … unless the sentence says there is none, or offers one.
_NO_POINTER = re.compile(
    r"\b(?:no|not|never|without|missing|absent|if|want|should|need|needs|could|would|may)\b|n't\b",
    re.I,
)
#: Said in words not to be due, with its reason ("no browser prompt: it is one tap").
_NO_PROMPT = re.compile(
    r"\bno\s+(?:claude in\s+)?(?:chrome|browser)\s+prompt\b\s*"
    r"(?:is\s+(?:due|needed|necessary)|needed|necessary|for\s+(?:this|that|these|it)"
    r"|because|since|as\b|[:(])",
    re.I,
)
_NONE_LINE = re.compile(r"^\W*browser prompt\W*(none\b.*)", re.I)
_PROMPT_WORDS = re.compile(
    r"\bclaude\s+in\s+chrome\b|\b(?:chrome|browser)\s+prompt\b", re.I
)
#: Longest line and text that are read, in characters: past them a text is not prose, and a
#: check that runs on every reply must stay fast on anything.
MAX_LINE = 2_000
MAX_TEXT = 200_000
_FENCE_PROMPT_VERB = re.compile(
    r"(?m)(?:^\W*(?:\d+[.)]\s*)?|[.:;,]\s+|\bthen\s+)(?:open|click|go to|start at|press)\b",
    re.I,
)
_LOGIN_PAGE = re.compile(r"/(?:login|log-in|signin|sign-in)/?(?:[?#]\S*)?$", re.I)
#: A click path with no verb is still a place to go when it names one of these.
_PATH_PLACE = re.compile(
    r"\b(?:settings|preferences|options|billing|permissions|tokens|trusted publish\w*)\b",
    re.I,
)


_SENTENCE = re.compile(r"(?<=[.!?])[\"')\]]*\s+(?=[\"'(\[]*[A-ZÀ-Ý])")


def _words(words: Iterable[str]) -> str:
    return "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))


_DEVICE_RE = re.compile(
    rf"\b(?:{_words(w.strip() for w in (*DEVICE_WORDS, *MACHINE_WORDS))})\b(?!\s+number)",
    re.I,
)
_CLICK_RE = re.compile(rf"{_CLAUSE}(?P<verb>{_words(CLICKS)})\b", re.I)
_ACT_RE = re.compile(rf"{_CLAUSE}(?P<verb>{_words(ACTS)})\b", re.I)
_SERVICE_RE = re.compile(rf"(?<![\w/.-])(?:{_words(SERVICES)})(?![\w-])", re.I)
_AT_SERVICE = re.compile(
    rf"\b(?:on|in|at|from)\s+(?:the\s+|your\s+)?(?:{_words(SERVICES)})(?![\w-])", re.I
)
_PATH_ROOT = re.compile(
    rf"\b(?:{_words(PATH_ROOTS)})\W{{0,4}}(?:→|➜|›|>)\W{{0,4}}[A-Z]", re.I
)
#: "In Figma, rename …": the place first, then the act.
_PLACE_FIRST = re.compile(
    rf"^\W*(?:on|in|at)\s+(?:the\s+|your\s+)?(?:it|claude|{_words(SERVICES)})(?![\w-])[^,:]{{0,40}}[,:]\s",
    re.I,
)
#: Acts that change a setting, wherever the sentence names the service.
_CHANGE_RE = re.compile(
    rf"{_CLAUSE}(?P<verb>set|turn on|turn off|switch on|switch off|enable|disable|create|revoke|"
    r"upload|rename|change)\b",
    re.I,
)
_SETTINGS = re.compile(r"\bSettings\b")
_IN_BROWSER = re.compile(r"\bin\s+(?:your|the|a)\s+browser\b|\bin\s+chrome\b", re.I)
#: A control named as it is written on the page: in quotes or in bold.
_CONTROL = re.compile(
    rf"\b(?:press|choose|select|{_words(CLICKS)})\s+(?:on\s+)?(?:the\s+)?[\"“*]", re.I
)


@dataclass(frozen=True)
class Step:
    """One line that hands over browser work: its ``text``, the page it names (``""`` for
    none), and ``why`` it counts (``console-page``, ``click-path``,
    ``in-browser``, ``in-console``, ``click``, ``act``)."""

    text: str
    url: str
    why: str
    line: int
    strong: bool


@dataclass(frozen=True)
class BrowserAsk:
    """What :func:`browser_ask` read in one text."""

    verdict: Verdict
    prompt: PromptState
    decision: Decision
    steps: tuple[Step, ...] = ()

    @property
    def start(self) -> str:
        """The first console page a step names, or ``""``."""
        return next((s.url for s in self.steps if s.url), "")

    def as_dict(self) -> dict[str, object]:
        """The reading as a flat JSON-ready dict."""
        return {
            "verdict": self.verdict,
            "prompt": self.prompt,
            "decision": self.decision,
            "start": self.start,
            "steps": [s.text[:200] for s in self.steps],
            "why": sorted({s.why for s in self.steps}),
        }


def _click_path(text: str) -> bool:
    """Whether *text* holds a path of controls: two arrows or more between short names, at
    least one after the first starting with a capital (``Preferences → Appearance → Dark``)."""
    parts = _ARROW.split(text)
    if len(parts) < 3:
        return False
    heads = [
        re.split(r"[.:;,()]", p, maxsplit=1)[0].strip(" \"'“”‘’") for p in parts[1:]
    ]
    short = [h for h in heads if h and len(h.split()) <= 6]
    return len(short) >= 2 and any(h[:1].isupper() for h in short)


def _step(raw: str, line: int, context: str, own_hosts: Collection[str]) -> Step | None:
    """The step *raw* (one line) hands over, read sentence by sentence, or ``None``."""
    if _DONE_ITEM.match(raw):
        return None
    text = _MD_LINK.sub(
        lambda m: f"{m.group(1)} {m.group(2)} ", CODE_SPAN.sub(" ", raw)
    )
    text = _LABEL.sub("", _MARKUP.sub("", _ITEM.sub("", text)).strip())
    context_named = bool(
        _SERVICE_RE.search(context) or _SERVICE_RE.search(URL.sub(" ", text))
    )
    best = None
    for sentence in _SENTENCE.split(text):
        step = _sentence_step(sentence, raw.strip(), line, context_named, own_hosts)
        if step and (best is None or step.strong > best.strong):
            best = step
    return best


def _console(url: str, own_hosts: Collection[str]) -> bool:
    """Whether *url* is a console page (:mod:`openloops.task_lint`'s hosts and paths, plus the
    ones here), and not one of the person's own apps."""
    if EVIDENCE_URLS.match(url) or _own(url, own_hosts):
        return False
    host = re.sub(r"^https?://", "", url).split("/")[0].lower()
    return (
        is_console_url(url)
        or url.startswith(SERVICE_PAGES)
        or host.startswith(CONSOLE_HOST_PREFIXES)
    )


def _url_gone(m: re.Match) -> str:
    """A page keeps its place in the sentence as "it", with the punctuation after it (a link
    to evidence, a file or an issue, is not a place to work in)."""
    return ("" if EVIDENCE_URLS.match(m.group(0)) else "it") + (
        m.group(0)[-1] if m.group(0)[-1] in ".,;:" else ""
    )


def _own(url: str, own_hosts: Collection[str]) -> bool:
    host = re.sub(r"^https?://", "", url).split("/")[0].lower()
    return any(host == h or host.endswith(f".{h}") for h in own_hosts)


def _sentence_step(
    text: str, said: str, line: int, named: bool, own_hosts: Collection[str]
) -> Step | None:
    if not text.strip() or _DEVICE_RE.search(text):
        return None
    urls = URL.findall(text) + [
        f"https://{u}" for u in _BARE_PAGE.findall(URL.sub(" ", text))
    ]
    pages = [u.rstrip(".,;:") for u in urls if _console(u, own_hosts)]
    text = URL.sub(_url_gone, text)

    def asked(pattern: re.Pattern) -> bool:
        """Whether a verb of *pattern* is asked for: not told of someone, and not negated in
        its own clause ("click Save without changing the rest" asks)."""
        for m in pattern.finditer(text):
            before = text[max(0, m.start("verb") - 80) : m.start("verb")]
            clause = re.split(r"[.:;,(]\s", before)[-1]
            if not _PAST_FRAME.search(before) and not NEGATED.search(clause):
                return True
        return False

    click, act, path = asked(_CLICK_RE), asked(_ACT_RE), _click_path(text)
    if path and not (click or act):  # a chain of names alone may be a data flow
        path = bool(_PATH_PLACE.search(text)) and not NEGATED.search(text)
    pages = [p for p in pages if click or not _LOGIN_PAGE.search(p)]
    if pages and (click or act or path):
        return Step(said, pages[0], "console-page", line, True)
    if path and (named or _PATH_ROOT.search(text)):
        return Step(said, "", "click-path", line, True)
    at_service = bool(_AT_SERVICE.search(text))
    if act and at_service and _IN_BROWSER.search(text):
        return Step(said, "", "in-browser", line, True)
    to_reader = bool(_TO_READER.search(said))
    if act and (
        _PLACE_FIRST.search(text)
        or (_SERVICE_RE.search(text) and _SETTINGS.search(text))
        or (at_service and to_reader and asked(_CHANGE_RE))
    ):
        return Step(said, "", "in-console", line, True)
    if (click and named) or (path and (click or act)):
        return Step(said, "", "click-path" if path else "click", line, False)
    outside = [u for u in urls if not EVIDENCE_URLS.match(u) and not _own(u, own_hosts)]
    if (act and at_service) or (outside and _CONTROL.search(text)):
        return Step(said, outside[0] if outside else "", "act", line, False)
    return None


def _steps(text: str, own_hosts: Collection[str]) -> list[Step]:
    found, context = [], ""
    for i, line in prose_lines(text):
        line = re.sub(r"[ \t]+", " ", line[:MAX_LINE])
        bare = line.strip()
        if not bare:
            continue
        if bare.startswith((">", "|")):  # quoted, or a table row
            continue
        item = bool(_ITEM.match(line))
        if not item:  # the line that introduces a list names the console for its items
            context = bare
        if step := _step(line, i, context if item else "", own_hosts):
            found.append(step)
    return found


def _fenced(text: str) -> list[tuple[str, str]]:
    """``(language, content)`` of every fenced block."""
    out, lines, i = [], lf(text).split("\n"), 0
    while i < len(lines):
        m = FENCE_LINE.match(lines[i])
        i += 1
        if not m:
            continue
        fence, start = m.group("fence"), i
        while i < len(lines) and not (
            lines[i].strip().startswith(fence)
            and lines[i].strip(fence[0] + " \t") == ""
        ):
            i += 1
        out.append((m.group("lang").lower(), "\n".join(lines[start:i])))
        i += 1
    return out


def _prompt_state(text: str, place: str) -> PromptState:
    """Which prompt *text* carries. A note may *be* the prompt (its body is what is pasted)."""
    field, prompt, _ = prompt_field(text)
    if field == "none":
        return "none"
    if field == "present":
        return "present" if has_stop_rule(prompt) else "unsafe"
    lines = [
        ln[:MAX_LINE] for _, ln in prose_lines(text) if not ln.lstrip().startswith(">")
    ]
    prose = "\n".join(lines)
    blocks = [
        body
        for lang, body in _fenced(text)
        if lang not in SHELL and "https://" in body and _FENCE_PROMPT_VERB.search(body)
    ]
    if any(has_stop_rule(b) for b in blocks):
        return "present"
    about = bool(_PROMPT_WORDS.search(prose))
    if blocks and about:  # before any pointer: the block it points at has no stop rule
        return "unsafe"
    if (place == "note" or about) and "https://" in prose and has_stop_rule(prose):
        return "present"  # a prompt written as plain text
    if _NO_PROMPT.search(prose) or any(
        BP_NONE.match(m.group(1)) for ln in lines if (m := _NONE_LINE.match(ln))
    ):
        return "none"
    sentences = (said for ln in lines for said in _SENTENCE.split(ln))
    if any(
        _POINTER.search(said) and not _NO_POINTER.search(said) for said in sentences
    ):
        return "present"
    return "absent"


def browser_ask(
    text: str, *, place: str = "reply", own_hosts: Collection[str] = ()
) -> BrowserAsk:
    """Read *text* (see the module docstring). ``place``: one of :data:`PLACES`.
    ``own_hosts``: hosts whose pages are the writer's own apps, never a console.

    >>> steps = "In the Netlify dashboard:\\n1. Domains → Aliases → Add alias: shop.example.com."
    >>> browser_ask(steps).decision
    'ask'
    >>> browser_ask(steps + "\\n\\n**Browser prompt:** none: one tap, and it cannot be undone").decision
    'pass'
    >>> browser_ask("> 1. Go to https://dash.cloudflare.com/x and click Save").verdict  # quoted
    'none'
    """
    if place not in PLACES:
        raise ValueError(f"place is one of {', '.join(PLACES)}; not {place!r}")
    text = lf(text)[:MAX_TEXT]
    if place == "page":
        text = page_text(text)
    steps = _steps(text, own_hosts)
    if place == "pr":
        steps = [s for s in steps if _TO_READER.search(s.text)]
    strong = sum(s.strong for s in steps)
    verdict: Verdict = (
        "sure" if strong or len(steps) > 1 else "maybe" if steps else "none"
    )
    prompt = _prompt_state(text, place)
    decision: Decision = "pass"
    if verdict != "none" and prompt in ("absent", "unsafe"):
        decision = "ask" if verdict == "sure" else "note"
    return BrowserAsk(verdict, prompt, decision, tuple(steps))
