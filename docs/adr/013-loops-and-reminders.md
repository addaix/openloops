---
status: accepted
date: 2026-11-19
---

# ADR-013 — Loops: one record per commitment, and reminders that a channel holds

## Context

The owner wants to tell an agent "remind me of X in Y" and, later, "remind me of X when Y happens", and wants the fleet's organisation to follow Getting Things Done (David Allen) by default. "Open loop" is Allen's own term. Until now openloops only *found* loops: what sessions left open, what the owner owes, what is blocked. It kept no record of its own and wrote nothing but digests and board files.

The research behind this decision (prior reminder research in the equerry repository, a channels survey, a GTD survey) and an independent review of the first proposal settled four things:

- **The store is the source of truth; a push service is a pipe.** Fire-and-forget scheduling cannot evaluate conditions, cancel itself when the thing is done, escalate across channels, or put everything on one list.
- **A sleeping laptop must not mean a silent miss.** ntfy accepts a message scheduled up to three days ahead, replaces it when one with the same sequence id is published, and deletes it on `DELETE /<topic>/<sequence_id>`. A reminder handed to ntfy fires whatever the laptop is doing.
- **One lifecycle vocabulary.** equerry's desk `Item` already uses A2A's seven state names, and issue #42 asks `Task` to adopt them. A loop uses them too, so it is a desk item without translation. The GTD list is a separate field.
- **The core stays free of the channel.** openloops depends on `dol` and `cw` only, and crowsnest, astern and the desk import it. The reminder engine must not make openloops import correspond, acquaint or crowsnest.

## Decision

