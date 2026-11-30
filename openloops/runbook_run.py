"""Run an approved run plan: exactly the approved commands, no model, close on the check.

ADR-018. A plan (:class:`openloops.runbook.Plan`) is written by an agent and approved by
the owner once, by its hash. This module is the executor, and it holds no judgement:

- it refuses a plan with no approval for its **current** hash, an approval older than
  :data:`DFLT_APPROVAL_HOURS`, or a plan :func:`openloops.runbook.validate` rejects (the
  risk floor is recomputed from the text, so a plan cannot talk its way past it);
- it runs each step's command exactly as written, in order, with a time limit, its
  output captured to a local log (mode 0600) and never posted anywhere;
- before a step it runs the step's check, and skips the command when the check already
  passes, so running a plan twice is harmless;
- a step whose dependencies did not succeed is skipped; a step that needs a person at a
  terminal (:attr:`Step.interactive`) runs only when the owner started the run from one
  (``tty=True``);
- after an issue's last step it hands the outcome to :mod:`openloops.closer`, which
  closes the issue only on a passing check (ADR-015).

``ol runbook run PLAN --only-checks`` needs no approval: it runs no command, only the
checks, and closes what already passes (the closer's four conditions still apply).

Nothing in the core imports this module. :func:`run_step` is the one place a step's
command is run; ``ol do`` (ADR-015 §2) is meant to call it too.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
from collections.abc import Callable, Iterable, MutableMapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from openloops import closer as _closer
from openloops.obligations import PredicateOutcome, shell_predicate
from openloops.runbook import Plan, Step, plan_hash, validate
from openloops.store import AtomicTextFiles, data_dir

__all__ = [
    "runbooks_store",
    "save_plan",
    "load_plan",
    "approve",
    "approval_of",
    "plans",
    "run_step",
    "run_plan",
    "shell_runner",
]

#: An approval binds to one hash and lasts this long: a plan is a snapshot of issues
#: that keep changing.
DFLT_APPROVAL_HOURS = 48
DFLT_CHECK_TIMEOUT = 120.0
#: How much of a step's output the report keeps (the full output stays in the log).
DFLT_TAIL_CHARS = 600

Runner = Callable[..., tuple[int | None, str]]


def runbooks_store(root: str | Path | None = None) -> MutableMapping[str, str]:
    """``~/.local/share/openloops/runbooks/``: ``plans/``, ``approvals/``, ``reports/``."""
    return AtomicTextFiles(Path(root) if root else data_dir() / "runbooks")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def save_plan(plan: Plan, *, store: MutableMapping[str, str]) -> str:
    """Write *plan* under ``plans/<id>.json``; returns its hash."""
    if not re.fullmatch(r"[\w.-]+", plan.id or ""):
        raise ValueError(f"plan id {plan.id!r}: use letters, digits, '.', '_' or '-'")
    store[f"plans/{plan.id}.json"] = json.dumps(
        plan.to_dict(), indent=1, ensure_ascii=False
    )
    return plan_hash(plan)


def load_plan(ref: str, *, store: MutableMapping[str, str]) -> Plan:
    """A plan by id, or by the path of a plan file."""
    path = Path(ref).expanduser()
    if path.suffix == ".json" and path.is_file():
        return Plan.from_mapping(json.loads(path.read_text(encoding="utf-8")))
    try:
        return Plan.from_mapping(json.loads(store[f"plans/{ref}.json"]))
    except KeyError:
        raise KeyError(
            f"no run plan {ref!r} (looked in plans/ of the runbooks store)"
        ) from None


def approve(
    plan: Plan,
    *,
    via: str,
    discussed: Iterable[str] = (),
    store: MutableMapping[str, str],
    now: datetime | None = None,
) -> dict[str, Any]:
    """Record the owner's approval of *plan*'s current hash.

    ``via`` says how the owner approved (``"terminal"``, ``"board:<event id>"``,
    ``"session: <the owner's words>"``); ``discussed`` names the ``discuss``-level steps
    the owner said yes to by name. A plan that does not validate is not approvable.
    """
    discussed = sorted(set(discussed))
    if problems := validate(plan, discussed=discussed):
        raise ValueError("this plan cannot be approved:\n  " + "\n  ".join(problems))
    digest = plan_hash(plan)
    record = {
        "plan": plan.id,
        "hash": digest,
        "via": via,
        "discussed": discussed,
        "at": (now or _now()).isoformat(timespec="seconds"),
    }
    store[f"approvals/{digest}.json"] = json.dumps(record, indent=1, ensure_ascii=False)
    return record


def approval_of(
    plan: Plan,
    *,
    store: MutableMapping[str, str],
    now: datetime | None = None,
    hours: float = DFLT_APPROVAL_HOURS,
) -> dict[str, Any] | None:
    """The live approval of *plan*'s current hash, or ``None`` (none, or expired)."""
    try:
        record = json.loads(store[f"approvals/{plan_hash(plan)}.json"])
    except KeyError:
        return None
    at = datetime.fromisoformat(record["at"])
    if (now or _now()) - at > timedelta(hours=hours):
        return None
    return record


