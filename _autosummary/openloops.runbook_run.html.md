# openloops.runbook_run

Run an approved run plan: exactly the approved commands, no model, close on the check.

ADR-018. A plan ([`openloops.runbook.Plan`](openloops.runbook.html.md#openloops.runbook.Plan)) is written by an agent and approved by
the owner once, by its hash. This module is the executor, and it holds no judgement:

- it refuses a plan with no approval for its **current** hash, an approval older than
  `DFLT_APPROVAL_HOURS`, or a plan [`openloops.runbook.validate()`](openloops.runbook.html.md#openloops.runbook.validate) rejects (the
  > risk floor is recomputed from the text, so a plan cannot talk its way past it);
- it runs each step’s command exactly as written, in order, with a time limit, its
  output captured to a local log (mode 0600) and never posted anywhere;
- before a step it runs the step’s check, and skips the command when the check already
  passes, so running a plan twice is harmless;
- a step whose dependencies did not succeed is skipped; a step that needs a person at a
  terminal (`Step.interactive`) runs only when the owner started the run from one
  (`tty=True`), on his own terminal and with no time limit
  (`DFLT_ATTENDED_TIMEOUT`): he is there, and Ctrl-C stops the run (what
  succeeded stays done; the same line resumes);
- at a terminal, `say=` is told what each step is before it runs (its id, issue and
  note: what to have ready) and how it ended after, and `ask=` is asked before going
  on past a step that failed, so no step’s end runs silently into the next one’s prompt:
  only a clear yes goes on ([`goes_on()`](#openloops.runbook_run.goes_on)), anything else stops the run;
- after an issue’s last step it hands the outcome to [`openloops.closer`](openloops.closer.html.md#module-openloops.closer), which
  closes the issue only on a passing check (ADR-015).

`ol runbook run PLAN --only-checks` needs no approval: it runs no command, only the
checks, and closes what already passes (the closer’s four conditions still apply).

Nothing in the core imports this module. [`run_step()`](#openloops.runbook_run.run_step) is the one place a step’s
command is run; `ol do` (ADR-015 §2) is meant to call it too.

### Functions

| [`runbooks_store`](#openloops.runbook_run.runbooks_store)([root])                            | `~/.local/share/openloops/runbooks/`: `plans/`, `approvals/`, `reports/`.                                                                                                                                                                                                                           |
|----------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`save_plan`](#openloops.runbook_run.save_plan)(plan, \*, store)                        | Write *plan* under `plans/<id>.json`; returns its hash.                                                                                                                                                                                                                                             |
| [`load_plan`](#openloops.runbook_run.load_plan)(ref, \*, store)                         | A plan by id, or by the path of a plan file.                                                                                                                                                                                                                                                        |
| [`approve`](#openloops.runbook_run.approve)(plan, \*, via[, discussed, now])          | Record the owner's approval of *plan*'s current hash.                                                                                                                                                                                                                                               |
| [`approval_of`](#openloops.runbook_run.approval_of)(plan, \*, store[, now, hours])        | The live approval of *plan*'s current hash, or `None`.                                                                                                                                                                                                                                              |
| [`plans`](#openloops.runbook_run.plans)(\*, store[, now, include_ran, ...])         | The stored plans, newest first, each `{plan, title, hash12, state, counts, page, created, issues, approve, why}` (`issues`: every issue it covers; `approve`: [`approve_line()`](#openloops.runbook_run.approve_line), empty when it cannot be approved; `why`: what `not_current()` says). |
| [`run_step`](#openloops.runbook_run.run_step)(step, \*[, runner, tty, log_path, ...])  | Run one step's command; `ok` when it exits 0 and its output matches `expect`.                                                                                                                                                                                                                       |
| [`run_task`](#openloops.runbook_run.run_task)(step, \*[, runner, run_check, tty, ...]) | One task step end to end, short of reporting: check first, then run.                                                                                                                                                                                                                                |
| [`run_plan`](#openloops.runbook_run.run_plan)(plan, \*, store[, runner, ...])          | Run *plan*'s approved steps, in order; return the run report (also stored).                                                                                                                                                                                                                         |
| [`goes_on`](#openloops.runbook_run.goes_on)(answer, \*[, typed_go])                   | Whether *answer*, given after a step failed, lets the run go on: an Enter alone or a clear yes, and only the word `go` where `typed_go` (a step still to come cannot be undone).                                                                                                                    |
| [`done_steps`](#openloops.runbook_run.done_steps)(plan, \*, store)                       | The ids of the steps that succeeded in a run of this very plan, at this hash: its next run skips them.                                                                                                                                                                                              |
| [`history`](#openloops.runbook_run.history)(store)                                    | Every run report in *store*, and what to say when some cannot be read (`""` when all can): then whether a step ran before is not known.                                                                                                                                                             |
| [`ran_before`](#openloops.runbook_run.ran_before)(plan, reports)                         | `{step id: day}`: the steps of *plan* whose command already succeeded for the same issue in another run, and the last day it did.                                                                                                                                                                   |
| [`ran_before_text`](#openloops.runbook_run.ran_before_text)(day)                              | The mark of a step that ran before.                                                                                                                                                                                                                                                                 |
| [`no_way_back`](#openloops.runbook_run.no_way_back)(step)                                 | Whether *step* cannot be undone, or needs the owner's yes by name: the one answer for the question after a failed step, and for what a batch may not hold.                                                                                                                                          |
| [`flush_stdin`](#openloops.runbook_run.flush_stdin)()                                     | Drop what was typed but not yet read: it answers no question asked after it, and a half-typed `yes` does not reach a step.                                                                                                                                                                          |
| [`shell_runner`](#openloops.runbook_run.shell_runner)(command, \*, cwd, timeout, tty, ...) | Run *command* with `bash`; return `(exit status, output)`.                                                                                                                                                                                                                                          |
| [`approve_line`](#openloops.runbook_run.approve_line)(plan_id, hash12, \*[, discussed])    | The one command that approves a plan's current text and runs it at the terminal.                                                                                                                                                                                                                    |

### openloops.runbook_run.approval_of(plan, `*`, store, now=None, hours=48)

The live approval of *plan*’s current hash, or `None`.

`None` too for an approval of another plan with the same steps, or of this one
before it was made again (another `created`; an approval kept before it was recorded
counts), one dated in the future or without a time zone, and one older than `hours`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.runbook_run.approve(plan, `*`, via, discussed=(), store, now=None)

Record the owner’s approval of *plan*’s current hash.

`via` says how the owner approved (`"terminal"`, `"board:<event id>"`,
`"session: <the owner's words>"`); `discussed` names the `discuss`-level steps
the owner said yes to by name. A plan that does not validate is not approvable.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.runbook_run.approve_line(plan_id, hash12, `*`, discussed=())

The one command that approves a plan’s current text and runs it at the terminal.

`discussed` names the steps held for the owner’s yes by name that the command says
yes to (`--discussed`): a plan with such a step is never offered without them.

```pycon
>>> approve_line("p1", "abc123def456")
'cd ~ && ol runbook-run p1 --tty --approve abc123def456'
>>> approve_line("p1", "abc123def456", discussed=["s2", "s3"])
'cd ~ && ol runbook-run p1 --tty --approve abc123def456 --discussed s2,s3'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.runbook_run.done_steps(plan, `*`, store)

The ids of the steps that succeeded in a run of this very plan, at this hash: its next
run skips them. `ValueError` when a report of it cannot be read.

* **Return type:**
  [`set`](https://docs.python.org/3/builtins/stdtypes.html#set)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.runbook_run.flush_stdin()

Drop what was typed but not yet read: it answers no question asked after it, and a
half-typed `yes` does not reach a step.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.runbook_run.goes_on(answer, `*`, typed_go=False)

Whether *answer*, given after a step failed, lets the run go on: an Enter alone or
a clear yes, and only the word `go` where `typed_go` (a step still to come cannot be
undone). Anything else, no answer included, stops the run.

```pycon
>>> [goes_on(a) for a in ("", "yes", "go", "no", "n", "q", "what?", None)]
[True, True, True, False, False, False, False, False]
>>> [goes_on(a, typed_go=True) for a in ("go", "", "yes")]
[True, False, False]
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### openloops.runbook_run.history(store)

Every run report in *store*, and what to say when some cannot be read (`""` when all
can): then whether a step ran before is not known.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.runbook_run.load_plan(ref, `*`, store)

A plan by id, or by the path of a plan file.

* **Return type:**
  [`Plan`](openloops.runbook.html.md#openloops.runbook.Plan)

### openloops.runbook_run.no_way_back(step)

Whether *step* cannot be undone, or needs the owner’s yes by name: the one answer
for the question after a failed step, and for what a batch may not hold.

```pycon
>>> [no_way_back(Step("s", "o/r#1", c)) for c in ("npm publish", "touch x")]
[True, False]
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### openloops.runbook_run.plans(`*`, store, now=None, include_ran=False, stale_days=7, unreadable=None)

The stored plans, newest first, each `{plan, title, hash12, state, counts, page,
created, issues, approve, why}` (`issues`: every issue it covers; `approve`:
[`approve_line()`](#openloops.runbook_run.approve_line), empty when it cannot be approved; `why`: what
`not_current()` says).

`state` is `waiting` (no live approval for its current hash: it needs the owner),
`approved` (approved, no run since, or GitHub did not take a report of the last one:
run it again, no step runs twice), `ran` (a report exists since the approval),
`superseded` (split into halves saved on their own, a half of a plan made again, or
approved with more or fewer of its tasks)
or `stale` (over `stale_days` old, its date unreadable, or only one of its halves
saved: make it again), the last two whether or not it was approved, since
[`run_plan()`](#openloops.runbook_run.run_plan) refuses both. `ran` and `superseded`
plans are left out unless `include_ran`; a stale one stays listed, since its issues
still wait (#403). A plan that cannot be read, or whose approval or report cannot,
hides no other: it is added to `unreadable` as `{plan, why}`.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.runbook_run.ran_before(plan, reports)

`{step id: day}`: the steps of *plan* whose command already succeeded for the same
issue in another run, and the last day it did. To be shown: it skips nothing. Not the
steps this very plan did, which its next run skips.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.runbook_run.ran_before_text(day)

The mark of a step that ran before.

```pycon
>>> ran_before_text("2026-12-01"), ran_before_text("")
('ran before, on 2026-12-01', 'ran before, on a day its report does not say')
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.runbook_run.run_plan(plan, \*, store, runner=<function shell_runner>, run_check=<function plan_check>, close=None, log_dir=None, tty=False, only_checks=False, only=None, dry_run=False, now=None, say=None, ask=None, attended_timeout=None, issues_now=None)

Run *plan*’s approved steps, in order; return the run report (also stored).

`issues_now` reads issues as they stand ([`openloops.issue_now.read_now()`](openloops.issue_now.html.md#openloops.issue_now.read_now); the
`ol` commands pass it, `None` compares nothing): all those with a step still to run
in one call before the first step, and the issue of a step again just before it. When a
command or a Verify line was changed since the plan was made, the whole plan stops:
before the first step it is `refused`, later the rest is `held`, with the line for a
fresh plan. When that cannot be told, `ask` is asked, and only a clear yes goes on:
with nobody to ask, the plan stops too.

`say` (the owner’s terminal) is told what each step is before it runs and how it
ended after; `ask` is asked, after a step fails, whether to go on
([`goes_on()`](#openloops.runbook_run.goes_on)): any other answer holds the rest (rerun the same line later: what
succeeded does not run twice).

`only` limits the run to some step ids (a pilot): the others are `held`, and an
issue with a held step is not reported (it closes when its last step has run).
`only_checks` runs no command, needs no approval, and closes only on the issue’s
**own** Verify line (a check the planner wrote needs the owner’s approval of the plan).
An issue whose steps all succeeded in an earlier run is reported again only when
GitHub did not take that report, with the same words under the same attempt id
(`only` does not hold it back: no step runs for it).
`dry_run` runs nothing and writes nothing. `close` defaults to
[`openloops.closer.report()`](openloops.closer.html.md#openloops.closer.report) with the owners and login resolved once per run;
`log_dir` to `~/.local/share/openloops/runbooks/logs`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.runbook_run.run_step(step, \*, runner=<function shell_runner>, tty=False, log_path=None, attended_timeout=None)

Run one step’s command; `ok` when it exits 0 and its output matches `expect`.

Returns `{status, ok, why, tail}`; `tail` is the end of the output, for the local
report only. A step that needs the owner’s hands, run at his terminal, gets
`attended_timeout` instead of its own limit (default: none).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.runbook_run.run_task(step, \*, runner=<function shell_runner>, run_check=<function plan_check>, tty=False, log_path=None, checks_only=False, attended_timeout=None)

One task step end to end, short of reporting: check first, then run.

`result` is `already-done` (its check passes: the command did not run),
`not-run` (`checks_only`, or `looks_done()`), `needs-terminal` (an interactive step without
`tty`), `ok` or `failed`. ADR-015 §2’s `ol do` is this plus
[`openloops.closer.report()`](openloops.closer.html.md#openloops.closer.report).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.runbook_run.runbooks_store(root=None)

`~/.local/share/openloops/runbooks/`: `plans/`, `approvals/`, `reports/`.

* **Return type:**
  [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.runbook_run.save_plan(plan, `*`, store)

Write *plan* under `plans/<id>.json`; returns its hash. A half saved again by a
writer that dropped its `split_from` keeps the one it had, whatever its new date.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.runbook_run.shell_runner(command, `*`, cwd, timeout, tty, log_path)

Run *command* with `bash`; return `(exit status, output)`.

Output goes to *log_path* (created 0600). With `tty` the step runs on the owner’s
own terminal, as if he had typed it: his keys reach it (a paste, a one-time code, a
`y`), and his Ctrl-C reaches it and this process (which then stops the run). Its
output is shown there and not kept. Without `tty` input is closed, so a step that
waits for input fails instead of hanging, and its output is captured. `None` is a
step that could not run, ran out of time, or was stopped with Ctrl-C
(`timeout=None` waits for as long as it takes).

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int) | [`None`](https://docs.python.org/3/builtins/constants.html#None), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
