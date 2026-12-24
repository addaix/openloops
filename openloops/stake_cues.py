"""The stakes of a plan drawn as HTML: a component any approval page can use (ADR-029).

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

__all__ = [
    "cue_css",
    "cue_banner",
    "cue_chips",
    "cue_mark",
    "cue_text",
    "plan_facts",
    "gesture_phrase",
]

#: The dimensions in the order they are shown.
SHOWN = ("undo", "reach", "harm", "size", "sure")
#: How many steps a plan's banner names before it says how many more there are.
STEPS_NAMED = 3

_BASE_CSS = """
.cue-icon{flex:none;width:1.15em;height:1.15em;fill:none;stroke:currentColor;stroke-width:2;
stroke-linecap:round;stroke-linejoin:round}
.cue-chips{display:flex;flex-wrap:wrap;gap:4px 14px;list-style:none;margin:6px 0;padding:0;
font-size:.9rem}
.cue-calm .cue-but{color:var(--fg,inherit)}
.cue-look .cue-icon{width:1.3em;height:1.3em}
.cue-chips li{display:inline-flex;align-items:center;gap:5px;color:var(--cue-quiet)}
.cue-chips li.cue-marked{color:var(--cue-ink,inherit);font-weight:650}
.cue-chips li.cue-unknown{border:1.5px dashed currentColor;border-radius:5px;padding:0 6px}
.cue-crossed{position:relative;display:inline-flex}
.cue-crossed::after{content:"";position:absolute;left:-1px;right:-1px;top:50%;height:2px;
background:currentColor;transform:rotate(-45deg)}
.cue-banner{display:flex;gap:12px;align-items:flex-start}
.cue-banner p{margin:0}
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
    """The component's styles. *quiet* and *quiet_dark* are the page's own muted text."""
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


def cue_mark(look: str) -> str:
    """A look's icon and words, inline (for one step's heading)."""
    about = spec()["looks"][look]
    icon = _icon(about["icon"]) if about["icon"] else ""
    return f'<span class="cue-look">{icon}{_html.escape(about["word"])}</span>'


def _facts(read: Mapping[str, Any]) -> list[tuple[str, str, str, bool]]:
    """``(dimension, value, words, marked)`` for each value worth showing, in order.
    *marked*: it is not one of the dimension's mild values, so it is why one should look."""
    rows = []
    for dimension in SHOWN:
        about = spec()["dimensions"][dimension]
        have = read[dimension]
        for value in have if isinstance(have, list) else [have]:
            marked = value not in about["mild"]
            if dimension == "sure" and not marked:
                continue  # a sure reading is not news
            rows.append((dimension, value, about["values"][value], marked))
    return rows


def _chip(dimension: str, value: str, words: str, marked: bool) -> str:
    icons = spec()["icons"]
    if value == UNKNOWN or dimension == "sure":
        icon = _icon("unknown")
    elif dimension == "undo":
        icon = _icon("undo")
        icon = f'<span class="cue-crossed">{icon}</span>' if value == "none" else icon
    else:
        icon = _icon(value) if value in icons else ""
    classes = " ".join(
        name
        for name, on in (("cue-marked", marked), ("cue-unknown", value == UNKNOWN))
        if on
    )
    return f'<li class="{classes}">{icon}{_html.escape(words)}</li>'


def cue_chips(read: Mapping[str, Any]) -> str:
    """One step's dimensions (:func:`openloops.stakes.read_step`), an icon and words each:
    what stands out is bold in the look's colour, what is not known has a dashed frame."""
    chips = "".join(_chip(*fact) for fact in _facts(read))
    return f'<ul class="cue-chips cue-{read["look"]}">{chips}</ul>'


def cue_text(read: Mapping[str, Any]) -> str:
    """One step's stakes as a line of text: the look's words, then what stands out (all of
    it when nothing does)."""
    facts = _facts(read)
    word = spec()["looks"][read["look"]]["word"]
    marked = [words for *_, words, stands_out in facts if stands_out]
    if marked and read["look"] == "calm":
        return f"{word}, but {_sentence(marked).lower()}"
    return f"{word}: {_sentence(marked or [f[2] for f in facts])}"


def _sentence(words: Sequence[str]) -> str:
    return ", ".join([words[0], *(w[0].lower() + w[1:] for w in words[1:])])


def plan_facts(plan: Mapping[str, Any]) -> str:
    """What gives the plan (:func:`openloops.stakes.read_plan`) its look, by step:
    ``s2: No undo, Data, Lasting damage at worst``."""
    named: Sequence[str] = plan["steps"][:STEPS_NAMED]
    alone = len(plan["reads"]) == 1  # no need to say which step
    parts = []
    for i in named:
        facts = cue_text(plan["reads"][i]).split(": ", 1)[1]
        parts.append(facts if alone else f"{i}: {facts}")
    more = len(plan["steps"]) - len(named)
    return "; ".join(parts) + (f"; and {more} more" if more else "")


def _calm_facts(plan: Mapping[str, Any]) -> str:
    """What a calm plan still has to say, as html (``Routine, but no undo.``), else that it
    can be undone: never that it is safe."""
    word = _html.escape(spec()["looks"]["calm"]["word"])
    said = [
        words.lower()
        for read in plan["reads"].values()
        for *_, words, marked in _facts(read)
        if marked
    ]
    if not said:
        return f"<p>{word}: can be undone, a nuisance at worst.</p>"
    facts = _html.escape(", ".join(dict.fromkeys(said)))
    return f'<p class="cue-but">{word}, but <strong>{facts}</strong>.</p>'


def cue_banner(plan: Mapping[str, Any], *, says: str = "") -> str:
    """The look of a whole plan, at a glance: its icon, its words and the facts behind it,
    or *says*, plain text in the facts' place (what the plan changes, by the buttons)."""
    look = spec()["looks"][plan["look"]]
    icon = _icon(look["icon"]) if look["icon"] else ""
    if plan["look"] == "calm":
        body = _calm_facts(plan)
    else:
        body = (
            f'<div><strong class="cue-word">{_html.escape(look["word"])}</strong>'
            f"<p>{_html.escape(says or plan_facts(plan))}</p></div>"
        )
    return f'<div class="cue-banner cue-{plan["look"]}" role="note">{icon}{body}</div>'


def gesture_phrase(plan: Mapping[str, Any]) -> str:
    """The words to type before Approve, for a look that asks for a gesture; else ``""``.

    They are what stands out in the first step that gives the plan its look: the undo and
    the first harm (``no undo, data``), so that what is typed is what matters."""
    look = spec()["looks"][plan["look"]]
    if not (look.get("gesture") or {}).get("type"):
        return ""
    for step in plan["steps"]:
        facts = _facts(plan["reads"][step])
        said = [words for d, _, words, marked in facts if d == "undo" and marked]
        said += [v for d, v, _, _ in facts if d == "harm" and v != UNKNOWN][:1]
        if said:
            return ", ".join(said).lower()
    return look["word"].lower()
