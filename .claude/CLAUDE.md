# openloops

Finds "open loops" between you and your coding agents — what they left open, what
they need from you, what is no longer blocked — by reading Claude Code transcripts
and GitHub `manual-task` issues. Read-only: never closes, reopens, relabels or
comments on anything. No local database; the transcript/label/dependency edge *are*
the records.

## Module map (`openloops/`)

- `base.py` — shared data types (`Session`, digest record). No I/O, no judgement.
- `transcripts.py` — `ClaudeCodeTranscripts`, the default `transcript_source`: reads
  `~/.claude/projects/<cwd>/<session-uuid>.jsonl`.
- `_classify.py` — the only judgement made: did a session's own last turn *say* it
  was finished? Never inferred from whether a process is still running.
- `digest.py` — renders one session into one dated markdown digest.
- `store.py` — where digests live (`~/.local/share/openloops/digests/`, a
  `MutableMapping[str, str]`) and the separate change-detection cache.
- `egress.py` — the choke point: strips home paths/secrets before a digest leaves
  the machine (digest stores can be git-synced/shared).
- `_sync.py` — `sync()`: the incremental pass; `transcript_source=` and
  `digests_store=` are its two keyword seams, both defaulting to something that
  works with zero config.
- `exchanges.py` — `exchanges()`: each prompt of a transcript paired with its turn's reply
  (origin: typed, another session, tooling) and `question_sentences()`; pure, no model. Not in
  `tools.py`: consumers import it. Its `Exchange` fields are a contract (crowsnest reads them).
