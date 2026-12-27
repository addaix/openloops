# openloops.triage_copy

The triage record, copied to another machine by the pass that already runs (ADR-033).

The settings file can name one command of the owner’s, `{"triage": {"copy": ["ssh", "other",
"ol", "triage-import", "-"]}}` (none by default). [`copy()`](#openloops.triage_copy.copy) starts it, at most once a day
and only when the record, or the command, changed since, with every line of [`openloops.triage.export_rows()`](openloops.triage.html.md#openloops.triage.export_rows)
on its input. One machine writes and the other reads: nothing is ever fetched back.

### Module Attributes

| [`DFLT_EVERY`](#openloops.triage_copy.DFLT_EVERY)   | How often the record is copied, at most.   |
|---------------------------------------------------------------|--------------------------------------------|
| [`DFLT_TIMEOUT`](#openloops.triage_copy.DFLT_TIMEOUT) | it reads a whole record over a network.    |

### Functions

| [`command`](#openloops.triage_copy.command)(\*[, path])                             | The words of `triage.copy` in the settings file, `[]` when it names none.       |
|--------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------|
| [`copy`](#openloops.triage_copy.copy)(store, \*, words, kept[, now, every, ...]) | Give *words* the lines of *store* when a copy is due.                           |
| [`copies_store`](#openloops.triage_copy.copies_store)([rootdir])                         | `<data dir>/triage-copies/`: when the record was last copied, and what it held. |

### openloops.triage_copy.DFLT_EVERY *= datetime.timedelta(days=1)*

How often the record is copied, at most.

### openloops.triage_copy.DFLT_TIMEOUT *= 120.0*

it reads a whole record over a network.

* **Type:**
  Seconds the command has

### openloops.triage_copy.command(`*`, path=None)

The words of `triage.copy` in the settings file, `[]` when it names none. A
setting that cannot be read is a `ValueError` that says why.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.triage_copy.copies_store(rootdir=None)

`<data dir>/triage-copies/`: when the record was last copied, and what it held.

* **Return type:**
  [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.triage_copy.copy(store, \*, words, kept, now=None, every=datetime.timedelta(days=1), timeout=120.0, run=<function hear>)

Give *words* the lines of *store* when a copy is due. Returns `"copied"`, `""`
when none was due or there is nothing to copy, or what went wrong: a copy that failed is
due again at the next pass. The command says by its exit status that it kept the lines;
one that stops reading them is a failure too.

```pycon
>>> from datetime import datetime, timezone
>>> kept, now = {}, datetime(2026, 12, 1, tzinfo=timezone.utc)
>>> given = lambda words, text, timeout: Heard()
>>> line = dict(id='a/b#1', dim='stale', value='no', by='p', at='2026-12-01T09:00:00Z',
...             rule=1, print='changed', why='', detail='', again='', model='', brief=0)
>>> store = {'github/a/b/1.json': json.dumps({'id': 'a/b#1', 'rows': [line]})}
>>> [copy(store, words=['x'], kept=kept, now=now, run=given) for _ in range(2)]
['copied', '']
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
