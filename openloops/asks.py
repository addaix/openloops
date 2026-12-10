"""Questions and asks as open loops: what a person asked a session, and what a session
asked of the person, kept until answered, filed or dropped (ADR-025, #386).

Two directions, one record (:class:`Ask`):

- ``asked_by="person"``: a question the person typed into a session. The rows come from
  crowsnest's questions register (``crowsnest questions --json``), which already knows
  homes, spawned briefs, running turns, answers given elsewhere and the person's read
  marks. openloops does not parse those again; it keeps what the register shows past
  its two-week window.
- ``asked_by="session"``: a decision, a question or a manual step a session asked of the
  person, read from the session's own ledger (its ``open questions`` field) and from its
  transcript (what its last turn asked, when no typed prompt came after it).

Both are read directly from files, never from a live-status triage: a busy session's ask
is still its ask (the first lesson of #386). The pure part is here: the record, the
readers of one ledger and one session's exchanges, the merge that keeps a record until it
is resolved, the dedup against filed issues, and the order. The I/O (the register's CLI,
the ledger folder, the transcript folders, the store) sits behind keyword seams in
:func:`refresh`.

An ask says what was said and when (ADR-005): ``said_at`` is the time of the words, and a
state changes only on what a later reading says (a reply, a typed prompt, the ledger no
longer listing it), never on a guess about the world.

>>> found = ledger_asks(
...     "# demo\\n\\nopen questions:\\n- squash or rebase?\\n- none\\n\\n## Notes\\n",
...     name="demo", written_at="2026-12-04T10:00:00+00:00")
>>> [(a.asked_by, a.kind, a.text) for a in found]
[('session', 'decision', 'squash or rebase?')]
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from collections.abc import Callable, Iterable, Mapping, MutableMapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

__all__ = [
    "ANSWERED",
    "DECISION",
    "DFLT_DISCOVER_DAYS",
    "DROPPED",
    "FILED",
    "LISTED",
    "MANUAL",
    "OPEN",
    "PERSON",
    "QUESTION",
    "RESOLVED",
    "SESSION",
    "SEVERITY",
    "UNREAD",
    "WITHDRAWN",
    "Ask",
    "Reading",
    "ask_kind",
    "asks_store",
    "covered_by",
    "drop",
    "from_register_row",
    "issue_refs",
    "ledger_asks",
    "merge",
    "rank",
    "refresh",
    "reply_asks",
    "said_epoch",
    "transcript_ask",
]

# --------------------------------------------------------------------------------------
# Vocabulary

#: Who asked: the person (a question typed into a session) or a session (of the person).
PERSON, SESSION = "person", "session"
#: What is asked.
QUESTION, DECISION, MANUAL = "question", "decision", "manual"

#: Listed states. ``open``: nobody answered yet (a session's ask, or a person's question
#: no turn answered). ``unread``: a person's question that was answered, and the answer
#: probably not read (nothing typed after it, not marked read).
OPEN, UNREAD = "open", "unread"
#: Resolved states. ``answered``: answered and read, or the person typed in the session
#: after the session asked. ``filed``: the ask names an issue already owed (it is on the
#: board as that issue). ``dropped``: the person said so. ``withdrawn``: the session's
#: ledger no longer lists it, or a later turn of the session replaced it.
ANSWERED, FILED, DROPPED, WITHDRAWN = "answered", "filed", "dropped", "withdrawn"
LISTED = (OPEN, UNREAD)
RESOLVED = (ANSWERED, FILED, DROPPED, WITHDRAWN)
#: Resolutions a later reading never undoes: the person's own drop, and a filed issue.

#: The band an ask ranks in, in the desk's vocabulary (``interrupt``, ``today``,
#: ``review``, ``fyi``): below ``today``, where escalations are, so a list of asks never
#: pushes an escalation out of view (the fourth lesson of #386).
SEVERITY = "review"

#: How far back a transcript or a ledger is read for asks not yet known. A known open ask
#: is followed for as long as its file exists, however old: discovery has a window,
#: keeping does not.
DFLT_DISCOVER_DAYS = 14
#: How long a resolved record is kept after a source last showed it, so that a source
#: still listing it does not bring it back. Open records are never forgotten.
DFLT_FORGET_DAYS = 45

#: The desk's bands, most urgent first (equerry's ``SEVERITY_ORDER``).
_SEVERITY_ORDER = ("interrupt", "today", "review", "fyi")
_ORDER_KIND = {DECISION: 0, MANUAL: 1, QUESTION: 2}
_ORDER_STATE = {OPEN: 0, UNREAD: 1}
_ORDER_WHO = {SESSION: 0, PERSON: 1}

# --------------------------------------------------------------------------------------
# The record


@dataclass(frozen=True)
class Ask:
    """One question or ask, with where and when it was said.

    ``id`` is stable for the life of the thing asked: ``q:<session>:<prompt>:<k>`` for a
    person's question, ``l:<ledger name>:<hash of the words>`` for a ledger's ask,
    ``t:<session>:<prompt>`` for a transcript's. ``turn`` is the id of the prompt record
    of the turn it was said in (its page anchor is ``t-<turn>``, ADR-016); ``links`` may
    hold ``turn`` (a page opening on that turn), ``session`` and ``ledger``. ``refs`` are
    the issue references the words name (``owner/repo#N``).
    """

    id: str
    asked_by: str
    kind: str
    text: str
    state: str = OPEN
    said_at: str = ""
    said_at_basis: str = ""
    session_id: str = ""
    session_name: str = ""
    cwd: str = ""
    turn: str = ""
    answer: str = ""
    answered_at: str = ""
    refs: tuple[str, ...] = ()
    links: Mapping[str, str] = field(default_factory=dict)
    source: str = ""
    severity: str = SEVERITY
    first_seen: str = ""
    last_seen: str = ""
    resolved_at: str = ""

    def as_dict(self) -> dict[str, Any]:
        """JSON-ready form."""
        return {**asdict(self), "refs": list(self.refs), "links": dict(self.links)}

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> Ask:
        """The record from its JSON form; unknown keys are ignored."""
        names = cls.__dataclass_fields__
        kept = {k: v for k, v in data.items() if k in names}
        kept["refs"] = tuple(kept.get("refs") or ())
        kept["links"] = dict(kept.get("links") or {})
        return cls(**kept)

    @property
    def listed(self) -> bool:
        """Whether it is still an open loop."""
        return self.state in LISTED


@dataclass(frozen=True)
class Reading:
    """What one source said on one pass.

    ``asks`` are the records it found, in whatever state it read. ``scopes`` are what it
    read whole (``ledger:<name>``, ``session:<id>``): a known listed ask of a read scope
    that ``asks`` does not hold was withdrawn there. A scope that could not be read is
    absent, so its asks stay as they were. ``problem`` says why a source read nothing.
    """

    asks: tuple[Ask, ...] = ()
    scopes: frozenset[str] = frozenset()
    problem: str = ""
    #: The session ids whose ledger lists asks (every id the ledger names, across
    #: ``/clear`` and restarts): their last turns are not read for asks.
    ledgered: frozenset[str] = frozenset()


# --------------------------------------------------------------------------------------
# Small pure readers

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def said_epoch(stamp: Any) -> float | None:
    """A time as seconds since the epoch, or ``None``: a full ISO time, with or without a
    zone (UTC when none), or a bare date, read as the start of that day in UTC.

    A bare date is a time (the second lesson of #386): dropping it would rank the asks
    that carry one below everything, as if oldest.

    >>> said_epoch("2026-12-04") == said_epoch("2026-12-04T00:00:00Z")
    True
    >>> said_epoch("2026-12-04 14:02") > said_epoch("2026-12-04")
    True
    >>> said_epoch("yesterday") is None
    True
    """
    text = str(stamp or "").strip()
    if not text:
        return None
    if _ISO_DATE.match(text):
        text += "T00:00:00"
    # Python 3.10 reads only ``+01:00``: give a ``+0100`` offset its colon.
    text = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", text.replace("Z", "+00:00"))
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.timestamp()


_REF_RE = re.compile(
    r"(?:https?://github\.com/|(?<![\w./-]))(?P<repo>[A-Za-z0-9][\w.-]*/[\w.-]+?)"
    r"(?:#|/(?:issues|pull)/)(?P<n>\d+)\b"
)


def issue_refs(text: str) -> tuple[str, ...]:
    """The issue and pull-request references in a text, as ``owner/repo#N``, in order.

    >>> issue_refs("see a/b#3 and https://github.com/c/d/issues/12#issuecomment-9")
    ('a/b#3', 'c/d#12')
    >>> issue_refs("docs/adr/025#3")
    ()
    """
    seen: list[str] = []
    for match in _REF_RE.finditer(str(text or "")):
        ref = f"{match['repo']}#{match['n']}"
        if ref not in seen:
            seen.append(ref)
    return tuple(seen)


_DECISION_RE = re.compile(
    r"\b(?:decide|decision|choose|pick|prefer|approve|which (?:one|of|option)|"
    r"should (?:i|we)|shall (?:i|we)|do you want|want me to|ok to|okay to|go ahead|"
    r"yes or no|or (?:not|rather|leave|keep|wait)\b|\bor\b[^?]*\?)",
    re.IGNORECASE,
)
_MANUAL_RE = re.compile(
    r"\b(?:you(?:'ll| will)? need to|needs? your hands|run (?:this|it|the)|please run|"
    r"from (?:a|your) terminal|log ?in|sign in|re-?auth|2fa|paste|install|publish|"
    r"click|approve the|enter the|token|secret|password)\b",
    re.IGNORECASE,
)


def ask_kind(text: str) -> str:
    """``decision``, ``manual`` or ``question``, from the words alone.

    >>> ask_kind("squash or rebase?"), ask_kind("run `npm publish` from a terminal")
    ('decision', 'manual')
    >>> ask_kind("is annals' list_dirs meant to return files?")
    'question'
    """
    if _MANUAL_RE.search(text) and not str(text).rstrip().endswith("?"):
        return MANUAL
    if _DECISION_RE.search(text):
        return DECISION
    if _MANUAL_RE.search(text):
        return MANUAL
    return QUESTION


def _digest(text: str) -> str:
    norm = " ".join(str(text).split()).casefold()
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]


# --------------------------------------------------------------------------------------
# The person's questions: crowsnest's register rows


def from_register_row(row: Mapping[str, Any]) -> Ask | None:
    """One row of ``crowsnest questions --json`` as an ask, or ``None`` for a turn still
    running (``pending``).

    ``unanswered`` is ``open``. An answer (whole, given elsewhere, or ``partly``: in part
    or deferred) probably unread is ``unread``; a whole answer read is ``answered``; a
    partial one read stays ``open``, since part of the question still waits. A sentence
    the register's model did not take for a question (``unsure``) is ``withdrawn``: a new
    one is never kept, and one kept before the model read it is resolved.

    >>> from_register_row({"session_id": "s", "prompt_uuid": "p", "k": 0,
    ...     "question": "Why is CI slow?", "state": "answered",
    ...     "probably_unread": True, "asked_at": "2026-12-01T09:00:00Z"}).state
    'unread'
    """
    state = str(row.get("state") or "")
    if state == "pending":
        return None
    if row.get("unsure"):
        listed = WITHDRAWN
    elif state == "unanswered":
        listed = OPEN
    elif row.get("probably_unread"):
        listed = UNREAD
    elif state == "partly":
        listed = OPEN
    else:
        listed = ANSWERED
    sid, uuid = str(row.get("session_id") or ""), str(row.get("prompt_uuid") or "")
    text = str(row.get("question") or "").strip()
    if not (sid and uuid and text):
        return None
    answer = str(row.get("a_gist") or row.get("answer") or "")
    links = {
        k: str(row[v])
        for k, v in (
            ("turn", "read_url"),
            ("session", "session_url"),
            ("answer", "answered_url"),
        )
        if row.get(v)
    }
    return Ask(
        id=f"q:{sid}:{uuid}:{int(row.get('k') or 0)}",
        asked_by=PERSON,
        kind=QUESTION,
        text=text,
        state=listed,
        said_at=str(row.get("asked_at") or ""),
        said_at_basis="transcript",
        session_id=sid,
        session_name=str(row.get("label") or ""),
        cwd=str(row.get("cwd") or ""),
        turn=uuid,
        answer=_clip(answer, 400),
        answered_at=str(row.get("answered_at") or ""),
        refs=issue_refs(text),
        links=links,
        source="register",
    )


def _clip(text: str, n: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


# --------------------------------------------------------------------------------------
# A session's asks: its ledger

_FIELD_RE = re.compile(r"^([a-z][a-z ]*[a-z]):[ \t]?(.*)$")
_HEADING_RE = re.compile(r"^#{1,6}\s")
_LABEL_RE = re.compile(r"^\*{0,2}[A-Z][\w ]{0,30}\*{0,2}:\s")
#: A value that says there is nothing: "none", "nothing", "n/a", "no questions", with or
#: without a note after it, and no question in it ("None of the drafts is approved;
#: should I merge?" still asks).
_NOTHING_RE = re.compile(
    r"^(?:none|nothing|n/?a|no(?:ne)? (?:open )?questions?|-+|—+)(?:\W|$)",
    re.IGNORECASE,
)


def _says_nothing(item: str) -> bool:
    return bool(_NOTHING_RE.match(item)) and "?" not in item


_STAMPED_RE = re.compile(
    r"^(?P<at>\d{4}-\d{2}-\d{2}(?:[T ][\d:.]+(?:Z|[+-]\d{2}:?\d{2})?)?)\s*(?:·|-|—|:)\s+"
)
#: Ledger fields this module reads, in the order crowsnest writes them.
_LEDGER_FIELDS = (
    "state",
    "state at",
    "last asked",
    "last said",
    "open questions",
    "decisions",
    "sessions",
    "renamed from",
    "renamed to",
    "files touched",
    "not run",
    "stale",
)


def _ledger_fields(text: str) -> dict[str, list[str]]:
    """The ledger's fields above its first heading, each as its raw lines."""
    fields: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in str(text or "").splitlines():
        if re.match(r"^#{2,}\s", line):
            break  # the free part (crowsnest's first ``##``): prose and the person's notes
        match = _FIELD_RE.match(line)
        if match and match[1] in _LEDGER_FIELDS:
            current = fields.setdefault(match[1], [])
            if match[2].strip():
                current.append(match[2])
            continue
        if current is not None:
            current.append(line)
    return fields


def _items(lines: Sequence[str]) -> list[str]:
    """A field's asks: one per bullet; a one-line value is one ask, whatever it opens
    with, if it asks (``PR 12: squash or rebase?``). A line that opens with a ``Label:``
    and asks nothing (``Brief: ...``) is prose that landed under the field, and ends it.
    After a blank line, bullets still count. A line
    ending with a colon introduces the bullets after it and is not an ask."""
    items: list[str] = []
    gap = False
    for line in lines:
        stripped = line.strip()
        if not stripped:
            gap = True
            continue
        bullet = re.match(r"^[-*+]\s+", stripped)
        prose = not bullet and _LABEL_RE.match(stripped) and "?" not in stripped
        if _HEADING_RE.match(stripped) or (not bullet and prose and (gap or not items)):
            if items or gap:
                break
            continue
        if bullet or not items or gap:
            items.append(re.sub(r"^[-*+]\s+", "", stripped))
        else:
            items[-1] += " " + stripped  # a bullet's wrapped continuation
        gap = False
    return [
        i for i in items if i and not _says_nothing(i) and not i.rstrip().endswith(":")
    ]


def _sessions_field(lines: Sequence[str]) -> list[str]:
    """The session ids a ledger's ``sessions`` field names, oldest first."""
    found = []
    for line in lines:
        match = re.match(r"^-?\s*([0-9A-Za-z-]+)@\S*\s+as\s", line.strip())
        if match:
            found.append(match[1])
    return found


def ledger_sessions(text: str) -> list[str]:
    """Every session id a ledger's ``sessions`` field names (a ledger outlives ``/clear``
    and restarts, so it speaks for all of them).

    >>> ledger_sessions("sessions:\\n- 5ef2882a@main as x · first seen 2026-12-01\\n")
    ['5ef2882a']
    """
    return _sessions_field(_ledger_fields(text).get("sessions", ()))


def ledger_asks(
    text: str, *, name: str, written_at: str = "", sessions: Iterable[str] = ()
) -> list[Ask]:
    """The asks a session's ledger lists in its ``open questions`` field.

    Nothing but that field is read: a heading, the free part below the first heading, a
    ``Label:`` line, an empty field and "none" (with or without a note after it) are not
    asks (the third lesson of #386). A bullet may open with its own time
    (``2026-12-04 · ...``), else it takes ``written_at``, the time the ledger was last
    written; either may be a bare date.

    >>> [a.text for a in ledger_asks(
    ...     "open questions: none (both drafts only need review)\\n", name="x")]
    []
    >>> a, = ledger_asks("open questions:\\n- 2026-12-03 · publish the npm package?\\n",
    ...     name="x", written_at="2026-12-04T08:00:00Z")
    >>> a.said_at, a.said_at_basis, a.text
    ('2026-12-03', 'ledger item', 'publish the npm package?')
    """
    fields = _ledger_fields(text)
    known = [*_sessions_field(fields.get("sessions", ())), *sessions]
    session_id = known[-1] if known else ""
    out = []
    for item in _items(fields.get("open questions", ())):
        stamp = _STAMPED_RE.match(item)
        said, basis = (
            (stamp["at"], "ledger item") if stamp else (written_at, "ledger written")
        )
        words = item[stamp.end() :] if stamp else item
        out.append(
            Ask(
                id=f"l:{name}:{_digest(words)}",
                asked_by=SESSION,
                kind=ask_kind(words),
                text=words,
                said_at=said,
                said_at_basis=basis,
                session_id=session_id,
                session_name=name,
                refs=issue_refs(words),
                links={"ledger": name},
                source="ledger",
            )
        )
    return out


# --------------------------------------------------------------------------------------
# A session's asks: its transcript

_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
_SENTENCE_RE = re.compile(r"(?<=[?!.])\s+(?=[\"'(\[*]?[A-Z0-9`])")
_STEP_RE = re.compile(
    r"\b(?:you(?:'ll| will)? need to|needs? your (?:hands|ok|yes|approval|decision)|"
    r"please (?:run|approve|confirm|decide|reply|check|log ?in|sign)|"
    r"waiting (?:on|for) you|over to you|your call|let me know (?:if|whether|which))\b",
    re.IGNORECASE,
)
#: A hand-over sentence shorter than this ("That's your call.") says nothing of what.
MIN_STEP_WORDS = 6
_NEGATED_RE = re.compile(
    r"(?:\b(?:not|no longer|never)|n't)\s+(?:\w+\s+){0,2}(?:waiting|need)|"
    r"\bnothing\b[^.?!]{0,30}\b(?:you|yours)\b",
    re.IGNORECASE,
)
#: The most asks one reply yields.
MAX_REPLY_ASKS = 3


def reply_asks(text: str) -> tuple[str, ...]:
    """The sentences at the end of a session's reply that ask something of the person.

    A sentence asks when it ends with ``?`` (three words or more) or hands something
    over ("you'll need to", "please run", "your call"). Only the last paragraph is
    read, leaving out code, quoted lines and a rule (a reply's footer) and tables.

    >>> reply_asks("Done: PR 12 is green.\\n\\nShould I merge it now, or wait for CI?")
    ('Should I merge it now, or wait for CI?',)
    >>> reply_asks("Why did it fail? A stale cache.\\n\\nFixed and merged.")
    ()
    """
    body = _FENCE_RE.sub("\n\n", str(text or ""))
    paragraphs = [
        p
        for p in re.split(r"\n[ \t]*\n", body)
        if p.strip() and not p.lstrip().startswith((">", "|", "---"))
    ]
    # The last paragraph only: a session ends with what it needs, and a question asked
    # and answered earlier in the reply ("Why did it fail? A stale cache.") is not an ask.
    return tuple(_asks_in(paragraphs[-1])[-MAX_REPLY_ASKS:]) if paragraphs else ()


def _asks_in(para: str) -> list[str]:
    found: list[str] = []
    for line in para.splitlines():
        line = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", line).strip()
        if not line or line.startswith((">", "|")) or _HEADING_RE.match(line):
            continue
        for sentence in _SENTENCE_RE.split(line):
            bare = sentence.strip().rstrip("*_ ")
            asks = (bare.endswith("?") and len(bare.split()) >= 3) or (
                bool(_STEP_RE.search(bare))
                and len(bare.split()) >= MIN_STEP_WORDS
                and not _NEGATED_RE.search(bare)
            )
            if asks and bare not in found:
                found.append(bare)
    return found


def transcript_ask(
    found: Sequence[Any], *, session: str, name: str = "", cwd: str = ""
) -> tuple[Ask | None, str]:
    """``(ask, last typed at)`` for one session's exchanges (:func:`openloops.exchanges.
    exchanges`): what its last turn asked of the person, if it asked anything, and when
    the person last typed in it.

    The last turn that said something counts only if the person typed in the session at
    some point and has not typed since (a later typed prompt answers it in conversation),
    and only if it was not answering another session: its reply went to that session, and
    it replaced whatever the turn before it asked (a relayed answer arrives that way).

    >>> from openloops.exchanges import Exchange
    >>> ex = [Exchange("s", "u1", "human", "2026-12-01T09:00:00Z", "fix it",
    ...     reply="Fixed.\\n\\nShould I also bump the version?")]
    >>> ask, typed = transcript_ask(ex, session="s")
    >>> ask.text, ask.turn, typed
    ('Should I also bump the version?', 'u1', '2026-12-01T09:00:00Z')
    """
    human = [e for e in found if e.origin == "human"]
    typed = human[-1].asked_at if human else ""
    if not human:
        return None, typed
    tail = [e for e in found if not typed or e.asked_at >= typed]
    turns = [e for e in tail if e.reply]
    if not turns or turns[-1].origin == "peer":
        return None, typed
    last = turns[-1]
    asked = reply_asks(last.reply)
    if not asked:
        return None, typed
    text = " ".join(asked)
    return (
        Ask(
            id=f"t:{session}:{last.uuid}",
            asked_by=SESSION,
            kind=ask_kind(text),
            text=text,
            said_at=last.replied_at or last.asked_at,
            said_at_basis="transcript",
            session_id=session,
            session_name=name,
            cwd=cwd,
            turn=last.uuid,
            refs=issue_refs(text),
            source="transcript",
        ),
        typed,
    )


# --------------------------------------------------------------------------------------
# Keeping records: merge, dedup, order


def covered_by(refs: Iterable[str]) -> Callable[[Ask], bool]:
    """``ask -> bool``: whether the ask names one of these issue references (case
    ignored), so it is already on the board as that issue.

    >>> covered_by(["A/b#1"])(Ask("x", SESSION, MANUAL, "run it: a/b#1", refs=("a/b#1",)))
    True
    """
    known = {r.casefold() for r in refs}
    return lambda ask: any(r.casefold() in known for r in ask.refs)


def merge(
    previous: Mapping[str, Ask],
    readings: Iterable[Reading],
    *,
    now: str,
    covered: Callable[[Ask], bool] | None = None,
    forget_days: float = DFLT_FORGET_DAYS,
) -> dict[str, Ask]:
    """The records after one pass: the previous ones, updated by what the sources read.

    - A new ask is kept only if it is listed (a question already answered and read is
      not an open loop), and gets ``first_seen``.
    - A known ask takes the state a source read now, unless the person dropped it, or it
      is a turn's ask already resolved (a replaced turn stays replaced), or it is filed
      and the owed issues could not be read this pass.
    - A known listed ask that a source read the scope of, and did not find, is
      ``withdrawn``. One whose scope was not read (a ledger that could not be opened, a
      question past the register's window, a transcript the CLI deleted) stays as it was:
      nothing is forgotten for not being seen (no age-out).
    - A session's listed ask that ``covered`` says names an owed issue is ``filed``; a
      person's question is never filed for mentioning an issue. A filed ask a source
      still lists reopens when the issue is no longer owed.
    - A resolved record not seen for ``forget_days`` is let go, except a dropped one,
      which is kept so that a source still listing it cannot bring it back.

    >>> a = Ask("l:x:1", SESSION, DECISION, "squash?", said_at="2026-12-01",
    ...         source="ledger", links={"ledger": "x"})
    >>> kept = merge({}, [Reading((a,), frozenset({"ledger:x"}))], now="2026-12-02")
    >>> kept["l:x:1"].first_seen
    '2026-12-02'
    >>> merge(kept, [Reading((), frozenset({"ledger:x"}))], now="2026-12-03")["l:x:1"].state
    'withdrawn'
    """
    out = dict(previous)
    seen: set[str] = set()
    scopes: set[str] = set()
    for reading in readings:
        scopes |= set(reading.scopes)
        for ask in reading.asks:
            seen.add(ask.id)
            old = out.get(ask.id)
            if old is None:
                if ask.listed:
                    out[ask.id] = replace(ask, first_seen=now, last_seen=now)
                continue
            if _sticky(old) or (old.state == FILED and covered is None):
                out[ask.id] = replace(old, last_seen=now)
                continue
            resolved_at = (
                now if (ask.state in RESOLVED and old.listed) else old.resolved_at
            )
            if ask.listed:
                resolved_at = ""
            out[ask.id] = replace(
                ask,
                first_seen=old.first_seen or now,
                last_seen=now,
                resolved_at=resolved_at,
                links={**old.links, **ask.links},
            )
    for key, ask in list(out.items()):
        if ask.listed and key not in seen and _scope(ask) in scopes:
            out[key] = replace(ask, state=WITHDRAWN, resolved_at=now)
        ask = out[key]
        if (
            ask.listed
            and ask.asked_by == SESSION
            and covered is not None
            and covered(ask)
        ):
            out[key] = replace(ask, state=FILED, resolved_at=now)
    horizon = (said_epoch(now) or 0) - forget_days * 86400
    return {
        k: a
        for k, a in out.items()
        if a.listed
        or a.state == DROPPED
        or (said_epoch(a.last_seen or a.resolved_at) or 0) >= horizon
    }


def _sticky(old: Ask) -> bool:
    """A resolution no later reading undoes: the person's drop, and a turn's ask once
    answered or replaced (that turn is over)."""
    return old.state == DROPPED or (
        old.source == "transcript" and old.state in RESOLVED
    )


def _scope(ask: Ask) -> str:
    if ask.source == "ledger":
        return f"ledger:{ask.links.get('ledger') or ask.session_name}"
    if ask.source == "transcript":
        return f"session:{ask.session_id}"
    return ""  # the register: a row leaves its window, which says nothing about it


def rank(asks: Iterable[Ask]) -> list[Ask]:
    """The listed asks, most pressing first: by severity in the desk's order (every ask is
    ``review``, below ``today`` where escalations are), then sessions' asks before the person's own
    questions, decisions before manual steps before questions, unanswered before unread,
    then the newest words first (a bare date counts as its day).

    >>> rows = [Ask("1", PERSON, QUESTION, "a?", said_at="2026-12-04"),
    ...         Ask("2", SESSION, QUESTION, "b?", said_at="2026-12-01T10:00:00Z"),
    ...         Ask("3", SESSION, QUESTION, "c?", said_at="2026-12-03")]
    >>> [a.id for a in rank(rows)]
    ['3', '2', '1']
    """
    return sorted(
        (a for a in asks if a.listed),
        key=lambda a: (
            _SEVERITY_ORDER.index(a.severity) if a.severity in _SEVERITY_ORDER else 9,
            _ORDER_WHO.get(a.asked_by, 9),
            _ORDER_KIND.get(a.kind, 9),
            _ORDER_STATE.get(a.state, 9),
            -(said_epoch(a.said_at) or 0.0),
            a.id,
        ),
    )


def drop(store: MutableMapping[str, str], ask_id: str, *, now: str) -> Ask:
    """Mark one ask ``dropped`` in ``store`` (the person no longer wants it listed); a
    prefix of an id is enough when it names one ask. Raises ``KeyError`` otherwise."""
    records = _load(store)
    matches = [k for k in records if k == ask_id] or [
        k for k in records if k.startswith(ask_id)
    ]
    if len(matches) != 1:
        raise KeyError(
            f"no ask {ask_id!r}"
            if not matches
            else f"{ask_id!r} names {len(matches)} asks"
        )
    done = replace(records[matches[0]], state=DROPPED, resolved_at=now, last_seen=now)
    store[_key(done.id)] = json.dumps(done.as_dict(), sort_keys=True)
    return done


# --------------------------------------------------------------------------------------
# The store


def asks_store(
    rootdir: str | Path | None = None, *, create: bool = True
) -> MutableMapping[str, str]:
    """The default store: one JSON file per ask under ``<data dir>/asks/records/``.

    Any ``MutableMapping[str, str]`` works in its place (a ``dict`` in tests). With
    ``create=False`` a store that does not exist yet is an empty ``dict`` and nothing is
    made on disk: a read creates no folder.
    """
    from openloops.store import AtomicTextFiles, data_dir

    root = Path(rootdir).expanduser() if rootdir else data_dir() / "asks" / "records"
    if not create and not root.is_dir():
        return {}
    return AtomicTextFiles(root)


def _key(ask_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", ask_id) + ".json"


def _load(store: Mapping[str, str]) -> dict[str, Ask]:
    out = {}
    for key in list(store):
        if not key.endswith(".json"):
            continue
        try:
            ask = Ask.from_mapping(json.loads(store[key]))
        except (KeyError, ValueError, TypeError):
            continue
        out[ask.id] = ask
    return out


def _save(
    store: MutableMapping[str, str], before: Mapping[str, Ask], after: Mapping[str, Ask]
) -> None:
    for ask_id, ask in after.items():
        if before.get(ask_id) != ask:
            store[_key(ask_id)] = json.dumps(ask.as_dict(), sort_keys=True)
    for ask_id in set(before) - set(after):
        store.pop(_key(ask_id), None)


def load(store: Mapping[str, str] | None = None) -> dict[str, Ask]:
    """Every kept record, by id."""
    return _load(asks_store() if store is None else store)


# --------------------------------------------------------------------------------------
# The sources (I/O, each a seam of :func:`refresh`)


def register_rows(
    *, run: Callable[..., Any] = subprocess.run, timeout: float = 180
) -> list[dict]:
    """The person's questions from crowsnest's register: ``crowsnest questions --json
    --all-homes``. Reads only; calls no model. Raises ``RuntimeError`` when crowsnest is
    not installed or fails."""
    try:
        done = run(
            ["crowsnest", "questions", "--json", "--all-homes"],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError:
        raise RuntimeError("crowsnest is not installed") from None
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"crowsnest questions took over {timeout:.0f}s") from None
    if done.returncode:
        raise RuntimeError(f"crowsnest questions exited {done.returncode}")
    data = json.loads(done.stdout or "{}")
    return list(data.get("questions") or [])


def dflt_ledger_dir() -> Path:
    """crowsnest's ledger folder: ``$CROWSNEST_DATA_DIR/ledger``, else
    ``$XDG_DATA_HOME/crowsnest/ledger``, else ``~/.local/share/crowsnest/ledger``."""
    base = os.environ.get("CROWSNEST_DATA_DIR")
    if base:
        return Path(base).expanduser() / "ledger"
    xdg = os.environ.get("XDG_DATA_HOME")
    root = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "share"
    return root / "crowsnest" / "ledger"


def dflt_projects_dirs() -> list[Path]:
    """Every Claude Code home's transcript folder: ``CLAUDE_PROJECTS_DIR`` if set, else
    ``~/.claude/projects`` and each ``~/.claude-*/projects`` beside it."""
    env = os.environ.get("CLAUDE_PROJECTS_DIR")
    if env:
        return [Path(env).expanduser()]
    home = Path.home()
    found = [home / ".claude" / "projects", *sorted(home.glob(".claude-*/projects"))]
    return [p for p in found if p.is_dir()]


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds")


def read_ledgers(
    ledger_dir: str | Path | None = None,
    *,
    since: float,
    follow: Iterable[str] = (),
) -> Reading:
    """The asks of every ledger written since ``since`` (epoch), and of the ledgers named
    in ``follow`` (those with an ask still listed, dropped or filed), however old. The
    reading's ``ledgered`` holds every session id a ledger with asks names."""
    root = Path(ledger_dir) if ledger_dir else dflt_ledger_dir()
    follow = set(follow)
    try:
        paths = sorted(root.glob("*.md"))
    except OSError as exc:
        return Reading(problem=f"ledgers: {exc}")
    if not root.is_dir():
        return Reading(problem=f"ledgers: no folder {root.name!r}")
    asks: list[Ask] = []
    scopes = set()
    ledgered: set[str] = set()
    for path in paths:
        name = path.stem
        if name.startswith("_"):
            continue
        try:
            mtime = path.stat().st_mtime
            if mtime < since and name not in follow:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue  # unreadable now: its asks stay as they were
        scopes.add(f"ledger:{name}")
        found = ledger_asks(text, name=name, written_at=_iso(mtime))
        asks.extend(found)
        if found:
            ledgered.update(ledger_sessions(text))
    return Reading(tuple(asks), frozenset(scopes), ledgered=frozenset(ledgered))


def _cache_store() -> MutableMapping[str, str]:
    from openloops.store import AtomicTextFiles, data_dir

    return AtomicTextFiles(data_dir() / "asks" / "transcripts")


def read_transcripts(
    projects_dirs: Iterable[str | Path] | None = None,
    *,
    since: float,
    follow: Iterable[str] = (),
    known: Mapping[str, Ask] | None = None,
    cache: MutableMapping[str, str] | None = None,
    ledgered: Iterable[str] = (),
) -> Reading:
    """What each session's last turn asked, for every transcript written since ``since``
    and every session in ``follow``; a transcript unchanged since the last pass is read
    from ``cache``.

    A known ask of a session read again is ``answered`` when the person typed after it,
    and left to :func:`merge` (withdrawn) when a later turn replaced it. A session whose
    id begins with one in ``ledgered`` (its ledger lists asks) yields nothing here: the
    ledger is the session's own list, and the turn usually repeats it.
    """
    from openloops.exchanges import exchanges, load_records
    from openloops.transcripts import _titles

    dirs = [Path(p) for p in (projects_dirs or dflt_projects_dirs())]
    follow, ledgered = set(follow), tuple(s for s in ledgered if s)
    by_session: dict[str, list[Ask]] = {}
    for old in (known or {}).values():
        if old.source == "transcript":
            by_session.setdefault(old.session_id, []).append(old)
    cache = _cache_store() if cache is None else cache
    asks: list[Ask] = []
    scopes = set()
    for root in dirs:
        try:
            paths = list(root.glob("*/*.jsonl"))
        except OSError:
            continue
        for path in paths:
            session = path.stem
            try:
                stat = path.stat()
            except OSError:
                continue
            if stat.st_mtime < since and session not in follow:
                continue
            key = hashlib.sha1(str(path).encode()).hexdigest()[:20] + ".json"
            stamp = [stat.st_mtime, stat.st_size]
            try:
                doc = json.loads(cache[key]) if key in cache else {}
            except (ValueError, OSError):
                doc = {}
            if doc.get("stamp") != stamp:
                try:
                    records = load_records(path)
                except OSError:
                    continue
                custom, _ai = _titles(records)
                cwd = next((str(r["cwd"]) for r in records if r.get("cwd")), "")
                name = custom or Path(cwd).name
                ask, typed = transcript_ask(
                    exchanges(records), session=session, name=name, cwd=cwd
                )
                doc = {
                    "stamp": stamp,
                    "typed": typed,
                    "ask": ask.as_dict() if ask else None,
                }
                try:
                    cache[key] = json.dumps(doc)
                except OSError:
                    pass
            scopes.add(f"session:{session}")
            typed = str(doc.get("typed") or "")
            current = Ask.from_mapping(doc["ask"]) if doc.get("ask") else None
            for old in by_session.get(session, ()):
                said, at = said_epoch(old.said_at), said_epoch(typed)
                if said is not None and at is not None and at > said:
                    asks.append(replace(old, state=ANSWERED, answered_at=typed))
            if current and not (ledgered and session.startswith(ledgered)):
                asks.append(current)
    return Reading(tuple(asks), frozenset(scopes))


def owed_refs(*, owners: Sequence[str] | None = None) -> set[str]:
    """The references of the open ``manual-task`` issues (one ``gh`` search per owner,
    nothing verified or run). Raises on failure."""
    from openloops.obligations import configured_owners, gh_issues

    rows = gh_issues(owners=list(owners or configured_owners()))
    out = set()
    for row in rows:
        repo = (row.get("repository") or {}).get("nameWithOwner") or ""
        if repo and row.get("number"):
            out.add(f"{repo}#{row['number']}")
    return out


# --------------------------------------------------------------------------------------
# One pass


def refresh(
    *,
    store: MutableMapping[str, str] | None = None,
    questions: Callable[[], Iterable[Mapping]] | None = None,
    ledgers: Callable[..., Reading] | None = None,
    transcripts: Callable[..., Reading] | None = None,
    filed: Callable[[], Iterable[str]] | None = None,
    now: float | None = None,
    discover_days: float = DFLT_DISCOVER_DAYS,
) -> dict[str, Any]:
    """Read every source once, merge into the kept records, and save them.

    Each source is one keyword, defaulting to the real one: ``questions`` (the register's
    rows, :func:`register_rows`), ``ledgers`` (:func:`read_ledgers`), ``transcripts``
    (:func:`read_transcripts`) and ``filed`` (the owed issue references,
    :func:`owed_refs`). A source that fails is reported in ``sources`` and changes
    nothing it would have read. Returns ``{"records": {...}, "sources": {...}}``.
    """
    import time

    now = time.time() if now is None else now
    stamp = _iso(now)
    since = now - discover_days * 86400
    store = asks_store() if store is None else store
    before = _load(store)
    kept = [a for a in before.values() if a.listed or a.state in (DROPPED, FILED)]
    sources: dict[str, str] = {}
    readings: list[Reading] = []

    def attempt(name: str, fn: Callable[[], Reading]) -> Reading:
        try:
            got = fn()
        except Exception as exc:  # any failure of a source is reported, never raised
            sources[name] = f"failed: {exc}"
            return Reading()
        sources[name] = got.problem or f"read {len(got.asks)}"
        return got

    def from_register() -> Reading:
        rows = list((questions or register_rows)())
        return Reading(tuple(a for a in map(from_register_row, rows) if a))

    readings.append(attempt("questions", from_register))
    ledger_reading = attempt(
        "ledgers",
        lambda: (ledgers or read_ledgers)(
            since=since,
            follow={a.links.get("ledger", "") for a in kept if a.source == "ledger"},
        ),
    )
    readings.append(ledger_reading)
    if sources["ledgers"].startswith("failed") or ledger_reading.problem:
        # Without the ledgers, the sessions they speak for are unknown, and their last
        # turns would be read as asks the ledgers already list.
        sources["transcripts"] = "skipped: the ledgers could not be read"
    else:
        readings.append(
            attempt(
                "transcripts",
                lambda: (transcripts or read_transcripts)(
                    since=since,
                    follow={a.session_id for a in kept if a.source == "transcript"},
                    known=before,
                    ledgered=ledger_reading.ledgered,
                ),
            )
        )
    covered = None
    try:
        covered = covered_by((filed or owed_refs)())
        sources["filed"] = "read"
    except Exception as exc:
        sources["filed"] = f"failed: {exc}"
    after = merge(before, readings, now=stamp, covered=covered)
    # A drop made while the sources were being read (they can take minutes) wins.
    for ask_id, ask in _load(store).items():
        if ask.state == DROPPED and ask_id in after and after[ask_id].state != DROPPED:
            after[ask_id] = ask
            before = {**before, ask_id: ask}
    _save(store, before, after)
    meta = {"refreshed_at": stamp, "sources": sources}
    try:
        store["_meta.json.txt"] = json.dumps(meta)
    except (OSError, KeyError):
        pass
    return {"records": after, **meta}


def last_refresh(store: Mapping[str, str] | None = None) -> dict[str, Any]:
    """``{"refreshed_at", "sources"}`` of the last :func:`refresh`, ``{}`` if none."""
    store = asks_store() if store is None else store
    try:
        return json.loads(store["_meta.json.txt"])
    except (KeyError, ValueError, OSError):
        return {}
