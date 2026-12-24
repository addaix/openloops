"""The stakes of a plan drawn as HTML: a component any approval page can use (ADR-030).

:mod:`openloops.stakes` says what is at stake and which of three looks it gets; this
module draws it, from the words, colours and icons in ``data/stakes.json``:

* :func:`cue_css`: the styles, light and dark, every class starting with ``cue``;
* :func:`cue_banner`: the look of a whole plan, at a glance (an icon, two words, the facts);
* :func:`cue_chips`: one step's dimensions, at a second look (each an icon and words);
* :func:`cue_text`: the same in one line of text, for a terminal;
* :func:`gesture_phrase`: what must be typed to approve, in the one look that asks for it.

No look is told by colour alone: each has its own words, and its own shape (none, a
triangle, an octagon). The everyday look has no colour and no icon, and never says *safe*.
The output has no script and names no resource, and every text put in it is escaped. Pure.
"""

from __future__ import annotations

import html as _html
from collections.abc import Mapping, Sequence
from typing import Any

from openloops.stakes import UNKNOWN, spec
from openloops.visible_text import visible

__all__ = [
    "cue_css",
    "cue_banner",
    "cue_chips",
    "cue_mark",
    "cue_text",
    "gesture_phrase",
    "gesture_asks",
    "normal_phrase",
    "phrase_pattern",
]

#: The dimensions in the order they are shown.
SHOWN = ("undo", "reach", "harm", "size", "sure")
#: How many steps a plan's banner names before it says how many more there are.
STEPS_NAMED = 3
#: How many facts a line of a banner names; the step shows them all.
FACTS_NAMED = 2
#: How many kinds of harm the typed phrase names.
HARMS_TYPED = 3
#: Which fact is named first when there is room for few.
WORST_FIRST = ("size", "undo", "harm", "reach", "sure")

_BASE_CSS = """
.cue-icon{flex:none;width:1.15em;height:1.15em;fill:none;stroke:currentColor;stroke-width:2;
stroke-linecap:round;stroke-linejoin:round}
.cue-chips{display:flex;flex-wrap:wrap;gap:4px 14px;list-style:none;margin:6px 0;padding:0;
font-size:.9rem}
.cue-calm .cue-but strong{color:var(--cue-text,inherit)}
.cue-look .cue-icon{width:1.3em;height:1.3em}
.cue-chips li{display:inline-flex;align-items:center;gap:5px;color:var(--cue-quiet)}
.cue-chips li.cue-notable{color:var(--cue-text,inherit)}
.cue-chips li.cue-decided{color:var(--cue-ink,inherit);font-weight:650}
.cue-chips li.cue-unknown{border:1.5px dashed currentColor;border-radius:5px;padding:0 6px}
.cue-crossed{position:relative;display:inline-flex}
.cue-crossed::after{content:"";position:absolute;left:-1px;right:-1px;top:50%;height:2px;
background:currentColor;transform:rotate(-45deg)}
.cue-banner{display:flex;gap:12px;align-items:flex-start}
.cue-banner p{margin:0}
.cue-steps{list-style:none;margin:2px 0 0;padding:0}
.cue-word{display:block;font-weight:700}
.cue-careful.cue-banner{background:var(--cue-tint);color:var(--cue-ink);padding:10px 14px;
border-left:6px solid var(--cue-edge);border-radius:0 7px 7px 0}
.cue-careful.cue-banner>.cue-icon{width:28px;height:28px}
.cue-grave.cue-banner{background:var(--cue-fill);color:var(--cue-on);padding:18px 16px;
border:3px solid var(--cue-edge);border-radius:7px;font-size:1.05rem}
.cue-grave.cue-banner>.cue-icon{width:52px;height:52px}
.cue-grave.cue-banner .cue-word{font-size:1.6rem;line-height:1.2;font-weight:800}
.cue-calm.cue-banner{color:var(--cue-quiet);font-size:.95rem}
"""


def _tokens(look: str, mode: str) -> str:
    return "".join(f"--cue-{k}:{v};" for k, v in spec()["looks"][look][mode].items())


def cue_css(*, quiet: str = "#5f5f69", quiet_dark: str = "#a3a3ae") -> str:
    """The component's styles. *quiet* and *quiet_dark* are the page's own muted text; its
    main text is inherited, or the page's ``--cue-text``."""
    coloured = [k for k, v in spec()["looks"].items() if "light" in v]
    light = "".join(f".cue-{k}{{{_tokens(k, 'light')}}}" for k in coloured)
    dark = "".join(f".cue-{k}{{{_tokens(k, 'dark')}}}" for k in coloured)
    return (
        f":root{{--cue-quiet:{quiet}}}{light}"
        f"@media (prefers-color-scheme:dark){{:root{{--cue-quiet:{quiet_dark}}}{dark}}}"
        f"{_BASE_CSS}"
    )


