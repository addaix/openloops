# openloops.runbook_walk

Several tasks run in turn, each on a yes of its own (#561): `ol runbook-issue A B --each`.

A batch is one plan with one yes, and leaves out each task that needs a yes of its own. Here
nothing is merged: each task is planned when its turn comes, as when it is run alone, with its
own plan, hash, question and check. Three things are shared:

- **the review**: [`reviewed_together()`](#openloops.runbook_walk.reviewed_together) asks the reviewer once, about all the tasks. What
  it said of a task is used while its plan and the facts gathered about it (the text of a
  script it starts, the state of its folder) are as they were judged; else, or when the
  task could not be planned before its turn, the task is reviewed by itself;
- **the count**, “2 of 6”, in each question;
- **the end**: [`walk()`](#openloops.runbook_walk.walk) gives one line per task, also after a Ctrl-C, which stops it. A no
  or a failure goes on to the next task. “Done” is said of a closed issue alone.

The ones that plan, ask and run are given; this module does no I/O.

### Functions

| [`reviewed_together`](#openloops.runbook_walk.reviewed_together)(plans, \*, reviewer[, gather])   | A reviewer for each of *plans* (one issue each) by itself, which asked *reviewer* once, about all of them, in the order they are given.   |
|-----------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------|
| [`walk`](#openloops.runbook_walk.walk)(refs, \*, plan, run, say)                     | Take *refs* in turn: `plan(ref, "2 of 6")`, then `run(planned, "2 of 6")`, which asks, runs and returns how it ended.                     |
| [`how_it_ended`](#openloops.runbook_walk.how_it_ended)(report, \*[, keep_open])              | A run report of one task in a few words.                                                                                                  |

### openloops.runbook_walk.how_it_ended(report, `*`, keep_open='')

A run report of one task in a few words. *keep_open*: what its plan says of an issue
that stays open.

```pycon
>>> ok = {'steps': [{'step': 's1', 'result': 'ok'}]}
>>> how_it_ended({**ok, 'issues': [{'action': 'closed'}]})
'done, and its issue is closed'
>>> how_it_ended({**ok, 'issues': [{'action': 'attempted', 'reason': 'the check fails'}]})
'failed: the check fails'
>>> how_it_ended(ok, keep_open='it has no check')
'it ran; it has no check'
>>> how_it_ended({**ok, 'issues': [{'action': 'open', 'reason': 'the issue is not open'}]})
'it ran; its issue was not closed from here: the issue is not open'
>>> how_it_ended({'steps': [{'step': 's1', 'result': 'done-earlier'}]})
'it ran before, and nothing ran now; its issue was not closed from here'
>>> how_it_ended({'steps': [{'step': 's1', 'result': 'failed', 'why': 'exit 1'}]})
'failed: s1 failed (exit 1)'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.runbook_walk.reviewed_together(plans, \*, reviewer, gather=<function gather_facts>)

A reviewer for each of *plans* (one issue each) by itself, which asked *reviewer*
once, about all of them, in the order they are given.

It gives back what was said while a plan and its facts are as they were judged, and
asks *reviewer* about any other plan.

```pycon
>>> p, q = (Plan(i, '', steps=[Step('s1', f'o/r#{i}', f'echo {i}')]) for i in '12')
>>> asked = []
>>> def judge(plan, facts):
...     asked.append([s.command for s in plan.steps])
...     return [{'id': s.id, 'level': 'show'} for s in plan.steps]
>>> each = reviewed_together([p, q], reviewer=judge, gather=lambda plan: {})
>>> each(q, {}), asked
([{'id': 's1', 'level': 'show'}], [['echo 1', 'echo 2']])
>>> _ = each(q, {'s1': ['the script it starts says: ls']}); asked[1:]
[['echo 2']]
```

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`Plan`](openloops.runbook.html.md#openloops.runbook.Plan), [`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Sequence`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Sequence)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]], [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]]

### openloops.runbook_walk.walk(refs, `*`, plan, run, say)

Take *refs* in turn: `plan(ref, "2 of 6")`, then `run(planned, "2 of 6")`, which
asks, runs and returns how it ended. An error goes on to the next task; a Ctrl-C ends
the walk. At the end, and after a Ctrl-C too, *say* gets one line per task.

```pycon
>>> walk(['o/r#1', 'o/r#2'], plan=lambda ref, count: ref, say=print,
...      run=lambda planned, count: f'done, {count}')
2 task(s):
  o/r#1: done, 1 of 2
  o/r#2: done, 2 of 2
```

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)
