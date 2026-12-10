"""The sweep, when nobody reported (ADR-015 §6, #82): close an unreported manual task
whose check has passed, only when that is safe; otherwise say "looks done".

A periodic pass (``ol sweep-close``) re-runs every open task's ``**Verify:**`` check
through :func:`openloops.obligations.owed` and keeps what it saw in a small local store,
one JSON record per task (:func:`observations_store`). A task whose check passes is
closed by the sweep only when all of these hold (:func:`decide`):

1. an agent filed it (its body carries the ``<!-- needs-human -->`` marker);
2. it is in the person's own tracker (the writer's five conditions,
   :func:`openloops.closer.refusal`, checked again at the close);
3. its check is a pure read (``owed`` runs no other);
4. its check was observed failing at least once since it was filed;
5. it passed twice, at least :data:`DFLT_MIN_GAP` apart, with no fail between.

Otherwise the row says "looks done" and names what is missing: the close is the
person's one tap. :func:`recheck_closed` re-runs the checks of the tasks closed in the
last week, so a false Done comes back into view; it reads only (reopening is the
person's call).

The sweep writes only through :mod:`openloops.closer`, and only with ``close=True``;
without it, it decides and records what it saw, and writes nothing to GitHub. Nothing in
the core imports this module.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, MutableMapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from openloops.obligations import DISCHARGED, OPEN, _repo_of

#: Two passes at least this far apart before the sweep closes a task (ADR-015 §6: "some
#: minutes apart").
DFLT_MIN_GAP = timedelta(minutes=10)
#: How far back :func:`recheck_closed` looks.
DFLT_RECHECK_DAYS = 7
#: What says an agent filed the task (the needs-human skill's marker).
AGENT_MARKER = "<!-- needs-human -->"

CLOSE = "close"
LOOKS_DONE = "looks done"


def observations_store(rootdir: str | Path | None = None) -> MutableMapping[str, str]:
    """Where the sweep keeps what it saw: ``<data dir>/observations/<owner>/<repo>/<N>.json``."""
    from openloops.store import AtomicTextFiles, data_dir

    return AtomicTextFiles(Path(rootdir) if rootdir else data_dir() / "observations")


def _key(ref: str) -> str:
    owner_repo, _, number = ref.partition("#")
    return f"{owner_repo}/{number}.json"


def _stamp(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _when(text: str) -> datetime | None:
    try:
        return datetime.fromisoformat((text or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def observe(record: Mapping[str, Any], state: str, now: datetime) -> dict[str, Any]:
    """*record* after one look at the task's check: a fail sets ``failed`` (the first
    one seen) and ``last_failed`` and clears the passes; a pass is added to ``passes``;
    anything else (``unknown``) changes nothing. Pure.

    >>> r = observe({}, 'open', datetime(2026, 12, 1, tzinfo=timezone.utc))
    >>> r = observe(r, 'discharged', datetime(2026, 12, 2, tzinfo=timezone.utc))
    >>> r['failed'], r['passes']
    ('2026-12-01T00:00:00Z', ['2026-12-02T00:00:00Z'])
    """
    out = {"failed": "", "last_failed": "", "passes": [], **record}
    if state == OPEN:
        out["failed"] = out["failed"] or _stamp(now)
        out["last_failed"] = _stamp(now)
        out["passes"] = []
    elif state == DISCHARGED:
        out["passes"] = [*out["passes"], _stamp(now)][-2:]
    return out


def decide(
    row: Mapping[str, Any],
    record: Mapping[str, Any],
    *,
    agent_filed: bool,
    min_gap: timedelta = DFLT_MIN_GAP,
) -> tuple[str, list[str]]:
    """``(CLOSE, [])`` when the sweep may close this task, ``(LOOKS_DONE, missing)`` when
    its check passes but a condition of ADR-015 §6 is not met, ``("", [])`` when its check
    does not pass. *record* is the task's record after this look (:func:`observe`). Pure.
    """
    if row.get("state") != DISCHARGED:
        return "", []
    missing = []
    if not agent_filed:
        missing.append("not filed by an agent")
    created = _when(str(row.get("created") or ""))
    failed = _when(str(record.get("failed") or ""))
    if failed is None or (created is not None and failed < created):
        missing.append("never seen failing since it was filed")
    passes = [p for p in (_when(s) for s in record.get("passes") or ()) if p]
    if len(passes) < 2:
        missing.append("passed once so far")
    elif passes[-1] - passes[-2] < min_gap:
        missing.append(f"its two passes are less than {min_gap} apart")
    return (LOOKS_DONE, missing) if missing else (CLOSE, [])


def sweep(
    *,
    close: bool = False,
    owners: Sequence[str] | None = None,
    issues: Sequence[Mapping[str, Any]] | None = None,
    store: MutableMapping[str, str] | None = None,
    owed: Callable[..., Mapping[str, Any]] | None = None,
    closer: Callable[..., Mapping[str, Any]] | None = None,
    now: datetime | None = None,
    min_gap: timedelta = DFLT_MIN_GAP,
) -> dict[str, Any]:
    """One pass: re-check every open manual task, record what was seen, and decide.

    Returns ``{"rows": [...], "closed": [...], "looks_done": [...]}``: each row is
    ``{ref, title, state, decision, missing, action}``, ``action`` being what the writer
    did on a ``close`` decision (``closed``, ``refused``, ``open``...; ``""`` without
    ``close=True``, when only the decision is reported).

    Seams: ``issues=`` (default: ``gh`` search of the open ``manual-task`` issues of
    *owners*), ``store=`` (:func:`observations_store`), ``owed=``
    (:func:`openloops.obligations.owed`), ``closer=`` (a ``closer.report``-shaped call
    for one ref, default the real writer).
    """
    from openloops import obligations

    now = now or datetime.now(timezone.utc)
    store = observations_store() if store is None else store
    owners = list(owners or obligations.configured_owners())
    if issues is None:
        issues = obligations.gh_issues(owners=owners)
    marked = {
        f"{_repo_of(i)}#{i.get('number')}": AGENT_MARKER in str(i.get("body") or "")
        for i in issues
    }
    report = (owed or obligations.owed)(owners=owners, issues_source=list(issues))
    rows, closed, looks_done = [], [], []
    for row in report.get("rows", ()):
        ref = f"{row['repo']}#{row['number']}"
        try:
            record = json.loads(store[_key(ref)])
        except (KeyError, ValueError):
            record = {}
        record = observe(record, str(row.get("state")), now)
        store[_key(ref)] = json.dumps(record, sort_keys=True)
        decision, missing = decide(
            row, record, agent_filed=marked.get(ref, False), min_gap=min_gap
        )
        action = ""
        if decision == CLOSE and close:
            action = _close(ref, now=now, closer=closer).get("action", "")
            if action == "closed":
                closed.append(ref)
        elif decision == LOOKS_DONE:
            looks_done.append(ref)
        rows.append(
            {
                "ref": ref,
                "title": row.get("title", ""),
                "state": row.get("state"),
                "decision": decision,
                "missing": missing,
                "action": action,
            }
        )
    return {"rows": rows, "closed": closed, "looks_done": looks_done}


def _close(
    ref: str,
    *,
    now: datetime,
    closer: Callable[..., Mapping[str, Any]] | None,
) -> Mapping[str, Any]:
    """Close *ref* through the one writer: nothing ran, its check is run once more, and
    the writer's own conditions decide (ADR-015 §4)."""
    if closer is None:
        from openloops import closer as writer

        closer = writer.report
    day = now.astimezone(timezone.utc)
    return closer(
        ref,
        attempt=lambda action: f"sweep-{day:%Y%m%d}-{action}",
        outcome="check-only",
        by="the sweep (its check failed once, then passed twice)",
    )


