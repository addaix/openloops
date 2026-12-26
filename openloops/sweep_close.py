"""The sweep, when nobody reported (ADR-015 §6, #82): close an unreported manual task
whose check has passed, only when that is safe; otherwise say "looks done".

A periodic pass (``ol sweep-close``) re-runs every open task's ``**Verify:**`` check
through :func:`openloops.obligations.owed` and keeps what it saw in a small local store,
one JSON record per task (:func:`observations_store`). A task whose check passes is
closed by the sweep only when all of these hold (:func:`decide`):

1. an agent filed it (its body ends with the ``<!-- needs-human -->`` marker, alone on
   its line, outside fenced code: :func:`openloops.task_lint.marker_lines`);
2. it is in the person's own tracker (the writer's five conditions,
   :func:`openloops.closer.refusal`, checked again at the close);
3. its check is a pure read (``owed`` runs no other);
4. its check, the same command as now, was observed failing at least once since it was
   filed (a Verify line edited since starts the record again);
5. it then passed, and passed again at least :data:`DFLT_MIN_GAP` later, with no fail and
   no unknown result between.

Otherwise the row says "looks done" and names what is missing: the close is the
person's one tap. :func:`recheck_closed` re-runs the checks of the tasks closed in the
last week, so a false Done comes back into view; it reads only (reopening is the
person's call).

The sweep writes only through :mod:`openloops.closer`, and only with ``close=True``;
without it, it decides and records what it saw, and writes nothing to GitHub. Nothing in
the core imports this module.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
from collections.abc import Callable, Mapping, MutableMapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from openloops.obligations import DISCHARGED, OPEN, UNKNOWN, _repo_of

#: Two passes at least this far apart before the sweep closes a task (ADR-015 §6: "some
#: minutes apart").
DFLT_MIN_GAP = timedelta(minutes=10)
#: How long a writer's refusal stands before the sweep asks again: several refusals pass
#: (``gh`` could not say who you are, a collaborators list could not be read, a setting
#: changed since).
DFLT_REFUSAL_TTL = timedelta(days=1)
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
    """An ISO time, read as UTC when it names no zone; ``None`` when it is not one."""
    try:
        when = datetime.fromisoformat((text or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def check_id(command: str | None) -> str:
    """What a record binds to: a short hash of the check's command (``""`` for none)."""
    command = (command or "").strip()
    return hashlib.sha256(command.encode()).hexdigest()[:16] if command else ""


def _clean(record: Any) -> dict[str, Any]:
    """A stored record in its expected shape; anything else reads as no record."""
    if not isinstance(record, Mapping):
        return {}
    keys = ("check", "failed", "last_failed", "passes")
    keys += ("refused", "refused_why", "refused_at")
    out = {k: record.get(k) for k in keys}
    out = {k: v for k, v in out.items() if isinstance(v, str)}
    passes = record.get("passes")
    if isinstance(passes, list) and all(isinstance(p, str) for p in passes):
        out["passes"] = passes[-2:]
    return out


def observe(
    record: Mapping[str, Any], state: str, now: datetime, *, check: str = ""
) -> dict[str, Any]:
    """*record* after one look at the task's check. Pure.

    A record holds the ``check`` it was made with (:func:`check_id`); a different check
    starts it again. A fail sets ``last_failed`` (and ``failed``, the first one seen) and
    clears the passes; a pass keeps the first pass since then and the latest one; anything
    else (``unknown``: the check could not answer) clears the passes, since it may have
    hidden a fail.

    >>> day = lambda d: datetime(2026, 12, d, tzinfo=timezone.utc)
    >>> r = observe({}, 'open', day(1))
    >>> for d in (2, 3, 4):
    ...     r = observe(r, 'discharged', day(d))
    >>> r['last_failed'], r['passes']
    ('2026-12-01T00:00:00Z', ['2026-12-02T00:00:00Z', '2026-12-04T00:00:00Z'])
    >>> observe(r, 'discharged', day(5), check='other')['passes']
    ['2026-12-05T00:00:00Z']
    """
    out = _clean(record)
    if out.get("check", "") != check:
        out = {}
    out = {"check": check, "failed": "", "last_failed": "", "passes": [], **out}
    if state == OPEN:
        out["failed"] = out["failed"] or _stamp(now)
        out["last_failed"] = _stamp(now)
        out["passes"] = []
    elif state == DISCHARGED:
        out["passes"] = [*out["passes"][:1], _stamp(now)]
    else:
        out["passes"] = []
    return out


