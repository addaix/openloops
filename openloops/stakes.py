"""What is at stake in a command, and how it should look before somebody approves it.

An approval page that looks the same for a dry run and for an overwritten key gets the
same click. This module reads each step's stakes on five dimensions and gives it one of
three looks, so that the difference is seen before anything is read (ADR-030):

``undo``   can it be undone: easy, partial, none.
``reach``  how far it goes: this machine, the person's own accounts, the public, others.
``harm``   what it could hurt: data, money, privacy, access, a running service.
``size``   how bad at its plausible worst: minor, serious, severe.
``sure``   how sure the reading is: yes, partly, disputed, not reviewed.

Each value is **judged** by the independent reviewer (its ``stakes`` field), **computed**
from the deterministic floor's reasons (:mod:`openloops.command_risk`), or ``unknown``.
An unknown is shown as one, and a step with an unknown is never calm. Where the rules read
a step worse than the reviewer does, their value stands and the reading is ``disputed``,
which is not calm either. ``partly`` sure is said in the step and does not change its look.

The looks are ``calm``, ``careful`` and ``grave``. **A look adds a cue and nothing else**:
it changes no level, no approval and no check, and its words never say that a step is safe.

Everything that is a choice (the values and their words, the rules from dimensions to
look) is data in ``data/stakes.json``, which any other approval surface can read. Pure,
but for reading that file.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from functools import lru_cache
from importlib import resources
from typing import Any

from openloops.command_risk import combine, interactive_reasons, risk_floor
from openloops.predicate_safety import simple_commands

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
    silent), and ``because``: the reason behind each value, a harm by its own name."""
    level, reasons = risk_floor(command)
    hands = interactive_reasons(command)
    out: dict[str, Any] = {d: UNKNOWN for d in ("undo", "reach", "size", "sure")}
    out |= {"harm": [], "because": {}, "floor": level, "only_reads": False}
    reads_only = level == "run" and not hands and bool(simple_commands(command))
    if reads_only:  # there is a command, every program in it is known, and only reads
        reads = {"undo": "easy", "reach": "machine", "size": "minor", "sure": "yes"}
        return out | reads | {"only_reads": True}
    for reason in [*reasons, *hands]:
        for start, says in spec()["floor"]["reasons"].items():
            if not reason.startswith(start):
                continue
            for harm in says.get("harm", ()):
                out["because"].setdefault(harm, reason)
            for d in ("undo", "reach", "sure"):
                if d in says and (out[d] == UNKNOWN or _worse(d, says[d], out[d])):
                    out[d], out["because"][d] = says[d], reason
    out["harm"] = [h for h in _values("harm") if h in out["because"]]
    return out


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
    rule = _rule_for(read, spec()["rules"] if rules is None else rules)
    return rule["look"], rule["why"]


def _rule_for(
    read: Mapping[str, Any], rules: Iterable[Mapping[str, Any]]
) -> Mapping[str, Any]:
    for rule in rules:
        if _matches(rule, read):
            return rule
    raise ValueError("no rule matched: the last rule must have no condition")


# Words for "no undo", anywhere in the reviewer's text. A plain list, not a parser: a wrong
# hit costs a look, a miss could leave a step calm that nobody can take back.
_NO_UNDO = re.compile(
    r"^\W*none\b|\bthere(?: i|')s none\b"
    r"|\bno (?:real |easy |simple )?(?:undo|rollback|recovery|way back|way to (?:undo|restore|recover))\b"
    r"|\b(?:cannot|can't|can not|could not|couldn't) (?:\w+ )?be"
    r" (?:undone|reversed|recovered|restored|taken back|brought back)\b"
    r"|\bnot (?:reversible|recoverable|possible)\b|(?<!not )\birreversibl[ey]\b"
    r"|\b(?:irrecoverabl[ey]|unrecoverabl[ey]|impossible|permanent(?:ly)?|for good)\b",
    re.I,
)
# The whole texts that only look like it: there is nothing to undo.
_NOTHING_TO_UNDO = re.compile(
    r"\W*(?:none|no undo)(?: is)? (?:needed|required|necessary)\b.*"
    r"|\W*none\W+(?:it )?(?:is )?(?:(?:a )?read[- ]only|(?:only )?reads(?: only)?|nothing changes"
    r"|changes nothing|no changes?|(?:a )?dry run|idempotent)\W*",
    re.I | re.S,
)


def _says_no_undo(review: Mapping[str, Any], undo: str) -> bool:
    """Do the reviewer's own words say that there is no undo, though its value is *undo*?
    Beside ``partial``, a text that opens with ``none for`` one part agrees with it."""
    words = str(review.get("undo") or "").replace("\u2019", "'")
    if undo not in ("easy", "partial") or _NOTHING_TO_UNDO.fullmatch(words):
        return False
    if undo == "partial" and re.match(r"\W*none for\b", words, re.I):
        return False
    return bool(_NO_UNDO.search(words))


def no_undo(review: Mapping[str, Any]) -> bool:
    """Does the review say, by its value or in its own words, that there is no undo? The one
    answer for a step's level (:func:`openloops.runbook_issue.apply_review`) and its look.

    >>> no_undo({"undo": "It cannot be undone", "stakes": {"undo": "easy"}})
    True
    """
    judged = _judged(review)["undo"]
    return judged == "none" or _says_no_undo(review, judged)