def recheck_closed(
    *,
    owners: Sequence[str] | None = None,
    days: int = DFLT_RECHECK_DAYS,
    issues: Sequence[Mapping[str, Any]] | None = None,
    owed: Callable[..., Mapping[str, Any]] | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """The manual tasks closed in the last *days* whose check fails now: a Done that was
    not done. Reads only; each row is ``{ref, title, state, evidence}``.

    ``issues=`` defaults to a ``gh`` search of the tasks closed since then.
    """
    from openloops import obligations

    now = now or datetime.now(timezone.utc)
    owners = list(owners or obligations.configured_owners())
    if issues is None:
        since = (now - timedelta(days=days)).date().isoformat()
        issues = _closed_since(owners, since)
    report = (owed or obligations.owed)(owners=owners, issues_source=list(issues))
    return [
        {
            "ref": f"{row['repo']}#{row['number']}",
            "title": row.get("title", ""),
            "state": row.get("state"),
            "evidence": row.get("evidence", ""),
        }
        for row in report.get("rows", ())
        if row.get("state") == OPEN
    ]


def _closed_since(owners: Sequence[str], since: str) -> list[dict[str, Any]]:
    """The ``manual-task`` issues of *owners* closed on or after *since* (``gh``)."""
    import subprocess

    from openloops.obligations import DFLT_LABEL

    out: list[dict[str, Any]] = []
    for owner in dict.fromkeys(owners):
        command = [
            "gh", "search", "issues", "--owner", owner, "--label", DFLT_LABEL,
            "--state", "closed", "--closed", f">={since}", "--limit", "100",
            "--json", "createdAt,number,repository,title,url,body",
        ]  # fmt: skip
        try:
            done = subprocess.run(  # noqa: S603 - a fixed gh read
                command, capture_output=True, text=True, timeout=60, check=False
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if done.returncode == 0:
            try:
                out += json.loads(done.stdout or "[]")
            except ValueError:
                continue
    return out


__all__ = [
    "AGENT_MARKER",
    "CLOSE",
    "DFLT_MIN_GAP",
    "DFLT_RECHECK_DAYS",
    "LOOKS_DONE",
    "decide",
    "observations_store",
    "observe",
    "recheck_closed",
    "sweep",
]