def agent_filed(body: str) -> bool:
    r"""Whether *body* ends with the needs-human marker, alone on its line, outside fenced
    code (what :mod:`openloops.task_lint` counts as the marker).

    >>> agent_filed("Ask.\n\n<!-- needs-human -->\n")
    True
    >>> agent_filed("Agents write `<!-- needs-human -->` at the end.")
    False
    """
    from openloops.task_lint import marker_lines

    lines = str(body or "").replace("\r\n", "\n").rstrip().split("\n")
    return bool(lines) and (len(lines) - 1) in marker_lines(lines)


def decide(
    row: Mapping[str, Any],
    record: Mapping[str, Any],
    *,
    agent_filed: bool,
    reads_only: bool = True,
    min_gap: timedelta = DFLT_MIN_GAP,
    now: datetime | None = None,
    refusal_ttl: timedelta = DFLT_REFUSAL_TTL,
) -> tuple[str, list[str]]:
    """``(CLOSE, [])`` when the sweep may close this task, ``(LOOKS_DONE, missing)`` when
    its check passes but a condition of ADR-015 §6 is not met, ``("", [])`` when its check
    does not pass. *record* is the task's record after this look (:func:`observe`);
    *reads_only*, whether the write guard's allowlist knows the check to only read (it runs
    unattended on every pass). Pure.
    """
    if row.get("state") != DISCHARGED:
        return "", []
    missing = []
    if not agent_filed:
        missing.append("not filed by an agent")
    if not reads_only:
        missing.append("its check is not known to only read")
    now = now or datetime.now(timezone.utc)
    refused_at = _when(str(record.get("refused_at") or ""))
    if (
        record.get("refused")
        and record.get("refused") == record.get("check")
        and refused_at is not None
        and now - refused_at < refusal_ttl
    ):  # a refusal stands for a day, then the writer is asked again
        missing.append(f"the writer refused it: {record.get('refused_why') or '?'}")
    created = _when(str(row.get("created") or ""))
    failed = _when(str(record.get("last_failed") or ""))
    if failed is None or (created is not None and failed < created):
        missing.append("never seen failing since it was filed")
    passes = [p for p in (_when(s) for s in record.get("passes") or ()) if p]
    if len(passes) < 2:
        missing.append("passed once so far")
    elif passes[-1] - passes[0] < min_gap:
        missing.append(f"its passes are less than {min_gap} apart")
    return (LOOKS_DONE, missing) if missing else (CLOSE, [])


