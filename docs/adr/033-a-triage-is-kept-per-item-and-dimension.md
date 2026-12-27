---
status: accepted
date: 2026-12-27
---

# ADR-033 — A triage is kept, per item and per dimension, so nothing is judged twice

## Context

`ol needs-me` can list hundreds of rows, and only a few of them need the person. Sorting them takes a reader, usually a model, and until now its judgements were kept nowhere a later pass could use: the board's `tasks.json` holds one value per field, with no author, time or rule, and is rewritten by every refresh; a recorded decision (`ol decide-record`) is a final answer, not a judgement. So each new triage began again from nothing.

## Decision

1. **The unit is one judgement: one item, one dimension.** It holds the value, the reason in a few words, the pass that made it, the version of the dimension's rule, when the item was read, and a fingerprint of the item at that time.
2. **Lines are only added.** The newest one of a dimension counts, except that the person's own word stands against a pass that read the same item. Two machines' records merge by taking both: `ol triage-export` on one, `ol triage-import` on the other, in any order and as often as wanted.
3. **What is left is computed, per dimension**: never judged, judged before the item changed, judged by another version of the rule, or its `again` date has come. A new dimension is due alone on every item; a new rule makes only its own dimension due.
4. **The fingerprint covers the title, the body and the comments, and leaves out what tools write**: the `Run it` section, hidden comments, spacing, and the login's own comments that end with a known mark. Nobody else's comment is ever left out, whatever it ends with: anyone can type a mark. It never uses GitHub's `updatedAt`, which every comment and label moves.
5. **The dimensions, their values and the rule for reaching the person are data**, in `openloops/data/triage.json`. An item reaches the person when it has no safe default, or is about money, privacy, security, deleting data or a message to someone. In doubt it reaches them too. Duplicates and finished work go to a closing list; what only the person can do by hand and can wait goes to a list of their own steps; the rest is for agents. An item that lacks a judgement the rule needs is `unsorted`: counted, never hidden.
6. **Its error costs are data too.** Keeping a decision from the person that was theirs costs 60 minutes, showing one too many costs 2: proposed numbers. `expected_cost()` compares two versions of the rule by them.
7. **No model is called.** `ol triage-batches` writes what is left as files with their instructions, a session hands them to readers, and `ol triage-import --batch` takes the answers, with the batch's own time, rule versions and fingerprints. An answer to something the batch did not ask is refused.

## Why a folder of its own

The record is one JSON file per item under `<data dir>/triage/`, the pattern the sweep already uses for its `observations/` (a record per task, tied to a hash of what it was made from). It is not part of the board's files because it also covers reminders, captures and sessions' asks, and must outlive the refresh.

## Consequences

- `openloops.triage` is pure apart from `read_items` (GitHub, reads only). `ol triage` and `ol triage-export` write nothing; `ol triage-batches` and `ol triage-import` write local files only.
- A batch file holds the text of issues, private ones included: it is written readable by its owner alone, in a folder the caller names.
- The record is on one machine until its export is imported on another. Nothing here copies or backs it up.
- Not decided here: a mark on the issue itself, and whether `ol needs-me` leaves out what a triage settled.
