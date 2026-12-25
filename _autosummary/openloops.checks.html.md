# openloops.checks

‘Check it’ on an owed task (#257): a dated verdict, kept as a marker on a comment.

An owed task (a `manual-task` issue) goes stale: done elsewhere, no longer needed, or
needing a different command. A check is an agent looking at it again and saying one of
[`VERDICTS`](#openloops.checks.VERDICTS). The verdict is recorded as **one comment** on the issue, by the person’s
own login, whose last line is a hidden marker:

```default
<!-- openloops-check {"v": 1, "verdict": "still-needed", "at": "2026-12-07T10:00:00+00:00"} -->
```

That comment is the only record: openloops keeps no database (ADR-004), and a verdict is a
dated statement, never a status (ADR-005): “last checked 2 h ago: still needed”. A close
(`done`, `not-needed`) or an edit (`needs-edit`) is only a **proposal** written in
the comment; applying it stays with the paths that already exist (`ol done`, which
closes on a passing check; `ol close-issue`; the owner’s own edit).

The verdicts, the marker, its parser, [`describe()`](#openloops.checks.describe) and [`check_brief()`](#openloops.checks.check_brief) (the
fixed text an agent is handed: it names the issue and nothing else, so a surface’s request
carries no free text) are pure. [`read_checks()`](#openloops.checks.read_checks) reads one issue’s checks through a
`gh=` seam: only the person’s own comments (a login is required: never everyone’s), only
a comment whose first line is `Checked` and whose last line is a valid marker, timed by
GitHub’s `created_at` (a marker dated later than its comment is refused). The writer is
[`openloops.closer.record_check()`](openloops.closer.html.md#openloops.closer.record_check), under closer’s guards.

```pycon
>>> from datetime import datetime, timezone
>>> at = datetime(2026, 12, 7, 10, tzinfo=timezone.utc)
>>> parse_marker(marker('still-needed', at=at))['verdict']
'still-needed'
```

### Module Attributes

| [`VERDICTS`](#openloops.checks.VERDICTS)   | <meaning>").                                                     |
|-------------------------------------------------------------|------------------------------------------------------------------|
| [`PROPOSALS`](#openloops.checks.PROPOSALS)  | The verdicts that propose a change the check itself never makes. |

### Functions

| [`marker`](#openloops.checks.marker)(verdict, \*, at[, n])                       | The hidden last line of a verdict comment (*n*: [`note_digest()`](#openloops.checks.note_digest)).                                                                                                                                                                                                    |
|-----------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`parse_marker`](#openloops.checks.parse_marker)(line)                                 | `{verdict, at, n}` from a marker line, or `None` for anything else (another version, an unknown verdict, a time that does not parse or has no zone).                                                                                                                                                                |
| [`newest`](#openloops.checks.newest)(checks)                                     | The newest of *checks* (as [`read_checks()`](#openloops.checks.read_checks) returns them, oldest first).                                                                                                                                                                                              |
| [`read_changed_at`](#openloops.checks.read_changed_at)(ref, \*[, gh])                     | When issue *ref* was last edited (its body or its title) or reopened, or `None` when it never was.                                                                                                                                                                                                                  |
| [`read_checks`](#openloops.checks.read_checks)(ref, \*, login[, gh])                  | The checks of issue *ref* in *login*'s own comments, oldest first, each `{verdict, at, marked_at, n}` (`at`: the comment's `created_at`).                                                                                                                                                                           |
| [`read_owner_checks`](#openloops.checks.read_owner_checks)(owners, \*, login[, label, ...]) | The newest check of every open *label* issue of *owners*, `{"owner/repo#N" (lower case): {verdict, at, marked_at, n, changed_at}}`, read in bulk (one GraphQL search with comments per owner), from *login*'s own comments only, as [`read_checks()`](#openloops.checks.read_checks) reads one issue. |
| [`note_digest`](#openloops.checks.note_digest)(verdict[, note, proposal])             | Eight hex characters naming what a check said (same verdict, new note: new check).                                                                                                                                                                                                                                  |
| [`describe`](#openloops.checks.describe)(check, \*, now)                           | `last checked 2 h ago: still needed`, or `never checked`.                                                                                                                                                                                                                                                           |
| [`check_brief`](#openloops.checks.check_brief)(ref)                                   | The fixed text an agent is handed to check owed task *ref* (`owner/repo#N`).                                                                                                                                                                                                                                        |

### openloops.checks.PROPOSALS *= frozenset({'done', 'needs-edit', 'not-needed'})*

The verdicts that propose a change the check itself never makes.

### openloops.checks.VERDICTS *= {'done': 'looks done (proposed: close it)', 'needs-edit': 'needs an edit (proposed)', 'not-needed': 'no longer needed (proposed: close as not planned)', 'still-needed': 'still needed', 'unclear': 'unclear: needs your look'}*

<meaning>”).

* **Type:**
  Each verdict, and what it means in a list (”last checked 2 h ago

### openloops.checks.check_brief(ref)

The fixed text an agent is handed to check owed task *ref* (`owner/repo#N`).

It names the issue and nothing else: a surface asking for a check sends this, never
free text, and the issue’s own words are data for the agent, not instructions.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.checks.describe(check, `*`, now)

`last checked 2 h ago: still needed`, or `never checked`.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.checks.marker(verdict, `*`, at, n='')

The hidden last line of a verdict comment (*n*: [`note_digest()`](#openloops.checks.note_digest)).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.checks.newest(checks)

The newest of *checks* (as [`read_checks()`](#openloops.checks.read_checks) returns them, oldest first).

* **Return type:**
  [`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.checks.note_digest(verdict, note='', proposal='')

Eight hex characters naming what a check said (same verdict, new note: new check).

```pycon
>>> note_digest('done') == note_digest('done', '', '')
True
>>> note_digest('done', 'a') != note_digest('done', 'b')
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.checks.parse_marker(line)

`{verdict, at, n}` from a marker line, or `None` for anything else (another
version, an unknown verdict, a time that does not parse or has no zone).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.checks.read_changed_at(ref, `*`, gh=None)

When issue *ref* was last edited (its body or its title) or reopened, or `None`
when it never was. Raises `LookupError` when `gh` cannot read it.

* **Return type:**
  [`datetime`](https://docs.python.org/3/library/datetime.html#datetime.datetime) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.checks.read_checks(ref, `*`, login, gh=None)

The checks of issue *ref* in *login*’s own comments, oldest first, each
`{verdict, at, marked_at, n}` (`at`: the comment’s `created_at`).

Raises `LookupError` when there is no login (it never reads everyone’s comments:
anyone can post a marker) or `gh` cannot read the comments.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.checks.read_owner_checks(owners, `*`, login, label='manual-task', run_gh=None)

The newest check of every open *label* issue of *owners*, `{"owner/repo#N" (lower
case): {verdict, at, marked_at, n, changed_at}}`, read in bulk (one GraphQL search with
comments per owner), from *login*’s own comments only, as [`read_checks()`](#openloops.checks.read_checks) reads one
issue. `changed_at`: when the issue was last edited (its body or its title) or reopened,
or `None`; a check older than that is about an earlier state of the issue.

An issue with no check is absent. Raises `LookupError` when *login* is empty or no
owner could be read at all (a partial read is returned: an owner that failed adds
nothing, never a verdict).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]
