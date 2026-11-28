"""Getting Things Done (David Allen) as an organising method: the default, and the only one.

It implements :class:`openloops.method.Method` with GTD's own vocabulary:

- **Capture** lands on ``in``, GTD's In list.
- **Clarify** is GTD's workflow decision tree: is it actionable? If not: trash,
  incubate (``someday``, optionally with a date to come back) or ``reference``. If it
  is: under two minutes, do it now; someone else should do it, delegate it (``waiting``,
  on whom); a specific day, defer it (``next`` with a ``remind_at``, the tickler);
  otherwise ``next``. More than one step makes it part of a ``project``.
- **Organise** moves a loop between ``in``, ``next``, ``waiting``, ``someday`` and
  ``reference``. Waiting For needs to say on whom; reference is not actionable, so it
  carries no reminder. The owner organising a proposal accepts it.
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
That is how agents' (cheaper) attention enters the owner's system without the owner
holding it in mind.

>>> from datetime import datetime, timezone
>>> gtd = GTD()
>>> gtd.clarify({"actionable": False, "keep": "someday"})["place"]
'someday'
>>> gtd.clarify({"actionable": True, "delegate_to": "openloops session"})["place"]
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

__all__ = ["GTD", "PLACES", "ENERGY"]

#: GTD's lists, as the places a loop can sit on. "Scheduled" (the tickler) is not a
#: list: it is a loop on ``next`` with a future ``remind_at``.
PLACES = ("in", "next", "waiting", "someday", "reference")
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
        choices=("trash", "someday", "reference"),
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
        kind="text",
        when="actionable=true",
    ),
)


def _row(loop: _loops.Loop, why: str) -> dict[str, Any]:
    return {"id": loop.id, "title": loop.title, "list": loop.list, "why": why}


def _last_touch(loop: _loops.Loop) -> datetime:
    at = loop.log[-1].get("at") if loop.log else None
    return _loops.to_utc(at or loop.created)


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
    inbox: str = "in"
    questions: tuple[Question, ...] = _QUESTIONS

    # -- clarify ------------------------------------------------------------------

    def clarify(self, answers: Mapping[str, Any]) -> dict[str, Any]:
        """GTD's decision tree over ``answers`` (keys: :attr:`questions`), as data.

        >>> GTD().clarify({"actionable": False, "keep": "trash"})["close"]
        'canceled'
        >>> d = GTD().clarify({"actionable": True, "project": "Move flat", "remind_at": "2026-12-01T09:00Z"})
        >>> d["place"], d["changes"]["project"], d["changes"]["remind_at"]
        ('next', 'Move flat', '2026-12-01T09:00Z')
        """
        known = {q.key for q in self.questions}
        unknown = sorted(set(answers) - known)
        if unknown:
            raise ValueError(
                f"GTD's clarify does not ask {', '.join(unknown)}; it asks {', '.join(sorted(known))}"
            )
        if "actionable" not in answers:
            raise ValueError(
                "clarify needs 'actionable': is there something to do about it?"
            )
        changes: dict[str, Any] = {}
        if answers.get("remind_at"):
            changes["remind_at"] = answers["remind_at"]
        if not answers["actionable"]:
            keep = answers.get("keep")
            if keep not in ("trash", "someday", "reference"):
                raise ValueError(
                    "not actionable: say whether to trash it, incubate it (someday) or keep it as reference"
                )
            if keep == "trash":
                return self._decision(
                    None, {}, why="no action and no value: trash", close="canceled"
                )
            if keep == "reference":
                return self._decision(
                    "reference", {}, why="not actionable, worth keeping: reference"
                )
            return self._decision(
                "someday",
                changes,
                why="not actionable now, maybe later: incubate on Someday/Maybe"
                + (" with a date to come back" if changes else ""),
            )
        if answers.get("project"):
            changes["project"] = str(answers["project"])
        if answers.get("contexts"):
            changes["contexts"] = _words(answers["contexts"])
        minutes = answers.get("minutes")
        if minutes is not None:
            changes["minutes"] = int(minutes)
        if answers.get("delegate_to"):
            changes["waiting"] = {"on": str(answers["delegate_to"])}
            return self._decision(
                "waiting",
                changes,
                why=f"delegated to {answers['delegate_to']}: Waiting For",
            )
        if minutes is not None and int(minutes) <= self.two_minutes:
            return self._decision(
                "next", changes, why="under two minutes: do it now", do_now=True
            )
        if "remind_at" in changes:
            return self._decision(
                "next", changes, why="for a specific day: deferred (the tickler)"
            )
        return self._decision("next", changes, why="as soon as possible: Next Actions")

    @staticmethod
    def _decision(place, changes, *, why, do_now=False, close=None) -> dict[str, Any]:
        return {
            "place": place,
            "changes": changes,
            "do_now": do_now,
            "close": close,
            "why": why,
        }

    # -- organise -----------------------------------------------------------------

    def organise(
        self,
        loop: _loops.Loop,
        place: str,
        now: datetime,
        *,
        by: str = "owner",
        accepted: bool | None = None,
        **fields: Any,
    ) -> _loops.Loop:
        """``loop`` moved to ``place`` with ``fields`` set, and one ``organised`` log entry.

        ``accepted`` defaults to ``by == "owner"``: the owner organising a proposal
        accepts it (``proposed_by`` cleared); anyone else keeps it a proposal.

        >>> from datetime import timezone
        >>> now = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)
        >>> loop = _loops.new_loop("Ask the bank", now=now, id="loop-b", list="in", proposed_by="bosun")
        >>> moved = GTD().organise(loop, "waiting", now, waiting={"on": "the bank"})
        >>> moved.list, moved.proposed_by, moved.waiting["since"]
        ('waiting', None, '2026-11-28T12:00:00Z')
        """
        self.check_place(place)
        if not loop.open:
            raise ValueError(f"{loop.id} is already {loop.state}")
        unknown = sorted(set(fields) - _FIELDS)
        if unknown:
            raise ValueError(
                f"organise sets {', '.join(sorted(_FIELDS))}; not {', '.join(unknown)}"
            )
        changes = {k: v for k, v in fields.items() if v is not None}
        if "contexts" in changes:
            changes["contexts"] = _words(changes["contexts"])
        if "energy" in changes and changes["energy"] not in ENERGY:
            raise ValueError(f"energy is one of {', '.join(ENERGY)}")
        if "minutes" in changes:
            changes["minutes"] = int(changes["minutes"])
        for key in ("remind_at", "due"):
            if key in changes:
                changes[key] = _loops.iso(_loops.to_utc(changes[key]))
        if place == "waiting":
            waiting = dict(changes.get("waiting") or loop.waiting or {})
            if not waiting.get("on"):
                raise ValueError(
                    "Waiting For needs to say on whom: waiting={'on': '<person or session>'}"
                )
            waiting.setdefault("since", _loops.iso(now))
            changes["waiting"] = waiting
        if place == "reference":
            changes["remind_at"] = None  # not actionable: nothing to come back for
        if accepted is None:
            accepted = by == "owner"
        if accepted:
            changes["proposed_by"] = None
        return _loops.mark(
            loop,
            now,
            "organised",
            by=by,
            list=place,
            note=f"{loop.list} -> {place}",
            **changes,
        )

    def check_place(self, place: str) -> str:
        if place not in self.places:
            raise ValueError(
                f"GTD has no list {place!r}; its lists are {', '.join(self.places)}"
            )
        return place

    # -- review -------------------------------------------------------------------

    def review(self, loops: Iterable[_loops.Loop], now: datetime) -> dict[str, Any]:
        """The Weekly Review as exceptions: only what needs a decision is listed.

        >>> from datetime import timezone
        >>> now = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)
        >>> stuck = _loops.new_loop("Draft", now=now, id="loop-s", list="someday", project="Book")
        >>> packet = GTD().review([stuck], now)
        >>> [r["id"] for r in packet["get_current"]["stalled_projects"]], packet["counts"]["someday"]
        (['Book'], 1)
        """
        now = _loops.to_utc(now)
        open_ = [loop for loop in loops if loop.open]
        soon = now + self.coming_up
        inbox, proposals, overdue, fired, coming, chase, someday = (
            [] for _ in range(7)
        )
        for loop in open_:
            if loop.list == self.inbox:
                inbox.append(_row(loop, "captured, not clarified"))
                continue
            if loop.proposed_by:
                proposals.append(
                    _row(
                        loop, f"proposed by {loop.proposed_by}: accept, change or drop"
                    )
                )
            if loop.due and _loops.to_utc(loop.due) < now:
                overdue.append(_row(loop, f"was due {loop.due}"))
            elif loop.state == "input-required":
                fired.append(_row(loop, "came back and is still open"))
            else:
                dates = [
                    (k, _loops.to_utc(getattr(loop, k)))
                    for k in ("remind_at", "due")
                    if getattr(loop, k)
                ]
                near = [(k, d) for k, d in dates if now < d <= soon]
                if near:
                    k, d = min(near, key=lambda kd: kd[1])
                    coming.append(
                        _row(
                            loop,
                            f"{'due' if k == 'due' else 'comes back'} {_loops.iso(d)}",
                        )
                    )
            if loop.list == "waiting":
                why = self._chase(loop, now)
                if why:
                    chase.append(_row(loop, why))
            if loop.list == "someday":
                someday.append(loop)
        stalled = self._stalled(open_)
        someday.sort(key=lambda loop: loop.created)
        return {
            "method": self.name,
            "at": _loops.iso(now),
            "get_clear": {"in": inbox, "proposals": proposals},
            "get_current": {
                "overdue": overdue,
                "fired": fired,
                "coming_up": coming,
                "waiting_to_chase": chase,
                "stalled_projects": stalled,
            },
            "get_creative": {
                "someday": [
                    _row(loop, "still worth keeping? activate, keep or drop")
                    for loop in someday[: self.someday_sample]
                ]
            },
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
        since = _loops.to_utc(waiting.get("since") or _last_touch(loop))
        if now - since >= self.chase_after:
            return f"waiting on {on} for {(now - since).days} days"
        return None

    def _stalled(self, open_: list[_loops.Loop]) -> list[dict[str, Any]]:
        """Projects with open loops but no accepted next action or waiting-for."""
        by_project: dict[str, list[_loops.Loop]] = {}
        for loop in open_:
            if loop.project:
                by_project.setdefault(loop.project, []).append(loop)
        rows = []
        for project, members in sorted(by_project.items()):
            moving = any(
                loop.list in ("next", "waiting") and not loop.proposed_by
                for loop in members
            )
            if not moving:
                rows.append(
                    {
                        "id": project,
                        "title": project,
                        "list": "project",
                        "why": "no next action: what is the next step?",
                        "loops": [loop.id for loop in members],
                    }
                )
        return rows

    # -- engage -------------------------------------------------------------------

    def engage(
        self,
        loops: Iterable[_loops.Loop],
        now: datetime,
        *,
        context: str | None = None,
        minutes: int | None = None,
        energy: str | None = None,
        limit: int | None = None,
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
        ready = []
        for loop in loops:
            if not loop.open or loop.list != "next" or loop.proposed_by:
                continue
            if loop.remind_at and _loops.to_utc(loop.remind_at) > now:
                continue
            if context and loop.contexts and context not in loop.contexts:
                continue
            if minutes is not None and loop.minutes and loop.minutes > minutes:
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
                0 if loop.state == "input-required" else 1,
                loop.created,
                loop.id,
            )

        rows = []
        for loop in sorted(ready, key=priority)[: limit or self.engage_limit]:
            why = []
            if loop.due:
                why.append(f"due {loop.due}")
            if loop.state == "input-required":
                why.append("came back to you")
            if loop.minutes:
                why.append(f"{loop.minutes} min")
            if loop.contexts:
                why.append(" ".join(loop.contexts))
            rows.append(
                {**_row(loop, ", ".join(why) or "next action"), "project": loop.project}
            )
        return rows


def _words(value: Any) -> tuple[str, ...]:
    """Contexts as a tuple, from a list or a comma/space separated string."""
    if isinstance(value, str):
        value = value.replace(",", " ").split()
    return tuple(str(v) for v in value if str(v).strip())
