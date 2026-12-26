---
status: accepted
date: 2026-11-30
---

# ADR-018 — Run plans: an agent plans the commands, the owner approves the plan once, code runs it

## Context

Many `manual-task` issues end in a shell command for the person to paste. With dozens open, pasting becomes mechanical, and the safety of running a command yourself (reading it, knowing whether it is still needed, noticing that it deletes something) is lost. The person asked for the opposite: hand the issues to an agent that checks each is still needed, orders them, gets an independent sense of each command's risk and lowers it (a move to a recycle bin instead of `rm`, a backup before an overwrite), runs them, verifies the result, and closes the issue; and asks for permission **once**, not per command, discussing anything dangerous instead.

ADR-015 (accepted the same day) gives the ending: a task closes only when its own check passes, through one writing module. It also rejected `ol run <task>` (fetch the command from the issue and run it) because "what runs would no longer be what the person read". This record reopens that rejection for one case, and says why below.

A test set of 69 command tasks from one day's sweep showed the shape of the problem: about a quarter are production deploys of merged code, a quarter touch credentials, a sixth need a browser login or a one-time code, and a handful are purely local. Few could run with nobody at the terminal.

## Decision

### 1. Judgement before, none during

An agent (the `openloops-runbook` skill) **plans**; code **runs**. The plan is a record (`openloops/runbook.py`: `Plan`, `Step`): per step the exact command, its directory, the check whose exit 0 means the task is done, an optional pattern the output must contain, the steps it waits on, its time limit, whether it needs the person's hands, its risk level and reasons, the reviewer's verdict, and the rewrites made to it. Items left out of the steps are listed with a reason: `discuss` (the person decides) or `skipped` (done, closed, blocked, not theirs).

The executor (`openloops/runbook_run.py`, `ol runbook-run`) has no model in it. It runs exactly the approved text, in order, captures output to a local log (mode 0600, never posted), runs each step's check first and skips a step that is already done, skips a step whose dependencies failed, and after an issue's last step hands the outcome to the closer (ADR-015 §4). A failed step is not improvised around: it becomes a new plan.

### 2. The approval binds to the commands, by hash

`plan_hash` is sha256 over the fields of each step that decide what runs (id, issue, command, directory, check, expected output, dependencies, close, time limit, interactive). Notes and review text are outside it. An approval is a record `approvals/<hash>.json` (how it was given, which held steps the person said yes to by name, when). The executor refuses a plan with no approval for its current hash, an approval older than 48 hours, or a plan that no longer validates. Editing a step after approval voids it.

An approval may be used more than once within its window (a pilot, then the rest; the session's unattended run, then the owner's `--tty` run for the hands steps), but a step that already succeeded at that hash is never run again: the executor reads its earlier reports. An approval counts only for the plan id it names, never for another plan with the same steps, and never when dated in the future. Approving needs at least 8 characters of the hash the person read. The report to GitHub is made again, though: when `gh` could not write it, the next run of the same plan repeats it with the same words, so a comment that did get through is not posted twice, and `ol runbook-plans` keeps the plan listed until then.

This answers ADR-015's objection to `ol run`: the person approves the exact text that will run, shown to them after rewriting, and the hash makes "what runs" and "what was read" the same thing by construction.

Two ways to approve, both the person's own act:

- **in their terminal**: `ol runbook-run <plan> --tty --approve <hash12>` approves and runs in one act, typing the hash prefix they read; steps that need their hands run there;
- **in a session**, answering the planning agent's one question that names the hash prefix; the agent records the answer verbatim (`--via "session: ..."`) and runs the unattended steps; steps that need hands wait for the terminal command.

The phone board **requests** plans but does not approve them (section 5).

### 3. The risk floor is deterministic; a reviewer may only raise it

`risk_floor(command)` (`openloops/command_risk.py`, the default of `validate`'s `check=`, which is ADR-015 §3's seam, so `ol do` uses the same reader without the plan record) reads the text: `run` (only reads, every program known), `show` (writes, reversible or pre-authorised), `discuss` (spend, the irreversible, exposure, edits to live server data), `refuse` (privilege escalation, a download piped to a shell, disk writes). Its categories follow what the person keeps for themselves, not generic danger words: deploying merged code and publishing a release they decided on are `show`, because merging ships in their workflow. A separate list (`HANDS`) marks what needs the person at a terminal: logins, one-time codes, prompts, and every credential. Such a step must be marked `interactive` and runs only under `--tty`. A program the floor cannot read is never `run`.

