# openloops.task_do

`ol do <task> -- <command>`: run a manual task’s command and report it (ADR-015 §2-3).

The wrapper for the task whose command the person types. It is a one-step run plan with
no approval file: the person typing the command *is* the approval, so what the plan
machinery guards against (a command nobody read) cannot happen here. What it reuses:

- [`openloops.closer.report()`](openloops.closer.html.md#openloops.closer.report) for every GitHub write: with `outcome="check-only"`
  first (the task is closed, refused or its check already passes: nothing runs; a pass
  closes it, so a repeated paste is harmless) and with `outcome="done"` after a run
  that exited 0 (the check decides; one comment; close only on a pass).
- [`openloops.command_risk.risk_floor()`](openloops.command_risk.html.md#openloops.command_risk.risk_floor) as the default `check=`: `run` and
  `show` go ahead, `discuss` asks the person to type the task number, `refuse`
  stops. A guard against accident, not a boundary (ADR-015 §3).
- [`openloops.runbook_run.run_task()`](openloops.runbook_run.html.md#openloops.runbook_run.run_task) to run it: on the person’s own terminal, no time
  limit, nothing captured.

A **receipt** is written before the command starts (its start time and the command’s
hash, never its text) and finished after it. One that never finishes, because the wrapper
was killed, reads as `stalled` and nothing is written to GitHub for it. A non-zero exit
is recorded locally (126 and 127: could not run; above 128, or Ctrl-C: interrupted) and
leaves the task open and untouched. The command is typed by a person at a terminal: with no
terminal nothing runs, and what is posted never carries the command’s text. Imported by nothing in the core; `tools.task_do` loads it
lazily and only `ol` reaches it.

### Functions

| [`do_task`](#openloops.task_do.do_task)(ref, command, \*[, check, attended, ...])   | Run *command* for manual task *ref* and report it. Returns the outcome as data::.                                                              |
|------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------|
| [`exit_kind`](#openloops.task_do.exit_kind)(status, \*[, interrupted])                | How a command's exit status reads.                                                                                                             |
| [`receipts`](#openloops.task_do.receipts)(\*[, dir])                                 | Every receipt, newest first, each with a `state`: what ended it, or `stalled` when it was started and never finished (the wrapper was killed). |
| [`receipts_dir`](#openloops.task_do.receipts_dir)()                                      | Where the receipts live: `<data dir>/do` (`OPENLOOPS_DATA_DIR` moves it).                                                                      |

### openloops.task_do.do_task(ref, command, \*, check=<function risk_floor>, attended=True, ask=None, say=None, runner=None, receipts_path=None, now=None, dry_run=False, \*\*report_kw)

Run *command* for manual task *ref* and report it. Returns the outcome as data:

```default
{ref, action, reason, ran, status, level, reasons, receipt, commented}
```

`action`: `closed` (its check passes: before the command, so nothing ran, or after
it; `ran` says which), `open` (the command ran, or could not, and the task stays
open), `ran-unreported` (it ran and exited 0 but GitHub was not told: the task
changed under it, or `gh` failed; `ol done REF` reports it), `refused` (the
task is not one this may touch, the safety check said no, nobody confirmed, or there
is no terminal), or `error` (`gh` failed before anything ran).

`attended` is whether a person is at the terminal (the CLI passes `stdin.isatty()`):
the person typing the command is the approval, so without one nothing runs. `ask` and
`say` are that terminal: without `ask` a command that needs confirmation is
refused. `report_kw` goes to [`openloops.closer.report()`](openloops.closer.html.md#openloops.closer.report) (`gh=`, `owners=`,
`login=`, `run_check=`, `deliver=`) and `runner` to
[`openloops.runbook_run.run_task()`](openloops.runbook_run.html.md#openloops.runbook_run.run_task): the test seams. `dry_run` decides as usual and
neither runs nor writes anything.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.task_do.exit_kind(status, `*`, interrupted=False)

How a command’s exit status reads.

```pycon
>>> [exit_kind(s) for s in (0, 1, 126, 127, 130, 137, None)]
['ok', 'failed', 'could-not-run', 'could-not-run', 'interrupted', 'interrupted', 'could-not-run']
>>> exit_kind(None, interrupted=True)
'interrupted'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.task_do.receipts(`*`, dir=None)

Every receipt, newest first, each with a `state`: what ended it, or `stalled`
when it was started and never finished (the wrapper was killed).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.task_do.receipts_dir()

Where the receipts live: `<data dir>/do` (`OPENLOOPS_DATA_DIR` moves it).

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)
