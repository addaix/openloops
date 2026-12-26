# openloops.board

The phone task board: task records in, a static page and its data files out.

[`build_board()`](#openloops.board.build_board) writes five files into a directory the caller names:

The page is meant to be published as a claude.ai Artifact with a `db` capability.
Its persistence model (immutable `outbox/<eventId>` events written by the page,
`receipts/<eventId>` written only by the receiving session) is documented at the
top of its `<script>`.

**What openloops does not do** (ADR-008): post the comments, close the issues or
dispatch the workers that the board’s events ask for. That write side is a
procedure a Claude session follows, shipped as the `openloops-phone-board` skill.
This module writes files into `out_dir` and nothing else, and it never puts the
data anywhere near the repository: where the board lives is the caller’s choice.

```pycon
>>> tasks = [
...     {'id': 'a/x#1', 'tier': 'browser', 'pattern': 'api-key', 'minutes': 3},
...     {'id': 'a/y#2', 'tier': 'browser', 'pattern': 'api-key', 'minutes': 5},
...     {'id': 'a/z#3', 'tier': 'tap', 'pattern': 'other', 'status': 'likely-done'},
... ]
>>> [(r['key'], r['ids']) for r in group_runs(tasks)]
[('cleanup', ['a/z#3']), ('api-key', ['a/x#1', 'a/y#2'])]
```

### Module Attributes

| [`PILE_FILE`](#openloops.board.PILE_FILE)      | The open captures (#268), written beside the board only when the refresh scope asks for them ([`write_pile()`](#openloops.board.write_pile)); the page links to the Pile page only while the pile is on or has items.   |
|-----------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`NEEDS_ME_FILE`](#openloops.board.NEEDS_ME_FILE)  | written beside the board by `ol needs-me --write-board` and the weekly review; the page's Needs me view reads it.                                                                                                                       |
| [`OPTIONAL_FILES`](#openloops.board.OPTIONAL_FILES) | Files published with the board when they exist (the refresh and the server read this).                                                                                                                                                  |
| [`PILE_KIT_NAMES`](#openloops.board.PILE_KIT_NAMES) | What [`pile_kit()`](#openloops.board.pile_kit)'s script defines, for a page that embeds it.                                                                                                                           |

### Functions

| [`pile_records`](#openloops.board.pile_records)(items, \*, repo)            | `{repo, items, held}` for `pile.json`: per open capture (`pile.items(...)` as dicts) its number, title, words (without the hidden key), hint, source, created and `copy` ([`openloops.capture.dispatch_text()`](openloops.capture.html.md#openloops.capture.dispatch_text)), plus `key` (`openloops.pile_events.shown_key()` of the scrubbed words, which an edit made on the board sends back as its `base_key`), every text through [`openloops.egress.scrub()`](openloops.egress.html.md#openloops.egress.scrub).   |
|-------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`write_pile`](#openloops.board.write_pile)(board_dir, data)              | Write `pile.json` into *board_dir* (atomically) if it differs; True if it did.                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| [`pile_kit`](#openloops.board.pile_kit)()                               | The phone board's pile state, for another page that shows the pile and writes its Pile-tab events (ADR-023): `{"script", "names", "schema", "actions"}`.                                                                                                                                                                                                                                                                                                                                                                                                    |
| [`as_document`](#openloops.board.as_document)(fragment)                    | The page as a full HTML document, for hosting outside a claude.ai Artifact.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| [`board_dir`](#openloops.board.board_dir)()                              | Where the page template and the default run specs ship, inside the package.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| [`build_board`](#openloops.board.build_board)(records, out_dir, \*[, ...]) | Write the board's five files into `out_dir` and say what went in.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| [`group_runs`](#openloops.board.group_runs)(tasks, \*[, specs, extras])   | Repeated chores grouped into runs, ordered as the specs are.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| [`join_created`](#openloops.board.join_created)(tasks, candidates)          | Fill each record's missing `created` from the gathered candidate with its URL.                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| [`run_extras`](#openloops.board.run_extras)([path])                       | The deployment's run extras (a JSON object keyed by run), or `None` without a path.                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| [`run_specs`](#openloops.board.run_specs)([path])                        | The run specs: one per pattern, in display order.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| [`sort_tasks`](#openloops.board.sort_tasks)(tasks)                        | Cheapest first: by tier, then by minutes per thing the item unblocks.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |

### openloops.board.NEEDS_ME_FILE *= 'needs-me.json'*

written beside the board by `ol needs-me
--write-board` and the weekly review; the page’s Needs me view reads it.

* **Type:**
  What needs you, ranked (#387)

### openloops.board.OPTIONAL_FILES *= ('pile.json', 'needs-me.json')*

Files published with the board when they exist (the refresh and the server read this).

### openloops.board.PILE_FILE *= 'pile.json'*

The open captures (#268), written beside the board only when the refresh scope asks
for them ([`write_pile()`](#openloops.board.write_pile)); the page links to the Pile page only while the pile is on or has items.

### openloops.board.PILE_KIT_NAMES *= ('PILE_DROPS', 'PILE_REMOVED_H', 'PILE_SAID', 'pileData', 'pileAge', 'pileStatus', 'pileRows', 'pileGroups', 'pileEvent', 'eventIdOf', 'fold')*

What [`pile_kit()`](#openloops.board.pile_kit)’s script defines, for a page that embeds it.

### openloops.board.as_document(fragment)

The page as a full HTML document, for hosting outside a claude.ai Artifact.

The page template is a fragment, because the Artifact host supplies the document
skeleton; anywhere else the skeleton has to be in the file. The page’s own styles
come after this reset, so its dark theme still wins.

```pycon
>>> doc = as_document('<title>t</title><p>hi</p>')
>>> doc.startswith('<!doctype html>') and 'name="viewport"' in doc
True
>>> as_document(doc) == doc
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.board.board_dir()

Where the page template and the default run specs ship, inside the package.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### openloops.board.build_board(records, out_dir, `*`, candidates=(), specs=None, extras=None, title='Phone Task Board', session=None, read_only_orgs=(), close_owners=(), machine=None, store='artifact', api=None, moved_to=None, links=None)

Write the board’s five files into `out_dir` and say what went in.

`links` (see `normalise_links()`) puts a row of name-and-address links in the
page’s header and keeps them in `board.json`. Links only: no card, no fetched
count. Without links the page and `board.json` are exactly what they were.

`session` is the name of the Claude session that receives the board’s events (the
page names it in the prompts it copies); `read_only_orgs` are organisations whose
items the page never offers to close or comment on; `close_owners` are the owners
whose tasks a “Done” closes on its check ([`openloops.closer.close_settings()`](openloops.closer.html.md#openloops.closer.close_settings)):
for a task of any other one the page asks for a second tap first; `machine` is the default
machine named by a run’s “have an agent start this run”.

`store` picks where the page keeps its state: `artifact` (the claude.ai
Artifact `db` capability) or `http` (a self-hosted board store API at `api`,
same origin as the page, served by anything wrapping [`openloops.board_store`](openloops.board_store.html.md#module-openloops.board_store)).
`moved_to` (an `https://` URL) builds the page as a forwarding notice: it
flushes what a phone already queued and takes no new taps.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.board.group_runs(tasks, `*`, specs=None, extras=None)

Repeated chores grouped into runs, ordered as the specs are.

Open items go to their pattern’s run (a `mac-only` tier goes to `mac-only`);
`likely-done` and `stale` items go to `cleanup`. A pattern with no spec, or
with fewer items than its `min_items`, has no run.

`extras` overlays a run by key, for what only this deployment knows (a prompt, a
package table, a better title). Its `absorb` names other runs whose items move
into this one, and those runs disappear: two chores done in one session run.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.board.join_created(tasks, candidates)

Fill each record’s missing `created` from the gathered candidate with its URL.

```pycon
>>> join_created([{'url': 'u', 'created': None}], [{'url': 'u', 'created': '2026-01-02'}])
[{'url': 'u', 'created': '2026-01-02'}]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.board.pile_kit()

The phone board’s pile state, for another page that shows the pile and writes its
Pile-tab events (ADR-023): `{"script", "names", "schema", "actions"}`.

`script` is the block of the packaged board page that turns `pile.json`, this
board’s outbox events and their receipts into rows, captures and removed items
(`pileRows`, with `{oldestFirst: true}` for the order `ol pile` uses), and
builds an event exactly as the board does (`pileEvent`, `eventIdOf`). It is
pure: no DOM, no store, nothing defined outside it, so a host can wrap it in a
function and take the `names`. `fold` is how the board’s search compares words
(lower case, accents dropped), for a host with a search of its own. `schema` is the board’s event schema, which every
event carries. It is the board’s own code, cut from the page that runs it, so two
pages never disagree about an item’s state; the rules the receiver checks stay in
[`openloops.pile_events`](openloops.pile_events.html.md#module-openloops.pile_events).

```pycon
>>> kit = pile_kit()
>>> kit["script"].startswith("/* ---------- pile state"), kit["schema"] >= 3
(True, True)
>>> all(("function " + n) in kit["script"] or ("const " + n) in kit["script"] for n in kit["names"])
True
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.board.pile_records(items, `*`, repo)

`{repo, items, held}` for `pile.json`: per open capture (`pile.items(...)`
as dicts) its number, title, words (without the hidden key), hint, source, created
and `copy` ([`openloops.capture.dispatch_text()`](openloops.capture.html.md#openloops.capture.dispatch_text)), plus `key`
(`openloops.pile_events.shown_key()` of the scrubbed words, which an edit made on
the board sends back as its `base_key`), every text through
[`openloops.egress.scrub()`](openloops.egress.html.md#openloops.egress.scrub). An item that looks like it holds a credential, or
that cannot be read or scrubbed, is left out and counted in `held`. No link: the
copy text names the item.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.board.run_extras(path=None)

The deployment’s run extras (a JSON object keyed by run), or `None` without a path.

```pycon
>>> run_extras() is None
True
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.board.run_specs(path=None)

The run specs: one per pattern, in display order. Packaged ones by default.

Each spec is `{key, title, why, steps, tier?, min_items?, prompt?, machine?}`;
`key` is a pattern from [`openloops.tasks.PATTERNS`](openloops.tasks.html.md#openloops.tasks.PATTERNS), or `cleanup`.

```pycon
>>> run_specs()[0]['key']
'cleanup'
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.board.sort_tasks(tasks)

Cheapest first: by tier, then by minutes per thing the item unblocks.

```pycon
>>> [t['id'] for t in sort_tasks([{'id': 'b', 'tier': 'session'}, {'id': 'a', 'tier': 'tap'}])]
['a', 'b']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.board.write_pile(board_dir, data)

Write `pile.json` into *board_dir* (atomically) if it differs; True if it did.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)