# --------------------------------------------------------------------------------
# Running one step.


def plans(
    *,
    store: MutableMapping[str, str],
    now: datetime | None = None,
    include_ran: bool = False,
) -> list[dict[str, Any]]:
    """The stored plans, newest first, each ``{plan, title, hash12, state, counts, page, created}``.

    ``state`` is ``waiting`` (no live approval for its current hash: it needs the owner),
    ``approved`` (approved, no run since), or ``ran`` (a report exists since the
    approval). ``ran`` plans are left out unless ``include_ran``.
    """
    from openloops.runbook import counts

    rows = []
    for key in sorted(
        k for k in store if k.startswith("plans/") and k.endswith(".json")
    ):
        try:
            plan = Plan.from_mapping(json.loads(store[key]))
        except (ValueError, KeyError, TypeError):
            continue
        approval = approval_of(plan, store=store, now=now)
        reports = sorted(k for k in store if k.startswith(f"reports/{plan.id}-"))
        state = "waiting"
        if approval:
            stamp = approval["at"].replace("-", "").replace(":", "")[:15]
            ran = any(k[len(f"reports/{plan.id}-") :][:15] >= stamp for k in reports)
            state = "ran" if ran else "approved"
        if state == "ran" and not include_ran:
            continue
        rows.append(
            {
                "plan": plan.id,
                "title": plan.title,
                "hash12": plan_hash(plan)[:12],
                "state": state,
                "counts": counts(plan),
                "page": plan.page,
                "created": plan.created,
            }
        )
    return sorted(rows, key=lambda r: r["created"] or "", reverse=True)


def shell_runner(
    command: str,
    *,
    cwd: str | None,
    timeout: float,
    tty: bool,
    log_path: Path | None,
) -> tuple[int | None, str]:
    """Run *command* with ``bash``; return ``(exit status, output)``.

    Output goes to *log_path* (created 0600) and, with ``tty``, to this terminal as it
    comes, with the terminal's input attached so a login prompt can be answered. Without
    ``tty`` input is closed: a step that waits for input fails instead of hanging.
    ``None`` is a step that could not run or ran out of time.
    """
    workdir = os.path.expanduser(cwd) if cwd else None
    if workdir and not os.path.isdir(workdir):
        return None, f"working directory does not exist: {cwd}"
    log = None
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        log = os.fdopen(fd, "w", encoding="utf-8")
    chunks: list[str] = []
    try:
        process = subprocess.Popen(  # noqa: S603 - running the approved command IS the job
            ["/bin/bash", "-c", command],
            cwd=workdir,
            stdin=None if tty else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=not tty,
        )
    except OSError as exc:
        if log:
            log.close()
        return None, f"could not start: {exc}"

    def pump() -> None:
        assert process.stdout is not None
        for line in process.stdout:
            chunks.append(line)
            if log:
                log.write(line)
            if tty:
                sys.stdout.write(line)
                sys.stdout.flush()

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    status: int | None
    try:
        status = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill(process, group=not tty)
        status = None
        chunks.append(f"\n[ol runbook: stopped after {timeout:g}s]\n")
    reader.join(timeout=5)
    if log:
        log.close()
    return status, "".join(chunks)


def _kill(process: subprocess.Popen, *, group: bool) -> None:
    """Stop a step and whatever it started (its process group, when it has its own)."""
    try:
        if group and hasattr(os, "killpg"):
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        else:
            process.kill()
    except (ProcessLookupError, PermissionError, OSError):
        process.kill()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:  # pragma: no cover - best effort
        pass


def run_step(
    step: Step,
    *,
    runner: Runner = shell_runner,
    tty: bool = False,
    log_path: Path | None = None,
) -> dict[str, Any]:
    """Run one step's command; ``ok`` when it exits 0 and its output matches ``expect``.

    Returns ``{status, ok, why, tail}``; ``tail`` is the end of the output, for the local
    report only.
    """
    status, output = runner(
        step.command,
        cwd=step.cwd,
        timeout=float(step.timeout),
        tty=tty,
        log_path=log_path,
    )
    ok, why = status == 0, ""
    if status is None:
        why = "could not run or ran out of time"
    elif status != 0:
        why = f"exited {status}"
    elif step.expect and not re.search(step.expect, output or "", re.MULTILINE):
        ok, why = False, f"output does not match {step.expect!r}"
    return {
        "status": status,
        "ok": ok,
        "why": why,
        "tail": (output or "")[-DFLT_TAIL_CHARS:],
    }


# --------------------------------------------------------------------------------
# Running a plan.


