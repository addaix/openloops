# openloops.remind

Reminders: loops kept in a store and delivered through a channel that holds the time.

The runner over [`openloops.loops`](openloops.loops.html.md#module-openloops.loops) (ADR-013). The core modules never import this
one: it is where a store, a clock and a delivery channel are composed, and it is the
only openloops code that sends anything for a reminder.

How a reminder survives a sleeping machine: when a loop comes within the horizon (three
days, ntfy’s limit), it is **armed**, handed to ntfy as a scheduled message whose
sequence id is the loop’s id. ntfy delivers it at `remind_at` whether or not this
machine is awake. Done or snoozed first, the scheduled copy is cancelled or replaced
by the same id, but ntfy.sh does not honour that today ([`UNCANCELLABLE_NOTE`](#openloops.remind.UNCANCELLABLE_NOTE)), so
the result carries a `warning` that the original push may still arrive. A tick (`ol remind-tick`, hourly from a launchd job) arms loops that
came within the horizon, records the ones that fired, and delivers late, saying so,
anything that was never armed.

Three seams, each one keyword argument with a default that works:

- `store`: a `MutableMapping[str, Loop]`; default JSON files under
  `~/.local/share/openloops/loops/` ([`loops_store()`](#openloops.remind.loops_store)).
- `deliver`: an object with `schedule`, `now` and `cancel`; default
  [`NtfyDelivery`](#openloops.remind.NtfyDelivery), through correspond’s ntfy channel (

  ```
  ``
  ```

  pip install
  > openloops[remind]\`\`). Another one is named without code: `module:factory` in
  > `OPENLOOPS_REMIND_DELIVER` or in the `remind.deliver` key of the openloops settings
  > file ([`load_deliver()`](#openloops.remind.load_deliver)); `notices` names the `notices` facade’s delivery
  > (the `openloops[notices]` extra: ntfy, Apple Reminders and Calendar, macOS, Slack,
  > as `notices` is configured, #135). Two optional parts of that protocol: `redacts = True`
  > (it decides per channel what a push may show, so it is handed the real title and
  > `loop.reveal`), and `replies()` / `ack(keys)` (what the person tapped on a push:

  Done, Snooze, Drop), which [`tick()`](#openloops.remind.tick) applies to the loops ([`apply_replies()`](#openloops.remind.apply_replies)).
- `settings`: [`RemindSettings`](#openloops.remind.RemindSettings); default from the environment.

**Privacy.** ntfy.sh is a public relay: anyone holding the topic reads the push. A
push says only that a reminder is due unless the loop was made with `reveal=True`;
the title then travels too. Reveal short labels only, never names, clients or secrets.
A hidden push still says what to do ([`public_push()`](#openloops.remind.public_push)): its GTD list (“Reminder: next
action”), a short id, and a tap that opens the loop on a page behind sign-in
(`open_url`, e.g. the phone board’s Needs me view); never its title, project or issue.

**Links.** A loop keeps the addresses of what it is about (`links`, found when it is made:
[`openloops.links`](openloops.links.html.md#module-openloops.links)) and has a page of its own, `open_url`, where it is marked done or
snoozed. Which channel may carry which is one rule: **the page may go anywhere, a link only
to a private channel**, and `reveal` does not change that (it is about the title; and a
title that itself names a repository or an address is not revealed to a relay at all). A
delivery whose `schedule`/`now` take `links=` and `page=` is told both and applies
the rule per channel (`notices` does); any other is told neither, so nothing leaks.

### Module Attributes

| [`DELIVER_ALIASES`](#openloops.remind.DELIVER_ALIASES)    | Short names for a `deliver` reference (`OPENLOOPS_REMIND_DELIVER=notices`).                                                                                                     |
|---------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`PLACE_WORDS`](#openloops.remind.PLACE_WORDS)        | the method's own, so they say nothing about the loop.                                                                                                                           |
| [`DFLT_REPEAT`](#openloops.remind.DFLT_REPEAT)        | daily for a week, then every 3 days.                                                                                                                                            |
| [`UNCANCELLABLE_NOTE`](#openloops.remind.UNCANCELLABLE_NOTE) | a DELETE (or a replacement under the same sequence id) of a *scheduled* message is acknowledged with a `message_delete` event, yet the original is still delivered at its time. |
| [`REPLY_TYPES`](#openloops.remind.REPLY_TYPES)        | What a reply may ask, and the loop operation that carries it out.                                                                                                               |

### Functions

| [`loops_store`](#openloops.remind.loops_store)([rootdir])                             | The default store: `~/.local/share/openloops/loops/<id>.json`.                                                                                           |
|-----------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`parse_in`](#openloops.remind.parse_in)(text)                                     | A duration such as `20m`, `3h`, `2d` or `1h30m`.                                                                                                         |
| [`parse_at`](#openloops.remind.parse_at)(text, \*, now, zone)                      | An ISO date-time (naive means `zone`), an ISO date (09:00 that day) or `HH:MM` (the next one).                                                           |
| [`parse_when`](#openloops.remind.parse_when)(text, \*, now, zone)                    | A duration from `now` (`3h`, `1h30m`) or a time ([`parse_at()`](#openloops.remind.parse_at)): the one form a CLI flag takes.            |
| [`attach`](#openloops.remind.attach)(naive, zone)                                | `naive` read in `zone`; `None` means this machine's zone, DST rules included.                                                                            |
| [`local`](#openloops.remind.local)(when, zone)                                  | `when` shown in `zone`, or in this machine's zone (DST-aware) when `None`.                                                                               |
| [`remind`](#openloops.remind.remind)(title, \*[, at, in_, due, reveal, ...])     | Make a loop that comes back at `at` (or after `in_`), arm it, and say when.                                                                              |
| [`list_loops`](#openloops.remind.list_loops)(\*[, state, sort, store])               | Loops as summaries, soonest first.                                                                                                                       |
| [`done`](#openloops.remind.done)(ref, \*[, note, by, only_source, store, ...]) | Close a loop as done and cancel its scheduled push, if any.                                                                                              |
| [`snooze`](#openloops.remind.snooze)(ref, \*[, until, for_, by, ...])            | Bring a loop back later (`until` a time, or `for_` a duration); re-arms its push.                                                                        |
| [`snooze_task`](#openloops.remind.snooze_task)(issue, \*[, until, for_, title, ...])  | Snooze a manual task (an issue, `owner/repo#N`): bring it back at a time, as a loop.                                                                     |
| [`task_closed`](#openloops.remind.task_closed)(issue, \*[, by, store, deliver, ...])  | Close the loops that brought back manual task *issue*, now that it is closed.                                                                            |
| [`snoozed_tasks`](#openloops.remind.snoozed_tasks)(\*[, store, now])                    | `{owner/repo#N (lower case): until}` for each manual task snoozed into the future.                                                                       |
| [`unsnooze_task`](#openloops.remind.unsnooze_task)(issue, \*[, by, store, ...])         | Take a manual task's snooze back: close the loops that bring it back.                                                                                    |
| [`until_done`](#openloops.remind.until_done)(ref, \*[, issue, by, only_source, ...]) | Make an open loop come back until it is done (or `issue` closes), keeping its time.                                                                      |
| [`issue_closed`](#openloops.remind.issue_closed)(ref)                                  | Whether a GitHub issue is closed (`gh`); `None` when that cannot be told.                                                                                |
| [`tick`](#openloops.remind.tick)(\*[, is_closed, store, deliver, ...])         | Apply replies, arm what came within the horizon, record what fired, deliver late what was missed.                                                        |
| [`find`](#openloops.remind.find)(store, ref, \*[, only_source])                | A loop by id, by a unique prefix (with or without `loop-`), or by its hex suffix.                                                                        |
| [`organise`](#openloops.remind.organise)(ref, place, \*[, by, accepted, ...])      | Move loop `ref` to `place` under `method` (default GTD), setting `fields`.                                                                               |
| [`review`](#openloops.remind.review)(\*[, method, store, now, outside])          | The method's review packet over every stored loop: the exceptions to decide on.                                                                          |
| [`engage`](#openloops.remind.engage)(\*[, limit, method, store, now])            | What to do now, best first, under `method`; `criteria` are the method's filters.                                                                         |
| [`load_deliver`](#openloops.remind.load_deliver)(ref)                                  | The `deliver` a `module:factory` reference names: the factory, called with no arguments.                                                                 |
| [`configured_deliver`](#openloops.remind.configured_deliver)(\*[, path])                     | The `remind.deliver` reference in the openloops settings file, if any.                                                                                   |
| [`public_push`](#openloops.remind.public_push)(loop, settings, \*[, late_minutes])    | What a public relay may show for a hidden loop, so the push can still be acted on.                                                                       |
| [`show_loop`](#openloops.remind.show_loop)(ref, \*[, store])                        | One loop, by id, a unique prefix or its last part (the short id a hidden push shows): its summary and its log.                                           |
| [`page_url`](#openloops.remind.page_url)(loop, settings)                           | The loop's own page, behind sign-in, where it is marked done or snoozed: the settings' `open_url` for this loop, or `None`.                              |
| [`links_of`](#openloops.remind.links_of)(loop)                                     | What the loop is about, as addresses: those it keeps, its source's own, and the issue whose closing ends it.                                             |
| [`link_loop`](#openloops.remind.link_loop)(ref[, links, by, lookup, store, ...])    | Give an open loop the addresses it lacks (`links`, and those its title mentions) and bring the reminders already out up to date **without a new alert**. |
| [`relink`](#openloops.remind.relink)(\*[, lookup, store, deliver, ...])          | [`link_loop()`](#openloops.remind.link_loop) for every open loop; one that fails carries `error` and the rest still go.                  |
| [`apply_replies`](#openloops.remind.apply_replies)(deliver, \*, store, settings, now)   | Apply what the person tapped on a push (`deliver.replies()`), then `ack` it.                                                                             |

### Classes

| [`RemindSettings`](#openloops.remind.RemindSettings)([channel, horizon_hours, ...])   | What the owner sets once.                                                   |
|--------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------|
| [`NtfyDelivery`](#openloops.remind.NtfyDelivery)([ref, send, get_channel])          | The default `deliver`: correspond's ntfy channel, one sequence id per loop. |
| [`LoopsStore`](#openloops.remind.LoopsStore)(files, \*[, lock_path])              | `Loop` records as `<id>.json` files, each write atomic.                     |

### Exceptions

| [`DeliveryError`](#openloops.remind.DeliveryError)   | The channel refused or could not be reached; the loop is left to the next tick.   |
|------------------------------------------------------------------|-----------------------------------------------------------------------------------|

### openloops.remind.DELIVER_ALIASES *= {'notices': 'notices.openloops:delivery'}*

Short names for a `deliver` reference (`OPENLOOPS_REMIND_DELIVER=notices`).

### openloops.remind.DFLT_REPEAT *= {'after_days': 7, 'every_days': 1, 'then_every_days': 3}*

daily for a week, then every 3 days.

* **Type:**
  How a reminder that repeats until done comes back

### *exception* openloops.remind.DeliveryError

Bases: [`RuntimeError`](https://docs.python.org/3/builtins/exceptions.html#RuntimeError)

The channel refused or could not be reached; the loop is left to the next tick.

### *class* openloops.remind.LoopsStore(files, `*`, lock_path=None)

Bases: [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Loop`](openloops.loops.html.md#openloops.loops.Loop)]

`Loop` records as `<id>.json` files, each write atomic.

#### lock()

Hold every other writer off while a loop is read, acted on and written back.

### *class* openloops.remind.NtfyDelivery(ref='ntfy:', `*`, send=None, get_channel=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The default `deliver`: correspond’s ntfy channel, one sequence id per loop.

`send` and `get_channel` default to correspond’s, imported when first used, so
`import openloops.remind` costs nothing and tests inject fakes. **Under pytest the
real ones are held** (`under_test()`): a test that forgot its fake gets a
`DeliveryError` saying nothing was sent, never a real push on the owner’s phone.

#### cancel(loop)

Cancel the scheduled delivery for `loop`; `DeliveryError` if the channel refuses.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### now(loop, `*`, title, text, public=None)

Deliver `title`/`text` for `loop` immediately; a tap opens `public['url']`.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### schedule(loop, `*`, at, title, text, public=None)

Schedule `title`/`text` for `loop` to be delivered at `at`; a tap opens `public['url']`.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.remind.PLACE_WORDS *= {'in': 'to sort', 'next': 'next action', 'reference': 'reference', 'someday': 'someday', 'waiting': 'waiting for'}*

the method’s own, so they say
nothing about the loop. Another list’s push just says “Reminder”.

* **Type:**
  The words a hidden push may say for each GTD list

### openloops.remind.REPLY_TYPES *= ('done', 'snooze', 'cancel', 'dismissed')*

What a reply may ask, and the loop operation that carries it out.

### *class* openloops.remind.RemindSettings(channel='ntfy:', horizon_hours=71.0, generic_title='Reminder', generic_text='A reminder you set is due.', tz=None, morning='09:00', deliver=None, rearm_cap=2, rearm_budget=3, rearm_fresh_days=2.0, open_url=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What the owner sets once. `from_env` reads `OPENLOOPS_REMIND_*` and `OPENLOOPS_TZ`.

`channel` is a correspond reference (`ntfy:` is the default topic). `tz` is an
IANA zone for reading and echoing times; `None` uses the machine’s own, with its
daylight-saving rules applied per instant. `horizon_hours` is capped at 71 (ntfy
schedules three days ahead at most).

#### *property* channel_label *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)*

a topic in the reference is a bearer secret.

* **Type:**
  The channel’s name only

#### deliver *: [str](https://docs.python.org/3/builtins/stdtypes.html#str) | [None](https://docs.python.org/3/builtins/constants.html#None)* *= None*

Another `deliver`, as `module:factory` (`OPENLOOPS_REMIND_DELIVER`; see [`load_deliver()`](#openloops.remind.load_deliver)).

#### *classmethod* from_env(environ=None)

Settings from `OPENLOOPS_REMIND_*` and `OPENLOOPS_TZ` in `environ` (default: the process environment); unset ones keep their defaults.

* **Return type:**
  [`RemindSettings`](#openloops.remind.RemindSettings)

#### *property* horizon *: [timedelta](https://docs.python.org/3/library/datetime.html#datetime.timedelta)*

the configured hours, capped at the loops module’s maximum.

* **Type:**
  How far ahead a reminder may be scheduled

#### morning *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)* *= '09:00'*

When a reminder that repeats until done comes back, local time (`OPENLOOPS_REMIND_MORNING`).

#### open_url *: [str](https://docs.python.org/3/builtins/stdtypes.html#str) | [None](https://docs.python.org/3/builtins/constants.html#None)* *= None*

behind sign-in, `{id}` for the loop id
(`OPENLOOPS_REMIND_OPEN_URL`, else `remind.open_url` in the settings file).

* **Type:**
  The page a tap on a hidden reminder opens

#### *property* rearm *: [Rearm](openloops.loops.html.md#openloops.loops.Rearm)*

The re-arm policy [`openloops.loops.evaluate()`](openloops.loops.html.md#openloops.loops.evaluate) applies (#389).

#### rearm_budget *: [int](https://docs.python.org/3/builtins/functions.html#int)* *= 3*

At most this many re-armed pushes on one morning, across all loops
(`OPENLOOPS_REMIND_REARM_BUDGET`).

#### rearm_cap *: [int](https://docs.python.org/3/builtins/functions.html#int)* *= 2*

A reminder that fired and is still open comes back the next morning at most this
many times (`OPENLOOPS_REMIND_REARM_CAP`; 0 turns it off; #389).

#### rearm_fresh_days *: [float](https://docs.python.org/3/builtins/functions.html#float)* *= 2.0*

A loop whose last push is older than this many days is not pushed again; it waits
in the weekly review (`OPENLOOPS_REMIND_REARM_FRESH_DAYS`).

#### *property* zone *: [tzinfo](https://docs.python.org/3/library/datetime.html#datetime.tzinfo) | [None](https://docs.python.org/3/builtins/constants.html#None)*

A `ZoneInfo`, or `None` for the machine’s own zone (see [`attach()`](#openloops.remind.attach)).

### openloops.remind.UNCANCELLABLE_NOTE *= 'ntfy.sh still delivers a scheduled push that was cancelled or replaced, so the original push may arrive at {at} anyway'*

a DELETE (or a replacement under the same sequence
id) of a *scheduled* message is acknowledged with a `message_delete` event, yet the
original is still delivered at its time. ntfy’s documentation says otherwise; until
the server honours it, an early `done` or `snooze` is said, not hidden.

* **Type:**
  Measured on ntfy.sh, 2026-11-19

### openloops.remind.apply_replies(deliver, `*`, store, settings, now)

Apply what the person tapped on a push (`deliver.replies()`), then `ack` it.

Each reply is a mapping `{key, type, loop, value}`: `type` one of
[`REPLY_TYPES`](#openloops.remind.REPLY_TYPES), `loop` the loop id, `value` a snooze length (`1h`,
`tomorrow`). A reply whose key a loop’s log already holds is acknowledged without
acting again, so a crash between applying and acknowledging repeats nothing. A reply
that cannot be applied is not acknowledged and comes back next time; one for a loop
that is gone, already closed or of an unknown type is acknowledged and counted.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.remind.attach(naive, zone)

`naive` read in `zone`; `None` means this machine’s zone, DST rules included.

```pycon
>>> attach(datetime(2026, 7, 1, 9, 0), timezone.utc).isoformat()
'2026-07-01T09:00:00+00:00'
```

* **Return type:**
  [`datetime`](https://docs.python.org/3/library/datetime.html#datetime.datetime)

### openloops.remind.configured_deliver(`*`, path=None)

The `remind.deliver` reference in the openloops settings file, if any.

A missing file or key means none; an unreadable file is an error.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.remind.done(ref, `*`, note=None, by='owner', only_source=None, store=None, deliver=None, settings=None, now=None)

Close a loop as done and cancel its scheduled push, if any.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.remind.engage(`*`, limit=None, method=None, store=None, now=None, \*\*criteria)

What to do now, best first, under `method`; `criteria` are the method’s filters.

A criterion the method does not list (GTD: context, minutes, energy) is refused, and
an empty one ignored.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.remind.find(store, ref, `*`, only_source=None)

A loop by id, by a unique prefix (with or without `loop-`), or by its hex suffix.

`only_source` narrows the search to loops whose `source.ref` is exactly that: a
surface that may only touch what it set itself (a voice connector) passes its own
name, and every other loop is, for it, not there.

* **Return type:**
  [`Loop`](openloops.loops.html.md#openloops.loops.Loop)

### openloops.remind.issue_closed(ref)

Whether a GitHub issue is closed (`gh`); `None` when that cannot be told.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.remind.link_loop(ref, links=(), `*`, by='owner', lookup=None, store=None, deliver=None, settings=None, now=None)

Give an open loop the addresses it lacks (`links`, and those its title mentions)
and bring the reminders already out up to date **without a new alert**.

The loop’s state, times and log of pushes stay as they are. A delivery with `amend`
changes the words of the copies it can change quietly; `copies` says what each
channel did (empty when there is none, or the delivery has no `amend`).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.remind.links_of(loop)

What the loop is about, as addresses: those it keeps, its source’s own, and the
issue whose closing ends it. Pure: nothing is looked up.

```pycon
>>> links_of(_loops.new_loop("x", id="l", done_when={"issue": "acme/desk#5"}))
[{'url': 'https://github.com/acme/desk/issues/5'}]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### openloops.remind.list_loops(`*`, state='open', sort='soonest', store=None)

Loops as summaries, soonest first. `state`: `open`, `closed`, `all` or one A2A state.

`sort="returns"` lists first the loops whose want came back most often (#361).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.remind.load_deliver(ref)

The `deliver` a `module:factory` reference names: the factory, called with no
arguments. The module is imported only here, so openloops depends on none of them.

```pycon
>>> load_deliver("collections:OrderedDict")
OrderedDict()
>>> load_deliver("no-colon")
Traceback (most recent call last):
  ...
ValueError: a deliver reference is module:factory, not 'no-colon'
```

* **Return type:**
  [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)

### openloops.remind.local(when, zone)

`when` shown in `zone`, or in this machine’s zone (DST-aware) when `None`.

* **Return type:**
  [`datetime`](https://docs.python.org/3/library/datetime.html#datetime.datetime)

### openloops.remind.loops_store(rootdir=None)

The default store: `~/.local/share/openloops/loops/<id>.json`.

* **Return type:**
  [`LoopsStore`](#openloops.remind.LoopsStore)

### openloops.remind.organise(ref, place, `*`, by='owner', accepted=False, only_source=None, method=None, store=None, deliver=None, settings=None, now=None, \*\*fields)

Move loop `ref` to `place` under `method` (default GTD), setting `fields`.

`fields` are the method’s (GTD: project, area, contexts, energy, minutes,
waiting, remind_at, due); a `remind_at` or `due` may be a duration or a time, as
for [`remind()`](#openloops.remind.remind). `accepted=True` (only on the owner’s own yes) turns an agent’s
proposal into a commitment. The loop is then settled: a new time is armed, a cleared
one disarmed.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.remind.page_url(loop, settings)

The loop’s own page, behind sign-in, where it is marked done or snoozed: the
settings’ `open_url` for this loop, or `None`. It says nothing about the loop.

```pycon
>>> s = RemindSettings(open_url="https://board.example/#needs?loop={short}")
>>> page_url(_loops.new_loop("Call Dr Smith", id="loop-20261214-c5f66d"), s)
'https://board.example/#needs?loop=c5f66d'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.remind.parse_at(text, `*`, now, zone)

An ISO date-time (naive means `zone`), an ISO date (09:00 that day) or `HH:MM`
(the next one). Natural language is the calling agent’s job, not this function’s.

```pycon
>>> z = timezone.utc
>>> now = datetime(2026, 11, 19, 12, 0, tzinfo=z)
>>> parse_at("09:30", now=now, zone=z).isoformat()
'2026-11-20T09:30:00+00:00'
>>> parse_at("2026-11-21", now=now, zone=z).isoformat()
'2026-11-21T09:00:00+00:00'
>>> parse_at("2026-12-07T09:00:00.000Z", now=now, zone=z).isoformat()  # a browser's toISOString()
'2026-12-07T09:00:00+00:00'
```

* **Return type:**
  [`datetime`](https://docs.python.org/3/library/datetime.html#datetime.datetime)

### openloops.remind.parse_in(text)

A duration such as `20m`, `3h`, `2d` or `1h30m`.

```pycon
>>> parse_in("1h30m")
datetime.timedelta(seconds=5400)
```

* **Return type:**
  [`timedelta`](https://docs.python.org/3/library/datetime.html#datetime.timedelta)

### openloops.remind.parse_when(text, `*`, now, zone)

A duration from `now` (`3h`, `1h30m`) or a time ([`parse_at()`](#openloops.remind.parse_at)): the one form a CLI flag takes.

```pycon
>>> now = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)
>>> parse_when("3h", now=now, zone=timezone.utc).isoformat()
'2026-11-19T15:00:00+00:00'
```

* **Return type:**
  [`datetime`](https://docs.python.org/3/library/datetime.html#datetime.datetime)

### openloops.remind.public_push(loop, settings, `*`, late_minutes=0)

What a public relay may show for a hidden loop, so the push can still be acted on.

Its GTD list, a short id (the id’s last part, which `ol loop` and `ol done` take),
whether it is late or back again, and `url`: the settings’ `open_url` for this loop
(a page behind sign-in; `{short}` is the short id, `{id}` the whole one, which
also carries the day it was set), else `None` and the text names the command. Never
the title, project, contexts or an issue: those can name people, clients or
repositories. Pure.

```pycon
>>> s = RemindSettings(open_url="https://board.example/#needs?loop={short}")
>>> p = public_push(_loops.new_loop("Call Dr Smith", id="loop-20261214-c5f66d"), s)
>>> p["title"], p["text"]
('Reminder: next action', 'Tap to open it on your board (c5f66d).')
>>> p["url"]
'https://board.example/#needs?loop=c5f66d'
>>> public_push(_loops.new_loop("x", id="loop-1-ab12"), RemindSettings())["text"]
'A reminder you set is due. On the Mac: ol loop ab12'
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.remind.relink(`*`, lookup=None, store=None, deliver=None, settings=None, now=None)

[`link_loop()`](#openloops.remind.link_loop) for every open loop; one that fails carries `error` and the rest
still go. Running it again changes nothing that is already right.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.remind.remind(title, `*`, at=None, in_=None, due=None, reveal=False, source=None, by='owner', daily_cap=None, place=None, waiting=None, method=None, until_done=False, issue=None, is_closed=None, idempotency_key=None, links=(), lookup=None, store=None, deliver=None, settings=None, now=None)

Make a loop that comes back at `at` (or after `in_`), arm it, and say when.

`idempotency_key` makes a retry safe (a caller whose call timed out, an agent
re-running a step): the same key returns the loop the first call made (`replayed:
true`, no second loop, no second push); the same key with a different request (title,
time, place…) is refused, never silently mapped to the first.

`until_done` makes it come back after each push ([`DFLT_REPEAT`](#openloops.remind.DFLT_REPEAT): daily at the
first push’s time of day, every 3 days after a week) until it is closed: `ol done`,
a cancel, or, with `issue` (`owner/repo#N`), that issue closing. With neither
`at` nor `in_` it first comes back at the next `settings.morning`.

`place` is where the organising `method` (default GTD) files it; by default,
where it sends an actionable item (GTD: `next`). A loop on `someday` with a time
is an incubated item that comes back on that date; one on `waiting` needs
`waiting={"on": <whom>}`.

`links` are the addresses of what it is about (an https address, `owner/repo#N`,
or `LABEL=` either); those the title mentions are found by themselves
([`openloops.links.gather()`](openloops.links.html.md#openloops.links.gather); `lookup` is its seam). What pointed somewhere and
has no address is in the result’s `links_missing`: say so, and give the address.

Give at most one of `at` and `in_`; with neither, the loop is listed but never
pushed. Returns the loop’s summary and `echo`, the one line to repeat to the owner.

`daily_cap` refuses a new loop once that many loops from the same `source.ref`
were created in the last 24 hours: a surface driven by a model that reads other
people’s text pins it, so a steered loop cannot flood the phone or the push quota.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.remind.review(`*`, method=None, store=None, now=None, outside=())

The method’s review packet over every stored loop: the exceptions to decide on.
`outside`: loops kept elsewhere, reviewed with them ([`openloops.outside`](openloops.outside.html.md#module-openloops.outside)).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.remind.show_loop(ref, `*`, store=None)

One loop, by id, a unique prefix or its last part (the short id a hidden push
shows): its summary and its log.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.remind.snooze(ref, `*`, until=None, for_=None, by='owner', only_source=None, max_ahead=None, store=None, deliver=None, settings=None, now=None)

Bring a loop back later (`until` a time, or `for_` a duration); re-arms its push.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.remind.snooze_task(issue, `*`, until=None, for_=None, title=None, by='owner', max_ahead=None, is_closed=None, store=None, deliver=None, settings=None, now=None)

Snooze a manual task (an issue, `owner/repo#N`): bring it back at a time, as a loop.

ADR-015 §2: a snooze on a task is a loop whose source is the issue, so every surface
sees it and the reminder runner brings it back. The loop repeats after its first push
until the issue is closed (`ol done <task>` closes it once its check passes) or
`ol done <loop id>` drops it ([`remind()`](#openloops.remind.remind) with `issue`). A task that already
has an open loop is snoozed there: one loop per task, never a second. Nothing is
written to the issue. `title` is the loop’s title (default: the reference); a push
shows it only for a revealed loop. `max_ahead` refuses a time further ahead.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.remind.snoozed_tasks(`*`, store=None, now=None)

`{owner/repo#N (lower case): until}` for each manual task snoozed into the future.

Only a snooze counts (`extra.snoozed_until`, written by [`snooze_task()`](#openloops.remind.snooze_task)), never
a reminder’s next push: a plain `ol remind --issue` does not hide its task, and a
snoozed task comes back to `ol owed` at its time even while its loop keeps
repeating. Read-only; an unreadable store, or a loop it cannot read, is skipped.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.remind.task_closed(issue, `*`, by='owner', store=None, deliver=None, settings=None, now=None)

Close the loops that brought back manual task *issue*, now that it is closed.

The tick would close them within the hour (`done_when`); this does it at once, so
no push for a finished task is still to come. Returns the closed loops’ ids.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.remind.tick(`*`, is_closed=None, store=None, deliver=None, settings=None, now=None)

Apply replies, arm what came within the horizon, record what fired, deliver late
what was missed.

Replies first ([`apply_replies()`](#openloops.remind.apply_replies), when `deliver` has `replies`), so a loop
marked Done on the phone is not pushed again this tick. Model-free and idempotent: run it as often as you like (the launchd job runs it
hourly). Returns counts per action and the loops whose channel call failed.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.remind.unsnooze_task(issue, `*`, by='owner', store=None, deliver=None, settings=None, now=None)

Take a manual task’s snooze back: close the loops that bring it back. Returns their ids.

The task is chosen by its reference, never by a loop id a caller hands in (the board
receiver’s undo reads its target from `tasks.json`).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.remind.until_done(ref, `*`, issue=None, by='owner', only_source=None, is_closed=None, store=None, deliver=None, settings=None, now=None)

Make an open loop come back until it is done (or `issue` closes), keeping its time.

Its next push stays where it is; each push re-arms it on [`DFLT_REPEAT`](#openloops.remind.DFLT_REPEAT) at the
same time of day. `ol done` (or a cancel) drops it.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]