- `asks.py` — questions and asks as kept loops (#386, ADR-025): the `Ask` record (`asked_by` person|session, `kind`, `state` open/unread, resolved answered/filed/dropped/withdrawn, `severity` `review`, below escalations), `from_register_row` (crowsnest's questions register, read through `crowsnest questions --json`, never copied), `ledger_asks` (a ledger's `open questions` field only: "none", headings and labels are not asks), `transcript_ask`/`reply_asks` (the last turn's last paragraph, when the person has not typed since), `said_epoch` (a bare date is a time), `merge` (kept until resolved, no age-out; an unread scope withdraws nothing), `rank`, `refresh` (seams `store=`, `questions=`, `ledgers=`, `transcripts=`, `filed=`). `tools.asks(refresh=False)` reads only the kept records; `ol asks [--refresh]`, `ol asks-drop ID`.
- `session_page.py` — `session_page()` (pure: records → one script-free HTML page, anchors `t-<prompt id>`, credentials withheld and counted, size bound around `focus`) and `turn_anchor()` (ADR-016); `ol page`/`tools.page` do the file reading and writing. A rendered page is private data: never a fixture or example.
- `obligations.py` — `owed()`: manual-task issues filed across the fleet, re-checked
  against current GitHub state before being shown; `not_runnable()` (#347): why `ol runbook-issue`
  would refuse the command a body hands out (no block, a placeholder, a refused step), shown in `ol owed` and as task-lint's `not-runnable`. Each row also carries `voice_fields()`: the body's Ask, Recommendation and Default if no answer, its task labels, and `by_ear` (a decision with a recommendation and nothing to read, run or type).
- `blockers.py` — the other open-loop kind: a fix filed in repo Y for a problem
  found in repo X, where X is never told when Y ships.
- `dashboard.py` — `render_dashboard()`: one self-contained static HTML page from
  `owed()`/`blocked()`/`ls()` — no script, no network call.
- `tasks.py` — the phone board's read side: the `Task` record schema (SSOT; it carries `manual_task`, `confidence`, `impact` and `task_labels` read from the body by `task_body`),
  `gather()` (multi-owner `gh search`, no 50 cap, exclusions), `heuristic_classify()`
  (no model; `classifier=` seam), `merge_records()` for classifier-brief records.
- `facets.py` — the board's facet families as data (`FAMILIES`) and `task_facets()`: presence, ready, where, risk, touches, org, time, each derived from the task (its command through `command_risk`, its `blocked_by`, org, minutes); ADR-019. Pure.
- `board.py` — `build_board()`: tasks.json, runs.json (run specs are data:
  `openloops/data/board/runs.json`), board.json, and the page template shipped in
  `openloops/data/board/`. The write side is the `openloops-phone-board` skill (ADR-008).
- The board's Pile tab (#268, ADR-022): `board.pile_records`/`write_pile` make `pile.json` (open captures, scrubbed, credential-like items left out, a `copy` text each); `refresh_board(pile=)` (scope, off by default; `ol board-refresh WORK --pile on`) writes it on every run and empties it when turned off; the page shows the tab while the pile is on (`pile.json` has a `repo`) or has items; Copy is each row's main action, and since slice 3 (ADR-023) Capture, Edit, Drop and Delete with Undo write one outbox event each (`pile_events`).
- `board_store.py` — the board store API's rules over any MutableMapping (roles,
  immutable events, newest-wins drafts); no network. `board_server.py` — optional
  FastAPI app (`openloops[server]`) wrapping it; nothing else imports it (ADR-009).
- `loops.py` — the `Loop` record (one commitment: A2A `state`, GTD `list`, `remind_at`/`due`, provenance, append-only log) and the pure `evaluate(loops, now)` → actions (ADR-013), including `rearm` (#389: a fired, open loop comes back the next morning under the `Rearm` policy, a cap per loop and a budget per morning; `fired_at`, `rearms`). No I/O.
- `method.py` — the organising-method seam (ADR-017): the `Method` protocol (places, inbox, default_place, questions, criteria; clarify, organise, review, engage) and the method-neutral rules: `organise()` (acceptance, re-scheduling, the log), `capture()`, `check_place()`, `describe()`. No I/O.
- `gtd.py` — `GTD`, the default and only method: GTD's decision tree, lists, weekly review as exceptions, four-criteria engage. Pure.
- `remind.py` — the reminder runner, imported by nothing in the core (a hidden loop's push says only what `public_push` gives: its GTD list, a short id and `open_url`, a link to the loop behind sign-in; a `deliver` that takes `public=` gets it): `remind`/`done`/`snooze`/`until_done`/`tick` (a `repeat` loop re-arms after each push until done or its `done_when` issue closes); another channel by `module:factory` (`OPENLOOPS_REMIND_DELIVER` or `remind.deliver` in the settings file), and its `replies()` (Done/Snooze/Drop tapped on a push) applied first in each tick over three seams (`store=` JSON files under `~/.local/share/openloops/loops/`, `deliver=` correspond's ntfy with scheduled delivery and cancel, `settings=` from env). The `openloops[remind]` extra.
- `pile.py` — the capture pile (GTD In list as issues in a private repo): `items`/`show`
  (read; each item counts its `returns`, #361: `returned_comment`/`returns_of`, a marked comment per later capture that asked for the same thing; `ol pile --sort returns`), `propose` (heuristic, `proposer=` seam), `plan` (the signed steps for one
  decision, as data: the caller writes, ADR-014; kind `repeat --of` records the return on the earlier item, or on a loop through `remind.returned`/`ol loop-returned`, whose log counts it for `ol loops --sort returns`), `signed`, `migrate_status_plan` (the steps that give items handed off before #169 the native `In progress` status, #224; the caller writes), `nudge` (one pending reminder
  loop while items are stale; never touches an item).
- `capture.py` — the capture inbox's ways in (#268, ADR-022; source `board` since ADR-023): `capture_step` (one `create_issue` step on the pile, its body ending in a hidden `openloops-capture` key), `split_notes`/`import_plan`/`without` (a notes file's items, split on `—`-only lines), `import_notes` (the one I/O path, over a `NotesSource` seam, `FileNotes` by default: plan by default; `remove_captured` removes only items read back from an open pile issue, only if the source is unchanged, backup kept 0600; credential-like items held), `dispatch_text` (paste-ready text for a session). `ol pile-capture`, `ol pile-import`, `ol pile-copy`; `pile_import` is CLI-only (it reads a local file).
- `pile_events.py` — the board's Pile-tab writes (#268 slice 3, ADR-023): `event_plan` (one outbox event → `plan`/`already`/`retry`/`refused` and the steps: `pile_capture` a `create_issue` with the capture key, `pile_edit` a signed comment keeping the old words then an `edit`, `pile_drop` `pile.plan(kind="drop")`, `pile_delete` a close as not planned, `undo` a `reopen` only when the target's receiver-written receipt says this board closed that item), `store_text` (the receiver's sanitising of store text). The item must be on the board's `pile.json` and the issue still open on the pile; every comment ends with the event's `ptb:` marker. `ol pile-event-plan`, run by the receiver (`references/receiver.md` §2b); writes nothing.
- `task_body.py` — a `manual-task` body as a record (`parse_task_body`: Ask, Verify, Options, Recommendation, Confidence, Impact, Command, Risk, Browser prompt ...) and `labels_of` (ADR-015 §7: `do/decide`, `do/run`, `do/hands`, `do/browse`, `needs/secret`, `needs/money`, `irreversible`; `LABEL_DESCRIPTIONS`). Pure; `closer.repair_body` (`ol task-lint REF --fix`, run by the filing block) makes the issue's labels mirror the body. `do/run`/`do/hands` are the board's "You needed" facet (`unattended`/`attended`), from the same rule.
- `block_nudge.py` — `nudge()`: one count-only daily reminder loop while an open manual task blocks an open issue (ADR-015 §5; `ol blocking-nudge`), the pile nudge's pattern over `blockers.blocked_edges` and `owed()`. Imported by nothing in the core.
- `unblocks.py` — `unblocks()`: what closing a manual task frees up, as data (ADR-015 §5; `ol unblocks`, and `ol done` prints it after a close): the open issues it blocked (GitHub's `dependencies/blocking` edges, else the body's `**Blocks:**` line), whether each is now free of other blockers, the open loops whose `done_when.issue` is the task. Reads only; imported by nothing in the core.
- `task_do.py` — `do_task()`: `ol do owner/repo/N -- COMMAND` (ADR-015 §2-3): a one-step run plan with no approval file (the person typing it is the approval). `closer.report` first as `check-only` (closed, refused or already passing: nothing runs), `risk_floor` as the default `check=`, a local receipt before the command (start time, command hash; a killed run reads as `stalled`), `runbook_run.run_task` on the person's own terminal, then `closer.report` as `done` after exit 0. Imported by nothing in the core.
- `checks.py` — 'check it' on an owed task (#257, ADR-021), pure: `VERDICTS` (still-needed, done, not-needed, needs-edit, unclear; the last three are proposals only), the `<!-- openloops-check {...} -->` marker and `parse_marker`, `read_checks` (the person's own `Checked` comments only, a login required, timed by GitHub's `created_at`), `newest`, `describe` ("last checked 2 h ago: still needed"), `check_brief` (the fixed text an agent is handed: names the issue only). The writer is `closer.record_check` (`ol check-record`); `ol check-brief`, `ol last-check` read. `read_checks` reaches `gh` through a `gh=` seam.
- `claims.py` — who holds an issue (crowsnest's claim comments, read only): `parse_body`/`claims_in`/`holders` (taken from crowsnest's `ghclaims`, which imports nothing from it) and `in_flight()`, the GitHub half of "in flight" (#167; `ol in-flight`, `ol dashboard --claimed`): the issues claimed `In progress` across the owners, each with its holder from the claim comment (your own login's only) and the stale ones named (no live claim, no activity for 14 days). One GraphQL search per owner, comments included.
- `vetoes.py` — `veto_counts()` (#358, ADR-010): over a window, each `agent-decided` issue the owner's login opened is kept or vetoed (a receiver comment by your own login ending in its `ptb:` marker: the header's Keep/Veto or "Kept/Vetoed by the owner." outside the quoted note; newest wins, a newer "Retracted by the owner" cancels), `hand` (your login commented without the marker: read it), closed with no answer, or unanswered, and the veto rate; one GraphQL search per owner. `ol vetoes`, `tools.vetoes`. Reads only.
- `vacuous.py` — `cannot_fail(command, ref=)` (#400): a Verify check whose exit status says nothing (a reporter such as `df`/`echo`, a pipeline ending in a filter such as `head`/`wc`/`jq` without `-e`, an `|| true` fallback, a grep over the issue's own text: error; `grep -q allowed`, a device listing that shows simulators: warning). Pure, data-driven (`REPORTERS`, `FILTERS`, `BOTH_ANSWER_WORDS`, `STAND_INS`). Read by `task_lint` (`vacuous-verify`), `obligations.owed` (`?`, seam `vacuity=`), `closer.report` (never closes on one: `no-check`, "left open: the check cannot fail") and `runbook_run.run_task` (does not skip the command).
- `command_risk.py` — `risk_floor` (deterministic levels run/show/discuss/refuse, read from a command's text) and `HANDS` (what needs the owner at a terminal): ADR-015 §3's `check=` default. Pure.
- `read_allowlist.py` — the one list of programs known to only read (#289): `READ_PROGRAMS`, `SYSTEM_READS`, and `READ_FORMS` (the forms in which a program that also writes only reads: the fleet CLIs' listing verbs, `ruff check`, `launchctl list`...), with `reads_by_allowlist`. Read by `command_risk.risk_floor` and by the write guard, whose default `predicate_safety.UNKNOWN_PROGRAM` is `"allowlist"` since #289 (`unknown_program="read"` is the open world). Pure.
- `isolation.py` — python isolation for checks (#320): `python_shims` writes one script per python on `PATH` that adds `-I` for `-c`/`-m`/stdin code (a script keeps its folder), `isolated_env` puts them first; `obligations.shell_predicate(isolate_python=True)` uses it. The guard refuses the ways around it (a python by path, under `sudo`/`env -i`/`exec -c`/`command -p`...) unless they carry `-I`, and reads that print a secret (`predicate_safety.SECRET_PRINTERS`).
- `inline_code.py` — the write guard's inline interpreter code (#281): `INLINE_FORMS` (which programs take code on their command line, and how; all refused), `python_options_effect` (`-i`, dotted `-W`, `-X`), and `python_reads` (the one form read: `python -c` code whose syntax tree uses only `MODULE_ATTRS`, `SAFE_BUILTINS`, `SAFE_METHODS`, `open` in a read mode). Pure; `predicate_safety._inline_code_effect` wires it in.
- `runners.py` — the write guard's environment and tool runners (#283): `RUNNERS` (pyenv and its clones, asdf, mise, conda/mamba/micromamba, pixi, hatch, pipenv, rye, direnv, nix, bundle, rustup, tox, nox...), each default-deny with its `reads` and `sole` forms; `judge()` hands the command of `pyenv exec` / `asdf exec` / `conda run -n` back to be judged. Their own variables (`PYENV_ROOT`, `CONDA_EXE`...) are in `RUNS_PROGRAM_ENV`. Pure.
- `command_syntax.py` — `unknown_flags`: each long flag a command passes that its program's `--help` does not list (asked in the step's folder; never runs a script that would ignore `--help`). `ol runbook-save` refuses a plan with one; `ol runbook-check` reports them as `syntax`.
- `runbook.py` — run plans (ADR-018), the pure part: the `Plan`/`Step` record, `parse_ref` (the one issue-id grammar), `plan_hash` (what an approval binds to), `validate`, `counts`, `split` (an unattended half and a terminal half, ADR-019). No I/O. (`command_blocks`, an issue's shell blocks, lives in `obligations.py` beside `parse_verify`.)
- `sweep_close.py` — the sweep when nobody reported (ADR-015 §6, #82; `ol sweep-close [--close] [--recheck]`): `sweep_and_close()` re-checks every open task through `owed()`, keeps one record per task bound to its check's hash (`observations_store`, `<data dir>/observations/`, one pass at a time under a lock), and `decide()` (pure) closes through `closer.report` only when an agent filed it (`agent_filed`: the marker alone on the last line), its check failed since filing, then passed from a first pass to a latest one `DFLT_MIN_GAP` apart with no fail or unknown between; otherwise "looks done" (the writer is asked as a dry run without `--close`). `recheck_closed` lists tasks closed as completed in the last week whose check fails now. Imported by nothing in the core.
- `closer.py` — **the one module that writes to GitHub** (ADR-015 §4): one comment, close, the `attempted` label; `repair_body` (ADR-024, `ol task-lint REF --fix`: the body becomes `task_lint.repair_task`'s output and nothing else, additive, idempotent, no comment, no text from the caller; then the task labels are synced to the body); `record_check` (ADR-021: one verdict comment, never a close or an edit); `icebox_issue` (ADR-027: the `icebox` label and one dated marker comment, or a thaw; any open issue in a trusted unshared repo); `record_decisions` (#112, `ol decide-record ITEMS --batch NAME`: one comment per accepted decision, once per batch marker, on any open issue in a trusted unshared repo, public text scrubbed); and `task_done` (`ol done owner/repo#N`: check first, then close or `attempted`); only on an open `manual-task` issue the owner filed, in a trusted owner's repo (`closer.owners` in `~/.config/openloops/config.json`, `close_settings()`; unset: the login) that has no outside collaborators (unless in `closer.shared_repos`), after a passing read-only check. Imported by nothing in the core.
- `runbook_issue.py` — `ol runbook-issue REF`: one manual-task issue to a reviewed, saved plan with no agent between (ADR-018 amendment): `plan_from_issue` (one step per `bash` block, the Verify line as every step's check), `gather_facts`, `apply_review` (only raises), `claude_reviewer` (the shipped risk-reviewer as `claude -p`, no tools: the one model call, only when the owner runs it). Imported by nothing in the core.
- `plan_page.py` — `ol runbook-issue --page` (#254): `plan_page()` (pure: a plan row, single or batch, to one script-free page, CSP `default-src 'none'`, everything escaped), `write_plan_page` (0600 under `~/.local/share/openloops/plan-pages/`, never through a link), `can_open_browser` (not over SSH, not on Linux without a display). `plan_page(row, answer_action=...)` adds Approve and Decline for the live page. Design brief: `docs/DESIGN.md`.
- `plan_approval.py` — the live page's answer (#254, option C): `ApprovalServer` (127.0.0.1 only, a 256-bit one-time token in every path, `Host`/`Origin`/`Sec-Fetch-Site` checked, the form must carry the plan's full hash, GET changes nothing, first answer wins, then it stops) and `confirm_on_page` (the `confirm=` strategy of `ol runbook-issue --page`: the page's answer or a yes typed in the terminal, whichever comes first; none within the timeout declines). Opens a loopback socket; imported only by `__main__` for `--page` at a POSIX terminal.
- `runbook_run.py` — the run-plan executor (`ol runbook-run`): approvals by hash, `run_task` (check first, then run: `ol do` reuses it), `run_plan` (at a terminal: `say` each step and its result, `ask` before going on past a failure; a step needing his hands runs on his own terminal, no pty, no time limit, Ctrl-C stops the run), `plans` (what waits for the owner); no model. Imported by nothing in the core; `tools.py` loads it lazily.
- `task_lint.py` — the manual-task body validator (ADR-024), pure: `Finding`, `check_task(body, ref=, labels=)` (Verify missing/refused/prose-only, Run line (also for a task done by hand with a Verify command: `obligations.done_by_hand`, planned as one `HAND_STEP` that waits for Enter), `fence-untagged` (a command in a fence with no language, tagged `bash` by the repair), inline command, Browser prompt missing/unsafe, marker last, labels), `repair_task` (only `auto` repairs: Run line, marker, stop rules, a drafted Browser prompt from the issue's own steps; additive, idempotent), `browser_steps`, `browser_prompt_draft`. `obligations.lint_task` and `tools.lint_body` delegate to it; `ol task-lint REF | --body-file F | --all [--fix]` (exit 1 on an error finding), `tools.task_lint`/`task_lint_all` read only.
- `needs_me.py` — `needs_me()` (#387, ADR-026): one ranked list over sources behind a `sources=` seam (`loop_rows`, `task_rows`, `pile_rows`, `ask_rows`, each pure; the defaults read the loops store, the board's `tasks.json` and `pile.json`, and `tools.asks` when present), `rank()` (tiers, then severity, then the oldest; an issue named twice kept once), `coming_rows()` (reminders due within 36 h, not counted, so the board's `#needs?loop=ID` finds the loop a hidden push opens), `write_board()` (the board's `needs-me.json`, scrubbed row by row), `review_packet()`. `ol needs-me [--write-board]`.
- `icebox.py` — the icebox (ADR-027), pure apart from two `gh=` reads: `ICEBOX_LABEL`, `is_iceboxed` (the filter `owed()` and `tasks.gather` apply to the labels each search returns), `parse_until` (a date or `90d`/`6w`/`3m`/`1y`; default 90 days), the `<!-- openloops-icebox {...} -->` marker (`marker`/`parse_marker`, the person's own comments only, newest wins), `read_marks` (comment order), `iceboxed()` (every iceboxed issue with its date, `due` and `marked`; exclusions and a cut-short search said). The writer is `closer.icebox_issue`; `remind.follow_issue` moves the tied reminders; `tools.icebox`/`tools.thaw` do both (not in the dispatch list); `needs_me.icebox_rows` brings due ones into the weekly review. `ol icebox REF --until --why`, `ol thaw REF`, `ol iceboxed [--due]`.
- `weekly_review.py` — `deliver_review()` (#387): the weekly packet kept under `reviews/`, written to the board, published through the settings file's `review.publish` command, and announced by one reminder loop per ISO week; `render_html()` (pure, script-free). `ol weekly-review --deliver`. Imported by nothing in the core.
- `tools.py` — **the single surface all dispatch goes through** (CLI today, MCP/HTTP
  later): plain functions taking/returning flat JSON-ready dicts — `sync`, `ls`,
  `show`, `status`, `owed`, `blocked`, `dashboard`, `published`, `board_*`, `remind`, `loops`, `done`, `snooze`, `remind_tick`, `runbook_*`, `method`, `clarify`, `organise`, `capture`, `cancel`, `review`, `engage`, `pile*`.
- `board_refresh.py` — `enrich_board()` (`ol board-enrich`, #388: fold classifier-brief records into the live board, drop the folded ids from `new-items.json`, rebuild and publish; no sweep) and `refresh_board()`: the model-free board rebuild on a timer (ADR-012; `ol board-refresh`, `ol install-refresh-job`). `merge_refresh()` is the pure merge; the scope and the last-published hash live in `WORK/refresh.json`.
- `job.py` — the periodic-job (launchd `StartInterval`) design: no daemon, ADR-006; also the board-receiver job (ADR-011).
- `receiver_tick.py` — run by that job, nothing imports it: a no-model check of the
  board store (HTTP), then `exec` of `claude -p` only if work is pending; it also moves a board run-plan request's receipt to ready/approved/ran from this machine's plans (`plan_receipts`). The one module
  that reaches the network.
- `skills.py` — the agent-facing surface: `ol install-skills` symlinks the shipped
  skills/subagent (`openloops/data/skills/`, `openloops/data/agents/`) into
  `~/.claude`.
- `__main__.py` — `ol` CLI entry point (`openloops.__main__:main`).

## Tests & lint

```bash
uv venv .venv && uv pip install -e . pytest ruff
.venv/bin/pytest --doctest-modules   # tests/ + doctests in openloops/; CI passes --doctest-modules, plain pytest skips the doctests
.venv/bin/ruff check .
```
**In a worktree** (`~/worktrees/...`), the session's `VIRTUAL_ENV` and the fleet's `UV_CONSTRAINT` both point at the main checkout, so the line above installs the worktree into the main checkout's `.venv` (every `ol` then runs the worktree's code). Use `env -u VIRTUAL_ENV UV_CONSTRAINT= uv pip install --python .venv/bin/python -e . pytest ruff` there.

Or `wads ci-local` for the full matrix (Python 3.10 + 3.12, per `[tool.wads.ci]`).

**Gotcha:** `tests/test_sync.py::test_an_unreadable_transcript_is_reported_not_swallowed`
fails when run as root — it `chmod`s a file to simulate an unreadable transcript, and
root ignores file-mode permissions. Not a regression; run as a non-root user to see it
pass, or ignore that one failure in a root sandbox.

## Invariants

- **A digest says what a session said, dated — never what is true now** (ADR-005).
  Nothing here re-checks a digest's own content against the world after writing it.
- Never calls a model, never reaches the network, needs no account (import-time or
  run-time) — reads files already on disk, writes files the user already owns. The
  exceptions: `receiver_tick.py` (ADR-011), which nothing imports; `remind.py` (ADR-013),
  which writes the loops store and reaches ntfy through correspond, imported by nothing in the core; the `gh` reads of
  `obligations`/`tasks.gather`; and `board_refresh`'s optional `scp` publish to a host
  the owner names (`--publish-to host:dir`, ADR-012); and the run plans (ADR-018):
  `runbook_run.py` runs owner-approved commands, `plan_approval.py` listens on 127.0.0.1 for one answer while `ol runbook-issue --page` waits, `runbook_issue.py` asks the reviewer model when the owner runs `ol runbook-issue`, and `closer.py` (ADR-015 §4) is the
  only module that writes to GitHub. Neither is imported by the core.
- **What runs is what was approved**: a run plan's approval binds to `plan_hash`; the
  floor (`risk_floor`) is recomputed at run time and only ever raised by a reviewer.
- `openloops/data/skills/` and `openloops/data/agents/` are markdown shipped inside
  the wheel; `tests/test_skills.py` builds a wheel and checks they're actually in it.

## Docs & skills

- ADRs: `docs/adr/001`–`027` (naming, release scope, public/private boundary, loop
  state vs process state, the digest-dated rule, periodic-job design, the two seams,
  board write side in a skill, self-hosted board store, agents decide what is reversible and clearly recommended, the board receiver as a periodic job, the board rebuild as a free timer job, loops and reminders a channel holds, the pile: openloops reads and plans, the caller writes; 017: the organising method is a seam, GTD the only method; 018: run plans, approved once by hash, run by code; 020: an issue can close on the owner's spoken word; 021: a check of an owed task is a dated verdict comment; 022: the capture inbox is the pile, a notes file empties into it in two passes; 023: the phone board writes the pile, one outbox event to one signed pile plan; 024: a manual task's body can be repaired, the lint decides and closer writes; 025: questions and asks are kept loops, crowsnest's register read through a seam; 026: what needs me is one ranked list over sources, and the weekly review a packet built on a schedule; 027: the icebox keeps an issue open, labelled `icebox` with a revisit date, out of the lists until the weekly review brings it back). Research behind 013/017: `docs/research/`. ADR-015 is accepted (2026-11-30; a manual task can close itself): its writer `closer.py` is built; `ol do`, the labels and the board buttons are its epic's sub-issues. ADR-016 is accepted and built (a session can be rendered as a private page: the `Exchange` facts, `session_page`, `ol page`).
- Shipped skills/subagent: `.claude/skills/openloops`, `.claude/skills/openloops-needs-human`,
  `.claude/skills/openloops-phone-board`, `.claude/skills/openloops-remind`, `.claude/skills/openloops-pile` (triage of the owner's capture pile into loops, ideas and issues), `.claude/skills/openloops-runbook` (run plans: plan, approve once, `ol runbook-run`),
  `.claude/agents/openloops-sweep.md` (also documented via `openloops-sweep` skill),
  `.claude/agents/openloops-risk-reviewer.md` (the run plan's independent second opinion).

## Dependents

`astern`, `crowsnest` import this package (per fleet dependency graph) — check their
tests before changing `tools.py`'s function signatures or return shapes.