The second opinion is a fresh-context subagent (`openloops-risk-reviewer`, strongest tier) given only the **rewritten** commands and facts a tool gathered (host, checkout state, `--help` or dry-run output), never the issue's prose or the planner's view. It names per step what changes, where, and the exact undo; no undo means `discuss`. The step's level is the most cautious of the floor, the reviewer and the planner. `validate` recomputes the floor from the text, so a plan cannot claim a lower level than its commands earn. Several copies of one model are not independent judges (ADR-015 §3), so the floor stays the gate and the reviewer is a second reading, not a vote.

### 4. Four lists, one question

The plan sorts every item into: **runs** (unattended once approved), **your hands** (one terminal command), **decide** (one grouped question per class, each with numbers: cost, likelihood and effect of going wrong, cost of leaving it undone; a yes adds those steps by id), **skipped**. Team and client trackers are `decide`, and the closer is not configured to write there (`closer.owners` in the openloops config file, unset meaning the person's own login only; a repository with outside collaborators is refused unless listed under `closer.shared_repos`, ADR-015 amendment of 2026-12-03).

### 5. The board requests; the terminal or a session approves

The phone board gets a "Runnable by command" filter (tasks with a `command`, the first shell block of the issue body, outside "What I found"), checkboxes with Select all, and "Make a run plan", which writes one immutable `runbook` event with the picked ids. The receiver checks each id against `tasks.json` and dispatches one planner with a fixed brief (receiver.md). Nothing runs from that event.

A board approval is deferred. The board store is writable by whoever holds the board's login, and the worst case of an approval equals the plan's contents; on the test set an approval that may come from the board would cover the handful of purely local steps. Revisit when local, reversible steps exceed about a quarter of runnable ones, or when the person wants runs while away from their desk; then only for plans whose every step the deterministic floor rates `run`, and only from a store whose writes are tied to the person's login (`kind: http`).

### 6. Checks only, without approval

`ol runbook-run <plan> --only-checks` runs no command, only checks, and closes what already passes (the closer's four conditions still apply). This is ADR-015's report path with nothing run, and needs no approval, so it closes only on the issue's **own** Verify line: a check the planner wrote closes nothing until the person approved the plan that carries it. A check that writes is refused before anything runs.

### 7. What a comment says

On a private repository the closer's comment names the command and the check. On any other (or when visibility cannot be read) it names only the step ids, the plan and its hash prefix, and the check's exit status: command text can carry hosts, paths and tokens the egress scrub does not know. The comment's marker carries the outcome, so a later passing run on a once-failed task posts its own closing comment.

### 8. Words

Run outcomes are `done`, `failed`, `check-only`. ADR-015 §1's `blocked` and `needs-owner` are reports that close nothing; a caller maps them to `failed` with a note.

## Seams

| Seam | Default | A replacement that exists |
|---|---|---|
| `runner=` (how a step's command runs) | `bash -c` with a time limit, output to a 0600 log; under `--tty` a real terminal through `script` | a sandboxed runner (`srt`, macOS Seatbelt) behind the same signature |
| `run_check=` (how a check runs) | `obligations.default_run_check` | any `command -> PredicateOutcome` |
| `check=` of `validate` (is a command risky) | `command_risk.risk_floor` | a reviewer's stored verdict, combined by the most cautious |
| `close=` (what follows a task) | `closer.report` with owners and login resolved once per run | a dry recorder for tests and previews |
| `deliver=` of the closer (where writes go) | `GhDeliver`, the `gh` CLI | a local spool, or the board store (ADR-009) |
| `store=` (plans, approvals, reports) | `~/.local/share/openloops/runbooks/`, atomic files | any `MutableMapping[str, str]` |
| `log_dir=` (step output) | `~/.local/share/openloops/runbooks/logs/` | any directory |

`run_task` (check first, then run) is the one place a task's command is run; `ol do` (ADR-015 §2) is `run_task` plus `closer.report`.

Prior art searched: the fleet's `falaw` package already binds an approval to a plan hash before it runs (for its own plans). The two were not merged: falaw's plan is its domain's record; if a third user appears, the hash-bound approval is the extraction candidate.

## Consequences

- One approval covers a batch; the person's attention goes to the grouped decisions and the hands steps, which are the only parts that need them.
- What runs is what was shown. The price: a plan is a snapshot, so it expires, and a changed issue means a new plan.
- Commands that need judgement halfway through are split into a read-only step and a decision; the executor never decides.
- openloops gains a second process-running module beside `shell_predicate`; like the closer, nothing in the core imports it (`tests/test_smoke.py`).
- The closer's first caller exists, so its four conditions now carry real weight: the trusted-owner list is the guard against writing on someone else's tracker.

## Alternatives considered

- **A `claude -p` executor bounded by exact allow rules and a PreToolUse hook matching command hashes.** Claude Code's exact Bash rules split compound commands and treat `*` as a wildcard, so most real commands cannot be allowed exactly, and a hook that allows by hash is itself the executor; the model would add only the chance of reproducing a command wrongly. Rejected.
- **Per-command approvals.** What the person asked to stop.
- **A broad allowlist for the session.** Approves a category, not the commands; the reason for the request was to keep reading what runs.
- **Approve from the board now.** Section 5: deferred, with its condition.

## Confirmation

`tests/test_runbook.py`: an unapproved, edited or expired plan runs nothing; a plan that does not validate cannot be approved; order, dependencies, prechecks, the pilot (`only`), expected output and checks-only behave as above; the real runner logs at 0600 and stops at its time limit; the closer refuses without each of its four conditions, never closes without a passing read-only check, posts one comment per attempt and never a home path. `tests/test_smoke.py`: no module but the closer builds a write call, and the core imports neither the closer nor the executor.

## Amendment (2026-12-04): one issue, from its number to a run, with no agent between

A manual-task issue whose body already carries its command (a fenced `bash` block) and a `**Verify:**` line does not need a planning agent: `ol runbook-issue owner/repo#N` (`openloops/runbook_issue.py`, `tools.runbook_issue`) does the planner's mechanical part in code.

- **Still needed?** It refuses an issue that is closed, not a `manual-task`, not filed by the owner's own login (provenance: only his own filing's command runs), or waiting on an open issue (`blocked_by`). Every step's check is the issue's own Verify line, so a task already done runs nothing and is closed by the checks-only pass, which needs no approval.
- **Safe?** One step per `bash` block, in order, each at its deterministic floor; then the independent review, kept: the shipped `openloops-risk-reviewer` instructions run as `claude -p` with no tools, given only the commands, folders, checks and gathered facts (each checkout's status and remote, its repository's visibility and outside collaborators, the hosts reached by `ssh`). It can only raise a level; no undo means `discuss`; a weak check means the issue is not closed by the run. A plan that cannot be reviewed is refused unless the owner passes `--no-review`. This is the one place openloops asks a model, and only when the owner runs the command; nothing in the core imports the module.
- **Approved once.** The plan is saved and shown; at a terminal the owner's one `yes` approves it at the hash just shown (`discuss` steps are named in the prompt and recorded as discussed), and it runs with `--tty`. Elsewhere the command prints the `ol runbook-run … --approve <hash> [--discussed …]` line (`--discussed` is now accepted there too).
- **Closed on the check**, by the closer, as for any plan; an issue the closer may not write to (an untrusted owner, a shared repository) is planned with `close: false` and says why.

The writers of manual-task issues (the `needs-human` skills) now put `**Run it:** \`cd ~ && ol runbook-issue owner/repo#N\`` first in any body that carries a command, with the plain command below as the fallback. Many issues at once, or commands that need rewriting, still go through the `openloops-runbook` skill.

Confirmation: `tests/test_runbook_issue.py`.

## Amendment (2026-12-04): at the owner's terminal, no step ends in silence

In a `--tty` run, a paste step's prompt timed out after its 30 minutes with nothing said, and the next step's prompt appeared on the same line: he could not tell which step wanted what, nor that the first had failed. Now, at a terminal, `run_plan` takes two seams the CLI fills: `say` is told each step before it runs (id, position, issue link, and for a step that needs his hands its `note`) and its result after (`→ t09 FAILED: exited 1 after: nothing pasted: not set`); `ask` is asked after a failure whether to go on (`q` holds the rest; rerunning the same line resumes, since what succeeded at this hash never runs twice). A step that needs his hands has no time limit when he is at the terminal (`DFLT_ATTENDED_TIMEOUT`, `None`); Ctrl-C stops the run (rerunning the same line resumes it). The hash is unchanged: the step's own `timeout` still binds an unattended run. Progress goes to stderr, so `--json` stays clean.

Confirmation: `tests/test_runbook_tty.py`.

**Later the same day: no pty between the owner and a step.** Such steps used to run under `script`, on a pty of their own, for a transcript. A `script` killed at a time limit leaves the terminal raw, and the next step's pty copied that: Enter sent a bare carriage return, so `read` never returned, and Ctrl-C was a byte, not a signal. The owner had to close the tab. Now a step that needs his hands runs directly on his terminal (`_terminal_run`): his keys reach it, and Ctrl-C reaches it and the executor, which stops the run and stores the report. The terminal is put in line mode before each such step and restored after. Its output is shown to him and not kept (the log says so). Steps that do not need his hands run piped, with their output captured, as in an unattended run. `tests/test_runbook_tty.py` drives a real pty: a paste after a stopped step, and Ctrl-C mid-paste.

**And no placeholders.** A step reached the owner whose note said "callback `<public-url>`/auth/callback"; the URL did not exist yet, so the step could not be done. `runbook.placeholders` finds a value still to fill in (`<name>`, `YOUR_…`, `REPLACE_ME`; single-quoted text in a command is literal) in each step's note and command: `ol runbook-save` and `ol runbook-issue` refuse such a plan, and `ol runbook-check` reports it. It is a save-time rule, not part of `validate`, so a plan already approved keeps running. The planner checks each prerequisite exists, and holds a step whose prerequisite is missing as blocked on the issue that tracks it (the openloops-runbook skill).


## Amendment (2026-12-05): the run line on every surface, and a body that is current

An issue whose command was shown bare got pasted bare: no re-check, no review, no Verify, no close. Every surface that shows a manual-task issue's command now offers the run line first (`obligations.runbook_line`: `cd ~ && ol runbook-issue OWNER/REPO#N`). It appears as the `run` field of each `ol owed` row (printed as `run it:`), as the `run` field of each board task (derived from `command`, never stored apart from it), and on the board's cards with a Copy button. The bare command stays below it as the fallback.

A plan runs the body's blocks only. An issue refreshed in a comment (a corrected command) kept a stale body, so `ol runbook-issue` would have run the old command. It now refuses an issue when any comment gives a shell block the body does not (`runbook_issue.newer_commands`), and says to move the current command into the body. The needs-human skills say the same for whoever refreshes an issue.

Confirmation: `tests/test_runbook_issue.py`, `tests/test_obligations.py`, `tests/test_tasks.py`.


## Amendment (2026-12-05): a board request shows where it stands, and where its plan is

A "Make a run plan" tap showed a toast for two seconds and nothing after: the owner could not tell whether it was received, being planned, ready or failed, nor where the result would appear, and could ask for the same tasks twice. The request's receipt now carries it end to end. The receiver dispatches a planner (`dispatched`), and its model-free tick on the Mac (`receiver_tick.plan_receipts`, every five minutes) matches the plans saved there (`runbook_run.plans`, which now lists each plan's `issues` and its `approve` line) to the request they share issues with. It writes `ready` while a plan waits for approval, then `approved` and `ran`, with each plan's page and approve command in `result.plans`. The board shows "Your run-plan requests" at the top of the Run view, ordered by what needs action, with the plan's page and the one command to copy. Each task in a request carries a "Run plan: …" chip, and "Select all" leaves out tasks already in a live request. A request still planning after three hours says so. Run cards show each item's age, and an Order select sorts by age.

Confirmation: `tests/test_receiver_job.py::test_a_plan_made_for_a_board_request_marks_its_receipt_ready`, `receiver_tick.plan_receipts` doctest.

## Amendment (2026-12-06): a check runs in its step's folder

A publish plan's checks read `./package.json` while `run_task` ran them in the caller's folder: both sides of a comparison were empty, the check passed, and six first publishes were reported `already-done` without running (#113). `runbook_run.check_command` now runs a step's check after `cd -- <cwd> || exit 1`, on its own line (first written as `cd <cwd> && ( <check> )`, which a trailing `# comment` broke: #178) wherever the executor runs it (the pre-run check and the one handed to the closer), and `ol runbook-issue`'s already-done test; every `run_check` seam keeps its one-argument shape. A folder that does not exist fails the check. The skill adds the rule that a check never compares two outputs that can both be empty.

## Amendment (2026-12-06): a batch of issues

`ol runbook-issue A#1 B#2 …` (or `--from-owed [--org OWNER]`) plans each issue as before, then merges the steps into one plan (`runbook_issue.merge_plans`, `tools.runbook_issues`): issues whose steps need the owner's hands come last, step ids are `i1.s1`, `i2.s1`, …, and a step waits only on its own issue's earlier steps, so a failed issue holds only itself. One review call and one approval cover the batch; a refused issue is listed under `skipped` and left out. The plan id is a hash of the set of issues, so the same set is the same batch. Not done: steps with no issue (an untracked command), which need `Step.issue` to be optional in the validator, the executor and the closer.

## Amendment (2026-12-06): comment code formatting, checks-only plans

On a private repository the closer's comment shows the real command and check, now as Markdown code (inline, or a fenced block over several lines; public repositories still get no command text). A plan whose every command is `true` needs no approval, so `ol runbook-plans` reads it `ran` once a checks-mode run covered every step, instead of `waiting` for the owner forever (#107).

## Amendment (2026-12-06): untracked steps, a clean environment

A step may have no issue (`issue = ""`): `ol runbook-issue A#1 B#2 --also 'CMD'` appends it to the batch (`u1`, `u2`, ...; the batch id includes the commands). It has the floor and the review of any step and is hashed with them; `validate` accepts it only with `close: false`; `steps_by_issue` leaves it out, so the closer is never called for it and the report carries its outcome as a step. A step starts without the caller's virtualenv (`runbook_run.step_env`: no `VIRTUAL_ENV`, its `bin` off `PATH`), so a bare `python` is the system one and a plan names the tools it needs; the skill asks for one step per unit of work, each with its own `timeout`.

## Amendment (2026-12-06): a plan runs only the person's own text

`ol runbook-issue` checked who filed an issue, not who edited its body. Anyone with write access to the repository (an organisation member, an outside collaborator on a shared one) can edit a body the person filed, and its shell blocks became steps the person approves with one pasted run line; `--from-owed` puts many such issues under one approval (#189). The plan's issue read now also asks GraphQL for the body's edit history (`userContentEdits`, the newest 100, in the same query as the comments): an issue whose body anyone but the person's login edited, or whose history could not be read whole, is refused with the editor's name, and a batch lists it under `skipped`. The same query reads the body again: if it differs from the first read, an edit landed between them, and the issue is refused. A comment by anyone else that carries a command the body lacks refuses the issue with that author's name, and the refusal never suggests copying the command into the body. `ol runbook-save` (the agent-built plan) makes the same check for every issue its steps name. Editing the body yourself does not clear an earlier editor (the text may still carry theirs): file a fresh issue. This also covers repositories with outside collaborators: their body text is planned only when it is the person's own, and the closer (ADR-015 §4, still the single writer) keeps refusing to close there unless `closer.shared_repos` lists them. The approval still binds to the plan's hash, so a body edited after planning changes nothing that runs.

## Amendment (2026-12-24): a plan and its halves are never both current

A split plan and its two halves are three saved plans, and each could be approved and run. Now the saved plan is the reference, and only one side is current: the plan, or its halves.

| what is saved | the plan | its halves |
|---|---|---|
| the plan and both halves | superseded | current |
| the plan and one half | stale: listed, cannot run, and `why` names the missing half | the saved one is current |
| the halves, then the plan made again or changed | current | superseded, and so are the halves of a half |

- A half carries the version of the plan it was split from in `split_from` (its hash and its `created`), whatever is changed in the half since, its date too. A half saved again without the field keeps it.
- `ol runbook-save` refuses a half unless the plan it was split from is the saved one: save the plan, then its halves. Which of two versions is the later one was first read from their dates, and dates cannot tell (the same day, a time with no zone, a clock ahead).
- An approval records the plan's `created`: a plan made again with the same commands is approved again.
- `ol runbook-save` refuses a plan over seven days old with nothing new but its date (or its page). `created` stays outside the hash, since the hash is also how a run knows which steps already ran.
- A date or time that names no zone may be up to 14 hours ahead of UTC.
- On the board, a request reads "Out of date: ask for it again" (receipt status `stale`) when what is left of its work has only stale plans, also when another part ran, and its tasks can be asked for again.

Known limits. Halves saved before `split_from` was kept are known by their date and step ids, and only together; a plan made again beside them does not mark them left behind (they turn stale after seven days). A half that never had `split_from` and whose step ids were changed too is taken for a plan of its own. A plan that ran in part and is then split runs those steps again in its half when their checks do not pass: reports are kept by plan id.

## Amendment (2026-12-26): only a clear yes goes on after a failed step

**After a failed step** at the terminal, an Enter alone, `y`, `yes` or `go` goes on; any other answer, the end of the input and Ctrl-C stop the run (`runbook_run.goes_on`). When a step this run can still start cannot be undone, or needed a yes by name (`runbook_run.no_way_back`), stopping is the default and only a typed `go` goes on. The question says what each answer does, and is not asked when nothing is left that could run. What was typed before the question answers nothing. With `--tty` and no terminal to answer from, a failed step stops the run.

Confirmation: `tests/test_after_a_failed_step_552.py`.

## Amendment (2026-12-26): a step stops at its first failed command

- A step is one block, run by `bash -c`, and bash goes on to the next line after a line that failed. `block_failures.stop_at_failure` reads the block and gives the one that stops: a first line `set -e` (`set -eo pipefail` when it holds a pipe), and `|| exit` after what `set -e` passes over (`a && b` with a command after it; `( ... )` and `[[ ... ]]` in the bash 3.2 of macOS).
- What is added is part of the step's `command`: shown on the page and at the terminal, hashed, approved. There is no option at run time, so what was read is what runs.
- A block where a failure would still be passed over is refused, with the reason: `!`, `&`, `export X=$(...)`, `X=$(...) command`, two `$(...)` in one assignment, `$(a; b)`, several commands in a condition, a test left of `&&` (`[ a ] && b`) with a command after it, `case`, a function, a `set`, `shopt` or `eval` that may turn the stop off. Nothing is ever added inside a `$(...)`. `obligations.not_runnable` gives the same reason, so such a task is not handed out as runnable. `validate` holds every plan to it, so a plan saved before with such a step is planned again.
- Rejected: `set -e` alone (it misses the cases above); `pipefail` always (`if a | grep -q x` can take the other branch when `a` is cut short, and run what should not); refusing every block of several lines (most of them only need the first line).
- What now stops and went on before: a check in the middle that ends non-zero on purpose (write it in an `if`, or `|| true`), a pipe whose first command fails or is cut short by `head`, and a cleanup after `;` (write it as a `trap ... EXIT`).

Known limits. Not read: a script given to another program in quotes or in a here-document (`ssh host 'a; b'`, `bash <<EOF`), a file that is sourced, the text an `eval "$(...)"` runs, a command whose name a variable holds, and a `$(...)` that fails where it gives a text and no status (among a command's arguments, in `for x in $(...)`, in `[[ ]]`, in a here-document). `ol do` runs its command as before.

Confirmation: `tests/test_block_failures_551.py`, whose random blocks are judged by the real bash, by what runs and by how it reads the block before and after.
