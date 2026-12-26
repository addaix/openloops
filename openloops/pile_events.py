"""Phone-board writes to the pile: one outbox event, one signed pile plan (#268, ADR-023).

The Pile page beside the board (ADR-022, #463) can capture, edit, drop and delete pile items. Each tap is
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
receipt is ``recorded``), ``retry`` (not yet: receipt ``failed``, transient, planned again
next sweep) or ``refused`` (receipt ``failed``, not transient). A capture is not signed,
like every capture (ADR-022), but its key's source is ``board`` (:data:`BOARD_SOURCE`):
the outbox is not the owner's Mac. Its key also names the event that filed it, so a run
that lost its receipt finds its own item and is ``posted``, not ``already`` (#307). Every comment is signed, and
ends with the receiver's ``<!-- ptb:<event id> -->`` marker, so a retried
sweep never posts it twice, and a half-run plan is finished by the next one (only the
steps still to do). An edit keeps the words it replaces in that comment: the pile's
source is never lost.

>>> store_text("ping @ana about #12 <!-- x -->")
'ping @\\u200bana about \\u200b#12'
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any

from openloops.capture import EVENT_ID as _EVENT_ID  # one definition of an event id

__all__ = [
    "PILE_ACTIONS",
    "UNDOABLE",
    "NEW",
    "BOARD_SOURCE",
    "MAX_TEXT",
    "MAX_REASON",
    "is_pile_event",
    "store_text",
    "words_key",
    "event_plan",
]

#: What the Pile page can ask for (an event's ``action``).
PILE_ACTIONS = ("pile_capture", "pile_edit", "pile_drop", "pile_delete")
#: The actions an Undo can take back: both closed the item as not planned.
UNDOABLE = ("pile_drop", "pile_delete")
#: How far before an event's own time a capture it filed is looked for: its time is the
#: phone's clock, which may run ahead of GitHub's (#321).
SINCE_MARGIN = __import__("datetime").timedelta(days=1)
#: The ``task_id`` of a capture: it selects no item.
NEW = "pile:new"
#: The capture source of words that came through the board's store (not typed on the
#: Mac): anyone who can write the outbox could have written them.
BOARD_SOURCE = "board"
#: Longest capture or edit, in characters (a store document is at most 64 KiB).
MAX_TEXT = 8000
#: Longest drop reason, in characters: one line.
MAX_REASON = 280
_PTB = re.compile(r"^<!-- ptb:[A-Za-z0-9_.:@~+-]{1,160} -->$")
_KEY = re.compile(r"^[0-9a-f]{16}$")
_TASK = re.compile(r"^pile:([1-9][0-9]{0,8})$")
_WHEN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")
_COMMENT = re.compile(r"<!--.*?(-->|$)", re.S)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_ZWSP = "​"


def is_pile_event(event: Mapping[str, Any]) -> bool:
    """True for an event of the Pile page: a pile action, or an Undo on a ``pile:`` item.

    >>> is_pile_event({"action": "undo", "task_id": "pile:4"}), is_pile_event({"action": "done"})
    (True, False)
    """
    action = event.get("action")
    return action in PILE_ACTIONS or (
        action == "undo" and str(event.get("task_id") or "").startswith("pile:")
    )


def store_text(value: Any, *, one_line: bool = False) -> str:
    """Store text made safe to post, as the receiver's comment rule says: hidden comments
    (nested or unclosed ones too) and ``ptb:`` removed until none is left, control
    characters dropped, one zero-width space after ``@`` and before ``#`` so it pings and
    links no one. Idempotent: sanitised text comes back unchanged. ``one_line`` joins
    lines with spaces. Anything but a string is ``""``.

    >>> store_text("a\\r\\n b <!-- ptb:x --> c", one_line=True)
    'a b c'
    >>> store_text("<!<!---->-- ptptb:b:x hidden -->") == ""
    True
    >>> store_text(store_text("@a #1")) == store_text("@a #1")
    True
    """
    if not isinstance(value, str):
        return ""
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL.sub("", text).replace("\t", " ")
    while True:  # removing one comment or marker can glue another together
        cleaned = _COMMENT.sub("", text).replace("ptb:", "")
        if cleaned == text:
            break
        text = cleaned
    text = text.replace(_ZWSP + "#", "#").replace("@" + _ZWSP, "@")
    text = text.replace("@", "@" + _ZWSP).replace("#", _ZWSP + "#")
    if one_line:
        text = " ".join(text.split())
    return "\n".join(line.rstrip() for line in text.strip().splitlines()).strip()


def words_key(text: Any) -> str:
    """Sixteen hex characters naming the words an item shows, for an edit's ``base_key``:
    zero-width spaces and byte-order marks dropped, whitespace runs as one space. Only
    Python computes it (the page never hashes): ``pile.json`` carries each item's key
    (:func:`shown_key`), an edit's receipt the key of its new words, and the page sends
    one of them back with an edit.

    >>> words_key("a  b\\n c") == words_key("a\u200b b c")
    True
    """
    import hashlib

    words = re.sub(
        r"\s+", " ", str(text or "").replace(_ZWSP, "").replace("\ufeff", "")
    )
    return hashlib.sha256(words.strip().encode("utf-8")).hexdigest()[:16]


def shown_key(words: Any) -> str | None:
    """The key of *words* as the board shows them: scrubbed first, so the key published
    in ``pile.json`` says nothing about what scrubbing removed, and with no machine's
    own home aliased (every home path reads the same on every machine), so a board
    refreshed on one machine and a receiver on another agree. ``None`` when the words
    cannot be scrubbed (a credential: such an item is never on the board)."""
    from openloops.egress import scrub

    try:
        return words_key(scrub(str(words or ""), aliases={}))
    except Exception:  # egress refuses: no key, so no edit can name these words
        return None


def event_plan(
    event: Mapping[str, Any],
    *,
    pile_file: Mapping[str, Any],
    target: Mapping[str, Any] | None = None,
    target_receipt: Mapping[str, Any] | None = None,
    by: str | None = None,
    session: str | None = None,
    repo: str | None = None,
    login: str | None = None,
    run_gh: Callable[..., str] | None = None,
) -> dict[str, Any]:
    """The plan for one Pile-tab event. Changes nothing.

    *pile_file* is the board's ``pile.json``. For an Undo, *target* is the event it
    undoes and *target_receipt* that event's receipt, both read from the store by the
    receiver. *by* and *session* sign the comments (defaults as
    :func:`openloops.pile.agent_identity`). Returns ``{event, action, outcome, reason,
    repo, number, steps, result}``: run ``steps`` when ``outcome`` is ``plan``; ``result``
    is what the receipt records (for ``already``, the item that already holds a capture).

    A sweep that ran part of a plan is finished, not refused: an item that already
    carries this event's comment, written by the receiver's own ``login`` (default: the
    ``gh`` login), gets the remaining steps (labels, close, edit, reopen), each planned
    only if the item does not show it done yet. Nothing left to do is a ``plan`` with no
    steps, so the receipt still says what this board did (``closed``, ``reopened``) and
    an Undo of a closed item still works.
    """
    from openloops import pile

    if not isinstance(
        event, Mapping
    ):  # a store document that is not an object: never retried
        return _Ctx(event={}, row={"event": None, "action": None, "outcome": "refused",
                    "reason": "", "repo": None, "number": None, "steps": [],
                    "result": {}}).refuse("not an event")  # fmt: skip
    action = event.get("action")
    ctx = _Ctx(event=event, row={"event": event.get("id"), "action": action,
               "outcome": "refused", "reason": "", "repo": None, "number": None,
               "steps": [], "result": {}})  # fmt: skip
    if not is_pile_event(event):
        return ctx.refuse(f"not a pile action: {action!r}")
    if not _EVENT_ID.match(str(event.get("id") or "")):
        return ctx.refuse("bad event id")
    who = pile.agent_identity(by, session)
    if not who["by"]:
        return ctx.refuse("the receiver must name itself (--by)")
    ctx.who = who
    repo = pile.pile_repo(repo, run_gh=run_gh)
    ctx.repo = ctx.row["repo"] = repo
    ctx.login = login
    ctx.run_gh = run_gh
    if str(pile_file.get("repo") or "").lower() != repo.lower():
        return ctx.refuse("the board's pile.json is for another pile repo")
    try:
        pile._private_pile(repo, run_gh=run_gh)
    except ValueError as exc:
        return ctx.refuse(str(exc))
    task = str(event.get("task_id") or "")

    if action == "pile_capture":
        if task != NEW:
            return ctx.refuse(f"a capture's task_id is {NEW}")
        text, problem = _words(event.get("text"))
        if problem:
            return ctx.refuse(problem)
        from openloops.capture import (
            capture_events,
            capture_key,
            capture_step,
            events_in,
            marks_in,
            open_issues,
        )

        key = capture_key(text)
        live = open_issues(repo=repo, run_gh=run_gh)
        marks = marks_in(live)
        # this event filed it in a run that lost its receipt (#307), maybe edited, closed
        # or routed since, or another item says the same words now (#321). Closed ones
        # from a day before the event: the phone's clock may run ahead of GitHub's.
        filed = events_in(live)
        made = _second(event.get("createdAt"))
        if made is not None and event["id"] not in filed:
            since = (made - SINCE_MARGIN).strftime("%Y-%m-%dT%H:%M:%SZ")
            filed = capture_events(repo=repo, run_gh=run_gh, since=since)
        mine = filed.get(event["id"])
        if mine and mine.get("state") == "OPEN":
            return ctx.plan([], url=mine["url"], number=_number(mine["url"]))
        if mine:
            return ctx.already(
                f"filed as #{_number(mine['url'])}, closed since",
                url=mine["url"],
                number=_number(mine["url"]),
            )
        found = marks.get(key)
        if found:
            return ctx.already("these words are already on the pile", url=found["url"],
                               number=_number(found["url"]))  # fmt: skip
        step = capture_step(text, repo=repo, source=BOARD_SOURCE, key=key,
                            event=event["id"])  # fmt: skip
        return ctx.plan([step])

    if action == "undo" and task == NEW:
        return _take_back(ctx, target, target_receipt, run_gh=run_gh)

    hit = _TASK.match(task)
    if not hit:
        return ctx.refuse("a pile item's task_id is pile:<number>")
    number = int(hit.group(1))
    ctx.row["number"] = number
    ctx.row["result"] = {"number": number}

    if action == "undo":
        return _undo_plan(ctx, number, target, target_receipt, run_gh=run_gh)

    on_board = {
        x.get("number") for x in pile_file.get("items") or () if isinstance(x, Mapping)
    }
    if number not in on_board:
        return ctx.refuse(f"#{number} is not on the board's pile")
    item = pile.show(number, repo=repo, run_gh=run_gh)
    # An earlier sweep posted this event's comment: finish its plan, unless something
    # newer happened to the item since (a later board action, a reopen after its close).
    resumed = ctx.resume(item, reverted="closed" if action in UNDOABLE else None)
    if resumed not in ("", "resume"):
        return ctx.already(f"#{number}: {resumed}")
    resumed = resumed == "resume"
    if item.state != "open":
        if action in UNDOABLE and resumed and ctx.closed_by_receiver(item):
            return ctx.plan([], closed=True)  # this board closed it: nothing left to do
        return ctx.already(f"#{number} is {item.state}")
    if pile.PILE_LABEL not in item.labels and not resumed:
        return ctx.already(f"#{number} is no longer on the pile (routed)")

    if action == "pile_edit":
        text, problem = _words(event.get("text"))
        if problem:
            return ctx.refuse(problem)
        same = " ".join(store_text(item.said).split()) == " ".join(text.split())
        if same:
            return ctx.already(f"#{number} already says this")
        base = event.get("base_key")  # the words the edit was made from (#302)
        if base is not None and not (isinstance(base, str) and _KEY.match(base)):
            return ctx.refuse("bad base_key")
        # on a resume too (#321): the comment step changes no words, and the item already
        # saying the new words was answered above, so other words are a hand edit
        if base and base != shown_key(item.said or item.title):
            return ctx.refuse(
                f"#{number} was edited elsewhere since the board showed it: reload the "
                "board and edit it again"
            )
        before = store_text(item.said or item.title) or "(nothing)"
        quoted = "\n".join("> " + line for line in before.splitlines())
        note = (f"**Edited by the owner on the phone board ({ctx.when}).** The words "
                f"before:\n\n{quoted}")  # fmt: skip
        steps = [] if resumed else [ctx.comment(number, note)]
        # the key of the new words as the next plan will read them back (parse_item), so
        # the page can name them before pile.json catches up
        edit = _edit_step(item, text, repo=repo)
        landed = pile.parse_item(
            {"number": number, "title": edit["title"], "body": edit["body"]}
        )
        new = shown_key(landed.said or landed.title)
        return ctx.plan(steps + [edit], **({"key": new} if new else {}))

    close = {"op": "close", "repo": repo, "number": number, "reason": "not planned",
             "rest_reason": "not_planned"}  # fmt: skip
    if action == "pile_drop":
        reason, problem = _words(event.get("reason"), one_line=True, limit=MAX_REASON)
        if problem:
            return ctx.refuse(
                "a drop needs a reason" if problem == "no words" else problem
            )
        if resumed:
            remove = [x for x in (pile.PILE_LABEL, pile.NEEDS_OWNER, pile.WORKING)
                      if x in item.labels]  # fmt: skip
            labels = {"op": "labels", "repo": repo, "number": number,
                      "add": [pile.DROPPED], "remove": remove}  # fmt: skip
            return ctx.plan([labels, close], closed=True)
        planned = pile.plan(number, "drop", reason=reason, by=who["by"],
                            session=who["session"] or "none", repo=repo, run_gh=run_gh,
                            reading=f"Dropped by the owner on the phone board ({ctx.when}).")  # fmt: skip
        steps = [
            {**s, "body": s["body"].rstrip("\n") + f"\n{ctx.marker}\n"}
            if s["op"] == "comment" else s
            for s in planned["steps"]
        ]  # fmt: skip
        return ctx.plan(steps, closed=True)

    # pile_delete: closed as not planned, its labels kept, so an Undo puts it back as it was
    note = (f"**Deleted by the owner on the phone board ({ctx.when}).** Closed as not "
            "planned; Undo on the board reopens it.")  # fmt: skip
    return _close(ctx, number, note, resumed=resumed)


def _close(ctx: _Ctx, number: int, note: str, *, resumed: bool) -> dict[str, Any]:
    """A signed comment (unless an earlier sweep posted it), then a close as not planned."""
    close = {"op": "close", "repo": ctx.repo, "number": number, "reason": "not planned",
             "rest_reason": "not_planned"}  # fmt: skip
    steps = [] if resumed else [ctx.comment(number, note)]
    return ctx.plan(steps + [close], closed=True)


def _take_back(ctx: _Ctx, target: Any, receipt: Any, *, run_gh) -> dict[str, Any]:
    """Take back a board capture (#301): once filed, a delete of the item it filed.

    A capture and its Undo in the same sweep never reach here (the receiver cancels
    both). Later, only the capture's receipt, which the receiver alone writes, names
    the item, and only a capture this board filed (``posted``, not ``recorded``: those
    words were on the pile already) is taken back, and only while the item still holds
    the capture's words. An item edited, closed or routed since is left as it is.
    """
    from openloops import pile
    from openloops.capture import capture_key

    if not isinstance(target, Mapping) or target.get("id") != ctx.event.get("undoes"):
        return ctx.refuse("an Undo needs the event it undoes")
    if target.get("action") != "pile_capture" or target.get("task_id") != NEW:
        return ctx.refuse("the Undo and its target name different items")
    status = receipt.get("status") if isinstance(receipt, Mapping) else None
    result = receipt.get("result") if isinstance(receipt, Mapping) else None
    if status in (None, "processing", "queued") or (
        status == "failed" and isinstance(result, Mapping) and result.get("transient")
    ):  # the capture is still being filed: plan again in the next sweep (#307)
        return ctx.retry("the capture is still being filed")
    if status != "posted":
        return ctx.already("the capture filed nothing to take back")
    number = result.get("number") if isinstance(result, Mapping) else None
    if not isinstance(number, int) or isinstance(number, bool) or number < 1:
        return ctx.refuse("no receipt names the item this capture filed")
    ctx.row["number"] = number
    ctx.row["result"] = {"number": number}
    item = pile.show(number, repo=ctx.repo, run_gh=run_gh)
    resumed = ctx.resume(item, reverted="closed")
    if resumed not in ("", "resume"):
        return ctx.already(f"#{number}: {resumed}")
    resumed = resumed == "resume"
    if item.state != "open":
        return (
            ctx.plan([], closed=True)
            if resumed and ctx.closed_by_receiver(item)
            else ctx.already(f"#{number} is {item.state}")
        )
    if not resumed:
        words, problem = _words(target.get("text"))
        if (
            problem
            or item.source != BOARD_SOURCE
            or item.capture_event
            not in (None, target.get("id"))  # filed by another event
            or capture_key(words) != capture_key(item.said or item.title)
        ):
            return ctx.already(f"#{number} has changed since it was captured")
        if pile.PILE_LABEL not in item.labels:
            return ctx.already(f"#{number} is no longer on the pile (routed)")
    note = (f"**Taken back by the owner on the phone board ({ctx.when}).** The capture is "
            "closed as not planned.")  # fmt: skip
    return _close(ctx, number, note, resumed=resumed)


class _Ctx:
    """One event's planning context: the row being built and how to sign a comment."""

    def __init__(self, *, event: Mapping[str, Any], row: dict[str, Any]) -> None:
        self.event, self.row = event, row
        self.who: dict[str, Any] = {}
        self.repo = ""
        when = str(event.get("createdAt") or "")
        self.when = (
            when[:16].replace("T", " ") + " UTC"
            if _WHEN.match(when)
            else "a moment ago"
        )
        self.marker = f"<!-- ptb:{event.get('id')} -->"
        self.login: str | None = None
        self.run_gh: Callable[..., str] | None = None
        self.resumed_at = ""

    def refuse(self, reason: str) -> dict[str, Any]:
        return {**self.row, "outcome": "refused", "reason": reason, "steps": []}

    def retry(self, reason: str) -> dict[str, Any]:
        """Not yet: the receiver records a transient failure and plans again next sweep."""
        return {**self.row, "outcome": "retry", "reason": reason, "steps": []}

    def already(self, reason: str, **result: Any) -> dict[str, Any]:
        return {**self.row, "outcome": "already", "reason": reason, "steps": [],
                "result": {**self.row["result"], **result}}  # fmt: skip

    def plan(self, steps: list[dict[str, Any]], **result: Any) -> dict[str, Any]:
        return {**self.row, "outcome": "plan", "steps": steps,
                "result": {**self.row["result"], **result}}  # fmt: skip

    def comment(self, number: int, text: str) -> dict[str, Any]:
        from openloops.pile import signature

        sig = signature(self.who["by"], self.who["session"])
        return {"op": "comment", "repo": self.repo, "number": number,
                "body": f"{text}\n{sig}\n{self.marker}\n"}  # fmt: skip

    def resume(self, item: Any, *, reverted: str | None = None) -> str:
        """Whether an earlier sweep ran part of this event's plan on *item*: ``""`` (no:
        plan from the start), ``"resume"`` (finish it), or why it must not be finished.

        A partial run is a comment by the receiver's own login ending with this event's
        marker; anyone else's comment never counts. It is not finished when a later
        receiver comment carries another event's marker (a newer board action on the
        item), or when the item's state went the plan's way after that comment and was
        turned back since (``reverted``: ``"closed"`` for a plan that closes, an item
        open again after a close; ``"reopened"`` for an Undo, an item closed again).
        """
        if not self.login:
            from openloops.pile import _run

            self.login = _run(self.run_gh, ["api", "user", "-q", ".login"]).strip()
        mine = [
            (_last_line(c.get("body")), str(c.get("at") or ""))
            for c in item.comments
            if str(c.get("author") or "").lower() == self.login.lower()
            and _PTB.match(_last_line(c.get("body")))
        ]
        ours = [i for i, (line, _) in enumerate(mine) if line == self.marker]
        if not ours:
            return ""
        at = self.resumed_at = mine[ours[-1]][1]
        if any(line != self.marker for line, _ in mine[ours[-1] + 1 :]):
            return "a newer board action on it came after this one"
        turned_back = {"closed": "open", "reopened": "closed"}
        if (
            reverted
            and item.state == turned_back[reverted]
            and self._since(item, reverted, at)
        ):
            return f"{reverted} by this event, then turned back since"
        return "resume"

    def _since(
        self, item: Any, kind: str, at: str, *, same_second: bool = True
    ) -> bool:
        """Whether the item's timeline has a *kind* event (closed, reopened) after *at*.

        Times have whole seconds: an event in *at*'s second counts unless *same_second* is
        false (a resume's own comment and the close after it often share one second)."""
        from openloops.pile import _run

        out = _run(
            self.run_gh,
            ["api", f"repos/{self.repo}/issues/{item.number}/events", "--paginate",
             "--jq", f'.[] | select(.event == "{kind}") | .created_at'],
        )  # fmt: skip
        start = _second(at)
        if start is None:
            return True  # an unreadable time: assume the worst (turned back)
        stamps = [_second(when) for when in out.split()]
        return any(
            when is not None and (when >= start if same_second else when > start)
            for when in stamps
        )

    def closed_by_receiver(self, item: Any) -> bool:
        """Whether the item's close after this event's comment was the receiver's own (by
        its login, as not planned), not a hand close or a route since (#321)."""
        from openloops.pile import _run

        start = _second(self.resumed_at)
        out = _run(
            self.run_gh,
            ["api", f"repos/{self.repo}/issues/{item.number}/events", "--paginate",
             "--jq", '.[] | select(.event == "closed") | '
             '"\\(.created_at) \\(.actor.login) \\(.state_reason)"'],
        )  # fmt: skip
        closes = [line.split() for line in out.splitlines() if line.strip()]
        if not closes or start is None:
            return False
        # the last close is the one that left it closed: an earlier one of the board's
        # followed by a reopen and a hand close is not the board's (#321)
        when, login, reason = (closes[-1] + ["", "", ""])[:3]
        at = _second(when)
        return (
            at is not None
            and at >= start
            and login.lower() == (self.login or "").lower()
            and reason == "not_planned"
        )


def _second(stamp: Any) -> Any:
    """*stamp* (ISO 8601, ``Z`` or an offset, any fraction) as a UTC instant cut to the
    second, or ``None``: GitHub's times have whole seconds, a receipt's microseconds.

    >>> _second("2026-12-08T10:00:00.500000+00:00") == _second("2026-12-08T10:00:00Z")
    True
    """
    from datetime import datetime, timezone

    try:
        when = datetime.fromisoformat(str(stamp).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    when = when if when.tzinfo else when.replace(tzinfo=timezone.utc)
    return when.astimezone(timezone.utc).replace(microsecond=0)


def _undo_plan(ctx: _Ctx, number: int, target: Any, receipt: Any, *, run_gh) -> dict:
    """Reopen an item a drop or delete of this board closed. Only the receipt, which the
    receiver alone writes, can name what was closed; the store's events only point."""
    from openloops import pile

    if not isinstance(target, Mapping) or target.get("id") != ctx.event.get("undoes"):
        return ctx.refuse("an Undo needs the event it undoes")
    if target.get("action") not in UNDOABLE:
        return ctx.refuse(f"only {' and '.join(UNDOABLE)} can be undone here")
    if target.get("task_id") != ctx.event.get("task_id"):
        return ctx.refuse("the Undo and its target name different items")
    result = receipt.get("result") if isinstance(receipt, Mapping) else None
    if (
        not isinstance(result, Mapping)
        or receipt.get("status") != "posted"
        or result.get("number") != number
        or result.get("closed") is not True
    ):
        return ctx.refuse("no receipt says this board closed that item")
    item = pile.show(number, repo=ctx.repo, run_gh=run_gh)
    what = "drop" if target["action"] == "pile_drop" else "delete"
    resumed = ctx.resume(item, reverted="reopened")
    if resumed not in ("", "resume"):
        return ctx.already(f"#{number}: {resumed}")
    if pile.ROUTED in item.labels:  # a drop never routes: it was routed since (#314)
        return ctx.already(f"#{number} was routed since: left as it is")
    steps: list[dict[str, Any]] = []
    if item.state != "open":
        if not resumed:
            at = str(receipt.get("at") or "")
            # closed again since this board closed it (its receipt is written after its own close)
            if at and ctx._since(item, "closed", at, same_second=False):
                return ctx.already(f"#{number} was closed again since: left as it is")
            note = f"**Restored by the owner on the phone board ({ctx.when}):** the {what} is undone."
            steps.append(ctx.comment(number, note))
        steps.append({"op": "reopen", "repo": ctx.repo, "number": number})
    elif not resumed and not (what == "drop" and pile.DROPPED in item.labels):
        return ctx.already(
            f"#{number} is open already"
        )  # reopened by hand: only the labels are left
    if what == "drop":
        remove = [x for x in (pile.DROPPED,) if x in item.labels]
        if remove or pile.PILE_LABEL not in item.labels:
            steps.append({"op": "labels", "repo": ctx.repo, "number": number,
                          "add": [pile.PILE_LABEL], "remove": remove})  # fmt: skip
    if not steps:
        return ctx.plan([], reopened=True)  # this board reopened it: nothing left to do
    return ctx.plan(steps, reopened=True)


def _words(
    value: Any, *, one_line: bool = False, limit: int = MAX_TEXT
) -> tuple[str, str]:
    """``(text, "")`` for a capture's or an edit's words (or a drop's reason), or
    ``("", why not)``: empty, too long, or looking like it holds a credential."""
    from openloops.egress import find_credentials

    if isinstance(value, str) and find_credentials(value):
        names = sorted({name for name, _ in find_credentials(value)})
        return "", (f"looks like it holds a credential ({', '.join(names)}): not "
                    "posted; do it on the Mac")  # fmt: skip
    text = store_text(value, one_line=one_line)
    if not text:
        return "", "no words"
    if len(text) > limit:
        return "", f"over {limit} characters"
    if find_credentials(text):
        return "", "looks like it holds a credential: not posted; do it on the Mac"
    return text, ""


def _edit_step(item: Any, text: str, *, repo: str) -> dict[str, Any]:
    """The ``edit`` step: the new words as the body, a fresh capture key (the source kept),
    and the Shortcut's hint line when the hint lives only in the body."""
    from openloops.capture import capture_key, capture_marker, capture_title

    body = text
    if item.hint and item.hint not in item.labels:
        body += f"\n\n— pile: {item.hint}"
    marker = capture_marker(capture_key(text), source=item.source or "typed",
                            event=getattr(item, "capture_event", None))  # fmt: skip
    body += (
        "\n\n" + marker
    )  # the event that filed it is kept: a lost receipt still finds it
    return {"op": "edit", "repo": repo, "number": item.number,
            "title": capture_title(text), "body": body + "\n"}  # fmt: skip


def _last_line(body: Any) -> str:
    lines = str(body or "").rstrip().splitlines()
    return lines[-1].strip() if lines else ""


def _number(url: str) -> int | None:
    hit = re.search(r"/issues/(\d+)$", url or "")
    return int(hit.group(1)) if hit else None
