"""A session, rendered as one page a person can read: pure, script-free, private by rule.

ADR-016. :func:`session_page` takes the records of one transcript (already loaded) and
returns one self-contained HTML document: one block per turn of the main thread, the
prompt and then every text the session wrote in that turn. It reads no file and writes
none; :func:`openloops.tools.page` and ``ol page`` do the reading and the writing.

**The anchor.** Every turn is an element whose ``id`` is ``t-<id of the prompt record>``
(the id :attr:`openloops.exchanges.Exchange.uuid` carries), with any character outside
``A-Za-z0-9_-`` replaced by ``_``. :func:`turn_anchor` builds it, so a consumer links to
``<page address>#t-<id>`` without guessing. The turn the address points at is
highlighted by the browser's own ``:target`` rule; ``focus=`` additionally gives that
turn the class ``focus``, for a page opened without a fragment.

**What the page holds.** The prompt (who it came from: a person, another session by
name, or tooling; the sentences that ask something are marked), then the session's texts
in order, and each tool call as one line (the tool's name and what it was pointed at).
Left out: tool results, thinking, sub-agent threads and text the tooling injected. A
compaction summary is shown and labelled as one.

**Credentials.** Text is cleaned *before* anything is cut: a field holding a
credential-shaped string is replaced whole by a notice naming the pattern class, never
the text, and the page says how many passages were withheld. That is
:class:`openloops.dashboard.Sanitizer`'s behaviour, not :func:`openloops.egress.scrub`'s
(which refuses a whole document on the first match, wrong for a long session).

**A rendered session is private data** (ADR-016, rule 4): the words of a session, for the
person who ran it. Nothing here publishes or uploads a page, and a page is never a
fixture, a docs example or an attachment to an issue.

>>> records = [
...     {"type": "user", "uuid": "p1", "timestamp": "T1",
...      "message": {"content": "Why is CI slow?"}},
...     {"type": "assistant", "uuid": "a1", "timestamp": "T2",
...      "message": {"content": [{"type": "text", "text": "The cache was cold."}]}},
... ]
>>> html = session_page(records, focus="p1")
>>> turn_anchor("p1"), 'id="t-p1"' in html, "<script" in html
('t-p1', True, False)
"""

from __future__ import annotations

import html as _html
import re
from collections.abc import Iterable, Mapping
from typing import Any

from openloops.dashboard import Sanitizer
from openloops.exchanges import (
    HUMAN,
    PEER,
    _PEER_TAG_RE,
    _origin,
    _prompt_text,
    _starts_turn,
    question_sentences,
)
from openloops.transcripts import (
    _blocks,
    _is_main_thread,
    _stamp,
    _text_of,
)

__all__ = [
    "ANCHOR_PREFIX",
    "DFLT_MAX_BYTES",
    "DFLT_MAX_FIELD_CHARS",
    "session_page",
    "turn_anchor",
]

#: What every turn's ``id`` starts with; the rest is the prompt record's id.
ANCHOR_PREFIX = "t-"
#: Over this many characters of rendered turns, the page keeps the turns around ``focus``.
DFLT_MAX_BYTES = 400_000
#: A single text, prompt or tool line longer than this is cut (after it is cleaned).
DFLT_MAX_FIELD_CHARS = 20_000
#: A tool line is one line: the target is cut at this length.
MAX_TOOL_CHARS = 200
#: A compaction summary is a recap, not a turn: show its first part only.
MAX_SUMMARY_CHARS = 2_000
#: The tool-input keys that say what a call was pointed at, in the order they are tried.
_TARGET_KEYS = (
    "file_path",
    "path",
    "command",
    "pattern",
    "url",
    "query",
    "description",
)

_UNSAFE_ID_RE = re.compile(r"[^A-Za-z0-9_-]")


