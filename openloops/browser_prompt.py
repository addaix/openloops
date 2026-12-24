"""The one template of a Browser prompt: what a person pastes into a browsing agent (ADR-029).

Pure text, no dependency. :func:`browser_prompt` is the template; the drafts of
:mod:`openloops.task_lint`, ``ol browser-prompt``, the advice a check gives and the
``openloops-needs-human`` skill all use it, so its order is decided here once: the **goal** as an end state, the **deepest URL**
(with the click path in case it fails), **who should be signed in**, the **steps with exact
values**, **how to confirm**, and the :data:`STOP_RULES` (passwords, codes, final consent).
"""

from __future__ import annotations

from collections.abc import Sequence

__all__ = ["STOP_RULES", "advice", "browser_prompt", "render_prompt", "template"]

#: Appended to a Browser prompt that lacks them (and part of every one made here).
STOP_RULES = (
    "Rules:\n"
    "- Stop and hand over to me when the site asks for a password, a 2FA code, a security key, "
    "a payment, a CAPTCHA, or to accept terms. Wait until I say continue.\n"
    "- Before a button that cannot be undone or that gives access (publish, delete, send, pay, "
    "authorize), read me what the page says and wait for my OK.\n"
    "- Never type, paste, read out, copy or download a token, a key or a password. When a page "
    "shows one, stop: I copy it myself.\n"
    "- Do only these steps. Do not create an account, buy anything, or change any other setting.\n"
    "- When you finish or get stuck, say which step you reached and what the page shows."
)


def browser_prompt(
    goal: str,
    start: str,
    steps: Sequence[str],
    *,
    if_lost: str = "",
    signed_in: str = "",
    done_when: str = "",
) -> str:
    """The prompt's text, without its fence. ``goal``: the end state, not the clicks.
    ``start``: the deepest ``https://`` page. ``steps``: one action each, with the exact
    values. ``if_lost``: the click path to ``start``. ``signed_in``: the account the page must
    show. ``done_when``: what the page shows once the goal is reached.

    >>> print(browser_prompt(
    ...     "the project example-app lists ada@example.org as a member",
    ...     "https://console.example.com/projects/example-app/members",
    ...     ['Click "Add member".', "Enter ada@example.org, role: Viewer.", 'Click "Save".'],
    ...     if_lost="Projects → example-app → Members",
    ...     signed_in="owner@example.org",
    ...     done_when="ada@example.org is in the list of members after a reload",
    ... ).split("Rules:")[0].rstrip())
    Help me with one task in my own browser.
    Goal: the project example-app lists ada@example.org as a member.
    Start at: https://console.example.com/projects/example-app/members
    (If that page fails: Projects → example-app → Members.)
    First check that I am signed in as owner@example.org. If not, stop and tell me.
    Do these steps in order, with exactly the values given:
    1. Click "Add member".
    2. Enter ada@example.org, role: Viewer.
    3. Click "Save".
    Done when: ada@example.org is in the list of members after a reload. Read me what the page shows.
    >>> browser_prompt("x", "console.example.com", ["Click Save"])
    Traceback (most recent call last):
    ...
    ValueError: start is the deepest https:// page of the task; got 'console.example.com'
    """
    if not str(start).startswith("https://"):
        raise ValueError(
            f"start is the deepest https:// page of the task; got {start!r}"
        )
    if not steps or not all(str(s).strip() for s in steps):
        raise ValueError("a prompt needs at least one step, and no empty one")
    if not goal.strip():
        raise ValueError("a prompt needs a goal: the end state")
    return render_prompt(
        goal, start, steps, if_lost=if_lost, signed_in=signed_in, done_when=done_when
    )


def render_prompt(
    goal: str,
    start: str,
    steps: Sequence[str],
    *,
    if_lost: str = "",
    signed_in: str = "",
    done_when: str = "",
) -> str:
    """:func:`browser_prompt` with nothing refused: for a draft made from a text as it stands
    (no steps found, an ``http://`` page), which a person reads before using it."""
    lines = [
        "Help me with one task in my own browser.",
        f"Goal: {goal.strip().rstrip('.')}.",
        f"Start at: {start}",
    ]
    if if_lost:
        lines.append(f"(If that page fails: {if_lost.strip().rstrip('.')}.)")
    if signed_in:
        lines.append(
            f"First check that I am signed in as {signed_in.strip()}. If not, stop and tell me."
        )
    lines.append("Do these steps in order, with exactly the values given:")
    lines += [f"{i}. {step.strip()}" for i, step in enumerate(steps, 1)]
    if done_when:
        lines.append(
            f"Done when: {done_when.strip().rstrip('.')}. Read me what the page shows."
        )
    return "\n".join([*lines, STOP_RULES])


def template() -> str:
    """The template with its blanks named, for a writer who cannot run ``ol``."""
    return render_prompt(
        "<the end state, not the clicks>",
        "<the deepest https:// page>",
        ["<one action, with its exact value; never a secret>", "<the next one>"],
        if_lost="<the click path to it>",
        signed_in="<the account the page must show>",
        done_when="<what the page shows after a reload>",
    )


def advice(place: str = "reply") -> str:
    """What to tell the writer of a text that owes a prompt: the one wording every surface
    prints. A note is pasted as it is, so there the body itself is the prompt."""
    if place == "note":
        return (
            "These are steps in a browser: write the body itself as a prompt for Claude in "
            "Chrome (`ol browser-prompt` gives the text), with its stop rules."
        )
    return (
        "Add a `**Browser prompt:**` block to paste into Claude in Chrome: "
        "`ol browser-prompt GOAL START STEP... --done-when TEXT` writes it. If none is due "
        "(one tap, only signing in, a page it may not open), add the line "
        "`**Browser prompt:** none: <reason>`."
    )
