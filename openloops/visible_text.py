"""Text shown to a person with nothing hidden in it: control and format characters spelled out.

A leaf: it imports nothing of openloops, so anything that draws text can use it."""

from __future__ import annotations

import unicodedata

__all__ = ["visible"]


def visible(text: str) -> str:
    r"""*text* with every control and format character shown as ``⟨U+XXXX⟩``, newlines and
    tabs kept: what a person reads before saying yes is what runs. A bidi override
    (Trojan Source) or a terminal escape would otherwise reorder or hide part of a
    command on the screen while the shell runs all of it (#254). Half of a character (a
    lone surrogate) could not be written to a file at all.

    >>> visible("echo ok \u202e;x\x1b[8m")
    'echo ok ⟨U+202E⟩;x⟨U+001B⟩[8m'
    >>> visible("a\tb\nc")
    'a\tb\nc'
    """
    return "".join(
        c
        if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Zl", "Zp")
        else f"⟨U+{ord(c):04X}⟩"
        for c in str(text or "")
    )
