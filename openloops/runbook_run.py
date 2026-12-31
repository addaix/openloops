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
  (``tty=True``), on his own terminal and with no time limit
  (:data:`DFLT_ATTENDED_TIMEOUT`): he is there, and Ctrl-C stops the run (what
  succeeded stays done; the same line resumes);
- at a terminal, ``say=`` is told what each step is before it runs (its id, issue and
  note: what to have ready) and how it ended after, and ``ask=`` is asked before going
  on past a step that failed, so no step's end runs silently into the next one's prompt:
  only a clear yes goes on (:func:`goes_on`), anything else stops the run;
- after an issue's last step it hands the outcome to :mod:`openloops.closer`, which
  closes the issue only on a passing check (ADR-015).

``ol runbook run PLAN --only-checks`` needs no approval: it runs no command, only the
checks, and closes what already passes (the closer's four conditions still apply).

Nothing in the core imports this module. :func:`run_step` is the one place a step's
command is run; ``ol do`` (ADR-015 §2) is meant to call it too.
"""

from __future__ import annotations

import contextlib
import functools
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import threading
from collections.abc import Callable, Iterable, Mapping, MutableMapping
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:  # POSIX only; run plans need bash, but this module is imported everywhere
    import termios
except ImportError:  # pragma: no cover - Windows
    termios = None  # type: ignore[assignment]

from openloops import closer as _closer
from openloops.command_risk import combine
from openloops.obligations import (
    DFLT_CHECK_TIMEOUT,
    PredicateOutcome,
    shell_predicate,
)
from openloops.runbook import (
    HALF_SUFFIXES,
    Plan,
    Step,
    normal_ref,
    plan_hash,
    split,
    steps_by_issue,
    validate,
)
from openloops.issue_now import CHANGED, UNKNOWN, Found, compared, digest_of
from openloops.leave_out import approved_since
from openloops.obligations import runbook_line
from openloops.predicate_safety import write_effect
from openloops.stakes import read_step
from openloops.vacuous import cannot_fail
from openloops.store import AtomicTextFiles, data_dir

__all__ = [
    "runbooks_store",
    "save_plan",
    "load_plan",
    "approve",
    "approval_of",
    "plans",
    "run_step",
    "run_task",
    "run_plan",
    "goes_on",
    "done_steps",
    "history",
    "ran_before",
    "ran_before_text",
    "no_way_back",
    "flush_stdin",
    "shell_runner",
    "approve_line",
]

#: An approval binds to one hash and lasts this long: a plan is a snapshot of issues
#: that keep changing.
DFLT_APPROVAL_HOURS = 48
#: Days after which a plan still waiting is ``stale`` (#403): its issues may have changed
#: since it was made, so it is made again (``ol runbook-issue``) rather than approved.
DFLT_STALE_PLAN_DAYS = 7
#: How far in the future a plan's date may be (clocks differ) before it reads stale.
DFLT_CLOCK_SKEW_MINUTES = 5
#: How far ahead of UTC a clock on Earth may be: a date, or a time that names no zone, is
#: read as UTC and may be this much in the future.
DFLT_ZONELESS_SKEW_MINUTES = 14 * 60
#: How much of a step's output the report keeps (the full output stays in the log).
DFLT_TAIL_CHARS = 600
#: The time limit of a step that needs the owner's hands when he runs the plan at his
#: terminal. ``None``: none. He is there, and Ctrl-C stops the run.
DFLT_ATTENDED_TIMEOUT: float | None = None

_TIMED_OUT = "[ol runbook: stopped after"
_INTERRUPTED = "[ol runbook: stopped by you (Ctrl-C)]"
#: The owner's terminal: this process's standard input.
_TERMINAL_FD = 0

Runner = Callable[..., tuple[int | None, str]]

#: Reads issues as they stand: ``{ref: {body, ...}, or None when it could not be read}``.
IssuesNow = Callable[[list[str]], Mapping[str, Any]]


def runbooks_store(root: str | Path | None = None) -> MutableMapping[str, str]:
    """``~/.local/share/openloops/runbooks/``: ``plans/``, ``approvals/``, ``reports/``."""
    return AtomicTextFiles(Path(root) if root else data_dir() / "runbooks")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _saved(plan_id: str, store: Mapping[str, str]) -> Plan | None:
    """The plan saved under *plan_id*, or ``None`` (none, or not readable)."""
    try:
        return Plan.from_mapping(json.loads(store[f"plans/{plan_id}.json"]))
    except (KeyError, ValueError, TypeError, AttributeError, OSError, RecursionError):
        return None


def _damaged_kin(plan: Plan, store: Mapping[str, str]) -> list[str]:
    """The ids of the plans *plan* is judged by (its halves, the plans it was split from)
    that are saved and cannot be read. Without them it may look current when it is not."""
    kin = [half.id for half in split(plan) if half.steps]
    above: Plan | None = plan
    while above and (parent := _parent_of(above)):
        kin.append(parent)
        above = _saved(parent, store)
    names = set(
        store
    )  # `in store` would read the file, and fail on one that is no text
    return [k for k in kin if f"plans/{k}.json" in names and not _saved(k, store)]


def _origin(half: Plan) -> tuple[str, str]:
    """The version *half* was split from, as (hash, date); ``("", "")`` when not known."""
    digest, _, made = half.split_from.partition("@")
    return digest, made


def _version(plan: Plan) -> tuple[str, str]:
    return plan_hash(plan), plan.created


def _halves(plan: Plan, store: Mapping[str, str]) -> tuple[list[str], list[str]]:
    """The ids of *plan*'s halves that are saved, and of those that are not though they
    would have steps. A plan split from another version, or never a half (another plan
    named ``<id>-auto``), counts for neither.

    Halves saved before ``split_from`` was kept are known by their date and step ids, and
    only together."""
    expected = [half for half in split(plan) if half.steps]
    saved = {half.id: _saved(half.id, store) for half in expected}
    ours = [k for k, half in saved.items() if half and _origin(half) == _version(plan)]
    if ours:
        return ours, [k for k in saved if k not in ours]
    if all(
        (old := saved[half.id])
        and not old.split_from
        and old.created == plan.created
        and [s.id for s in old.steps] == [s.id for s in half.steps]
        for half in expected
    ):
        return list(saved), []
    return [], []


def _parent_of(half: Plan) -> str:
    """The id of the plan *half* was split from, or ``""`` when it is not a half."""
    parent_id, _, suffix = half.id.rpartition("-")
    return parent_id if half.split_from and suffix in HALF_SUFFIXES else ""


def _made_again(half: Plan, store: Mapping[str, str]) -> str:
    """The id of the plan *half* was split from, when the one saved under it is another
    version (made again or changed since), or was left behind this way itself: *half* still
    holds the old commands. Else ``""``."""
    parent = _saved(_parent_of(half), store) if _parent_of(half) else None
    if parent is None:
        return ""
    if _version(parent) != _origin(half):
        return parent.id
    return _made_again(parent, store)


def with_origin(plan: Plan, *, store: Mapping[str, str]) -> Plan:
    """*plan*, with the ``split_from`` of the half saved under its id when it has none: a
    writer that made the file anew dropped it."""
    if plan.split_from:
        return plan
    before = _saved(plan.id, store)
    return replace(plan, split_from=before.split_from) if before else plan


def plan_not_saved(half: Plan, *, store: Mapping[str, str]) -> str:
    """Why *half* must not be saved: the plan it was split from is not the saved one. The
    saved plan is what tells the halves in use from those left behind. ``""`` when it may."""
    parent_id = _parent_of(half)
    if not parent_id:
        return ""
    parent = _saved(parent_id, store)
    if parent and _version(parent) == _origin(half):
        return ""
    if parent:
        return (
            f"{half.id} was split from another version of {parent_id} than the saved one; "
            "save that one first (ol runbook-save), or split the saved one again (a plan "
            "that is not its half needs another id)"
        )
    return (
        f"{half.id} was split from {parent_id}; save that one first (ol runbook-save)"
    )


def plan_age_days(plan: Plan, *, now: datetime | None = None) -> float | None:
    """How many days ago *plan* was made, from its ``created`` (a date or an ISO time;
    a date or a time with no zone is read as UTC), or ``None`` when it cannot be read.

    >>> from openloops.runbook import Plan
    >>> plan_age_days(Plan('p', '2026-12-01'), now=datetime(2026, 12, 8, tzinfo=timezone.utc))
    7.0
    >>> plan_age_days(Plan('p', 'soon')) is None
    True
    """
    made = _instant(plan.created)
    return None if made is None else ((now or _now()) - made).total_seconds() / 86400


def _as_written(created: str) -> datetime | None:
    """A plan's ``created`` as written (no zone when it names none), or ``None``."""
    try:
        return datetime.fromisoformat((created or "").strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def _instant(created: str) -> datetime | None:
    """A plan's ``created`` as a time (UTC when it names no zone), or ``None``."""
    made = _as_written(created)
    return made.replace(tzinfo=timezone.utc) if made and not made.tzinfo else made


def not_current(
    plan: Plan,
    *,
    store: Mapping[str, str],
    now: datetime | None = None,
    stale_days: float = DFLT_STALE_PLAN_DAYS,
) -> str:
    """Why *plan* is no longer the plan to approve or run ('' when it is).

    ``superseded``: it was split into halves saved on their own, or it is a half of a plan
    that was changed or made again since, or another batch of its family (one cut from the
    other, :mod:`openloops.leave_out`) was approved after it was made. ``stale``: it is over ``stale_days`` old (its
    issues may have changed since), its date cannot be read or is in the future (an
    approval binds to what the issues said when the plan was made, #403), or only one of
    its halves is saved (both it and that half would run the same steps, and the other
    half's would be in neither list, #444), or one of them, or the plan it was split from,
    cannot be read. A checks-only plan needs no approval and is
    always current.
    """
    if _checks_only(plan):
        return ""
    remake = f"make it again: ol runbook-issue {' '.join(_issues_of(plan))}"
    if damaged := _damaged_kin(plan, store):
        return (
            f"stale: {', '.join(damaged)} cannot be read, and may have run or replaced its "
            f"steps; look at it, do not approve this one, and {remake}"
        )
    halves, missing = _halves(plan, store)
    if missing:
        return (
            f"stale: it was split, and its half {', '.join(missing)} is not saved "
            f"({', '.join(halves)} is); save that one too, or {remake}"
        )
    if halves:
        return f"superseded: split into {', '.join(halves)}; approve those"
    try:
        other = approved_since(plan, store=store)
    except ValueError as error:
        return f"stale: {error}, and a part of this plan may have run; {remake}"
    if other:
        return (
            f"superseded: {other}, with some of the same tasks, was approved after this "
            f"plan was made; for what is left, {remake}"
        )
    if parent := _made_again(plan, store):
        return (
            f"superseded: {parent} was made again since this half was split from it; "
            f"approve {parent}, or split it again"
        )
    age = plan_age_days(plan, now=now)
    if age is None:
        return f"stale: its date ({plan.created!r}) cannot be read; {remake}"
    zoneless = _as_written(plan.created).tzinfo is None
    skew = DFLT_CLOCK_SKEW_MINUTES + (DFLT_ZONELESS_SKEW_MINUTES if zoneless else 0)
    if age * 24 * 60 < -skew:
        return f"stale: it is dated in the future ({plan.created}); {remake}"
    if age > stale_days:
        return (
            f"stale: made {int(age)} days ago, and its issues may have changed since; "
            f"{remake}"
        )
    return ""


def save_plan(plan: Plan, *, store: MutableMapping[str, str]) -> str:
    """Write *plan* under ``plans/<id>.json``; returns its hash. A half saved again by a
    writer that dropped its ``split_from`` keeps the one it had, whatever its new date."""
    if not re.fullmatch(r"[\w.-]+", plan.id or ""):
        raise ValueError(f"plan id {plan.id!r}: use letters, digits, '.', '_' or '-'")
    plan = with_origin(plan, store=store)
    store[f"plans/{plan.id}.json"] = json.dumps(
        plan.to_dict(), indent=1, ensure_ascii=False
    )
    return plan_hash(plan)


def _undated(plan: Plan) -> dict[str, Any]:
    """All of *plan* but its date, its page (where it is shown says nothing of when its
    issues were read) and what it noted of its issues, which older plans lack. A half split from a plan made again differs by its ``split_from``:
    that plan was held to this rule itself when it was saved."""
    return {**plan.to_dict(), "created": "", "page": "", "taken": {}}


def only_redated(
    plan: Plan, *, store: Mapping[str, str], now: datetime | None = None
) -> str:
    """Why *plan* must not replace the saved one of its id: that one is stale, and only the
    date is new. ``""`` when it may."""
    before = _saved(plan.id, store)
    if before is None or _checks_only(plan) or _undated(before) != _undated(plan):
        return ""
    old, new = plan_age_days(before, now=now), plan_age_days(plan, now=now)
    if old is None or old <= DFLT_STALE_PLAN_DAYS or (new is not None and new >= old):
        return ""
    return (
        f"the saved plan {plan.id} is stale (made {int(old)} days ago), and only its date "
        f"is new; make it again: ol runbook-issue {' '.join(_issues_of(plan))} (or, if "
        "you read its issues again, save it under a new id)"
    )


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
    if why := not_current(plan, store=store, now=now):
        raise ValueError(f"this plan cannot be approved: {why}")
    digest = plan_hash(plan)
    live = approval_of(plan, store=store, now=now)
    if live and sorted(live.get("discussed", ())) == discussed:
        return live  # approving again does not stretch the window
    record = {
        "plan": plan.id,
        "created": plan.created,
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
    """The live approval of *plan*'s current hash, or ``None``.

    ``None`` too for an approval of another plan with the same steps, or of this one
    before it was made again (another ``created``; an approval kept before it was recorded
    counts), one dated in the future or without a time zone, and one older than ``hours``.
    """
    try:
        record = json.loads(store[f"approvals/{plan_hash(plan)}.json"])
        at = datetime.fromisoformat(record["at"])
    except (KeyError, ValueError, TypeError):
        return None
    if (record.get("plan"), record.get("created", plan.created)) != (
        plan.id,
        plan.created,
    ) or at.tzinfo is None:
        return None
    age = (now or _now()) - at
    if age < -timedelta(minutes=5) or age > timedelta(hours=hours):
        return None
    return record


def _is_a_report(row: Any) -> bool:
    """Whether *row* has the shape of a run report, in the fields read here."""

    def is_text(record: Mapping[str, Any], *names: str) -> bool:
        return all(isinstance(record.get(name) or "", str) for name in names)

    if not isinstance(row, Mapping) or not isinstance(row.get("hash"), str):
        return False
    steps, issues = row.get("steps"), row.get("issues")
    if not (isinstance(steps, list) and isinstance(issues, list)):
        return False
    return (
        is_text(row, "started", "mode")
        and all(isinstance(r, Mapping) for r in (*steps, *issues))
        and all(is_text(r, "step", "issue", "result") for r in steps)
        and all(is_text(r, "ref", "action") for r in issues)
    )


def _read_report(name: str, store: Mapping[str, str]) -> dict[str, Any] | None:
    """The stored run report *name*; ``None`` when it is gone since. ``ValueError`` when it
    cannot be read."""
    try:
        row = json.loads(store[name])
        if not _is_a_report(row):
            raise ValueError("it is not a report")
    except KeyError:
        return None
    except (ValueError, OSError, RecursionError) as exc:
        raise ValueError(
            f"{name} in the runbooks folder cannot be read ({exc}), and it may say "
            "what already ran: look at it, then move it away"
        ) from exc
    return row


def history(store: Mapping[str, str]) -> tuple[list[dict[str, Any]], str]:
    """Every run report in *store*, and what to say when some cannot be read (``""`` when all
    can): then whether a step ran before is not known."""
    reports: list[dict[str, Any]] = []
    unread: list[str] = []
    for name in sorted(k for k in store if k.startswith("reports/")):
        try:
            row = _read_report(name, store)
            if row and any(
                r.get("result") == "ok" and not isinstance(r.get("command"), str)
                for r in row["steps"]
            ):
                raise ValueError("a step in it has no command")
        except ValueError:
            unread.append(name)
        else:
            reports += [row] if row else []
    if not unread:
        return reports, ""
    named = ", ".join(unread[:3]) + (", ..." if len(unread) > 3 else "")
    return reports, (
        f"{len(unread)} saved run report(s) cannot be read ({named}): whether a step ran "
        "before is not known for sure"
    )


def ran_before(plan: Plan, reports: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """``{step id: day}``: the steps of *plan* whose command already succeeded for the same
    issue in another run, and the last day it did. To be shown: it skips nothing. Not the
    steps this very plan did, which its next run skips."""

    def key(issue: str, command: str) -> tuple[str, str]:
        try:
            return normal_ref(issue).lower(), command.strip()
        except ValueError:
            return issue, command.strip()

    digest = plan_hash(plan)
    days: dict[tuple[str, str], str] = {}
    own: set[str] = set()
    for report in reports:
        mine = (report.get("plan"), report["hash"]) == (plan.id, digest)
        for row in report["steps"]:
            if mine and row.get("result") in ("ok", "done-earlier"):
                own.add(row.get("step") or "")
            if row.get("result") == "ok" and row.get("issue"):
                k = key(row["issue"], row["command"])
                days[k] = max(days.get(k, ""), _day(report.get("started")))
    marks = {s.id: days.get(key(s.issue, s.command)) for s in plan.steps if s.issue}
    return {i: day for i, day in marks.items() if day is not None and i not in own}


def _day(started: str | None) -> str:
    """The day of *started* here, not in UTC; ``""`` when it says none."""
    try:
        return datetime.fromisoformat(started or "").astimezone().date().isoformat()
    except (ValueError, OverflowError, OSError):
        return ""


def ran_before_text(day: str) -> str:
    """The mark of a step that ran before.

    >>> ran_before_text("2026-12-01"), ran_before_text("")
    ('ran before, on 2026-12-01', 'ran before, on a day its report does not say')
    """
    return f"ran before, on {day or 'a day its report does not say'}"


def _reports(
    store: MutableMapping[str, str], plan: Plan, *, digest: str
) -> list[dict[str, Any]]:
    """This plan's stored run reports at hash *digest*, oldest first. ``ValueError`` for
    one that cannot be read: it may say what already ran, and no step runs twice."""
    key = re.compile(rf"^reports/{re.escape(plan.id)}-\d{{8}}T\d{{6}}")
    rows = []
    for name in sorted(k for k in store if key.match(k)):
        row = _read_report(name, store)
        if row and row["hash"] == digest:
            rows.append(row)
    return rows


def _succeeded(reports: Iterable[Mapping[str, Any]]) -> set[str]:
    return {
        r["step"]
        for report in reports
        for r in report.get("steps", ())
        if r.get("result") in ("ok", "done-earlier")
    }


def done_steps(plan: Plan, *, store: MutableMapping[str, str]) -> set[str]:
    """The ids of the steps that succeeded in a run of this very plan, at this hash: its next
    run skips them. ``ValueError`` when a report of it cannot be read."""
    return _succeeded(_reports(store, plan, digest=plan_hash(plan)))


#: What a report ends as when GitHub did not take it, or not all of it (the comment can be
#: posted and the close fail): the next run makes it again.
_NOT_TAKEN = frozenset({"error", "refused"})


def _last_said(reports: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per issue, the last row its report left in *reports* (oldest first), with the
    ``outcome`` told and the ids of the steps that ``ran`` for it."""
    last: dict[str, dict[str, Any]] = {}
    for rep in reports:
        for row in rep.get("issues", ()):
            # a report stored before these two were kept on the row
            steps = [
                r for r in rep.get("steps", ()) if r.get("issue") == row.get("ref")
            ]
            ran = [r.get("step") for r in steps if r.get("result") in ("ok", "failed")]
            whole = not {"failed", "skipped", "needs-terminal"} & {
                r.get("result") for r in steps
            }
            outcome = ("done" if whole else "failed") if ran else "check-only"
            told = {"outcome": outcome, "ran": ran, **row}
            before = last.get(row.get("ref", ""), {})
            if (
                before.get("action") in _NOT_TAKEN
                and before["ran"]
                and told["outcome"] == "check-only"
                and told["action"] != "closed"
            ):
                continue  # a check that wrote nothing: what ran is still to be told
            last[row.get("ref", "")] = told
    return last


def _github_failed(reports: Iterable[Mapping[str, Any]]) -> bool:
    """Whether an issue's last report did not get through: a run would make it again."""
    return any(row.get("action") == "error" for row in _last_said(reports).values())


# --------------------------------------------------------------------------------
# Running one step.


def _checks_only(plan: Plan) -> bool:
    """A plan whose every command is ``true``: it exists to run its checks (no approval)."""
    return bool(plan.steps) and all(s.command.strip() == "true" for s in plan.steps)


def plans(
    *,
    store: MutableMapping[str, str],
    now: datetime | None = None,
    include_ran: bool = False,
    stale_days: float = DFLT_STALE_PLAN_DAYS,
    unreadable: list[dict[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """The stored plans, newest first, each ``{plan, title, hash12, state, counts, page,
    created, issues, approve, why}`` (``issues``: every issue it covers; ``approve``:
    :func:`approve_line`, empty when it cannot be approved; ``why``: what
    :func:`not_current` says).

    ``state`` is ``waiting`` (no live approval for its current hash: it needs the owner),
    ``approved`` (approved, no run since, or GitHub did not take a report of the last one:
    run it again, no step runs twice), ``ran`` (a report exists since the approval),
    ``superseded`` (split into halves saved on their own, a half of a plan made again, or
    approved with more or fewer of its tasks)
    or ``stale`` (over ``stale_days`` old, its date unreadable, or only one of its halves
    saved: make it again), the last two whether or not it was approved, since
    :func:`run_plan` refuses both. ``ran`` and ``superseded``
    plans are left out unless ``include_ran``; a stale one stays listed, since its issues
    still wait (#403). A plan that cannot be read, or whose approval or report cannot,
    hides no other: it is added to ``unreadable`` as ``{plan, why}``.
    """
    rows = []
    for key in sorted(
        k for k in store if k.startswith("plans/") and k.endswith(".json")
    ):
        try:
            text = store.get(key)
            if text is None:  # gone since
                continue
            row = _plan_row(text, store=store, now=now, stale_days=stale_days)
        except Exception as exc:  # one damaged file never hides the other plans
            if unreadable is not None:
                name = key.removeprefix("plans/").removesuffix(".json")
                unreadable.append({"plan": name, "why": _why_unreadable(exc)})
            continue
        if include_ran or row["state"] not in ("ran", "superseded"):
            rows.append(row)
    return sorted(rows, key=lambda r: str(r["created"] or ""), reverse=True)


def _why_unreadable(exc: Exception) -> str:
    return " ".join(f"{type(exc).__name__}: {exc}".split())[:200]


def _plan_row(
    text: str,
    *,
    store: MutableMapping[str, str],
    now: datetime | None,
    stale_days: float,
) -> dict[str, Any]:
    """The row of :func:`plans` for one stored plan. Raises when the plan, its approval or
    one of its reports is damaged: a report that cannot be read must not look like a plan
    that never ran."""
    from openloops.runbook import counts, held_steps

    plan = Plan.from_mapping(json.loads(text))
    approval = approval_of(plan, store=store, now=now)
    state = "waiting"
    if _checks_only(plan):
        # Nothing to approve: a checks-mode run that covered every step is the run.
        reports = _reports(store, plan, digest=plan_hash(plan))
        covered = [
            {r.get("step") for r in rep.get("steps", ())}
            for rep in reports
            if rep.get("mode") == "checks"
            and not rep.get("only")
            and not rep.get("refused")
        ]
        if any(
            {s.id for s in plan.steps} <= done for done in covered
        ) and not _github_failed(reports):
            state = "ran"
    elif approval:
        reports = _reports(store, plan, digest=plan_hash(plan))
        full_runs = [
            r
            for r in reports
            if r.get("mode") in ("unattended", "terminal")
            and not r.get("only")
            and not r.get("refused")
            and not r.get("unfinished")
            and r.get("started", "") >= approval["at"]
        ]
        ran = full_runs and not _github_failed(reports)
        state = "ran" if ran else "approved"
    why = ""
    if state in ("waiting", "approved") and (
        why := not_current(plan, store=store, now=now, stale_days=stale_days)
    ):
        state = why.split(":", 1)[0]
    held = held_steps(plan)
    return {
        "plan": plan.id,
        "title": plan.title,
        "hash12": plan_hash(plan)[:12],
        "state": state,
        "counts": counts(plan),
        "page": plan.page,
        "created": plan.created,
        "issues": _issues_of(plan),
        "held": held,
        "approve": ""
        if why
        else approve_line(
            plan.id, plan_hash(plan)[:12], discussed=[h["id"] for h in held]
        ),
        "why": why,
    }


def _issues_of(plan: Plan) -> list[str]:
    """Every issue the plan covers: its steps, and what it put aside or left to discuss."""
    refs = [s.issue for s in plan.steps]
    refs += [
        str(d.get("issue")) for d in (*plan.skipped, *plan.discuss) if d.get("issue")
    ]
    return sorted(set(r for r in refs if r))


def approve_line(plan_id: str, hash12: str, *, discussed: Iterable[str] = ()) -> str:
    """The one command that approves a plan's current text and runs it at the terminal.

    ``discussed`` names the steps held for the owner's yes by name that the command says
    yes to (``--discussed``): a plan with such a step is never offered without them.

    >>> approve_line("p1", "abc123def456")
    'cd ~ && ol runbook-run p1 --tty --approve abc123def456'
    >>> approve_line("p1", "abc123def456", discussed=["s2", "s3"])
    'cd ~ && ol runbook-run p1 --tty --approve abc123def456 --discussed s2,s3'
    """
    line = f"cd ~ && ol runbook-run {plan_id} --tty --approve {hash12}"
    named = ",".join(discussed)
    return f"{line} --discussed {named}" if named else line


def shell_runner(
    command: str,
    *,
    cwd: str | None,
    timeout: float | None,
    tty: bool,
    log_path: Path | None,
) -> tuple[int | None, str]:
    """Run *command* with ``bash``; return ``(exit status, output)``.

    Output goes to *log_path* (created 0600). With ``tty`` the step runs on the owner's
    own terminal, as if he had typed it: his keys reach it (a paste, a one-time code, a
    ``y``), and his Ctrl-C reaches it and this process (which then stops the run). Its
    output is shown there and not kept. Without ``tty`` input is closed, so a step that
    waits for input fails instead of hanging, and its output is captured. ``None`` is a
    step that could not run, ran out of time, or was stopped with Ctrl-C
    (``timeout=None`` waits for as long as it takes).
    """
    if not os.path.exists("/bin/bash"):
        return None, "run plans run their commands with /bin/bash (macOS or Linux)"
    workdir = os.path.expanduser(cwd) if cwd else None
    if workdir and not os.path.isdir(workdir):
        return None, f"working directory does not exist: {cwd}"
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        os.close(os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600))
    if tty:
        return _terminal_run(command, cwd=workdir, timeout=timeout, log_path=log_path)
    return _piped_run(command, cwd=workdir, timeout=timeout, log_path=log_path)


def _sane_terminal() -> list | None:
    """Put the owner's terminal in line mode and return the settings to restore after.

    A step stopped mid-prompt (``read -s``, a password prompt, a tool that sets the
    terminal raw) can leave echo off or the terminal raw; then Enter sends a bare
    carriage return, a ``read`` never returns and Ctrl-C is not a signal. So every step
    starts from line mode (canonical, echo, signals, CR to NL), whatever came before.
    """
    if termios is None:
        return None
    try:
        if not os.isatty(_TERMINAL_FD):
            return None
        attrs = termios.tcgetattr(_TERMINAL_FD)
    except (OSError, ValueError, termios.error):
        return None
    sane = [list(a) if isinstance(a, list) else a for a in attrs]
    sane[0] |= termios.ICRNL
    sane[0] &= ~termios.INLCR & ~termios.IGNCR
    sane[1] |= termios.OPOST | termios.ONLCR
    sane[3] |= termios.ICANON | termios.ECHO | termios.ISIG | termios.IEXTEN
    _set_terminal(sane)
    return sane


def flush_stdin() -> None:
    """Drop what was typed but not yet read: it answers no question asked after it, and a
    half-typed ``yes`` does not reach a step."""
    with contextlib.suppress(Exception):
        if termios is not None and sys.stdin.isatty():
            termios.tcflush(sys.stdin, termios.TCIFLUSH)


def _set_terminal(attrs: list | None) -> None:
    if termios is None or attrs is None:
        return
    try:
        termios.tcsetattr(_TERMINAL_FD, termios.TCSADRAIN, attrs)
    except (OSError, ValueError, termios.error):
        pass


#: A Ctrl-C at the terminal: bash's status after SIGINT, or the signal itself.
_SIGINT_STATUSES = (128 + signal.SIGINT, -signal.SIGINT)


def plan_check(command: str) -> PredicateOutcome:
    """Run a step's check as its command runs: in :func:`step_env`, not the caller's venv."""
    return shell_predicate(command, timeout=DFLT_CHECK_TIMEOUT, env=step_env())


def step_env(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """The environment a step starts with: the caller's, without its active virtualenv.

    A bare ``python`` in an approved command means the system interpreter, not whichever
    venv the owner happened to launch ``ol`` from, so ``VIRTUAL_ENV`` goes and so does that
    venv's ``bin`` on ``PATH``. A plan names the tools it needs (a full path, ``uv run``).

    >>> env = step_env({"VIRTUAL_ENV": "/v", "HOME": "/h"})
    >>> "VIRTUAL_ENV" in env, env["HOME"]
    (False, '/h')
    """
    env = dict(os.environ if environ is None else environ)
    venv = env.pop("VIRTUAL_ENV", None)
    env.pop("PYTHONHOME", None)
    if venv and "PATH" in env:
        drop = {os.path.normpath(os.path.join(venv, s)) for s in ("bin", "Scripts")}
        env["PATH"] = os.pathsep.join(
            part
            for part in env["PATH"].split(os.pathsep)
            if os.path.normpath(part) not in drop
        )
    return env


def _terminal_run(
    command: str, *, cwd: str | None, timeout: float | None, log_path: Path | None
) -> tuple[int | None, str]:
    """The step on the owner's own terminal: same input, same output, same Ctrl-C.

    No pty in between: what he types or pastes reaches the step, and Ctrl-C reaches the
    step and this process alike. The terminal is put in line mode before and restored
    after, even when the step is stopped (:func:`_sane_terminal`).
    """
    if log_path is not None:
        log_path.write_text(
            "ran at the owner's terminal: its output was shown there, not kept\n",
            encoding="utf-8",
        )
    sane = _sane_terminal()
    try:
        try:
            process = subprocess.Popen(
                ["/bin/bash", "-c", command], cwd=cwd, env=step_env()
            )  # noqa: S603
        except OSError as exc:
            return None, f"could not start: {exc}"
        try:
            status: int | None = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill(process, group=False)
            return None, f"\n{_TIMED_OUT} {timeout:g}s]\n"
        except KeyboardInterrupt:
            _kill(process, group=False)
            return None, f"\n{_INTERRUPTED}\n"
        if status in _SIGINT_STATUSES:
            return None, f"\n{_INTERRUPTED}\n"
        return status, ""
    finally:
        _set_terminal(sane)


def _piped_run(
    command: str, *, cwd: str | None, timeout: float | None, log_path: Path | None
) -> tuple[int | None, str]:
    """The step with no terminal: input closed, output captured, its own process group."""
    log = open(log_path, "a", encoding="utf-8") if log_path is not None else None
    chunks: list[str] = []
    try:
        process = subprocess.Popen(  # noqa: S603 - running the approved command IS the job
            ["/bin/bash", "-c", command],
            cwd=cwd,
            env=step_env(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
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

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    status: int | None
    try:
        status = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill(process, group=True)
        status = None
        chunks.append(f"\n{_TIMED_OUT} {timeout:g}s]\n")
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
    attended_timeout: float | None = DFLT_ATTENDED_TIMEOUT,
) -> dict[str, Any]:
    """Run one step's command; ``ok`` when it exits 0 and its output matches ``expect``.

    Returns ``{status, ok, why, tail}``; ``tail`` is the end of the output, for the local
    report only. A step that needs the owner's hands, run at his terminal, gets
    ``attended_timeout`` instead of its own limit (default: none).
    """
    attended = tty and step.interactive
    status, output = runner(
        step.command,
        cwd=step.cwd,
        timeout=attended_timeout if attended else float(step.timeout),
        tty=attended,
        log_path=log_path,
    )
    ok, why = status == 0, ""
    if status is None and _INTERRUPTED in (output or ""):
        why = "you stopped it (Ctrl-C)"
    elif status is None and _TIMED_OUT in (output or ""):
        limit = attended_timeout if attended else step.timeout
        why = "ran out of time" + (f" ({limit:g}s)" if limit else "") + ", stopped"
    elif status is None:
        why = "could not run: " + _last_line(output)
    elif status != 0:
        why = f"exited {status}" + (
            f" after: {last}" if (last := _last_line(output)) else ""
        )
    elif step.expect and not re.search(step.expect, output or "", re.MULTILINE):
        ok, why = False, f"output does not match {step.expect!r}"
    row = {
        "status": status,
        "ok": ok,
        "why": why,
        "tail": (output or "")[-DFLT_TAIL_CHARS:],
    }
    if status is None and _INTERRUPTED in (output or ""):
        row["interrupted"] = True
    return row


def check_command(step: Step) -> str | None:
    r"""The command that runs *step*'s check: in the step's own folder, as its command does.

    A check is written beside its command and may read a relative path (``./package.json``);
    run elsewhere it reads nothing, and a check comparing two empty outputs passes without
    the task being done (issue #113). The check is wrapped, not given a ``cwd``, so every
    ``run_check`` seam keeps its one-argument shape. A folder that does not exist makes the
    check fail, never pass. The check follows on its own line, with no group around it,
    so a trailing ``# comment`` or a heredoc reads as it would alone (issue #178) and
    nothing in the check can step outside a group to run where the ``cd`` failed.
    A wrapped check that runs git in a temporary, download or trash folder is refused
    where it is judged whole (``closer.report``): a repository there may have arrived
    as files, with a config that runs programs (#234).

    >>> check_command(Step('s1', 'o/r#1', 'x', cwd='/tmp', check='test -f a'))
    'cd -- /tmp || exit 1\ntest -f a'
    >>> check_command(Step('s1', 'o/r#1', 'x', check='test -f a'))
    'test -f a'
    >>> check_command(Step('s1', 'o/r#1', 'x', cwd='/tmp')) is None
    True
    """
    if not step.check:
        return None
    if not step.cwd:
        return step.check
    folder = shlex.quote(os.path.expanduser(step.cwd))
    return f"cd -- {folder} || exit 1\n{step.check}"


#: Why a command is held back though nothing says that its task is done.
LOOKS_DONE = (
    "it looks done: its check passes, but reads comments, so it cannot tell who "
    "answered. The command did not run: repair the Verify line to run it (and make a "
    "run plan again), or run it yourself"
)


def looks_done(
    check: str, *, ref: str, run_check: Callable[[str], PredicateOutcome]
) -> bool:
    """Whether *check* reads comments and passes now: no reason to close the task *ref*,
    but one not to run its command, which may post what it posted before."""
    vacuity = cannot_fail(check, ref=ref or None)
    return bool(vacuity and vacuity.of_comments and run_check(check).status == 0)


def run_task(
    step: Step,
    *,
    runner: Runner = shell_runner,
    run_check: Callable[[str], PredicateOutcome] = plan_check,
    tty: bool = False,
    log_path: Path | None = None,
    checks_only: bool = False,
    attended_timeout: float | None = DFLT_ATTENDED_TIMEOUT,
) -> dict[str, Any]:
    """One task step end to end, short of reporting: check first, then run.

    ``result`` is ``already-done`` (its check passes: the command did not run),
    ``not-run`` (``checks_only``, or :func:`looks_done`), ``needs-terminal`` (an interactive step without
    ``tty``), ``ok`` or ``failed``. ADR-015 §2's ``ol do`` is this plus
    :func:`openloops.closer.report`.
    """
    # A check that cannot fail (#400) would skip the command forever: judge it not passed.
    judged = step.check and not cannot_fail(step.check, ref=step.issue or None)
    if judged and run_check(check_command(step)).status == 0:
        return {
            "result": "already-done",
            "why": "its check already passes; the command did not run",
        }
    if checks_only:
        return {"result": "not-run", "why": "checks only"}
    if looks_done(check_command(step), ref=step.issue, run_check=run_check):
        return {"result": "not-run", "why": LOOKS_DONE}
    if step.interactive and not tty:
        return {
            "result": "needs-terminal",
            "why": "needs the owner at a terminal: run with --tty",
        }
    ran = run_step(
        step,
        runner=runner,
        tty=tty,
        log_path=log_path,
        attended_timeout=attended_timeout,
    )
    row = {"result": "ok" if ran["ok"] else "failed", "status": ran["status"]}
    row["tail"] = ran["tail"]
    if ran.get("interrupted"):
        row["interrupted"] = True
    if ran["why"]:
        row["why"] = ran["why"]
    return row


# --------------------------------------------------------------------------------
# Running a plan.


def run_plan(
    plan: Plan,
    *,
    store: MutableMapping[str, str],
    runner: Runner = shell_runner,
    run_check: Callable[[str], PredicateOutcome] = plan_check,
    close: Callable[..., dict[str, Any]] | None = None,
    log_dir: Path | None = None,
    tty: bool = False,
    only_checks: bool = False,
    only: Iterable[str] | None = None,
    dry_run: bool = False,
    now: datetime | None = None,
    say: Callable[[str], None] | None = None,
    ask: Callable[[str], str] | None = None,
    attended_timeout: float | None = DFLT_ATTENDED_TIMEOUT,
    issues_now: IssuesNow | None = None,
) -> dict[str, Any]:
    """Run *plan*'s approved steps, in order; return the run report (also stored).

    ``issues_now`` reads issues as they stand (:func:`openloops.issue_now.read_now`; the
    ``ol`` commands pass it, ``None`` compares nothing): all those with a step still to run
    in one call before the first step, and the issue of a step again just before it. When a
    command or a Verify line was changed since the plan was made, the whole plan stops:
    before the first step it is ``refused``, later the rest is ``held``, with the line for a
    fresh plan. When that cannot be told, ``ask`` is asked, and only a clear yes goes on:
    with nobody to ask, the plan stops too.

    ``say`` (the owner's terminal) is told what each step is before it runs and how it
    ended after; ``ask`` is asked, after a step fails, whether to go on
    (:func:`goes_on`): any other answer holds the rest (rerun the same line later: what
    succeeded does not run twice).

    ``only`` limits the run to some step ids (a pilot): the others are ``held``, and an
    issue with a held step is not reported (it closes when its last step has run).
    ``only_checks`` runs no command, needs no approval, and closes only on the issue's
    **own** Verify line (a check the planner wrote needs the owner's approval of the plan).
    An issue whose steps all succeeded in an earlier run is reported again only when
    GitHub did not take that report, with the same words under the same attempt id
    (``only`` does not hold it back: no step runs for it).
    ``dry_run`` runs nothing and writes nothing. ``close`` defaults to
    :func:`openloops.closer.report` with the owners and login resolved once per run;
    ``log_dir`` to ``~/.local/share/openloops/runbooks/logs``.
    """
    started = now or _now()
    digest = plan_hash(plan)
    mode = (
        "checks"
        if only_checks
        else "dry-run"
        if dry_run
        else "terminal"
        if tty
        else "unattended"
    )
    report: dict[str, Any] = {
        "plan": plan.id,
        "hash": digest,
        "started": started.isoformat(timespec="seconds"),
        "mode": mode,
        "steps": [],
        "issues": [],
        "refused": "",
    }
    if only_checks:
        writing = [s.id for s in plan.steps if s.check and write_effect(s.check)]
        if writing:
            report["refused"] = (
                f"checks must only read; these steps' checks write: {', '.join(writing)}"
            )
            return report
    else:
        if not dry_run and (why := not_current(plan, store=store, now=started)):
            report["refused"] = f"plan {plan.id} cannot run: {why}"
            return report
        approval = approval_of(plan, store=store, now=started)
        if approval is None:
            report["refused"] = (
                f"no live approval for plan {plan.id} at hash {digest[:12]}: "
                f"approve it first (`ol runbook-approve {plan.id}`)"
            )
            return report
        if problems := validate(plan, discussed=approval.get("discussed", ())):
            report["refused"] = "the plan no longer validates: " + "; ".join(problems)
            return report
        report["approval"] = approval

    selected = set(only) if only is not None else None
    if selected is not None:
        report["only"] = sorted(selected)
    logs = (log_dir or data_dir() / "runbooks" / "logs") / plan.id
    # An approval may be used again (a pilot, then the rest; the session's run, then
    # the owner's --tty run), but a step that already succeeded at this hash never
    # runs twice.
    earlier: set[str] = set()
    said: dict[str, dict[str, Any]] = {}
    if not (only_checks or dry_run):
        old_reports = _reports(store, plan, digest=digest)
        said = _last_said(old_reports)
        earlier = _succeeded(old_reports)
    outcome: dict[str, str] = {}
    stopped_at = ""
    total = len(plan.steps)
    allowed: set[tuple[str, str]] = set()  # what his yes to an unknown text was to
    if issues_now and not only_checks:
        to_do = [
            s
            for s in still_to_do(plan, store=store)
            if selected is None or s.id in selected
        ]
        found = _changed(
            plan, to_do, issues_now, ask=ask, allowed=allowed, tell_only=dry_run
        )
        if found.state == STOPPED:
            report["interrupted"] = True
        if found.state == UNKNOWN and dry_run:
            report["asks"] = found.why
        elif found.state:
            report["refused"] = f"plan {plan.id} does not run: {found.why}"
            return report
    if say and tty and not (only_checks or dry_run):
        say(
            f"plan {plan.id} ({digest[:12]}): {total} steps. A step that needs your "
            "hands has no time limit. Ctrl-C stops the run; the same line resumes it."
        )
    edited, told = (
        "",
        False,
    )  # why the plan stopped half way: an issue is another by now
    for position, step in enumerate(plan.steps, 1):
        row: dict[str, Any] = {
            "step": step.id,
            "issue": step.issue,
            "command": step.command,
        }
        if edited:
            row.update(result="held", why=edited)
        elif stopped_at:
            row.update(result="held", why=f"you stopped the run at {stopped_at}")
        elif step.id in earlier:
            row.update(result="done-earlier", why="succeeded in an earlier run")
        elif selected is not None and step.id not in selected:
            row.update(result="held")
        # Order guards commands; a check-only pass runs none, so a step whose work is
        # already done closes even when the step before it is held or not yet done.
        elif not only_checks and (
            blocked := [d for d in step.after if outcome.get(d) not in _SUCCEEDED]
        ):
            row.update(result="skipped", why=f"waits on {', '.join(blocked)}")
        elif dry_run and not only_checks:
            row.update(result="would-run")
        else:
            if say:
                say(_step_header(step, position=position, total=total, tty=tty))
            if issues_now and not only_checks:
                left = [s for s in to_do if outcome.get(s.id) not in _SUCCEEDED]
                found = _changed(
                    plan, left, issues_now, ask=ask, allowed=allowed, only=step
                )
                edited = found.why
                if found.state == STOPPED:
                    report["interrupted"] = True
                if found.state in (STOPPED, UNKNOWN):
                    report["unfinished"] = True  # the same line can take it up again
            try:
                row.update(
                    {"result": "held", "why": edited}
                    if edited
                    else run_task(
                        step,
                        runner=runner,
                        run_check=run_check,
                        tty=tty,
                        log_path=logs / f"{step.id}.log",
                        checks_only=only_checks,
                        attended_timeout=attended_timeout,
                    )
                )
            except KeyboardInterrupt:  # Ctrl-C during a check, or between two steps
                row.update(result="failed", why="you stopped it (Ctrl-C)")
                row["interrupted"] = True
            if row.pop("interrupted", False):
                stopped_at = step.id
                report["interrupted"] = True
        outcome[step.id] = row["result"]
        report["steps"].append(row)
        if say and (row["result"] != "held" or edited and not told):
            told = bool(edited)  # why the plan stopped is said once
            # a step at the keyboard may end mid-prompt (Ctrl-C, an empty read): the
            # result goes on a line of its own, never after the prompt
            ended_mid_line = (
                tty and step.interactive and row["result"] in ("ok", "failed")
            )
            say(("\n" if ended_mid_line else "") + _result_line(row))
        if ask and row["result"] == "failed" and not stopped_at:
            ahead = _can_still_run(
                plan.steps[position:], outcome, earlier=earlier, selected=selected
            )
            final = [s.id for s in ahead if no_way_back(s)]
            if ahead:
                try:
                    answer = _answer(ask, _question(step.id, ahead[0].id, final=final))
                except KeyboardInterrupt:
                    answer, report["interrupted"] = None, True
                if not goes_on(answer, typed_go=bool(final)):
                    stopped_at = step.id

    if not dry_run:
        report["issues"] = _report_issues(
            plan,
            outcome,
            digest=digest,
            close=close,
            run_check=run_check,
            only_checks=only_checks,
            said=said,
        )
    report["finished"] = _now().isoformat(timespec="seconds")
    report["counts"] = _counts(report)
    if not dry_run:
        stamp = started.strftime("%Y%m%dT%H%M%S%f")
        store[f"reports/{plan.id}-{stamp}.json"] = json.dumps(
            report, indent=1, ensure_ascii=False
        )
    return report


#: What :func:`_changed` says when Ctrl-C ended its question or its reading.
STOPPED = "stopped"


def read_issues(issues_now: IssuesNow, issues: list[str]) -> dict[str, Any]:
    """What *issues_now* gives for *issues*, ``None`` for one it could not read, or not make
    sense of, whatever the reason: then it is not known whether the issue was changed."""

    def sound(row: Any) -> bool:
        try:
            return bool(digest_of(row))
        except Exception:
            return False

    try:
        read = issues_now(issues) if issues else {}
        rows = {ref: read.get(ref) for ref in issues}
    except Exception:
        return dict.fromkeys(issues)
    return {ref: row if sound(row) else None for ref, row in rows.items()}


def still_to_do(plan: Plan, *, store: MutableMapping[str, str]) -> list[Step]:
    """The steps of *plan* that did not succeed in an earlier run of it."""
    done = done_steps(plan, store=store)
    return [s for s in plan.steps if s.id not in done]


def fresh_line(steps: Iterable[Step]) -> str:
    """The line that plans *steps* again from their issues as they stand."""
    steps = list(steps)
    refs = list(dict.fromkeys(s.issue for s in steps if s.issue))
    more = sum(not s.issue for s in steps)
    return runbook_line(" ".join(refs)) + (
        f" (and its {more} command(s) that belong to no issue, with --also)"
        if more
        else ""
    )


def _changed(
    plan: Plan,
    to_do: list[Step],
    issues_now: IssuesNow,
    *,
    ask: Callable[[str], str] | None,
    allowed: set[tuple[str, str]],
    only: Step | None = None,
    tell_only: bool = False,
) -> Found:
    """Whether *plan* must not go on: an issue of the steps *to_do* (of the step *only*) is
    no longer what the plan was made from (:data:`CHANGED`), or that is not known and *ask*
    gave no clear yes to it (:data:`UNKNOWN`), or a Ctrl-C came (:data:`STOPPED`). The yes is
    kept in *allowed*, for that text of that issue; a dry run (``tell_only``) asks nothing."""
    refs = list(dict.fromkeys(s.issue for s in ([only] if only else to_do) if s.issue))
    fresh = f"make a fresh plan: {fresh_line(to_do)}"
    try:
        while True:
            read = read_issues(issues_now, refs)
            found = {ref: compared(plan, ref, read[ref]) for ref in refs}
            if changed := [f.why for f in found.values() if f.state == CHANGED]:
                return Found(CHANGED, f"{'; '.join(changed)}. To go on, {fresh}")
            open_ = {
                (ref, digest_of(now, whole=True) if (now := read[ref]) else ""): f.why
                for ref, f in found.items()
                if f.state == UNKNOWN
            }
            whys = [why for key, why in open_.items() if key not in allowed]
            if not whys:
                return Found("", "")
            later = any(not digest for _, digest in open_)
            ways = (
                f"{'run it again when they can be read, or ' if later else ''}{fresh}"
            )
            told = Found(UNKNOWN, f"{'; '.join(whys)}. To go on, {ways}")
            if tell_only or ask is None:
                return told
            said = _answer(
                ask,
                "".join(f"   {why}.\n" for why in whys)
                + f"   To be safe, {ways}\n   Type yes to run this plan as it stands · "
                "anything else, Enter too, stops it > ",
            )
            if (said or "").strip().lower() not in ("y", "yes"):
                return told
            allowed |= set(
                open_
            )  # and read again: the question may have waited for long
    except KeyboardInterrupt:
        return Found(STOPPED, "you stopped it (Ctrl-C)")


#: The results of a step that the steps after it may build on.
_SUCCEEDED = frozenset({"ok", "already-done", "done-earlier"})


def _can_still_run(
    steps: Iterable[Step],
    outcome: Mapping[str, str],
    *,
    earlier: set[str],
    selected: set[str] | None,
) -> list[Step]:
    """Those of *steps* (what is left of the plan) that this run can still start: not done
    in an earlier run, not held back, and waiting on no step that did not succeed."""
    stuck = {sid for sid, result in outcome.items() if result not in _SUCCEEDED}
    found = []
    for step in steps:
        if step.id in earlier:
            continue
        if stuck & set(step.after) or (
            selected is not None and step.id not in selected
        ):
            stuck.add(step.id)
        else:
            found.append(step)
    return found


def no_way_back(step: Step) -> bool:
    """Whether *step* cannot be undone, or needs the owner's yes by name: the one answer
    for the question after a failed step, and for what a batch may not hold.

    >>> [no_way_back(Step("s", "o/r#1", c)) for c in ("npm publish", "touch x")]
    [True, False]
    """
    level = combine(step.level, (step.review or {}).get("level", "run"))
    read = read_step({"command": step.command, "level": level, "review": step.review})
    return read["undo"] == "none" or read["level"] in ("discuss", "refuse")


def _answer(ask: Callable[[str], str], question: str) -> str | None:
    """What *ask* gives, or ``None`` when it could not ask: that stops the run, and the
    report of what ran is kept. A Ctrl-C is the caller's to note."""
    try:
        return ask(question)
    except Exception:
        return None


def goes_on(answer: str | None, *, typed_go: bool = False) -> bool:
    """Whether *answer*, given after a step failed, lets the run go on: an Enter alone or
    a clear yes, and only the word ``go`` where ``typed_go`` (a step still to come cannot be
    undone). Anything else, no answer included, stops the run.

    >>> [goes_on(a) for a in ("", "yes", "go", "no", "n", "q", "what?", None)]
    [True, True, True, False, False, False, False, False]
    >>> [goes_on(a, typed_go=True) for a in ("go", "", "yes")]
    [True, False, False]
    """
    if answer is None:
        return False
    said = answer.strip().lower()
    return said == "go" if typed_go else said in ("", "y", "yes", "go")


def _question(failed: str, following: str, *, final: Iterable[str]) -> str:
    """What is asked after step *failed*: what each answer does (:func:`goes_on`).

    >>> print(_question("s1", "s2", final=["s4"]))
       s1 failed, and s4 cannot be undone or needed your yes by name.
       Type go: go on to s2 · anything else, Enter too: stop here (rerun the same line later; what succeeded will not run again) >
    """
    if final := list(final):
        ids = ", ".join(final[:5]) + (", ..." if len(final) > 5 else "")
        asked = (
            f"   {failed} failed, and {ids} cannot be undone or needed your yes by name."
            f"\n   Type go: go on to {following} · anything else, Enter too: stop here "
        )
    else:
        asked = (
            f"   {failed} failed. Enter: go on to {following} (or type yes) · "
            "anything else: stop here "
        )
    return asked + "(rerun the same line later; what succeeded will not run again) > "


def _last_line(output: str | None) -> str:
    """The last non-empty line a step printed (its reason, usually), shortened."""
    lines = [ln.strip() for ln in (output or "").splitlines() if ln.strip()]
    return lines[-1][:160] if lines else ""


def _issue_url(issue: str) -> str:
    owner_repo, _, number = issue.rpartition("#")
    return f"https://github.com/{owner_repo}/issues/{number}" if number else issue


def _step_header(step: Step, *, position: int, total: int, tty: bool) -> str:
    """What the owner reads before a step: which one, for what, what to have ready.

    >>> s = Step('t9', 'o/r#4', 'read -rs T', interactive=True, note='Paste a token.')
    >>> print(_step_header(s, position=2, total=5, tty=True))  # doctest: +NORMALIZE_WHITESPACE
    <BLANKLINE>
    ━━ t9 (2 of 5) · o/r#4 · needs you at this keyboard
       https://github.com/o/r/issues/4
       Paste a token.
       No time limit. Ctrl-C stops the run; the same line resumes it.
    """
    hands = tty and step.interactive
    lines = [
        "",
        f"━━ {step.id} ({position} of {total}) · {step.issue or 'no issue'}"
        + (" · needs you at this keyboard" if hands else ""),
    ]
    if hands:
        if step.issue:
            lines.append(f"   {_issue_url(step.issue)}")
        if step.note:
            lines += [f"   {part}" for part in step.note.splitlines()]
        lines.append(
            "   No time limit. Ctrl-C stops the run; the same line resumes it."
        )
    return "\n".join(lines)


_RESULT_WORDS = {
    "ok": "done",
    "already-done": "already done",
    "done-earlier": "not run again",
    "failed": "FAILED",
    "skipped": "skipped",
    "needs-terminal": "not run",
    "not-run": "not run",
    "would-run": "would run",
}


def _result_line(row: Mapping[str, Any]) -> str:
    """How a step ended, in one line the owner sees before anything else starts.

    >>> _result_line({'step': 't9', 'result': 'failed', 'why': 'exited 1'})
    '   → t9 FAILED: exited 1'
    >>> _result_line({'step': 't3', 'result': 'already-done', 'why': 'its check passes'})
    '   → t3 already done: its check passes'
    """
    words = _RESULT_WORDS.get(row["result"], row["result"])
    why = f": {row['why']}" if row.get("why") else ""
    return f"   → {row['step']} {words}{why}"


def _attempt_id(digest: str, issue: str, kind: str, action: str) -> str:
    """The id of one report's comment: the same report made again posts no second one, and
    a report that says something else (the check no longer passes) is not taken for it.

    >>> _attempt_id("0123456789abcdef", "o/r#7", "done", "closed")
    '0123456789ab-7-done'
    >>> _attempt_id("0123456789abcdef", "o/r#7", "done", "attempted")
    '0123456789ab-7-done-attempted'
    """
    usual = "attempted" if kind == "failed" else "closed"
    said = kind if action == usual else f"{kind}-{action}"
    return f"{digest[:12]}-{issue.rsplit('#', 1)[-1]}-{said}"


def _report_issues(
    plan: Plan,
    outcome: Mapping[str, str],
    *,
    digest: str,
    close: Callable[..., dict[str, Any]] | None,
    run_check: Callable[[str], PredicateOutcome],
    only_checks: bool,
    said: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """One report per issue, through the one writer, once all its steps had their turn.

    ``said`` is what earlier runs reported (:func:`_last_said`): an issue with nothing
    new to say is reported again when GitHub did not take the last report.
    """
    rows: list[dict[str, Any]] = []
    for issue, steps in steps_by_issue(plan.steps).items():
        results = [outcome.get(s.id) for s in steps]
        final = steps[-1]
        if "held" in results or not final.close:
            continue  # a pilot ran part of it, or the plan says this issue stays open
        ran = [s for s in steps if outcome.get(s.id) in ("ok", "failed")]
        unfinished = ("failed", "skipped", "needs-terminal", "not-run")
        failed = any(r in unfinished for r in results)
        last = said.get(issue, {})
        nothing_new = {"done-earlier", "already-done"}
        if not only_checks:
            nothing_new.add("not-run")  # looks_done
        untold = last.get("action") in _NOT_TAKEN and set(results) <= nothing_new
        if ran:
            kind = "failed" if failed else "done"
        elif untold and last["ran"]:
            # as it was, a failure too: the check decides the close
            kind = last["outcome"]
            ran = [s for s in steps if s.id in last["ran"]]
        elif untold or "already-done" in results:
            kind = "check-only"
        else:
            continue  # nothing ran and nothing is done: nothing to say
        if close is None:
            owners, login, shared = _closer.who()
            close = functools.partial(
                _closer.report, owners=owners, login=login, shared_repos=shared
            )
        # Checks-only needs no approval, so it may close only on the issue's own check.
        check = None if only_checks else check_command(final)
        row = close(
            issue,
            attempt=functools.partial(_attempt_id, digest, issue, kind),
            ran=" && ".join(s.command for s in ran),
            ran_label=f"step {', '.join(s.id for s in ran)} of run plan "
            f"{plan.id} ({digest[:8]})"
            if ran
            else "",
            outcome=kind,
            check=check,
            check_source=f"run plan {digest[:8]}" if check else "",
            run_check=run_check,
        )
        rows.append({**row, "outcome": kind, "ran": [s.id for s in ran]})
    return rows


def _counts(report: dict[str, Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in report["steps"]:
        counts[row["result"]] = counts.get(row["result"], 0) + 1
    for row in report["issues"]:
        key = f"issue-{row['action']}"
        counts[key] = counts.get(key, 0) + 1
    return counts
