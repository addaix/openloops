---
status: accepted
date: 2026-12-08
---

# ADR-024 — A manual task's body can be repaired: the lint decides, closer writes

**Authority:** decided 2026-12-08 by the functional-review session, on the owner's request that commands come in a tracked form and that browser steps carry a Chrome prompt, plus a backfill of the open issues. Reversible: GitHub keeps each body's edit history, and reverting the PR removes the writer.

## Context

A manual task is only as useful as its body. Three defects were measured across the open `manual-task` issues: no `**Verify:**` field (or one whose answer is in prose, so the command exits 0 whatever it prints); a shell block with no `**Run it:**` line (the task is handed over as a raw command, skipping the re-check, the review and the close); and browser steps with no `**Browser prompt:**` for Claude in Chrome. A lint already existed (`obligations.lint_task`, `tools.lint_body`), but it checked only the Verify, and nothing repaired a body once filed.

The owner asked for "a validator that refuses or repairs a manual-task issue lacking the Chrome prompt for browser steps or the tracked Run line" and "a backfill of existing open issues".

ADR-015 §4 says of the closer: "It never edits a body." Repairing a body reopens that sentence.

## Decision

1. **One validator, pure.** `openloops.task_lint` (`check_task`, `repair_task`) returns findings with a stable code, a level (`error`, `warning`), a one-line message that says the fix, and who can repair it (`auto`: `repair_task`; `author`: only a writer). `obligations.lint_task` and `tools.lint_body` delegate to it and keep their shapes. `ol task-lint` (and `tools.task_lint`) is the surface; it exits 1 on any error-level finding, so a hook or a skill can gate on it.
2. **Only judgement-free repairs are `auto`:** the Run line, the marker kept last, stop rules appended to a Browser prompt that lacks them, and a drafted Browser prompt (the issue's own step lines, verbatim, inside fixed guard rails; no model, and none when there is no console URL to start from). The Verify, the Ask and a command are never touched: a missing or prose-only Verify is listed for a writer. (Amended 2026-12-16: the task labels the body gives are added, see the amendment below; none is removed but a `do/run` that gives way to `do/hands`, amendment 2026-12-24.)
3. **Browser steps block only with a console URL** in a list item or the Ask line; otherwise they warn, because a phone test or a decision text that says "button" is not browser work. The escape hatch is `**Browser prompt:** none: <reason>`.
4. **`closer.repair_body(ref)` is closer's third kind of write** (after the comment, and the close with the `attempted` label), under the same five conditions (`closer.refusal`: open, `manual-task`, a trusted owner, filed under the person's own login, not shared). closer stays the only writer. It takes **no text from its caller**: the new body is `repair_task` applied to the body it reads, and nothing else, so no hook, sweep or agent can put words into an issue through it.
5. **Additive and idempotent.** Every line of the old body survives (counted as a multiset) except a stale `**Run it:**` section that names `ol runbook-issue` (its field line, a `text` block holding only the runbook command, and its fallback line; the owner's own `Run it` prose, and any other block, stay), and `<!-- needs-human -->` (alone on its own line, outside fenced code) stays last; the function refuses at run time if a repair would not be additive. An unchanged body writes nothing. The body is read again just before the write; if it changed meanwhile, nothing is written. No comment and no marker are added: GitHub's edit history is the record, plus one local receipt line (ref, codes, hash before and after). The added text must pass `egress.scrub` unchanged.
6. **Reads stay reads.** `ol owed`, `ol owed --lint` and the board refresh only flag. The repair is a separate command: `ol task-lint REF --fix`, and `ol task-lint --all --fix` as the backfill (the listing `ol owed` uses; no new search).
7. **`tools.task_lint` is read-only and dispatchable; `--fix` is CLI-only** (like `ol done`): the CLI surface is named in the smoke test's writing surfaces.

## Consequences

- ADR-015 §4's "never edits a body" now reads "never edits a body except through `repair_body`".
- The shipped skills and the filing hooks can call `ol task-lint --body-file -` before `gh issue create` and `ol task-lint REF --fix` after it.
- What the sweep cannot repair (`verify-missing`, `verify-prose-condition`, a browser prompt with no console URL, a Browser prompt with a credential-shaped string) is a list for a worker session (`ol task-lint --all --json`), whose edits are its own.
- Known limit: step detection is word lists in module data (`CONSOLE_HOSTS`, `UI_VERBS`, ...); a miss is one entry and one test row.

## Amendment (2026-12-16): the Run it command in its own block, and the task labels

The owner asked for the command on its own line, to copy, and for GitHub labels that say what kind of manual task an issue is.

- **The Run it section** is now the `**Run it:**` field with what the command does, then `cd ~ && ol runbook-issue OWNER/REPO#N` alone in a fenced `text` block (not a shell fence: the runbook never runs it as a step), then "Or paste the command below.". `obligations.run_sections` reads it and the older one-line form. A new auto repair, `run-line-inline`, moves an older inline command into its block; a block is the section's only when it is a `text` (or unlabelled) block holding the runbook command alone, so an owner's block after the field is never taken.
- **The task labels** of ADR-015 §7 (`do/run`, `do/hands`, `do/browse`, `do/decide`, `needs/secret`, `needs/money`, `irreversible`) were computed but never applied. `repair_body` now adds the ones the body gives and the issue lacks, making a missing label in the repository first (`Deliver.ensure_label`). It is add-only: a task label the body does not give may be the owner's, so it stays and is reported (`labels_extra`, and the lint's `labels-differ` is then for an author). `do/run` and `do/hands` are the board's "You needed" facet (`unattended`, `attended`), read from the same body through the same rule, so GitHub and the board agree. The filing block already ends with `ol task-lint REF --fix`, so new issues get them; `ol task-lint --all --fix` is the backfill, and stops on GitHub's rate limit.

