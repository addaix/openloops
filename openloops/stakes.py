"""What is at stake in a command, and how it should look before somebody approves it.

An approval page that looks the same for a dry run and for an overwritten key gets the
same click. This module reads each step's stakes on five dimensions and gives it one of
three looks, so that the difference is seen before anything is read (ADR-029):

``undo``   can it be undone: easy, partial, none.
``reach``  how far it goes: this machine, the person's own accounts, the public, others.
``harm``   what it could hurt: data, money, privacy, access, a running service.
``size``   how bad at its plausible worst: minor, serious, severe.
``sure``   how sure the reading is: yes, partly, disputed, not reviewed.

Each value is **judged** by the independent reviewer (its ``stakes`` field), **computed**
from the deterministic floor's reasons (:mod:`openloops.command_risk`), or ``unknown``.
An unknown is shown as one, and a step with an unknown is never calm. Where the rules read
a step worse than the reviewer does, the reading is ``disputed``, and not calm either.

The looks are ``calm``, ``careful`` and ``grave``. **A look adds a cue and nothing else**:
it changes no level, no approval and no check, and its words never say that a step is safe.

Everything that is a choice (the values and their words, the rules from dimensions to
look) is data in ``data/stakes.json``, which any other approval surface can read. Pure,
but for reading that file.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from functools import lru_cache
from importlib import resources
from typing import Any

from openloops.command_risk import interactive_reasons, risk_floor

__all__ = [
    "spec",
    "read_step",
    "read_plan",
    "look_for",
    "expected_cost",
    "budget_report",
]

#: Not known: never rounded to a milder value.
UNKNOWN = "unknown"


@lru_cache(maxsize=1)
def spec() -> dict[str, Any]:
    """``data/stakes.json``: the dimensions, what the floor says of them, the rules."""
    path = resources.files("openloops").joinpath("data/stakes.json")
    return json.loads(path.read_text(encoding="utf-8"))


def _values(dimension: str) -> list[str]:
    """The values of *dimension*, mildest first (``unknown`` last)."""
    return list(spec()["dimensions"][dimension]["values"])


def _worse(dimension: str, a: str, b: str) -> bool:
    """Is value *a* worse than *b*? An unknown is not comparable: never worse or better."""
    if UNKNOWN in (a, b):
        return False
    order = _values(dimension)
    return order.index(a) > order.index(b)


def _known(dimension: str, value: Any) -> str:
    return value if isinstance(value, str) and value in _values(dimension) else UNKNOWN


def _judged(review: Mapping[str, Any] | None) -> dict[str, Any]:
    """The reviewer's ``stakes``, each value one the spec knows, or ``unknown``."""
    said = (review or {}).get("stakes")
    said = said if isinstance(said, Mapping) else {}
    out: dict[str, Any] = {
        d: _known(d, said.get(d)) for d in ("undo", "reach", "size", "sure")
    }
    harm = said.get("harm")
    if isinstance(harm, Sequence) and not isinstance(harm, str):
        kinds = {_known("harm", h) for h in harm}
        out["harm"] = [h for h in _values("harm") if h in kinds]
    else:
        out["harm"] = [UNKNOWN]
    return out


def _computed(command: str) -> dict[str, Any]:
    """What the floor's own reasons say of each dimension (``unknown`` where they are
    silent), and ``because``: the reason behind each value."""
    level, reasons = risk_floor(command)
    hands = interactive_reasons(command)
    if level == "run" and not hands:  # every program in it is known, and only reads
        return {
            "undo": "easy",
            "reach": "machine",
            "harm": [],
            "size": "minor",
            "only_reads": True,
            "because": {},
        }
    out: dict[str, Any] = {"undo": UNKNOWN, "reach": UNKNOWN, "size": UNKNOWN}
    harm: set[str] = set()
    because: dict[str, str] = {}
    for reason in [*reasons, *hands]:
        for start, says in spec()["floor"]["reasons"].items():
            if not reason.startswith(start):
                continue
            harm.update(says.get("harm", ()))
            for d in ("undo", "reach"):
                if d in says and (out[d] == UNKNOWN or _worse(d, says[d], out[d])):
                    out[d], because[d] = says[d], reason
    out["harm"] = [h for h in _values("harm") if h in harm] or [UNKNOWN]
    return {**out, "only_reads": False, "because": because}


