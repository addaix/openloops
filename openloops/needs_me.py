"""What needs me: one ranked list of the exceptions across every source (#387).

Each **source** turns one kind of record into rows; :func:`rank` orders them; and
:func:`needs_me` runs the sources and returns the ranked rows with a per-source report, so
a source that failed is said, never read as "nothing needs you". The same rows feed the
board's Needs me view (``needs-me.json``, written by :func:`write_board`) and the weekly
review packet (:func:`review_packet`), so the two never disagree.

A row is a flat, JSON-ready dict:

``id`` (stable: ``source:ref``), ``source``, ``kind`` (``loop``, ``decision``, ``task``,
``ask``, ``question``, ``capture``, ``waiting``, ``answer``, ``draft``,
``reply``), ``tier`` (one of :data:`TIERS`), ``severity`` (one of
:data:`SEVERITIES`), ``title``, ``why`` (one line: why it is here now), ``url`` (or
``None``), ``ref`` (an issue ``owner/repo#N``, a loop id, a pile number), ``at`` (since
when it has needed you, ISO), and ``act`` (the one command or tap that answers it, or
``""``).

The order is the tiers first, then severity, then the oldest: escalations (a deadline
passed, a reminder that stopped pushing) above what a triage judged urgent, above decisions, above reminders that came back,
above manual tasks that free other work, above what sessions asked (an ask never outranks
an escalation, or the asks fill the top), above the other open manual tasks, above
captures not yet sorted.

>>> from datetime import datetime, timezone
>>> now = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
>>> rows = [
...     {"id": "pile:5", "tier": "capture", "severity": "low", "at": "2026-12-01T00:00:00Z", "ref": "5", "title": "a"},
...     {"id": "loop:x", "tier": "escalated", "severity": "high", "at": "2026-12-09T00:00:00Z", "ref": "x", "title": "b"},
... ]
>>> [r["id"] for r in rank(rows)]
['loop:x', 'pile:5']
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from openloops import loops as _loops

__all__ = [
    "coming_rows",
    "icebox_rows",
    "TIERS",
    "SEVERITIES",
    "TIER_LABELS",
    "NEEDS_ME_FILE",
    "DFLT_STALE_TASK",
    "DFLT_STALE_CAPTURE",
    "rank",
    "loop_rows",
    "task_rows",
    "pile_rows",
    "ask_rows",
    "default_sources",
    "weekly_sources",
    "SourceMissing",
    "scrubbed",
    "settle",
    "settled_text",
    "board_work",
    "needs_me",
    "write_board",
    "review_packet",
    "render_text",
]

#: The tiers, most urgent first. A row's tier is set by its source.
TIERS = ("escalated", "now", "decide", "fired", "unblock", "asks", "task", "capture")
#: What each tier is called on a page.
TIER_LABELS = {
    "escalated": "Past due or stopped reminding",
    "now": "Judged urgent",
    "decide": "Decisions",
    "fired": "Reminders that came back",
    "unblock": "Tasks that free other work",
    "asks": "Asked in sessions",
    "task": "Other tasks",
    "capture": "Captures to sort",
}
SEVERITIES = ("high", "medium", "low")
#: Where a triage sends what the person need not see now (:func:`openloops.triage.reach`).
SETTLED = ("agent", "own-steps", "close")
#: The severity of an item a triage sent to the person, by the urgency it judged.
_SEVERITY_OF = {"soon": "medium", "later": "low"}
#: The severity of a task by its body's ``Impact`` word (:data:`openloops.task_body.IMPACTS`).
_SEVERITY_OF_IMPACT = {
    "irreversible": "high",
    "costly": "high",
    "reversible": "medium",
}
#: Said of a task whose ``Impact`` word alone makes it high, and of one a triage judged so.
_COSTLY = "costly to leave"
_IMPORTANT = "judged important"
#: The file the board's Needs me view reads, beside ``tasks.json``.
NEEDS_ME_FILE = "needs-me.json"
#: A manual task with no check for this long says so ("not checked for 3 weeks").
DFLT_STALE_TASK = timedelta(days=14)
#: A capture older than this is overdue for sorting (it rises to medium).
DFLT_STALE_CAPTURE = timedelta(days=3)

#: The sources whose rows never leave the machine, whoever asks for the list.
LOCAL_ONLY = frozenset({"drafts", "owed", "asked", "awaited"})

Row = dict[str, Any]
Source = Callable[[datetime], Iterable[Mapping[str, Any]]]


def _iso(value: Any) -> str | None:
    """An ISO time with a ``Z``, from a datetime or a stored string (a bare date is midnight UTC)."""
    if not value:
        return None
    if (
        isinstance(value, str) and len(value.strip()) == 10
    ):  # a bare date: that day, UTC
        value = f"{value.strip()}T00:00:00Z"
    try:
        return _loops.iso(_loops.to_utc(value))
    except (TypeError, ValueError):
        try:
            return _loops.iso(_loops.to_utc(f"{value}T00:00:00Z"))
        except (TypeError, ValueError):
            return None


def _days(now: datetime, then: str | None) -> int | None:
    if not then:
        return None
    return max(0, (now - _loops.to_utc(then)).days)


def _ago(days: int | None) -> str:
    if days is None:
        return ""
    if days == 0:
        return "today"
    if days < 14:
        return f"{days} day{'s' if days != 1 else ''} ago"
    return f"{days // 7} weeks ago"


def _row(source: str, ref: str, **fields: Any) -> Row:
    """A row with every key present, so every surface can read every row the same way."""
    row = {
        "id": f"{source}:{ref}",
        "source": source,
        "kind": "",
        "tier": "task",
        "severity": "medium",
        "title": "",
        "why": "",
        "url": None,
        "ref": ref,
        "issue": None,
        "at": None,
        "act": "",
    }
    row.update(fields)
    row["title"] = " ".join(str(row["title"]).split())
    return row


# -- ranking ------------------------------------------------------------------------


def _issue_key(ref: Any) -> str | None:
    """``owner/repo#N`` in lower case when ``ref`` names an issue, else ``None``."""
    text = str(ref or "").strip().lower()
    return text if "/" in text and "#" in text else None


