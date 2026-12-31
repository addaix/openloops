---
status: accepted
date: 2026-12-10
---

# ADR-026 — What needs me is one ranked list over sources; the weekly review is a packet built on a schedule

## Context

What needs the owner was spread over several surfaces, each holding one slice: filed tasks and decisions on the board, captures on the pile tab, reminders in `ol loops` and `ol review`, questions and sessions' asks in a live-session tool. `ol review` covered reminders only, and nothing ran it, so the weekly review never happened. A desk that ranks and presents what needs him reads openloops' records through `tools.py`; it should not rebuild them, and the board and the review should not disagree about what is listed.

## Decision

1. **`openloops.needs_me`** holds one function, `needs_me(sources=, now=, limit=)`, over **sources** behind one seam: a mapping of name to `now -> rows`. The defaults read files already on disk where they can: the loops store; the board's `tasks.json` (else the open manual tasks, unchecked); the board's `pile.json` (else the pile repository); sessions' asks through `tools.asks` when this openloops has it (ADR-025). Each source is a pure function over its records (`loop_rows`, `task_rows`, `pile_rows`, `ask_rows`), so another surface can feed it its own records.
2. **A row is flat and the same for every source**: `id, source, kind, tier, severity, title, why, url, ref, at, act`, plus `rank` once ranked.
3. **The order is the tiers, then severity, then the oldest** (`rank`, pure): escalations (a deadline passed, a reminder that stopped pushing) above decisions, above reminders that came back, above manual tasks that free other work, above what sessions asked, above other open manual tasks, above captures to sort. An ask never outranks an escalation: ranked by severity alone, the asks filled the top. An issue named by two sources (a session's ask about a filed task) is listed once, in its higher tier. Severity says what is lost, not only what is late: a task's own `Impact` word (`costly`, `irreversible`) makes it high until a triage judges its importance, and an importance judged `high` does the same (ADR-033). Neither moves a row to another tier.
4. **A failed source is said, never read as nothing**: the result reports each source (`ok`, `rows`, `error`), and `listed` is false when one failed. A source this install does not have (`missing`) does not make the list unlisted.
5. **The board shows the same rows.** `ol needs-me --write-board` writes `needs-me.json` beside `tasks.json` (every text through `egress.scrub`, a row that looks like it holds a credential held back and counted), the refresh publishes it with the board's other optional files (`board.OPTIONAL_FILES`), the server serves it, and the page's **Needs me** view, the default when the file exists, renders it: a section per tier, five rows each until "Show all", a task opening its card on the board, a capture the Pile page (#463), an ask its turn.
6. **The weekly review is a packet** (`review_packet`: `needs_me` plus the method's review of the reminders), built and delivered by `openloops.weekly_review.deliver_review`, which nothing in the core imports: the page kept under the data folder's `reviews/` (owner-only), the board file, a publish seam (the settings file's `review.publish`, a command template with `{path}` that prints a link; none, nothing beyond the board) and one notice, a reminder loop due now keyed by the ISO week, so a second run in a week sends nothing new and an unanswered notice comes back like any reminder (ADR-013's 2026-12-10 amendment). A scheduler runs `ol weekly-review --deliver` weekly and `ol needs-me --write-board` hourly (ADR-006: no daemon).

## Consequences

- What leaves the machine (the board file, the weekly page, the kept packet) is scrubbed once (`needs_me.scrubbed`); for those, the pile is read only from the board's `pile.json`, so a pile kept off the board stays off (ADR-022). The weekly notice's title carries counts only; the page's link rides as the notice's url.
- A source reports `missing` only through `SourceMissing`; any other error, or a partial read (unreadable reminder files, a cut-short task list), makes the list "not listed".
- A desk or a chat surface should import `tools.needs_me` rather than parse transcripts or the board again. That is the plan, not yet the case: today a desk reads `openloops.obligations.owed` and ranks for itself.
- The board's freshness for Needs me is the hourly write plus the next refresh's publish: up to two hours behind, which nothing here cares about.
- Not built: a review receipt beyond the notice's own completion and the kept pages (`weekly_review.last_review` reads the newest page's date, shown on the board), and per-owner tuning of the tiers (the `tiers=` keyword is the seam).

Confirmation: `tests/test_needs_me.py`.