1. **`openloops.loops`** is the record and the evaluator, and it is pure. `Loop` carries:
   - `state`: A2A.
   - `list`: `in`, `next`, `waiting`, `someday` or `reference`.
   - Three times, never conflated: `remind_at` (the tickler, GTD's defer date), `due` (a deadline) and `created`.
   - Provenance: `source`, and `proposed_by` (a proposal is never pushed).
   - `reveal`, whether a push may carry the title.
   - `armed`, the delivery the channel holds.
   - The rest of a GTD-complete record (`project`, `contexts`, `energy`, `minutes`, `waiting`, `available_when`, `done_when`, `carried`).
   - An append-only `log`.

   `evaluate(loops, now, horizon=)` returns actions as data: `arm`, `deliver`, `woke` and `disarm`. It reads no clock, file or network.
2. **`openloops.remind`** is the runner, and nothing in the core imports it. It composes three seams, each one keyword argument with a working default:
   - `store`: JSON files under `~/.local/share/openloops/loops/`.
   - `deliver`: correspond's ntfy channel, imported on use, from the `openloops[remind]` extra.
   - `settings`: from the environment.

   A loop due within 72 h is armed at once as a scheduled ntfy message whose sequence id is the loop id. `done` cancels it, `snooze` replaces it under the same id, and an hourly tick (`ol remind-tick`, `ol install-remind-job`) arms what enters the horizon, records what fired, and delivers late, saying so, whatever was never armed.
3. **Privacy by default.** ntfy.sh is a public relay, so a push says only that a reminder is due unless the loop was made with `reveal`. That is the rule the desk courier and the notify-me skill already follow.
4. **Surfaces.** The CLI (`ol remind`, `ol loops`, `ol done`, `ol snooze`, `ol remind-tick`) and the shipped `openloops-remind` skill. They dispatch from the same `tools.py` list.

## Consequences

- **Invariants change, and only these.** openloops now writes its own store of loops, not only digests and board files. It also reaches the network through one optional runner module, when a reminder is armed, cancelled or delivered. The core modules still never call a model and never write to GitHub. `import openloops` and `import openloops.loops` pull in no channel library.
- **Equerry's role.** The desk's planned reminder engine ([equerry#3](https://github.com/thorwhalen/equerry/issues/3)) is this module. equerry keeps capture policy, the brief and the decision layer, and its desk reads loops.
- **v1 runs on the Mac.** Example A ("remind me in 3 hours") works end to end. These are later slices, each added at an existing seam:
  - The always-on tick on the server: an event-append store and a single writer, the reason the store is a seam.
  - Typed `done_when` and Waiting For predicates (never shell commands evaluated on a server).
  - Message-arrival conditions: correspond `listen`, with acquaint resolving the sender.
  - The weekly review packet.
- **What a channel can and cannot promise.** A message already delivered stays on the devices that received it. ntfy schedules three days ahead at most, which is why the tick exists. **Measured on ntfy.sh (2026-11-19): cancelling a scheduled message (`DELETE /<topic>/<sequence_id>`), or replacing it under the same sequence id, is acknowledged with a `message_delete` event, but the original is still delivered at its time**, contrary to ntfy's documentation. So in v1 a `done` or `snooze` before the time can still let the original push through, and `ol done`/`ol snooze` say so. The fix is the always-on tick on the server (a later slice), which delivers at the time and needs no scheduled copy, so there is nothing to cancel.
- crowsnest's `later` stays its own thing: it snoozes a derived session row, not a commitment.

## Amendment (2026-12-04): a reminder that comes back until done

The owner asked for reminders that "remind me until I actually get it done or say to drop it". A loop now has `repeat` (`{at, every_days, after_days, then_every_days, started, asked}`) and uses `done_when` (`{issue: "owner/repo#N"}`). The pure rule is `loops.repeat_gap_days`: daily for the first week, then every 3 days. The runner (`remind.py`) re-arms such a loop each time it fires, instead of leaving it `input-required`. The next push comes at the same local time of day, and the text counts the asks ("Asking 3rd time: it comes back until owner/repo#N is closed or you drop it"). The tick asks GitHub (`gh issue view`, the `is_closed` seam) whether the issue is closed at most hourly per loop and always before a push is due, and completes the loop when it is. `ol done`/cancel drop it; `ol snooze` moves the next push and the cadence carries on from there. Surfaces: `ol remind --until-done [--issue REF]`, `ol until-done LOOP [--issue REF]`; `tools.remind(until_done=, issue=)`, `tools.until_done`. The known ntfy limit applies: a push already scheduled when the issue closes may still arrive once.

Confirmation: `tests/test_remind_until_done.py`.


## Amendment (2026-12-05): another channel, and replies from the push

A delivery facade outside openloops can now carry reminders to several channels (a phone push, a to-do app, a calendar, a chat DM), each with its own exposure, and bring back what the person tapped. openloops stays the record of every loop; the channel only carries copies. Three additions, all at the `deliver` seam, none importing the facade:

1. **A channel named without code.** `OPENLOOPS_REMIND_DELIVER=module:factory`, or `{"remind": {"deliver": "module:factory"}}` in the openloops settings file (`~/.config/openloops/config.json`, the file the closer already reads). `remind.load_deliver` imports the module and calls the factory with no arguments. Nothing set means correspond's ntfy, as before. An unreadable settings file or an unloadable reference is an error, not a quiet fall-back to ntfy.
2. **Privacy per channel.** A deliverer with `redacts = True` decides per channel what a push may show. It is handed the real title and `loop.reveal`, and withholds the title on public relays itself. The default ntfy deliverer keeps the rule above: generic text unless `reveal`.
3. **Replies.** A deliverer with `replies()` and `ack(keys)` reports each tap as `{key, type, loop, value}`: `done`, `snooze` (`1h`, `tomorrow`: the next morning), `cancel` (Drop) or `dismissed` (logged only). `remind.apply_replies` runs first in every tick, so a loop marked Done on the phone is not pushed again in that tick. Each applied reply's key is written into the loop's log entry, so a reply read twice acts once. A reply that fails is not acknowledged and comes back next tick. A reply for a missing loop, an already-closed loop or an unknown type is acknowledged and counted. A reply inbox that is down never stops the tick.

The adapter for a given facade lives with that facade, so this public package depends on none of them.

Confirmation: `tests/test_remind_replies.py`.

## Amendment (2026-12-10): a reminder that fired and is still open comes back

A reminder pushed once and left unanswered used to wait as `input-required` with no further push, so a missed notification was a lost loop. `loops.evaluate` now returns a `rearm` action for such a loop under a `Rearm` policy (pure; `rearm=None` turns it off): it comes back at the next `morning` (local time) at least `min_gap` (6 h) after it fired, at most `cap` times (default 2, so three pushes in all). At most `daily_budget` re-armed pushes land on one morning across all loops (default 3; a deadline first, then the oldest push): one that finds its morning full takes the next morning with room, as long as that is within `fresh_for` (default 2 days) of its last push. A tick that runs late (a sleeping laptop) never sets a time in the past: it takes the next morning from now. The count is read from the log: `rearmed` entries since the last time someone filed the loop (`created`, `snoozed`, `organised`, `until-done`), so a snooze or a move starts it over. Proposals never push and loops that `repeat` keep their own cadence, so neither is re-armed. Only the tick, which evaluates every loop, re-arms: a one-loop evaluation (a reply, a `done` racing the tick) cannot see the morning's budget, so it passes `rearm=None`. The runner applies `rearm` as a `rearmed` log entry (its `for` and `count`) that puts the loop back on the clock (`submitted`, a `remind_at` next morning), and the push says it is back a 2nd or 3rd time. Such a loop still came back to you: GTD's `engage` lists it as "came back to you" despite its future `remind_at`, and the review lists every open loop that fired since it was last filed under `fired`, never under coming up. A loop the policy will not bring back (cap spent, too old, no morning with room in time) waits in the weekly review. Settings: `OPENLOOPS_REMIND_REARM_CAP` (0 turns it off), `OPENLOOPS_REMIND_REARM_BUDGET`, `OPENLOOPS_REMIND_REARM_FRESH_DAYS`, and the existing `OPENLOOPS_REMIND_MORNING`; a bad value is refused by name when the settings are read.

Known limit: between a re-arm and its push, `ol loops --state input-required` does not list the loop (its state is `submitted`); `ol review` and `ol engage` do.

Confirmation: `tests/test_rearm.py`.

## Amendment (2026-12-27): a closed loop can be opened again

Until now nothing left a closed state, so a loop closed by mistake had to be made again, without its history. A program that closes loops on evidence will sometimes be wrong, and its undo must exist before it closes anything. `loops.reopen` is that undo: closed to `submitted`, on the list the loop was on, refused on a loop already open, with one `reopened` entry in the log that says what it `was`.

- **Reopening never pushes there and then.** A reminder still ahead is scheduled again. One whose time has passed, or is seconds away, loses that time (the log keeps it as `dropped`), since keeping it would send a push at once; the command says so, and `ol snooze` gives it a new one. A reminder that repeats until done takes its next time.
- **A copy the channel still holds is not forgotten.** `armed` on a closed loop means the cancel failed; it is kept, so the next evaluation cancels or replaces that copy. For a loop with no delivery scheduled (just pushed, or brought back) the log says whether a copy is out, and a close takes that one back too. So does moving it past the horizon or leaving it without a time; moved inside the horizon, the next delivery replaces the copy. A loop the tick itself brought back keeps its copy until then, however far the next morning with room is.
- **The issue a loop waits on.** If it is closed by now, the loop stops waiting on it, or the next tick would close the loop again. If another open loop already brings that issue back, the reopening is refused: one loop per task.
- **It is a filing.** `reopened` is one of `OWNER_EVENTS`, whoever did it: earlier pushes no longer count towards the re-arming cap, and a tap made on the board before the reopening no longer applies.
- **A program that closes must read the log first**: a loop with a `reopened` entry was already closed once and wanted back.
- **Not for manual tasks.** Their state is the issue's, on GitHub.

Known limits: a Done tapped on a push (not on the board) and read only after the reopening still closes the loop, because a channel's reply carries no time; and a reopened loop whose time was dropped is in `ol loops` but in neither `ol needs-me` nor the review until it has a new time.

Surfaces: `ol restore`, `tools.restore` (on the dispatch list, with `only_source` as for `done`). The verb is not called `reopen` because that is what is done to an issue, and no verb of a surface is named for a write on GitHub (ADR-012).

Confirmation: `tests/test_reopen.py`.
