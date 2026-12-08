---
status: accepted
date: 2026-12-08
---

# ADR-023 — The phone board writes the pile: one outbox event, one signed pile plan

## Context

Slice 2 of addaix/openloops#268 put a read-only Pile tab on the phone board (ADR-022). The owner decided slice 3 on the issue ("slice 3: yes (A)"): the board may capture, edit and drop pile items, a drop takes a reason, a delete is a close as not planned with Undo, and each write is one outbox event that the receiver turns into a signed pile plan (ADR-014).

This widens what the receiver does. Until now an event only *selected* among things the board files define (receiver.md: "never take `url`, `org`, `kind`, `prompt` from the event"); its only free text (a note, an answer, a reason) went into a comment, sanitised. A capture or an edit carries words that become an issue body, and an Undo reopens an issue the board's files may no longer list. The store is writable by anyone who can write the board's outbox.

## Decision

1. **One command decides, the receiver runs it.** `openloops.pile_events.event_plan` (`ol pile-event-plan EVENT --board WORK/board`) turns one Pile-tab event into `{outcome: plan | already | refused, steps, result}`. The receiver session never interprets a pile event itself; it runs the steps with the `openloops-pile` skill's op table, which gains two ops, `edit` and `reopen`. openloops still writes nothing to GitHub (ADR-008, ADR-014).
2. **An event selects; the plan checks.** The item is `task_id` `pile:<N>`, and `N` must be in the board's own `pile.json` (written on the owner's machine by the refresh), whose `repo` must be the receiver's own pile, a private repo of its owner. The issue is re-read: closed or no longer labelled `pile` is `already`, nothing written. A capture's `task_id` is `pile:new`.
3. **The words are the only free text, and they are bounded.** A capture's or an edit's `text` and a drop's `reason` lose hidden comments and `ptb:` (repeated until none is left: removing one can glue another together), get mentions and references broken (the receiver's comment rule, made idempotent so an edit never piles up zero-width spaces), are capped (8000 characters; a reason 280, one line), and are refused when they look like they hold a credential (`egress.find_credentials`), never echoed.
4. **Captures are idempotent by key.** The plan reads the open pile back (no search lag) and answers `already` with the existing item when the capture's key (ADR-022) is there. Like every capture it is not signed, but its key's `source` is `board`, a new capture source: anyone who can write the outbox could have written it, so it is never mistaken for words typed on the Mac. The receiver files at most 20 captures a sweep.
5. **Nothing is lost.** An edit's plan posts the words it replaces in a signed comment before it edits the body (title from the new first line, the capture key renewed, its source and a body-only hint kept). A drop is `pile.plan(kind="drop")` with the reason: signed comment, `dropped` label, closed as not planned. A delete is a signed comment and a close as not planned, labels kept, so Undo restores it exactly.
6. **Undo reopens only what this board closed.** The target event comes from the store, so it only points: the plan needs the target's receipt, which only the receiver writes, to be `posted` with `result: {number: N, closed: true}` for the same item. Then a signed comment, a reopen, and for a drop the `pile` label back. An open item is `already`.
7. **Every comment the plan contains ends with the event's `ptb:` marker**, so a retried sweep finds it and posts nothing twice. **A half-run plan is finished, not refused:** once the item carries the event's comment, written by the receiver's own `gh` login (anyone else's never resumes a plan), and only while nothing newer happened to the item: a later receiver comment for another event, or the plan's close (an Undo's reopen) turned back since in the item's timeline, makes it `already` (#303), the next plan holds only the steps the item does not show done yet (the labels and close of a drop, the close of a delete, the edit, the reopen and the `pile` label of an Undo), and when nothing is left the plan has no steps, so its receipt is still `posted` with `closed: true` (or `reopened: true`) and an Undo of that item still works.
8. **The page decides nothing.** It writes one event per tap through the existing outbox (no new endpoint, no new store collection), shows a capture at once ("on this phone", "waiting for the Mac", then its number from the receipt), lays an edit's words over the row until `pile.json` catches up, and moves a drop or delete under "Removed" with Undo for a day. The tab shows whenever the refresh writes the pile (`pile.json` has a `repo`), so the first capture can be made on an empty pile.
9. **The unattended receiver may run only the `ol` commands its procedure names** (`done`, `snooze`, `unsnooze`, `last-check`, `check-brief`, `pile-event-plan`), each by name in its tool allowlist, never `ol` at large.

## Consequences

- The receiver procedure (`references/receiver.md` §2b) gains one path and no judgement: write the event to a file, plan, run the steps, write the receipt with the plan's `result`.
- A pile event left in the store when the pile is turned off is refused (`pile.json` lists no items), never acted on.
- Board edits do not re-sanitise text the page already shows: the page renders with `textContent` only.
- Follow-ups: selecting several items for one Drop or Delete.
- A capture can be taken back (#301): an `undo` with `task_id` `pile:new`. In the capture's own sweep the receiver cancels both; later, the planner takes the item's number from the capture's receipt (`posted` only: a `recorded` capture found its words on the pile and filed nothing) and plans a delete of it, only while that item is open, on the pile, a `board` capture and still holds the captured words.
- An edit names the words it was made from (#302): `pile.json` gives each item a `key` (`pile_events.words_key` of the words GitHub holds, before scrubbing), the page sends it back as the edit's `base_key` (or, over its own pending edit, the key of that edit's words), and the planner refuses an edit whose base no longer matches the item, so a stale edit from the phone never replaces words changed elsewhere. An edit with no `base_key` (a page from before this change, or a browser without SubtleCrypto) is planned as before.
- Not built: Clarify from the board (routing an item to a loop, an idea or an issue) stays in a session with the `openloops-pile` skill, where an agent reads the words; Apple Notes as a source (ADR-022) is still to come.
