# openloops.to_try

Built, to try: what was built for the person and not tried yet (ADR-034).

An agent that adds a feature without being asked to wait leaves something behind that is
no commitment: nobody owes anything, nothing is late, and yet it is lost when nobody says
it is there. Such a feature is a [`ToTry`](#openloops.to_try.ToTry): a name, what it is in one plain line, the
exact words or link to try it with, how to switch it off, when it was built and where it
came from. It is a sibling of the loop, in a store of its own, so by construction it is
never owed, never pushed, and never in `ol needs-me`, `ol review` or `ol loops`.

**It clears itself.** An item may name the features that show it was tried, as
`app/feature`. A *usage event* says one was used:

```default
{"at": "2026-12-31T15:02:11Z", "app": "notes", "feature": "share", "by": "person"}
```

`by` is who acted: `person`, `agent` or `program`. **Only what is surely a person’s use
counts as trying**, with a time that says its offset: an agent that runs the new command, to test it or for its own work, has tried it
for nobody. `n` (default 1) lets one row stand for several uses, as a daily total does.
Any other key is ignored, so this module cannot learn what was typed or read.

Where the events come from is a seam: `usage=` takes callables that return them, given what
is asked (`{"since", "features"}`, so that a source with a long log can say less). By
default they are the `to_try.usage` sources of the settings file, a command or a file
each ([`openloops.outside`](openloops.outside.html.md#module-openloops.outside) reads its own the same way), and none until one is named.
Without one, items are marked by hand. A source that fails is said and hides nothing.

```pycon
>>> from datetime import datetime, timezone
>>> now = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
>>> store = {}
>>> made = add("Share a note by link", what="A note can be opened by whoever has its link.",
...            how="Open a note and tap Share", off="nothing to switch off",
...            features=["notes/share"], built="2026-12-28", store=store, now=now)
>>> made["id"], made["state"]
('share-a-note-by-link', 'to-try')
>>> used = [{"at": "2026-12-30T09:00:00Z", "app": "notes", "feature": "share", "by": by}
...         for by in ("agent", "person")]
>>> [row] = refresh(store=store, usage={"here": lambda asked: used}, now=now)["items"]
>>> row["state"], row["tried"], row["uses"]["n"], row["other_uses"]
('tried', {'at': '2026-12-30T09:00:00Z', 'how': 'used'}, 1, 1)
```

### Module Attributes

| [`PERSON`](#openloops.to_try.PERSON)   | The one actor whose use counts as trying.               |
|-----------------------------------------------------------|---------------------------------------------------------|
| [`Usage`](#openloops.to_try.Usage)    | given `{"since": time, "features": [names]}`, the rows. |

### Functions

| [`add`](#openloops.to_try.add)(title, \*, what, how, off[, features, ...])   | Put one built feature on the list and return its row, with `made`.                                                                                                   |
|----------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`back`](#openloops.to_try.back)(ref, \*[, by, by_id, store, now])            | Put a tried or dropped item back on the list; only a use from now on clears it.                                                                                      |
| [`configured_usage`](#openloops.to_try.configured_usage)(\*[, path])                      | The sources of usage events the settings file names under `to_try.usage`, by name: a command that prints the events as a JSON list, or a file, each.                 |
| [`drop`](#openloops.to_try.drop)(ref, \*[, note, by, by_id, store, now])      | Take an item off the list untried: not wanted, or gone.                                                                                                              |
| [`find`](#openloops.to_try.find)(ref, items, \*[, among])                     | The one item *ref* names: its id, its title, or some words of its title.                                                                                             |
| [`import_rows`](#openloops.to_try.import_rows)(rows, \*[, by, store, now])           | [`add()`](#openloops.to_try.add) for each row, such as those `ol to-try --json-out` printed elsewhere, with what the row knows of being tried. |
| [`refresh`](#openloops.to_try.refresh)(\*[, store, usage, now])                  | Read the usage once, mark what was tried, and return `items` (every row, newest built first) and `problems`.                                                         |
| [`to_try_store`](#openloops.to_try.to_try_store)([rootdir, create])                   | The default store: one JSON file per item under `<data dir>/to-try/`.                                                                                                |
| [`tried`](#openloops.to_try.tried)(ref, \*[, note, by, by_id, store, now])     | The person says they tried it, and `note` what they thought of it.                                                                                                   |

### Classes

| [`ToTry`](#openloops.to_try.ToTry)(id, title, what, how, off, built, ...)   | One feature built and not tried yet.   |
|-------------------------------------------------------------------------------------------------|----------------------------------------|

### openloops.to_try.PERSON *= 'person'*

The one actor whose use counts as trying.

### *class* openloops.to_try.ToTry(id, title, what, how, off, built, count_from, state='to-try', features=(), link=None, source=None, tried=None, uses=None, other_uses=0, note=None, note_by=None, log=(), extra=dict())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One feature built and not tried yet. `count_from` is the moment from which uses
count: when it was built (the end of that day, when only a day is known), or when the
person put it back on the list.

#### as_dict()

The item as a JSON-ready dict.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### extra *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [Any](https://docs.python.org/3/library/typing.html#typing.Any)]*

kept and written back.

* **Type:**
  Keys a newer writer added that this version does not know

#### *classmethod* from_mapping(data)

Read a stored item. One of `_NOT_ONE` when it is not one.

* **Return type:**
  [`ToTry`](#openloops.to_try.ToTry)

#### other_uses *: [int](https://docs.python.org/3/builtins/functions.html#int)* *= 0*

an agent’s, a program’s, a daily total’s.

* **Type:**
  Uses that are not surely the person’s

#### tried *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [Any](https://docs.python.org/3/library/typing.html#typing.Any)] | [None](https://docs.python.org/3/builtins/constants.html#None)* *= None*

`how` is `used` (a usage event said so) or `said`, then
with `by`, who said it here: the person, or the agent they told.

* **Type:**
  `{at, how, by}`

#### uses *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [Any](https://docs.python.org/3/library/typing.html#typing.Any)] | [None](https://docs.python.org/3/builtins/constants.html#None)* *= None*

`{n, first, last}`.

* **Type:**
  The person’s uses since `count_from`

### openloops.to_try.Usage

given `{"since": time, "features": [names]}`, the rows. It may
return more than was asked.

* **Type:**
  A source of usage events

alias of [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]], [`Iterable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterable)[[`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]]

### openloops.to_try.add(title, `*`, what, how, off, features=None, link=None, source=None, built=None, replace_it=False, by='owner', store=None, now=None)

Put one built feature on the list and return its row, with `made`.

`what` it is, `how` to try it (the exact words, link or command) and how to switch
it `off` are asked for: an item without them cannot be tried, or not safely. The id
is made from the title. The same item twice is one item (`made` false); another one
under the same title is refused unless `replace_it`. A replaced item keeps what is
known of its use, unless it was `built` anew: then it is to try again.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.to_try.back(ref, `*`, by='owner', by_id=False, store=None, now=None)

Put a tried or dropped item back on the list; only a use from now on clears it.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.to_try.configured_usage(`*`, path=None)

The sources of usage events the settings file names under `to_try.usage`, by
name: a command that prints the events as a JSON list, or a file, each. `{}` when it
names none: items are then marked tried by hand.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]], [`Iterable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterable)[[`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]]]

### openloops.to_try.drop(ref, `*`, note=None, by='owner', by_id=False, store=None, now=None)

Take an item off the list untried: not wanted, or gone. [`back()`](#openloops.to_try.back) undoes it.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.to_try.find(ref, items, `*`, among=())

The one item *ref* names: its id, its title, or some words of its title. When the
words fit several, those whose state is in *among* go first. `KeyError` when it names
none, or several.

* **Return type:**
  [`ToTry`](#openloops.to_try.ToTry)

### openloops.to_try.import_rows(rows, `*`, by='owner', store=None, now=None)

[`add()`](#openloops.to_try.add) for each row, such as those `ol to-try --json-out` printed elsewhere,
with what the row knows of being tried. An item that is there already is left as it is.
`{added, there, problems}`; one bad row stops no other.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.to_try.refresh(`*`, store=None, usage=None, now=None)

Read the usage once, mark what was tried, and return `items` (every row, newest
built first) and `problems`. Only this list’s own records are written.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.to_try.to_try_store(rootdir=None, `*`, create=True)

The default store: one JSON file per item under `<data dir>/to-try/`. Any
`MutableMapping[str, str]` works in its place. With `create=False` one that does
not exist yet is an empty `dict`, and a read makes no folder.

* **Return type:**
  [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.to_try.tried(ref, `*`, note=None, by='owner', by_id=False, store=None, now=None)

The person says they tried it, and `note` what they thought of it. `by` is who
passes that on. An item marked already keeps its date and takes the note. `by_id`
takes *ref* as an id and nothing else: for a caller that must never guess the item.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]