def rank(
    rows: Iterable[Mapping[str, Any]],
    *,
    tiers: tuple[str, ...] = TIERS,
) -> list[Row]:
    """The rows in order, an issue named by two rows kept once (in its higher tier), each
    numbered ``rank`` from 1. Pure.

    A row with a tier not in ``tiers`` goes last, never dropped. Rows merge on an issue
    (``issue``, else ``ref``) only across sources: two asks about one issue stay two rows,
    and the merged row keeps the others' title and why under ``merged``.
    """
    tier_of = {t: i for i, t in enumerate(tiers)}
    sev_of = {s: i for i, s in enumerate(SEVERITIES)}

    def key(row: Mapping[str, Any]) -> tuple:
        return (
            tier_of.get(row.get("tier"), len(tiers)),
            sev_of.get(row.get("severity"), len(SEVERITIES)),
            row.get("at") or "9999",
            str(row.get("title") or ""),
            str(row.get("id") or ""),
        )

    kept: dict[str, Row] = {}
    for row in sorted((dict(r) for r in rows), key=key):
        own = f"{row.get('source')}:{row.get('id')}"
        issue = _issue_key(row.get("issue") or row.get("ref"))
        first = kept.get(issue) if issue else None
        if first is not None and first.get("source") != row.get("source"):
            first.setdefault("also", []).append(row.get("source"))
            first.setdefault("merged", []).append(
                {
                    "source": row.get("source"),
                    "title": row.get("title"),
                    "why": row.get("why"),
                }
            )
            continue
        if issue and first is None:
            kept[issue] = row
        else:
            kept[own if own not in kept else f"{own}:{len(kept)}"] = row
    return [{**row, "rank": i} for i, row in enumerate(kept.values(), start=1)]


def settle(
    rows: Iterable[Mapping[str, Any]], places: Mapping[str, Mapping[str, Any]]
) -> tuple[list[Row], list[Row]]:
    """*rows* as ``(kept, settled)``: a settled one says where a triage sent it, in its own
    ``settled``. Pure.

    *places* gives a row id its place (:mod:`openloops.triage_places`); a row without one,
    or that says something else than when it was judged, stays as it is. Of what the person
    is to see, one judged ``now`` has its own tier, below what is past due, and the judged
    urgency sets the severity of the others, but never lowers a ``high`` one. A judged
    importance counts too: ``high`` makes the row high within its tier, and another one
    replaces what the task's own ``Impact`` word gave it, which was a guess made when it was
    filed. Never settled: a reminder, which the person set; anything past due; the person's own step
    when it is urgent; a duplicate when the item it repeats is not among *rows* or, for an
    urgent one, not among those kept.

    >>> from openloops.triage_places import print_of
    >>> rows = [{'id': i, 'source': 'tasks', 'tier': 'task'} for i in 'abc']
    >>> place = lambda i, **k: {'item': i, 'print': print_of(rows[0]), **k}
    >>> kept, settled = settle(rows, {'a': place('a', to='agent'),
    ...                               'b': place('b', to='owner', urgency='now')})
    >>> [(r['id'], r['tier']) for r in kept], [(r['id'], r['settled']) for r in settled]
    ([('b', 'now'), ('c', 'task')], [('a', 'agent')])
    """
    from openloops.triage_places import print_of

    def place_of(row: Mapping[str, Any]) -> Mapping[str, Any]:
        place = places.get(str(row.get("id"))) or {}
        own = row.get("source") == "loops" or row.get("tier") == "escalated"
        return {} if own or place.get("print") != print_of(row) else place

    rows = [dict(r) for r in rows]
    here = {p["item"] for r in rows if (p := places.get(str(r.get("id"))))}
    settled_ids, shown = set(), set()
    for row in sorted(rows, key=lambda r: bool(place_of(r).get("repeats"))):
        place = place_of(row)  # what repeats another item is looked at after that item
        to, now = place.get("to"), place.get("urgency") == "now"
        if repeats := place.get("repeats"):
            settled = repeats in (shown if now else here)
        else:
            settled = to in SETTLED and not (to == "own-steps" and now)
        if settled:
            settled_ids.add(id(row))
        elif known := places.get(str(row.get("id"))):
            shown.add(known["item"])
    kept, left = [], []
    for row in rows:
        place = place_of(row)
        if id(row) in settled_ids:
            left.append({**row, "settled": place["to"]})
            continue
        importance = place.get("importance")
        if importance in ("medium", "low") and row.get("unweighed"):
            row = {**row, "severity": row["unweighed"],
                   "why": str(row.get("why")).removesuffix(f"; {_COSTLY}")}  # fmt: skip
        if place.get("urgency") == "now":
            row = {**row, "tier": "now", "severity": "high"}
        elif importance == "high" and row.get("severity") != "high":
            why = "; ".join(filter(None, [row.get("why"), _IMPORTANT]))
            row = {**row, "severity": "high", "why": why}
        elif place.get("to") == "owner" and row.get("severity") != "high":
            urgency = place.get("urgency")
            row = {**row, "severity": _SEVERITY_OF.get(urgency, row.get("severity"))}
        kept.append(row)
    return kept, left


