"""``ol do <task> -- <command>``: run a manual task's command and report it (ADR-015 §2-3).

The wrapper for the task whose command the person types. It is a one-step run plan with
no approval file: the person typing the command *is* the approval, so what the plan
machinery guards against (a command nobody read) cannot happen here. What it reuses:

- :func:`openloops.closer.report` for every GitHub write: with ``outcome="check-only"``
  first (the task is closed, refused or its check already passes: nothing runs; a pass
  closes it, so a repeated paste is harmless) and with ``outcome="done"`` after a run
  that exited 0 (the check decides; one comment; close only on a pass).
- :func:`openloops.command_risk.risk_floor` as the default ``check=``: ``run`` and
  ``show`` go ahead, ``discuss`` asks the person to type the task number, ``refuse``
  stops. A guard against accident, not a boundary (ADR-015 §3).
- :func:`openloops.runbook_run.run_task` to run it: on the person's own terminal, no time
  limit, nothing captured.

A **receipt** is written before the command starts (its start time and the command's
hash, never its text) and finished after it. One that never finishes, because the wrapper
was killed, reads as ``stalled`` and nothing is written to GitHub for it. A non-zero exit
is recorded locally (126 and 127: could not run; above 128, or Ctrl-C: interrupted) and
leaves the task open and untouched. The command is typed by a person at a terminal: with no
terminal nothing runs, and what is posted never carries the command's text. Imported by nothing in the core; ``tools.task_do`` loads it
lazily and only ``ol`` reaches it.
"""

from __future__ import annotations

import json
import os
import re
import secrets
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from openloops.command_risk import risk_floor

__all__ = ["do_task", "exit_kind", "receipts", "receipts_dir"]

#: ``ol do`` answers by what happened to the task: 0 closed (or already done), 1 not run
#: (refused, not confirmed, could not read), 2 ran and left it open, 3 ``gh`` failed.
EXIT = {"closed": 0, "refused": 1, "open": 2, "ran-unreported": 2, "error": 3}


def receipts_dir() -> Path:
    """Where the receipts live: ``<data dir>/do`` (``OPENLOOPS_DATA_DIR`` moves it)."""
    from openloops.store import data_dir

    return data_dir() / "do"


def exit_kind(status: int | None, *, interrupted: bool = False) -> str:
    """How a command's exit status reads.

    >>> [exit_kind(s) for s in (0, 1, 126, 127, 130, 137, None)]
    ['ok', 'failed', 'could-not-run', 'could-not-run', 'interrupted', 'interrupted', 'could-not-run']
    >>> exit_kind(None, interrupted=True)
    'interrupted'
    """
    if status == 0:
        return "ok"
    if interrupted:
        return "interrupted"
    if status is None or status in (126, 127):
        return "could-not-run"
    return "interrupted" if status > 128 else "failed"


