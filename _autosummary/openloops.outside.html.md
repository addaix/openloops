# openloops.outside

Loops kept somewhere else: what the person waits on other people for (#344, ADR-031).

A question, a data request or a check put to someone is open until **they** answer. It
lives in a register outside openloops (issues of a repository shared with them, a form’s
answers). A *source* hands openloops the records and keeps the register out of it: a
callable that returns rows

```default
{"id": "ADA-12", "title": "Which export has the trip dates?",
 "state": "open",               # they owe an answer; "answered": it is your move
 "waiting_on": "ada-lovelace", "since": "2026-12-01T09:00:00Z", "due": "2026-12-15",
 "url": "https://example.com/12", "source": {"kind": "ask", "ref": "..."}}
```

An open row reads as a Waiting For item with its person, an answered one as a next action.
Nothing is stored and nothing is written: a loop is gone when its source stops returning
it, and is closed or chased where it is kept. An answer’s text is never part of a row.

**None is read by default.** The settings file names each one, as a JSON file or as a
command that prints the rows

```default
{"loops": {"sources": [
    {"name": "asks", "command": "my-asks --json"},
    {"name": "form", "file": "~/answers.json", "publish": true}]}}
```

`publish` also puts them on the board and in the delivered weekly page; without it they
stay on this machine. A row is data that others may have written: it is shown, one line,
with control characters spelled out, and never followed.

```pycon
>>> from datetime import datetime, timezone
>>> now = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
>>> rows = [{"id": "A-1", "title": "Which export?", "state": "open", "waiting_on": "ada",
...          "since": "2026-12-01T09:00:00Z", "due": "2026-12-15"}, {"id": "A-2"}]
>>> found = gather({"asks": lambda: rows}, now=now)
>>> [(loop.id, loop.list, dict(loop.waiting)["on"]) for loop in found["loops"]]
[('asks:A-1', 'waiting', 'ada')]
>>> found["problems"]
['asks: 1 row could not be read (no title)']
```

### Module Attributes

| [`Source`](#openloops.outside.Source)      | no arguments, the rows.                                    |
|--------------------------------------------------------------|------------------------------------------------------------|
| [`MAX_BYTES`](#openloops.outside.MAX_BYTES)   | What one source may hand over; the rest is said, not read. |
| [`MAX_SECONDS`](#openloops.outside.MAX_SECONDS) | past it, the next one is not asked.                        |

### Functions

| [`command_source`](#openloops.outside.command_source)(command, \*[, timeout])          | The rows a command prints as a JSON list ([`openloops.owner_command`](openloops.owner_command.html.md#module-openloops.owner_command)).               |
|--------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`configured`](#openloops.outside.configured)(\*[, path, published_only, setting]) | The sources the settings file names under `loops.sources`, by name; `{}` when it names none.                                                                      |
| [`file_source`](#openloops.outside.file_source)(path)                               | The rows of a JSON file: a list, written by whatever keeps the register.                                                                                          |
| [`gather`](#openloops.outside.gather)([sources, now, published_only])          | Every source's rows as `loops`, the `sources` read, by name, and the `problems`: a setting or a source that failed, a row that could not be read.                 |
| [`is_set`](#openloops.outside.is_set)(\*[, published_only])                    | Whether the settings name a source, or say something of one that cannot be read.                                                                                  |
| [`to_loop`](#openloops.outside.to_loop)(row, \*, name, now)                     | One row of the source *name* as a loop, never stored: Waiting For while they owe an answer, a next action once they answered.                                     |
| [`waiting_rows`](#openloops.outside.waiting_rows)(found, \*, now)                    | What other people still owe, as flat rows, the longest wait first: `id`, `title`, `on`, `days` (`None` when it is not known since when), `due`, `overdue`, `url`. |

### openloops.outside.MAX_BYTES *= 1048576*

What one source may hand over; the rest is said, not read.

### openloops.outside.MAX_SECONDS *= 60.0*

past it, the next one is not asked.

* **Type:**
  Seconds for all the sources together

### openloops.outside.Source

no arguments, the rows.
Called with nothing, or with what is asked (a record), which a command gets as JSON on its
standard input and may use to say less; the reader still judges every row.

* **Type:**
  A source of outside loops

alias of [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[…], [`Iterable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterable)[[`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]]

### openloops.outside.command_source(command, `*`, timeout=20.0)

The rows a command prints as a JSON list ([`openloops.owner_command`](openloops.owner_command.html.md#module-openloops.owner_command)).

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis), [`Iterable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterable)[[`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]]

### openloops.outside.configured(`*`, path=None, published_only=False, setting=('loops', 'sources'))

The sources the settings file names under `loops.sources`, by name; `{}` when
it names none. `published_only`: those that say `"publish": true`, the others not
even judged. A setting that cannot be read is a `ValueError` that says why; with
`published_only` it says nothing of a file that is no JSON but that. `setting`:
another `(section, key)` of the file that names sources the same way.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis), [`Iterable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterable)[[`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]]]

### openloops.outside.file_source(path)

The rows of a JSON file: a list, written by whatever keeps the register.

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis), [`Iterable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterable)[[`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]]

### openloops.outside.gather(sources=None, `*`, now=None, published_only=False)

Every source’s rows as `loops`, the `sources` read, by name, and the
`problems`: a setting or a source that failed, a row that could not be read. None
of them stops the others. `None`: the settings’ sources ([`configured()`](#openloops.outside.configured)).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.outside.is_set(`*`, published_only=False)

Whether the settings name a source, or say something of one that cannot be read.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### openloops.outside.to_loop(row, `*`, name, now)

One row of the source *name* as a loop, never stored: Waiting For while they owe an
answer, a next action once they answered. `ValueError` says what is wrong with it.

* **Return type:**
  [`Loop`](openloops.loops.html.md#openloops.loops.Loop)

### openloops.outside.waiting_rows(found, `*`, now)

What other people still owe, as flat rows, the longest wait first: `id`, `title`,
`on`, `days` (`None` when it is not known since when), `due`, `overdue`,
`url`.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]
