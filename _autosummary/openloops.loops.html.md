# openloops.loops

Loops: the one record of a commitment, and the pure function that says what is due.

A **loop** is an open loop in David Allen’s sense: one of the owner’s commitments, held
somewhere other than their head. It is one record whatever place it sits on, so every
list a method keeps (GTD’s In, Next, Waiting For, Someday, the tickler) is a view over
loops rather than a separate store.

Two vocabularies, kept apart on purpose (ADR-013):

- `state` is the **lifecycle**, in A2A’s seven names, the same ones equerry’s desk
  `Item` uses, so a loop is a desk item without translation. A reminder that is
  scheduled is `submitted` with a `remind_at`; once it fires it is
  `input-required`; done is `completed`; dismissed is `rejected`; withdrawn is
  `canceled`.
- `list` is the **place** the organising method put it in. The record does not know
  the method (ADR-017): the vocabulary and the rules for moving between places belong
  to [`openloops.method`](openloops.method.html.md#module-openloops.method), whose default is Getting Things Done
  ([`openloops.gtd.GTD`](openloops.gtd.html.md#openloops.gtd.GTD): `in`, `next`, `waiting`, `someday`,
  `reference`; “scheduled”, the tickler, is a loop on `next` with a future
  `remind_at`).

Three times, never conflated: `remind_at` (when it comes back to you: the tickler,
GTD’s defer date), `due` (a deadline, a promise to someone) and `created`. All are
stored as UTC ISO strings.

Nothing here reads a clock, a file or the network: [`evaluate()`](#openloops.loops.evaluate) takes `now` and
returns the actions a runner should take ([`openloops.remind`](openloops.remind.html.md#module-openloops.remind) is that runner).

```pycon
>>> now = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)
>>> loop = new_loop("Send the signed draft", remind_at=now + timedelta(hours=3), now=now, id="loop-a")
>>> loop.state, loop.list
('submitted', 'next')
>>> [a["action"] for a in evaluate([loop], now)]
['arm']
```

### Module Attributes

| [`STATES`](#openloops.loops.STATES)            | The lifecycle, in A2A's names (the same as equerry's desk Item).                                        |
|--------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------|
| [`TERMINAL`](#openloops.loops.TERMINAL)          | only [`reopen()`](#openloops.loops.reopen) leaves these.                            |
| [`MAX_HORIZON`](#openloops.loops.MAX_HORIZON)       | How far ahead a reminder is handed to the delivery channel's own scheduler.                             |
| [`MIN_SCHEDULE_LEAD`](#openloops.loops.MIN_SCHEDULE_LEAD) | Below this lead a scheduled delivery is refused by ntfy (10 s), so it is sent now.                      |
| [`OWNER_EVENTS`](#openloops.loops.OWNER_EVENTS)      | a re-arm count starts again after one of them, and a fired loop they touched is no longer "unanswered". |

### Functions

| [`new_loop`](#openloops.loops.new_loop)(title, \*[, remind_at, due, reveal, ...])   | A new loop, logged as created.                                                                                                                                                      |
|-------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`evaluate`](#openloops.loops.evaluate)(loops, now, \*[, horizon, rearm])           | What a runner should do now, as data.                                                                                                                                               |
| [`complete`](#openloops.loops.complete)(loop, now, \*[, by, note, detail])          | Done.                                                                                                                                                                               |
| [`reopen`](#openloops.loops.reopen)(loop, now, \*[, by, note])                    | A closed loop, open again, on the list it was on.                                                                                                                                   |
| [`snooze`](#openloops.loops.snooze)(loop, until, now, \*[, by, late, detail])     | Bring it back at `until`: scheduled again, one more snooze counted.                                                                                                                 |
| [`cancel`](#openloops.loops.cancel)(loop, now, \*[, by, note])                    | Withdrawn: it will not fire.                                                                                                                                                        |
| [`mark`](#openloops.loops.mark)(loop, now, event, \*[, by, detail])             | A copy with `changes` applied and one log entry appended (`detail` adds keys to it).                                                                                                |
| [`to_utc`](#openloops.loops.to_utc)(when)                                         | A timezone-aware UTC datetime; a naive one is read as the machine's local time.                                                                                                     |
| [`iso`](#openloops.loops.iso)(when)                                            | UTC ISO with a `Z`, to the second.                                                                                                                                                  |
| [`repeat_gap_days`](#openloops.loops.repeat_gap_days)(repeat, \*, since_start)             | Days until a repeating reminder comes back: `every_days` for its first `after_days`, then `then_every_days` (it keeps asking, less often).                                          |
| [`fired_at`](#openloops.loops.fired_at)(loop)                                       | When the loop last came back (pushed) since someone last filed it; `None` if not.                                                                                                   |
| [`rearms`](#openloops.loops.rearms)(loop)                                         | How many times the tick brought it back since someone last filed it.                                                                                                                |
| [`rearm_left`](#openloops.loops.rearm_left)(loop, now[, policy])                      | The first morning a fired, open loop could come back under `policy` (never before `now`); `None` when it will not (cap spent, too old, a proposal, a repeating loop, or not fired). |

### Classes

| [`Loop`](#openloops.loops.Loop)(id, title, created[, state, list, ...])   | One commitment.                                                |
|-------------------------------------------------------------------------------------------------|----------------------------------------------------------------|
| [`Rearm`](#openloops.loops.Rearm)([cap, daily_budget, morning, zone, ...]) | How a reminder that fired and is still open comes back (#389). |

### *class* openloops.loops.Loop(id, title, created, state='submitted', list=<factory>, remind_at=None, due=None, reveal=False, source=None, proposed_by=None, project=None, area=None, contexts=(), energy=None, minutes=None, waiting=None, available_when=None, done_when=None, snoozes=0, carried=0, armed=None, repeat=None, links=(), log=tuple(), extra=dict())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One commitment. Most fields are optional; GTD-complete, so the default method has
every field it needs, and a method that needs fewer ignores the rest.

`source` is where it came from (`{kind, ref, quote, said_by}`): every loop an
agent makes is traceable. `proposed_by` is set when an agent proposed it and the
person has not accepted it; a proposal never pushes. `reveal` says whether a push
may carry the title (pushes cross a public relay by default). `armed` records the
delivery the channel holds (`{sequence_id, at}`), so it can be replaced or
cancelled. `log` is append-only.

`repeat` makes a reminder come back until it is closed (“remind me until I do it
or say drop”): `{at, every_days, after_days, then_every_days, started, asked}`,
each push counted in `asked` (see [`repeat_gap_days()`](#openloops.loops.repeat_gap_days)). `done_when` closes it
on a fact: `{issue: "owner/repo#N"}` is done when that issue is closed. `links` are
the addresses of what it is about, `{url, label?}` each ([`openloops.links`](openloops.links.html.md#module-openloops.links)).

#### extra *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [Any](https://docs.python.org/3/library/typing.html#typing.Any)]*

kept and written back.

* **Type:**
  Keys a newer writer added that this version does not know

#### *classmethod* from_dict(data)

Read a stored loop; keys this version does not know are kept in `extra`.
`ValueError` when it is not one, or a value that decides when it comes back is
of another kind: whoever reads many loops can then leave this one out.

* **Return type:**
  [`Loop`](#openloops.loops.Loop)

#### *property* open *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

Whether the loop is still open (its state is not a terminal one).

#### to_dict()

The loop as a JSON-ready dict; keys a newer writer added are kept.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.loops.MAX_HORIZON *= datetime.timedelta(days=2, seconds=82800)*

How far ahead a reminder is handed to the delivery channel’s own scheduler. ntfy
holds a scheduled message for at most three days; an hour’s margin absorbs a clock
that runs ahead of the server’s.

### openloops.loops.MIN_SCHEDULE_LEAD *= datetime.timedelta(seconds=15)*

Below this lead a scheduled delivery is refused by ntfy (10 s), so it is sent now.

### openloops.loops.OWNER_EVENTS *= frozenset({'created', 'organised', 'reopened', 'snoozed', 'until-done'})*

a re-arm count starts
again after one of them, and a fired loop they touched is no longer “unanswered”.

* **Type:**
  Log events that are someone filing the loop (not the tick)

### *class* openloops.loops.Rearm(cap=2, daily_budget=3, morning='09:00', zone=None, fresh_for=datetime.timedelta(days=2), min_gap=datetime.timedelta(seconds=21600))

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

How a reminder that fired and is still open comes back (#389).

It comes back at the next `morning` (local time in `zone`; `None` is this
machine’s zone) at least `min_gap` after it fired, at most `cap` times after the
first push (`0` turns re-arming off). At most `daily_budget` re-armed pushes land
on one morning across all loops: one that finds its morning full takes the next
morning with room, as long as that is within `fresh_for` of its last push. A loop
whose last push is older than `fresh_for`, whose `cap` is spent, or that finds
no morning with room in time is not pushed again: it waits in the weekly review.
Loops that `repeat` have their own cadence and proposals never push, so neither is
re-armed.

#### day_of(when)

The local date of `when`, for counting the budget.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### morning_after(when)

The first `morning` at least `min_gap` after `when`, in UTC.

```pycon
>>> r = Rearm(zone=timezone.utc)
>>> r.morning_after(datetime(2026, 12, 1, 15, tzinfo=timezone.utc)).isoformat()
'2026-12-02T09:00:00+00:00'
>>> r.morning_after(datetime(2026, 12, 1, 0, 30, tzinfo=timezone.utc)).isoformat()
'2026-12-01T09:00:00+00:00'
```

* **Return type:**
  [`datetime`](https://docs.python.org/3/library/datetime.html#datetime.datetime)

### openloops.loops.STATES *= ('submitted', 'working', 'input-required', 'completed', 'failed', 'canceled', 'rejected')*

The lifecycle, in A2A’s names (the same as equerry’s desk Item).

### openloops.loops.TERMINAL *= frozenset({'canceled', 'completed', 'failed', 'rejected'})*

only [`reopen()`](#openloops.loops.reopen) leaves these.

* **Type:**
  Closed

### openloops.loops.cancel(loop, now, `*`, by='owner', note=None)

Withdrawn: it will not fire. A reason belongs in `note`.

* **Return type:**
  [`Loop`](#openloops.loops.Loop)

### openloops.loops.complete(loop, now, `*`, by='owner', note=None, detail=None)

Done. Refused on a loop already closed, so a second `done` is visible, not silent.

* **Return type:**
  [`Loop`](#openloops.loops.Loop)

### openloops.loops.evaluate(loops, now, `*`, horizon=datetime.timedelta(days=2, seconds=82800), rearm=Rearm(cap=2, daily_budget=3, morning='09:00', zone=None, fresh_for=datetime.timedelta(days=2), min_gap=datetime.timedelta(seconds=21600)))

What a runner should do now, as data. Pure: same loops and `now`, same actions.

For each open, accepted loop with a `remind_at`:

- `arm`: due within `horizon` and not yet handed to the channel at that time.
  The channel delivers it at `remind_at` even if this machine is asleep then.
- `deliver`: due and never armed (created late, or arming failed, or the machine
  slept past the horizon). Sent now, saying how late.
- `woke`: due and armed, so the channel has delivered it; the loop now needs its
  owner (`input-required`).
- `disarm`: closed while the channel may hold a copy (scheduled, or pushed and not
  taken back), or moved outside the horizon, or left without a time, while the
  channel may hold the copy for its old time: cancel the channel’s copy.
- `rearm`: fired and still open, so it comes back at `at` (the next morning),
  under the `rearm` policy ([`Rearm`](#openloops.loops.Rearm): a cap per loop, a budget per morning;
  `None` turns it off). A loop the policy will not bring back waits in the review.

Proposals (`proposed_by` set) never produce a delivery.

```pycon
>>> now = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)
>>> far = new_loop("x", remind_at=now + timedelta(days=5), now=now, id="far")
>>> late = new_loop("y", remind_at=now - timedelta(minutes=5), now=now, id="late")
>>> [(a["action"], a["id"]) for a in evaluate([far, late], now)]
[('deliver', 'late')]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.loops.fired_at(loop)

When the loop last came back (pushed) since someone last filed it; `None` if not.

```pycon
>>> now = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)
>>> loop = mark(new_loop("x", now=now, id="l"), now, "woke", state="input-required")
>>> fired_at(loop).isoformat()
'2026-12-01T09:00:00+00:00'
```

* **Return type:**
  [`datetime`](https://docs.python.org/3/library/datetime.html#datetime.datetime) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.loops.iso(when)

UTC ISO with a `Z`, to the second.

```pycon
>>> iso(datetime(2026, 11, 19, 12, 0, 30, 999, tzinfo=timezone.utc))
'2026-11-19T12:00:30Z'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.loops.mark(loop, now, event, `*`, by='tick', detail=None, \*\*changes)

A copy with `changes` applied and one log entry appended (`detail` adds keys to it).

* **Return type:**
  [`Loop`](#openloops.loops.Loop)

### openloops.loops.new_loop(title, `*`, remind_at=None, due=None, reveal=False, source=None, by='owner', now=None, id=None, method=None, \*\*extra)

A new loop, logged as created. `extra` takes any other [`Loop`](#openloops.loops.Loop) field.

`method` (default [`openloops.method.default_method()`](openloops.method.html.md#openloops.method.default_method), GTD) says where it
goes: by default its `default_place`, where an item the owner asked for directly
lands (GTD: `next`). `list` in `extra` overrides that and must be one of the
method’s places; to move a loop *with* the method’s rules, use
[`openloops.method.organise()`](openloops.method.html.md#openloops.method.organise).

```pycon
>>> new_loop("x", now=datetime(2026, 11, 28, tzinfo=timezone.utc), list="nowhere")
Traceback (most recent call last):
...
ValueError: gtd has no list 'nowhere'; its lists are in, next, waiting, someday, reference
```

* **Return type:**
  [`Loop`](#openloops.loops.Loop)

### openloops.loops.rearm_left(loop, now, policy=Rearm(cap=2, daily_budget=3, morning='09:00', zone=None, fresh_for=datetime.timedelta(days=2), min_gap=datetime.timedelta(seconds=21600)))

The first morning a fired, open loop could come back under `policy` (never
before `now`); `None` when it will not (cap spent, too old, a proposal, a
repeating loop, or not fired). The daily budget is not applied here
([`evaluate()`](#openloops.loops.evaluate) applies it across loops).

* **Return type:**
  [`datetime`](https://docs.python.org/3/library/datetime.html#datetime.datetime) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.loops.rearms(loop)

How many times the tick brought it back since someone last filed it.

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### openloops.loops.reopen(loop, now, `*`, by='owner', note=None)

A closed loop, open again, on the list it was on. Refused on a loop that is open.

A reminder still ahead comes back as it was. A time that has passed (or is too close
to schedule) is dropped, so that reopening never sets off a push there and then: the
loop is listed, and [`snooze()`](#openloops.loops.snooze) gives it a new time. What was dropped, and what
closed it, stay in the log. `armed` is left alone: a closed loop that still has it
is one whose cancel failed, and [`evaluate()`](#openloops.loops.evaluate) needs it to cancel that copy.

```pycon
>>> now = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)
>>> done = complete(new_loop("x", now=now, id="l"), now)
>>> back = reopen(done, now)
>>> back.state, back.log[-1]["event"], back.log[-1]["was"]
('submitted', 'reopened', 'completed')
```

* **Return type:**
  [`Loop`](#openloops.loops.Loop)

### openloops.loops.repeat_gap_days(repeat, `*`, since_start)

Days until a repeating reminder comes back: `every_days` for its first
`after_days`, then `then_every_days` (it keeps asking, less often).

```pycon
>>> r = {"every_days": 1, "after_days": 7, "then_every_days": 3}
>>> repeat_gap_days(r, since_start=timedelta(days=2)), repeat_gap_days(r, since_start=timedelta(days=8))
(1, 3)
```

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### openloops.loops.snooze(loop, until, now, `*`, by='owner', late=False, detail=None)

Bring it back at `until`: scheduled again, one more snooze counted. `late`
allows a time that has passed (asked for in time, applied after it): the loop is then
due, and [`evaluate()`](#openloops.loops.evaluate) delivers it late. `detail` adds keys to the log entry.

* **Return type:**
  [`Loop`](#openloops.loops.Loop)

### openloops.loops.to_utc(when)

A timezone-aware UTC datetime; a naive one is read as the machine’s local time.

```pycon
>>> to_utc("2026-11-19T12:00:00Z").isoformat()
'2026-11-19T12:00:00+00:00'
```

* **Return type:**
  [`datetime`](https://docs.python.org/3/library/datetime.html#datetime.datetime)
