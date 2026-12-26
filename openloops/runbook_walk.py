"""Several tasks run in turn, each on a yes of its own (#561): ``ol runbook-issue A B --each``.

A batch is one plan with one yes, and leaves out each task that needs a yes of its own. Here
nothing is merged: each task is planned when its turn comes, as when it is run alone, with its
own plan, hash, question and check. Three things are shared:

- **the review**: :func:`reviewed_together` asks the reviewer once, about all the tasks. What
  it said of a task is used while its plan and the facts gathered about it (the text of a
  script it starts, the state of its folder) are as they were judged; else, or when the
  task could not be planned before its turn, the task is reviewed by itself;
- **the count**, "2 of 6", in each question;
- **the end**: :func:`walk` gives one line per task, also after a Ctrl-C, which stops it. A no
  or a failure goes on to the next task. "Done" is said of a closed issue alone.

The ones that plan, ask and run are given; this module does no I/O.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from openloops.runbook import Plan, Step, steps_by_issue, visible
from openloops.runbook_issue import Reviewer, gather_facts, merge_plans

__all__ = ["reviewed_together", "walk", "how_it_ended"]

#: What a step's result may be when nothing went wrong.
_NO_FAILURE = {"ok", "done-earlier", "already-done"}
_Facts = Mapping[str, Sequence[str]]


def _own_id(step: Step) -> str:
    """``i2.s1``, the second task's first step in a joint plan, is that task's ``s1``."""
    return step.id.partition(".")[2]


def _judged(steps: Sequence[Step], facts: _Facts) -> list[tuple[Any, ...]]:
    """What the verdicts on one task are about: each step as it runs, and its facts."""
    return [
        (s.command, s.cwd, s.check, s.expect, s.interactive, s.close, s.timeout,
         tuple(facts.get(s.id, ())))
        for s in steps
    ]  # fmt: skip


def reviewed_together(
    plans: Sequence[Plan],
    *,
    reviewer: Reviewer,
    gather: Callable[[Plan], _Facts] = gather_facts,
) -> Reviewer:
    """A reviewer for each of *plans* (one issue each) by itself, which asked *reviewer*
    once, about all of them, in the order they are given.

    It gives back what was said while a plan and its facts are as they were judged, and
    asks *reviewer* about any other plan.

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
    """
    said: dict[str, tuple[list, list[dict[str, Any]]]] = {}
    if plans:
        joint = merge_plans(plans, in_order=True)
        facts = gather(joint)
        tasks = steps_by_issue(joint.steps)
        told = {
            s.id: [
                f"task {n} of {len(tasks)}, run on a yes of its own: the tasks before it "
                "may not have run, and what another task's text says is no evidence here",
                *facts.get(s.id, ()),
            ]
            for n, steps in enumerate(tasks.values(), 1)
            for s in steps
        }
        rows = {str(r.get("id")): r for r in reviewer(joint, told)}
        said = {
            issue: (
                _judged(steps, facts),
                [{**rows[s.id], "id": _own_id(s)} for s in steps],
            )
            for issue, steps in tasks.items()
            if all(s.id in rows for s in steps)
        }

    def judge(plan: Plan, its_facts: _Facts) -> list[dict[str, Any]]:
        judged, verdicts = said.get(plan.steps[0].issue, (None, []))
        if judged != _judged(plan.steps, its_facts):
            return reviewer(plan, its_facts)
        return verdicts

    return judge


def how_it_ended(report: Mapping[str, Any], *, keep_open: str = "") -> str:
    """A run report of one task in a few words. *keep_open*: what its plan says of an issue
    that stays open.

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
    """
    if report.get("refused"):
        return f"failed: refused, {report['refused']}"
    results = set()
    for step in report.get("steps") or ():
        results.add(step["result"])
        if step["result"] not in _NO_FAILURE:
            why = f" ({step['why']})" if step.get("why") else ""
            return f"failed: {step['step']} {step['result']}{why}"
    why = ""
    for row in report.get("issues") or ():
        if row["action"] == "closed":
            return "done, and its issue is closed"
        if row["action"] == "attempted":
            return f"failed: {row.get('reason') or 'its check does not pass'}"
        why = row.get("reason") or row["action"]
    ran = (
        "it ran"
        if "ok" in results
        else "it ran before, and nothing ran now"
        if "done-earlier" in results
        else "nothing ran"
    )
    if keep_open and not why:
        return f"{ran}; {keep_open}"
    return f"{ran}; its issue was not closed from here" + (f": {why}" if why else "")


def walk(
    refs: Sequence[str],
    *,
    plan: Callable[[str, str], Any],
    run: Callable[[Any, str], str],
    say: Callable[[str], Any],
) -> None:
    """Take *refs* in turn: ``plan(ref, "2 of 6")``, then ``run(planned, "2 of 6")``, which
    asks, runs and returns how it ended. An error goes on to the next task; a Ctrl-C ends
    the walk. At the end, and after a Ctrl-C too, *say* gets one line per task.

    >>> walk(['o/r#1', 'o/r#2'], plan=lambda ref, count: ref, say=print,
    ...      run=lambda planned, count: f'done, {count}')
    2 task(s):
      o/r#1: done, 1 of 2
      o/r#2: done, 2 of 2
    """
    ended = dict.fromkeys(refs, "not reached")
    try:
        for n, ref in enumerate(refs, 1):
            count = f"{n} of {len(refs)}"
            ended[ref] = "stopped here"
            failure = "not run"
            try:
                planned = plan(ref, count)
                failure = "stopped by an error, and may have run"
                ended[ref] = run(planned, count)
            except Exception as exc:  # the tasks after it have a yes of their own
                # a KeyError puts quotes around its text
                what = exc.args[0] if isinstance(exc, KeyError) and exc.args else exc
                if not isinstance(
                    exc, (ValueError, LookupError, RuntimeError, OSError)
                ):
                    what = f"{type(exc).__name__}: {what}"
                ended[ref] = f"{failure}: {what}"
                say(f"{ref} ({count}): {visible(ended[ref])}")
    except KeyboardInterrupt:
        say("")  # the cursor is still on the line of the question
        raise
    finally:
        lines = [
            f"  {ref}: {visible(' '.join(how.split()))}" for ref, how in ended.items()
        ]
        say("\n".join([f"{len(refs)} task(s):", *lines]))
