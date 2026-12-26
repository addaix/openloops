# openloops.pile_events

Phone-board writes to the pile: one outbox event, one signed pile plan (#268, ADR-023).

The Pile page beside the board (ADR-022, #463) can capture, edit, drop and delete pile items. Each tap is
one immutable outbox event (ADR-008/009), and the receiver turns it into a plan with
[`event_plan()`](#openloops.pile_events.event_plan), then runs the plan’s steps as the `openloops-pile` skill runs any
other (ADR-014: openloops plans, the caller writes). Nothing here writes to GitHub.

**The store is untrusted.** Anyone who can write the board’s outbox can write an event,
so an event only *selects*, and every rule is checked here, not on the page:

- the item: `task_id` is `pile:<N>` with `N` on the board’s own `pile.json`
  (written by the refresh on the owner’s machine), and the issue is re-read: open and
  still labelled `pile`. A capture’s `task_id` is [`NEW`](#openloops.pile_events.NEW);
- the pile: `pile.json`’s repo must be the receiver’s own pile, a private repo of its
  owner (`openloops.pile._private_pile()`);
- the words (a capture’s or an edit’s `text`, a drop’s `reason`) are the only free
  text used: hidden comments and `ptb:` removed, mentions and references broken
  ([`store_text()`](#openloops.pile_events.store_text)), bounded, and refused when they look like they hold a credential;
- an Undo reopens only an item the receiver itself closed for a drop or delete: the
  target event’s receipt (written only by the receiver) must name that item.

The outcome is `plan` (run the steps), `already` (the world already shows it: the
receipt is `recorded`), `retry` (not yet: receipt `failed`, transient, planned again
next sweep) or `refused` (receipt `failed`, not transient). A capture is not signed,
like every capture (ADR-022), but its key’s source is `board` ([`BOARD_SOURCE`](#openloops.pile_events.BOARD_SOURCE)):
the outbox is not the owner’s Mac. Its key also names the event that filed it, so a run
that lost its receipt finds its own item and is `posted`, not `already` (#307). Every comment is signed, and
ends with the receiver’s `<!-- ptb:<event id> -->` marker, so a retried
sweep never posts it twice, and a half-run plan is finished by the next one (only the
steps still to do). An edit keeps the words it replaces in that comment: the pile’s
source is never lost.

```pycon
>>> store_text("ping @ana about #12 <!-- x -->")
'ping @\u200bana about \u200b#12'
```

### Module Attributes

| [`PILE_ACTIONS`](#openloops.pile_events.PILE_ACTIONS)   | What the Pile page can ask for (an event's `action`).                                                                                            |
|-----------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------|
| [`UNDOABLE`](#openloops.pile_events.UNDOABLE)       | both closed the item as not planned.                                                                                                             |
| [`NEW`](#openloops.pile_events.NEW)            | it selects no item.                                                                                                                              |
| [`BOARD_SOURCE`](#openloops.pile_events.BOARD_SOURCE)   | The capture source of words that came through the board's store (not typed on the Mac): anyone who can write the outbox could have written them. |
| [`MAX_TEXT`](#openloops.pile_events.MAX_TEXT)       | Longest capture or edit, in characters (a store document is at most 64 KiB).                                                                     |
| [`MAX_REASON`](#openloops.pile_events.MAX_REASON)     | one line.                                                                                                                                        |

### Functions

| [`is_pile_event`](#openloops.pile_events.is_pile_event)(event)                            | True for an event of the Pile page: a pile action, or an Undo on a `pile:` item.                                                                                                                                                                                |
|--------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`store_text`](#openloops.pile_events.store_text)(value, \*[, one_line])               | Store text made safe to post, as the receiver's comment rule says: hidden comments (nested or unclosed ones too) and `ptb:` removed until none is left, control characters dropped, one zero-width space after `@` and before `#` so it pings and links no one. |
| [`words_key`](#openloops.pile_events.words_key)(text)                                 | Sixteen hex characters naming the words an item shows, for an edit's `base_key`: zero-width spaces and byte-order marks dropped, whitespace runs as one space.                                                                                                  |
| [`event_plan`](#openloops.pile_events.event_plan)(event, \*, pile_file[, target, ...]) | The plan for one Pile-tab event.                                                                                                                                                                                                                                |

### openloops.pile_events.BOARD_SOURCE *= 'board'*

The capture source of words that came through the board’s store (not typed on the
Mac): anyone who can write the outbox could have written them.

### openloops.pile_events.MAX_REASON *= 280*

one line.

* **Type:**
  Longest drop reason, in characters

### openloops.pile_events.MAX_TEXT *= 8000*

Longest capture or edit, in characters (a store document is at most 64 KiB).

### openloops.pile_events.NEW *= 'pile:new'*

it selects no item.

* **Type:**
  The `task_id` of a capture

### openloops.pile_events.PILE_ACTIONS *= ('pile_capture', 'pile_edit', 'pile_drop', 'pile_delete')*

What the Pile page can ask for (an event’s `action`).

### openloops.pile_events.UNDOABLE *= ('pile_drop', 'pile_delete')*

both closed the item as not planned.

* **Type:**
  The actions an Undo can take back

### openloops.pile_events.event_plan(event, `*`, pile_file, target=None, target_receipt=None, by=None, session=None, repo=None, login=None, run_gh=None)

The plan for one Pile-tab event. Changes nothing.

*pile_file* is the board’s `pile.json`. For an Undo, *target* is the event it
undoes and *target_receipt* that event’s receipt, both read from the store by the
receiver. *by* and *session* sign the comments (defaults as
[`openloops.pile.agent_identity()`](openloops.pile.html.md#openloops.pile.agent_identity)). Returns `{event, action, outcome, reason,
repo, number, steps, result}`: run `steps` when `outcome` is `plan`; `result`
is what the receipt records (for `already`, the item that already holds a capture).

A sweep that ran part of a plan is finished, not refused: an item that already
carries this event’s comment, written by the receiver’s own `login` (default: the
`gh` login), gets the remaining steps (labels, close, edit, reopen), each planned
only if the item does not show it done yet. Nothing left to do is a `plan` with no
steps, so the receipt still says what this board did (`closed`, `reopened`) and
an Undo of a closed item still works.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.pile_events.is_pile_event(event)

True for an event of the Pile page: a pile action, or an Undo on a `pile:` item.

```pycon
>>> is_pile_event({"action": "undo", "task_id": "pile:4"}), is_pile_event({"action": "done"})
(True, False)
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### openloops.pile_events.store_text(value, `*`, one_line=False)

Store text made safe to post, as the receiver’s comment rule says: hidden comments
(nested or unclosed ones too) and `ptb:` removed until none is left, control
characters dropped, one zero-width space after `@` and before `#` so it pings and
links no one. Idempotent: sanitised text comes back unchanged. `one_line` joins
lines with spaces. Anything but a string is `""`.

```pycon
>>> store_text("a\r\n b <!-- ptb:x --> c", one_line=True)
'a b c'
>>> store_text("<!<!---->-- ptptb:b:x hidden -->") == ""
True
>>> store_text(store_text("@a #1")) == store_text("@a #1")
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.pile_events.words_key(text)

Sixteen hex characters naming the words an item shows, for an edit’s `base_key`:
zero-width spaces and byte-order marks dropped, whitespace runs as one space. Only
Python computes it (the page never hashes): `pile.json` carries each item’s key
(`shown_key()`), an edit’s receipt the key of its new words, and the page sends
one of them back with an edit.

```pycon
>>> words_key("a  b\n c") == words_key("a​ b c")
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
