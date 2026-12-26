---
status: accepted
date: 2026-12-26
---

# ADR-033 — A hand-over is answered

## Context

The phone board's receiver posts an answer on its issue and hands the work to a coding session. The receipt then said `dispatched`, and nothing ever moved it. A session could decline, or never look, and the card, the issue and the receipt all read as if the work were under way ([#546](https://github.com/addaix/openloops/issues/546)).

Two causes. The session was chosen because its folder matched, though its own ledger said its work was done. And it had no way to tell a person's tap from another session's word, so it rightly declined.

## Decision

1. **A session says what it does with a tap**: `ol handover-say EVENT accepted | declined --why ... | done`. One line is added to a file on the machine that made the hand-over; the session needs no account and no network for it.
2. **The periodic check moves the receipt**, without a model, as it does for run plans (ADR-018): `accepted`, `done`, `declined` with the reason, `unanswered` after an hour.
3. **What nobody took comes back.** A decline by a session that was already running is followed once by a new session. A decline by a new one, or silence, puts the task back in To do with "Give it to a new agent" beside the reason. Silence is never followed by a new session by itself: the first may be at work without having said so, and two would do it twice.
4. **Code chooses the session** (`ol handover-worker`): live, idle, of that repository, its ledger not saying done, not asked before. Else a new one. A session that was asked less than an hour ago, or said it takes the work, keeps it: a receiver that stopped halfway asks nobody else.
   Only the newest tap that settles a task is carried on: an answer changed since, a task marked done since, or a tap taken back never goes to another session.
5. **A worker can see the tap** with `ol board-event EVENT`, which reads the board's store. A tap gets there from the board's signed-in page, or from an import of a store's own copy by whoever runs the store. That makes the tap a fact the worker can check. It is **never a permission**: a session that may not do a thing may not do it because of a tap, and the text it is given says so.

## Consequences

- An old receipt (`dispatched`, with no record) stays as it is: nobody knows what became of it.
- The record is on one machine. A worker elsewhere cannot answer, and its hand-over reads `unanswered`.
- `accepted` is what the session said, not a proof that it works. A session that dies after accepting is not noticed here; the issue stays open.
