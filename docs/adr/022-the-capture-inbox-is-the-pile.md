---
status: accepted
date: 2026-12-07
---

# ADR-022 — The capture inbox is the pile, and a notes file empties into it in two passes

## Context

Raw captures (ideas, todos, things to act on that are not yet an issue or a plan) arrive from several places: typed, a line picked out of a session turn, voice (the capture Shortcut, the bosun connector) and notes files, a local Markdown file or a note, whose items are separated by lines holding only `—`. GTD's capture step wants one inbox, emptied regularly (docs/research/gtd-and-organisation-systems.md). The ask (addaix/openloops#268): one place to create, read, update and delete captures, from all of those sources, with each capture copyable as a paste-ready text for a session, and an item removed from a notes file only once it is stored.

The pile (ADR-014) is already that inbox for voice: one issue per capture in a private repo, read and planned by `openloops.pile`, written by the caller. The loops store's `in` list (`method.capture`, ADR-017) holds commitments that are already loops, not raw words.

## Decision

1. **One inbox: the pile.** No new store. Every way in ends as a pile issue, so every surface (the skill, bosun, the board) reads one list. `method.capture` stays for loops.
2. **A capture carries a key.** Its pile body ends in a hidden marker, `<!-- openloops-capture {"v": 1, "key": ..., "source": ...} -->`, where `key` is a hash of the capture's words with whitespace runs collapsed and `source` is typed, turn, voice or notes. `parse_item` drops the marker from what is said.
3. **A notes file empties in two passes.** `ol pile-import FILE` changes nothing: it prints the `create_issue` steps for the items whose key the pile lacks (each key once), which the caller runs (ADR-014). `ol pile-import FILE --remove-captured` reads every pile issue back (open or closed, through the repository's own issue connection, which has no search lag) and removes from the file only the items whose key it found there, never what a plan just sent, only if the file still holds what was read (checked again just before the replace), keeping the old file 0600 under `~/.local/share/openloops/notes-backups/`. A link is refused. Run twice, the import does nothing more: that is its idempotency.
4. **Copy for dispatch is text, not an action.** `ol pile-copy N` prints the capture's words and the pile item to report back on. Copying marks nothing.
5. **The dispatched surfaces only plan and read.** `tools.pile_capture`, `pile_import` and `pile_copy` are in the dispatch list; the file rewrite (`--remove-captured`) is reachable only from the `ol` CLI at the person's own terminal.

## Consequences

- openloops still writes nothing to GitHub; the only new write is the person's own notes file, after a read-back.
- Edit and delete stay where they are: delete is `pile.plan(kind="drop")` (a reason, never silent) or a close as not planned; an edit is the caller's own `gh issue edit` until a surface needs a planned step.
- Later slices: a pile view on the phone board (a list with a capture field at the top, captures shown at once and marked "on this phone" until the Mac has filed them, Copy on each row, Clarify, Edit and Delete in the detail, Undo instead of confirmations), whose writes go through the board's outbox and receiver; reading a note from Apple Notes, which runs on the owner's Mac (agent shells cannot read the Notes database).