def _write(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(record, f, indent=1)
    os.replace(tmp, path)


def receipts(*, dir: Path | None = None) -> list[dict[str, Any]]:
    """Every receipt, newest first, each with a ``state``: what ended it, or ``stalled``
    when it was started and never finished (the wrapper was killed)."""
    out = []
    for path in sorted((dir or receipts_dir()).glob("*.json"), reverse=True):
        try:
            rec = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        rec["state"] = rec.get("kind") if rec.get("finished") else "stalled"
        out.append(rec)
    return out


def _iso(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _id(ref: str, now: datetime) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", ref).strip("-")
    return f"{now:%Y%m%dT%H%M%S%f}-{slug}-{secrets.token_hex(3)}"


def do_task(
    ref: str,
    command: str,
    *,
    check: Callable[[str], tuple[str, list[str]]] = risk_floor,
    attended: bool = True,
    ask: Callable[[str], str] | None = None,
    say: Callable[[str], None] | None = None,
    runner: Callable[..., Any] | None = None,
    receipts_path: Path | None = None,
    now: datetime | None = None,
    dry_run: bool = False,
    **report_kw: Any,
) -> dict[str, Any]:
    """Run *command* for manual task *ref* and report it. Returns the outcome as data::

        {ref, action, reason, ran, status, level, reasons, receipt, commented}

    ``action``: ``closed`` (its check passes: before the command, so nothing ran, or after
    it; ``ran`` says which), ``open`` (the command ran, or could not, and the task stays
    open), ``ran-unreported`` (it ran and exited 0 but GitHub was not told: the task
    changed under it, or ``gh`` failed; ``ol done REF`` reports it), ``refused`` (the
    task is not one this may touch, the safety check said no, nobody confirmed, or there
    is no terminal), or ``error`` (``gh`` failed before anything ran).

    ``attended`` is whether a person is at the terminal (the CLI passes ``stdin.isatty()``):
    the person typing the command is the approval, so without one nothing runs. ``ask`` and
    ``say`` are that terminal: without ``ask`` a command that needs confirmation is
    refused. ``report_kw`` goes to :func:`openloops.closer.report` (``gh=``, ``owners=``,
    ``login=``, ``run_check=``, ``deliver=``) and ``runner`` to
    :func:`openloops.runbook_run.run_task`: the test seams. ``dry_run`` decides as usual and
    neither runs nor writes anything.
    """
    from openloops import closer, runbook_run
    from openloops.obligations import TWO_COMMANDS
    from openloops.runbook import Step, parse_ref

    command = (command or "").strip()
    owner, repo, number = parse_ref(ref)
    ref = f"{owner}/{repo}#{number}"
    say = say or (lambda text: None)
    day = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    out: dict[str, Any] = {
        "ref": ref, "action": "refused", "reason": "", "ran": False, "status": None,
        "level": None, "reasons": [], "receipt": None, "commented": False,
    }  # fmt: skip
    if not command:
        out["reason"] = "no command: ol do REF -- COMMAND"
        return out
    if not attended and not dry_run:
        out["reason"] = (
            "ol do runs a command only at a terminal: the person typing it is the approval"
        )
        return out

    def attempt(action: str) -> str:
        return f"do-{day:%Y%m%d}-{action}"

    # Closed, not ours, or its check already passes? Then nothing runs, and a pass closes
    # (so pasting the line twice is harmless). Before any prompt: no question for a task
    # this cannot touch.
    before = closer.report(
        ref, attempt=attempt, outcome="check-only", dry_run=dry_run, **report_kw
    )
    out["commented"] = bool(before.get("commented"))
    if before["action"] == "closed":
        reason = "its check already passes; the command did not run"
        out.update(
            action="open" if dry_run else "closed",
            reason=("dry run: would close, " + reason) if dry_run else reason,
        )
        return out
    if before.get("two_commands"):  # nothing can say whether it is done already
        out["reason"] = f"{TWO_COMMANDS}, so nothing can be checked before it runs"
        return out
    run_check = report_kw.get("run_check") or closer.default_run_check
    if before["action"] == "no-check" and runbook_run.looks_done(
        before.get("check") or "", ref=ref, run_check=run_check
    ):
        out["reason"] = runbook_run.LOOKS_DONE
        return out
    if before["action"] in ("refused", "error"):
        out.update(action=before["action"], reason=before["reason"])
        return out

    level, reasons = check(command)
    out.update(level=level, reasons=list(reasons))
    if level == "refuse":
        out["reason"] = "the safety check refuses this command: " + "; ".join(reasons)
        return out
    if level == "discuss":
        say("This command needs your word first: " + "; ".join(reasons))
        typed = ask(f"Type the task number ({number}) to run it: ") if ask else ""
        if typed.strip().lstrip("#") != str(number):
            out["reason"] = (
                "not confirmed: " + "; ".join(reasons)
                if ask
                else "needs your confirmation, and there is no terminal to ask"
            )
            return out
    elif level == "show" and reasons:
        say("Running: " + "; ".join(reasons))
    if dry_run:
        out.update(
            action="open",
            reason="dry run: the command would run, then the check decides",
        )
        return out

    rid = _id(ref, day)
    path = (receipts_path or receipts_dir()) / f"{rid}.json"
    receipt = {"id": rid, "ref": ref, "started": _iso(day), "level": level}
    _write(path, receipt)  # first: a wrapper killed from here on reads as stalled
    out["receipt"] = str(path)

    step = Step(id="do", issue=ref, command=command, close=False, interactive=True)
    run_kw = {"runner": runner} if runner else {}
    ran = runbook_run.run_task(step, tty=True, attended_timeout=None, **run_kw)
    status = ran.get("status")
    kind = exit_kind(status, interrupted=bool(ran.get("interrupted")))
    out.update(ran=True, status=status)
    done = {
        **receipt,
        "finished": _iso(datetime.now(timezone.utc)),
        "status": status,
        "kind": kind,
    }
    _write(path, done)
    if kind != "ok":
        out.update(action="open", reason=_why(kind, status))
        return out

    # The command text is never posted: it was typed, not reviewed, and may carry a secret.
    after = closer.report(
        ref,
        attempt=attempt,
        ran="a command run with `ol do`",
        ran_label="a command run with `ol do`",
        outcome="done",
        **report_kw,
    )
    action = {"closed": "closed", "attempted": "open", "no-check": "open"}.get(
        after["action"], "ran-unreported"
    )
    reason = after["reason"]
    if action == "ran-unreported":
        reason = f"the command ran (exit 0) but GitHub was not told: {reason}; run `ol done {ref}`"
    out.update(action=action, reason=reason, commented=bool(after.get("commented")))
    _write(path, {**done, "reported": after["action"]})
    return out


def _why(kind: str, status: int | None) -> str:
    return {
        "failed": f"the command exited {status}; the task stays open",
        "interrupted": f"the command was interrupted (exit {status}); the task stays open",
        "could-not-run": "the command could not run; the task stays open",
    }[kind]