def _untagged(
    whole: Iterable[Mapping[str, Any]], kept: Iterable[Mapping[str, Any]]
) -> list[Row]:
    """*whole* (kept and settled rows, ranked), where a settled row that took in one of
    *kept* says ``settled`` no more: a part of it is for the person."""
    whole = [dict(r) for r in whole]
    apart = {r.get("id") for r in whole}
    taken = {_issue_key(r.get("issue") or r.get("ref"))
             for r in kept if r.get("id") not in apart}  # fmt: skip
    for row in whole:
        if row.get("also") and _issue_key(row.get("issue") or row.get("ref")) in taken:
            row.pop("settled", None)
    return whole


# -- sources (pure over their records) -----------------------------------------------


def _addresses(loop: _loops.Loop) -> dict[str, Any]:
    """``url`` (the first thing the loop is about) and ``links`` (all of them)."""
    from openloops.remind import links_of

    links = links_of(loop)
    return {"url": links[0]["url"], "links": links} if links else {}


def loop_rows(
    loops: Iterable[_loops.Loop],
    now: datetime,
    *,
    rearm: _loops.Rearm = _loops.DFLT_REARM,
) -> list[Row]:
    """Reminders that need you: past their deadline, came back unanswered, or still on
    the In list (a capture or an agent's proposal). Pure.

    A loop that fired and will not push again (its re-arm cap spent, too old, #389) is an
    escalation: nothing else will bring it back.
    """
    now = _loops.to_utc(now)
    rows = []
    for loop in loops:
        if not loop.open:
            continue
        act = f"ol done {loop.id}"
        fired = _loops.fired_at(loop)
        due = _loops.to_utc(loop.due) if loop.due else None
        if due and due < now:
            rows.append(_row("loops", loop.id, **_addresses(loop), kind="loop", tier="escalated",
                             severity="high", title=loop.title,
                             why=f"was due {_ago(_days(now, loop.due))}",
                             at=_iso(loop.due), act=act))  # fmt: skip
        elif fired is not None:
            pushes = _loops.rearms(loop) + 1
            coming = loop.state == "submitted" or _loops.rearm_left(loop, now, rearm)
            if coming:
                why = f"came back unanswered ({pushes} push{'es' if pushes > 1 else ''}); it comes back again"
                tier, severity = "fired", "medium"
            else:
                why = f"came back {_ago(_days(now, _loops.iso(fired)))} and stopped reminding ({pushes} push{'es' if pushes > 1 else ''})"
                tier, severity = "escalated", "medium"
            rows.append(_row("loops", loop.id, **_addresses(loop), kind="loop", tier=tier, severity=severity,
                             title=loop.title, why=why, at=_loops.iso(fired), act=act))  # fmt: skip
        elif loop.proposed_by or loop.list == "in":
            why = (
                f"proposed by {loop.proposed_by}: accept, change or drop"
                if loop.proposed_by
                else "captured, not clarified"
            )
            rows.append(_row("loops", loop.id, **_addresses(loop), kind="capture", tier="capture",
                             severity="low", title=loop.title, why=why,
                             at=_iso(loop.created),
                             act=f"ol organise {loop.id} next" + (" --accept" if loop.proposed_by else "")))  # fmt: skip
    return rows


#: How far ahead the board lists reminders still to come, so a tap on a hidden push
#: finds its loop there (the board is rebuilt hourly; a push is set hours ahead).
#: As far as a reminder is handed to its channel, so one already in a list has its row.
DFLT_COMING_AHEAD = _loops.MAX_HORIZON


def coming_rows(
    loops: Iterable[_loops.Loop],
    now: datetime,
    *,
    ahead: timedelta = DFLT_COMING_AHEAD,
    listed: Iterable[str] = (),
) -> list[Row]:
    """Open reminders set to push within ``ahead`` (or pushed and not yet answered), not
    already in ``listed`` (loop ids with a row of their own). Not ranked and not counted:
    they are what a hidden push's tap opens on the board (``#needs?loop=ID``). Pure.

    >>> now = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
    >>> soon = _loops.new_loop("Listen", now=now, id="l-1", remind_at="2026-12-14T18:00:00Z")
    >>> later = _loops.new_loop("Later", now=now, id="l-2", remind_at="2026-12-20T09:00:00Z")
    >>> [(r["ref"], r["tier"], r["why"]) for r in coming_rows([soon, later], now)]
    [('l-1', 'coming', 'reminds you at 2026-12-14T18:00:00Z')]
    """
    now = _loops.to_utc(now)
    skip = set(listed)
    rows = []
    for loop in loops:
        if not loop.open or loop.id in skip or not loop.remind_at:
            continue
        at = _loops.to_utc(loop.remind_at)
        if at - now > ahead:
            continue
        why = (
            f"reminds you at {_loops.iso(at)}"
            if at > now
            else f"reminded you at {_loops.iso(at)}"
        )
        rows.append(_row("loops", loop.id, **_addresses(loop), kind="loop", tier="coming", severity="low",
                         title=loop.title, why=why, at=_loops.iso(at),
                         act=f"ol done {loop.id}"))  # fmt: skip
    return rows


_DECIDE_NEEDS = frozenset({"decision", "question"})
_LEFT_OUT = frozenset({"not-for-user", "likely-done", "stale"})


