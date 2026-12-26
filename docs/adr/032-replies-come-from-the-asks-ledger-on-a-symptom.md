---
status: proposed
date: 2026-12-26
---

# ADR-032 — Replies awaited, replies owed and questions asked come from the asks ledger, on a symptom only

## Context

What a person asked of others, promised them, or was asked by them is kept in one place already: acquaint's asks ledger, one `asks.yaml` per person, project, organisation or group. A row says who asked whom, in which conversation, when, and how far it went. `ol needs-me` does not read it, so a reply that never came, or one never given, shows nowhere ([#447](https://github.com/addaix/openloops/issues/447)).

The ledger belongs to acquaint. Its command lists one record's asks at a time (`acquaint asks RECORD --json`); there is no listing of the whole store. Many rows are an agent's proposals that nobody confirmed, and many have no date.

## Decision

1. **Three sources, one reading.** `openloops.replies` gives `owed`, `asked` and `awaited`. All three are made from one reading of the ledger per listing. The issue calls the second one `asks`; that name is taken by what sessions ask (ADR-025), and whether a row may leave the machine is decided by the source's name, so it is `asked`.
2. **A row is in exactly one source**, by who holds the next move, as acquaint computes it (`view.move`):

| Source | The row | Shown when |
|---|---|---|
| `owed` | the move is the person's | the date they gave is past or within 24 hours; or it has waited longer than they usually take to answer that party |
| `asked` | a request or question of the person's, the move is the other's, and it has a date | that date is past or within 24 hours |
| `awaited` | any other row between the two whose move is the other's | the date is past or within 24 hours; or nothing has come for the follow-up delay |

   A row that merely exists stays silent, and so does one between two other people.
3. **The delay** is 3 business days (Saturday and Sunday do not count), or the 80th percentile of that party's past reply delays when that is longer and at least five replies are on record. For `owed` the delays are the person's own, to that party. It runs from the last message that moved the ask, not from a re-check.
4. **A date binds only the one it was set for**: `respond_by` the one asked, until they answer; `complete_by` the one who does the work, until it is delivered.
5. **What a false alarm costs against a miss.** A miss is a broken promise nobody notices; a false alarm costs a glance, but many of them cost the trust in the whole list. So nothing is dropped, and what is unsure is placed low: only a confirmed row past a date that a message stated is `escalated`. A proposal, or an inferred date, is at most a decision, and says so. A follow-up with no date is ranked as a reminder that came back, below the decisions.
6. **The id is `SOURCE:RECORD/ASK`** (`owed:people/ada-lovelace/a3`): acquaint's own key and row id, the same at every reading.
7. **How it is read.** `acquaint sync status` says where the records are (no second copy of that rule), the records with an `asks.yaml` are listed, and `acquaint asks` is asked for each, a few at a time, with a limit for all of them together. Nothing is copied, no message is opened, and acquaint is not imported.
8. **What cannot be read is said.** No acquaint, or no records on this machine: the source is `missing`, which is no failure. A ledger that does not parse, a row acquaint leaves out, a register that does not answer, or time running out: counted in `partial`, which makes the list "not listed".
9. **They stay on this machine** (`needs_me.LOCAL_ONLY`), like the drafts: neither the board nor the delivered weekly page asks for them, and `write_board` holds their rows back.

## Consequences

- `ol needs-me` starts one short command per record with asks (about a quarter of a second each). A listing of the whole store in acquaint would make it one; only `replies.read_ledgers` would change.
- A dated ask is silent until its date, even when nobody ever acknowledged it.
- Public holidays count as business days.
- `ol done` and `ol snooze` do not know these rows: an ask is settled, or put off, in the ledger.
- Not built here: the follow-up clock (one `waiting` loop per ask, with its longer steps and its delivery through notices), and the weekly section with every open loop.

## Alternatives considered

- **Reading `asks.yaml` directly.** One read, but the rules for phases, moves and registers would be written twice.
- **An outside source (ADR-031).** Those rows have a person and a date; they have no phase, no proposal and no one who usually answers in a day, and they show an ask past its date only.
- **Two sources with the dated asks in both.** Every late ask would be listed twice.

Confirmation: `tests/test_replies_447.py`.