def _matches(rule: Mapping[str, Any], read: Mapping[str, Any]) -> bool:
    """Does every condition of *rule* hold? A condition lists the values that match."""
    for key, wanted in rule["when"].items():
        have = read.get(key)
        have = set(have) if isinstance(have, (list, tuple)) else {have}
        if not have & set(wanted):
            return False
    return True


def look_for(
    read: Mapping[str, Any], *, rules: Sequence[Mapping[str, Any]] | None = None
) -> tuple[str, str]:
    """The look of a reading, and why: the first of the spec's ``rules`` that matches."""
    for rule in spec()["rules"] if rules is None else rules:
        if _matches(rule, read):
            return rule["look"], rule["why"]
    raise ValueError("no rule matched: the last rule must have no condition")


def read_step(step: Mapping[str, Any]) -> dict[str, Any]:
    """The stakes of one plan step (``command``, ``level``, ``review``): a value per
    dimension, ``source`` (judged, computed or unknown, per dimension), ``disputes`` (each
    rule that reads it worse than the reviewer did), ``look`` and ``why``."""
    computed = _computed(str(step.get("command") or ""))
    judged = _judged(step.get("review"))
    read: dict[str, Any] = {"level": str(step.get("level") or "")}
    source: dict[str, str] = {}
    disputes: list[str] = []
    for d in ("undo", "reach", "size"):
        best, floor = judged[d], computed[d]
        if best == UNKNOWN:
            best = floor
            source[d] = UNKNOWN if floor == UNKNOWN else "computed"
        else:
            source[d] = "judged"
            if _worse(d, floor, best):
                disputes.append(computed["because"].get(d, ""))
        read[d] = best
    if judged["harm"] != [UNKNOWN]:
        read["harm"], source["harm"] = judged["harm"], "judged"
    else:
        read["harm"] = computed["harm"]
        source["harm"] = UNKNOWN if computed["harm"] == [UNKNOWN] else "computed"
    read["sure"], source["sure"] = judged["sure"], "judged"
    if computed["only_reads"]:
        read["sure"], source["sure"] = "yes", "computed"
    elif disputes and judged["sure"] != UNKNOWN:
        read["sure"], source["sure"] = "disputed", "computed"
    elif judged["sure"] == UNKNOWN:
        source["sure"] = UNKNOWN
    look, why = look_for(read)
    return {
        **read,
        "source": source,
        "disputes": sorted(set(disputes)),
        "look": look,
        "why": why,
    }


def read_plan(steps: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """A plan's look: its gravest step's. ``counts`` says how many steps wear each look,
    ``steps`` the ids of those that give the plan its look, ``reads`` each step's reading.
    No steps: the mildest look."""
    order = list(spec()["looks"])
    reads = [(str(s.get("id") or ""), read_step(s)) for s in steps]
    look = max((r["look"] for _, r in reads), key=order.index, default=order[0])
    return {
        "look": look,
        "steps": [i for i, r in reads if r["look"] == look],
        "counts": {k: sum(r["look"] == k for _, r in reads) for k in order},
        "reads": dict(reads),
    }


def expected_cost(pairs: Iterable[tuple[str, str]]) -> float:
    """The mean cost of ``(look deserved, look given)`` pairs under the spec's ``costs``:
    how two sets of rules are compared, never by how often they are right (the errors do not
    cost the same).

    >>> expected_cost([('calm', 'calm')])
    0.0
    """
    matrix = spec()["costs"]["matrix"]
    costs = [matrix[deserved][given] for deserved, given in pairs]
    return sum(costs) / len(costs) if costs else 0.0


def budget_report(looks: Sequence[str]) -> dict[str, Any]:
    """How often each look was worn over *looks* (one per plan shown, newest first), and a
    warning for each strong look above its share in the spec's ``budget``. Too few plans to
    say: no warning. Warnings change nothing: no step's look is held down to fit.

    >>> budget_report(['grave'] * 5 + ['calm'] * 15)['warnings']
    ["'Stop and read' was on 25% of the last 20 plans (at most 10% keeps it worth stopping for)"]
    """
    budget = spec()["budget"]
    seen = list(looks)[: budget["window"]]
    shares = {k: seen.count(k) / len(seen) if seen else 0.0 for k in spec()["looks"]}
    warnings = [
        f"{spec()['looks'][look]['word']!r} was on {shares[look]:.0%} of the last "
        f"{len(seen)} plans (at most {most:.0%} keeps it worth stopping for)"
        for look, most in budget["max_share"].items()
        if len(seen) >= budget["at_least"] and shares[look] > most
    ]
    return {"plans": len(seen), "shares": shares, "warnings": warnings}
