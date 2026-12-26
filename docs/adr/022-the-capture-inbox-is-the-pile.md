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
2. **A capture carries a key.** Its pile body ends in a hidden marker, `<!-- openloops-capture {"v": 1, "key": ..., "source": ...} -->`, where `key` is a hash of the capture's words with whitespace runs collapsed and `source` is typed, turn, voice or notes. `parse_item` drops the marker from what is said. The last marker anywhere in a body counts, so an edit or a signature after it does not hide it. A capture is the owner's own words moved verbatim, so, like the capture Shortcut's, it is not signed (ADR-014's signature is for an agent's own writing).
3. **A notes file empties in two passes.** `ol pile-import FILE` changes nothing: it prints the `create_issue` steps for the items whose key no **open** pile issue holds (each key once), which the caller runs (ADR-014). `ol pile-import FILE --remove-captured` reads the open pile issues back (through the repository's own issue connection, which has no search lag) and removes from the file only the items whose key it found there, never what a plan just sent, and only if the file still holds what was read (checked again after the new text is written and before it is swapped in), keeping the old file 0600 under `~/.local/share/openloops/notes-backups/`. Open issues only: words that match only a closed capture are a new commitment ("call mom" again next month) and are captured again, and the read stays as small as the inbox. If a capture is closed between the two passes, its note stays and the next import files it again: a duplicate, never a loss. A link is refused; front matter is never an item; `--keep-head` keeps a title above the first separator; kept items, separators and line endings are left byte for byte. An item that looks like it holds a credential (`egress.find_credentials`) is held: never planned, left in the file. Run twice, the import does nothing more: that is its idempotency. The file is one `NotesSource` (read, replace-if-unchanged); an Apple Notes source fills the same seam.
4. **Copy for dispatch is text, not an action.** `ol pile-copy N` prints the capture's words and the pile item to report back on. Copying marks nothing.
5. **The dispatched surfaces only plan and read the pile.** `tools.pile_capture` and `pile_copy` are in the dispatch list. `pile_import` is not: it reads a local file, so it, and the file rewrite (`--remove-captured`), are reachable only from the `ol` CLI at the person's own terminal.

## Consequences

- openloops still writes nothing to GitHub; the only new write is the person's own notes file, after a read-back.
- Edit and delete stay where they are: delete is `pile.plan(kind="drop")` (a reason, never silent) or a close as not planned; an edit is the caller's own `gh issue edit` until a surface needs a planned step.
- Slice 2 (built; since #463 the tab is a link to the Pile page, see ADR-023): a read-only Pile tab on the phone board. `ol board-refresh WORK --pile on` (saved in the refresh scope, off by default) writes the open captures into the board's `pile.json` on every run, scrubbed through egress and without credential-like items, and a changed pile alone republishes; `--pile off` empties the file rather than leaving old captures where the board is published. The tab shows only when the file has items; Copy is its one action.
- Slice 3 (built, ADR-023): pile writes on the phone board (capture, edit, drop with a reason, delete with Undo), each one outbox event the receiver plans with `ol pile-event-plan`.
- Earlier plan for those writes, as designed: (a list with a capture field at the top, captures shown at once and marked "on this phone" until the Mac has filed them, Copy on each row, Clarify, Edit and Delete in the detail, Undo instead of confirmations), whose writes go through the board's outbox and receiver; reading a note from Apple Notes, which runs on the owner's Mac (agent shells cannot read the Notes database).