def task_rows(
    tasks: Iterable[Mapping[str, Any]],
    now: datetime,
    *,
    stale_after: timedelta = DFLT_STALE_TASK,
) -> list[Row]:
    """The board's task records (``tasks.json``, :class:`openloops.tasks.Task`) as rows.

    Left out: what the board leaves out (``not-for-user``, ``likely-done``, ``stale``) and
    what waits on another open issue (``blocked_by``). One past its ``due`` is
    ``escalated``. A decision is ``decide``; a manual
    task that frees other issues is ``unblock``; any other manual task is ``task``, and
    says when it was last checked. Pure.
    """
    now = _loops.to_utc(now)
    rows = []
    for t in tasks:
        if t.get("status", "open") in _LEFT_OUT or t.get("blocked_by"):
            continue
        ref = str(t.get("id") or t.get("ref") or "")
        if not ref:
            continue
        labels = set(_strings(t.get("task_labels")))
        impact = str(t.get("impact") or "").lower()
        severity = _SEVERITY_OF_IMPACT.get(impact, "medium")
        by_word = severity == "high"
        if "irreversible" in labels or "needs/money" in labels:
            severity, by_word = "high", False
        since = _iso(t.get("created"))
        common = dict(title=t.get("title") or ref, url=t.get("url"), at=since,
                      severity=severity)  # fmt: skip
        common["says"] = _says({k: t.get(k) for k in _TASK_SAYS})
        # What it is once a triage judged otherwise than the word (`settle`).
        common["unweighed"] = "medium" if by_word else None
        costly = f"; {_COSTLY}" if by_word else ""
        late = _late(t.get("due"), now)
        decision = t.get("decision") if isinstance(t.get("decision"), Mapping) else {}
        if t.get("need") in _DECIDE_NEEDS or "do/decide" in labels or t.get("decision"):
            rec = decision.get("recommendation")
            why = (
                f"recommended: {rec}"
                if rec
                else (t.get("ask") or "a decision only you can make")
            )
            rows.append(_overdue(_row("tasks", ref, kind="decision", tier="decide",
                                      why=_clip(why) + costly, act="", **common), late))  # fmt: skip
            continue
        if not t.get("manual_task"):
            continue
        frees = _strings(t.get("unblocks"))
        checked = t.get("checked_at")
        days = _days(now, _iso(checked)) if checked else None
        if days is None:
            check_note = "never checked"
        elif timedelta(days=days) >= stale_after:
            check_note = f"last checked {_ago(days)}"
        else:
            check_note = ""
        act = (
            t.get("run")
            if isinstance(t.get("run"), str) and t.get("run")
            else f"ol done {ref}"
        )
        if frees:
            why = f"frees {len(frees)}: {', '.join(frees[:3])}" + (
                "…" if len(frees) > 3 else ""
            )
            rows.append(_overdue(_row("tasks", ref, kind="task", tier="unblock",
                             why=why + (f"; {check_note}" if check_note else "") + costly,
                             act=act, **common), late))  # fmt: skip
        else:
            age = _ago(_days(now, since))
            why = f"open since {age}" if age else "open"
            rows.append(_overdue(_row("tasks", ref, kind="task", tier="task",
                             why=why + (f"; {check_note}" if check_note else "") + costly,
                             act=act, **{**common, "severity": "low" if severity == "medium" else severity,
                                         "unweighed": "low" if by_word else None}), late))  # fmt: skip
    return rows


#: What the board's record of a task says that its row does not show.
_TASK_SAYS = (
    "ask",
    "impact",
    "task_labels",
    "need",
    "decision",
    "due",
    "command",
    "run",
)


def _says(record: Mapping[str, Any]) -> str:
    """A digest of *record*, for :func:`openloops.triage_places.print_of`: words the row
    does not show, a longer text or an answer. Taken out of what :func:`needs_me` returns."""
    text = json.dumps(record, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def _late(due: Any, now: datetime) -> int | None:
    """How many days past *due* it is, ``None`` when it is not, or *due* is no date. A bare
    day is past once it is over.

    >>> now = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
    >>> _late('2026-12-09', now), _late('2026-12-10T09:00:00Z', now)
    (1, 0)
    >>> [_late(d, now) for d in ('2026-12-10', '9999-12-31', 'soon', 7, None)]
    [None, None, None, None, None]
    """
    if not isinstance(due, str):
        return None
    try:
        at = _loops.to_utc(_iso(due) or now)
    except (ValueError, OverflowError):
        return None
    days = (now.date() - at.date()).days
    past = days > 0 if len(due.strip()) == 10 else at < now
    return days if past else None


def _overdue(row: Row, late: int | None) -> Row:
    """*row*, escalated when it is *late* days past its due date."""
    if late is None:
        return row
    return {**row, "tier": "escalated", "severity": "high",
            "why": f"was due {_ago(late)}; {row['why']}"}  # fmt: skip


def _strings(value: Any) -> list[str]:
    """A list of strings from a value a record may hold as one string, a list, or nothing."""
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value if v]
    return []


def _clip(text: str, limit: int = 160) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


#: What a capture says that its row may show cut short, or not at all.
_CAPTURE_SAYS = ("title", "words", "said")


def pile_rows(
    items: Iterable[Mapping[str, Any]],
    now: datetime,
    *,
    repo: str | None = None,
    stale_after: timedelta = DFLT_STALE_CAPTURE,
) -> list[Row]:
    """Open captures on the pile (``pile.json``'s items, or :func:`openloops.pile.items`):
    each is a capture to sort, and one older than ``stale_after`` rises to medium. Pure.

    A row links to its issue only when the item carries a ``url``: the board's
    ``pile.json`` carries none, on purpose (ADR-022), and none is made up from ``repo``."""
    now = _loops.to_utc(now)
    rows = []
    for item in items:
        number = item.get("number")
        if number is None:
            continue
        since = _iso(item.get("created"))
        days = _days(now, since)
        stale = days is not None and timedelta(days=days) >= stale_after
        url = item.get("url") if isinstance(item.get("url"), str) else None
        rows.append(_row("pile", f"pile#{number}", kind="capture", tier="capture",
                         severity="medium" if stale else "low",
                         title=item.get("title") or item.get("words") or f"pile #{number}",
                         why=f"captured {_ago(days)}, not sorted" if days is not None else "captured, not sorted",
                         says=_says({k: item.get(k) for k in _CAPTURE_SAYS}),
                         url=url, at=since, act="ol pile"))  # fmt: skip
    return rows