def run_plan(
    plan: Plan,
    *,
    store: MutableMapping[str, str],
    runner: Runner = shell_runner,
    run_check: Callable[[str], PredicateOutcome] | None = None,
    close: Callable[..., dict[str, Any]] = _closer.report,
    tty: bool = False,
    only_checks: bool = False,
    only: Iterable[str] | None = None,
    dry_run: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Run *plan*'s approved steps, in order; return the run report (also stored).

    ``only`` limits the run to some step ids (a pilot): the others are ``held``.
    ``only_checks`` runs no command, needs no approval, and closes what already passes.
    ``dry_run`` runs nothing and writes nothing: it says what would run.
    """
    run_check = run_check or (
        lambda cmd: shell_predicate(cmd, timeout=DFLT_CHECK_TIMEOUT)
    )
    started = now or _now()
    digest = plan_hash(plan)
    report: dict[str, Any] = {
        "plan": plan.id,
        "hash": digest,
        "started": started.isoformat(timespec="seconds"),
        "mode": "checks"
        if only_checks
        else ("dry-run" if dry_run else ("terminal" if tty else "unattended")),
        "steps": [],
        "issues": [],
        "refused": "",
    }
    if not only_checks:
        approval = approval_of(plan, store=store, now=started)
        if approval is None:
            report["refused"] = (
                f"no live approval for plan {plan.id} at hash {digest[:12]}: "
                f"approve it first (`ol runbook approve {plan.id}`)"
            )
            return report
        if problems := validate(plan, discussed=approval.get("discussed", ())):
            report["refused"] = "the plan no longer validates: " + "; ".join(problems)
            return report
        report["approval"] = approval

    selected = set(only) if only is not None else None
    last_of_issue = {s.issue: s.id for s in plan.steps}
    outcome: dict[str, str] = {}
    issue_state: dict[str, dict[str, Any]] = {}
    logs = Path(getattr(store, "root", data_dir() / "runbooks")) / "logs" / plan.id

    for step in plan.steps:
        row: dict[str, Any] = {
            "step": step.id,
            "issue": step.issue,
            "command": step.command,
        }
        state = issue_state.setdefault(
            step.issue, {"ran": [], "failed": False, "already": False}
        )

        def done(result: str, **extra: Any) -> None:
            row.update(result=result, **extra)
            outcome[step.id] = result
            report["steps"].append(row)

        if selected is not None and step.id not in selected:
            done("held")
            continue
        blocked = [
            d for d in step.after if outcome.get(d) not in ("ok", "already-done")
        ]
        if blocked:
            done("skipped", why=f"waits on {', '.join(blocked)}")
            state["failed"] = True
            continue
        if step.check:
            pre = run_check(step.check)
            if pre.status == 0:
                state["already"] = True
                done(
                    "already-done",
                    why="its check already passes; the command did not run",
                )
                continue
        if only_checks:
            done("not-run", why="checks only")
            continue
        if step.interactive and not tty:
            done("needs-terminal", why="needs the owner at a terminal: run with --tty")
            state["failed"] = True
            continue
        if dry_run:
            done("would-run")
            continue
        result = run_step(
            step, runner=runner, tty=tty, log_path=logs / f"{step.id}.log"
        )
        state["ran"].append(step.command)
        if result["ok"]:
            done("ok", status=result["status"], tail=result["tail"])
        else:
            state["failed"] = True
            done(
                "failed",
                status=result["status"],
                why=result["why"],
                tail=result["tail"],
            )

    # One report per issue, after its last step, through the one writer.
    for issue, state in issue_state.items():
        last = last_of_issue[issue]
        steps = [s for s in plan.steps if s.issue == issue]
        if not any(outcome.get(s.id) not in ("held",) for s in steps):
            continue
        final = next(s for s in steps if s.id == last)
        results = {outcome.get(s.id) for s in steps}
        if dry_run or results <= {"held", "would-run"}:
            continue
        check = final.check
        if state["ran"]:
            kind = "failed" if state["failed"] else "done"
        elif state["already"]:
            kind = "check-only"
        else:
            continue  # nothing ran (skipped, needs a terminal): nothing to report
        if kind == "done" and not final.close:
            continue
        closed = close(
            issue,
            attempt=f"{digest[:12]}-{issue.rsplit('#', 1)[-1]}",
            ran=" && ".join(state["ran"]) if state["ran"] else "",
            outcome=kind,
            check=check,
            check_source=f"run plan {digest[:8]}" if check else "",
            run_check=run_check,
        )
        report["issues"].append(closed)

    report["finished"] = _now().isoformat(timespec="seconds")
    report["counts"] = _counts(report)
    if not dry_run:
        stamp = started.strftime("%Y%m%dT%H%M%S")
        store[f"reports/{plan.id}-{stamp}.json"] = json.dumps(
            report, indent=1, ensure_ascii=False
        )
    return report


def _counts(report: dict[str, Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in report["steps"]:
        counts[row["result"]] = counts.get(row["result"], 0) + 1
    for row in report["issues"]:
        key = f"issue-{row['action']}"
        counts[key] = counts.get(key, 0) + 1
    return counts