def turn_anchor(prompt_uuid: str) -> str:
    """The ``id`` of the turn whose prompt record has this id: ``t-<id>``.

    A consumer's link is ``<page address>#`` + this. Characters outside ``A-Za-z0-9_-``
    become ``_`` (a record id is a UUID in practice, so nothing changes).

    >>> turn_anchor("0f3a-91")
    't-0f3a-91'
    """
    return ANCHOR_PREFIX + _UNSAFE_ID_RE.sub("_", str(prompt_uuid))


_CSS = """
:root{--bg:#fff;--fg:#1c1c1e;--muted:#6b6b70;--line:#d9d9de;--card:#f6f6f8;
--accent:#0a5cc2;--mark:#fff1a8;--focus:#e8f1ff}
@media (prefers-color-scheme:dark){:root{--bg:#121214;--fg:#ececf0;--muted:#a0a0a8;
--line:#35353b;--card:#1c1c20;--accent:#7ab4ff;--mark:#5a4a00;--focus:#16283f}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,sans-serif}
main{max-width:46rem;margin:0 auto;padding:1rem 16px 4rem}
h1{font-size:1.25rem;margin:.5rem 0}
.meta,.note,.when,.who{color:var(--muted);font-size:.85rem}
.note{border:1px solid var(--line);border-radius:8px;padding:.5rem .75rem;margin:.75rem 0}
.turn{border-top:1px solid var(--line);padding:.75rem 8px;margin-top:.75rem;
border-radius:8px;scroll-margin-top:1rem}
.turn:target,.turn.focus{background:var(--focus);outline:2px solid var(--accent)}
.prompt{background:var(--card);border-radius:8px;padding:.5rem .75rem;margin:.25rem 0 .5rem}
.peer .prompt{border-left:4px solid var(--accent)}
.system .prompt{opacity:.8}
.compact .reply{font-style:italic}
mark{background:var(--mark);color:inherit}
.reply p{margin:.5rem 0}
.tool{font:.85rem/1.4 ui-monospace,monospace;color:var(--muted);margin:.25rem 0;
overflow-wrap:anywhere}
a.anchor{color:var(--muted);text-decoration:none;margin-left:.5rem}
"""


class _Turn:
    """One turn under construction: its prompt record and the items that followed."""

    def __init__(self, record: Mapping | None, index: int):
        self.record = record
        self.index = index
        self.items: list[tuple[str, Any]] = []  # ("text" | "tool" | "compact", value)

    @property
    def uuid(self) -> str:
        return str((self.record or {}).get("uuid") or "")


def _turns(records: Iterable[Mapping[str, Any]]) -> list[_Turn]:
    """The main thread grouped into turns, in time order (as :func:`exchanges` reads it)."""
    main = [r for r in records if _is_main_thread(r)]
    ordered = [
        r for _, r in sorted(enumerate(main), key=lambda p: (_stamp(p[1]), p[0]))
    ]
    turns: list[_Turn] = []
    current: _Turn | None = None
    for record in ordered:
        if _starts_turn(record):
            current = _Turn(record, len(turns))
            turns.append(current)
            continue
        if record.get("isCompactSummary"):
            if current is None:
                current = _Turn(None, len(turns))
                turns.append(current)
            current.items.append(("compact", _text_of(record)))
        elif record.get("type") == "assistant":
            if current is None:
                current = _Turn(None, len(turns))
                turns.append(current)
            for block in _blocks(record):
                kind = block.get("type")
                if kind == "text" and str(block.get("text") or "").strip():
                    current.items.append(("text", str(block["text"]).strip()))
                elif kind == "tool_use":
                    current.items.append(("tool", block))
    return turns


def _tool_line(block: Mapping) -> str:
    """``Name: target`` for one tool call, the target cut to a single short line."""
    name = str(block.get("name") or "tool")
    given = block.get("input")
    target = ""
    if isinstance(given, Mapping):
        for key in _TARGET_KEYS:
            if given.get(key):
                target = str(given[key])
                break
    target = " ".join(target.split())
    return f"{name}: {target}" if target else name