#: What an ask says that its row does not show, or shows cut short.
_ASK_SAYS = ("text", "answer", "state", "kind", "asked_by")


def ask_rows(asks: Iterable[Mapping[str, Any]]) -> list[Row]:
    """Questions and asks from sessions (``tools.asks()`` records, #386) as rows. Pure.

    ``asked_by: session`` is a session's ask of you; ``asked_by: person`` is a question you
    put to a session, still unanswered (``open``) or answered and not read (``unread``).
    Each ask keeps its own ``ref`` (its id, else a hash of its session and text); the
    first issue its ``refs`` name is its ``issue``, so :func:`rank` shows it once with
    that issue's task.
    """
    rows = []
    for a in asks:
        state = a.get("state", "open")
        if state not in ("open", "unread"):
            continue
        links = a.get("links") or {}
        session = a.get("session_name") or a.get("session_id") or "a session"
        refs = [r for r in (a.get("refs") or []) if _issue_key(r)]
        if a.get("asked_by") == "person":
            why = (
                f"you asked {session}; answered, not read"
                if state == "unread"
                else f"you asked {session}; no answer yet"
            )
            kind = "question"
        else:
            why = f"{session} asks ({a.get('kind') or 'ask'})"
            kind = "ask"
        sev = a.get("severity")
        own = (
            a.get("id")
            or "ask-"
            + hashlib.sha256(
                f"{a.get('session_id') or session}\n{a.get('text') or ''}".encode()
            ).hexdigest()[:12]
        )
        rows.append(_row("asks", str(own), kind=kind, issue=refs[0] if refs else None,
                         tier="asks", severity=sev if sev in SEVERITIES else "medium",
                         title=_clip(a.get("text") or "", 200), why=why,
                         url=links.get("turn") or links.get("session"),
                         at=_iso(a.get("said_at") or a.get("first_seen")),
                         says=_says({k: a.get(k) for k in _ASK_SAYS}), asked_by=a.get("asked_by") or "session"))  # fmt: skip
    return rows


# -- the default sources (I/O lives here) ---------------------------------------------


class SourceMissing(LookupError):
    """A source this install does not have (or a board that does not carry it): reported
    as ``missing``, and it does not make the list "not listed". Any other error does."""


def board_work(work_dir: str | Path | None = None) -> Path:
    """The board's work folder: ``work_dir``, else ``OPENLOOPS_BOARD_WORK``, else
    ``~/.local/share/openloops/board-work``."""
    if work_dir:
        return Path(work_dir).expanduser()
    env = os.environ.get("OPENLOOPS_BOARD_WORK")
    return (
        Path(env).expanduser()
        if env
        else Path.home() / ".local/share/openloops/board-work"
    )


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _loops_source(
    store: Mapping[str, Any] | None = None, settings: Any = None
) -> Source:
    def read(now: datetime) -> list[Row]:
        from openloops import remind as _remind

        s = settings or _remind.RemindSettings.from_env()
        found = store if store is not None else _remind.loops_store()
        loops, skipped = _remind._load(found)
        rows = loop_rows(loops, now, rearm=s.rearm)
        coming = coming_rows(loops, now, listed=(r["ref"] for r in rows))
        if skipped:
            return {
                "rows": rows,
                "coming": coming,
                "partial": f"{len(skipped)} reminder file(s) could not be read",
            }
        return {"rows": rows, "coming": coming}

    return read


def _tasks_source(work: Path) -> Source:
    def read(now: datetime) -> list[Row]:
        path = work / "board" / "tasks.json"
        if path.exists():
            data = _read_json(path)
            if not isinstance(data, list):
                raise ValueError(f"{path.name} is not a list of tasks")
            return task_rows(data, now)
        # No board: the open manual tasks, without running their checks.
        from openloops.obligations import owed

        report = owed(verify=False)
        if not report.get("listed", False):
            raise RuntimeError(
                report.get("error") or "the manual tasks could not be listed"
            )
        tasks = [{"id": r.get("ref") or f"{r.get('repo')}#{r.get('number')}",
                  "url": r.get("url"), "title": r.get("title"),
                  "created": r.get("created") or r.get("created_at"),
                  "unblocks": r.get("blocks"), "manual_task": True}
                 for r in report.get("rows", []) if r.get("repo") or r.get("ref")]  # fmt: skip
        rows = task_rows(tasks, now)
        if report.get("truncated"):
            return {"rows": rows, "partial": "the manual-task list was cut short"}
        return rows

    return read


def _pile_source(work: Path, *, board_only: bool = False) -> Source:
    def read(now: datetime) -> list[Row]:
        path = work / "board" / "pile.json"
        if path.exists():
            data = _read_json(path)
            # turned off, the file stays and says nothing (no repo): that is not an empty pile
            if data.get("repo") or data.get("items"):
                return pile_rows(data.get("items") or [], now, repo=data.get("repo"))
        if board_only:  # the pile is out of the board's scope (ADR-022): not read
            raise SourceMissing("not on the board (ol board-refresh WORK --pile on)")
        from openloops import pile as _pile

        repo = _pile.pile_repo()
        return pile_rows([i.as_dict() for i in _pile.items(repo=repo)], now, repo=repo)

    return read


