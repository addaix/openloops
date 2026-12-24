# openloops.loop_events

What the owner taps on a reminder’s own page (Done, Snooze), applied without a model.

A reminder on a phone carries the address of its page on the phone board
(`#needs?loop=ID`). Its buttons write one board event each, like every tap on the board
(ADR-008: an immutable document in the store’s `outbox`):

```default
{"task_id": "loop:ab12cd", "action": "loop_done", ...}
{"task_id": "loop:ab12cd", "action": "loop_snooze", "until": "2026-12-24T08:00:00.000Z", ...}
{"task_id": "loop:ab12cd", "action": "undo", "undoes": "<event id>", ...}
```

The loops live on the machine that runs the board’s receiver job, so
[`openloops.receiver_tick`](openloops.receiver_tick.html.md#module-openloops.receiver_tick) applies them there itself, on its next tick (minutes),
through the loop record and [`openloops.remind`](openloops.remind.html.md#module-openloops.remind), and no session
is ever started for one ([`split()`](#openloops.loop_events.split)). An event only ever *selects* one of this
machine’s open loops and says one of two things about it: a title, an address or a command
in it is never read. An `undo` counts until its target was applied; the page offers it
no longer than that.

A tap may be applied hours after it was made (the machine slept). What it asked for still
holds: a snooze whose time has passed is a reminder that is due, delivered then and there,
unless it came back since. But the newest word wins: a loop somebody moved after the tap
stays where they put it, and of several taps applied together only the last one counts.

[`apply()`](#openloops.loop_events.apply) returns the receipts to write; the store itself is the caller’s.

### Module Attributes

| [`PREFIX`](#openloops.loop_events.PREFIX)    | What an event's `task_id` starts with when it is about a loop.                      |
|------------------------------------------------------------|-------------------------------------------------------------------------------------|
| [`MAX_AGE`](#openloops.loop_events.MAX_AGE)   | An event older than this at first sight is not applied (as for the board's others). |
| [`MAX_AHEAD`](#openloops.loop_events.MAX_AHEAD) | A snooze from the board goes no further than this (as for a task's).                |

### Functions

| [`apply`](#openloops.loop_events.apply)(events, receipts, \*, now[, store, ...])   | Apply each loop event not settled yet; `{event id: its receipt}`.   |
|---------------------------------------------------------------------------------------------------|---------------------------------------------------------------------|
| [`is_loop_event`](#openloops.loop_events.is_loop_event)(event)                             | Whether a store event is about a loop (its `undo` included).        |
| [`split`](#openloops.loop_events.split)(outbox)                                    | `(the events about loops, all the others)`.                         |

### openloops.loop_events.MAX_AGE *= datetime.timedelta(days=7)*

An event older than this at first sight is not applied (as for the board’s others).

### openloops.loop_events.MAX_AHEAD *= datetime.timedelta(days=30)*

A snooze from the board goes no further than this (as for a task’s).

### openloops.loop_events.PREFIX *= 'loop:'*

What an event’s `task_id` starts with when it is about a loop.

### openloops.loop_events.apply(events, receipts, `*`, now, store=None, deliver=None, settings=None)

Apply each loop event not settled yet; `{event id: its receipt}`. The newest tap on
a loop that can be applied is; older ones that waited with it are overridden.

`recorded` when it was applied, or the loop was already so; `cancelled` for an
event undone before it was applied, and its undo; `failed` for one that names no
loop, a bad time or an old event, or that something newer overrides, and, marked `transient`, for a failure
the next tick retries and for a loop this machine does not have (`elsewhere`). Applying one again (its receipt was never written) changes
nothing more. `store`, `deliver` and `settings` are [`openloops.remind`](openloops.remind.html.md#module-openloops.remind)’s.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.loop_events.is_loop_event(event)

Whether a store event is about a loop (its `undo` included).

```pycon
>>> is_loop_event({"task_id": "loop:ab12cd", "action": "undo"}), is_loop_event({"task_id": "a/b#1"})
(True, False)
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### openloops.loop_events.split(outbox)

`(the events about loops, all the others)`.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)], [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]
