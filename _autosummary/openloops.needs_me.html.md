# openloops.needs_me

What needs me: one ranked list of the exceptions across every source (#387).

Each **source** turns one kind of record into rows; [`rank()`](#openloops.needs_me.rank) orders them; and
[`needs_me()`](#openloops.needs_me.needs_me) runs the sources and returns the ranked rows with a per-source report, so
a source that failed is said, never read as “nothing needs you”. The same rows feed the
board’s Needs me view (`needs-me.json`, written by [`write_board()`](#openloops.needs_me.write_board)) and the weekly
review packet ([`review_packet()`](#openloops.needs_me.review_packet)), so the two never disagree.

A row is a flat, JSON-ready dict:

`id` (stable: `source:ref`), `source`, `kind` (`loop`, `decision`, `task`,
`ask`, `question`, `capture`, `waiting`, `answer`, `draft`,
`reply`), `tier` (one of [`TIERS`](#openloops.needs_me.TIERS)), `severity` (one of
`SEVERITIES`), `title`, `why` (one line: why it is here now), `url` (or
`None`), `ref` (an issue `owner/repo#N`, a loop id, a pile number), `at` (since
when it has needed you, ISO), and `act` (the one command or tap that answers it, or
`""`).

The order is the tiers first, then severity, then the oldest: escalations (a deadline
passed, a reminder that stopped pushing) above what a triage judged urgent, above decisions, above reminders that came back,
above manual tasks that free other work, above what sessions asked (an ask never outranks
an escalation, or the asks fill the top), above the other open manual tasks, above
captures not yet sorted.

```pycon
>>> from datetime import datetime, timezone
>>> now = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
>>> rows = [
...     {"id": "pile:5", "tier": "capture", "severity": "low", "at": "2026-12-01T00:00:00Z", "ref": "5", "title": "a"},
...     {"id": "loop:x", "tier": "escalated", "severity": "high", "at": "2026-12-09T00:00:00Z", "ref": "x", "title": "b"},
... ]
>>> [r["id"] for r in rank(rows)]
['loop:x', 'pile:5']
```

### Module Attributes

| [`TIERS`](#openloops.needs_me.TIERS)              | The tiers, most urgent first.                                                  |
|---------------------------------------------------------------------|--------------------------------------------------------------------------------|
| [`TIER_LABELS`](#openloops.needs_me.TIER_LABELS)        | What each tier is called on a page.                                            |
| [`NEEDS_ME_FILE`](#openloops.needs_me.NEEDS_ME_FILE)      | The file the board's Needs me view reads, beside `tasks.json`.                 |
| [`DFLT_STALE_TASK`](#openloops.needs_me.DFLT_STALE_TASK)    | A manual task with no check for this long says so ("not checked for 3 weeks"). |
| [`DFLT_STALE_CAPTURE`](#openloops.needs_me.DFLT_STALE_CAPTURE) | A capture older than this is overdue for sorting (it rises to medium).         |

### Functions

| [`coming_rows`](#openloops.needs_me.coming_rows)(loops, now, \*[, ahead, listed])     | Open reminders set to push within `ahead` (or pushed and not yet answered), not already in `listed` (loop ids with a row of their own).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
|---------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`icebox_rows`](#openloops.needs_me.icebox_rows)(found)                               | The iceboxed issues whose revisit date has come (ADR-027), as rows to decide: thaw it back into the lists, or close it.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| [`rank`](#openloops.needs_me.rank)(rows, \*[, tiers])                          | The rows in order, an issue named by two rows kept once (in its higher tier), each numbered `rank` from 1.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| [`loop_rows`](#openloops.needs_me.loop_rows)(loops, now, \*[, rearm])               | Reminders that need you: past their deadline, came back unanswered, or still on the In list (a capture or an agent's proposal).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| [`task_rows`](#openloops.needs_me.task_rows)(tasks, now, \*[, stale_after])         | The board's task records (`tasks.json`, [`openloops.tasks.Task`](openloops.tasks.html.md#openloops.tasks.Task)) as rows.                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| [`pile_rows`](#openloops.needs_me.pile_rows)(items, now, \*[, repo, stale_after])   | Open captures on the pile (`pile.json`'s items, or [`openloops.pile.items()`](openloops.pile.html.md#openloops.pile.items)): each is a capture to sort, and one older than `stale_after` rises to medium.                                                                                                                                                                                                                                                                                                                                                                                             |
| [`ask_rows`](#openloops.needs_me.ask_rows)(asks)                                   | Questions and asks from sessions (`tools.asks()` records, #386) as rows.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| [`default_sources`](#openloops.needs_me.default_sources)(\*[, work_dir, board_only, ...]) | The sources [`needs_me()`](#openloops.needs_me.needs_me) reads by default: reminders (the loops store), tasks (the board's `tasks.json`, else the open manual tasks), the pile (the board's `pile.json`, else the pile repository), sessions' asks (`tools.asks`, when this openloops has it), correspond's unsent drafts that need the person ([`openloops.drafts`](openloops.drafts.html.md#module-openloops.drafts)), and the replies owed, asked for and awaited in acquaint's ledger ([`openloops.replies`](openloops.replies.html.md#module-openloops.replies)). |
| [`weekly_sources`](#openloops.needs_me.weekly_sources)(\*\*kwargs)                       | [`default_sources()`](#openloops.needs_me.default_sources), and the icebox's due revisits, which only the weekly pass brings back (ADR-027).                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| [`scrubbed`](#openloops.needs_me.scrubbed)(data)                                   | `data` (a [`needs_me()`](#openloops.needs_me.needs_me) result or a [`review_packet()`](#openloops.needs_me.review_packet)) as it may leave the machine: every text through [`openloops.egress.scrub()`](openloops.egress.html.md#openloops.egress.scrub), a row holding a credential held back and counted in `held`.                                                                                                                                                                                                                                                          |
| [`settle`](#openloops.needs_me.settle)(rows, places)                             | *rows* as `(kept, settled)`: a settled one says where a triage sent it, in its own `settled`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| [`settled_text`](#openloops.needs_me.settled_text)(needs)                              | One line on what a triage left out of the list, `""` when nothing.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| [`board_work`](#openloops.needs_me.board_work)([work_dir])                           | The board's work folder: `work_dir`, else `OPENLOOPS_BOARD_WORK`, else `~/.local/share/openloops/board-work`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| [`needs_me`](#openloops.needs_me.needs_me)(\*[, sources, now, limit, tiers, ...])  | Every source's rows, ranked, with what each source did.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| [`write_board`](#openloops.needs_me.write_board)(board_dir, data)                     | Write `data` (a [`needs_me()`](#openloops.needs_me.needs_me) result, or a [`review_packet()`](#openloops.needs_me.review_packet)) as the board's `needs-me.json`, atomically, mode 0644 like the board's other files (the publisher keeps modes, and the host's web server reads it).                                                                                                                                                                                                                                                                                                             |
| [`review_packet`](#openloops.needs_me.review_packet)(\*[, needs, review, now, ...])     | The weekly review: what needs you ([`needs_me()`](#openloops.needs_me.needs_me)) and the method's review of the reminders ([`openloops.remind.review()`](openloops.remind.html.md#openloops.remind.review): In to clarify, Waiting For to chase, Someday to keep or drop), in one record.                                                                                                                                                                                                                                                                                                |
| [`render_text`](#openloops.needs_me.render_text)(data, \*[, limit])                   | Plain text of a [`needs_me()`](#openloops.needs_me.needs_me) result or a [`review_packet()`](#openloops.needs_me.review_packet), for a terminal.                                                                                                                                                                                                                                                                                                                                                                                                                                                  |

### Exceptions

| [`SourceMissing`](#openloops.needs_me.SourceMissing)   | A source this install does not have (or a board that does not carry it): reported as `missing`, and it does not make the list "not listed".   |
|------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------|

### openloops.needs_me.DFLT_STALE_CAPTURE *= datetime.timedelta(days=3)*

A capture older than this is overdue for sorting (it rises to medium).

### openloops.needs_me.DFLT_STALE_TASK *= datetime.timedelta(days=14)*

A manual task with no check for this long says so (“not checked for 3 weeks”).

### openloops.needs_me.NEEDS_ME_FILE *= 'needs-me.json'*

The file the board’s Needs me view reads, beside `tasks.json`.

### *exception* openloops.needs_me.SourceMissing

Bases: [`LookupError`](https://docs.python.org/3/builtins/exceptions.html#LookupError)

A source this install does not have (or a board that does not carry it): reported
as `missing`, and it does not make the list “not listed”. Any other error does.

### openloops.needs_me.TIERS *= ('escalated', 'now', 'decide', 'fired', 'unblock', 'asks', 'task', 'capture')*

The tiers, most urgent first. A row’s tier is set by its source.

### openloops.needs_me.TIER_LABELS *= {'asks': 'Asked in sessions', 'capture': 'Captures to sort', 'decide': 'Decisions', 'escalated': 'Past due or stopped reminding', 'fired': 'Reminders that came back', 'now': 'Judged urgent', 'task': 'Other tasks', 'unblock': 'Tasks that free other work'}*

What each tier is called on a page.

### openloops.needs_me.ask_rows(asks)

Questions and asks from sessions (`tools.asks()` records, #386) as rows. Pure.

`asked_by: session` is a session’s ask of you; `asked_by: person` is a question you
put to a session, still unanswered (`open`) or answered and not read (`unread`).
Each ask keeps its own `ref` (its id, else a hash of its session and text); the
first issue its `refs` name is its `issue`, so [`rank()`](#openloops.needs_me.rank) shows it once with
that issue’s task.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.needs_me.board_work(work_dir=None)

The board’s work folder: `work_dir`, else `OPENLOOPS_BOARD_WORK`, else
`~/.local/share/openloops/board-work`.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### openloops.needs_me.coming_rows(loops, now, `*`, ahead=datetime.timedelta(days=2, seconds=82800), listed=())

Open reminders set to push within `ahead` (or pushed and not yet answered), not
already in `listed` (loop ids with a row of their own). Not ranked and not counted:
they are what a hidden push’s tap opens on the board (`#needs?loop=ID`). Pure.

```pycon
>>> now = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
>>> soon = _loops.new_loop("Listen", now=now, id="l-1", remind_at="2026-12-14T18:00:00Z")
>>> later = _loops.new_loop("Later", now=now, id="l-2", remind_at="2026-12-20T09:00:00Z")
>>> [(r["ref"], r["tier"], r["why"]) for r in coming_rows([soon, later], now)]
[('l-1', 'coming', 'reminds you at 2026-12-14T18:00:00Z')]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.needs_me.default_sources(`*`, work_dir=None, board_only=False, outside=None)

The sources [`needs_me()`](#openloops.needs_me.needs_me) reads by default: reminders (the loops store), tasks
(the board’s `tasks.json`, else the open manual tasks), the pile (the board’s
`pile.json`, else the pile repository), sessions’ asks (`tools.asks`, when
this openloops has it), correspond’s unsent drafts that need the person
([`openloops.drafts`](openloops.drafts.html.md#module-openloops.drafts)), and the replies owed, asked for and awaited in acquaint’s
ledger ([`openloops.replies`](openloops.replies.html.md#module-openloops.replies)). Each reads files already on disk where it can.

`board_only`: for what is published (the board, the weekly page), the pile is read
only from `pile.json`, so a pile kept off the board stays off it, and an outside
source only when its setting says `"publish": true` ([`openloops.outside`](openloops.outside.html.md#module-openloops.outside); none
is read unless the settings name one). `outside`: what the settings’ sources gave,
when they were asked already.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`datetime`](https://docs.python.org/3/library/datetime.html#datetime.datetime)], [`Iterable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterable)[[`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]]]

### openloops.needs_me.icebox_rows(found)

The iceboxed issues whose revisit date has come (ADR-027), as rows to decide: thaw
it back into the lists, or close it. Pure.

```pycon
>>> [r["why"] for r in icebox_rows([{"ref": "o/r#1", "title": "t", "until": "2026-12-01", "due": True}])]
['iceboxed until 2026-12-01: thaw it or close it']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.needs_me.loop_rows(loops, now, `*`, rearm=Rearm(cap=2, daily_budget=3, morning='09:00', zone=None, fresh_for=datetime.timedelta(days=2), min_gap=datetime.timedelta(seconds=21600)))

Reminders that need you: past their deadline, came back unanswered, or still on
the In list (a capture or an agent’s proposal). Pure.

A loop that fired and will not push again (its re-arm cap spent, too old, #389) is an
escalation: nothing else will bring it back.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.needs_me.needs_me(`*`, sources=None, now=None, limit=None, tiers=('escalated', 'now', 'decide', 'fired', 'unblock', 'asks', 'task', 'capture'), places=None, everything=False)

Every source’s rows, ranked, with what each source did.

`places` (where the last triage sent each row) leaves out what is settled, counted in
`settled` by destination ([`settle()`](#openloops.needs_me.settle)). It is done before rows about one issue are
merged: a settled ask must not take its issue along. With `everything` they are listed
too, each with where it was sent in its `settled`.

Returns `{at, rows, total, shown, counts, settled, sources, listed, coming}`: `rows` the
ranked rows (the first `limit` when given), `counts` per tier over all of them,
`coming` the reminders still to come that a source gave besides (not counted),
`sources` per source `{ok, rows, error}`, and `listed` false when a source
failed (its rows are missing, so a short list is not “nothing needs you”). A source
that is `not installed` does not make `listed` false.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.needs_me.pile_rows(items, now, `*`, repo=None, stale_after=datetime.timedelta(days=3))

Open captures on the pile (`pile.json`’s items, or [`openloops.pile.items()`](openloops.pile.html.md#openloops.pile.items)):
each is a capture to sort, and one older than `stale_after` rises to medium. Pure.

A row links to its issue only when the item carries a `url`: the board’s
`pile.json` carries none, on purpose (ADR-022), and none is made up from `repo`.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.needs_me.rank(rows, `*`, tiers=('escalated', 'now', 'decide', 'fired', 'unblock', 'asks', 'task', 'capture'))

The rows in order, an issue named by two rows kept once (in its higher tier), each
numbered `rank` from 1. Pure.

A row with a tier not in `tiers` goes last, never dropped. Rows merge on an issue
(`issue`, else `ref`) only across sources: two asks about one issue stay two rows,
and the merged row keeps the others’ title and why under `merged`.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.needs_me.render_text(data, `*`, limit=10)

Plain text of a [`needs_me()`](#openloops.needs_me.needs_me) result or a [`review_packet()`](#openloops.needs_me.review_packet), for a terminal.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.needs_me.review_packet(`*`, needs=None, review=None, now=None, limit=None, board_only=True, outside=None)

The weekly review: what needs you ([`needs_me()`](#openloops.needs_me.needs_me)) and the method’s review of the
reminders ([`openloops.remind.review()`](openloops.remind.html.md#openloops.remind.review): In to clarify, Waiting For to chase,
Someday to keep or drop), in one record. `needs` and `review` are the seams;
`board_only` as in [`default_sources()`](#openloops.needs_me.default_sources); `outside`, what
[`openloops.outside.gather()`](openloops.outside.html.md#openloops.outside.gather) gave, when `needs` was made from it.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.needs_me.scrubbed(data)

`data` (a [`needs_me()`](#openloops.needs_me.needs_me) result or a [`review_packet()`](#openloops.needs_me.review_packet)) as it may leave the
machine: every text through [`openloops.egress.scrub()`](openloops.egress.html.md#openloops.egress.scrub), a row holding a
credential held back and counted in `held`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### openloops.needs_me.settle(rows, places)

*rows* as `(kept, settled)`: a settled one says where a triage sent it, in its own
`settled`. Pure.

*places* gives a row id its place ([`openloops.triage_places`](openloops.triage_places.html.md#module-openloops.triage_places)); a row without one,
or that says something else than when it was judged, stays as it is. Of what the person
is to see, one judged `now` has its own tier, below what is past due, and the judged
urgency sets the severity of the others, but never lowers a `high` one. A judged
importance counts too: `high` makes the row high within its tier, and another one
replaces what the task’s own `Impact` word gave it, which was a guess made when it was
filed. Never settled: a reminder, which the person set; anything past due; the person’s own step
when it is urgent; a duplicate when the item it repeats is not among *rows* or, for an
urgent one, not among those kept.

```pycon
>>> from openloops.triage_places import print_of
>>> rows = [{'id': i, 'source': 'tasks', 'tier': 'task'} for i in 'abc']
>>> place = lambda i, **k: {'item': i, 'print': print_of(rows[0]), **k}
>>> kept, settled = settle(rows, {'a': place('a', to='agent'),
...                               'b': place('b', to='owner', urgency='now')})
>>> [(r['id'], r['tier']) for r in kept], [(r['id'], r['settled']) for r in settled]
([('b', 'now'), ('c', 'task')], [('a', 'agent')])
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]], [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]]

### openloops.needs_me.settled_text(needs)

One line on what a triage left out of the list, `""` when nothing.

```pycon
>>> settled_text({'settled': {'agent': 2, 'own-steps': 30}})
'Not shown, sorted by a triage: 30 your own steps that can wait, 2 for agents'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.needs_me.task_rows(tasks, now, `*`, stale_after=datetime.timedelta(days=14))

The board’s task records (`tasks.json`, [`openloops.tasks.Task`](openloops.tasks.html.md#openloops.tasks.Task)) as rows.

Left out: what the board leaves out (`not-for-user`, `likely-done`, `stale`) and
what waits on another open issue (`blocked_by`). One past its `due` is
`escalated`. A decision is `decide`; a manual
task that frees other issues is `unblock`; any other manual task is `task`, and
says when it was last checked. Pure.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.needs_me.weekly_sources(\*\*kwargs)

[`default_sources()`](#openloops.needs_me.default_sources), and the icebox’s due revisits, which only the weekly pass
brings back (ADR-027).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`datetime`](https://docs.python.org/3/library/datetime.html#datetime.datetime)], [`Iterable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterable)[[`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]]]

### openloops.needs_me.write_board(board_dir, data)

Write `data` (a [`needs_me()`](#openloops.needs_me.needs_me) result, or a [`review_packet()`](#openloops.needs_me.review_packet)) as the
board’s `needs-me.json`, atomically, mode 0644 like the board’s other files (the
publisher keeps modes, and the host’s web server reads it).

Every text goes through [`openloops.egress.scrub()`](openloops.egress.html.md#openloops.egress.scrub) (the board is published to a
host): home paths are rewritten, and a row that looks like it holds a credential is
left out and counted in `held` rather than published.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)
