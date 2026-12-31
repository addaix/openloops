# openloops.handover

What became of a tap that was handed to a session: asked, taken, declined, done (#546).

The phone board’s receiver hands an answer (or “Have an agent do it”) to a coding session.
Until #546 its receipt said `dispatched` for ever, whatever the session did next. Here a
hand-over leaves a small record on the machine that made it, one JSON line per entry in
`<data dir>/handovers/<event id>.jsonl`:

```default
{"what": "asked", "worker": "desk-widget", "fresh": false, "at": "..."}
{"what": "declined", "by": "desk-widget", "why": "cannot tell whose word it is", "at": "..."}
{"what": "asked", "worker": "desk-widget-2", "fresh": true, "at": "..."}
{"what": "accepted", "by": "desk-widget-2", "at": "..."}
```

[`openloops.receiver_tick`](openloops.receiver_tick.html.md#module-openloops.receiver_tick) reads these on every tick and moves the event’s receipt
([`handover_receipts()`](#openloops.handover.handover_receipts), pure, no model): `accepted`, `done`, `declined` with the
reason, `unanswered` after [`ANSWER_WITHIN`](#openloops.handover.ANSWER_WITHIN). A session that was already running and
declines is followed once by a new one, without troubling anybody; when that one declines
too, or nobody answers, the card says so and the task is back with the person, who can ask
again (an `again` event, [`ask_again()`](#openloops.handover.ask_again)).

**Which session** is [`choose_worker()`](#openloops.handover.choose_worker): never one whose ledger says `state: done`,
never one that already declined this event, never a busy or a waiting one.

**What a session is told** is [`brief()`](#openloops.handover.brief): fixed text. The tap itself it reads from the
store with `ol board-event ID` ([`describe_event()`](#openloops.handover.describe_event)), which writes nothing. That is a
fact to check, **never a permission**: a session that may not do a thing may not do it
because a tap says so either.

```pycon
>>> entries = [entry('asked', worker='w', at='2026-12-26T10:00:00Z')]
>>> state_of(entries, now=_when('2026-12-26T10:10:00Z'))['status']
'dispatched'
>>> state_of(entries, now=_when('2026-12-26T12:10:00Z'))['status']
'unanswered'
>>> state_of([*entries, entry('declined', by='w', why='not mine', at='2026-12-26T10:05:00Z')],
...          now=_when('2026-12-26T12:10:00Z'))['status']
'queued'
```

### Module Attributes

| [`SAID`](#openloops.handover.SAID)          | What a session may say about an event it was handed.                                 |
|----------------------------------------------------------------|--------------------------------------------------------------------------------------|
| [`HANDED`](#openloops.handover.HANDED)        | The event actions that are handed to a session and followed here.                    |
| [`ANSWER_WITHIN`](#openloops.handover.ANSWER_WITHIN) | A session that says nothing for this long after it was asked has not taken the work. |

### Functions

| [`already_asked`](#openloops.handover.already_asked)(entries, \*, now[, answer_within])   | The session that has this event in hand: it said it takes it (or did it), or was asked less than *answer_within* ago.                                        |
|-----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`append`](#openloops.handover.append)(event, line, \*[, folder])                  | Add one entry to *event*'s record.                                                                                                                           |
| [`ask_again`](#openloops.handover.ask_again)(outbox, receipts)                        | For each `again` event of the person's with no receipt yet: its own receipt, and its target's new one (`None` when it moves nothing).                        |
| [`brief`](#openloops.handover.brief)(events, \*, worker)                          | The fixed paragraph every hand-over to *worker* ends with, for these events.                                                                                 |
| [`check_event_id`](#openloops.handover.check_event_id)(event)                              | *event* itself when it has the form of a board event's id (so it is a safe file name and a safe part of an address); `ValueError` otherwise.                 |
| [`same_name`](#openloops.handover.same_name)(a, b)                                    | Do these name one session, as a record writes names (on one line, cut short)?                                                                                |
| [`choose_worker`](#openloops.handover.choose_worker)(repo, sessions, \*[, asked, fresh])  | Which session gets the work of *repo* (`owner/name`): `{do, worker, fresh, why, passed_over}`.                                                               |
| [`describe_event`](#openloops.handover.describe_event)(event, data, receipt)               | One event of the store, as text for the session that was handed it.                                                                                          |
| [`entry`](#openloops.handover.entry)(what, \*[, at])                              | One line of a record: `asked` (with `worker` and `fresh`) or one of [`SAID`](#openloops.handover.SAID) (with `by` and `why`).             |
| [`handover_receipts`](#openloops.handover.handover_receipts)(outbox, receipts, records, ...)  | The receipts of handed-over events that their records now answer, as new values.                                                                             |
| [`handovers_dir`](#openloops.handover.handovers_dir)()                                    | Where the records are: `<data dir>/handovers`.                                                                                                               |
| [`ledger_done`](#openloops.handover.ledger_done)(text)                                  | Does a session's ledger say its work is done (its first `state:` line)?                                                                                      |
| [`live_sessions`](#openloops.handover.live_sessions)()                                    | This machine's live sessions as [`choose_worker()`](#openloops.handover.choose_worker) reads them, from `crowsnest roster --json` and the ledgers. |
| [`read`](#openloops.handover.read)(event, \*[, folder])                          | *event*'s record, oldest entry first; `[]` when there is none.                                                                                               |
| [`state_of`](#openloops.handover.state_of)(entries, \*, now[, answer_within])        | The receipt status the record amounts to, as `{status, worker, why?, since}`, or `None` when it says nothing.                                                |

### openloops.handover.ANSWER_WITHIN *= datetime.timedelta(seconds=3600)*

A session that says nothing for this long after it was asked has not taken the work.

### openloops.handover.HANDED *= ('answer', 'run')*

The event actions that are handed to a session and followed here. (A run plan has its
own receipts, `receiver_tick.plan_receipts`; a check answers on the issue.)

### openloops.handover.SAID *= ('accepted', 'declined', 'done')*

What a session may say about an event it was handed.

### openloops.handover.already_asked(entries, `*`, now, answer_within=datetime.timedelta(seconds=3600))

The session that has this event in hand: it said it takes it (or did it), or was
asked less than *answer_within* ago. `""` when nobody has. A sweep that stopped
between asking and writing its receipt must not ask a second session.

```pycon
>>> already_asked([entry('asked', worker='w', at='2026-12-26T10:00:00Z')],
...               now=_when('2026-12-26T10:30:00Z'))
'w'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.handover.append(event, line, `*`, folder=None)

Add one entry to *event*’s record. Lines are only ever added, so two sessions that
write at once lose nothing.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### openloops.handover.ask_again(outbox, receipts)

For each `again` event of the person’s with no receipt yet: its own receipt, and
its target’s new one (`None` when it moves nothing).

An `again` event names the earlier one in `of` and carries nothing else that is
read. It counts for the same task only, only while that tap still stands
(`_standing()`), and only where the hand-over came back (declined, or no answer):
the target goes back to `queued` for a new session, at once.

```pycon
>>> ev = {'e1': {'action': 'answer', 'task_id': 't'},
...       'e2': {'action': 'again', 'task_id': 't', 'of': 'e1'}}
>>> rc = {'e1': {'status': 'declined', 'result': {'handover': {'worker': 'w'}}}}
>>> own, target = ask_again(ev, rc)['e2']
>>> own['status'], target['status'], target['result']['handover']['again']
('recorded', 'queued', True)
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)], [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)]]

### openloops.handover.brief(events, `*`, worker)

The fixed paragraph every hand-over to *worker* ends with, for these events.

```pycon
>>> 'ol handover-say e1 declined --by w' in brief(['e1'], worker='w')
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.handover.check_event_id(event)

*event* itself when it has the form of a board event’s id (so it is a safe file
name and a safe part of an address); `ValueError` otherwise.

```pycon
>>> check_event_id('mf3k2-ab12')
'mf3k2-ab12'
>>> check_event_id('../x')
Traceback (most recent call last):
  ...
ValueError: not a board event's id: '../x'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.handover.choose_worker(repo, sessions, `*`, asked=(), fresh=False)

Which session gets the work of *repo* (`owner/name`): `{do, worker, fresh, why,
passed_over}`.

`do` is `send` (to a live, idle session of that repository), `spawn` (a new one,
under the name given) or `wait` (the repository’s own `desk-` session is at work:
one worker per repository). Never chosen: a session whose ledger says done (or that may
be archived), one *asked* this before, one that is busy or waiting on the person.
With *fresh* only a new session will do. Pure.

```pycon
>>> rows = [{'name': 'a', 'status': 'idle', 'repo_url': 'https://github.com/o/r', 'done': True},
...         {'name': 'b', 'status': 'idle', 'repo_url': 'https://github.com/o/r'}]
>>> choose_worker('o/r', rows)['worker']
'b'
>>> choose_worker('o/r', rows[:1])['do'], choose_worker('o/r', rows, fresh=True)['worker']
('spawn', 'desk-r')
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.handover.describe_event(event, data, receipt)

One event of the store, as text for the session that was handed it. Pure.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.handover.entry(what, `*`, at=None, \*\*fields)

One line of a record: `asked` (with `worker` and `fresh`) or one of
[`SAID`](#openloops.handover.SAID) (with `by` and `why`).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.handover.handover_receipts(outbox, receipts, records, `*`, now)

The receipts of handed-over events that their records now answer, as new values.

Only an event of [`HANDED`](#openloops.handover.HANDED) that still stands (`_standing()`), whose receipt
already says it was handed over, moves; an unchanged receipt is left out. When the
receipt names another session than the record’s last ask, the record is not the one
that counts (it is behind, or this is another machine’s hand-over) and is left alone.
A tap taken back, or replaced by a later one, while it waited for a new session is
`cancelled`, and waits again if it stands once more (the later tap undone). Pure: the caller
reads and writes the store.

```pycon
>>> ev = {'e1': {'action': 'answer'}}
>>> rc = {'e1': {'status': 'dispatched', 'result': {'worker': 'w'}}}
>>> rec = {'e1': [entry('asked', worker='w', fresh=True, at='2026-12-26T10:00:00Z'),
...               entry('declined', by='w', why='out of scope', at='2026-12-26T10:02:00Z')]}
>>> new = handover_receipts(ev, rc, rec, now=_when('2026-12-26T10:05:00Z'))['e1']
>>> new['status'], new['result']['handover']['why']
('declined', 'out of scope')
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.handover.handovers_dir()

Where the records are: `<data dir>/handovers`.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### openloops.handover.ledger_done(text)

Does a session’s ledger say its work is done (its first `state:` line)?

```pycon
>>> ledger_done('# x\n\nstate: done, all merged\n'), ledger_done('state: working\nstate: done')
(True, False)
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### openloops.handover.live_sessions()

This machine’s live sessions as [`choose_worker()`](#openloops.handover.choose_worker) reads them, from `crowsnest
roster --json` and the ledgers. `RuntimeError` when crowsnest cannot say.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.handover.read(event, `*`, folder=None)

*event*’s record, oldest entry first; `[]` when there is none. A line that cannot
be read is left out.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.handover.same_name(a, b)

Do these name one session, as a record writes names (on one line, cut short)?

```pycon
>>> same_name('fix  it', 'fix it')
True
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### openloops.handover.state_of(entries, `*`, now, answer_within=datetime.timedelta(seconds=3600))

The receipt status the record amounts to, as `{status, worker, why?, since}`, or
`None` when it says nothing.

The last word counts. `queued` (with `again`) is a decline by a session that was
already running, the first time: a new one is asked next. Asked again after that, or a
new session that declines, is `declined`: the person’s to look at.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)
