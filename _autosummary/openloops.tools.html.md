# openloops.tools

The package’s single list of operations: plain functions, JSON-ready dicts.

Every surface openloops has or might grow — the `ol` command today, an MCP server or
an HTTP endpoint later — dispatches from this module and nothing else. The functions
here know nothing about argument parsers, transports or agent hosts; they take flat
serialisable arguments and return flat serialisable results, and printing is somebody
else’s job.

Keeping one list is what stops two surfaces from drifting apart. A parity test between
two surfaces is a sign that there are two implementations, and there is one here.

### Module Attributes

| [`ROW_FIELDS`](#openloops.tools.ROW_FIELDS)   | The keys every [`ls()`](#openloops.tools.ls) row carries, whatever the digest happens to record.   |
|---------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------|

### Functions

| [`icebox`](#openloops.tools.icebox)(ref, \*[, until, why, dry_run])             | Put the open issue `ref` in the icebox until `until` (a date or `90d`, `3m`; none: 90 days): the `icebox` label and one dated comment, and the reminders tied to it that would come back sooner wait until that date (09:00).                                                                  |
|-----------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`thaw`](#openloops.tools.thaw)(ref, \*[, dry_run])                           | Take issue `ref` out of the icebox: the label goes, one comment says so, and the reminders tied to it that wait past tomorrow 09:00 come back then.                                                                                                                                            |
| [`iceboxed`](#openloops.tools.iceboxed)(\*[, due_only, owners])                   | The open issues in the icebox (ADR-027) across the configured owners, each with its revisit date and whether it is due, soonest first, the board's excluded repositories left out.                                                                                                             |
| [`triage`](#openloops.tools.triage)([refs, dims])                               | What a triage still has to judge, per dimension, and where the judged items go ([`openloops.triage`](openloops.triage.html.md#module-openloops.triage), ADR-033).                                                                                                           |
| [`triage_batches`](#openloops.tools.triage_batches)(folder, \*[, dims, refs, size])     | Write what is left to judge to `folder` (new or empty, and not in a git checkout: the files hold the items' text, private ones included), one JSON batch per reader, each with its instructions.                                                                                               |
| [`triage_import`](#openloops.tools.triage_import)(text, \*[, batch, by, model, ...])   | Add judgements to the record: `text` is JSON lines, or one JSON array.                                                                                                                                                                                                                         |
| [`triage_export`](#openloops.tools.triage_export)()                                    | Every judgement kept, for another machine's [`triage_import()`](#openloops.tools.triage_import): `{rows, problems}`, oldest first, `problems` naming the files that could not be read.                                                                                            |
| [`sync`](#openloops.tools.sync)(\*[, source, since_days, force, ...])         | Read what changed in the sessions and write the digests.                                                                                                                                                                                                                                       |
| [`ls`](#openloops.tools.ls)(\*[, state, source, project, confidence, ...])  | The digests in the store, newest last-turn first.                                                                                                                                                                                                                                              |
| [`show`](#openloops.tools.show)(session, \*[, source, digests_store])         | One digest in full, found by session id or by a unique prefix of one.                                                                                                                                                                                                                          |
| [`status`](#openloops.tools.status)(\*[, source, since_days, ...])              | Where everything is, how much of it there is, and how stale the cache is.                                                                                                                                                                                                                      |
| [`owed`](#openloops.tools.owed)(\*[, verify, owners, trusted_owners, ...])    | What you still owe your agents, with each obligation re-checked against the world.                                                                                                                                                                                                             |
| [`blocked`](#openloops.tools.blocked)(\*[, resolve, owners, repos, query, ...])  | What your repositories are waiting on — and what is no longer waiting.                                                                                                                                                                                                                         |
| [`dashboard`](#openloops.tools.dashboard)(\*[, verify, resolve, owners, ...])      | All three answers as one self-contained HTML page, for looking at rather than reading.                                                                                                                                                                                                         |
| [`published`](#openloops.tools.published)(\*[, limit, session, source])            | What your agents handed you lately: recently published annals documents, per session.                                                                                                                                                                                                          |
| [`in_flight`](#openloops.tools.in_flight)(\*[, owners, stale_days])                | The issues claimed `In progress` across the owners, with who holds each and the stale ones named ([`openloops.claims.in_flight()`](openloops.claims.html.md#openloops.claims.in_flight)): the GitHub side of "in flight".                                                   |
| [`vetoes`](#openloops.tools.vetoes)(\*[, days, owners, login])                  | How the owner answered the `agent-decided` issues opened in the last `days`: kept, vetoed, commented by hand, closed with no answer, or unanswered, and the veto rate ([`openloops.vetoes.veto_counts()`](openloops.vetoes.html.md#openloops.vetoes.veto_counts), ADR-010). |
| [`board_gather`](#openloops.tools.board_gather)(\*[, owners, exclude_owners, ...])    | Every open item that asks something of you, across owners: the board's input.                                                                                                                                                                                                                  |
| [`board_classify`](#openloops.tools.board_classify)(\*, candidates[, enriched, out])    | Task records: the heuristic classifier over gathered candidates, overlaid by richer ones.                                                                                                                                                                                                      |
| [`board_enrich`](#openloops.tools.board_enrich)(\*, work_dir, enriched[, publish_to]) | Fold classifier-brief records into the live board in one step (`ol board-enrich`).                                                                                                                                                                                                             |
| [`board_build`](#openloops.tools.board_build)(\*, records, out_dir[, ...])           | Write the phone task board (page, `tasks.json`, `runs.json`) into `out_dir`.                                                                                                                                                                                                                   |
| [`remind`](#openloops.tools.remind)(title, \*[, when, due, reveal, ...])        | Make a loop that comes back at `when` and push it to the phone then.                                                                                                                                                                                                                           |
| [`loops`](#openloops.tools.loops)(\*[, state, sort])                           | The loops, soonest first.                                                                                                                                                                                                                                                                      |
| [`loop_returned`](#openloops.tools.loop_returned)(ref, \*, source[, by])               | Record on loop `ref` that `source` (a later capture's URL) asked for it again: one `returned` event in its log, nothing else changed.                                                                                                                                                          |
| [`loop_link`](#openloops.tools.loop_link)(ref[, links])                            | Give open loop `ref` the addresses it lacks (`links`, and those its title mentions); the reminders already out change their words, with no new alert.                                                                                                                                          |
| [`relink`](#openloops.tools.relink)()                                           | [`loop_link()`](#openloops.tools.loop_link) for every open loop, from its own title and source.                                                                                                                                                                               |
| [`done`](#openloops.tools.done)(ref, \*[, note, only_source])                 | Close a loop (by id or a unique prefix) as done, cancelling its scheduled push.                                                                                                                                                                                                                |
| [`restore`](#openloops.tools.restore)(ref, \*[, note, by, only_source])          | Open a closed loop again (by id or a unique prefix): the undo of [`done()`](#openloops.tools.done) and [`cancel()`](#openloops.tools.cancel).                                                                                                        |
| [`snooze`](#openloops.tools.snooze)(ref, \*, when[, only_source, max_days])     | Bring a loop back at `when` (a duration or a time, as for [`remind()`](#openloops.tools.remind)); re-arms its push.                                                                                                                                                        |
| [`until_done`](#openloops.tools.until_done)(ref, \*[, issue])                       | Make open loop `ref` come back until it is done or `issue` closes.                                                                                                                                                                                                                             |
| [`remind_tick`](#openloops.tools.remind_tick)()                                      | Arm loops that came within three days, record those that fired, deliver late any missed one.                                                                                                                                                                                                   |
| [`method`](#openloops.tools.method)()                                           | The organising method in use: its name, places (lists), inbox, clarify questions and engage criteria.                                                                                                                                                                                          |
| [`clarify`](#openloops.tools.clarify)(answers)                                   | Where the method sends an item, given `answers` to its questions ({key: answer}).                                                                                                                                                                                                              |
| [`organise`](#openloops.tools.organise)(ref, place, \*[, project, contexts, ...]) | Move loop `ref` to `place` (one of the method's lists), setting what is given.                                                                                                                                                                                                                 |
| [`review`](#openloops.tools.review)(\*[, loops_sources])                        | The review packet: only the loops that need a decision, in the method's sections.                                                                                                                                                                                                              |
| [`engage`](#openloops.tools.engage)(\*[, context, minutes, energy, limit])      | What to do now: the method's best candidates (GTD: for this context, time and energy).                                                                                                                                                                                                         |
| [`capture`](#openloops.tools.capture)(title, \*[, by, source, quote])            | Capture an item for the owner as a proposal on the method's inbox (GTD: In).                                                                                                                                                                                                                   |
| [`cancel`](#openloops.tools.cancel)(ref, \*[, note, by, only_source])           | Withdraw a loop (GTD's trash: not done, no longer wanted), cancelling its scheduled push.                                                                                                                                                                                                      |
| [`page`](#openloops.tools.page)(session, \*[, focus, out, ...])               | One session rendered as a single page (ADR-016): read here, written only to `out`.                                                                                                                                                                                                             |
| [`who_made`](#openloops.tools.who_made)(target, \*[, source, limit, ...])         | The sessions that made, pushed or mentioned a pull request or branch, likeliest first.                                                                                                                                                                                                         |
| [`to_try`](#openloops.tools.to_try)([ref, state, tried_days, store, usage])     | What was built for the person and not tried yet, newest first ([`openloops.to_try`](openloops.to_try.html.md#module-openloops.to_try)).                                                                                                                                     |
| [`to_try_add`](#openloops.tools.to_try_add)(title, \*, what, how, off[, ...])       | Put one feature that was built, and is live, on the to-try list.                                                                                                                                                                                                                               |
| [`to_try_tried`](#openloops.tools.to_try_tried)(ref, \*[, note, by, by_id, store])    | The person says they tried item `ref`; `note` is what they thought of it.                                                                                                                                                                                                                      |
| [`to_try_drop`](#openloops.tools.to_try_drop)(ref, \*[, note, by, by_id, store])     | Take item `ref` off the to-try list, untried.                                                                                                                                                                                                                                                  |
| [`to_try_back`](#openloops.tools.to_try_back)(ref, \*[, by, by_id, store])           | Put a tried or dropped item back; only a use from now on marks it tried again.                                                                                                                                                                                                                 |

### openloops.tools.ROW_FIELDS *= ('session', 'source', 'state', 'title', 'ai_title', 'project', 'branches', 'started', 'ended', 'last_turn', 'turns', 'model', 'confidence', 'verified')*

The keys every [`ls()`](#openloops.tools.ls) row carries, whatever the digest happens to record.

### openloops.tools.blocked(`*`, resolve=True, owners=None, repos=None, query='is:blocked', limit=50, timeout=30.0, issues_source=None, blockers_source=None, loops_sources=None)

What your repositories are waiting on — and what is no longer waiting.

The sibling of [`owed()`](#openloops.tools.owed): an obligation points at a person, a blocker edge
points at another repository, and both are commitments nothing is watching. Lists
the open issues carrying a `blocked_by` dependency across `owners` (or exactly
the `repos` you name), resolves every edge, and reports three states:
`unblocked` (every blocker closed — the work is free and nobody has been told),
`blocked` (naming the foreign repository it waits on) and `unknown` (nothing
could be resolved). Nothing is ever closed, relabelled or written; see
[`openloops.blockers`](openloops.blockers.html.md#module-openloops.blockers) for what discovery costs and what it is measured to miss.

The result is an envelope rather than a list, because `listed=False` — discovery
itself failed — must not be readable as “nothing is waiting”.

Where a source of what *people* owe you is set (`loops_sources`, else the settings
file; [`openloops.outside`](openloops.outside.html.md#module-openloops.outside)), the envelope also has `people`: `{rows, problems}`,
each row with who, and for how many days.

```pycon
>>> report = blocked(issues_source=[], blockers_source={})
>>> report['listed'], report['counts']['total']
(True, 0)
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.board_build(`*`, records, out_dir, candidates=None, reviews=None, run_specs=None, run_extras=None, title='Phone Task Board', session=None, read_only_orgs=None, machine=None, store='artifact', api=None, moved_to=None, links=None)

Write the phone task board (page, `tasks.json`, `runs.json`) into `out_dir`.

`records` are task-record JSON files (globs allowed); `candidates` supply the
creation dates; `reviews` are `{id, review}` record files (globs allowed) that
set only each matching record’s `review`; `run_specs` replaces the packaged run specs and `run_extras` (a
JSON object keyed by run) overlays deployment-specific prompts and tables. Writes
only into `out_dir`; publishing and the receiving side are the skill’s job.
`store='http'` with `api` wires the page to a self-hosted board store API
instead of the claude.ai Artifact store; `moved_to` builds a forwarding page.
`links` is a JSON file of name-and-address pairs shown as a row in the page’s
header (and kept in `board.json`); without it the page is unchanged.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.board_classify(`*`, candidates, enriched=None, out=None)

Task records: the heuristic classifier over gathered candidates, overlaid by richer ones.

`candidates` are JSON files from [`board_gather()`](#openloops.tools.board_gather); `enriched` are record
files written by the classifier brief (globs allowed), which win over the heuristic
record for the same item. `out` writes the merged records there.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.board_enrich(`*`, work_dir, enriched, publish_to=None)

Fold classifier-brief records into the live board in one step (`ol board-enrich`).

`enriched` are record files (globs allowed) written by the classifier brief. Only
records whose id is still on the live board are folded; each replaces the heuristic
record, the folded ids leave `new-items.json`, and the board is rebuilt with its
saved settings and published like a refresh. Writes into `work_dir` and
`publish_to`; no sweep, no model.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.board_gather(`*`, owners=None, exclude_owners=None, exclude_repos=None, label='manual-task', searches=None, review_prs=False, limit=1000, timeout=30.0, out=None, run_gh=None)

Every open item that asks something of you, across owners: the board’s input.

Sweeps the `label` (`manual-task`) per owner with no 50-row cap, plus the named
`searches` (`decide`, `needs-user`, `agent-decided`) and, with `review_prs`, the PRs waiting
on your review. `out` also writes the envelope there as JSON. Read-only.

```pycon
>>> board_gather(owners=['acme'], run_gh=lambda args, *, timeout: '[]')['listed']
True
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.cancel(ref, `*`, note=None, by=None, only_source=None)

Withdraw a loop (GTD’s trash: not done, no longer wanted), cancelling its scheduled push.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.capture(title, `*`, by=None, source=None, quote=None)

Capture an item for the owner as a proposal on the method’s inbox (GTD: In). Never pushed.

`source` is where it came from (a URL or a session name), `quote` the owner’s
words. It stays a proposal until the owner accepts it (`organise --accept`).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.clarify(answers)

Where the method sends an item, given `answers` to its questions ({key: answer}).

Pure: nothing is stored. Returns `{place, changes, do_now, close, why}`; apply it
with [`organise()`](#openloops.tools.organise), or [`cancel()`](#openloops.tools.cancel) when `close` is `canceled` (trash).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.dashboard(`*`, verify=True, resolve=True, owners=None, repos=None, limit=1000, candidate_limit=50, max_sessions=40, title='Open Loops Board', standalone=True, path=None, made_at=None, owed_report=None, blocked_report=None, sessions=None, digests_store=None, published_report=None, published_limit=50, claimed=False, claimed_report=None)

All three answers as one self-contained HTML page, for looking at rather than reading.

Runs [`owed()`](#openloops.tools.owed), [`blocked()`](#openloops.tools.blocked) and [`ls()`](#openloops.tools.ls), then renders
[`openloops.dashboard.render_dashboard()`](openloops.dashboard.html.md#openloops.dashboard.render_dashboard) over what they returned. The page is a
**snapshot**: it stamps the moment it was made and states, in its largest type, that
it has checked nothing since — because a published page cannot. Nothing is written
to GitHub, here or anywhere in openloops.

`path` also writes the page there, scrubbed, and reports where it went.
`standalone=False` returns the same page without the document scaffold, for a host
that supplies its own `<head>`.

Each read is a seam: pass `owed_report=`, `blocked_report=`, `sessions=` or
`published_report=` and that one is not performed. With all four passed this
reaches no network and needs no `gh` or `annals`, which is how the tests run.
The “Handed to you” register (recent annals documents per session) comes from
[`published()`](#openloops.tools.published); pass `published_report=False` to leave it off the page.
`claimed=True` (or a `claimed_report=` from [`in_flight()`](#openloops.tools.in_flight)) adds the “Claimed on
GitHub” register: the issues claimed `In progress` and who holds them. Off by default.

`counts` comes back alongside the page and carries `null` — not `0` — for any
figure that could not be established, so a caller reading the JSON is held to the
same three-state rule as a reader looking at the page.

```pycon
>>> result = dashboard(owed_report={'listed': True, 'counts': {'open': 0}, 'rows': []},
...                    blocked_report={'listed': False, 'error': 'no gh'},
...                    sessions=[], made_at='2026-01-01T00:00:00Z')
>>> result['counts']['free_to_proceed'] is None, result['counts']['unknown'] is None
(True, True)
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.done(ref, `*`, note=None, only_source=None)

Close a loop (by id or a unique prefix) as done, cancelling its scheduled push.

`only_source`: touch only a loop whose `source.ref` is that (a surface’s own).
A manual task is reported with `task_done()`, which no surface reaches but `ol`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.engage(`*`, context=None, minutes=None, energy=None, limit=None)

What to do now: the method’s best candidates (GTD: for this context, time and energy).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.icebox(ref, `*`, until=None, why='', dry_run=False)

Put the open issue `ref` in the icebox until `until` (a date or `90d`, `3m`;
none: 90 days): the `icebox` label and one dated comment, and the reminders tied
to it that would come back sooner wait until that date (09:00). Returns the writer’s
row ([`openloops.closer.icebox_issue()`](openloops.closer.html.md#openloops.closer.icebox_issue)) plus `loops` (`openloops.remind.follow_issue()`).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.iceboxed(`*`, due_only=False, owners=None)

The open issues in the icebox (ADR-027) across the configured owners, each with its
revisit date and whether it is due, soonest first, the board’s excluded repositories
left out. `due_only`: only those whose date has come (the weekly review’s list:
thaw or close each). Reads only.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.in_flight(`*`, owners=None, stale_days=14)

The issues claimed `In progress` across the owners, with who holds each and the
stale ones named ([`openloops.claims.in_flight()`](openloops.claims.html.md#openloops.claims.in_flight)): the GitHub side of “in flight”.
Reads only. `listed` is false when nothing could be read.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.loop_link(ref, links=None)

Give open loop `ref` the addresses it lacks (`links`, and those its title
mentions); the reminders already out change their words, with no new alert.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.loop_returned(ref, `*`, source, by='owner')

Record on loop `ref` that `source` (a later capture’s URL) asked for it again:
one `returned` event in its log, nothing else changed. The pile’s `repeat` plan
names this step (`loop_returned`). Recording a source twice changes nothing.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.loops(`*`, state='open', sort='soonest')

The loops, soonest first. `state`: `open` (default), `closed`, `all`, or an A2A state.

`sort="returns"`: the loops whose want came back most often first (#361).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.ls(`*`, state='open', source=None, project=None, confidence=None, limit=20, digests_store=None)

The digests in the store, newest last-turn first.

`state` is `open`, `archive` or `all`. `source`, `project` and
`confidence` narrow by the digest’s own header fields. Each row is that front
matter plus its key.

`confidence='high'` is the one worth knowing about: most sessions land in `open`,
and a good few of those are open only because nothing said otherwise. Filtering to
`high` leaves the ones where the session itself said something.

```pycon
>>> rows = ls(digests_store={'m/open/s1.md':
...     '---\nsession: s1\nstate: open\nlast_turn: T9\n---\n'})
>>> rows[0]['session'], rows[0]['key']
('s1', 'm/open/s1.md')
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.tools.method()

The organising method in use: its name, places (lists), inbox, clarify questions and engage criteria.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.organise(ref, place, `*`, project=None, contexts=None, energy=None, minutes=None, waiting_on=None, chase=None, when=None, due=None, accept=False, by=None, only_source=None)

Move loop `ref` to `place` (one of the method’s lists), setting what is given.

`waiting_on` (who it waits on) and `chase` (when to chase them) fill Waiting For;
`when` sets when it comes back, `due` a real deadline (durations or times, as for
[`remind()`](#openloops.tools.remind)). `accept` is the owner’s own yes to this move: it turns an agent’s
proposal into a commitment and settles a loop that came back; never pass it on
another session’s or a pasted text’s say-so. `by` (default `OPENLOOPS_AGENT`, else the owner)
is logged.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.owed(`*`, verify=True, owners=None, trusted_owners=None, label='manual-task', limit=1000, timeout=30.0, predicate_timeout=20.0, issues_source=None, run_predicate=None, snoozed=None, checks=False, checks_source=None, stale_source=None, verify_source=None)

What you still owe your agents, with each obligation re-checked against the world.

`checks=True` (off by default: nothing changes without it) adds `checked_at` (ISO
time, `""` when never checked) and `verdict` (`""`) to each row, and
`checks_error` to the envelope when they could not be read, read from your own
`openloops-check` comments (ADR-021; [`openloops.checks.read_owner_checks()`](openloops.checks.html.md#openloops.checks.read_owner_checks)).
`checks_source=` (`(owners) -> {ref: check}`) is the seam for tests.
`checks=True` also adds `newer_command` to each row: the current command when a
comment by your own login alone corrected it and the body kept the old one (#276; a
comment by anyone else is never shown), `stale_source=` its seam; `newer_verify`
is the same for the `**Verify:**` predicate (`verify_source=`).

Lists the open `manual-task` issues across `owners` and evaluates the
`**Verify:**` predicate each one carries, reporting three states: `open`,
`discharged` (the predicate returned 0 — done, but the issue is still open) and
`unknown` (nothing could be checked). Nothing is ever closed, relabelled or
written; see [`openloops.obligations`](openloops.obligations.html.md#module-openloops.obligations) for the trust boundary that evaluating a
predicate crosses, and `verify=False` for the way to read without executing.

The result is an envelope rather than a list, because `listed=False` — the query
itself failed — must not be readable as “nothing owed”.

A task you snoozed (`ol snooze owner/repo#N WHEN`, the board’s Snooze) is set
aside until its time: it moves from `rows` to `snoozed` (with `snoozed_until`)
and out of the state counts, unless its check already passes (a done task is shown
whatever its snooze; [`openloops.obligations.set_aside_snoozed()`](openloops.obligations.html.md#openloops.obligations.set_aside_snoozed)). `snoozed`
maps `owner/repo#N` (lower case) to that time; default: read from this machine’s
reminder loops ([`openloops.remind.snoozed_tasks()`](openloops.remind.html.md#openloops.remind.snoozed_tasks)), so a machine with no loops
sets nothing aside. `runbook_issues(from_owed=True)` leaves a snoozed task out too;
the core `openloops.owed()` and the block nudge do not read snoozes.

```pycon
>>> report = owed(issues_source=[], run_predicate=lambda command: 0, snoozed={})
>>> report['listed'], report['counts']['total'], report['snoozed']
(True, 0, [])
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.page(session, `*`, focus=None, out=None, transcript_source=None, max_bytes=None)

One session rendered as a single page (ADR-016): read here, written only to `out`.

`session` is a session id or a unique prefix of one; `focus` the id of a turn’s
prompt record (the page’s anchor is `t-<id>`, see
[`openloops.session_page.turn_anchor()`](openloops.session_page.html.md#openloops.session_page.turn_anchor)). With `out` the page is written there
and the result holds no html; without it the result carries `html`. The package
never publishes a page: it is the words of a session, to be kept where only their
owner can read it.

```pycon
>>> page('nope', transcript_source={})
Traceback (most recent call last):
...
KeyError: "no transcript for session 'nope'"
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.published(`*`, limit=50, session=None, source=None)

What your agents handed you lately: recently published annals documents, per session.

The sibling of [`owed()`](#openloops.tools.owed), read from the documents sessions published with
`annals publish --session <name>`. Nothing is written. `source` is the seam: the
documents themselves, or a callable returning them; by default `annals ls` is run,
and when annals is absent the result says `listed=False` rather than listing nothing.

```pycon
>>> published(source=[])['listed']
True
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.relink()

[`loop_link()`](#openloops.tools.loop_link) for every open loop, from its own title and source.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.remind(title, `*`, when=None, due=None, reveal=False, source=None, daily_cap=None, place=None, waiting_on=None, until_done=False, issue=None, idempotency_key=None, links=None)

Make a loop that comes back at `when` and push it to the phone then.

`idempotency_key`: a retried call with the same key returns the loop the first
call made (`replayed: true`) instead of making a second reminder and a second push;
the same key with a different title, time or place is refused.

`until_done` (or `issue`, `owner/repo#N`) makes it come back after each push,
daily at that time of day, every 3 days after a week, until `ol done` drops it or
the issue is closed; without `when` it first comes at the owner’s morning time.

`when` is a duration (`20m`, `3h`, `2d`) or a time (`15:30`, an ISO date or
date-time; naive means the owner’s zone). Within three days it is scheduled on ntfy at
once, so it fires even if this machine sleeps. Without `when` the loop is only
listed. `reveal` lets the title travel in the push (ntfy.sh is a public relay: short
labels only). `source` is where the ask came from (a URL or a session name). The
result’s `echo` is the line to repeat to the owner. `place` files it on one of
the organising method’s lists (GTD: `next` by default, or `someday`, `waiting`…;
see [`method()`](#openloops.tools.method)); on `waiting`, `waiting_on` says on whom.

`links`: the addresses of what it is about (https, `owner/repo#N`, or `LABEL=`
either), which the reminder shows as something to tap on private channels only; those
the title mentions are found by themselves, and `links_missing` names what it points
at that has no address.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.remind_tick()

Arm loops that came within three days, record those that fired, deliver late any missed one.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.restore(ref, `*`, note=None, by=None, only_source=None)

Open a closed loop again (by id or a unique prefix): the undo of [`done()`](#openloops.tools.done) and
[`cancel()`](#openloops.tools.cancel). Pushes nothing now; a reminder still ahead is scheduled again.
Not named `reopen`: that is a word for an issue, and no verb here is named for a
write on GitHub (ADR-012).

`only_source` as for [`done()`](#openloops.tools.done). Not for a manual task, whose issue is reopened
on GitHub.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.review(`*`, loops_sources=None)

The review packet: only the loops that need a decision, in the method’s sections.

With what other people owe the person, from the sources the settings file names, or
`loops_sources` (`{name: callable}`, [`openloops.outside`](openloops.outside.html.md#module-openloops.outside)); a source that
could not be read is said under `problems`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.show(session, `*`, source=None, digests_store=None)

One digest in full, found by session id or by a unique prefix of one.

An exact id always wins over a prefix, so a session whose id happens to be a prefix
of another stays reachable. `source` narrows a store that several machines write
into, where the same session can legitimately appear more than once.

```pycon
>>> store = {'m/open/abcdef.md': '---\nsession: abcdef\n---\nbody'}
>>> show('abc', digests_store=store)['key']
'm/open/abcdef.md'
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.snooze(ref, `*`, when, only_source=None, max_days=None)

Bring a loop back at `when` (a duration or a time, as for [`remind()`](#openloops.tools.remind)); re-arms its push.

`only_source` as for [`done()`](#openloops.tools.done); `max_days` refuses a time further ahead than that.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.status(`*`, source=None, since_days=None, digests_store=None, transcript_source=None)

Where everything is, how much of it there is, and how stale the cache is.

Reports the cache’s age because a read served from a cache that nothing has
refreshed is the failure openloops is built to avoid — a periodic job that died
leaves a confident, months-old answer behind, and the only defence is saying how
old the answer is.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.sync(`*`, source=None, since_days=None, force=False, transcript_source=None, digests_store=None, state_dir=None)

Read what changed in the sessions and write the digests. Returns a summary.

`since_days` bounds the scan to recently-modified transcripts; `force`
re-derives everything, which must produce an identical store.

`state_dir` scopes the change-detection cache. It matters because the seams do
not isolate on their own: swapping `transcript_source` for a fixture and leaving
the cache alone writes the fixture’s revisions into the caller’s real one.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.thaw(ref, `*`, dry_run=False)

Take issue `ref` out of the icebox: the label goes, one comment says so, and the
reminders tied to it that wait past tomorrow 09:00 come back then.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.to_try(ref=None, `*`, state='listed', tried_days=14, store=None, usage=None)

What was built for the person and not tried yet, newest first ([`openloops.to_try`](openloops.to_try.html.md#module-openloops.to_try)).

Reads what was used first, and marks an item tried when the person used its feature.
`ref` keeps one item (its id, or words of its title). `state`: `listed` (to try,
and what was tried in the last `tried_days`), `all`, or one state. Returns
`items`, `to_try` (how many wait) and `problems`. Nothing here is owed.

```pycon
>>> to_try(store={})["to_try"]
0
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.to_try_add(title, `*`, what, how, off, features=None, link=None, source=None, built=None, replace_it=False, by=None, store=None)

Put one feature that was built, and is live, on the to-try list. `features` are
the names (`app/feature`) whose use by the person marks it tried.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.to_try_back(ref, `*`, by=None, by_id=False, store=None)

Put a tried or dropped item back; only a use from now on marks it tried again.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.to_try_drop(ref, `*`, note=None, by=None, by_id=False, store=None)

Take item `ref` off the to-try list, untried. [`to_try_back()`](#openloops.tools.to_try_back) undoes it.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.to_try_tried(ref, `*`, note=None, by=None, by_id=False, store=None)

The person says they tried item `ref`; `note` is what they thought of it.
`by_id`: *ref* is an id and nothing else, never words of a title.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.triage(refs=(), `*`, dims=())

What a triage still has to judge, per dimension, and where the judged items go
([`openloops.triage`](openloops.triage.html.md#module-openloops.triage), ADR-033). Reads GitHub and the local record; writes nothing.

`refs`: only these items (default: every reminder, task, capture and ask of Needs me).
`dims`: only these dimensions. Returns `{items, rows, left, to, problems}`: a row is
`{id, url, title, due: [{dim, reason}], to, why, judged: {dim: value}}`, with `told`
(`openloops.triage.told()`: each value, why, by which pass and when) for `refs`;
`left` counts, per dimension, the reasons; `to` counts the destinations.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.triage_batches(folder, `*`, dims=(), refs=(), size=25)

Write what is left to judge to `folder` (new or empty, and not in a git checkout:
the files hold the items’ text, private ones included), one JSON batch per reader, each
with its instructions. Hand each to a reader, then give its answers to
[`triage_import()`](#openloops.tools.triage_import). Returns `{files, items, problems}`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.triage_export()

Every judgement kept, for another machine’s [`triage_import()`](#openloops.tools.triage_import): `{rows,
problems}`, oldest first, `problems` naming the files that could not be read.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.triage_import(text, `*`, batch='', by='', model='', dry_run=False)

Add judgements to the record: `text` is JSON lines, or one JSON array. With
`batch` (a file [`triage_batches()`](#openloops.tools.triage_batches) wrote), they are a reader’s answers to it,
`by` names the pass and `model` the reader. Lines without a fingerprint have their
item read again. Nothing is ever replaced. Needs me lists the items judged here until
the next full triage (`triage_places()`). Returns
[`openloops.triage.import_rows()`](openloops.triage.html.md#openloops.triage.import_rows)’s counts, and `problems`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.until_done(ref, `*`, issue=None)

Make open loop `ref` come back until it is done or `issue` closes.

Its next push keeps its time; after each push it re-arms (daily at that time of day,
every 3 days after a week), the push counting how often it has asked. `ol done REF`
drops it.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.vetoes(`*`, days=30, owners=None, login=None)

How the owner answered the `agent-decided` issues opened in the last `days`:
kept, vetoed, commented by hand, closed with no answer, or unanswered, and the veto
rate ([`openloops.vetoes.veto_counts()`](openloops.vetoes.html.md#openloops.vetoes.veto_counts), ADR-010). `login` is the owner’s GitHub
login (default: the one `gh` is signed in as). Reads only.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.tools.who_made(target, `*`, source=None, limit=10, provenance_store=None, digests_store=None)

The sessions that made, pushed or mentioned a pull request or branch, likeliest first.

`target` is a PR URL, `owner/repo#N`, or a branch name. Each row adds the
session’s digest title when there is one, so the answer reads without a second call.
Reads no transcript: the index is what `ol sync` wrote.

```pycon
>>> prov = {'m/s1.json': '{"session": "s1", "source": "m", "refs": '
...         '[{"kind": "pr", "ref": "o/r#7", "role": "created", "at": "T", "cwd": ""}]}'}
>>> [r['session'] for r in who_made('o/r#7', provenance_store=prov, digests_store={})]
['s1']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]
