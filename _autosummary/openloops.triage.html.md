# openloops.triage

A triage that remembers: what was judged about each open item, by whom, and when (ADR-033).

A **judgement** is one line about one item and one **dimension** (urgency, importance, a
safe default, …): its value, the reason in a few words, the pass that made it, the version
of the dimension’s rule, when the item was read, and a **fingerprint** of the item as it
stood then. Lines are only ever added; the newest one of a dimension counts.

So a later pass knows what is left ([`due()`](#openloops.triage.due)): a dimension never judged on an item, judged
by an older rule, judged before the item changed, or whose `again` date has come. A new
dimension is due on every item, alone. Nothing else is judged again.

[`reach()`](#openloops.triage.reach) says where an item goes from its judgements: to the person, to the closing
list, to agents, to the person’s own steps (by hand, and it can wait), or `unsorted` when
something it needs is not judged. The dimensions, their
values, that rule and its error costs are data: `openloops/data/triage.json`.

No model is called here: [`batches()`](#openloops.triage.batches) writes what is left as files that a session hands
to readers, and [`import_rows()`](#openloops.triage.import_rows) takes their answers. Pure: the items come from
[`openloops.triage_items`](openloops.triage_items.html.md#module-openloops.triage_items), and the caller passes the store.

```pycon
>>> rules = load_rules()
>>> item = {'id': 'acme/widget#7', 'title': 'Pick a colour', 'body': 'Red or blue?'}
>>> store = {}
>>> line = {'id': 'acme/widget#7', 'dim': 'urgency', 'value': 'later', 'why': 'no date',
...         'by': 'first pass', 'rule': 1, 'at': '2026-12-27T10:00:00Z'}
>>> import_rows([line], store=store, items=[item], rules=rules)['added']
1
>>> [d['dim'] for d in due([item], store, rules=rules)[0]['due']][:2]
['importance', 'safe_default']
>>> changed = {**item, 'body': 'Red, blue or green?'}
>>> due([changed], store, rules=rules, dims=['urgency'])[0]['due']
[{'dim': 'urgency', 'reason': 'changed'}]
```

### Module Attributes

| [`ROW_FIELDS`](#openloops.triage.ROW_FIELDS)   | who judged and from which instructions, `""` and `0` when a line was not made from a batch.   |
|---------------------------------------------------------------|-----------------------------------------------------------------------------------------------|
| [`UNSURE`](#openloops.triage.UNSURE)       | judged, and not settled.                                                                      |
| [`OWNER`](#openloops.triage.OWNER)        | Who a judgement is by when the person made it.                                                |
| [`MARKER`](#openloops.triage.MARKER)       | The mark a triage's own comment on an issue ends with.                                        |
| [`OWN_MARKS`](#openloops.triage.OWN_MARKS)    | The marked comments that say nothing new of the item.                                         |

### Functions

| [`answers`](#openloops.triage.answers)(rows, batch, \*, by[, model])              | A reader's answers to *batch* as judgements by the pass *by* (and its *model*), with the batch's own time, rule and brief versions and fingerprints: `(rows, refused)`.                                                                                                                                                  |
|-----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`batches`](#openloops.triage.batches)(left, \*[, size, rules, now])              | What is left as batches for readers: each `{brief, dimensions, read_at, items}`, an item carrying its text and only the dimensions due on it (`judge`).                                                                                                                                                                  |
| [`due`](#openloops.triage.due)(items, store, \*[, dims, rules, login, today]) | What is left to judge: for each item, the dimensions (of *dims*, by default all) that were `never` judged, were judged before the item `changed`, by another version of the `rule`, or whose `again` `date` has come.                                                                                                    |
| [`export_rows`](#openloops.triage.export_rows)(store)                                 | Every line kept, oldest first, and the files that could not be read: another machine's [`import_rows()`](#openloops.triage.import_rows) takes them all.                                                                                                                                                    |
| [`fingerprint`](#openloops.triage.fingerprint)(item, \*[, at, login])                 | A short name for what *item* says: its title, body and comments.                                                                                                                                                                                                                                                         |
| [`holding`](#openloops.triage.holding)(rows, \*, print_, spec, today)             | The line that counts among *rows*, all of one item and dimension: read when the item said what it says now (*print_*), by today's rule.                                                                                                                                                                                  |
| [`import_rows`](#openloops.triage.import_rows)(rows, \*, store[, items, login, ...])  | Add judgements to *store*: a line it already has is left alone, none is ever replaced.                                                                                                                                                                                                                                   |
| [`is_issue`](#openloops.triage.is_issue)(ident)                                    | Whether *ident* is an issue or pull request (`owner/repo#N`).                                                                                                                                                                                                                                                            |
| [`item_id`](#openloops.triage.item_id)(ident)                                     | The one name of an item, from any way of naming it: an issue by reference or address (a task's row is its issue), a reminder or an ask by its row's id in Needs me.                                                                                                                                                      |
| [`judgement`](#openloops.triage.judgement)(row, \*, rules[, history])               | *row* checked and in its stored shape; `ValueError` says what is wrong with it.                                                                                                                                                                                                                                          |
| [`key_of`](#openloops.triage.key_of)(ident)                                      | The store key of an item: readable for an issue, a hash for anything else.                                                                                                                                                                                                                                               |
| [`load_dims`](#openloops.triage.load_dims)(rules[, dims])                           | The names in *dims* (all when none), each one of the rules'; else `ValueError`.                                                                                                                                                                                                                                          |
| [`load_rules`](#openloops.triage.load_rules)()                                       | The dimensions, the readers' brief, the reach rule and its costs (`data/triage.json`).                                                                                                                                                                                                                                   |
| [`parse_rows`](#openloops.triage.parse_rows)(text)                                   | JSON lines, or one JSON array, as a list; `ValueError` names the line that is neither.                                                                                                                                                                                                                                   |
| [`reach`](#openloops.triage.reach)(judged, \*[, rules, kept])                   | Where an item goes: `{to, why}` (and `repeats`, the item it is a duplicate of, when that is why) with `to` one of `owner`, `close`, `agent`, `own-steps` (only the person can do it, by hand, and it can wait) or `unsorted`, when a dimension the rule needs is missing from *judged* (pass only the lines that count). |
| [`sort_out`](#openloops.triage.sort_out)(entries, \*[, rules])                     | Each of [`due()`](#openloops.triage.due)'s entries (made with every dimension) with `to` and `why` ([`reach()`](#openloops.triage.reach)).                                                                                                                                     |
| [`triage_store`](#openloops.triage.triage_store)([rootdir])                            | Where judgements live: `<data dir>/triage/`, one JSON file per item.                                                                                                                                                                                                                                                     |

### Exceptions

| [`Changed`](#openloops.triage.Changed)   | The item was edited after the time it is said to have been read.   |
|------------------------------------------------------------|--------------------------------------------------------------------|

### *exception* openloops.triage.Changed

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

The item was edited after the time it is said to have been read.

### openloops.triage.MARKER *= 'openloops-triage'*

The mark a triage’s own comment on an issue ends with.

### openloops.triage.OWNER *= 'owner'*

Who a judgement is by when the person made it.

### openloops.triage.OWN_MARKS *= ('openloops-triage', 'openloops-icebox', 'crowsnest-claim')*

The marked comments that say nothing new of the item. A check is one only while it finds
the task still needed (`_own_mark()`). Every other marked comment is news: a recorded
decision, a run that failed, a capture that came back.

### openloops.triage.ROW_FIELDS *= ('id', 'dim', 'value', 'why', 'detail', 'by', 'model', 'brief', 'rule', 'at', 'again', 'print')*

who judged and
from which instructions, `""` and `0` when a line was not made from a batch.

* **Type:**
  Every key of a judgement, in order. `model` and `brief` (its version)

### openloops.triage.UNSURE *= 'unsure'*

judged, and not settled.

* **Type:**
  What any dimension may also be

### openloops.triage.answers(rows, batch, `*`, by, model='')

A reader’s answers to *batch* as judgements by the pass *by* (and its *model*), with
the batch’s own time, rule and brief versions and fingerprints: `(rows, refused)`.

Refused: an answer to what the batch did not ask; and “no guard” or “a safe default” for
an item that was cut, unless the reader says it read the whole. A pass never speaks as
the person: *by* cannot be [`OWNER`](#openloops.triage.OWNER).

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]], [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]]

### openloops.triage.batches(left, `*`, size=25, rules=None, now=None)

What is left as batches for readers: each `{brief, dimensions, read_at, items}`,
an item carrying its text and only the dimensions due on it (`judge`).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.triage.due(items, store, `*`, dims=None, rules=None, login='', today=None)

What is left to judge: for each item, the dimensions (of *dims*, by default all) that
were `never` judged, were judged before the item `changed`, by another version of the
`rule`, or whose `again` `date` has come.

Returns `{item, print, due: [{dim, reason}], held: {dim: line}, problem}` for every
item given, in order; `held` has the lines that count ([`holding()`](#openloops.triage.holding)), and `due`
is empty when nothing is left. `problem`: its record cannot be read
(nothing is asked for it, since no answer could be kept).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.triage.export_rows(store)

Every line kept, oldest first, and the files that could not be read: another
machine’s [`import_rows()`](#openloops.triage.import_rows) takes them all.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]], [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### openloops.triage.fingerprint(item, `*`, at=None, login='')

A short name for what *item* says: its title, body and comments.

*item* is `{id?, title, body?, comments?: [{login, body, created_at, edited_at?}],
edited_at?, facts?: [text]}`. Left out: what tools add to a body (the `Run it` section
they write, their hidden lines, spacing) and *login*’s own comments that say nothing new
([`OWN_MARKS`](#openloops.triage.OWN_MARKS)).

With *at*, the item as it stood then: later comments are left out, and
[`Changed`](#openloops.triage.Changed) is raised when its title, its body or a comment it had was edited since.

```pycon
>>> a = {'title': 'T', 'body': 'x', 'comments': []}
>>> note = {'login': 'me', 'created_at': '2026-12-27T10:00:00Z',
...         'body': 'Sorted.\n\n<!-- openloops-triage {} -->'}
>>> fingerprint(a) == fingerprint({**a, 'comments': [note]}, login='me')
True
>>> fingerprint(a) == fingerprint({**a, 'comments': [note]}, login='someone-else')
False
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.triage.holding(rows, `*`, print_, spec, today)

The line that counts among *rows*, all of one item and dimension: read when the item
said what it says now (*print_*), by today’s rule. The person’s own word comes before any
pass’s; then the newest; and of two read at the same time, the more cautious.

When that line’s `again` day has come, only what was read since that day still counts.
It depends on the lines alone, not on their order, so every machine with the same lines
picks the same one. (That day is the machine’s own: for a line read within hours of its
start, two time zones can differ, and one of them asks once more.)

```pycon
>>> spec = {'rule': 1, 'cautious': ['now', 'later']}
>>> r = {'rule': 1, 'print': 'p', 'again': ''}
>>> rows = [{**r, 'by': 'owner', 'value': 'now', 'at': '2026-12-01T09:00:00Z'},
...         {**r, 'by': 'pass', 'value': 'later', 'at': '2026-12-02T09:00:00Z'}]
>>> holding(rows, print_='p', spec=spec, today=date(2026, 12, 3))['value']
'now'
>>> holding(rows, print_='q', spec=spec, today=date(2026, 12, 3))
```

* **Return type:**
  [`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.triage.import_rows(rows, `*`, store, items=(), login='', rules=None, now=None, dry_run=False)

Add judgements to *store*: a line it already has is left alone, none is ever replaced.

A line with no `print` gets the one its item (among *items*) had at the line’s `at`;
an item changed since then gives a line that is due again at once (counted in
`changed`). Refused: a line whose item is not given, since nothing could tell later
whether it still holds; one read in the future; one whose record cannot be read.

Returns `{added, already, changed, refused: [{line, id, dim, reason}]}`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.triage.is_issue(ident)

Whether *ident* is an issue or pull request (`owner/repo#N`).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### openloops.triage.item_id(ident)

The one name of an item, from any way of naming it: an issue by reference or address
(a task’s row is its issue), a reminder or an ask by its row’s id in Needs me.

```pycon
>>> item_id('tasks:acme/widget#07'), item_id('https://github.com/acme/widget/pull/7')
('acme/widget#7', 'acme/widget#7')
>>> item_id('acme/widget/7'), item_id('loops:loop-1')
('acme/widget#7', 'loops:loop-1')
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.triage.judgement(row, `*`, rules, history=False)

*row* checked and in its stored shape; `ValueError` says what is wrong with it.
With *history* (a line that brings its own print), a dimension or a rule version these
rules do not have is taken as it is: another machine’s record merges whole.

```pycon
>>> ok = {'id': 'a/b#1', 'dim': 'guards', 'value': ['security', 'money'], 'by': 'p',
...       'rule': 1, 'at': '2026-12-27T10:00:00Z'}
>>> judgement(ok, rules=load_rules())['value']
['money', 'security']
>>> judgement({**ok, 'value': ['luck']}, rules=load_rules())
Traceback (most recent call last):
  ...
ValueError: guards: 'luck' is not one of money, privacy, security, deletion, messages
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.triage.key_of(ident)

The store key of an item: readable for an issue, a hash for anything else.

```pycon
>>> key_of('Acme/Widget#7')
'github/acme/widget/7.json'
>>> key_of('loops:loop-1').startswith('other/')
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.triage.load_dims(rules, dims=None)

The names in *dims* (all when none), each one of the rules’; else `ValueError`.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.triage.load_rules()

The dimensions, the readers’ brief, the reach rule and its costs (`data/triage.json`).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.triage.parse_rows(text)

JSON lines, or one JSON array, as a list; `ValueError` names the line that is neither.

```pycon
>>> parse_rows('{"id": "a"}\n\n{"id": "b"}\n') == parse_rows('[{"id": "a"}, {"id": "b"}]')
True
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.triage.reach(judged, `*`, rules=None, kept=None)

Where an item goes: `{to, why}` (and `repeats`, the item it is a duplicate of,
when that is why) with `to` one of `owner`, `close`, `agent`,
`own-steps` (only the person can do it, by hand, and it can wait) or `unsorted`, when
a dimension the rule needs is missing from *judged* (pass only the lines that count).
The first step of the rules’ `reach` that fits decides.

A duplicate is first sorted as if it were none. One the person would see (or do by
hand) is closed only when they see the item it repeats; any other, only when that item
stays on a list.
*kept* says where that item goes (`None`: not on the list, or a duplicate itself).

```pycon
>>> v = lambda **k: {d: {'value': x} for d, x in k.items()}
>>> calm = dict(duplicate_of='none', guards=[], stale='no', safe_default='yes',
...             without_owner='yes')
>>> reach(v(**calm))['to'], reach(v(**{**calm, 'guards': ['money']}))
('agent', {'to': 'owner', 'why': 'about money'})
>>> reach(v(**{**calm, 'stale': 'unsure', 'without_owner': 'no'}))
{'to': 'owner', 'why': 'not sure: stale'}
>>> reach(v(guards=[]))['to']
'unsorted'
>>> twin = v(**{**calm, 'duplicate_of': 'a/b#2'})
>>> reach(twin, kept='agent')['to'], reach(twin)['to'], reach(twin, kept='close')['to']
('close', 'owner', 'owner')
>>> reach({**twin, 'safe_default': {'value': 'no'}}, kept='agent')['to']
'owner'
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.triage.sort_out(entries, `*`, rules=None)

Each of [`due()`](#openloops.triage.due)’s entries (made with every dimension) with `to` and `why`
([`reach()`](#openloops.triage.reach)). Give it the whole list: a duplicate is judged with the item it repeats.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.triage.triage_store(rootdir=None)

Where judgements live: `<data dir>/triage/`, one JSON file per item.

* **Return type:**
  [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
