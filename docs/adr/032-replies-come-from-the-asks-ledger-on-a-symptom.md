---
status: accepted
date: 2026-12-26
---

# ADR-032 — Replies awaited, replies owed and questions asked come from the asks ledger, on a symptom only

## Context

What a person asked of others, promised them, or was asked by them is kept in one place already: acquaint's asks ledger, one `asks.yaml` per person, project, organisation or group. A row says who asked whom, in which conversation, when, and how far it went. `ol needs-me` does not read it, so a reply that never came, or one never given, shows nowhere ([#447](https://github.com/addaix/openloops/issues/447)).

The ledger belongs to acquaint. Its command lists one record's asks at a time (`acquaint asks RECORD --json`); there is no listing of the whole store. Many rows are an agent's proposals that nobody confirmed, and many have no date.

## Decision

1. **Three sources, one reading.** `openloops.replies` gives `owed`, `asked` and `awaited`, all made from one reading of the ledger per listing. The issue calls the second one `asks`; that name is taken by what sessions ask (ADR-025), and whether a row may leave the machine is decided by the source's name, so it is `asked`.
2. **An open ask is in exactly one source**, by who holds the next move: the ledger's `next`, which a round may set by hand, or for an ask kept in a register the move acquaint computes from it.

| Source | The ask |
|---|---|
| `owed` | the person holds the move |
| `asked` | a request or question of the person's, someone else holds the move, and a date binds them |
| `awaited` | any other ask with the person on one side, whose move is someone else's |

   Silent always: an ask between two other people, and what the person delivered and the other has not confirmed. What was delivered and sent back is an ask with no date again.
3. **A date counts only against the one it binds, while they hold the move**: `respond_by` whoever is to answer, until they do; `complete_by` whoever is to do the work, until it is delivered. The symptom is that the date is past, or within 24 hours. A bare date is the whole of that day, here.
4. **Without such a date, the symptom is the wait** since the last message that moved the ask (not since a re-check), or since a round gave the move to someone by hand. A `complete_by` does not stand in for an answer: until someone says yes, the wait counts too. A date still to come that nobody confirmed (inferred, or an agent's proposal) holds the wait back for 30 days at most. The wait is 3 business days (Saturday and Sunday do not count) until five replies are on record; then it is the 80th percentile of that party's past delays, held between
   - 3 and 10 business days for someone else;
   - 1 and 3 business days for the person: their own pace only shortens it.
5. **What a false alarm costs against a miss.** A miss is a broken promise nobody notices; a false alarm costs a glance, but many of them cost the trust in the whole list. So nothing with a symptom is dropped, and what is unsure is placed low:

| | Confirmed, the date stated | An agent's proposal, or an inferred date |
|---|---|---|
| Date past | `escalated` | `decide` |
| Date within 24 hours | `decide` | `decide`, one severity lower |
| Waited, the person's reply | `decide` | a proposal: `capture`, like a reminder an agent proposed |
| Waited, someone else's reply | `fired`, low: it came back | a proposal: `capture` |

6. **`RECORD/ASK` is the lasting key** (`people/ada-lovelace/a3`): acquaint's own record and row id. It is the row's `ref`, and the row's `id` is `SOURCE:RECORD/ASK`. The source can change as the ask moves on; the key does not. The follow-up clock links its loop by this key, and an ask with an open loop is then listed by the loop, and left out in `replies`.
7. **How it is read.** `acquaint sync status` says where the records are (no second copy of that rule), the records with an `asks.yaml` are listed, and `acquaint asks` is asked for each, a few at a time, with a limit for all of them together. Nothing is copied, no message is opened, and acquaint is not imported. The same ask written on two records is listed once, from the one where it presses most, until both are settled.
8. **What cannot be read is said.** No acquaint, or no records on this machine: the source is `missing`, which is no failure. A ledger that cannot be read, a row acquaint leaves out, a state or kind nobody knows, a register that does not answer, or time running out: counted in `partial`, which makes the list "not listed".
9. **They stay on this machine** (`needs_me.LOCAL_ONLY`), like the drafts: neither the board nor the delivered weekly page asks for them, and `write_board` holds their rows back.

## Consequences

- `ol needs-me` starts one short command per record with asks (about a quarter of a second each). A listing of the whole store in acquaint would make it one, and only `replies.read_ledgers` would change. How many rows acquaint left out is read from its summary line; a summary that reads otherwise is said, not taken as none.
- `sync status` also fails, and is said to, when the records folder is a git repository that acquaint did not set up. A command that only says where the records are would end that.
- A register named both in acquaint and under `loops.sources` (ADR-031) has its asks listed by both: name it in one place.
- The ledger does not say when a move was given by hand. The first entry since the ask last moved is taken, and a move given and then given back does not show: the wait then counts from before.
- Public holidays count as business days.
- `ol done` and `ol snooze` do not know these rows: an ask is settled, or put off, in the ledger.
- Not built here: the follow-up clock (one `waiting` loop per ask, with its longer steps and its delivery through notices), and the weekly section with every open loop.

## Alternatives considered

- **Reading `asks.yaml` directly.** One read, but the rules for phases, moves and registers would be written twice.
- **An outside source (ADR-031).** Those rows have a person and a date; they have no phase, no proposal and no usual delay, and they show an ask past its date only.
- **Two sources with the dated asks in both.** Every late ask would be listed twice.

Confirmation: `tests/test_replies_447.py`.
