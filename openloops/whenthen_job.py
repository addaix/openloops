"""Handing the periodic jobs to whenthen: register a job, take over from the launchd agent.

whenthen is the fleet's scheduler (one clock, run records, ``whenthen status``). Each job
this package used to install as a launchd agent (the digest sync, the reminder tick, the
pile nudge, the board receiver, the board refresh) can instead be a whenthen job; this
module is the one place that knows how. It is used when ``python -m whenthen --help``
works under the interpreter openloops runs in, or else when a ``whenthen`` command is on
``PATH`` (a ``uv tool`` install, whose interpreter is not openloops'; #343), and never
required: without it the installers behave as before.

A job's name is its launchd label with the dots turned into dashes
(``openloops.remind-tick`` -> ``openloops-remind-tick``), so the label still names it.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from functools import lru_cache
from pathlib import Path

INTENTS_DIR = Path(__file__).parent / "data" / "intents"

__all__ = [
    "INTENTS_DIR",
    "job_name",
    "every_flag",
    "whenthen",
    "runner",
    "available",
    "register",
    "status",
    "remove",
]


def job_name(label: str) -> str:
    """The whenthen job for a launchd label.

    >>> job_name("openloops.remind-tick")
    'openloops-remind-tick'
    """
    return label.replace(".", "-")


def every_flag(seconds: int) -> str:
    """An interval as whenthen's ``--every`` value.

    >>> every_flag(900), every_flag(21600), every_flag(60)
    ('15m', '6h', '1m')
    """
    if seconds % 3600 == 0:
        return f"{seconds // 3600}h"
    if seconds % 60 == 0:
        return f"{seconds // 60}m"
    return f"{seconds}s"


def whenthen(*args: str) -> tuple[int, object]:
    """``whenthen <args>`` as :func:`runner` finds it: ``(exit code, parsed JSON or text)``.

    Exit 127 with a sentence when no whenthen can be run here.
    """
    command = runner()
    if command is None:
        return 127, "whenthen not found: not under this Python, not on PATH"
    done = subprocess.run([*command, *args], capture_output=True, text=True)
    out = (done.stdout or "").strip() or (done.stderr or "").strip()
    try:
        return done.returncode, json.loads(out)
    except ValueError:
        return done.returncode, out


def _answers(command: Sequence[str]) -> bool:
    """Whether ``command --help`` exits 0 within a minute."""
    try:
        done = subprocess.run([*command, "--help"], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


@lru_cache(maxsize=1)
def runner() -> tuple[str, ...] | None:
    """How whenthen is run here: ``python -m whenthen`` under this interpreter, else the
    ``whenthen`` command on ``PATH``, else ``None``. Asked once per process, a miss
    included (``runner.cache_clear()`` asks again).

    The second form is for reading and removing only: when the two were installed apart
    (``uv tool install`` gives whenthen its own interpreter), a job whenthen schedules
    must not read as absent because openloops' Python cannot import it (#343). A job is
    registered only by the first form (:func:`available`), because whenthen runs a job's
    ``{python}`` with its own interpreter, which cannot import openloops.
    """
    here = (sys.executable, "-m", "whenthen")
    if _answers(here):
        return here
    on_path = shutil.which("whenthen")
    if on_path and _answers([on_path]):
        return (on_path,)
    return None


class WhenthenError(RuntimeError, ValueError):
    """whenthen cannot do what was asked; a ``ValueError`` too, so ``ol`` prints it as one
    line instead of a traceback (#351)."""


def _unavailable_message() -> str:
    """Why whenthen cannot register a job here, and the advice that can be followed on
    this platform (launchd exists only on macOS)."""
    advice = f"make `{sys.executable} -m whenthen` work (whenthen in this Python)"
    if sys.platform == "darwin":
        advice += ", or keep launchd (--use-whenthen false)"
    found = runner()
    where = f"only on PATH ({found[0]})" if found else "not found"
    return (
        f"whenthen is {where}, not under this Python, so the job it ran would not find "
        f"openloops: {advice}"
    )


def available() -> bool:
    """Whether jobs can be registered with whenthen: ``python -m whenthen`` works under
    this interpreter (never a hard dependency). A whenthen found only on ``PATH`` reads
    and removes jobs (:func:`status`) but registers none."""
    command = runner()
    return command is not None and command[0] == sys.executable


def register(
    *,
    label: str,
    intent_file: Path,
    intent_key: str,
    params: Mapping[str, str] | None = None,
    interval: int,
    env: Mapping[str, str] | None = None,
    cwd: str | Path | None = None,
    env_file: str | Path | None = None,
    timeout: str = "30m",
    delay: str | None = None,
    source: str,
    quote: str = "",
    take_over: Callable[[], object],
    restore: Callable[[], object],
    dry_run: bool = False,
    run_once: bool = False,
) -> dict[str, str]:
    """Add the job for ``label`` and stop its launchd agent (``take_over``).

    Order: vocabulary entry, dry run, ``take_over``, add. A failed add calls ``restore``
    (the old agent installed again) and raises. Returns ``scheduler``, ``job``, ``echo``,
    ``interval`` and, with ``run_once``, ``first_run`` (its status).
    """
    name = job_name(label)
    if not available():
        raise WhenthenError(_unavailable_message())
    whenthen("intent-add", "--from", str(intent_file), "--replace")
    add = [
        "add", name, "--intent", intent_key,
        "--every", every_flag(interval),
        "--timeout", timeout,
        "--source", source,
        "--quote", quote or f"run {name} on a schedule",
        "--replace",
    ]  # fmt: skip
    for key, value in (params or {}).items():
        add += ["--param", f"{key}={value}"]
    pairs = [f"{k}={v}" for k, v in (env or {}).items() if k != "HOME"]
    if pairs:
        add += ["--env", *pairs]
    if cwd:
        add += ["--cwd", str(cwd)]
    if env_file:
        add += ["--env-file", str(env_file)]
    if delay:
        add += ["--delay", delay]
    code, dry = whenthen(*add, "--dry-run")
    if code != 0:
        raise RuntimeError(f"whenthen refused the job {name}: {dry}")
    echo = dry.get("echo", "") if isinstance(dry, dict) else str(dry)
    result = {
        "scheduler": "whenthen",
        "job": name,
        "echo": echo,
        "interval": str(interval),
        "plist": f"whenthen job {name}",
        "log": f"whenthen log {name}",
    }
    if dry_run:
        return {**result, "dry_run": "true"}
    take_over()
    code, added = whenthen(*add)
    if code != 0:
        restore()
        raise RuntimeError(f"whenthen could not add {name}: {added}")
    if isinstance(added, dict) and added.get("echo"):
        result["echo"] = added["echo"]
    if run_once:
        _, ran = whenthen("run", name)
        result["first_run"] = (
            str(ran.get("status")) if isinstance(ran, dict) else str(ran)
        )
    return result


def status(label: str) -> dict[str, object] | None:
    """The whenthen job's state for ``label``; ``None`` when whenthen or the job is absent."""
    if runner() is None:
        return None
    code, shown = whenthen("show", job_name(label))
    if code != 0 or not isinstance(shown, dict):
        return None
    task = (shown.get("job") or {}).get("task") or {}
    return {
        "job": job_name(label),
        "state": shown.get("state"),
        "when": shown.get("when"),
        "next": shown.get("next"),
        "last": shown.get("last"),
        "argv": list(task.get("argv") or []),
    }


def remove(label: str) -> bool:
    """Remove the whenthen job for ``label`` if there is one. True when one was removed."""
    if status(label) is None:
        return False
    code, said = whenthen("rm", job_name(label))
    if code != 0:
        raise WhenthenError(f"whenthen could not remove {job_name(label)}: {said}")
    return True


def argv_exists(argv: Sequence[str]) -> list[str]:
    """Absolute paths in ``argv[:1]`` that no longer exist (the job would fail every tick)."""
    import os

    return [a for a in list(argv)[:1] if os.path.isabs(a) and not Path(a).exists()]