## Amendment (2026-12-24): `do/run` gives way to `do/hands`

The two labels are the two values of one answer, "does the command need the owner's hands?", and `labels_of` never gives both. Add-only left both on an issue whenever a rule change (`command_risk.HANDS`) turned a command from unattended to attended, so a label search, or a person reading the issue, could take it for unattended (#457). So when the body gives `do/hands`, `repair_body` adds it, then removes `do/run`, and names it in `labels_swapped`; the lint's `labels-differ` is `auto` in that case. If `do/hands` cannot be added, `do/run` stays.

It does not go the other way. `labels_of` reads the first command and known patterns only, so a body that seems to run unattended is weak evidence against a `do/hands` a person set, and removing it would hide that the owner is needed. That `do/hands` stays, `do/run` is not added beside it, and it is reported in `labels_extra`. When the body gives neither (it has no command), nothing is removed. Every other task label stays add-only.

## Amendment (2026-12-27): a security chore says what is at stake

"Rotate this key" costs a person minutes now against a loss that may never come, and a task that gives neither side cannot be judged. So the filing rules ask for four lines under `**Expected cost:**` when a task asks to rotate, revoke, purge or harden something: the chance in a year and from what, the worst loss and what caps it, whether it would be noticed, and what acting now costs against acting only if it happens. The lint reports a body without them (`expected-cost-missing`, `openloops.security_chore`).

- **Always a warning.** The two errors do not cost the same: a missed chore costs a person a question, and a refused filing could lose a real exposure. So the finding never stops a filing, the lines themselves are never read as steps (a billing page named in one is no browser step), no repair writes them, and one line answers a false alarm (`**Expected cost:** none: <reason>`).
- **Only that the lines are there is checked**, not that the numbers are right: they are estimates, and the person reading them judges.
- **It is about the person's time, not about protection.** A secret that was public, or was used by somebody nobody recognises, is revoked whatever the numbers. Otherwise, when the loss is capped, noticeable, undoable and only the person's own, a low expected cost is a reason to recommend waiting, never a reason to weaken, skip or delay a protection, or to keep quiet about an exposure.
- Known limit: the verbs and their objects are a word list (`CHORES`). An ask in other words ("make sure the old keys are deleted") is not reported.
