# openloops.capture

Captures into the pile: from typed text, a session turn, voice, or a notes file (#268).

The pile ([`openloops.pile`](openloops.pile.html.md#module-openloops.pile), GitHub issues in a private repo) is the capture inbox:
one place, the single source of truth once a capture is in it. This module adds the
ways in and the way out to a session, and nothing here writes to GitHub:

- [`capture_step()`](#openloops.capture.capture_step): the `create_issue` step that puts one capture on the pile, its
  body ending in a hidden marker with the capture’s [`capture_key()`](#openloops.capture.capture_key) (its words, with
  whitespace runs collapsed) and its source. The caller runs the step (ADR-014: openloops
  plans, the caller writes). A capture is the owner’s own words, so like the capture
  Shortcut’s it is not signed; a signature or an edit after the marker does not hide the
  key ([`keys_in()`](#openloops.capture.keys_in) reads the last marker anywhere in the body).
- [`split_notes()`](#openloops.capture.split_notes) / [`import_plan()`](#openloops.capture.import_plan) / [`without()`](#openloops.capture.without): a notes file’s items,
  split on lines holding only dashes (`—`, `–`, `―`, `⸺`) and whitespace; the
  steps for the items no **open** pile issue holds (words that match only a closed issue are
  captured again: a note written again is a new commitment); the file
  without the items an open pile issue holds. A leading YAML front matter block is never
  an item, nor, with `keep_head`, the text above the first separator.
- [`import_notes()`](#openloops.capture.import_notes): the one I/O path for a notes source (`source=`, a
  [`FileNotes`](#openloops.capture.FileNotes) for a path by default). By default it changes nothing and returns
  > the plan. With `remove_captured=True` it removes from the source only the items whose
  > key it **read back from an open pile issue**, never what a plan just sent, and only if
  > the source still holds what was read; a file’s old text is kept, 0600, under
  > `~/.local/share/openloops/notes-backups/`. Run it, run the steps, run it again with
  > `remove_captured`: an item leaves its source only once it is stored.
- [`dispatch_text()`](#openloops.capture.dispatch_text): a capture as paste-ready text for a session.

An item that looks like it holds a credential is never planned: it is reported as
`held` (its line and the pattern’s name, never the text) and stays in the file.

```pycon
>>> [n.text for n in split_notes("a\n—\nb\n  ——  \nc")]
['a', 'b', 'c']
```

### Module Attributes

| [`SOURCES`](#openloops.capture.SOURCES)   | Where a capture came from (the marker's `source`).                                                                                                             |
|------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`SEPARATOR`](#openloops.capture.SEPARATOR) | A line holding only dashes (em, en, horizontal bar, two- and three-em) and whitespace (no-break spaces and invisible characters included) separates two items. |
| [`MAX_TITLE`](#openloops.capture.MAX_TITLE) | Longest issue title made from a capture's first line.                                                                                                          |

### Functions

| [`capture_key`](#openloops.capture.capture_key)(text)                                  | Sixteen hex characters naming a capture's words: whitespace runs count as one space, so re-wrapping a note does not make it new.                                                                                                                                                                       |
|-----------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`split_notes`](#openloops.capture.split_notes)(text, \*[, separator, keep_head])      | The non-empty items of a notes file, in order (front matter and, with *keep_head*, the text above the first separator are not items).                                                                                                                                                                  |
| [`capture_marker`](#openloops.capture.capture_marker)(key, \*, source[, event])           | The hidden last line of a capture's pile body.                                                                                                                                                                                                                                                         |
| [`parse_capture_marker`](#openloops.capture.parse_capture_marker)(line)                         | `{key, source}` from a marker line, or `None` for anything else.                                                                                                                                                                                                                                       |
| [`strip_markers`](#openloops.capture.strip_markers)(body)                                | *body* without its capture marker lines (what a person reads).                                                                                                                                                                                                                                         |
| [`keys_in`](#openloops.capture.keys_in)(issues)                                    | `{key: url}` from `(body, url, state)` of pile issues: each body's last valid marker line counts, wherever it is (a signature or an edit after it does not hide it).                                                                                                                                   |
| [`capture_title`](#openloops.capture.capture_title)(text)                                | The issue title made from a capture: its first line, cut at [`MAX_TITLE`](#openloops.capture.MAX_TITLE).                                                                                                                                                                                |
| [`capture_step`](#openloops.capture.capture_step)(text, \*, repo, source[, key, event]) | The step that puts *text* on the pile *repo* as one issue labelled `pile`.                                                                                                                                                                                                                             |
| [`import_plan`](#openloops.capture.import_plan)(notes, \*, captured, repo[, source])   | `{steps, captured, held}`: a step for each note whose key no open pile issue holds (once per key), the notes an open issue already holds (`captured`: `{key, url, line}`), and the notes never planned because they look like they hold a credential (`held`: line and pattern names, never the text). |
| [`without`](#openloops.capture.without)(text, keys, \*[, separator, keep_head])    | *text* without the items whose key is in *keys*, and how many went.                                                                                                                                                                                                                                    |
| [`captured_keys`](#openloops.capture.captured_keys)(\*[, repo, run_gh])                  | `{key: url}` of every capture on an open pile issue.                                                                                                                                                                                                                                                   |
| [`import_notes`](#openloops.capture.import_notes)([path, source, repo, run_gh, ...])    | Plan the capture of a notes source's items into the pile; with *remove_captured*, remove from it the items read back from an open pile issue.                                                                                                                                                          |
| [`dispatch_text`](#openloops.capture.dispatch_text)(item, \*, repo)                      | One capture as text to paste into a session: its words, then the pile item to report back on.                                                                                                                                                                                                          |

### Classes

| [`Note`](#openloops.capture.Note)(text, key, line)              | One item of a notes file: its text (stripped), key and first line (1-based).                                                         |
|-------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------|
| [`NotesSource`](#openloops.capture.NotesSource)(\*args, \*\*kwargs)    | Where notes come from: read its text, and replace it only if it still holds what was read (the seam an Apple Notes source fills in). |
| [`FileNotes`](#openloops.capture.FileNotes)(path, \*[, backups_dir]) | A local notes file.                                                                                                                  |

### *class* openloops.capture.FileNotes(path, `*`, backups_dir=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A local notes file. `replace` keeps the old text (0600) in *backups_dir*, writes
a fresh temp file beside it with the file’s own mode, and swaps it in only if the
file still holds *expected*. A link is refused.

### openloops.capture.MAX_TITLE *= 80*

Longest issue title made from a capture’s first line.

### *class* openloops.capture.Note(text, key, line)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One item of a notes file: its text (stripped), key and first line (1-based).

### *class* openloops.capture.NotesSource(\*args, \*\*kwargs)

Bases: [`Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol)

Where notes come from: read its text, and replace it only if it still holds what
was read (the seam an Apple Notes source fills in).

### openloops.capture.SEPARATOR *= re.compile('^[\\\\s\\u200b\\u200c\\u200d\\u2060\\ufeff]\*[—–―⸺⸻]+[\\\\s\\u200b\\u200c\\u200d\\u2060\\ufeff]\*$')*

A line holding only dashes (em, en, horizontal bar, two- and three-em) and whitespace
(no-break spaces and invisible characters included) separates two items. Hyphens do
not: `---` is a Markdown rule or front matter, `-` a list item.

### openloops.capture.SOURCES *= ('typed', 'turn', 'voice', 'notes', 'board')*

Where a capture came from (the marker’s `source`).

### openloops.capture.capture_key(text)

Sixteen hex characters naming a capture’s words: whitespace runs count as one
space, so re-wrapping a note does not make it new.

```pycon
>>> capture_key("a  b\n c") == capture_key("a b c")
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.capture.capture_marker(key, `*`, source, event=None)

The hidden last line of a capture’s pile body. *event* names the board event that
filed it (a phone-board capture), so a run that lost its receipt finds its own item.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.capture.capture_step(text, `*`, repo, source, key=None, event=None)

The step that puts *text* on the pile *repo* as one issue labelled `pile`.
Changes nothing: the caller runs it as the skill’s `create_issue` op, with the label.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.capture.capture_title(text)

The issue title made from a capture: its first line, cut at [`MAX_TITLE`](#openloops.capture.MAX_TITLE).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.capture.captured_keys(`*`, repo=None, run_gh=None)

`{key: url}` of every capture on an open pile issue. Raises on any read failure
(an empty answer is never assumed).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.capture.dispatch_text(item, `*`, repo)

One capture as text to paste into a session: its words, then the pile item to
report back on. *item* is a [`openloops.pile.PileItem`](openloops.pile.html.md#openloops.pile.PileItem) or its `as_dict()`.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.capture.import_notes(path=None, `*`, source=None, repo=None, run_gh=None, remove_captured=False, keep_head=False, backups_dir=None, separator=re.compile('^[\\\\s\\u200b\\u200c\\u200d\\u2060\\ufeff]\*[—–―⸺⸻]+[\\\\s\\u200b\\u200c\\u200d\\u2060\\ufeff]\*$'))

Plan the capture of a notes source’s items into the pile; with *remove_captured*,
remove from it the items read back from an open pile issue. See the module docstring.

*source* defaults to `FileNotes(path)`. Returns `{file, repo, steps, captured,
held, removed, reason}` (`file` is the name alone).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.capture.import_plan(notes, `*`, captured, repo, source='notes')

`{steps, captured, held}`: a step for each note whose key no open pile issue
holds (once per key), the notes an open issue already holds (`captured`: `{key,
url, line}`), and the notes never planned because they look like they hold a
credential (`held`: line and pattern names, never the text).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.capture.keys_in(issues)

`{key: url}` from `(body, url, state)` of pile issues: each body’s last valid
marker line counts, wherever it is (a signature or an edit after it does not hide
it).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.capture.parse_capture_marker(line)

`{key, source}` from a marker line, or `None` for anything else.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.capture.split_notes(text, `*`, separator=re.compile('^[\\\\s\\u200b\\u200c\\u200d\\u2060\\ufeff]\*[—–―⸺⸻]+[\\\\s\\u200b\\u200c\\u200d\\u2060\\ufeff]\*$'), keep_head=False)

The non-empty items of a notes file, in order (front matter and, with
*keep_head*, the text above the first separator are not items).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Note`](#openloops.capture.Note)]

### openloops.capture.strip_markers(body)

*body* without its capture marker lines (what a person reads).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.capture.without(text, keys, `*`, separator=re.compile('^[\\\\s\\u200b\\u200c\\u200d\\u2060\\ufeff]\*[—–―⸺⸻]+[\\\\s\\u200b\\u200c\\u200d\\u2060\\ufeff]\*$'), keep_head=False)

*text* without the items whose key is in *keys*, and how many went. Everything
else (kept items, separator lines, line endings, front matter) is left as it was;
each removed item takes its own separator line with it (the last one, the line
before it).

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`int`](https://docs.python.org/3/builtins/functions.html#int)]
