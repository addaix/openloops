"""Phone-board writes to the pile: one outbox event, one signed pile plan (#268, ADR-023).

The board's Pile tab (ADR-022) can capture, edit, drop and delete pile items. Each tap is
one immutable outbox event (ADR-008/009), and the receiver turns it into a plan with
:func:`event_plan`, then runs the plan's steps as the ``openloops-pile`` skill runs any
other (ADR-014: openloops plans, the caller writes). Nothing here writes to GitHub.

**The store is untrusted.** Anyone who can write the board's outbox can write an event,
so an event only *selects*, and every rule is checked here, not on the page:

- the item: ``task_id`` is ``pile:<N>`` with ``N`` on the board's own ``pile.json``
  (written by the refresh on the owner's machine), and the issue is re-read: open and
  still labelled ``pile``. A capture's ``task_id`` is :data:`NEW`;
- the pile: ``pile.json``'s repo must be the receiver's own pile, a private repo of its
  owner (:func:`openloops.pile._private_pile`);
- the words (a capture's or an edit's ``text``, a drop's ``reason``) are the only free
  text used: hidden comments and ``ptb:`` removed, mentions and references broken
  (:func:`store_text`), bounded, and refused when they look like they hold a credential;
- an Undo reopens only an item the receiver itself closed for a drop or delete: the
  target event's receipt (written only by the receiver) must name that item.

The outcome is ``plan`` (run the steps), ``already`` (the world already shows it: the
receipt is ``recorded``) or ``refused`` (receipt ``failed``, not transient). A capture is
the owner's own words, so like every capture it is not signed (ADR-022); every comment is
signed, and ends with the receiver's ``<!-- ptb:<event id> -->`` marker, so a retried
sweep never posts it twice. An edit keeps the words it replaces in that comment: the
pile's source is never lost.

>>> store_text("ping @ana about #12 <!-- x -->")
'ping @\\u200bana about \\u200b#12'
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any

__all__ = [
    "PILE_ACTIONS",
    "UNDOABLE",
    "NEW",
    "MAX_TEXT",
    "MAX_REASON",
    "is_pile_event",
    "store_text",
    "event_plan",
]

#: What the board's Pile tab can ask for (an event's ``action``).
PILE_ACTIONS = ("pile_capture", "pile_edit", "pile_drop", "pile_delete")
#: The actions an Undo can take back: both closed the item as not planned.
UNDOABLE = ("pile_drop", "pile_delete")
#: The ``task_id`` of a capture: it selects no item.
NEW = "pile:new"
#: Longest capture or edit, in characters (a store document is at most 64 KiB).
MAX_TEXT = 8000
#: Longest drop reason, in characters: one line.
MAX_REASON = 280
_TASK = re.compile(r"^pile:([1-9][0-9]{0,8})$")
_EVENT_ID = re.compile(r"^[A-Za-z0-9_.:@~+-]{1,160}$")
_WHEN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")
_COMMENT = re.compile(r"<!--.*?(-->|$)", re.S)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_ZWSP = "​"


def is_pile_event(event: Mapping[str, Any]) -> bool:
    """True for an event of the Pile tab: a pile action, or an Undo on a ``pile:`` item.

    >>> is_pile_event({"action": "undo", "task_id": "pile:4"}), is_pile_event({"action": "done"})
    (True, False)
    """
    action = event.get("action")
    return action in PILE_ACTIONS or (
        action == "undo" and str(event.get("task_id") or "").startswith("pile:")
    )


def store_text(value: Any, *, one_line: bool = False) -> str:
    """Store text made safe to post, as the receiver's comment rule says: hidden comments
    (and an unclosed one) and ``ptb:`` removed, control characters dropped, a zero-width
    space after ``@`` and before ``#`` so it pings and links no one. ``one_line`` joins
    lines with spaces. Anything but a string is ``""``.

    >>> store_text("a\\r\\n b <!-- ptb:x --> c", one_line=True)
    'a b c'
    """
    if not isinstance(value, str):
        return ""
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    text = _COMMENT.sub("", text).replace("ptb:", "")
    text = _CONTROL.sub("", text).replace("\t", " ")
    text = text.replace("@", "@" + _ZWSP).replace("#", _ZWSP + "#")
    if one_line:
        text = " ".join(text.split())
    return "\n".join(line.rstrip() for line in text.strip().splitlines()).strip()


def event_plan(
    event: Mapping[str, Any],
    *,
    pile_file: Mapping[str, Any],
    target: Mapping[str, Any] | None = None,
    target_receipt: Mapping[str, Any] | None = None,
    by: str | None = None,
    session: str | None = None,
    repo: str | None = None,
    run_gh: Callable[..., str] | None = None,
) -> dict[str, Any]:
    """The plan for one Pile-tab event. Changes nothing.

    *pile_file* is the board's ``pile.json``. For an Undo, *target* is the event it
    undoes and *target_receipt* that event's receipt, both read from the store by the
    receiver. *by* and *session* sign the comments (defaults as
    :func:`openloops.pile.agent_identity`). Returns ``{event, action, outcome, reason,
    repo, number, steps, result}``: run ``steps`` when ``outcome`` is ``plan``; ``result``
    is what the receipt records (for ``already``, the item that already holds a capture).
    """
    from openloops import pile

    action = event.get("action")
    row: dict[str, Any] = {"event": event.get("id"), "action": action, "outcome": "refused",
                           "reason": "", "repo": None, "number": None, "steps": [],
                           "result": {}}  # fmt: skip

    def refuse(reason: str) -> dict[str, Any]:
        return {**row, "outcome": "refused", "reason": reason, "steps": []}

    def already(reason: str, **result: Any) -> dict[str, Any]:
        return {**row, "outcome": "already", "reason": reason, "steps": [],
                "result": {**row["result"], **result}}  # fmt: skip

    if not is_pile_event(event):
        return refuse(f"not a pile action: {action!r}")
    if not _EVENT_ID.match(str(event.get("id") or "")):
        return refuse("bad event id")
    who = pile.agent_identity(by, session)
    if not who["by"]:
        return refuse("the receiver must name itself (--by)")
    repo = pile.pile_repo(repo, run_gh=run_gh)
    row["repo"] = repo
    if str(pile_file.get("repo") or "").lower() != repo.lower():
        return refuse("the board's pile.json is for another pile repo")
    try:
        pile._private_pile(repo, run_gh=run_gh)
    except ValueError as exc:
        return refuse(str(exc))
    task = str(event.get("task_id") or "")
    when = str(event.get("createdAt") or "")
    when = when[:16].replace("T", " ") + " UTC" if _WHEN.match(when) else "a moment ago"
    marker = f"<!-- ptb:{event['id']} -->"

    def comment(number: int, text: str) -> dict[str, Any]:
        sig = pile.signature(who["by"], who["session"])
        return {"op": "comment", "repo": repo, "number": number,
                "body": f"{text}\n{sig}\n{marker}\n"}  # fmt: skip

    if action == "pile_capture":
        if task != NEW:
            return refuse(f"a capture's task_id is {NEW}")
        text, problem = _words(event.get("text"))
        if problem:
            return refuse(problem)
        from openloops.capture import capture_key, capture_step, captured_keys

        key = capture_key(text)
        found = captured_keys(repo=repo, run_gh=run_gh).get(key)
        if found:
            return already("these words are already on the pile", url=found,
                           number=_number(found))  # fmt: skip
        return {**row, "outcome": "plan",
                "steps": [capture_step(text, repo=repo, source="typed", key=key)]}  # fmt: skip

    hit = _TASK.match(task)
    if not hit:
        return refuse("a pile item's task_id is pile:<number>")
    number = int(hit.group(1))
    row["number"] = number
    row["result"] = {"number": number}

    if action == "undo":
        return _undo_plan(event, row, number, target, target_receipt, comment=comment,
                          when=when, refuse=refuse, already=already, run_gh=run_gh)  # fmt: skip

    on_board = {
        x.get("number") for x in pile_file.get("items") or () if isinstance(x, Mapping)
    }
    if number not in on_board:
        return refuse(f"#{number} is not on the board's pile")
    item = pile.show(number, repo=repo, run_gh=run_gh)
    if item.state != "open":
        return already(f"#{number} is {item.state}")
    if pile.PILE_LABEL not in item.labels:
        return already(f"#{number} is no longer on the pile (routed)")

    if action == "pile_edit":
        text, problem = _words(event.get("text"))
        if problem:
            return refuse(problem)
        if " ".join(store_text(item.said).split()) == " ".join(text.split()):
            return already(f"#{number} already says this")
        before = store_text(item.said) or "(nothing)"
        quoted = "\n".join("> " + line for line in before.splitlines())
        note = (f"**Edited by the owner on the phone board ({when}).** The words "
                f"before:\n\n{quoted}")  # fmt: skip
        return {**row, "outcome": "plan",
                "steps": [comment(number, note), _edit_step(item, text, repo=repo)]}  # fmt: skip

    if action == "pile_drop":
        reason = store_text(event.get("reason"), one_line=True)
        if not reason:
            return refuse("a drop needs a reason")
        if len(reason) > MAX_REASON:
            return refuse(f"the reason is over {MAX_REASON} characters")
        planned = pile.plan(number, "drop", reason=reason, by=who["by"],
                            session=who["session"] or "none", repo=repo, run_gh=run_gh,
                            reading=f"Dropped by the owner on the phone board ({when}).")  # fmt: skip
        steps = [
            {**s, "body": s["body"].rstrip("\n") + f"\n{marker}\n"}
            if s["op"] == "comment" else s
            for s in planned["steps"]
        ]  # fmt: skip
        return {**row, "outcome": "plan", "steps": steps, "result": {**row["result"],
                "closed": True}}  # fmt: skip

    # pile_delete: closed as not planned, its labels kept, so an Undo puts it back as it was
    note = (f"**Deleted by the owner on the phone board ({when}).** Closed as not "
            "planned; Undo on the board reopens it.")  # fmt: skip
    close = {"op": "close", "repo": repo, "number": number, "reason": "not planned",
             "rest_reason": "not_planned"}  # fmt: skip
    return {**row, "outcome": "plan", "steps": [comment(number, note), close],
            "result": {**row["result"], "closed": True}}  # fmt: skip


def _undo_plan(event, row, number, target, receipt, *, comment, when, refuse, already,
               run_gh):  # fmt: skip
    """Reopen an item a drop or delete of this board closed. Only the receipt, which the
    receiver alone writes, can name what was closed; the store's events only point."""
    from openloops import pile

    if not isinstance(target, Mapping) or target.get("id") != event.get("undoes"):
        return refuse("an Undo needs the event it undoes")
    if target.get("action") not in UNDOABLE:
        return refuse(f"only {' and '.join(UNDOABLE)} can be undone here")
    if target.get("task_id") != event.get("task_id"):
        return refuse("the Undo and its target name different items")
    result = (receipt or {}).get("result") if isinstance(receipt, Mapping) else None
    if (
        not isinstance(result, Mapping)
        or (receipt or {}).get("status") != "posted"
        or result.get("number") != number
        or result.get("closed") is not True
    ):
        return refuse("no receipt says this board closed that item")
    item = pile.show(number, repo=row["repo"], run_gh=run_gh)
    if item.state == "open":
        return already(f"#{number} is open already")
    what = "drop" if target["action"] == "pile_drop" else "delete"
    note = (
        f"**Restored by the owner on the phone board ({when}):** the {what} is undone."
    )
    steps = [comment(number, note),
             {"op": "reopen", "repo": row["repo"], "number": number}]  # fmt: skip
    if what == "drop":
        steps.append({"op": "labels", "repo": row["repo"], "number": number,
                      "add": [pile.PILE_LABEL],
                      "remove": [x for x in (pile.DROPPED, pile.ROUTED) if x in item.labels]})  # fmt: skip
    return {**row, "outcome": "plan", "steps": steps,
            "result": {**row["result"], "reopened": True}}  # fmt: skip