@contextlib.contextmanager
def _one_pass_at_a_time(store: MutableMapping[str, str]):
    """Hold a lock beside the default store while a pass reads and writes its records, so
    a job and a manual run never interleave; another store is the caller's to guard."""
    root = getattr(store, "root", None)
    try:
        import fcntl
    except ImportError:  # no flock (Windows): one pass at a time is the caller's
        fcntl = None
    if root is None or fcntl is None:
        yield
        return
    lock_path = (
        Path(root).parent / f"{Path(root).name}.lock"
    )  # outside the store's keys
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise BlockingIOError("another sweep pass is running") from exc
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def sweep_and_close(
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
    ``{ref, title, state, decision, missing, action, reason}``. On a ``close`` decision
    the writer is asked, for real with ``close=True`` and as a dry run without (its own
    conditions and the check once more, nothing written): ``action`` is its answer
    (``closed``, ``refused``, ``open``, ``error``...) and ``reason`` its reason; a task it
    would not close is listed as "looks done" with that reason. A task whose record cannot
    be read or written is reported (``action`` ``error``) and the pass goes on.

    Seams: ``issues=`` (default: ``gh`` search of the open ``manual-task`` issues of
    *owners*), ``store=`` (:func:`observations_store`), ``owed=``
    (:func:`openloops.obligations.owed`), ``closer=`` (a ``closer.report``-shaped call
    for one ref, default the real writer).
    """
    from openloops import obligations

    now = now or datetime.now(timezone.utc)
    store = observations_store() if store is None else store
    owners = list(owners or obligations.configured_owners())
    result: dict[str, Any] = {
        "rows": [],
        "closed": [],
        "looks_done": [],
        "incomplete": "",
    }
    with _one_pass_at_a_time(store):  # before any check runs: one pass at a time
        try:
            if issues is None:
                issues = obligations.gh_issues(owners=owners)
            saturated = tuple(getattr(issues, "saturated", ()) or ())
            report = (owed or obligations.owed)(
                owners=owners, issues_source=list(issues)
            )
        except obligations.GhUnavailable as exc:
            result["incomplete"] = f"the tasks could not be listed: {exc}"
            return result
        if not report.get("listed", True):
            result["incomplete"] = (
                f"the tasks could not be listed: {report.get('error')}"
            )
        elif report.get("truncated") or saturated:
            result["incomplete"] = (
                "more open tasks than one listing returns: some were not seen"
            )
        marked = {
            f"{_repo_of(i)}#{i.get('number')}": agent_filed(str(i.get("body") or ""))
            for i in issues
        }
        for row in report.get("rows", ()):
            result["rows"].append(
                out := _sweep_row(
                    row,
                    marked=marked,
                    store=store,
                    now=now,
                    close=close,
                    closer=closer,
                    min_gap=min_gap,
                )  # fmt: skip
            )
            if out["action"] == "closed" and close:
                result["closed"].append(out["ref"])
            if out["decision"] == LOOKS_DONE:
                result["looks_done"].append(out["ref"])
    return result


def _sweep_row(
    row: Mapping[str, Any],
    *,
    marked: Mapping[str, bool],
    store: MutableMapping[str, str],
    now: datetime,
    close: bool,
    closer: Callable[..., Mapping[str, Any]] | None,
    min_gap: timedelta,
) -> dict[str, Any]:
    """One task's look, record and decision; an error is this row's, never the pass's."""
    from openloops.predicate_safety import write_effect

    ref = f"{row['repo']}#{row['number']}"
    out = {"ref": ref, "title": row.get("title", ""), "state": row.get("state"),
           "decision": "", "missing": [], "action": "", "reason": ""}  # fmt: skip
    predicate = str(row.get("predicate") or "")
    check = check_id(predicate)

    def save(record: Mapping[str, Any]) -> None:
        store[_key(ref)] = json.dumps(record, sort_keys=True)

    try:
        record = observe(_read(store, ref), str(row.get("state")), now, check=check)
        save(record)
        reads_only = not predicate or not write_effect(
            predicate, unknown_program="allowlist"
        )
        decision, missing = decide(
            row, record, agent_filed=marked.get(ref, False), reads_only=reads_only,
            min_gap=min_gap, now=now,
        )  # fmt: skip
        out.update(decision=decision, missing=missing)
        if decision != CLOSE:
            return out
        # A dry run first: the writer reads the body now and runs its own check, which must
        # be the one whose passes were counted (a search listing can lag an edit)
        said = _close(ref, now=now, closer=closer, dry_run=True)
        current = check_id(said.get("check"))
        if said.get("action") == "closed" and current != check:
            said = {
                "action": "changed",
                "reason": "its Verify line changed since its passes were counted",
            }
            save(observe({}, "", now, check=current))  # count again, for the new check
        elif said.get("action") == "closed" and close:
            said = _close(ref, now=now, closer=closer, dry_run=False)
        out.update(
            action=str(said.get("action", "")), reason=str(said.get("reason", ""))
        )
        if out["action"] == "open":  # the writer's own run of the check failed: a fail
            save(observe(record, OPEN, now, check=check))
        elif (
            out["action"] == "refused"
        ):  # not asked again for DFLT_REFUSAL_TTL, or until the check changes
            save({**record, "refused": check, "refused_why": out["reason"],
                  "refused_at": _stamp(now)})  # fmt: skip
        if out["action"] != "closed":
            out.update(decision=LOOKS_DONE, missing=[out["reason"] or out["action"]])
    except Exception as exc:  # noqa: BLE001 - one task's trouble must not stop the pass
        out.update(decision="", action="error", reason=f"{type(exc).__name__}: {exc}")
    return out


def _read(store: Mapping[str, str], ref: str) -> dict[str, Any]:
    try:
        text = store[_key(ref)]
    except KeyError:
        return {}
    try:
        return _clean(json.loads(text))
    except ValueError:
        return {}


def _close(
    ref: str,
    *,
    now: datetime,
    closer: Callable[..., Mapping[str, Any]] | None,
    dry_run: bool,
) -> Mapping[str, Any]:
    """Close *ref* through the one writer: nothing ran, its check is run once more, and
    the writer's own conditions decide (ADR-015 §4). The comment's
    attempt id (``sweep-<day>-closed``) says the sweep closed it."""
    if closer is None:
        from openloops import closer as writer

        closer = writer.report
    day = now.astimezone(timezone.utc)
    return closer(
        ref,
        attempt=lambda action: f"sweep-{day:%Y%m%d}-{action}",
        outcome="check-only",
        dry_run=dry_run,
    )


def recheck_closed(
    *,
    owners: Sequence[str] | None = None,
    days: int = DFLT_RECHECK_DAYS,
    issues: Sequence[Mapping[str, Any]] | None = None,
    owed: Callable[..., Mapping[str, Any]] | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """The manual tasks closed as completed in the last *days* whose check fails now, or gives no answer: a
    Done that was not done. Reads only; each row is ``{ref, title, state, evidence}``.

    ``issues=`` defaults to a ``gh`` search of the tasks closed since then; an owner the
    search could not read, or one with more closed tasks than one search returns, is a
    row of its own with ``state`` ``?``, and so is a task whose check gave no answer, so a
    silent "nothing to reopen" never hides it.
    """
    from openloops import obligations

    now = now or datetime.now(timezone.utc)
    owners = list(owners or obligations.configured_owners())
    gaps: list[dict[str, Any]] = []
    if issues is None:
        since = (now - timedelta(days=days)).date().isoformat()
        issues, gaps = _closed_since(owners, since)
    report = (owed or obligations.owed)(owners=owners, issues_source=list(issues))
    return gaps + [
        {
            "ref": f"{row['repo']}#{row['number']}",
            "title": row.get("title", ""),
            "state": OPEN if row.get("state") == OPEN else "?",
            "evidence": row.get("evidence", ""),
        }
        for row in report.get("rows", ())
        if row.get("state") == OPEN
        or (
            row.get("state") == UNKNOWN
            and (
                row.get("predicate")
                or obligations.names_two_commands("", row.get("verify") or "")
            )
        )
    ]


#: The most closed tasks one owner's search returns.
DFLT_SEARCH_LIMIT = 100


def _closed_since(
    owners: Sequence[str], since: str, *, limit: int = DFLT_SEARCH_LIMIT
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The ``manual-task`` issues of *owners* closed as completed on or after *since*
    (``gh``), and a ``?`` row per owner that could not be read in full."""
    import subprocess

    from openloops.obligations import DFLT_LABEL

    out: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []

    def gap(owner: str, why: str) -> None:
        gaps.append({"ref": owner, "title": "", "state": "?", "evidence": why})

    for owner in dict.fromkeys(owners):
        command = [
            "gh", "search", "issues", "--owner", owner, "--label", DFLT_LABEL,
            "--state", "closed", "--closed", f">={since}", "--limit", str(limit),
            "--json", "createdAt,number,repository,title,url,body",
            "--", "reason:completed",
        ]  # fmt: skip
        try:
            done = subprocess.run(  # noqa: S603 - a fixed gh read
                command, capture_output=True, text=True, timeout=60, check=False
            )
            found = json.loads(done.stdout or "[]") if done.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
            gap(owner, f"the search failed: {exc}")
            continue
        if found is None:
            gap(owner, f"the search failed: {(done.stderr or '').strip()[:200]}")
            continue
        if len(found) >= limit:
            gap(owner, f"{limit} or more closed since {since}: only {limit} re-checked")
        out += found
    return out, gaps


__all__ = [
    "AGENT_MARKER",
    "CLOSE",
    "DFLT_MIN_GAP",
    "DFLT_RECHECK_DAYS",
    "LOOKS_DONE",
    "decide",
    "observations_store",
    "agent_filed",
    "check_id",
    "observe",
    "recheck_closed",
    "sweep_and_close",
]