def _asks_source() -> Source:
    def read(now: datetime) -> list[Row]:
        from openloops import tools

        asks = getattr(tools, "asks", None)
        if asks is None:
            raise SourceMissing(
                "not installed: this openloops has no asks source (#386)"
            )
        return ask_rows(asks().get("asks") or [])

    return read


def outside_rows(found: Iterable[_loops.Loop], now: datetime) -> list[Row]:
    """What other people answered, for the person to read, and what they owe past its date,
    to chase (:mod:`openloops.outside`). What they still have time for is not listed. Pure.
    """
    rows = []
    for loop in found:
        waiting = loop.waiting or {}
        late = _iso(loop.due) if waiting else None
        if waiting and not (late and _loops.to_utc(late) < now):
            continue
        why = "answered: read it, then close it or follow up"
        if waiting:
            why = f"waiting on {waiting['on']}, was due {_ago(_days(now, late))}"
        url = loop.links[0]["url"] if loop.links else None
        rows.append(_row("outside", loop.id, kind="waiting" if waiting else "answer",
                         tier="escalated" if waiting else "decide",
                         title=loop.title, why=why, url=url,
                         at=late or _iso(loop.created)))  # fmt: skip
    return rows


def _drafts_source() -> Source:
    def read(now: datetime) -> dict[str, Any]:
        from openloops.drafts import drafts_source

        return drafts_source(now)

    return read


def _outside_source(
    found: Mapping[str, Any] | None = None, *, published_only: bool
) -> Source:
    """*found*: what :func:`openloops.outside.gather` gave, not to ask it twice."""

    def read(now: datetime) -> dict[str, Any]:
        from openloops import outside

        got = found or outside.gather(now=now, published_only=published_only)
        problems = "; ".join(got["problems"])
        return {"rows": outside_rows(got["loops"], now), "partial": problems[:300]}

    return read


def icebox_rows(found: Iterable[Mapping[str, Any]]) -> list[Row]:
    """The iceboxed issues whose revisit date has come (ADR-027), as rows to decide: thaw
    it back into the lists, or close it. Pure.

    >>> [r["why"] for r in icebox_rows([{"ref": "o/r#1", "title": "t", "until": "2026-12-01", "due": True}])]
    ['iceboxed until 2026-12-01: thaw it or close it']
    """
    rows = []
    for item in found:
        if not item.get("due"):
            continue
        until = item.get("until")
        if until:
            why = f"iceboxed until {until}: thaw it or close it"
        elif item.get("marked") is False:
            why = "labelled icebox with no dated comment of yours (someone else may have): thaw it or close it"
        else:
            why = "iceboxed with no revisit date: thaw it or close it"
        rows.append(_row("icebox", item["ref"], kind="icebox", tier="decide", severity="low",
                         title=item.get("title") or "", why=why, url=item.get("url"),
                         issue=item["ref"], at=until, act=f"ol thaw {item['ref']}"))  # fmt: skip
    return rows


def _icebox_source(owners: Iterable[str] | None = None) -> Source:
    """The icebox's due revisits, read from GitHub: only the weekly review asks it (one
    search per owner, then each iceboxed issue's comments), never the hourly board job."""

    def read(now: datetime) -> list[Row]:
        from openloops.closer import _gh_cli, _login
        from openloops.icebox import iceboxed, local_today
        from openloops.tasks import configured_owners, excluded_repos

        got = iceboxed(owners or configured_owners(), login=_login(_gh_cli),
                       today=local_today(), due_only=True,
                       exclude_repos=excluded_repos())  # fmt: skip
        rows = icebox_rows(got["rows"])
        if got["errors"]:
            return {"rows": rows, "partial": "; ".join(got["errors"])[:300]}
        return rows

    return read


def default_sources(
    *,
    work_dir: str | Path | None = None,
    board_only: bool = False,
    outside: Mapping[str, Any] | None = None,
) -> dict[str, Source]:
    """The sources :func:`needs_me` reads by default: reminders (the loops store), tasks
    (the board's ``tasks.json``, else the open manual tasks), the pile (the board's
    ``pile.json``, else the pile repository), sessions' asks (``tools.asks``, when
    this openloops has it), correspond's unsent drafts that need the person
    (:mod:`openloops.drafts`), and the replies owed, asked for and awaited in acquaint's
    ledger (:mod:`openloops.replies`). Each reads files already on disk where it can.

    ``board_only``: for what is published (the board, the weekly page), the pile is read
    only from ``pile.json``, so a pile kept off the board stays off it, and an outside
    source only when its setting says ``"publish": true`` (:mod:`openloops.outside`; none
    is read unless the settings name one). ``outside``: what the settings' sources gave,
    when they were asked already."""
    from openloops.outside import is_set

    work = board_work(work_dir)
    more = {}
    if not board_only:  # LOCAL_ONLY: words to other people
        from openloops.replies import reply_sources

        more["drafts"] = _drafts_source()
        more.update(reply_sources())
    if is_set(published_only=board_only):
        more["outside"] = _outside_source(outside, published_only=board_only)
    return {
        "loops": _loops_source(),
        "tasks": _tasks_source(work),
        "pile": _pile_source(work, board_only=board_only),
        "asks": _asks_source(),
        **more,
    }


def weekly_sources(**kwargs: Any) -> dict[str, Source]:
    """:func:`default_sources`, and the icebox's due revisits, which only the weekly pass
    brings back (ADR-027)."""
    return {**default_sources(**kwargs), "icebox": _icebox_source()}


# -- the list -------------------------------------------------------------------------