def _icon(name: str) -> str:
    body = spec()["icons"][name]
    return f'<svg class="cue-icon" viewBox="0 0 24 24" aria-hidden="true">{body}</svg>'


def _e(text: str) -> str:
    """*text* escaped, with every control or format character shown as a code."""
    return _html.escape(visible(text))


def cue_mark(look: str) -> str:
    """A look's icon and words, inline (for one step's heading)."""
    about = spec()["looks"][look]
    icon = _icon(about["icon"]) if about["icon"] else ""
    return f'<span class="cue-look">{icon}{_html.escape(about["word"])}</span>'


def _facts(read: Mapping[str, Any]) -> list[tuple[str, str, str, bool]]:
    """``(dimension, value, words, notable)`` for each value worth showing, in order.
    *notable*: it is not one of the dimension's mild values."""
    rows = []
    for dimension in SHOWN:
        about = spec()["dimensions"][dimension]
        have = read[dimension]
        for value in have if isinstance(have, list) else [have]:
            notable = value not in about["mild"]
            if dimension == "sure" and not notable:
                continue  # a sure reading is not news
            rows.append((dimension, value, about["values"][value], notable))
    return rows


def _nothing_known(read: Mapping[str, Any]) -> bool:
    return all(read[d] in (UNKNOWN, [UNKNOWN]) for d in SHOWN)


def _worst(read: Mapping[str, Any], limit: int = FACTS_NAMED) -> list[str]:
    """The words of the *limit* facts that matter most: those that gave the look first,
    then by :data:`WORST_FIRST`. A partly sure reading alone is left to the step."""
    if _nothing_known(read):
        return [spec()["nothing_known"]]
    facts = [f for f in _facts(read) if f[3] and f[:2] != ("sure", "partly")]
    facts.sort(key=lambda f: (f[0] not in read["because"], WORST_FIRST.index(f[0])))
    return [words for _, _, words, _ in facts[:limit]]


def _chip(read: Mapping[str, Any], fact: tuple[str, str, str, bool]) -> str:
    dimension, value, words, notable = fact
    icons = spec()["icons"]
    if value == "disputed":  # say what they disagree on, not only that they do
        words = f"{words}: {'; '.join(read['disputes'])}"
    if value == UNKNOWN or dimension == "sure":
        icon = _icon("unknown")
    elif dimension == "undo":
        icon = _icon("undo")
        icon = f'<span class="cue-crossed">{icon}</span>' if value == "none" else icon
    else:
        icon = _icon(value if value in icons else dimension)
    decided = notable and (dimension in read["because"] or read["level"] == "refuse")
    classes = {
        "cue-decided": decided and read["look"] != "calm",
        "cue-notable": notable,
        "cue-unknown": value == UNKNOWN,
    }
    named = " ".join(name for name, on in classes.items() if on)
    return f'<li class="{named}">{icon}{_html.escape(words)}</li>'


def cue_chips(read: Mapping[str, Any]) -> str:
    """One step's dimensions (:func:`openloops.stakes.read_step`), an icon and words each.
    The facts that gave the look are bold in its colour, the others worth knowing in the
    text's colour, the mild ones muted; what is not known has a dashed frame."""
    if _nothing_known(read):
        words = _html.escape(spec()["nothing_known"])
        chips = f'<li class="cue-decided cue-unknown">{_icon("unknown")}{words}</li>'
    else:
        chips = "".join(_chip(read, fact) for fact in _facts(read))
    return f'<ul class="cue-chips cue-{read["look"]}">{chips}</ul>'


def _sentence(words: Sequence[str]) -> str:
    return ", ".join([words[0], *(w[0].lower() + w[1:] for w in words[1:])])


def _calm_line(reads: Sequence[Mapping[str, Any]]) -> tuple[str, str]:
    """What a calm plan says, as its opening and its facts: ``Routine:`` and that it can
    be undone, else the two facts that matter most. Never that it is safe."""
    look = spec()["looks"]["calm"]
    size = spec()["dimensions"]["size"]
    ranked = sorted(reads, key=lambda r: r["size"] in size["mild"])
    said = list(dict.fromkeys(w for r in ranked for w in _worst(r)))[:FACTS_NAMED]
    if not said:
        mild = [spec()["dimensions"]["undo"]["values"]["easy"], size["values"]["minor"]]
        return f"{look['word']}:", _sentence(mild).lower()
    if any(r["size"] not in size["mild"] for r in reads):
        return f"{look['word_when_it_could_cost']}:", _sentence(said).lower()
    return f"{look['word']}, but", _sentence(said).lower()


