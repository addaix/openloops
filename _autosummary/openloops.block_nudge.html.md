# openloops.block_nudge

One daily reminder while a manual task blocks other work (ADR-015 §5).

A task that blocks something is not forgotten, and costs one push a day however many
there are: the reminder says how many tasks block how many issues and how old the oldest
task is, and names none of them (the push crosses a public relay). It is the pile’s nudge
([`openloops.pile.nudge()`](openloops.pile.html.md#openloops.pile.nudge)) over a different count: the blocking edges come from
`openloops.blockers.blocked_edges()`, the open tasks from [`openloops.obligations.owed()`](openloops.obligations.html.md#openloops.obligations.owed).

Idempotent, for a timer. While some open manual task is a blocker of an open issue and no
reminder is still to come (or was made within a day), it closes the ones that already fired
and makes one for the next `at` (a daily cap of one applies in the runner). When nothing
is blocked any more, every open one is withdrawn: closing the last blocking task cancels
the pending reminder. A task that blocks nothing never produces a push. Imported by nothing
in the core; it reads GitHub (through the two seams) and writes only reminder loops.

```pycon
>>> from datetime import datetime, timezone
>>> class Loops:
...     made = []
...     def loops(self, state="all"): return {"loops": []}
...     def remind(self, title, **kw): self.made.append(title); return {"id": "L1"}
...     def done(self, *a, **kw): pass
>>> edges = {"o/r#9": ["o/r#1", "o/r#2"], "o/r#8": ["o/r#1"]}
>>> tasks = [{"repo": "o/r", "number": 1, "age_days": 4.2}, {"repo": "o/r", "number": 2, "age_days": 1.0}]
>>> report = nudge(edges=lambda **kw: edges, owed_rows=lambda **kw: tasks, loops_api=Loops())
>>> (report["tasks"], report["blocked"], Loops.made)
(2, 2, ['2 tasks block 2 issues, oldest 4d'])
```

### Module Attributes

| [`NUDGE_SOURCE`](#openloops.block_nudge.NUDGE_SOURCE)   | The `source.ref` of the loops this module makes; it only ever closes its own.   |
|-----------------------------------------------------------------|---------------------------------------------------------------------------------|

### Functions

| [`blocking`](#openloops.block_nudge.blocking)(edges, open_tasks)                    | `(tasks, issues)`: the open manual tasks that block something, and what they block.   |
|-------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------|
| [`nudge`](#openloops.block_nudge.nudge)(\*[, at, owners, edges, owed_rows, ...]) | Keep one count-only reminder coming while an open manual task blocks an open issue.   |

### openloops.block_nudge.NUDGE_SOURCE *= 'blocking-nudge'*

The `source.ref` of the loops this module makes; it only ever closes its own.

### openloops.block_nudge.blocking(edges, open_tasks)

`(tasks, issues)`: the open manual tasks that block something, and what they block.

`edges` maps a blocked issue to its open blockers (`None`: unknown, counted as
nothing); `open_tasks` maps an open task’s `owner/repo#N` to its age in days. A
blocker that is not an open manual task (a pull request, an ordinary issue) is not
ours to remind about.

```pycon
>>> blocking({"o/r#9": ["o/r#1", "o/r#5"], "o/r#8": None}, {"o/r#1": 2.0})
(['o/r#1'], ['o/r#9'])
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### openloops.block_nudge.nudge(`*`, at='09:00', owners=None, edges=None, owed_rows=None, loops_api=None, now=None, issue_source=None)

Keep one count-only reminder coming while an open manual task blocks an open issue.

`edges` (default `openloops.blockers.blocked_edges()`) and `owed_rows` (default
[`openloops.obligations.owed()`](openloops.obligations.html.md#openloops.obligations.owed) without running the checks) are the two reads;
`loops_api` (default [`openloops.tools`](openloops.tools.html.md#module-openloops.tools)) makes and closes the loops. Unreadable
edges or tasks change nothing (a failed read is not “nothing is blocked”). Returns
`{tasks, blocked, oldest_days, made, closed}`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]
