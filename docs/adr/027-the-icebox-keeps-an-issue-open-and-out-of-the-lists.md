---
status: accepted
date: 2026-12-16
---

# ADR-027 — The icebox keeps an issue open and out of the lists until its revisit date

## Context

An issue that is neither done nor worth the owner's attention now had two ways out, both wrong. Closing it as not planned loses it: nothing brings it back, and a later search treats it as settled. Leaving it open keeps it in `ol owed`, on the board and in Needs me, where it counts against the owner's attention every day. GTD's answer is the Someday/Maybe list, reviewed weekly; openloops already has that list for reminder loops (ADR-017), but issues on GitHub had no equivalent. Other tools that read GitHub (a desk, an issue worker) need the same signal without importing openloops.

## Decision

1. **An iceboxed issue stays open and carries the `icebox` label.** The label is the filter: any search can say `-label:icebox`, and every reader of labels can honour it without this package.
2. **The revisit date lives in a hidden marker on the last line of the person's own comment**: `<!-- openloops-icebox {"v": 1, "until": "YYYY-MM-DD", "at": ..., "thawed": false} -->` (`openloops.icebox`). The last marker in GitHub's comment order by the person's own login wins (never the time a marker claims, which another machine's clock wrote); anyone else's is ignored (anyone who can comment could post one). No local database, as for checks (ADR-021).
3. **The writer is `closer.icebox_issue`**, closer being the one module that writes to GitHub (ADR-015 §4). Iceboxing adds the label (made in the repository first when it is missing, never overwriting one) and posts one comment naming the date. The reason is written only on a private repository nobody else reads (one reader of every kind, org members included); elsewhere it stays in the result row. On a repository that is not private the comment is neutral: a date, nothing about the person's tools. A thaw removes the label and posts a comment with a thawed marker. It never closes or edits the issue. It writes under `decision_refusal`'s guards: an open issue, in a trusted owner's repository that is not shared. Any issue qualifies, not only a manual task: what is put off is the owner's call. The same date twice writes nothing.
4. **Readers leave it out**: `owed()` and the board's `gather()` (and so `tasks.json` and Needs me) skip an issue with the label. The filter is applied to the labels each search already returns, so it costs no extra call. Only issues: a pull request with the label stays on the board (teams use the label on PRs, and the weekly search reads issues only).
5. **The weekly review brings it back.** `review_packet` adds an `icebox` source: the iceboxed issues whose date has come, or that have no dated marker of the person's own, as rows to decide (thaw or close), the board's excluded repositories left out. Only the weekly pass reads it (one search per owner, then each iceboxed issue's comments); the hourly board job does not. An owner with more iceboxed issues than one search returns is said, never shown as the whole list.
6. **Reminders follow their issue** (`remind.follow_issue`): iceboxing moves the open loops whose `done_when.issue` is the issue and that would come back sooner to the revisit date (09:00); a later one is kept. A thaw brings those that wait past the next morning back then. A loop that fails is reported and the others still move; iceboxing again until the same date writes nothing on GitHub but reconciles the loops.
7. **Surfaces**: `tools.icebox`, `tools.thaw` (the write and the reminders, as one call; kept out of the dispatch list as `task_done` is, so a surface built from it does not write unless someone adds it on purpose) and `tools.iceboxed` (reads); `ol icebox REF [--until DATE|SPAN] [--why TEXT]`, `ol thaw REF`, `ol iceboxed [--due]` print them. "Today" is the person's local day.

## Consequences

- An issue can now be put away without being lost, and comes back on a date. "Put off for later" in any surface means this, not a close.
- A tool outside openloops that lists issues should add `-label:icebox` to its searches; one that reads the date parses the marker with `openloops.icebox.parse_marker` or the documented JSON.
- The label is honoured whoever put it on: someone with triage rights in a repository can take an issue out of the lists. The weekly review lists it as due, saying no dated comment of the person's own exists, so it is out of sight a week at most.
- What still shows an iceboxed issue: `ol blocked` and what closing a task frees (they read the dependency edge, not the label), and the sweep does not close an iceboxed task whose check starts passing (it reads through `owed()`); the weekly review asks to thaw or close it instead.
- The board's refresh guard (a saturated search, or more cards gone at once than `max_close_fraction`) can hold iceboxed cards on the board until a forced refresh, as for any card that leaves.
- Revisiting is a list the owner goes through once a week. Nothing thaws or closes an issue on its own.