def cue_text(read: Mapping[str, Any]) -> str:
    """One step's stakes as a line of text, for a terminal: the look's words, then the
    facts that matter most."""
    sure = spec()["dimensions"]["sure"]["values"]
    rest = f"; {sure['partly'].lower()}" if read["sure"] == "partly" else ""
    if read["look"] == "calm":
        return " ".join(_calm_line([read])) + rest
    said = _worst(read, len(SHOWN)) or [read["why"]]
    return f"{spec()['looks'][read['look']]['word']}: {_sentence(said)}{rest}"


def _lines(plan: Mapping[str, Any], says: Mapping[str, str] | None) -> str:
    """One line per step that gives the plan its look, worst first, and the ids of those
    left out. A plan of one step names no step and says why instead of its facts, which the
    step itself shows."""
    lines = []
    for step in plan["steps"][:STEPS_NAMED]:
        read = plan["reads"][step]
        text = (says or {}).get(step)
        if len(plan["reads"]) == 1:
            why = f"{_worst(read)[0]}." if _nothing_known(read) else read["why"]
            return f"<p>{_e(text or why)}</p>"
        said = _worst(read) if read["because"] else []  # else the rule itself says why
        text = text or _sentence(said or [read["why"]])
        lines.append(f"<li><b>{_e(step)}</b> {_e(text)}</li>")
    left_out = plan["steps"][STEPS_NAMED:]
    if left_out:
        names = _e(", ".join(left_out))
        lines.append(f"<li>and {len(left_out)} more: {names}</li>")
    return f'<ul class="cue-steps">{"".join(lines)}</ul>'


def cue_banner(
    plan: Mapping[str, Any], *, says: Mapping[str, str] | None = None
) -> str:
    """The look of a whole plan (:func:`openloops.stakes.read_plan`), at a glance: its
    icon, its words, and a line per step that gives it. *says* (by step id) is plain text
    in the place of a step's facts: what it changes, for the band beside the buttons."""
    look = spec()["looks"][plan["look"]]
    icon = _icon(look["icon"]) if look["icon"] else ""
    if plan["look"] == "calm":
        opening, facts = _calm_line(list(plan["reads"].values()))
        facts = _html.escape(facts)
        plain = opening == f"{look['word']}:"
        facts = facts if plain else f"<strong>{facts}</strong>"
        body = f'<p class="{"" if plain else "cue-but"}">{opening} {facts}.</p>'
    else:
        word = _html.escape(look["word"])
        body = (
            f'<div><strong class="cue-word">{word}</strong>{_lines(plan, says)}</div>'
        )
    return f'<div class="cue-banner cue-{plan["look"]}" role="note">{icon}{body}</div>'


def gesture_phrase(plan: Mapping[str, Any]) -> str:
    """The words to type before Approve, for a look that asks for a gesture; else ``""``.

    They are what matters in all the steps that give the plan its look: the worst undo,
    then the first :data:`HARMS_TYPED` kinds of harm (``no undo, data``): enough to stop
    the hand, short enough to type. The page lists them all."""
    look = spec()["looks"][plan["look"]]
    if not (look.get("gesture") or {}).get("type"):
        return ""
    about = spec()["dimensions"]
    reads = [plan["reads"][step] for step in plan["steps"]]
    undo = [v for v in about["undo"]["values"] if any(r["undo"] == v for r in reads)]
    undo = [v for v in undo if v != UNKNOWN or undo[-2:-1] != ["none"]]
    harms = [h for h in about["harm"]["values"] if h != UNKNOWN]
    said = [about["undo"]["typed"][undo[-1]]]
    said += [h for h in harms if any(h in r["harm"] for r in reads)][:HARMS_TYPED]
    return normal_phrase(", ".join(w for w in said if w) or look["word"])


def gesture_asks() -> str:
    """The words before the phrase (``To approve, type``), from the look that asks it."""
    looks = spec()["looks"].values()
    return next((k["gesture"]["asks"] for k in looks if k.get("gesture")), "")


def normal_phrase(text: str) -> str:
    """*text* as a typed phrase is compared: case and spacing do not matter.

    >>> normal_phrase('  No undo,data ')
    'no undo, data'
    """
    return ", ".join(" ".join(p.split()) for p in text.split(",")).strip().lower()


def _any_case(c: str) -> str:
    """One character of a pattern: a letter in either case, a digit, or any character (a
    sign that would mean something in a pattern must not keep the right words out)."""
    if c.isalpha() and len(c.upper()) == 1:
        return f"[{c}{c.upper()}]"
    return c if c.isdigit() else "."


def phrase_pattern(phrase: str) -> str:
    """An html ``pattern`` that takes what :func:`normal_phrase` makes equal to *phrase*.

    >>> phrase_pattern('no, ok')
    '\\\\s*[nN][oO]\\\\s*,\\\\s*[oO][kK]\\\\s*'
    """
    parts = [
        r"\s+".join("".join(_any_case(c) for c in word) for word in part.split())
        for part in phrase.split(",")
    ]
    return r"\s*" + r"\s*,\s*".join(parts) + r"\s*"
