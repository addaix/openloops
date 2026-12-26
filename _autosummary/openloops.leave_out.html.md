# openloops.leave_out

Leave whole tasks out of a batch and approve the rest (#550).

A batch (`openloops.tools.runbook_issues()`) is one plan of several tasks on one yes.
[`without()`](#openloops.leave_out.without) cuts tasks out of the very plan that was shown: what stays is a plan of its
own, with its own hash, and that is what gets approved. There is no approval with exceptions
beside it. A left-out task is not declined: it stays open, nothing is written on its issue,
and [`record()`](#openloops.leave_out.record) keeps the day, the plan and the reason, which the next batch tells once
what stays was approved ([`left_before()`](#openloops.leave_out.left_before)).

A batch and all that was ever cut from it are one family ([`family()`](#openloops.leave_out.family)): they hold the same
tasks. So one yes ends the choice between them: a plan made before another of its family was
approved is no longer the plan to approve or to run ([`approved_since()`](#openloops.leave_out.approved_since),
`openloops.runbook_run.not_current()`), whichever was cut from which, and in any order.

[`task_prompt()`](#openloops.leave_out.task_prompt) is the text to hand any agent session about a task one is not sure of:
its link, its commands, its check and what the reviewer said, quoted as data and passed
through [`openloops.egress`](openloops.egress.html.md#module-openloops.egress).

A task is named by its issue (`owner/repo#N`), or by its own command when it has none.

```pycon
>>> from openloops.runbook import Step
>>> p = Plan("batch-1", "d", steps=[Step("i1.s1", "o/r#4", "a"), Step("i2.s1", "o/r#5", "b")])
>>> rest, ids = without(p, ["o/r#4"])
>>> [(s.id, s.issue) for s in rest.steps], ids
([('i1.s1', 'o/r#5')], {'i2.s1': 'i1.s1'})
```

### Functions

| [`without`](#openloops.leave_out.without)(plan, tasks)                          | *plan* without *tasks*, and `{old step id: new step id}` for what stays.                                                                                                                                                   |
|------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`smaller_row`](#openloops.leave_out.smaller_row)(row, \*, plan, digest, ids)       | The batch *row* of what stays (*ids*, [`without()`](#openloops.leave_out.without)'s), under its own plan and hash.                                                                                          |
| [`tasks_of`](#openloops.leave_out.tasks_of)(row)                                 | The tasks of a batch *row* in its order, each `{key, task, title, steps}`.                                                                                                                                                 |
| [`named_tasks`](#openloops.leave_out.named_tasks)(words, row)                       | The tasks of the batch *row* that *words* name: `44`, `#44`, `owner/repo#44` or a key (`u1`).                                                                                                                              |
| [`parse_leave_out`](#openloops.leave_out.parse_leave_out)(typed)                        | `(tasks, reason)` of `leave out 44 65 because not yet`; `None` for other text.                                                                                                                                             |
| [`record`](#openloops.leave_out.record)(tasks, \*, shown, rest[, reason, now]) | Keep that *tasks* were left out of the plan *shown*, and that *rest* is what stays; with those left out before to get to *shown*.                                                                                          |
| [`family`](#openloops.leave_out.family)(plan_id, store)                        | The ids of the batches that hold the same tasks as *plan_id* because one was cut from another, itself (or the plan it is a half of) included: all it was cut from, however many cuts ago, and all that was cut from those. |
| [`approved_since`](#openloops.leave_out.approved_since)(plan, \*, store)               | The id of another batch of *plan*'s family that was approved after *plan* was made, or `""`.                                                                                                                               |
| [`left_before`](#openloops.leave_out.left_before)(store)                            | `{task: when, from what and why it was last left out}`, of what stayed and was then approved.                                                                                                                              |
| [`task_prompt`](#openloops.leave_out.task_prompt)(task)                             | What a prompt says of one task of [`tasks_of()`](#openloops.leave_out.tasks_of), to go after `PROMPT_HEAD`.                                                                                                  |

### openloops.leave_out.approved_since(plan, `*`, store)

The id of another batch of *plan*’s family that was approved after *plan* was made, or
`""`. `ValueError` when an approval in the family cannot be read.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.leave_out.family(plan_id, store)

The ids of the batches that hold the same tasks as *plan_id* because one was cut from
another, itself (or the plan it is a half of) included: all it was cut from, however
many cuts ago, and all that was cut from those. Not a batch that only shares a part with
one of them.

* **Return type:**
  [`set`](https://docs.python.org/3/builtins/stdtypes.html#set)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.leave_out.left_before(store)

`{task: when, from what and why it was last left out}`, of what stayed and was then
approved. A record that cannot be read is passed over: it only informs.

```pycon
>>> from openloops.runbook import Step
>>> kept, day = {}, datetime(2026, 12, 26, tzinfo=timezone.utc)
>>> shown = Plan("batch-1", "d", steps=[Step("i1.s1", "o/r#4", "a"), Step("i2.s1", "o/r#5", "b")])
>>> rest, _ = without(shown, ["o/r#4"])
>>> record(["o/r#4"], shown=shown, rest=rest, reason="not yet", store=kept, now=day)
>>> left_before(kept)
{}
>>> kept["approvals/x.json"] = json.dumps({"plan": rest.id, "at": "2026-12-26T00:01:00+00:00"})
>>> left_before(kept)
{'o/r#4': 'left out on 2026-12-26 of batch-1: not yet'}
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.leave_out.named_tasks(words, row)

The tasks of the batch *row* that *words* name: `44`, `#44`, `owner/repo#44` or
a key (`u1`). `ValueError` for a word that names none, or more than one.

```pycon
>>> row = {"issues": [{"issue": "o/r#4", "steps": ["i1.s1"]}, {"issue": "o/x#4", "steps": ["i2.s1"]}],
...        "steps": [{"id": "i1.s1", "issue": "o/r#4"}, {"id": "i2.s1", "issue": "o/x#4"}]}
>>> named_tasks(["o/r#4"], row)
['o/r#4']
>>> named_tasks(["4"], row)
Traceback (most recent call last):
...
ValueError: 4 names 2 tasks here: o/r#4, o/x#4
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.leave_out.parse_leave_out(typed)

`(tasks, reason)` of `leave out 44 65 because not yet`; `None` for other text.

```pycon
>>> parse_leave_out("leave out 44, #65 because not yet")
(['44', '#65'], 'not yet')
>>> parse_leave_out("yes") is None and parse_leave_out("leave out") is None
True
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.leave_out.record(tasks, `*`, shown, rest, reason='', store, now=None)

Keep that *tasks* were left out of the plan *shown*, and that *rest* is what stays;
with those left out before to get to *shown*. Written before *rest* is saved: there is
never a smaller plan whose family is not known.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.leave_out.smaller_row(row, `*`, plan, digest, ids)

The batch *row* of what stays (*ids*, [`without()`](#openloops.leave_out.without)’s), under its own plan and hash.
It has no `page_line`: that command plans the whole batch.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.leave_out.task_prompt(task)

What a prompt says of one task of [`tasks_of()`](#openloops.leave_out.tasks_of), to go after `PROMPT_HEAD`.
Nothing that looks like a credential is given: the task is then named only.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.leave_out.tasks_of(row)

The tasks of a batch *row* in its order, each `{key, task, title, steps}`. `key`
is short and safe in a form: `i3`, or `u1` for a command with no issue.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.leave_out.without(plan, tasks)

*plan* without *tasks*, and `{old step id: new step id}` for what stays. Pure.

The steps that stay are the ones shown, in the same order, numbered as a batch of these
tasks alone is. So it is the same plan, at the same hash, as one planned without them,
and what already ran of that one does not run twice; but where a command with no issue
was moved in front of a task that needs hands and now goes, the order shown is kept and
the hash is another. `ValueError` for a task the plan
does not hold, when nothing would stay, or when a step that stays waits on one that goes.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`Plan`](openloops.runbook.html.md#openloops.runbook.Plan), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]
