"""The organising method: the seam between the loop record and the system that organises it.

A loop (:class:`openloops.loops.Loop`) records one commitment and stays neutral about
how commitments are organised: its ``list`` field is a *place* whose vocabulary belongs
to a method. A **method** supplies that vocabulary and the five operations that
personal organising methods share (Getting Things Done, Personal Kanban, PARA, the
Bullet Journal, the Eisenhower matrix and the apps that implement them; the comparison
is in ``docs/research/organising-methods-seam.md``):

- **capture**: where an unclarified item lands (``inbox``);
- **clarify**: which questions an item is asked, and where the answers send it
  (``questions``, ``clarify``);
- **organise**: the places, and the rule for moving a loop to one (``places``,
  ``organise``);
- **review**: what is surfaced for a decision, as exceptions (``review``);
- **engage**: how the next thing to do is chosen (``engage``).

Every function in openloops that needs a method takes it as one keyword argument,
``method=``, defaulting to :data:`DFLT_METHOD` (Getting Things Done,
:class:`openloops.gtd.GTD`), the only method implemented. A second one is a class with
the same attributes, passed in; nothing else changes.

The owner's attention is the costly resource the method protects. Agents do the
clerical half of each operation (capture with a source, a proposed clarification, the
review packet prepared in advance); a loop an agent made stays a *proposal*
(``proposed_by`` set) until the owner organises it, and a proposal never pushes.

>>> m = default_method()
>>> m.name, m.inbox, m.inbox in m.places
('gtd', 'in', True)
>>> isinstance(m, Method)
True
>>> sorted(describe(m))
['inbox', 'name', 'places', 'questions']
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if (
    TYPE_CHECKING
):  # the record module imports this one lazily, never the reverse at import
    from openloops.loops import Loop

__all__ = ["Question", "Method", "default_method", "describe", "capture"]


@dataclass(frozen=True)
class Question:
    """One question a method's clarify step asks of an item.

    ``key`` is the answer's name in the mapping given to ``clarify``; ``kind`` is one of
    ``bool``, ``choice`` (then ``choices`` lists them), ``text``, ``minutes``, ``time``.
    ``when`` names the answer this question depends on (``"actionable=false"``), so an
    agent or a form can skip what does not apply.
    """

    key: str
    ask: str
    kind: str = "bool"
    choices: tuple[str, ...] = ()
    when: str | None = None

    def as_dict(self) -> dict[str, Any]:
        d = {"key": self.key, "ask": self.ask, "kind": self.kind}
        if self.choices:
            d["choices"] = list(self.choices)
        if self.when:
            d["when"] = self.when
        return d


@runtime_checkable
class Method(Protocol):
    """What an organising method supplies. Pure: no clock, file or network.

    - ``name``: a short id (``gtd``).
    - ``places``: the values a loop's ``list`` may take under this method.
    - ``inbox``: the place an unclarified capture lands (one of ``places``).
    - ``questions``: what ``clarify`` asks, in order.
    - ``clarify(answers)``: where those answers send the item, as data:
      ``{place, changes, do_now, close, why}``. ``place`` is ``None`` when the item
      leaves the system (``close`` then says how, e.g. ``canceled``).
    - ``organise(loop, place, now, by=, accepted=, **fields)``: the loop moved to
      ``place`` with ``fields`` set, logged; refuses a place or field the method does not
      know. The owner organising a proposal accepts it.
    - ``review(loops, now)``: the exceptions that need a decision, grouped by section;
      each row ``{id, title, list, why}``.
    - ``engage(loops, now, context=, minutes=, energy=, limit=)``: the candidates to do
      now, best first, each with ``why``. A method may ignore filters it has no use for.
    """

    name: str
    places: tuple[str, ...]
    inbox: str
    questions: tuple[Question, ...]

    def clarify(self, answers: Mapping[str, Any]) -> dict[str, Any]: ...

    def organise(
        self,
        loop: Loop,
        place: str,
        now: datetime,
        *,
        by: str = "owner",
        accepted: bool | None = None,
        **fields: Any,
    ) -> Loop: ...

    def review(self, loops: Iterable[Loop], now: datetime) -> dict[str, Any]: ...

    def engage(
        self,
        loops: Iterable[Loop],
        now: datetime,
        *,
        context: str | None = None,
        minutes: int | None = None,
        energy: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]: ...


def default_method() -> Method:
    """The method used wherever ``method=`` is not given: Getting Things Done."""
    from openloops.gtd import GTD

    return GTD()


def describe(method: Method | None = None) -> dict[str, Any]:
    """A method's vocabulary as flat JSON: what an agent reads before clarifying for it."""
    method = method or default_method()
    return {
        "name": method.name,
        "places": list(method.places),
        "inbox": method.inbox,
        "questions": [q.as_dict() for q in method.questions],
    }


def capture(
    title: str,
    *,
    by: str,
    source: Mapping[str, Any] | None = None,
    method: Method | None = None,
    now: datetime | None = None,
    id: str | None = None,
) -> Loop:
    """A capture made by ``by`` (an agent), on the method's inbox, as a proposal.

    It never pushes and never reaches ``engage`` until the owner organises it. ``source``
    (``{kind, ref, quote, said_by}``) is what makes it traceable; keep the owner's words.

    >>> from datetime import timezone
    >>> loop = capture("Call the notary", by="bosun", source={"kind": "voice", "quote": "call the notary"},
    ...                now=datetime(2026, 11, 28, tzinfo=timezone.utc), id="loop-c")
    >>> loop.list, loop.proposed_by, loop.remind_at
    ('in', 'bosun', None)
    """
    from openloops.loops import new_loop

    method = method or default_method()
    return new_loop(
        title,
        source=source,
        by=by,
        now=now,
        id=id,
        method=method,
        list=method.inbox,
        proposed_by=by,
    )
