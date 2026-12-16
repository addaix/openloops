---
status: accepted
date: 2026-12-16
---

# ADR-027 — The icebox keeps an issue open and out of the lists until its revisit date

## Context

An issue that is neither done nor worth the owner's attention now had two ways out, both wrong. Closing it as not planned loses it: nothing brings it back, and a later search treats it as settled. Leaving it open keeps it in `ol owed`, on the board and in Needs me, where it counts against the owner's attention every day. GTD's answer is the Someday/Maybe list, reviewed weekly; openloops already has that list for reminder loops (ADR-017), but issues on GitHub had no equivalent. Other tools that read GitHub (a desk, an issue worker) need the same signal without importing openloops.

## Decision

1. **An iceboxed issue stays open and carries the `icebox` label.** The label is the filter: any search can say `-label:icebox`, and every reader of labels can honour it without this package.
2. **The revisit date lives in a hidden marker on the last line of the person's own comment**: `<!-- openloops-icebox {"v": 1, "until": "YYYY-MM-DD", "at": ..., "thawed": false} -->` (`openloops.icebox`). The newest marker by the person's own login wins; anyone else's is ignored (anyone who can comment could post one). No local database, as for checks (ADR-021).
3. **The writer is `closer.icebox_issue`**, closer being the one module that writes to GitHub (ADR-015 §4). Iceboxing adds the label (made in the repository first when it is missing) and posts one comment naming the date; the reason is shown only on a private repository. A thaw removes the label and posts a comment with a thawed marker. It never closes or edits the issue. It writes under `decision_refusal`'s guards: an open issue, in a trusted owner's repository that is not shared. Any issue qualifies, not only a manual task: what is put off is the owner's call. The same date twice writes nothing.
4. **Readers leave it out**: `owed()` (and so the sweep and the blocking nudge, which read through it) and the board's `gather()` (and so `tasks.json` and Needs me) skip an issue with the label. The filter is applied to the labels each search already returns, so it costs no extra call.
5. **The weekly review brings it back.** `review_packet` adds an `icebox` source: the iceboxed issues whose date has come, or that have no date, as rows to decide (thaw or close). Only the weekly pass reads it (one search per owner, then each iceboxed issue's comments); the hourly board job does not.
6. **Reminders follow their issue.** `ol icebox` snoozes the open loops whose `done_when.issue` is the issue until the revisit date (09:00); `ol thaw` brings them back the next morning.
7. **Surfaces**: `ol icebox REF [--until DATE|SPAN] [--why TEXT]`, `ol thaw REF`, `ol iceboxed [--due]` (reads); `tools.iceboxed` and `tools.loops_for_issue` for any surface that would rather import.

## Consequences

- An issue can now be put away without being lost, and comes back on a date. "Put off for later" in any surface means this, not a close.
- A tool outside openloops that lists issues should add `-label:icebox` to its searches; one that reads the date parses the marker with `openloops.icebox.parse_marker` or the documented JSON.
- An issue someone labels `icebox` by hand, with no marker, counts as iceboxed with no date and is listed as due at the next weekly review.
- Revisiting is a list the owner goes through once a week. Nothing thaws or closes an issue on its own.