class _Writer:
    """Cleans and cuts fields through one sanitizer, which keeps the count."""

    def __init__(self, sanitizer: Sanitizer, max_field: int):
        self.sanitizer = sanitizer
        self.max_field = max_field

    def field(self, raw: str, *, limit: int | None = None) -> str:
        """One field, escaped and safe. Cleaned whole *before* it is cut.

        A field holding a credential comes back as the sanitizer's notice, and the cut
        never sees the secret; a clean one is cut afterwards (a prefix of text with no
        credential in it has none).
        """
        limit = self.max_field if limit is None else limit
        before = len(self.sanitizer.withheld)
        whole = self.sanitizer.text(raw)
        if len(self.sanitizer.withheld) != before or len(raw) <= limit:
            return whole
        left = len(raw) - limit
        return self.sanitizer.text(raw[:limit]) + f" … ({left:,} characters left out)"


def _paragraphs(escaped: str) -> str:
    parts = [p for p in re.split(r"\n\s*\n", escaped) if p.strip()]
    return "".join(f"<p>{p.strip().replace(chr(10), '<br>')}</p>" for p in parts)


def _mark_questions(escaped: str, raw: str) -> str:
    """Wrap each question sentence of the prompt in ``<mark>`` (markup, no script)."""
    for question in question_sentences(raw):
        needle = _html.escape(question, quote=True)
        if needle in escaped:
            escaped = escaped.replace(needle, f"<mark>{needle}</mark>", 1)
    return escaped


def _who(record: Mapping | None, text: str, writer: _Writer) -> tuple[str, str, str]:
    """``(css class, label, prompt text)`` for the person, a peer session or tooling."""
    if record is None:
        return "system", "no prompt", ""
    origin, sender = _origin(record, text)
    if origin == PEER:
        name = writer.sanitizer.text(sender) if sender else ""
        label = f"from session {name}" if name else "from another session"
        return "peer", label, _PEER_TAG_RE.sub(" ", text).strip()
    if origin == HUMAN:
        return "human", "typed", text
    return "system", "tooling", text


def _render_turn(turn: _Turn, writer: _Writer, *, focus_id: str) -> str:
    record = turn.record
    text = _prompt_text(record) if record is not None else ""
    css, label, prompt = _who(record, text, writer)
    anchor = turn_anchor(turn.uuid) if turn.uuid else f"{ANCHOR_PREFIX}n{turn.index}"
    classes = ["turn", css]
    if turn.uuid and turn.uuid == focus_id:
        classes.append("focus")
    if any(kind == "compact" for kind, _ in turn.items):
        classes.append("compact")
    when = _stamp(record) if record is not None else ""
    body = [
        f'<section class="{" ".join(classes)}" id="{anchor}">',
        f'<div class="who">{label} <span class="when">{writer.sanitizer.text(when)}</span>'
        f'<a class="anchor" href="#{anchor}">#</a></div>',
    ]
    if prompt:
        shown = writer.field(prompt)
        if css == "human":
            shown = _mark_questions(shown, prompt)
        body.append(f'<div class="prompt">{_paragraphs(shown)}</div>')
    elif record is not None:
        body.append('<div class="prompt note">(no prompt text)</div>')
    for kind, value in turn.items:
        if kind == "text":
            body.append(f'<div class="reply">{_paragraphs(writer.field(value))}</div>')
        elif kind == "tool":
            line = writer.field(_tool_line(value), limit=MAX_TOOL_CHARS)
            body.append(f'<div class="tool">{line}</div>')
        else:
            summary = writer.field(value, limit=MAX_SUMMARY_CHARS)
            body.append(
                '<div class="note">Compaction summary: earlier context, condensed by '
                "the tool, not a turn.</div>"
                f'<div class="reply">{_paragraphs(summary)}</div>'
            )
    body.append("</section>")
    return "".join(body)


