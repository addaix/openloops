---
status: accepted
date: 2026-12-23
---

# ADR-028 — A reminder carries links, and each channel gets its share

## Context

A reminder is read on a phone, in a list or on a lock screen, where the only useful thing is something to tap. Until now a loop held a title and, at most, the address of where it came from: a title such as "Check the paint order (acme/desk#8)" showed as plain text, the note repeated the title, and "ol done loop-..." asked for a terminal. The loop's own page on the phone board (`open_url`) offered only a command to copy.

## Decision

1. **A loop keeps the addresses of what it is about** (`links`, `{url, label?}`), found when it is made (`openloops.links`): an https address in the title, `owner/repo#N`, a `repo#N` that exactly one of the owner's accounts has, and those the caller gives (`--link`). The lookup is a seam. What cannot be found is reported in the result (`links_missing`), never guessed: a wrong link costs more than none, since it is trusted.
2. **One rule for the channels: the loop's own page may go anywhere, a link only to a private channel.** The page's address says nothing about the loop and sits behind sign-in. `reveal` is about the title and does not change this; a title that itself names a repository or an address is not shown to a public relay even when revealed. openloops hands both to a delivery whose methods name `links=` and `page=`; the delivery applies the rule per channel (`notices` does, by each channel's `exposure`). A delivery that names neither is told neither.
3. **The note says only what the title and links do not**: how often it has come back, how late it is, when it stops. Links come first.
4. **A reminder already out changes its words quietly**: `ol loop-link` uses the delivery's `amend`, which touches title and text only. A channel that can only change a message by sending it again (ntfy) keeps its old words.
5. **Done and Snooze on the loop's page write one board event each**, applied by the periodic check of the board's store (`openloops.loop_events`), by code: the loops live on that machine and there is nothing to judge, so no agent session is started and none ever sees these events. An event selects an open loop by id and can only close it or move it, at most 30 days; an undo counts until the tap was applied, which the loop's log records.
6. **One writer at a time.** The tick, the command line and the taps each read a loop, call a channel and write it back; the loops store has a lock across processes around that step, so a Done given during a slow push is not overwritten. A writer that waits 150 s goes on without it: one hung process must not stop every reminder.

## Consequences

- A tap on the page reaches the reminders list on the next check, about 5 minutes later; the page says so and offers Undo until then.
- The board lists reminders due within 71 hours (as far as one is handed to its channel), so a reminder in a list has its row on the page. One set since the last rebuild still has its buttons.
- `ol remind` may ask GitHub once per reference; without GitHub, a full reference still gets its address.
