# Changelog

All notable changes to this project are documented in this file.

The format is inspired by [Keep a Changelog](https://keepachangelog.com/); each section
corresponds to a git version tag (which is also the release published to PyPI).

## [Unreleased]

### Added

- `ol needs-me` ranks by what is lost if a thing is never done, not by urgency alone. A task whose body says `**Impact:** costly` or `irreversible` stands above the others of its kind, and says "costly to leave", until a triage judges its importance; one that a triage judged important stands there too, and says so (#600, ADR-026).
- `ol to-try`: what was built for you and not tried yet, each with what it is, how to try it and how to switch it off. It is a list of its own, in none of those of what is owed, and it never reminds. An item is marked tried by itself once you use its feature, where a source of usage events is set (`to_try.usage` in the settings file); an agent's use does not count. `ol to-try-add` and `ol to-try-import` put items on it, `ol tried`, `ol to-try-drop` and `ol to-try-back` are for doing it by hand (ADR-034).
- `--by-id` on `ol tried`, `ol to-try-drop` and `ol to-try-back`: REF is an id and nothing else, for a program that must never guess which item was meant.
- `ol task-lint` warns (`expected-cost-missing`) when a task asks a person to rotate, revoke, purge or harden something and does not say what is at stake: the chance in a year, the worst loss and its cap, whether it would be noticed, and what acting now costs against later. It never refuses a filing; `**Expected cost:** none: <reason>` answers it in one line. The filing rules (`openloops-needs-human`) say when such a chore is worth asking for at all.
- `ol triage owner/repo#N` tells what was judged of one item: each value with its reason, the pass, the date and the version of the rule, and which no longer count. The board's card shows it too, folded (ADR-033).
- `triage.copy` in the settings file: a command that is given the triage record, at most once a day and only when it changed, by the hourly `ol needs-me --write-board`. For a second machine that reads it.
- `ol triage-import` ends with an error when its input is empty.
- `exchanges()` gives each text of a turn its record's id and its time (`text_uuids`, `text_times`, beside `texts`), so that a reader can point at what a session said in the middle of a turn.
- `ol needs-me` leaves out what a triage settled (for agents, to close, your own steps that can wait) and says how many; `--all` lists it too. What was judged urgent comes right after what is past due. The GitHub reading behind it is used for six hours at most; after that, or when it failed, the list is whole and says why. The board and the weekly review follow (ADR-033).
- A close by voice (`ol close-issue`) is not an answer. Its comment opens by saying whose words follow, quotes them, and ends with a hidden marker (`word_close.is_word_close`); on an issue that asks for a decision it says that the question was not answered. `ol blocked`, `ol unblocks` and `ol runbook-issue` do not call work free that waited on such a decision, until the label `closed-by-voice` is taken off. The label `closed-by-voice` goes on first, and without it nothing is closed; `ol voice-log` shows which ones asked for an answer, and says so when its list may lack some (ADR-020, #577).
- `ol triage`: a triage that remembers. It shows what nobody has judged yet, or what changed since, per dimension, and where the judged items go: to you, to be closed, to your own steps, to agents. `ol triage-batches` writes only what is left as files for readers, `ol triage-import` keeps their answers, `ol triage-export` carries the record to another machine. The dimensions and the rule are data (ADR-033).
- A saved plan does not run once a command or a Verify line was changed in an issue it still has to do, in the body or by a later comment that carries a shell block or a Verify line: the whole plan stops, before its first step or half way, names the issue and gives the line for a fresh plan. An issue that cannot be read is asked about, and with nobody to ask the plan stops. `ol runbook-approve` says it too (#569).
- `ol runbook-read REF...`: the text of issues for an agent to write a run plan from, with the `taken` its plan keeps. `ol runbook-save` refuses a plan when the body of an issue was edited since, and warns of a plan that does not say what it read. A run asks the owner about either, and stops when a shell block or the Verify line of the body was changed (#569).
- `ol runbook-issue` refuses an issue when a comment gives a Verify line its body does not, or was edited since to give a command, as it does for a new comment with a command (#569).
- `ol runbook-issue` with several issues: leave whole tasks out and approve the rest. Tick them on the page, or type `leave out 12 34 because WHY` at the question. What stays is a plan of its own, with its own hash; the tasks left out stay open, and the next batch says when and why. One yes ends the choice: of a batch and the parts cut from it, only one is approved and run. Each task has a prompt to copy, to ask an agent about it (#550).
- The Pile page searches its items by words and numbers, copies one with a tap on its closed card and all that are shown with "Copy all (4)", and a selection names the picks the search hides (#536).
- The phone board says what became of an answer handed to a session: taken, done, declined with the reason, or no answer after an hour. A session that declines is followed by a new one; work that came back is in To do again, with "Give it to a new agent". A session whose ledger says done is never chosen, and a worker can see the tap itself with `ol board-event`, which only reads. New commands: `ol handover-worker`, `ol handover-asked`, `ol handover-say`, `ol board-event` (#546).
- The phone board's sheets hold the page behind them still and close on a swipe down (#466), through the vendored `sheetgrab`; a press beside the selection's question cancels it.
- The phone board's Pile tab is a link to the Pile page, with its count; the board no longer lists the captures itself (#463).
- The phone board's selection has a More menu: Have an agent do it and Done & close issues over the picks, each asked first with its count, and, with one task picked, that task's own actions (#373).
- The phone board keeps the focus on the control that asked when a question or the filter sheet closes, in Safari too (#446).
- `ol browser-ask` and `tools.browser_ask` — does a text (a reply, a comment, an issue, a page, a note) hand a person steps in a browser with no prompt to paste into a browsing agent? One detector for every surface; `ol task-lint` uses it too, as a warning. `ol browser-prompt` writes the prompt from the one template (ADR-029).
- `openloops.published()` and `ol published` — recently published annals documents per session (#22). Read through one seam, `source=`; without annals on PATH the report says `listed=False` instead of listing nothing.
- `openloops.owed()` and `ol owed` — the obligation reader. Lists the open
  `manual-task` issues across the owners you configured, runs the `**Verify:**` shell
  predicate each issue body carries, and reports **three** states: `open` (no predicate,
  or it returned non-zero), `discharged` (it returned `0` — the ask is done and the
  issue is merely still open) and `unknown`/`?` (nothing could be checked). `unknown`
  never collapses into either of the others, and a listing that failed prints `?` rather
  than a count: a surface that says "nothing owed" because it could not check is the
  failure this exists to prevent.
- Two more seams on the established pattern, each defaulting to a real implementation:
  `issues_source=` (a `gh search issues` call, behind the package's single shell-out)
  and `run_predicate=` (a subshell with an explicit timeout). With both injected the
  reader needs no network and no `gh`, which is how its tests run.
- A stated trust boundary, because evaluating a predicate executes text from a GitHub
  issue: predicates run only for `trusted_owners` (defaulting to the owners searched),
  the command is always printed next to its verdict, `--no-verify` lists without
  executing anything, and every evaluation is time-bounded.
- `OPENLOOPS_OWNERS` — comma- or space-separated owners to search. Without it the
  authenticated `gh` login is used, and whichever it was is reported on every result.
- `openloops.dashboard.CSS` and `openloops.dashboard.Sanitizer` are public names, for
  sibling renderers that want to look like the board and scrub their input the same way.
  `_CSS` and `_Sanitizer` remain bound to the same objects for one release.
- `openloops.dashboard.register` and `openloops.dashboard.rail` are public too — the
  markup the stylesheet above dresses, so a sibling renderer builds a register and a
  row's rail with the same function rather than a copy that drifts when a class name
  changes here. `register` gained `folds=`/`start_open=` (the `<details>` head a page
  that collapses its bands needs) and both gained an `extra=` slot for markup this page
  has no equivalent of; every default reproduces what `ol dashboard` already rendered,
  byte for byte. Neither escapes anything — every argument is markup, and a caller that
  did not write it puts it through `Sanitizer` first. No `_register`/`_rail` alias is
  kept: unlike `CSS` and `Sanitizer` they were never imported anywhere.

### Fixed

- `ol weekly-review` brings back the icebox issues whose date has come, as ADR-027 says: the command never asked the icebox.
- `ol needs-me`: a task past its own due date is listed as past due.
- `ol triage`: an issue taken out of the icebox is judged again.
- The phone board: Done on a task in a repository the closer may not write to no longer shows an internal sentence. The card asks "Others may see this repository. Close the issue?", before anything is sent where the board knows it, and a second tap closes the issue. The usual other refusals are said in plain words, and a close, an answer or a run that failed for good leaves the task as it was, with what was written in it (#546).
- The phone board: a card whose note was sent says that the note goes on the issue and that no agent acts on it, with "Have an agent do it" beside it. An agent asked from there, from More or from a selection is pointed at the note on the issue (#546).
- The Pile page: an address of an item that is not in the list says so, with its issue on GitHub, and a list that changes while a finger is down waits for the tap. The board reads its count again when it is shown again, and shows no link where the server has no Pile page (`mk_app(pile_page=False)`). `ol board-refresh` says when the pile is on for an Artifact board, which has no page for it, and a pile turned off there no longer reads as an empty one in `ol needs-me` (#536).
- The phone board: the Run view's order menu fits a phone, the filter panel of a wide window stays when nothing matches, and the search field's words are never cut (#541).
- A Verify field whose second command follows an "if it fails" in mid-sentence, or that must hold after one, is read as two commands, so a task no longer closes on half of its check (#525, #539).
- The phone board: Back closes the Run view's sheets and stays there, a task just answered no longer reads "To do" for a moment, a long sheet keeps its title and ✕, and unticked boxes are empty in the dark theme (#535).
- `ol needs-me` names the draft records correspond could not read (#526), and says no more than the ledger knows about whose move an ask is, whom the work is for and how long it has waited (#528).
- The path scrubber leaves a command's `--root` and `--root-dir` options alone, so a filed command still runs; an encoded home path with anything after it is rewritten as before (#482).
- On macOS, a command of the settings file that runs out of time after its first process ended no longer leaves what it started running (#532).

### Changed

- `ol needs-me` shows ten rows instead of twenty; `--limit 0` still shows all.
- After a failed step, `ol runbook-run --tty` and `ol runbook-issue` go on only at an Enter or a clear yes; any other answer stops the run. When a step still to come cannot be undone, or needed a yes by name, only a typed `go` goes on (#552).
- `ol` drops what was typed before one of its questions, in `ol do` and `ol runbook-issue` too; `ol runbook-run --tty` with no terminal to answer from stops at a failed step (#552).
- A batch (`ol runbook-issue A#1 B#2`, `--from-owed`) leaves out a task with a step marked `discuss`, or that cannot be undone, lists it with the reason, and names the line that runs it alone, and one line for all of them (#552, #561).
- `ol runbook-issue` marks a step whose command already succeeded for the same issue in another run: "ran before, on <day>", at the terminal and on the page. It skips nothing for it, and says so when a saved report cannot be read (#552).
- Ctrl-C at a question of `ol runbook-issue`, or while a step runs, also ends the rest of the line it stands in (`ol runbook-issue A; ol runbook-issue B`); some older shells go on to the next question (#552).
- `ol runbook-issue A#1 B#2 C#3 --each` takes the tasks one after another, each with its own plan, question and check, after one review call for all; a no goes on to the next, Ctrl-C stops, and the end is one line per task. It is the line a batch gives for the tasks it left out (#561).
- A step whose block goes on after a failed `cd`, or after a failed line the next one rests on (`git pull`, `npm ci`, `make`), is marked before the yes, with how to write it, at the terminal, on the page and in `ol runbook-check`. A batch leaves its task out; alone it runs as it stands. `ol task-lint` reports it as `goes-on`. The mark is a help and does not see everything: a block with no mark is still to be read (#551).
- A batch leaves out a task whose body names the sitting that does it (`**Part of:** owner/repo#N`), with the reason; `ol runbook-issue REF` still runs it alone (#551).
- A long run of X (`AuthKey_XXXXXXXXXX`) and an upper-case word that starts with `HER_`, `HIS_` or `THEIR_` count as placeholders in a command. A bare name such as `ACCOUNT_ID` does not, since it can be the name of a variable or a secret (#551).
- The phone board's Run view: "Select all" and the filters that are on are in sight on a phone, the filters on a row of their own in short words; the order is in the filter sheet, with a "Sort: …" pill when it is not the suggested one (#544). In the Tasks view too, a filter with many values wraps instead of running off the side.
- The README no longer says the obligation half is withheld pending a measurement. That
  measurement was cancelled; the smallest useful version shipped instead, and it names
  its own kill criterion in `openloops/obligations.py`.
- The test that forbade obligation vocabulary anywhere in the package — the mechanical
  form of that withholding — is replaced by one that checks what is still true: no
  surface exposes an operation that writes, and nothing in the package builds a
  mutating `gh` call. Nothing here closes, reopens, relabels or comments on an issue.

## [0.1.342] - 2026-12-31

- ol needs-me ranks by what is lost, not by urgency alone ([#600](https://github.com/addaix/openloops/issues/600)) ([#601](https://github.com/addaix/openloops/pull/601))

## [0.1.341] - 2026-12-31

- Phone board: what became of an answer handed to an agent ([#548](https://github.com/addaix/openloops/pull/548))

## [0.1.340] - 2026-12-31

- to-try: --by-id, so a program never marks an item it guessed ([#598](https://github.com/addaix/openloops/pull/598))

## [0.1.339] - 2026-12-31

- ol to-try: what was built for you, a list that trying clears ([#597](https://github.com/addaix/openloops/pull/597))

## [0.1.338] - 2026-12-29

- needs-human: say which good options stay open, and record the ones left out ([#595](https://github.com/addaix/openloops/pull/595))

## [0.1.337] - 2026-12-28

- A reminder moved far ahead takes its old copy back from the channel ([#592](https://github.com/addaix/openloops/pull/592))

## [0.1.336] - 2026-12-28

- A comment shows commands and notes only where nobody else reads the repository ([#591](https://github.com/addaix/openloops/pull/591))

## [0.1.335] - 2026-12-27

- A task that asks for a security chore says what is at stake ([#590](https://github.com/addaix/openloops/pull/590))

## [0.1.334] - 2026-12-27

- What a triage judged: ol triage tells it, the board's card shows it, the hourly pass copies it ([#589](https://github.com/addaix/openloops/pull/589))

## [0.1.333] - 2026-12-27

- ol needs-me leaves out what a triage settled, counts it, and shows ten rows ([#585](https://github.com/addaix/openloops/pull/585))

## [0.1.332] - 2026-12-27

- exchanges() gives each text of a turn its record's id and its time ([#586](https://github.com/addaix/openloops/pull/586))

## [0.1.331] - 2026-12-27

- A closed reminder takes its copy back from the channel ([#582](https://github.com/addaix/openloops/pull/582))

## [0.1.330] - 2026-12-27

- A triage that remembers: judgements kept per item and dimension (ADR-033) ([#579](https://github.com/addaix/openloops/pull/579))

## [0.1.329] - 2026-12-27

- ol close-issue counts everyone with access to the repository ([#581](https://github.com/addaix/openloops/pull/581))

## [0.1.328] - 2026-12-27

- A close by voice is never taken for an answer, and every one is on the list ([#584](https://github.com/addaix/openloops/pull/584))

## [0.1.327] - 2026-12-27

- Open a closed loop again: ol restore ([#580](https://github.com/addaix/openloops/pull/580))

## [0.1.326] - 2026-12-27

- Test: a tick reads the Reminders app only while there is a live receipt for a reminder in it ([#575](https://github.com/addaix/openloops/pull/575))

## [0.1.325] - 2026-12-26

- A batch leaves out what a sitting does; two more kinds of missing values are seen ([#572](https://github.com/addaix/openloops/pull/572))

## [0.1.324] - 2026-12-26

- A saved plan stops when a command in one of its issues was changed ([#571](https://github.com/addaix/openloops/pull/571))

## [0.1.323] - 2026-12-26

- Leave whole tasks out of a batch and approve the rest ([#566](https://github.com/addaix/openloops/pull/566))

## [0.1.322] - 2026-12-26

- Mark a step that goes on after a failed cd, git pull, npm ci or make ([#568](https://github.com/addaix/openloops/pull/568))

## [0.1.321] - 2026-12-26

- Run several tasks one after another, with a yes for each ([#564](https://github.com/addaix/openloops/pull/564))

## [0.1.320] - 2026-12-26

- One yes to a batch covers no step that needs a yes of its own ([#555](https://github.com/addaix/openloops/pull/555))

## [0.1.319] - 2026-12-26

- After a failed step only a clear yes goes on ([#558](https://github.com/addaix/openloops/pull/558))

## [0.1.318] - 2026-12-26

- Pile page: an address of an item not in the list says so, and the list waits for a finger ([#557](https://github.com/addaix/openloops/pull/557))

## [0.1.317] - 2026-12-26

- Phone board: a sent note says no agent acts on it, and can be given to one ([#556](https://github.com/addaix/openloops/pull/556))

## [0.1.316] - 2026-12-26

- Phone board: Done asks once where the closer may not write, then closes ([#549](https://github.com/addaix/openloops/pull/549))

## [0.1.315] - 2026-12-26

- Run view on a phone: every filter and "Select all" in sight, the order in the sheet ([#545](https://github.com/addaix/openloops/pull/545))

## [0.1.314] - 2026-12-26

- Pile page: a search, and Copy in one tap ([#547](https://github.com/addaix/openloops/pull/547))

## [0.1.313] - 2026-12-26

- The board's Pile tab is a link to the Pile page, with its count ([#537](https://github.com/addaix/openloops/pull/537))

## [0.1.312] - 2026-12-26

- Phone board: the order menu is whole, the filter panel stays, the search field's words fit ([#543](https://github.com/addaix/openloops/pull/543))

## [0.1.311] - 2026-12-26

- Verify: "if it fails" in mid-sentence no longer hides a second command ([#542](https://github.com/addaix/openloops/pull/542))

## [0.1.310] - 2026-12-26

- The phone board's six small leftovers: Back, just answered, long sheets, tick boxes ([#540](https://github.com/addaix/openloops/pull/540))

## [0.1.309] - 2026-12-26

- A second Verify command after "if it fails", unreadable drafts named, three sentences of the replies ([#538](https://github.com/addaix/openloops/pull/538))

## [0.1.308] - 2026-12-26

- The path scrubber leaves a --root option alone ([#482](https://github.com/addaix/openloops/pull/482))

## [0.1.307] - 2026-12-26

- Have an agent do it, and close issues, over the board's selection ([#373](https://github.com/addaix/openloops/issues/373)) ([#534](https://github.com/addaix/openloops/pull/534))

## [0.1.306] - 2026-12-26

- Stop what a command started on macOS too; a test's log keeps every call ([#532](https://github.com/addaix/openloops/issues/532), [#531](https://github.com/addaix/openloops/issues/531)) ([#533](https://github.com/addaix/openloops/pull/533))

## [0.1.305] - 2026-12-26

- The focus after a question or the filter sheet closes is never lost ([#446](https://github.com/addaix/openloops/issues/446)) ([#530](https://github.com/addaix/openloops/pull/530))

## [0.1.304] - 2026-12-26

- The board's sheets hold the page behind them still, and close on a swipe down ([#466](https://github.com/addaix/openloops/issues/466)) ([#529](https://github.com/addaix/openloops/pull/529))

## [0.1.303] - 2026-12-26

- Replies owed, asked for and awaited, in ol needs-me ([#447](https://github.com/addaix/openloops/issues/447)) ([#527](https://github.com/addaix/openloops/pull/527))

## [0.1.302] - 2026-12-25

- Read three rare shapes of fences and <details> as GitHub shows them ([#512](https://github.com/addaix/openloops/issues/512)) ([#524](https://github.com/addaix/openloops/pull/524))

## [0.1.301] - 2026-12-25

- Advice after a Verify command is not read as a second command ([#516](https://github.com/addaix/openloops/issues/516)) ([#523](https://github.com/addaix/openloops/pull/523))

## [0.1.300] - 2026-12-25

- A Verify check that reads comments never answers for the person ([#520](https://github.com/addaix/openloops/issues/520)) ([#521](https://github.com/addaix/openloops/pull/521))

## [0.1.299] - 2026-12-25

- A check of an issue that changed since the last one is posted the same day ([#519](https://github.com/addaix/openloops/issues/519)) ([#522](https://github.com/addaix/openloops/pull/522))

## [0.1.298] - 2026-12-25

- read_owner_checks says when each issue last changed ([#518](https://github.com/addaix/openloops/pull/518))

## [0.1.297] - 2026-12-24

- Unsent drafts that need you, in ol needs-me ([#447](https://github.com/addaix/openloops/issues/447), first source) ([#517](https://github.com/addaix/openloops/pull/517))

## [0.1.296] - 2026-12-24

- One damaged run plan, report or counter stops nothing else ([#508](https://github.com/addaix/openloops/issues/508)) ([#515](https://github.com/addaix/openloops/pull/515))

## [0.1.295] - 2026-12-24

- A Verify field with two commands is no check: neither is run ([#496](https://github.com/addaix/openloops/issues/496)) ([#513](https://github.com/addaix/openloops/pull/513))

## [0.1.294] - 2026-12-24

- What other people owe: loops from sources outside sessions and issues ([#344](https://github.com/addaix/openloops/issues/344)) ([#514](https://github.com/addaix/openloops/pull/514))

## [0.1.293] - 2026-12-24

- One reader of code fences: what GitHub shows as code is code for every reader ([#495](https://github.com/addaix/openloops/issues/495)) ([#511](https://github.com/addaix/openloops/pull/511))

## [0.1.292] - 2026-12-24

- A reminder comes back when its snooze is applied late or another's file is damaged ([#508](https://github.com/addaix/openloops/issues/508)) ([#510](https://github.com/addaix/openloops/pull/510))

## [0.1.291] - 2026-12-24

- Planning a task reads its scripts and asks only installed programs for their help ([#508](https://github.com/addaix/openloops/issues/508)) ([#509](https://github.com/addaix/openloops/pull/509))

## [0.1.290] - 2026-12-24

- Store and board server: the atomic write and the lock are dol's ([#507](https://github.com/addaix/openloops/pull/507))

## [0.1.289] - 2026-12-24

- Pile: misheard names are looked up with a command the user sets ([#490](https://github.com/addaix/openloops/issues/490)) ([#506](https://github.com/addaix/openloops/pull/506))

## [0.1.288] - 2026-12-24

- Owed rows carry the day a task is due, from its Due line ([#504](https://github.com/addaix/openloops/pull/504))

## [0.1.287] - 2026-12-24

- Board: a new capture reaches the pile within minutes, without a full refresh ([#461](https://github.com/addaix/openloops/issues/461)) ([#505](https://github.com/addaix/openloops/pull/505))

## [0.1.286] - 2026-12-24

- task-lint and placeholders: the edge cases left ([#364](https://github.com/addaix/openloops/issues/364)) ([#502](https://github.com/addaix/openloops/pull/502))

## [0.1.285] - 2026-12-24

- Board refresh: the page hash covers what the board is built from ([#445](https://github.com/addaix/openloops/issues/445)) ([#501](https://github.com/addaix/openloops/pull/501))

## [0.1.284] - 2026-12-24

- Held pull requests: a Waits-On line says who the hold waits on ([#454](https://github.com/addaix/openloops/issues/454)) ([#503](https://github.com/addaix/openloops/pull/503))

## [0.1.283] - 2026-12-24

- Egress: prefixed and backtick literals and subscripted names are withheld too ([#433](https://github.com/addaix/openloops/issues/433)) ([#499](https://github.com/addaix/openloops/pull/499))

## [0.1.282] - 2026-12-24

- Run plans: a secret asked at the terminal is a step for the owner's hands ([#443](https://github.com/addaix/openloops/issues/443)) ([#500](https://github.com/addaix/openloops/pull/500))

## [0.1.281] - 2026-12-24

- Board: a long issue's card shows what stands at the end of its body ([#498](https://github.com/addaix/openloops/pull/498))

## [0.1.280] - 2026-12-24

- Run plans: a plan and its halves are never both current ([#492](https://github.com/addaix/openloops/pull/492))

## [0.1.279] - 2026-12-24

- Terminal tests: a fresh process at its own terminal, and an end to every wait ([#497](https://github.com/addaix/openloops/pull/497))

## [0.1.278] - 2026-12-24

- runbook-run: a report GitHub did not take is made again by the next run ([#487](https://github.com/addaix/openloops/pull/487))

## [0.1.277] - 2026-12-24

- One JSON record per line of gh's output: only a newline ends it ([#493](https://github.com/addaix/openloops/pull/493))

## [0.1.276] - 2026-12-24

- task-lint --fix: indented fences close, CRLF bodies are repaired, do/run gives way to do/hands ([#481](https://github.com/addaix/openloops/pull/481))

## [0.1.275] - 2026-12-24

- A check that cannot fail: the shapes left over from its reviews ([#488](https://github.com/addaix/openloops/pull/488))

## [0.1.274] - 2026-12-24

- README: say which commands write to GitHub ([#489](https://github.com/addaix/openloops/pull/489))

## [0.1.273] - 2026-12-24

- Approval page: a refused request is read before the connection closes ([#491](https://github.com/addaix/openloops/pull/491))

## [0.1.272] - 2026-12-24

- A transcript line ends at a newline only ([#485](https://github.com/addaix/openloops/pull/485))

## [0.1.271] - 2026-12-24

- A snoozed task comes back to ol owed with its reminder, not weeks after it ([#483](https://github.com/addaix/openloops/pull/483))

## [0.1.270] - 2026-12-24

- A Verify check is judged on all it printed, and close-issue reads it as ol done does ([#479](https://github.com/addaix/openloops/pull/479))

## [0.1.269] - 2026-12-24

- A question at the end of a long issue reaches the board ([#480](https://github.com/addaix/openloops/pull/480))

## [0.1.268] - 2026-12-24

- install-skills: the installer's receipt in a copy is not a difference ([#484](https://github.com/addaix/openloops/pull/484))

## [0.1.267] - 2026-12-24

- The approval page's look says what is at stake (ADR-030) ([#476](https://github.com/addaix/openloops/pull/476))

## [0.1.266] - 2026-12-24

- ol browser-ask and browser-prompt: steps in a browser come with a prompt, wherever they are written (ADR-029) ([#475](https://github.com/addaix/openloops/pull/475))

## [0.1.265] - 2026-12-24

- ol runbook-issue --page: a rerun always gives a working page, and an expired one says so ([#473](https://github.com/addaix/openloops/pull/473))

## [0.1.264] - 2026-12-23

- ol runbook-issue: the reviewer reads the help of a command it cannot know ([#471](https://github.com/addaix/openloops/pull/471))

## [0.1.263] - 2026-12-23

- ol receiver-password: a new password for the board receiver that nobody sees ([#469](https://github.com/addaix/openloops/pull/469))

## [0.1.262] - 2026-12-23

- ol loop-link: a second pass leaves the links given by hand first ([#468](https://github.com/addaix/openloops/pull/468))

## [0.1.261] - 2026-12-23

- Reminders carry links to tap, and their page marks them done or snoozed (ADR-028) ([#467](https://github.com/addaix/openloops/pull/467))

## [0.1.260] - 2026-12-22

- needs-human skill: the one copy of the filing rules, with the marker line in every body ([#465](https://github.com/addaix/openloops/pull/465))

## [0.1.259] - 2026-12-22

- needs-human skill, step 7: a literal repository, and ol task-scrub to clean a draft before it is published ([#464](https://github.com/addaix/openloops/pull/464))

## [0.1.258] - 2026-12-20

- The Pile app: the pile's own page, served beside the board ([#462](https://github.com/addaix/openloops/pull/462))

## [0.1.257] - 2026-12-20

- board: pile_kit() hands the page's pure pile state to another page ([#460](https://github.com/addaix/openloops/pull/460))

## [0.1.256] - 2026-12-19

- Every task the runbook can track gets its Run it line, by-hand tasks included ([#458](https://github.com/addaix/openloops/pull/458))

## [0.1.255] - 2026-12-18

- A sign-in step, or one run under ssh -t, needs the owner at the terminal ([#456](https://github.com/addaix/openloops/pull/456))

## [0.1.254] - 2026-12-18

- remind-tick says once when the channel finds itself blocked ([#455](https://github.com/addaix/openloops/pull/455))

## [0.1.253] - 2026-12-18

- Voice fields: with no Ask line, the title stands for the ask in the by_ear checks ([#453](https://github.com/addaix/openloops/pull/453))

## [0.1.252] - 2026-12-18

- Voice fields: only the spoken part, and a link in the ask is not by ear ([#452](https://github.com/addaix/openloops/pull/452))

## [0.1.251] - 2026-12-18

- owed rows carry what a spoken answer needs: ask, recommendation, default, task labels, by_ear ([#451](https://github.com/addaix/openloops/pull/451))

## [0.1.250] - 2026-12-16

- Run it: the command alone in a block to copy; task labels mirror the body ([#450](https://github.com/addaix/openloops/pull/450))

## [0.1.249] - 2026-12-16

- The icebox: put an issue off, kept open and out of the lists until a revisit date (ADR-027) ([#449](https://github.com/addaix/openloops/pull/449))

## [0.1.248] - 2026-12-14

- Hidden reminders: the push says its list and a short id, and opens the loop on the board ([#448](https://github.com/addaix/openloops/pull/448))

## [0.1.0] - 2026-08-25

First release. The session-digest extractor and reader, and nothing else.

### Added

- `openloops.sync()` — read Claude Code's persisted session state and write one dated
  markdown digest per session. No model, no network, no credentials.
- Two seams, each one keyword argument: `transcript_source=` (defaults to a direct
  reader of the on-disk layout) and `digests_store=` (defaults to a directory under
  `~/.local/share/openloops/`).
- A loop-state classifier that reads a session's own last turn. It is a closed-detector
  with `open` as the default: a session reaches `archive` only by saying it finished.
- The `ol` console script: `ol` (sync and show open loops), `ol sync`, `ol ls`,
  `ol show`, `ol status`, `ol install-job` / `ol uninstall-job` / `ol job-status`.
- The supervised periodic job — a launchd `StartInterval` agent, not a daemon.
- An egress choke point applied before any digest is written: home paths are rewritten
  to `~`-relative, and credential-shaped text raises rather than being redacted.
- mtime-gated change detection, with the cache kept outside the digest store so that
  clearing one cannot reach the other, and versioned so that a change to the renderer
  re-derives instead of leaving old digests frozen.
- The default digest store is `dol` over a directory of markdown files, with its
  encoding pinned to UTF-8 (the locale default breaks a `LANG`-unset cron job on the em
  dash every digest contains) and its delete made a real delete rather than a move to
  the desktop Trash. Any `MutableMapping[str, str]` substitutes for it through the seam.

### Notes for readers of the source

`openloops.sync` and `openloops.classify` are the *functions*. Their modules are
`openloops._sync` and `openloops._classify` — a module and a function cannot both answer
to the same attribute, and the function is the one the API is written around. Everything
those modules export is re-exported from the package, cue tables included.

### Not included, deliberately

Obligations, a ledger, any GitHub read or write, any MCP server, any model call, any
notification surface. See the README's "What openloops is NOT (yet)".
