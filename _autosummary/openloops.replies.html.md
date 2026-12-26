# openloops.replies

Replies owed, questions asked and replies awaited, for [`openloops.needs_me`](openloops.needs_me.html.md#module-openloops.needs_me) (#447, ADR-032).

acquaint keeps a ledger of asks: who asked or promised what to whom, and who holds the next
move. An ask that is merely open is no news. It needs the person on a **symptom** only: a
date that binds whoever holds the move is past or near, or the wait has been longer than
usual. Three sources come from one reading of the ledger, and an ask is in one of them:
`owed` (the move is the person’s), `asked` (their request or question, with a date that
binds the other) and `awaited` (the rest of what others owe them).

The ledger is asked of the `acquaint` command each time and never copied. It holds private
words about other people, so the sources are for this machine: the board and the delivered
weekly page are made without them.

```pycon
>>> from datetime import datetime, timezone
>>> now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
>>> ask = {"id": "a1", "kind": "request", "from": "ada", "to": "me", "next": "me",
...        "state": "open", "phase": "requested", "ask": "Send the export",
...        "at": "2026-12-10T09:00:00+00:00"}
>>> dated = {**ask, "id": "a2", "respond_by": {"date": "2026-12-15", "basis": "stated"}}
>>> found = replies_report([("people/ada", ask), ("people/ada", dated)], now)
>>> [(row["ref"], row["tier"], row["why"]) for row in found["owed"]]
[('people/ada/a1', 'decide', 'ada has waited for your answer for 8 days'), ('people/ada/a2', 'escalated', 'you were to answer ada 2 days ago')]
```

### Module Attributes

| [`SOURCES`](#openloops.replies.SOURCES)      | The sources, in the order they are listed.                        |
|---------------------------------------------------------------|-------------------------------------------------------------------|
| [`DFLT_HORIZON`](#openloops.replies.DFLT_HORIZON) | A date this near is shown.                                        |
| [`DFLT_DELAY`](#openloops.replies.DFLT_DELAY)   | Business days without a word before an ask with no date is shown. |

### Functions

| [`read_ledgers`](#openloops.replies.read_ledgers)(now)                        | Every ask of this machine's ledger.                                                                                                                       |
|-------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`replies_report`](#openloops.replies.replies_report)(rows, now, \*[, horizon]) | The asks with a symptom: a list of rows for each of [`SOURCES`](#openloops.replies.SOURCES), and `bad`, how many asks could not be read. |
| [`reply_sources`](#openloops.replies.reply_sources)([read])                    | The three sources of [`openloops.needs_me.needs_me()`](openloops.needs_me.html.md#openloops.needs_me.needs_me), from one reading.        |

### Classes

| [`Ledgers`](#openloops.replies.Ledgers)([rows, problems])   | Every ask of every record, as `(record, row)`, and what could not be read.   |
|------------------------------------------------------------------------------|------------------------------------------------------------------------------|

### openloops.replies.DFLT_DELAY *= 3*

Business days without a word before an ask with no date is shown.

### openloops.replies.DFLT_HORIZON *= datetime.timedelta(days=1)*

A date this near is shown.

### *class* openloops.replies.Ledgers(rows=(), problems=())

Bases: [`NamedTuple`](https://docs.python.org/3/library/typing.html#typing.NamedTuple)

Every ask of every record, as `(record, row)`, and what could not be read.

#### problems *: [Sequence](https://docs.python.org/3/library/collections.abc.html#collections.abc.Sequence)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]*

Alias for field number 1

#### rows *: [Sequence](https://docs.python.org/3/library/collections.abc.html#collections.abc.Sequence)[[tuple](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [Any](https://docs.python.org/3/library/typing.html#typing.Any)]]]*

Alias for field number 0

### openloops.replies.SOURCES *= ('owed', 'asked', 'awaited')*

The sources, in the order they are listed.

### openloops.replies.read_ledgers(now)

Every ask of this machine’s ledger. Opens no message and asks no mailbox.

[`openloops.needs_me.SourceMissing`](openloops.needs_me.html.md#openloops.needs_me.SourceMissing) without acquaint or without records.

* **Return type:**
  [`Ledgers`](#openloops.replies.Ledgers)

### openloops.replies.replies_report(rows, now, `*`, horizon=datetime.timedelta(days=1))

The asks with a symptom: a list of rows for each of [`SOURCES`](#openloops.replies.SOURCES), and `bad`,
how many asks could not be read. *rows* are every ask, the settled ones too: they say
how long a reply usually takes. *now* carries the zone a bare date is read in. Pure.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.replies.reply_sources(read=<function read_ledgers>)

The three sources of [`openloops.needs_me.needs_me()`](openloops.needs_me.html.md#openloops.needs_me.needs_me), from one reading.

What could not be read is said by each: it may have belonged to any of them.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`datetime`](https://docs.python.org/3/library/datetime.html#datetime.datetime)], [`Iterable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterable)[[`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]]]