def _window(sizes: list[int], center: int, budget: int) -> tuple[int, int]:
    """The widest ``[lo, hi)`` of turns around *center* whose sizes fit *budget*.

    Grows outward, one turn on each side in turn (the later turns first on a tie), and
    always keeps at least the centre turn.
    """
    lo, hi = center, center + 1
    used = sizes[center]
    grew = True
    while grew:
        grew = False
        for side in ("hi", "lo"):
            if side == "hi" and hi < len(sizes) and used + sizes[hi] <= budget:
                used += sizes[hi]
                hi += 1
                grew = True
            elif side == "lo" and lo > 0 and used + sizes[lo - 1] <= budget:
                used += sizes[lo - 1]
                lo -= 1
                grew = True
    return lo, hi


def session_page(
    records: Iterable[Mapping[str, Any]],
    *,
    focus: str | None = None,
    sanitizer: Sanitizer | None = None,
    key: str = "",
    max_bytes: int = DFLT_MAX_BYTES,
    max_field_chars: int = DFLT_MAX_FIELD_CHARS,
) -> str:
    """One self-contained HTML document for a transcript's records. Pure.

    ``focus`` is the id of a turn's prompt record (``Exchange.uuid``; a leading ``t-`` is
    accepted too). That turn gets the class ``focus`` and, when the page is over
    ``max_bytes`` of rendered turns, is the centre of the turns kept: the rest are
    replaced by a count of what was left out. With no ``focus`` the latest turns are
    kept. ``key`` names the session in the header.

    ``sanitizer=`` is the seam (default: a fresh :class:`openloops.dashboard.Sanitizer`,
    so each page counts its own withheld passages); any object with ``text(str) -> str``
    (escaped) and a ``withheld`` list substitutes.

    No script, no external request, no event handler. See the module docstring for the
    anchor format, what is left out, and why a rendered session is private data.
    """
    sanitizer = Sanitizer() if sanitizer is None else sanitizer
    writer = _Writer(sanitizer, max_field_chars)
    start = len(sanitizer.withheld)
    focus_id = (
        (focus or "")[len(ANCHOR_PREFIX) :]
        if (focus or "").startswith(ANCHOR_PREFIX)
        else (focus or "")
    )
    turns = _turns(records)
    rendered = [_render_turn(t, writer, focus_id=focus_id) for t in turns]

    lo, hi = 0, len(turns)
    if turns and sum(len(r) for r in rendered) > max_bytes:
        centre = next(
            (i for i, t in enumerate(turns) if focus_id and t.uuid == focus_id),
            len(turns) - 1,
        )
        lo, hi = _window([len(r) for r in rendered], centre, max_bytes)
    withheld = len(sanitizer.withheld) - start

    notes = ["Private: the words of a session, for the person who ran it."]
    if withheld:
        notes.append(f"{withheld} passage{'s' if withheld != 1 else ''} withheld.")
    older, newer = lo, len(turns) - hi
    gap = ""
    if older or newer:
        parts = []
        if older:
            parts.append(f"{older} earlier turn{'s' if older != 1 else ''}")
        if newer:
            parts.append(f"{newer} later turn{'s' if newer != 1 else ''}")
        gap = f"{' and '.join(parts)} left out: the page is over its size bound."
        notes.append(gap)
    title = sanitizer.text(f"Session {key}".strip()) if key else "Session"
    note_html = "".join(f'<div class="note">{n}</div>' for n in notes)
    body = "".join(rendered[lo:hi]) or '<div class="note">No turns.</div>'
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="robots" content="noindex,nofollow">'
        '<meta name="referrer" content="no-referrer">'
        f"<title>{title}</title><style>{_CSS}</style></head><body><main>"
        f'<h1>{title}</h1><div class="meta">{len(turns)} turns</div>'
        f"{note_html}{body}</main></body></html>"
    )
