# openloops.sweep_close

The sweep, when nobody reported (ADR-015 §6, #82): close an unreported manual task
whose check has passed, only when that is safe; otherwise say “looks done”.

A periodic pass (`ol sweep-close`) re-runs every open task’s `**Verify:**` check
through [`openloops.obligations.owed()`](openloops.obligations.html.md#openloops.obligations.owed) and keeps what it saw in a small local store,
one JSON record per task ([`observations_store()`](#openloops.sweep_close.observations_store)). A task whose check passes is
closed by the sweep only when all of these hold ([`decide()`](#openloops.sweep_close.decide)):

1. an agent filed it (its body ends with the `<!-- needs-human -->` marker, alone on
   its line, outside fenced code: `openloops.task_lint.marker_lines()`);
2. it is in the person’s own tracker (the writer’s five conditions,
   [`openloops.closer.refusal()`](openloops.closer.html.md#openloops.closer.refusal), checked again at the close);
3. its check is a pure read (`owed` runs no other);
4. its check, the same command as now, was observed failing at least once since it was
   filed (a Verify line edited since starts the record again);
5. it then passed, and passed again at least [`DFLT_MIN_GAP`](#openloops.sweep_close.DFLT_MIN_GAP) later, with no fail and
   no unknown result between.

Otherwise the row says “looks done” and names what is missing: the close is the
person’s one tap. [`recheck_closed()`](#openloops.sweep_close.recheck_closed) re-runs the checks of the tasks closed in the
last week, so a false Done comes back into view; it reads only (reopening is the
person’s call).

The sweep writes only through [`openloops.closer`](openloops.closer.html.md#module-openloops.closer), and only with `close=True`;
without it, it decides and records what it saw, and writes nothing to GitHub. Nothing in
the core imports this module.

### Module Attributes

| [`DFLT_MIN_GAP`](#openloops.sweep_close.DFLT_MIN_GAP)      | "some minutes apart").                                                                |
|--------------------------------------------------------------------|---------------------------------------------------------------------------------------|
| [`DFLT_RECHECK_DAYS`](#openloops.sweep_close.DFLT_RECHECK_DAYS) | How far back [`recheck_closed()`](#openloops.sweep_close.recheck_closed) looks. |
| [`AGENT_MARKER`](#openloops.sweep_close.AGENT_MARKER)      | What says an agent filed the task (the needs-human skill's marker).                   |

### Functions

| [`decide`](#openloops.sweep_close.decide)(row, record, \*, agent_filed[, ...])       | `(CLOSE, [])` when the sweep may close this task, `(LOOKS_DONE, missing)` when its check passes but a condition of ADR-015 §6 is not met, `("", [])` when its check does not pass.                                   |
|----------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`observations_store`](#openloops.sweep_close.observations_store)([rootdir])                     | Where the sweep keeps what it saw: `<data dir>/observations/<owner>/<repo>/<N>.json`.                                                                                                                                |
| [`agent_filed`](#openloops.sweep_close.agent_filed)(body)                                 | Whether *body* ends with the needs-human marker, alone on its line, outside fenced code (what [`openloops.task_lint`](openloops.task_lint.html.md#module-openloops.task_lint) counts as the marker). |
| [`check_id`](#openloops.sweep_close.check_id)(command)                                 | What a record binds to: a short hash of the check's command (`""` for none).                                                                                                                                         |
| [`observe`](#openloops.sweep_close.observe)(record, state, now, \*[, check])          | *record* after one look at the task's check.                                                                                                                                                                         |
| [`recheck_closed`](#openloops.sweep_close.recheck_closed)(\*[, owners, days, issues, ...])   | The manual tasks closed as completed in the last *days* whose check fails now, or gives no answer: a Done that was not done.                                                                                         |
| [`sweep_and_close`](#openloops.sweep_close.sweep_and_close)(\*[, close, owners, issues, ...]) | One pass: re-check every open manual task, record what was seen, and decide.                                                                                                                                         |

### openloops.sweep_close.AGENT_MARKER *= '<!-- needs-human -->'*

What says an agent filed the task (the needs-human skill’s marker).

### openloops.sweep_close.DFLT_MIN_GAP *= datetime.timedelta(seconds=600)*

“some
minutes apart”).

* **Type:**
  Two passes at least this far apart before the sweep closes a task (ADR-015 §6

### openloops.sweep_close.DFLT_RECHECK_DAYS *= 7*

How far back [`recheck_closed()`](#openloops.sweep_close.recheck_closed) looks.

### openloops.sweep_close.agent_filed(body)

Whether *body* ends with the needs-human marker, alone on its line, outside fenced
code (what [`openloops.task_lint`](openloops.task_lint.html.md#module-openloops.task_lint) counts as the marker).

```pycon
>>> agent_filed("Ask.\n\n<!-- needs-human -->\n")
True
>>> agent_filed("Agents write `<!-- needs-human -->` at the end.")
False
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### openloops.sweep_close.check_id(command)

What a record binds to: a short hash of the check’s command (`""` for none).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.sweep_close.decide(row, record, `*`, agent_filed, reads_only=True, min_gap=datetime.timedelta(seconds=600), now=None, refusal_ttl=datetime.timedelta(days=1))

`(CLOSE, [])` when the sweep may close this task, `(LOOKS_DONE, missing)` when
its check passes but a condition of ADR-015 §6 is not met, `("", [])` when its check
does not pass. *record* is the task’s record after this look ([`observe()`](#openloops.sweep_close.observe));
*reads_only*, whether the write guard’s allowlist knows the check to only read (it runs
unattended on every pass). Pure.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### openloops.sweep_close.observations_store(rootdir=None)

Where the sweep keeps what it saw: `<data dir>/observations/<owner>/<repo>/<N>.json`.

* **Return type:**
  [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.sweep_close.observe(record, state, now, `*`, check='')

*record* after one look at the task’s check. Pure.

A record holds the `check` it was made with ([`check_id()`](#openloops.sweep_close.check_id)); a different check
starts it again. A fail sets `last_failed` (and `failed`, the first one seen) and
clears the passes; a pass keeps the first pass since then and the latest one; anything
else (`unknown`: the check could not answer) clears the passes, since it may have
hidden a fail.

```pycon
>>> day = lambda d: datetime(2026, 12, d, tzinfo=timezone.utc)
>>> r = observe({}, 'open', day(1))
>>> for d in (2, 3, 4):
...     r = observe(r, 'discharged', day(d))
>>> r['last_failed'], r['passes']
('2026-12-01T00:00:00Z', ['2026-12-02T00:00:00Z', '2026-12-04T00:00:00Z'])
>>> observe(r, 'discharged', day(5), check='other')['passes']
['2026-12-05T00:00:00Z']
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.sweep_close.recheck_closed(`*`, owners=None, days=7, issues=None, owed=None, now=None)

The manual tasks closed as completed in the last *days* whose check fails now, or gives no answer: a
Done that was not done. Reads only; each row is `{ref, title, state, evidence}`.

`issues=` defaults to a `gh` search of the tasks closed since then; an owner the
search could not read, or one with more closed tasks than one search returns, is a
row of its own with `state` `?`, and so is a task whose check gave no answer, so a
silent “nothing to reopen” never hides it.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.sweep_close.sweep_and_close(`*`, close=False, owners=None, issues=None, store=None, owed=None, closer=None, now=None, min_gap=datetime.timedelta(seconds=600))

One pass: re-check every open manual task, record what was seen, and decide.

Returns `{"rows": [...], "closed": [...], "looks_done": [...]}`: each row is
`{ref, title, state, decision, missing, action, reason}`. On a `close` decision
the writer is asked, for real with `close=True` and as a dry run without (its own
conditions and the check once more, nothing written): `action` is its answer
(`closed`, `refused`, `open`, `error`…) and `reason` its reason; a task it
would not close is listed as “looks done” with that reason. A task whose record cannot
be read or written is reported (`action` `error`) and the pass goes on.

Seams: `issues=` (default: `gh` search of the open `manual-task` issues of
*owners*), `store=` ([`observations_store()`](#openloops.sweep_close.observations_store)), `owed=`
([`openloops.obligations.owed()`](openloops.obligations.html.md#openloops.obligations.owed)), `closer=` (a `closer.report`-shaped call
for one ref, default the real writer).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]