def needs_me(
    *,
    sources: Mapping[str, Source] | None = None,
    now: datetime | None = None,
    limit: int | None = None,
    tiers: tuple[str, ...] = TIERS,
    places: Mapping[str, Mapping[str, Any]] | None = None,
    everything: bool = False,
) -> dict[str, Any]:
    """Every source's rows, ranked, with what each source did.

    ``places`` (where the last triage sent each row) leaves out what is settled, counted in
    ``settled`` by destination (:func:`settle`). It is done before rows about one issue are
    merged: a settled ask must not take its issue along. With ``everything`` they are listed
    too, each with where it was sent in its ``settled``.

    Returns ``{at, rows, total, shown, counts, settled, sources, listed, coming}``: ``rows`` the
    ranked rows (the first ``limit`` when given), ``counts`` per tier over all of them,
    ``coming`` the reminders still to come that a source gave besides (not counted),
    ``sources`` per source ``{ok, rows, error}``, and ``listed`` false when a source
    failed (its rows are missing, so a short list is not "nothing needs you"). A source
    that is ``not installed`` does not make ``listed`` false.
    """
    now = _loops.to_utc(now or datetime.now(timezone.utc))
    sources = default_sources() if sources is None else sources
    all_rows: list[Row] = []
    coming: list[Row] = []
    report: dict[str, dict[str, Any]] = {}
    for name, read in sources.items():
        try:
            got = read(now)
            partial = None
            if isinstance(
                got, Mapping
            ):  # {"rows": [...], "partial": "why", "coming": [...]}
                partial = got.get("partial")
                coming.extend(dict(r) for r in got.get("coming") or [])
                got = got.get("rows") or []
            got = [dict(r) for r in got]
        except SourceMissing as exc:
            report[name] = {"ok": False, "rows": 0, "error": str(exc), "missing": True}
            continue
        except (
            Exception
        ) as exc:  # a failed source is reported, never raised: the rest still show
            report[name] = {
                "ok": False,
                "rows": 0,
                "error": f"{type(exc).__name__}: {exc}",
            }
            continue
        report[name] = {"ok": not partial, "rows": len(got), "error": partial or None}
        all_rows.extend(got)
    all_rows, settled = settle(all_rows, places or {})
    whole = rank([*all_rows, *settled], tiers=tiers)
    if everything:
        ranked, left_out = _untagged(whole, all_rows), []
    else:  # counted as `everything` would list them
        ranked = rank(all_rows, tiers=tiers)
        left_out = [r for r in whole if r.get("settled")]
    for row in ranked:
        row.pop("says", None)
        row.pop("unweighed", None)
    counts = {t: 0 for t in tiers}
    for row in ranked:
        tier = row.get("tier")
        counts[tier] = counts.get(tier, 0) + 1
    shown = ranked if limit is None else ranked[: max(limit, 0)]
    return {
        "at": _loops.iso(now),
        "rows": shown,
        "total": len(ranked),
        "shown": len(shown),
        "counts": counts,
        "settled": dict(Counter(r["settled"] for r in left_out)),
        "labels": {t: TIER_LABELS.get(t, t) for t in tiers},
        "sources": report,
        "listed": all(r["ok"] or r.get("missing") for r in report.values()),
        "coming": sorted(coming, key=lambda r: r.get("at") or ""),
    }


def write_board(
    board_dir: str | Path,
    data: Mapping[str, Any],
) -> Path:
    """Write ``data`` (a :func:`needs_me` result, or a :func:`review_packet`) as the
    board's ``needs-me.json``, atomically, mode 0644 like the board's other files (the
    publisher keeps modes, and the host's web server reads it).

    Every text goes through :func:`openloops.egress.scrub` (the board is published to a
    host): home paths are rewritten, and a row that looks like it holds a credential is
    left out and counted in ``held`` rather than published."""
    from openloops.egress import scrub

    folder = Path(board_dir).expanduser()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / NEEDS_ME_FILE
    record = _scrubbed_record(data, scrub)
    needs = record.get("needs_me", record)
    if "judged" not in data and (judged := _judged_there(path)):
        needs["judged"] = judged  # the weekly review does not read the triage again
    text = json.dumps(record, indent=1, ensure_ascii=False)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(text + "\n", encoding="utf-8")
    tmp.chmod(0o644)
    os.replace(tmp, path)
    return path


def _judged_there(path: Path) -> dict[str, Any]:
    """What the board's file already tells its cards of a triage, scrubbed when it was
    written."""
    try:
        there = _read_json(path)
        return dict(there.get("needs_me", there).get("judged") or {})
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def scrubbed(data: Mapping[str, Any]) -> dict:
    """``data`` (a :func:`needs_me` result or a :func:`review_packet`) as it may leave the
    machine: every text through :func:`openloops.egress.scrub`, a row holding a
    credential held back and counted in ``held``."""
    from openloops.egress import scrub

    return _scrubbed_record(data, scrub)