def read_step(step: Mapping[str, Any]) -> dict[str, Any]:
    """The stakes of one plan step (``command``, ``level``, ``review``): a value per
    dimension, ``source`` (judged, computed or unknown, per dimension), ``disputes`` (why
    the rules, or the reviewer's own words, read it worse than its ``stakes`` do),
    ``look``, ``why``, and ``because``: the dimensions that gave the look.

    Of two readings of a value the worse one stands, and the step is then ``disputed``. The
    ``level`` is the more cautious of the step's and the floor's."""
    review = step.get("review")
    review = review if isinstance(review, Mapping) else {}
    computed, judged = _computed(str(step.get("command") or "")), _judged(review)
    level = str(step.get("level") or computed["floor"])
    read: dict[str, Any] = {"level": combine(level, computed["floor"])}
    source: dict[str, str] = {}
    disputes: list[str] = []
    if judged["undo"] != "none" and no_undo(review) and not computed["only_reads"]:
        judged["undo"] = "none"
        disputes.append("the reviewer's own words: no undo")
    for d in ("undo", "reach", "size"):
        said, floor = judged[d], computed[d]
        # what the rules see is the least it could be: it answers for an unknown only when
        # there is nothing worse, or when the whole command was read
        full = computed["only_reads"] or floor == _values(d)[-2]
        worse = full if said == UNKNOWN else _worse(d, floor, said)
        read[d] = floor if worse else said
        source[d] = "computed" if worse and floor != UNKNOWN else "judged"
        source[d] = UNKNOWN if read[d] == UNKNOWN else source[d]
        if worse and said != UNKNOWN:
            disputes.append(computed["because"][d])
    known = UNKNOWN not in judged["harm"]
    left_out = [h for h in computed["harm"] if h not in judged["harm"]]
    if known:
        disputes += [computed["because"][h] for h in left_out]
    both = {*judged["harm"], *left_out}  # an unknown stays beside what the rules name
    both -= {UNKNOWN} if computed["only_reads"] else set()
    read["harm"] = [h for h in _values("harm") if h in both]
    source["harm"] = "computed" if left_out or not known else "judged"
    source["harm"] = UNKNOWN if UNKNOWN in read["harm"] else source["harm"]
    if computed["sure"] == "disputed":
        disputes.append(computed["because"]["sure"])
    read["sure"], source["sure"] = judged["sure"], "judged"
    if computed["only_reads"]:
        read["sure"], source["sure"] = "yes", "computed"
    elif judged["sure"] == UNKNOWN:
        source["sure"] = UNKNOWN
    elif disputes:
        read["sure"], source["sure"] = "disputed", "computed"
    rule = _rule_for(read, spec()["rules"])
    return {
        **read,
        "source": source,
        "disputes": sorted(set(disputes)),
        "look": rule["look"],
        "why": rule["why"],
        "because": [d for d in spec()["dimensions"] if d in rule["when"]],
    }


def _weight(read: Mapping[str, Any]) -> tuple[int, ...]:
    """How bad a reading is, for putting the worst step first (an unknown is the worst)."""
    return tuple(_values(d).index(read[d]) for d in ("size", "undo", "reach"))


def read_plan(steps: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """A plan's look: its gravest step's. ``counts`` says how many steps wear each look,
    ``steps`` the ids of those that give the plan its look, worst first, ``reads`` each
    step's reading.
    No steps: the mildest look."""
    order = list(spec()["looks"])
    reads: list[tuple[str, dict[str, Any]]] = []
    for n, step in enumerate(steps, 1):  # a step with no id of its own still counts
        name = str(step.get("id") or f"step {n}")
        name = f"{name} ({n})" if name in dict(reads) else name
        reads.append((name, read_step(step)))
    look = max((r["look"] for _, r in reads), key=order.index, default=order[0])
    return {
        "look": look,
        "steps": [
            i
            for i, r in sorted(reads, key=lambda x: _weight(x[1]), reverse=True)
            if r["look"] == look
        ],
        "counts": {k: sum(r["look"] == k for _, r in reads) for k in order},
        "reads": dict(reads),
    }


def expected_cost(
    pairs: Iterable[tuple[str, str]],
    *,
    matrix: Mapping[str, Mapping[str, float]] | None = None,
) -> float:
    """The mean cost of ``(look deserved, look given)`` pairs under the spec's ``costs``:
    how two sets of rules are compared, never by how often they are right (the errors do not
    cost the same). *matrix*: another component's costs, truth then decision.

    >>> expected_cost([('calm', 'calm')])
    0.0
    """
    matrix = spec()["costs"]["matrix"] if matrix is None else matrix
    costs = [matrix[deserved][given] for deserved, given in pairs]
    return sum(costs) / len(costs) if costs else 0.0


def budget_report(looks: Sequence[str]) -> dict[str, Any]:
    """How often each look was worn over *looks* (one per plan shown, newest first), and a
    warning for each strong look above its share in the spec's ``budget``. Too few plans to
    say: no warning. Warnings change nothing: no step's look is held down to fit.

    >>> budget_report(['grave'] * 5 + ['calm'] * 15)['warnings']
    ["'Stop and read' was on 25% of the last 20 plans (at most 15% keeps it worth stopping for)"]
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
