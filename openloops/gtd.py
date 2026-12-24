"""Getting Things Done (David Allen) as an organising method: the default, and the only one.

It implements :class:`openloops.method.Method` with GTD's own vocabulary, for the
owner's commitments:

- **Capture** lands on ``in``, GTD's In list.
- **Clarify** is GTD's workflow decision tree: is it actionable? If not: trash,
  incubate (``someday``, optionally with a date to come back) or ``reference``. If it
  is: someone else should do it, delegate it (``waiting``, on whom); under two minutes,
  do it now; a specific day, defer it (``next`` with a ``remind_at``, the tickler);
  otherwise ``next``. More than one step makes it part of a ``project``.
- **Organise** moves a loop between ``in``, ``next``, ``waiting``, ``someday`` and
  ``reference``. Waiting For says on whom; reference is not actionable, so it carries
  no reminder.
- **Review** is the Weekly Review as an exceptions packet, in GTD's three phases:
  *get clear* (In to zero, proposals to accept), *get current* (overdue, fired and
  unanswered, coming up, Waiting For to chase, projects with no next action), *get
  creative* (a sample of Someday/Maybe). Everything else is counted, not listed, so the
  owner's attention goes only where a decision is needed.
- **Engage** is GTD's four-criteria model: context, time available and energy filter
  the Next list; priority (a real deadline first, then what already fired, then the
  oldest) orders what is left.

Delegating to an agent is GTD's delegate step: the loop goes on the owner's Waiting
For, ``waiting={"on": "<session>"}``, and the review lists it when it is due a chase.
That is how agents' (cheaper) attention takes a loop off the owner's mind.

>>> gtd = GTD()
>>> gtd.clarify({"actionable": False, "keep": "someday"})["place"]
'someday'
>>> gtd.clarify({"actionable": "yes", "delegate_to": "openloops session"})["place"]
'waiting'
>>> gtd.clarify({"actionable": True, "minutes": 2})["do_now"]
True
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from openloops import loops as _loops
from openloops.method import Question

__all__ = ["GTD", "PLACES", "ENERGY", "IN", "NEXT", "WAITING", "SOMEDAY", "REFERENCE"]

IN, NEXT, WAITING, SOMEDAY, REFERENCE = "in", "next", "waiting", "someday", "reference"
#: GTD's lists, as the places a loop can sit on. "Scheduled" (the tickler) is not a
#: list: it is a loop on Next with a future ``remind_at``.
PLACES = (IN, NEXT, WAITING, SOMEDAY, REFERENCE)
#: Lists that hold no commitment to act now: a project whose loops are all here is
#: incubated, not stalled.
_INCUBATED = frozenset({SOMEDAY, REFERENCE})
#: Energy levels, lowest first (engage keeps what needs no more than you have).
ENERGY = ("low", "medium", "high")
#: Fields ``organise`` may set besides the place.
_FIELDS = frozenset(
    {"project", "area", "contexts", "energy", "minutes", "waiting", "remind_at", "due"}
)
_FAR = "9999"

_QUESTIONS = (
    Question("actionable", "Is it actionable: is there something to do about it?"),
    Question(
        "keep",
        "Not actionable: throw it away, incubate it for later, or keep it as reference?",
        kind="choice",
        choices=("trash", SOMEDAY, REFERENCE),
        when="actionable=false",
    ),
    Question(
        "project",
        "Does the outcome take more than one action? Name the project.",
        kind="text",
        when="actionable=true",
    ),
    Question(
        "minutes",
        "How many minutes does the next action take?",
        kind="minutes",
        when="actionable=true",
    ),
    Question(
        "delegate_to",
        "Should someone else (a person or an agent session) do it? Who?",
        kind="text",
        when="actionable=true",
    ),
    Question(
        "remind_at",
        "Must it happen on a specific day or time? When should it come back?",
        kind="time",
    ),
    Question(
        "contexts",
        "Where or with what can it be done (e.g. @mac, @phone, @errands)?",
        kind="words",
        when="actionable=true",
    ),
)


def _row(loop: _loops.Loop, why: str) -> dict[str, Any]:
    return {"id": loop.id, "title": loop.title, "list": loop.list, "why": why}


def _since_organised(loop: _loops.Loop) -> datetime:
    """When the loop was last filed by someone (ticks and deliveries do not count)."""
    for entry in reversed(loop.log):
        if entry.get("event") in ("organised", "created") and entry.get("at"):
            return _loops.to_utc(entry["at"])
    return _loops.to_utc(loop.created)


def _came_back(loop: _loops.Loop) -> bool:
    """It fired and nobody answered: waiting for you now, or re-armed to push again (#389)."""
    return loop.state == "input-required" or (
        loop.state == "submitted" and _loops.rearms(loop) > 0
    )


def _fired_why(loop: _loops.Loop) -> str | None:
    """Why a loop that came back and is still open is in the review, or ``None``.

    A loop the tick brought back again (``rearmed``, #389) is waiting for its next push,
    but it fired and nobody answered, so it stays here rather than under coming up.
    """
    if loop.state == "input-required":
        n = _loops.rearms(loop)
        return "came back and is still open" + (f" (pushed {n + 1} times)" if n else "")
    if _loops.rearms(loop) and loop.remind_at and _loops.fired_at(loop):
        return (
            f"came back {_loops.rearms(loop)} time(s) unanswered; "
            f"pushed again {loop.remind_at}"
        )
    return None


@dataclass(frozen=True)
class GTD:
    """Getting Things Done. The keyword fields are the method's tunable rules.

    ``two_minutes``: the two-minute rule's threshold. ``coming_up``: how far ahead the
    review looks for dates. ``chase_after``: a Waiting For item with no ``chase_at``
    is due a chase once untouched this long. ``someday_sample``: how many Someday/Maybe
    items the review shows (oldest first). ``engage_limit``: candidates ``engage``
    returns by default.
    """

    two_minutes: int = 2
    coming_up: timedelta = timedelta(days=7)
    chase_after: timedelta = timedelta(days=7)
    someday_sample: int = 5
    engage_limit: int = 5
    name: str = "gtd"
    places: tuple[str, ...] = PLACES
    inbox: str = IN
    default_place: str = NEXT
    questions: tuple[Question, ...] = _QUESTIONS
    criteria: tuple[str, ...] = ("context", "minutes", "energy")

    # -- clarify ------------------------------------------------------------------

    def clarify(self, answers: Mapping[str, Any]) -> dict[str, Any]:
        """GTD's decision tree over ``answers`` (keys: :attr:`questions`), as data.

        >>> GTD().clarify({"actionable": "no", "keep": "trash"})["close"]
        'canceled'
        >>> d = GTD().clarify({"actionable": True, "project": "Move flat", "remind_at": "2026-12-01T09:00Z"})
        >>> d["place"], d["changes"]["project"], d["changes"]["remind_at"]
        ('next', 'Move flat', '2026-12-01T09:00Z')
        """
        if not isinstance(answers, Mapping):
            raise ValueError(
                "clarify takes the answers as an object: {question key: answer}"
            )
        by_key = {q.key: q for q in self.questions}
        unknown = sorted(set(answers) - set(by_key))
        if unknown:
            raise ValueError(
                f"GTD's clarify does not ask {', '.join(unknown)}; it asks {', '.join(by_key)}"
            )
        a = {k: by_key[k].read(v) for k, v in answers.items()}
        if a.get("actionable") is None:
            raise ValueError(
                "clarify needs 'actionable': is there something to do about it?"
            )
        changes: dict[str, Any] = {}
        if a.get("remind_at"):
            changes["remind_at"] = a["remind_at"]
        if not a["actionable"]:
            keep = a.get("keep")
            if keep is None:
                raise ValueError(
                    "not actionable: say whether to trash it, incubate it (someday) or keep it as reference"
                )
            if keep == "trash":
                return _decision(
                    None, {}, why="no action and no value: trash", close="canceled"
                )
            if keep == REFERENCE:
                return _decision(
                    REFERENCE, {}, why="not actionable, worth keeping: reference"
                )
            return _decision(
                SOMEDAY,
                changes,
                why="not actionable now, maybe later: incubate on Someday/Maybe"
                + (" with a date to come back" if changes else ""),
            )
        for key in ("project", "contexts"):
            if a.get(key):
                changes[key] = a[key]
        if a.get("minutes") is not None:
            changes["minutes"] = a["minutes"]
        if a.get("delegate_to"):
            changes["waiting"] = {"on": str(a["delegate_to"])}
            return _decision(
                WAITING, changes, why=f"delegated to {a['delegate_to']}: Waiting For"
            )
        if a.get("minutes") is not None and a["minutes"] <= self.two_minutes:
            return _decision(
                NEXT, changes, why="under two minutes: do it now", do_now=True
            )
        if "remind_at" in changes:
            return _decision(
                NEXT, changes, why="for a specific day: deferred (the tickler)"
            )
        return _decision(NEXT, changes, why="as soon as possible: Next Actions")

    # -- organise -----------------------------------------------------------------

    def organise(
        self,
        loop: _loops.Loop,
        place: str,
        now: datetime,
        *,
        others: Iterable[_loops.Loop] = (),
        **fields: Any,
    ) -> dict[str, Any]:
        """The changes a move of ``loop`` to ``place`` makes, checked against GTD's rules.

        Waiting For merges what is given into what was there, and restarts its clock
        only when it now waits on someone else. Reference is not actionable: it keeps
        no reminder, and refuses one.

        >>> from datetime import timezone
        >>> now = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)
        >>> loop = _loops.new_loop("Ask the bank", now=now, id="loop-b")
        >>> GTD().organise(loop, "waiting", now, waiting={"on": "the bank"})["waiting"]
        {'on': 'the bank', 'since': '2026-11-28T12:00:00Z'}
        """
        unknown = sorted(set(fields) - _FIELDS)
        if unknown:
            raise ValueError(
                f"organise sets {', '.join(sorted(_FIELDS))}; not {', '.join(unknown)}"
            )
        changes = {k: v for k, v in fields.items() if v is not None}
        if "contexts" in changes:
            changes["contexts"] = Question("contexts", "", kind="words").read(
                changes["contexts"]
            )
        if "energy" in changes and changes["energy"] not in ENERGY:
            raise ValueError(f"energy is one of {', '.join(ENERGY)}")
        if "minutes" in changes:
            changes["minutes"] = Question("minutes", "", kind="minutes").read(
                changes["minutes"]
            )
        for key in ("remind_at", "due"):
            if key in changes:
                changes[key] = _loops.iso(_loops.to_utc(changes[key]))
        if "waiting" in changes or place == WAITING:
            new = dict(changes.get("waiting") or {})
            old = dict(loop.waiting or {})
            waiting = {**old, **new}
            if place == WAITING and not waiting.get("on"):
                raise ValueError(
                    "Waiting For needs to say on whom: waiting={'on': '<person or session>'}"
                )
            if waiting.get("on") and (
                waiting.get("on") != old.get("on") or not waiting.get("since")
            ):
                waiting["since"] = _loops.iso(now)
            if "chase_at" in waiting and waiting["chase_at"]:
                waiting["chase_at"] = _loops.iso(_loops.to_utc(waiting["chase_at"]))
            changes["waiting"] = waiting
        if loop.list == WAITING and place != WAITING and "waiting" not in fields:
            changes["waiting"] = None  # no longer waiting: the next wait starts afresh
        if place == REFERENCE:
            if changes.get("remind_at"):
                raise ValueError(
                    "reference is not actionable: it takes no reminder (incubate on someday instead)"
                )
            changes["remind_at"] = None
        return changes

    # -- review -------------------------------------------------------------------

    def review(self, loops: Iterable[_loops.Loop], now: datetime) -> dict[str, Any]:
        """The Weekly Review as exceptions: only what needs a decision is listed.

        >>> from datetime import timezone
        >>> now = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)
        >>> stuck = _loops.new_loop("Draft", now=now, id="loop-s", list="in", project="Book")
        >>> packet = GTD().review([stuck], now)
        >>> [(s["name"], [r["id"] for r in s["rows"]]) for s in packet["sections"] if s["rows"]]
        [('in', ['loop-s']), ('stalled_projects', ['Book'])]
        """
        now = _loops.to_utc(now)
        open_ = [loop for loop in loops if loop.open]
        soon = now + self.coming_up
        rows: dict[str, list] = {
            k: []
            for k in (
                "in",
                "proposals",
                "overdue",
                "fired",
                "coming_up",
                "waiting_to_chase",
            )
        }
        someday = []
        for loop in open_:
            if loop.list == self.inbox:
                rows["in"].append(_row(loop, "captured, not clarified"))
            elif loop.proposed_by:
                rows["proposals"].append(
                    _row(
                        loop, f"proposed by {loop.proposed_by}: accept, change or drop"
                    )
                )
            due = _loops.to_utc(loop.due) if loop.due else None
            if due and due < now:
                rows["overdue"].append(_row(loop, f"was due {loop.due}"))
            fired = _fired_why(loop)
            if fired:
                rows["fired"].append(_row(loop, fired))
            near = [
                (label, when)
                for label, when in (
                    ("due", due),
                    (
                        "comes back",
                        _loops.to_utc(loop.remind_at) if loop.remind_at else None,
                    ),
                )
                if when and now < when <= soon
            ]
            if near and not fired:
                label, when = min(near, key=lambda lw: lw[1])
                rows["coming_up"].append(_row(loop, f"{label} {_loops.iso(when)}"))
            if loop.list == WAITING:
                why = self._chase(loop, now)
                if why:
                    rows["waiting_to_chase"].append(_row(loop, why))
            if loop.list == SOMEDAY:
                someday.append(loop)
        someday.sort(key=lambda loop: loop.created)
        sections = [
            ("get clear", "in", rows["in"]),
            ("get clear", "proposals", rows["proposals"]),
            ("get current", "overdue", rows["overdue"]),
            ("get current", "fired", rows["fired"]),
            ("get current", "coming_up", rows["coming_up"]),
            ("get current", "waiting_to_chase", rows["waiting_to_chase"]),
            ("get current", "stalled_projects", self._stalled(open_)),
            (
                "get creative",
                "someday",
                [
                    _row(loop, "still worth keeping? activate, keep or drop")
                    for loop in someday[: self.someday_sample]
                ],
            ),
        ]
        return {
            "method": self.name,
            "at": _loops.iso(now),
            "sections": [
                {"group": group, "name": name, "rows": section_rows}
                for group, name, section_rows in sections
            ],
            "counts": {
                place: sum(1 for loop in open_ if loop.list == place)
                for place in self.places
            },
        }

    def _chase(self, loop: _loops.Loop, now: datetime) -> str | None:
        waiting = loop.waiting or {}
        on = waiting.get("on", "someone")
        if waiting.get("chase_at"):
            at = _loops.to_utc(waiting["chase_at"])
            return (
                f"chase {on}: chase date {_loops.iso(at)} passed" if at <= now else None
            )
        since = (
            _loops.to_utc(waiting["since"])
            if waiting.get("since")
            else _since_organised(loop)
        )
        if now - since >= self.chase_after:
            return f"waiting on {on} for {(now - since).days} days"
        return None

    def _stalled(self, open_: list[_loops.Loop]) -> list[dict[str, Any]]:
        """Projects with a live loop but no accepted next action or waiting-for.

        A project whose open loops are all incubated (someday, reference) is not stalled.
        """
        by_project: dict[str, list[_loops.Loop]] = {}
        for loop in open_:
            if loop.project:
                by_project.setdefault(loop.project, []).append(loop)
        out = []
        for project, members in sorted(by_project.items()):
            if all(loop.list in _INCUBATED for loop in members):
                continue
            moving = any(
                loop.list in (NEXT, WAITING) and not loop.proposed_by
                for loop in members
            )
            if not moving:
                out.append(
                    {
                        "id": project,
                        "title": project,
                        "list": "project",
                        "why": "no next action: what is the next step?",
                        "loops": [loop.id for loop in members],
                    }
                )
        return out

    # -- engage -------------------------------------------------------------------

    def engage(
        self,
        loops: Iterable[_loops.Loop],
        now: datetime,
        *,
        limit: int | None = None,
        context: str | None = None,
        minutes: int | None = None,
        energy: str | None = None,
    ) -> list[dict[str, Any]]:
        """What to do now: Next Actions available now, filtered by context, time and energy.

        A loop deferred to a later ``remind_at`` is not available yet (the tickler), and
        a proposal never shows. Priority orders what is left.

        >>> from datetime import timezone
        >>> now = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)
        >>> a = _loops.new_loop("Call", now=now, id="loop-1", contexts=["@phone"], minutes=10)
        >>> b = _loops.new_loop("Write", now=now, id="loop-2", contexts=["@mac"], minutes=90)
        >>> [r["id"] for r in GTD().engage([a, b], now, minutes=30)]
        ['loop-1']
        """
        now = _loops.to_utc(now)
        if energy is not None and energy not in ENERGY:
            raise ValueError(f"energy is one of {', '.join(ENERGY)}")
        minutes = Question("minutes", "", kind="minutes").read(minutes)
        limit = Question("limit", "", kind="minutes").read(limit)
        ready = []
        for loop in loops:
            if not loop.open or loop.list != NEXT or loop.proposed_by:
                continue
            came_back = _came_back(loop)
            if loop.remind_at and _loops.to_utc(loop.remind_at) > now and not came_back:
                continue  # deferred; but one that fired and is waiting to be re-pushed is due now
            if context and loop.contexts and context not in loop.contexts:
                continue
            takes = loop.minutes if isinstance(loop.minutes, (int, float)) else 0
            if minutes is not None and takes > minutes:
                continue
            if (
                energy is not None
                and loop.energy in ENERGY
                and ENERGY.index(loop.energy) > ENERGY.index(energy)
            ):
                continue
            ready.append(loop)

        def priority(loop):
            return (
                loop.due or _FAR,
                0 if _came_back(loop) else 1,
                loop.created,
                loop.id,
            )

        out = []
        for loop in sorted(ready, key=priority)[: limit or self.engage_limit]:
            why = []
            if loop.due:
                why.append(f"due {loop.due}")
            if _came_back(loop):
                why.append("came back to you")
            if loop.minutes:
                why.append(f"{loop.minutes} min")
            if loop.contexts:
                why.append(" ".join(loop.contexts))
            out.append(
                {**_row(loop, ", ".join(why) or "next action"), "project": loop.project}
            )
        return out


def _decision(place, changes, *, why, do_now=False, close=None) -> dict[str, Any]:
    return {
        "place": place,
        "changes": changes,
        "do_now": do_now,
        "close": close,
        "why": why,
    }