def _scrubbed_record(data: Mapping[str, Any], scrub: Callable[[str], str]) -> dict:
    """``data`` scrubbed, each needs-me row on its own: one that cannot be is held."""

    def needs(env: Mapping[str, Any]) -> dict[str, Any]:
        held = 0

        def each(key: str) -> list[dict[str, Any]]:
            nonlocal held
            kept = []
            for row in env.get(key) or []:
                if row.get("source") in LOCAL_ONLY:
                    held += 1
                    continue
                try:
                    kept.append(_scrubbed(row, scrub))
                except (
                    Exception
                ):  # a credential, or egress's own postcondition: never published
                    held += 1
            return kept

        rows, coming = each("rows"), each("coming")
        rest = {k: v for k, v in env.items() if k not in ("rows", "coming", "judged")}
        try:
            rest = _scrubbed(rest, scrub)
        except Exception:
            rest = {
                k: v for k, v in rest.items() if k not in ("sources", "settled_note")
            }
        judged = {}
        for ref, said in (env.get("judged") or {}).items():
            try:
                judged[ref] = _scrubbed(said, scrub)
            except Exception:  # held back and counted, like a row
                held += 1
        rest |= {"judged": judged} if judged else {}
        return {**rest, "rows": rows, "coming": coming, "held": held}

    if "needs_me" in data:
        out = {**{k: v for k, v in data.items() if k not in ("needs_me", "review")},
               "needs_me": needs(data["needs_me"])}  # fmt: skip
        if data.get("review") is not None:
            review = dict(data["review"])
            sections = []
            for section in review.get("sections") or []:
                kept = []
                for row in section.get("rows") or []:
                    try:
                        kept.append(_scrubbed(row, scrub))
                    except Exception:
                        continue
                sections.append({**section, "rows": kept})
            out["review"] = {**review, "sections": sections}
        return out
    return needs(data)


def _scrubbed(value: Any, scrub: Callable[[str], str]) -> Any:
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, Mapping):
        return {k: _scrubbed(v, scrub) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrubbed(v, scrub) for v in value]
    return value


# -- the weekly packet ---------------------------------------------------------------


def _looks() -> list[dict[str, Any]]:
    """The weekly section that says a strong look of the approval page has become common
    (ADR-030); none while each keeps to its budget, or when the plans cannot be read."""
    from openloops import tools

    try:
        warnings = tools.runbook_looks()["warnings"]
    except OSError:
        return []
    why = "review the rules in openloops/data/stakes.json (ol runbook-looks)"
    rows = [{"id": "", "title": w, "why": why} for w in warnings]
    return [{"name": "looks", "rows": rows}] if rows else []


def review_packet(
    *,
    needs: Mapping[str, Any] | None = None,
    review: Mapping[str, Any] | None = None,
    now: datetime | None = None,
    limit: int | None = None,
    board_only: bool = True,
    outside: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The weekly review: what needs you (:func:`needs_me`) and the method's review of the
    reminders (:func:`openloops.remind.review`: In to clarify, Waiting For to chase,
    Someday to keep or drop), in one record. ``needs`` and ``review`` are the seams;
    ``board_only`` as in :func:`default_sources`; ``outside``, what
    :func:`openloops.outside.gather` gave, when ``needs`` was made from it."""
    now = _loops.to_utc(now or datetime.now(timezone.utc))
    if outside is None and (needs is None or review is None):
        from openloops.outside import gather

        outside = gather(now=now, published_only=board_only)
    if needs is None:
        sources = weekly_sources(board_only=board_only, outside=outside)
        needs = needs_me(sources=sources, now=now, limit=limit)
    if review is None:
        from openloops import remind as _remind

        found = outside["loops"]
        review = _remind.review(now=now, **({"outside": found} if found else {}))
        review = {**review, "sections": [*(review.get("sections") or []), *_looks()]}
    return {"at": _loops.iso(now), "kind": "weekly-review", "needs_me": dict(needs),
            "review": dict(review)}  # fmt: skip


#: What each destination of a triage is called.
SETTLED_LABELS = {"agent": "for agents", "own-steps": "your own steps that can wait",
                  "close": "to close"}  # fmt: skip


def settled_text(needs: Mapping[str, Any]) -> str:
    """One line on what a triage left out of the list, ``""`` when nothing.

    >>> settled_text({'settled': {'agent': 2, 'own-steps': 30}})
    'Not shown, sorted by a triage: 30 your own steps that can wait, 2 for agents'
    """
    settled = needs.get("settled") or {}
    said = [
        f"{n} {SETTLED_LABELS.get(to, to)}"
        for to, n in sorted(settled.items(), key=lambda kv: -kv[1])
    ]
    return f"Not shown, sorted by a triage: {', '.join(said)}" if said else ""


def render_text(data: Mapping[str, Any], *, limit: int = 10) -> str:
    """Plain text of a :func:`needs_me` result or a :func:`review_packet`, for a terminal."""
    needs = data.get("needs_me", data)
    lines = [f"Needs you: {needs.get('total', 0)} ({needs.get('at')})"]
    for name, src in (needs.get("sources") or {}).items():
        if not src.get("ok"):
            lines.append(f"  ! {name}: {src.get('error')}")
    tier = None
    for row in list(needs.get("rows") or [])[:limit]:
        if row["tier"] != tier:
            tier = row["tier"]
            lines.append(
                f"\n{TIER_LABELS.get(tier, tier)} ({needs['counts'].get(tier, 0)})"
            )
        sent = SETTLED_LABELS.get(row.get("settled"))
        lines.append(f"  {row['rank']:>3}. {row['title']}  [{row['ref']}]"
                     + (f"  ({sent})" if sent else ""))  # fmt: skip
        lines.append(
            f"       {row['why']}" + (f"  {row['url']}" if row.get("url") else "")
        )
    more = needs.get("total", 0) - min(limit, len(needs.get("rows") or []))
    if more > 0:
        lines.append(f"\n… and {more} more (ol needs-me --limit 0)")
    if said := settled_text(needs):
        lines.append(f"{said} (ol needs-me --all)")
    if needs.get("settled_note"):
        lines.append(f"({needs['settled_note']})")
    review = data.get("review")
    if review:
        lines.append("\nWeekly review of your reminders")
        for section in review.get("sections") or []:
            if section.get("rows"):
                lines.append(f"  {section['name']}: {len(section['rows'])}")
                for r in section["rows"][:5]:
                    lines.append(f"    - {r['title']} ({r['why']})")
    return "\n".join(lines)
