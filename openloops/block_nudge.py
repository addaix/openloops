"""One daily reminder while a manual task blocks other work (ADR-015 §5).

A task that blocks something is not forgotten, and costs one push a day however many
there are: the reminder says how many tasks block how many issues and how old the oldest
task is, and names none of them (the push crosses a public relay). It is the pile's nudge
(:func:`openloops.pile.nudge`) over a different count: the blocking edges come from
:func:`openloops.blockers.blocked_edges`, the open tasks from :func:`openloops.obligations.owed`.

Idempotent, for a timer. While some open manual task is a blocker of an open issue and no
reminder is still to come (or was made within a day), it closes the ones that already fired
and makes one for the next ``at`` (a daily cap of one applies in the runner). When nothing
is blocked any more, every open one is withdrawn: closing the last blocking task cancels
the pending reminder. A task that blocks nothing never produces a push. Imported by nothing
in the core; it reads GitHub (through the two seams) and writes only reminder loops.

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
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from typing import Any

from openloops.pile import NUDGE_EVERY_HOURS, _after, _within, _CLOSED

__all__ = ["NUDGE_SOURCE", "blocking", "nudge"]

#: The ``source.ref`` of the loops this module makes; it only ever closes its own.
NUDGE_SOURCE = "blocking-nudge"


def blocking(
    edges: Mapping[str, list[str] | None], open_tasks: Mapping[str, float]
) -> tuple[list[str], list[str]]:
    """``(tasks, issues)``: the open manual tasks that block something, and what they block.

    ``edges`` maps a blocked issue to its open blockers (``None``: unknown, counted as
    nothing); ``open_tasks`` maps an open task's ``owner/repo#N`` to its age in days. A
    blocker that is not an open manual task (a pull request, an ordinary issue) is not
    ours to remind about.

    >>> blocking({"o/r#9": ["o/r#1", "o/r#5"], "o/r#8": None}, {"o/r#1": 2.0})
    (['o/r#1'], ['o/r#9'])
    """
    tasks: set[str] = set()
    issues: list[str] = []
    for blocked, blockers in edges.items():
        ours = [b for b in blockers or () if b in open_tasks]
        if ours:
            issues.append(blocked)
            tasks.update(ours)
    return sorted(tasks), sorted(issues)


class _Unread(Exception):
    """A read the Blocks-line fallback needed failed: the answer is unknown."""


def _with_body_edges(
    edges: Mapping[str, list[str] | None],
    rows: Any,
    open_tasks: Mapping[str, float],
    *,
    issue_source: Callable[[str], Mapping[str, Any]] | None = None,
) -> dict[str, list[str] | None]:
    """*edges* plus the ``**Blocks:**`` line of each open task, for the issues GitHub has no
    edge from that task to.

    "Blocks" is read from GitHub's edges first. A ref on a task's Blocks line that is not
    already one of that task's edges is asked about, once per run (refs are compared
    without case): an issue still open becomes an edge; a pull request or a closed issue
    does not. A read that fails raises :class:`_Unread`, never "not blocked".
    """
    if issue_source is None:
        from openloops.unblocks import gh_issue as issue_source
    out = {k.lower(): (list(v) if v is not None else None) for k, v in edges.items()}
    seen: dict[str, bool] = {}

    def is_open(ref: str) -> bool:
        if ref not in seen:
            try:
                got = issue_source(ref)
            except Exception as exc:  # noqa: BLE001 - any failed read is "unknown"
                raise _Unread(f"{ref}: {exc}") from exc
            seen[ref] = str(got.get("state", "")).lower() == "open" and not got.get(
                "pull_request"
            )
        return seen[ref]

    for row in rows:
        task = f"{row['repo']}#{row['number']}"
        if task not in open_tasks:
            continue
        for ref in row.get("blocks") or ():
            key = ref.lower()
            if task.lower() in (out.get(key) or ()):
                continue  # GitHub already has this edge
            if out.get(key, []) is None:
                continue  # that issue's edges are unknown: not ours to guess
            if is_open(ref):
                out.setdefault(key, []).append(task)
    return out


def nudge(
    *,
    at: str = "09:00",
    owners: list[str] | None = None,
    edges: Callable[..., Mapping[str, Any] | None] | None = None,
    owed_rows: Callable[..., Any] | None = None,
    loops_api: Any = None,
    now: datetime | None = None,
    issue_source: Callable[[str], Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Keep one count-only reminder coming while an open manual task blocks an open issue.

    ``edges`` (default :func:`openloops.blockers.blocked_edges`) and ``owed_rows`` (default
    :func:`openloops.obligations.owed` without running the checks) are the two reads;
    ``loops_api`` (default :mod:`openloops.tools`) makes and closes the loops. Unreadable
    edges or tasks change nothing (a failed read is not "nothing is blocked"). Returns
    ``{tasks, blocked, oldest_days, made, closed}``.
    """
    from openloops import blockers as _blockers
    from openloops import obligations as _obligations

    if loops_api is None:
        from openloops import tools as loops_api
    now = now or datetime.now(timezone.utc)
    found = (edges or _blockers.blocked_edges)(owners=owners)
    report: dict[str, Any] = {
        "tasks": 0,
        "blocked": 0,
        "oldest_days": 0.0,
        "made": None,
        "closed": [],
    }
    if found is None:
        report["unread"] = True
        return report
    read = owed_rows or (lambda **kw: _obligations.owed(verify=False, **kw))
    rows = read(owners=owners)
    if isinstance(rows, Mapping) and not rows.get("listed", True):
        report["unread"] = True  # the tasks could not be listed: change nothing
        return report
    rows = rows["rows"] if isinstance(rows, Mapping) else rows
    # Without running the checks a task with a Verify line reads `unknown`: still owed.
    open_tasks = {
        f"{r['repo']}#{r['number']}": float(r.get("age_days") or 0.0)
        for r in rows
        if r.get("state", "open") in ("open", "unknown")
    }
    try:
        found = _with_body_edges(found, rows, open_tasks, issue_source=issue_source)
    except _Unread:
        report["unread"] = (
            True  # a failed read is not "nothing is blocked": change nothing
        )
        return report
    tasks, issues = blocking(found, open_tasks)
    report.update(
        tasks=len(tasks),
        blocked=len(issues),
        oldest_days=round(max((open_tasks[t] for t in tasks), default=0.0), 1),
    )
    every = [
        lp
        for lp in loops_api.loops(state="all")["loops"]
        if (lp.get("source") or {}).get("ref") == NUDGE_SOURCE
    ]
    still_open = [lp for lp in every if lp.get("state") not in _CLOSED]

    def close_all(why: str) -> None:
        for lp in still_open:
            loops_api.done(lp["id"], note=why, only_source=NUDGE_SOURCE)
            report["closed"].append(lp["id"])

    if not tasks:
        close_all("no open manual task blocks anything now")
        return report
    to_come = [
        lp
        for lp in still_open
        if lp.get("state") == "submitted" and _after(lp.get("remind_at"), now)
    ]
    recent = [
        lp for lp in every if _within(lp.get("created"), now, hours=NUDGE_EVERY_HOURS)
    ]
    if to_come or recent:
        return report
    close_all("superseded by the next reminder")
    title = (
        f"{len(tasks)} task{'s' if len(tasks) != 1 else ''} block "
        f"{len(issues)} issue{'s' if len(issues) != 1 else ''}, "
        f"oldest {report['oldest_days']:.0f}d"
    )
    made = loops_api.remind(
        title, when=at, reveal=True, source=NUDGE_SOURCE, daily_cap=1
    )
    report["made"] = made.get("id")
    return report
