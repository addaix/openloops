"""Several tasks run in turn, each on a yes of its own (#561): ``ol runbook-issue A B --each``.

A batch is one plan with one yes, and leaves out each task that needs a yes of its own. Here
nothing is merged: each task is planned when its turn comes, as when it is run alone, with its
own plan, hash, question and check. Three things are shared:

- **the review**: :func:`reviewed_together` asks the reviewer once, about all the tasks. What
  it said of a task is used while every step it judged is unchanged; a task that changed
  since, or could not be planned before its turn, is reviewed by itself;
- **the count**, "2 of 6", in each question;
- **the end**: :func:`walk` gives one line per task, also after a Ctrl-C, which stops it. A no
  or a failure goes on to the next task.

The one that asks and runs is given (``one=``); this module does no I/O.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from openloops.runbook import Plan, Step, visible
from openloops.runbook_issue import Reviewer, gather_facts, merge_plans

__all__ = ["reviewed_together", "walk", "how_it_ended"]

#: What a step's result may be when its task is done.
_DONE = {"ok", "done-earlier", "already-done"}


def _judged(step: Step, own_id: str) -> tuple[Any, ...]:
    """What a verdict is about: the step as it runs, by its id in its own task's plan."""
    return (
        step.issue, own_id, step.command, step.cwd, step.check, step.expect,
        step.interactive, step.close,
    )  # fmt: skip


def reviewed_together(
    plans: Sequence[Plan],
    *,
    reviewer: Reviewer,
    facts: Callable[[Plan], Mapping[str, Sequence[str]]] = gather_facts,
) -> Reviewer:
    """A reviewer for each of *plans* by itself that asked *reviewer* once, about all.

    It gives back what was said while a plan is as it was judged, and asks *reviewer*
    about any other plan.

    >>> p, q = (Plan(i, '', steps=[Step('s1', f'o/r#{i}', f'echo {i}')]) for i in '12')
    >>> asked = []
    >>> def judge(plan, facts):
    ...     asked.append([s.command for s in plan.steps])
    ...     return [{'id': s.id, 'level': 'show'} for s in plan.steps]
    >>> each = reviewed_together([p, q], reviewer=judge, facts=lambda plan: {})
    >>> each(q, {}), asked
    ([{'id': 's1', 'level': 'show'}], [['echo 1', 'echo 2']])
    >>> q.steps[0].command = 'echo changed'; _ = each(q, {}); asked[1:]
    [['echo changed']]
    """
    said: dict[tuple[Any, ...], Mapping[str, Any]] = {}
    if plans:
        merged = merge_plans(plans)
        by_id = {str(r.get("id")): r for r in reviewer(merged, facts(merged))}
        said = {
            _judged(s, s.id.partition(".")[2]): by_id[s.id]
            for s in merged.steps
            if s.id in by_id
        }

    def judge(plan: Plan, its_facts: Mapping[str, Sequence[str]]) -> list[dict]:
        keys = [_judged(s, s.id) for s in plan.steps]
        if not all(key in said for key in keys):
            return reviewer(plan, its_facts)
        return [{**said[key], "id": s.id} for key, s in zip(keys, plan.steps)]

    return judge


def how_it_ended(report: Mapping[str, Any], *, keep_open: str = "") -> str:
    """A run report of one task in a few words. *keep_open*: why its issue stays open.

    >>> ok = {'steps': [{'step': 's1', 'result': 'ok'}]}
    >>> how_it_ended({**ok, 'issues': [{'action': 'closed'}]})
    'done, and its issue is closed'
    >>> how_it_ended({**ok, 'issues': [{'action': 'attempted', 'reason': 'the check fails'}]})
    'failed: the check fails'
    >>> how_it_ended({**ok, 'issues': []}, keep_open='it has no check')
    'done; the issue stays open: it has no check'
    >>> how_it_ended({'steps': [{'step': 's1', 'result': 'failed', 'why': 'exit 1'}]})
    'failed: s1 failed (exit 1)'
    """
    if report.get("refused"):
        return f"failed: refused, {report['refused']}"
    for step in report.get("steps") or ():
        if step["result"] not in _DONE:
            why = f" ({step['why']})" if step.get("why") else ""
            return f"failed: {step['step']} {step['result']}{why}"
    for row in report.get("issues") or ():
        if row["action"] == "attempted":
            return f"failed: {row.get('reason') or 'its check does not pass'}"
        if row["action"] == "closed":
            return "done, and its issue is closed"
        keep_open = row.get("reason") or keep_open
    return "done; the issue stays open" + (f": {keep_open}" if keep_open else "")


def walk(
    refs: Sequence[str], *, one: Callable[[str, str], str], say: Callable[[str], Any]
) -> None:
    """Take *refs* in turn: ``one(ref, "2 of 6")`` plans, asks and runs a task and returns how
    it ended. What it refuses is said and goes on to the next; a Ctrl-C ends the walk. At
    the end, and after a Ctrl-C too, *say* gets one line per task.

    >>> walk(['o/r#1', 'o/r#2'], one=lambda ref, count: f'done, {count}', say=print)
    2 task(s):
      o/r#1: done, 1 of 2
      o/r#2: done, 2 of 2
    """
    ended = dict.fromkeys(refs, "not reached")
    try:
        for n, ref in enumerate(refs, 1):
            ended[ref] = "stopped here"
            try:
                ended[ref] = one(ref, f"{n} of {len(refs)}")
            except (ValueError, LookupError, RuntimeError, OSError) as exc:
                ended[ref] = (
                    f"not run: {visible(str(exc.args[0] if exc.args else exc))}"
                )
                say(f"{ref} ({n} of {len(refs)}): {ended[ref]}")
    finally:
        lines = [
            f"  {ref}: {visible(' '.join(how.split()))}" for ref, how in ended.items()
        ]
        say("\n".join([f"{len(refs)} task(s):", *lines]))
