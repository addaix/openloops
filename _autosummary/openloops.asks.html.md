# openloops.asks

Questions and asks as open loops: what a person asked a session, and what a session
asked of the person, kept until answered, filed or dropped (ADR-025, #386).

Two directions, one record ([`Ask`](#openloops.asks.Ask)):

- `asked_by="person"`: a question the person typed into a session. The rows come from
  crowsnest’s questions register (`crowsnest questions --json`), which already knows
  homes, spawned briefs, running turns, answers given elsewhere and the person’s read
  marks. openloops does not parse those again; it keeps what the register shows past
  its two-week window.
- `asked_by="session"`: a decision, a question or a manual step a session asked of the
  person, read from the session’s own ledger (its `open questions` field) and from its
  transcript (what its last turn asked, when no typed prompt came after it).

Both are read directly from files, never from a live-status triage: a busy session’s ask
is still its ask (the first lesson of #386). The pure part is here: the record, the
readers of one ledger and one session’s exchanges, the merge that keeps a record until it
is resolved, the dedup against filed issues, and the order. The I/O (the register’s CLI,
the ledger folder, the transcript folders, the store) sits behind keyword seams in
[`refresh()`](#openloops.asks.refresh).

An ask says what was said and when (ADR-005): `said_at` is the time of the words, and a
state changes only on what a later reading says (a reply, a typed prompt, the ledger no
longer listing it), never on a guess about the world.

```pycon
>>> found = ledger_asks(
...     "# demo\n\nopen questions:\n- squash or rebase?\n- none\n\n## Notes\n",
...     name="demo", written_at="2026-12-04T10:00:00+00:00")
>>> [(a.asked_by, a.kind, a.text) for a in found]
[('session', 'decision', 'squash or rebase?')]
```

### Module Attributes

| [`PERSON`](#openloops.asks.PERSON)             | the person (a question typed into a session) or a session (of the person).                                                                                                                                              |
|---------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`SESSION`](#openloops.asks.SESSION)            | the person (a question typed into a session) or a session (of the person).                                                                                                                                              |
| [`QUESTION`](#openloops.asks.QUESTION)           | What is asked.                                                                                                                                                                                                          |
| [`DECISION`](#openloops.asks.DECISION)           | What is asked.                                                                                                                                                                                                          |
| [`MANUAL`](#openloops.asks.MANUAL)             | What is asked.                                                                                                                                                                                                          |
| [`OPEN`](#openloops.asks.OPEN)               | nobody answered yet (a session's ask, or a person's question no turn answered).                                                                                                                                         |
| [`UNREAD`](#openloops.asks.UNREAD)             | nobody answered yet (a session's ask, or a person's question no turn answered).                                                                                                                                         |
| [`ANSWERED`](#openloops.asks.ANSWERED)           | answered and read, or the person typed in the session after the session asked.                                                                                                                                          |
| [`FILED`](#openloops.asks.FILED)              | answered and read, or the person typed in the session after the session asked.                                                                                                                                          |
| [`DROPPED`](#openloops.asks.DROPPED)            | answered and read, or the person typed in the session after the session asked.                                                                                                                                          |
| [`WITHDRAWN`](#openloops.asks.WITHDRAWN)          | answered and read, or the person typed in the session after the session asked.                                                                                                                                          |
| [`SEVERITY`](#openloops.asks.SEVERITY)           | The band an ask ranks in, in the desk's vocabulary (`interrupt`, `today`, `review`, `fyi`): below `today`, where escalations are, so a list of asks never pushes an escalation out of view (the fourth lesson of #386). |
| [`DFLT_DISCOVER_DAYS`](#openloops.asks.DFLT_DISCOVER_DAYS) | How far back a transcript or a ledger is read for asks not yet known.                                                                                                                                                   |

### Functions

| [`ask_kind`](#openloops.asks.ask_kind)(text)                                     | `decision`, `manual` or `question`, from the words alone.                                                                                                                                                                                                                                                                         |
|-----------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`asks_store`](#openloops.asks.asks_store)([rootdir, create])                      | The default store: one JSON file per ask under `<data dir>/asks/records/`.                                                                                                                                                                                                                                                        |
| [`covered_by`](#openloops.asks.covered_by)(refs)                                   | `ask -> bool`: whether the ask names one of these issue references (case ignored), so it is already on the board as that issue.                                                                                                                                                                                                   |
| [`drop`](#openloops.asks.drop)(store, ask_id, \*, now)                       | Mark one ask `dropped` in `store` (the person no longer wants it listed); a prefix of an id is enough when it names one ask.                                                                                                                                                                                                      |
| [`from_register_row`](#openloops.asks.from_register_row)(row)                             | One row of `crowsnest questions --json` as an ask, or `None` for a turn still running (`pending`).                                                                                                                                                                                                                                |
| [`issue_refs`](#openloops.asks.issue_refs)(text)                                   | The issue and pull-request references in a text, as `owner/repo#N`, in order.                                                                                                                                                                                                                                                     |
| [`ledger_asks`](#openloops.asks.ledger_asks)(text, \*, name[, written_at, ...])     | The asks a session's ledger lists in its `open questions` field.                                                                                                                                                                                                                                                                  |
| [`merge`](#openloops.asks.merge)(previous, readings, \*, now[, covered, ...]) | The records after one pass: the previous ones, updated by what the sources read.                                                                                                                                                                                                                                                  |
| [`rank`](#openloops.asks.rank)(asks)                                         | The listed asks, most pressing first: by severity in the desk's order (every ask is `review`, below `today` where escalations are), then sessions' asks before the person's own questions, decisions before manual steps before questions, unanswered before unread, then the newest words first (a bare date counts as its day). |
| [`refresh`](#openloops.asks.refresh)(\*[, store, questions, ledgers, ...])      | Read every source once, merge into the kept records, and save them.                                                                                                                                                                                                                                                               |
| [`reply_asks`](#openloops.asks.reply_asks)(text)                                   | The sentences at the end of a session's reply that ask something of the person.                                                                                                                                                                                                                                                   |
| [`said_epoch`](#openloops.asks.said_epoch)(stamp)                                  | A time as seconds since the epoch, or `None`: a full ISO time, with or without a zone (UTC when none), or a bare date, read as the start of that day in UTC.                                                                                                                                                                      |
| [`transcript_ask`](#openloops.asks.transcript_ask)(found, \*, session[, name, cwd])    | `(ask, last typed at)` for one session's exchanges (:func:<br/><br/>```<br/>`<br/>```<br/><br/>openloops.exchanges.                                                                                                                                                                                                               |

### Classes

| [`Ask`](#openloops.asks.Ask)(id, asked_by, kind, text[, state, ...])   | One question or ask, with where and when it was said.   |
|------------------------------------------------------------------------------------------------|---------------------------------------------------------|
| [`Reading`](#openloops.asks.Reading)([asks, scopes, problem, ledgered])    | What one source said on one pass.                       |

### openloops.asks.ANSWERED *= 'answered'*

answered and read, or the person typed in the session
after the session asked. `filed`: the ask names an issue already owed (it is on the
board as that issue). `dropped`: the person said so. `withdrawn`: the session’s
ledger no longer lists it, or a later turn of the session replaced it.

* **Type:**
  Resolved states. `answered`

### *class* openloops.asks.Ask(id, asked_by, kind, text, state='open', said_at='', said_at_basis='', session_id='', session_name='', cwd='', turn='', answer='', answered_at='', refs=(), links=dict(), source='', severity='review', first_seen='', last_seen='', resolved_at='')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One question or ask, with where and when it was said.

`id` is stable for the life of the thing asked: `q:<session>:<prompt>:<k>` for a
person’s question, `l:<ledger name>:<hash of the words>` for a ledger’s ask,
`t:<session>:<prompt>` for a transcript’s. `turn` is the id of the prompt record
of the turn it was said in (its page anchor is `t-<turn>`, ADR-016); `links` may
hold `turn` (a page opening on that turn), `session` and `ledger`. `refs` are
the issue references the words name (`owner/repo#N`).

#### as_dict()

JSON-ready form.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### *classmethod* from_mapping(data)

The record from its JSON form; unknown keys are ignored.

* **Return type:**
  [`Ask`](#openloops.asks.Ask)

#### *property* listed *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

Whether it is still an open loop.

### openloops.asks.DECISION *= 'decision'*

What is asked.

### openloops.asks.DFLT_DISCOVER_DAYS *= 14*

How far back a transcript or a ledger is read for asks not yet known. A known open ask
is followed for as long as its file exists, however old: discovery has a window,
keeping does not.

### openloops.asks.DROPPED *= 'dropped'*

answered and read, or the person typed in the session
after the session asked. `filed`: the ask names an issue already owed (it is on the
board as that issue). `dropped`: the person said so. `withdrawn`: the session’s
ledger no longer lists it, or a later turn of the session replaced it.

* **Type:**
  Resolved states. `answered`

### openloops.asks.FILED *= 'filed'*

answered and read, or the person typed in the session
after the session asked. `filed`: the ask names an issue already owed (it is on the
board as that issue). `dropped`: the person said so. `withdrawn`: the session’s
ledger no longer lists it, or a later turn of the session replaced it.

* **Type:**
  Resolved states. `answered`

### openloops.asks.MANUAL *= 'manual'*

What is asked.

### openloops.asks.OPEN *= 'open'*

nobody answered yet (a session’s ask, or a person’s question
no turn answered). `unread`: a person’s question that was answered, and the answer
probably not read (nothing typed after it, not marked read).

* **Type:**
  Listed states. `open`

### openloops.asks.PERSON *= 'person'*

the person (a question typed into a session) or a session (of the person).

* **Type:**
  Who asked

### openloops.asks.QUESTION *= 'question'*

What is asked.

### *class* openloops.asks.Reading(asks=(), scopes=frozenset({}), problem='', ledgered=frozenset({}))

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What one source said on one pass.

`asks` are the records it found, in whatever state it read. `scopes` are what it
read whole (`ledger:<name>`, `session:<id>`): a known listed ask of a read scope
that `asks` does not hold was withdrawn there. A scope that could not be read is
absent, so its asks stay as they were. `problem` says why a source read nothing.

#### ledgered *: [frozenset](https://docs.python.org/3/builtins/stdtypes.html#frozenset)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]* *= frozenset({})*

The session ids whose ledger lists asks (every id the ledger names, across
`/clear` and restarts): their last turns are not read for asks.

### openloops.asks.SESSION *= 'session'*

the person (a question typed into a session) or a session (of the person).

* **Type:**
  Who asked

### openloops.asks.SEVERITY *= 'review'*

The band an ask ranks in, in the desk’s vocabulary (`interrupt`, `today`,
`review`, `fyi`): below `today`, where escalations are, so a list of asks never
pushes an escalation out of view (the fourth lesson of #386).

### openloops.asks.UNREAD *= 'unread'*

nobody answered yet (a session’s ask, or a person’s question
no turn answered). `unread`: a person’s question that was answered, and the answer
probably not read (nothing typed after it, not marked read).

* **Type:**
  Listed states. `open`

### openloops.asks.WITHDRAWN *= 'withdrawn'*

answered and read, or the person typed in the session
after the session asked. `filed`: the ask names an issue already owed (it is on the
board as that issue). `dropped`: the person said so. `withdrawn`: the session’s
ledger no longer lists it, or a later turn of the session replaced it.

* **Type:**
  Resolved states. `answered`

### openloops.asks.ask_kind(text)

`decision`, `manual` or `question`, from the words alone.

```pycon
>>> ask_kind("squash or rebase?"), ask_kind("run `npm publish` from a terminal")
('decision', 'manual')
>>> ask_kind("is annals' list_dirs meant to return files?")
'question'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.asks.asks_store(rootdir=None, `*`, create=True)

The default store: one JSON file per ask under `<data dir>/asks/records/`.

Any `MutableMapping[str, str]` works in its place (a `dict` in tests). With
`create=False` a store that does not exist yet is an empty `dict` and nothing is
made on disk: a read creates no folder.

* **Return type:**
  [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.asks.covered_by(refs)

`ask -> bool`: whether the ask names one of these issue references (case
ignored), so it is already on the board as that issue.

```pycon
>>> covered_by(["A/b#1"])(Ask("x", SESSION, MANUAL, "run it: a/b#1", refs=("a/b#1",)))
True
```

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`Ask`](#openloops.asks.Ask)], [`bool`](https://docs.python.org/3/builtins/functions.html#bool)]

### openloops.asks.drop(store, ask_id, `*`, now)

Mark one ask `dropped` in `store` (the person no longer wants it listed); a
prefix of an id is enough when it names one ask. Raises `KeyError` otherwise.

* **Return type:**
  [`Ask`](#openloops.asks.Ask)

### openloops.asks.from_register_row(row)

One row of `crowsnest questions --json` as an ask, or `None` for a turn still
running (`pending`).

`unanswered` is `open`. An answer (whole, given elsewhere, or `partly`: in part
or deferred) probably unread is `unread`; a whole answer read is `answered`; a
partial one read stays `open`, since part of the question still waits. A sentence
the register’s model did not take for a question (`unsure`) is `withdrawn`: a new
one is never kept, and one kept before the model read it is resolved.

```pycon
>>> from_register_row({"session_id": "s", "prompt_uuid": "p", "k": 0,
...     "question": "Why is CI slow?", "state": "answered",
...     "probably_unread": True, "asked_at": "2026-12-01T09:00:00Z"}).state
'unread'
```

* **Return type:**
  [`Ask`](#openloops.asks.Ask) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.asks.issue_refs(text)

The issue and pull-request references in a text, as `owner/repo#N`, in order.

```pycon
>>> issue_refs("see a/b#3 and https://github.com/c/d/issues/12#issuecomment-9")
('a/b#3', 'c/d#12')
>>> issue_refs("docs/adr/025#3")
()
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis)]

### openloops.asks.ledger_asks(text, `*`, name, written_at='', sessions=())

The asks a session’s ledger lists in its `open questions` field.

Nothing but that field is read: a heading, the free part below the first heading, a
`Label:` line, an empty field and “none” (with or without a note after it) are not
asks (the third lesson of #386). A bullet may open with its own time
(`2026-12-04 · ...`), else it takes `written_at`, the time the ledger was last
written; either may be a bare date.

```pycon
>>> [a.text for a in ledger_asks(
...     "open questions: none (both drafts only need review)\n", name="x")]
[]
>>> a, = ledger_asks("open questions:\n- 2026-12-03 · publish the npm package?\n",
...     name="x", written_at="2026-12-04T08:00:00Z")
>>> a.said_at, a.said_at_basis, a.text
('2026-12-03', 'ledger item', 'publish the npm package?')
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Ask`](#openloops.asks.Ask)]

### openloops.asks.merge(previous, readings, `*`, now, covered=None, forget_days=45)

The records after one pass: the previous ones, updated by what the sources read.

- A new ask is kept only if it is listed (a question already answered and read is
  not an open loop), and gets `first_seen`.
- A known ask takes the state a source read now, unless the person dropped it, or it
  is a turn’s ask already resolved (a replaced turn stays replaced), or it is filed
  and the owed issues could not be read this pass.
- A known listed ask that a source read the scope of, and did not find, is
  `withdrawn`. One whose scope was not read (a ledger that could not be opened, a
  question past the register’s window, a transcript the CLI deleted) stays as it was:
  nothing is forgotten for not being seen (no age-out).
- A session’s listed ask that `covered` says names an owed issue is `filed`; a
  person’s question is never filed for mentioning an issue. A filed ask a source
  still lists reopens when the issue is no longer owed.
- A resolved record not seen for `forget_days` is let go, except a dropped one,
  which is kept so that a source still listing it cannot bring it back.

```pycon
>>> a = Ask("l:x:1", SESSION, DECISION, "squash?", said_at="2026-12-01",
...         source="ledger", links={"ledger": "x"})
>>> kept = merge({}, [Reading((a,), frozenset({"ledger:x"}))], now="2026-12-02")
>>> kept["l:x:1"].first_seen
'2026-12-02'
>>> merge(kept, [Reading((), frozenset({"ledger:x"}))], now="2026-12-03")["l:x:1"].state
'withdrawn'
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Ask`](#openloops.asks.Ask)]

### openloops.asks.rank(asks)

The listed asks, most pressing first: by severity in the desk’s order (every ask is
`review`, below `today` where escalations are), then sessions’ asks before the person’s own
questions, decisions before manual steps before questions, unanswered before unread,
then the newest words first (a bare date counts as its day).

```pycon
>>> rows = [Ask("1", PERSON, QUESTION, "a?", said_at="2026-12-04"),
...         Ask("2", SESSION, QUESTION, "b?", said_at="2026-12-01T10:00:00Z"),
...         Ask("3", SESSION, QUESTION, "c?", said_at="2026-12-03")]
>>> [a.id for a in rank(rows)]
['3', '2', '1']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Ask`](#openloops.asks.Ask)]

### openloops.asks.refresh(`*`, store=None, questions=None, ledgers=None, transcripts=None, filed=None, now=None, discover_days=14)

Read every source once, merge into the kept records, and save them.

Each source is one keyword, defaulting to the real one: `questions` (the register’s
rows, `register_rows()`), `ledgers` (`read_ledgers()`), `transcripts`
(`read_transcripts()`) and `filed` (the owed issue references,
`owed_refs()`). A source that fails is reported in `sources` and changes
nothing it would have read. Returns `{"records": {...}, "sources": {...}}`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.asks.reply_asks(text)

The sentences at the end of a session’s reply that ask something of the person.

A sentence asks when it ends with `?` (three words or more) or hands something
over (“you’ll need to”, “please run”, “your call”). Only the last paragraph is
read, leaving out code, quoted lines and a rule (a reply’s footer) and tables.

```pycon
>>> reply_asks("Done: PR 12 is green.\n\nShould I merge it now, or wait for CI?")
('Should I merge it now, or wait for CI?',)
>>> reply_asks("Why did it fail? A stale cache.\n\nFixed and merged.")
()
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis)]

### openloops.asks.said_epoch(stamp)

A time as seconds since the epoch, or `None`: a full ISO time, with or without a
zone (UTC when none), or a bare date, read as the start of that day in UTC.

A bare date is a time (the second lesson of #386): dropping it would rank the asks
that carry one below everything, as if oldest.

```pycon
>>> said_epoch("2026-12-04") == said_epoch("2026-12-04T00:00:00Z")
True
>>> said_epoch("2026-12-04 14:02") > said_epoch("2026-12-04")
True
>>> said_epoch("yesterday") is None
True
```

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.asks.transcript_ask(found, `*`, session, name='', cwd='')

`(ask, last typed at)` for one session’s exchanges (`openloops.exchanges.
exchanges()`): what its last turn asked of the person, if it asked anything, and when
the person last typed in it.

The last turn that said something counts only if the person typed in the session at
some point and has not typed since (a later typed prompt answers it in conversation),
and only if it was not answering another session: its reply went to that session, and
it replaced whatever the turn before it asked (a relayed answer arrives that way).

```pycon
>>> from openloops.exchanges import Exchange
>>> ex = [Exchange("s", "u1", "human", "2026-12-01T09:00:00Z", "fix it",
...     reply="Fixed.\n\nShould I also bump the version?")]
>>> ask, typed = transcript_ask(ex, session="s")
>>> ask.text, ask.turn, typed
('Should I also bump the version?', 'u1', '2026-12-01T09:00:00Z')
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`Ask`](#openloops.asks.Ask) | [`None`](https://docs.python.org/3/builtins/constants.html#None), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