def _words(value: Any) -> tuple[str, str]:
    """``(text, "")`` for a capture's or an edit's words, or ``("", why not)``."""
    from openloops.egress import find_credentials

    text = store_text(value)
    if not text:
        return "", "no words"
    if len(text) > MAX_TEXT:
        return "", f"over {MAX_TEXT} characters"
    names = sorted({name for name, _ in find_credentials(text)})
    if names:
        return "", (f"looks like it holds a credential ({', '.join(names)}): not filed; "
                    "capture it on the Mac")  # fmt: skip
    return text, ""


def _edit_step(item: Any, text: str, *, repo: str) -> dict[str, Any]:
    """The ``edit`` step: the new words as the body, a fresh capture key (the source kept),
    and the Shortcut's hint line when the hint lives only in the body."""
    from openloops.capture import _title, capture_key, capture_marker

    body = text
    if item.hint and item.hint not in item.labels:
        body += f"\n\n— pile: {item.hint}"
    body += "\n\n" + capture_marker(capture_key(text), source=item.source or "typed")
    return {"op": "edit", "repo": repo, "number": item.number, "title": _title(text),
            "body": body + "\n"}  # fmt: skip


def _number(url: str) -> int | None:
    hit = re.search(r"/issues/(\d+)$", url or "")
    return int(hit.group(1)) if hit else None
