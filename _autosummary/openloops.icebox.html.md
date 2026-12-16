# openloops.icebox

The icebox (ADR-027): an issue put off on purpose, kept open, out of every list until
its revisit date.

An iceboxed issue is neither closed (nothing of it is lost: its body, comments and links
stay) nor an open loop: `ol owed`, the board and Needs me leave it out (`ol blocked`
still shows it, and the sweep does not close it). Pull requests are not iceboxed. Two
facts make it, both on GitHub, so every reader of labels can honour it without openloops:

- the `icebox` label, the filter (`-label:icebox` in any search);
- the revisit date, in a hidden marker on the last line of the person’s own comment
  (`<!-- openloops-icebox {"v": 1, "until": "2027-03-01", "at": ...} -->`), the newest
  one winning. A thaw posts a marker with `"thawed": true` and removes the label.

The weekly review lists the iceboxed issues whose date has come ([`iceboxed()`](#openloops.icebox.iceboxed) with
`due_only`): each is thawed (back in the lists) or closed. The writer is
[`openloops.closer.icebox_issue()`](openloops.closer.html.md#openloops.closer.icebox_issue); this module only reads and formats. Pure apart
from [`read_marks()`](#openloops.icebox.read_marks) and [`iceboxed()`](#openloops.icebox.iceboxed), which reach `gh` through a `gh=` seam.

### Module Attributes

| [`ICEBOX_LABEL`](#openloops.icebox.ICEBOX_LABEL)   | The label that keeps an open issue out of every list.   |
|-----------------------------------------------------------------|---------------------------------------------------------|
| [`DFLT_FOR`](#openloops.icebox.DFLT_FOR)       | How long an issue stays iceboxed when no date is given. |

### Functions

| [`is_iceboxed`](#openloops.icebox.is_iceboxed)(labels)                           | Whether a label list (names, or `{name: ...}` as `gh` returns them) has `icebox`.                                                                                                                                  |
|------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`parse_until`](#openloops.icebox.parse_until)(text, \*, today)                  | A revisit date from `2027-03-01`, `90d`, `6w`, `3m` or `1y` (none: in 90 days).                                                                                                                                    |
| [`marker`](#openloops.icebox.marker)(\*, until, at[, thawed])               | The hidden last line of an icebox (or thaw) comment.                                                                                                                                                               |
| [`parse_marker`](#openloops.icebox.parse_marker)(line)                            | `{until, at, thawed}` from a marker line, or `None` for anything else.                                                                                                                                             |
| [`newest`](#openloops.icebox.newest)(marks)                                 | The newest of `marks`: the last in GitHub's comment order (as [`read_marks()`](#openloops.icebox.read_marks) returns them), never by the time a marker claims, which another machine's clock wrote. |
| [`read_marks`](#openloops.icebox.read_marks)(ref, \*, login[, gh])              | The icebox markers in `login`'s own comments on `ref`, in comment order.                                                                                                                                           |
| [`iceboxed`](#openloops.icebox.iceboxed)(owners, \*, login[, gh, today, ...]) | The open issues with the `icebox` label across `owners`, each with its revisit date and whether it is due (`until` reached, or no dated marker of the person's own), soonest first.                                |
| [`local_today`](#openloops.icebox.local_today)()                                 | Today on this machine's clock: the day a person means by "today".                                                                                                                                                  |

### openloops.icebox.DFLT_FOR *= datetime.timedelta(days=90)*

How long an issue stays iceboxed when no date is given.

### openloops.icebox.ICEBOX_LABEL *= 'icebox'*

The label that keeps an open issue out of every list.

### openloops.icebox.iceboxed(owners, `*`, login, gh=None, today=None, due_only=False, exclude_repos=(), limit=300)

The open issues with the `icebox` label across `owners`, each with its revisit
date and whether it is due (`until` reached, or no dated marker of the person’s
own), soonest first. `exclude_repos`: owner/name globs left out, as the board
leaves them out. An owner with `limit` or more is reported in `errors`: the list
is then partial, never shown as whole.

Returns `{rows, errors}`; a row is `{ref, url, title, until, due, marked}`
(`marked`: a dated comment of the person’s own exists; without one, someone may
have put the label on by hand).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.icebox.is_iceboxed(labels)

Whether a label list (names, or `{name: ...}` as `gh` returns them) has `icebox`.

```pycon
>>> is_iceboxed([{'name': 'Icebox'}]), is_iceboxed(['manual-task'])
(True, False)
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### openloops.icebox.local_today()

Today on this machine’s clock: the day a person means by “today”.

* **Return type:**
  [`date`](https://docs.python.org/3/library/datetime.html#datetime.date)

### openloops.icebox.marker(`*`, until, at, thawed=False)

The hidden last line of an icebox (or thaw) comment.

```pycon
>>> marker(until=date(2027, 3, 1), at=datetime(2026, 12, 16, tzinfo=timezone.utc))
'<!-- openloops-icebox {"v": 1, "until": "2027-03-01", "at": "2026-12-16T00:00:00+00:00", "thawed": false} -->'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.icebox.newest(marks)

The newest of `marks`: the last in GitHub’s comment order (as [`read_marks()`](#openloops.icebox.read_marks)
returns them), never by the time a marker claims, which another machine’s clock wrote.

* **Return type:**
  [`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.icebox.parse_marker(line)

`{until, at, thawed}` from a marker line, or `None` for anything else.

```pycon
>>> parse_marker(marker(until=date(2027, 3, 1), at=datetime(2026, 12, 16, tzinfo=timezone.utc)))['until']
datetime.date(2027, 3, 1)
>>> parse_marker('<!-- openloops-icebox {"v": 2} -->') is None
True
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.icebox.parse_until(text, `*`, today)

A revisit date from `2027-03-01`, `90d`, `6w`, `3m` or `1y` (none: in 90
days). It must be after `today`.

```pycon
>>> t = date(2026, 12, 16)
>>> parse_until('2027-03-01', today=t), parse_until('3m', today=t), parse_until(None, today=t)
(datetime.date(2027, 3, 1), datetime.date(2027, 3, 16), datetime.date(2027, 3, 16))
>>> parse_until('2026-12-01', today=t)
Traceback (most recent call last):
  ...
ValueError: a revisit date must be after today (2026-12-16), not 2026-12-01
```

* **Return type:**
  [`date`](https://docs.python.org/3/library/datetime.html#datetime.date)

### openloops.icebox.read_marks(ref, `*`, login, gh=None)

The icebox markers in `login`’s own comments on `ref`, in comment order.

Raises `LookupError` without a login (anyone can post a marker) or when `gh`
cannot read the comments.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]
