# openloops.triage_places

Where the last full triage sent each row of Needs me (ADR-033, ADR-026).

[`openloops.needs_me`](openloops.needs_me.html.md#module-openloops.needs_me) reads no network, so it cannot tell whether an issue changed since
it was judged. A full triage can: it reads every item, and [`keep()`](#openloops.triage_places.keep) writes where each one
goes, by row id, in one file per board. [`recent()`](#openloops.triage_places.recent) gives that back while it is fresh. An
older one is not used, and that is said: a list that is too long is better than one that
hides a change. What this machine can see by itself is looked at every time: a place holds
the [`print_of()`](#openloops.triage_places.print_of) its row, and is not used for a row that says something else now.

### Module Attributes

| [`DFLT_MAX_AGE`](#openloops.triage_places.DFLT_MAX_AGE)   | How old the last full triage may be before its places are not used.   |
|-----------------------------------------------------------------|-----------------------------------------------------------------------|

### Functions

| [`drop`](#openloops.triage_places.drop)(board, \*, store)                     | Remove the last pass of *board*, so that nothing is left out by it.                                                                                                                                    |
|---------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`forget`](#openloops.triage_places.forget)(items, \*, store)                   | Drop the places of *items* on every board: judged anew, they are listed until the next full triage.                                                                                                    |
| [`judged_tasks`](#openloops.triage_places.judged_tasks)(places)                       | What was judged of each task, by its id, for its card on the board: `{to, why, passes}`, a pass being `{by, at, says: [[dimension, value, why, detail]]}`, newest first.                               |
| [`keep`](#openloops.triage_places.keep)(places, \*, board, store, at[, note]) | Keep the *places* of the rows of *board*, read at *at* (before the first item was read).                                                                                                               |
| [`place_of`](#openloops.triage_places.place_of)(row, \*, item, sorted_[, told])   | The place of *row*, which is about *item*, from what [`openloops.triage.sort_out()`](openloops.triage.html.md#openloops.triage.sort_out) says of that item.                         |
| [`places_store`](#openloops.triage_places.places_store)([rootdir])                    | `<data dir>/triage-places/`: one file per board, written over by each full triage.                                                                                                                     |
| [`print_of`](#openloops.triage_places.print_of)(row)                              | A short digest of what *row* says, the same from one hour to the next.                                                                                                                                 |
| [`recent`](#openloops.triage_places.recent)(store, \*, board[, now, max_age])   | The places of the last full triage of *board*, and a note: why they are not used, or what that pass could not do.                                                                                      |
| [`writing`](#openloops.triage_places.writing)(store, \*[, patience])             | Hold the *store* while its files are changed, waiting up to *patience* seconds: an import made during a pass must not have its [`forget()`](#openloops.triage_places.forget) written over. |

### openloops.triage_places.DFLT_MAX_AGE *= datetime.timedelta(seconds=21600)*

How old the last full triage may be before its places are not used.

### openloops.triage_places.drop(board, `*`, store)

Remove the last pass of *board*, so that nothing is left out by it.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.triage_places.forget(items, `*`, store)

Drop the places of *items* on every board: judged anew, they are listed until the
next full triage. A file that cannot be read is left alone: it is not used either.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.triage_places.judged_tasks(places)

What was judged of each task, by its id, for its card on the board: `{to, why,
passes}`, a pass being `{by, at, says: [[dimension, value, why, detail]]}`, newest first.

```pycon
>>> line = dict(dim='stale', value='no', why='asked', detail='', by='p', at='2026-12-01T09:00:00Z', left='')
>>> found = judged_tasks({'tasks:a/b#1': {'to': 'agent', 'why': 'w', 'told': [line]}})
>>> found['a/b#1']['passes']
[{'by': 'p', 'at': '2026-12-01T09:00:00Z', 'says': [['stale', 'no', 'asked', '']]}]
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.triage_places.keep(places, `*`, board, store, at, note='')

Keep the *places* of the rows of *board*, read at *at* (before the first item was
read). *note*: what the pass could not do, for whoever shows the list.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.triage_places.place_of(row, `*`, item, sorted_, told=())

The place of *row*, which is about *item*, from what
[`openloops.triage.sort_out()`](openloops.triage.html.md#openloops.triage.sort_out) says of that item. `repeats` names the item it is a
duplicate of, when that is why it goes to the closing list; `told`, what was judged
of it (`openloops.triage.told()`).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.triage_places.places_store(rootdir=None)

`<data dir>/triage-places/`: one file per board, written over by each full triage.

* **Return type:**
  [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.triage_places.print_of(row)

A short digest of what *row* says, the same from one hour to the next.

```pycon
>>> row = {'title': 'Pick a name', 'kind': 'ask', 'says': '1f', 'why': 'asked today'}
>>> print_of(row) == print_of({**row, 'why': 'asked 2 days ago'})
True
>>> print_of(row) == print_of({**row, 'says': '2e'})
False
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.triage_places.recent(store, `*`, board, now=None, max_age=datetime.timedelta(seconds=21600))

The places of the last full triage of *board*, and a note: why they are not used, or
what that pass could not do. No places and `""` when there never was one.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.triage_places.writing(store, `*`, patience=10)

Hold the *store* while its files are changed, waiting up to *patience* seconds: an
import made during a pass must not have its [`forget()`](#openloops.triage_places.forget) written over.
