---
status: accepted
date: 2026-12-27
---

# ADR-033 — A triage is kept, per item and per dimension, so nothing is judged twice

## Context

`ol needs-me` can list hundreds of rows, and only a few of them need the person. Sorting them takes a reader, usually a model, and until now its judgements were kept nowhere a later pass could use: the board's `tasks.json` holds one value per field, with no author, time or rule, and is rewritten by every refresh; a recorded decision (`ol decide-record`) is a final answer, not a judgement. So each new triage began again from nothing.

## Decision

1. **The unit is one judgement: one item, one dimension.** It holds the value, the reason in a few words, the pass that made it (and its model and brief version, when a reader made it), the version of the dimension's rule, when the item was read, and a fingerprint of the item at that time.
2. **Lines are only added, and the one that counts depends on the set of lines alone.** It was read when the item said what it says now, by today's rule. Among those the person's own word comes first, then the newest, and of two read at the same time (two readers of one batch) the more cautious, by an order kept in the data. When its `again` day has come, only a later reading, on that day or after, still counts. So two machines with the same lines agree, whatever the order (in different time zones they can differ for hours around that day, which costs one more reading), and records merge by taking both: `ol triage-export` on one, `ol triage-import` on the other. A line judged by a rule this machine does not have is kept as history.
3. **What is left is computed, per dimension**: never judged, judged on another text, judged by another version of the rule, or its `again` day has come. A new dimension is due alone on every item; a new rule makes only its own dimension due.
4. **The fingerprint covers the title, the whole body, all comments, that an issue was opened again, and a pull request's last commit and reviews** (not their line comments). Left out is only what a tool writes word for word: its `Run it` section, its hidden lines, and the login's own comments that end with the mark of a triage, the icebox or a claim, or of a check that found the task still needed. Extra spaces and blank lines do not count; where a line ends does. Text that merely looks like a tool's counts, and nobody else's comment is ever left out: anyone can type a mark. It never uses GitHub's `updatedAt`, which every comment and label moves. It has a scheme number, since another scheme makes every judgement due again.
5. **An item is one thing under one name.** The rows of Needs me are taken before they are merged, because an ask about an issue is not that issue: judging one must not settle the other. A capture is judged as the issue it is. A reminder and an ask bring their whole text, an answer included, and when they last changed, so a line read before that is due again; one whose text is not found is said, not judged by its title.
6. **The dimensions, their values, the readers' brief and the rule for reaching the person are data**, in `openloops/data/triage.json`. An item reaches the person when it is about money, privacy, security, deleting data or a message to someone, when it has no safe default, or when the reader is unsure of anything the rule needs, a guard included. Finished work goes to a closing list, unless one of those guards applies; a doubt about something else does not hold it back, on purpose. A guard is about what is still to settle, not the topic: a question that was answered has none, and one answered but not read is not finished. What only the person can do by hand and can wait goes to a list of their own steps; the rest is for agents. A duplicate is first sorted as if it were none. If the person would see it, or do it by hand, it is closed only when they see the item it repeats; otherwise only when that item stays on a list. An item that lacks a judgement the rule needs is `unsorted`: counted, never hidden.
7. **Its error costs are data too.** Keeping a decision from the person that was theirs costs 60 minutes, showing one too many costs 2: proposed numbers. `stakes.expected_cost(pairs, matrix=)` compares two versions of the rule by them. There is no labelled set for the readers yet; items judged by both the person and a pass will make one.
8. **No model is called.** `ol triage-batches` writes what is left as files with their instructions, a session hands them to readers, and `ol triage-import --batch` takes the answers, with the batch's own time, versions and fingerprints. Refused: an answer the batch did not ask for, "no guard" or "a safe default" for an item that was cut and not read whole, a line that holds a credential, and a pass that calls itself the person.

## Beside what already existed

- **The sweep's `observations/`** (a record per task, tied to a hash of what it was made from) is the pattern this follows: one JSON file per item, under `<data dir>/triage/`.
- **The board's files** do not fit: they hold one value per field with no author, and cover only tasks. A brief's `status` there (`likely-done`, `stale`, `not-for-user`) still decides what the board shows.
- **A check (ADR-021)** answers one question about one task, on the issue, for people. The triage reads it as news: a verdict other than "still needed" is a change, so the item is judged again with it in view. It does not copy the verdict.

## Consequences

- `openloops.triage` is pure; `openloops.triage_items` reads (GitHub, through `issue_now.read_nodes`, and this machine's records). `ol triage` and `ol triage-export` write nothing; `ol triage-batches` and `ol triage-import` write local files only.
- A batch file holds the text of items, private ones included. It is readable by its owner alone, never written inside a git checkout, and credentials in it are withheld.
- The record is on one machine until its export is imported on another. A command named in the settings can copy it (amendment 2); nothing else backs it up.
- The record is not written on the issues themselves (see the second amendment).

## Amendment, 2026-12-27: Needs me leaves out what is settled

`ol needs-me` counts, and does not list, the rows a triage sent to agents, to the closing list or to the person's own steps that can wait. It shows ten rows, the rest with `--limit 0`; `--all` puts back what was left out. The board and the weekly review leave out the same rows and say how many.

- **The pass that reads GitHub keeps where each row goes** (`triage-places/`, one file per board, since two boards can have two piles whose rows share their ids), not a fingerprint per record as first planned: the destination depends on the rules and the dates as well as on the text, and one file is one time. It runs before the board's file is written, where a triage was ever made.
- **It is used for six hours, then no more**, and the list says so and is whole again. A pass that fails leaves nothing out either, and says why (when its result cannot be written, the last one is removed if that can be done, and only the board says why). So a change on GitHub alone, such as a new comment, can stay out for the hour between two passes, and for six hours at most when they stop.
- **What this machine can see is not left to the next pass.** A place holds a digest of its row and of what the record behind it says (an ask's whole text and answer; a capture's words; a task's labels, impact, decision and due date on the board), and is not used once either says something else: an ask that was answered is listed at once. So is an item judged again, by the person above all, until the next pass.
- **Never left out**: a reminder, which the person set; anything past due, a task's own date included; the person's own step when it is judged urgent; a duplicate when the item it repeats is neither on this list nor among those counted (one judged urgent is left out only beside the item it repeats); a row the pass did not read or that is not judged. A thaw is news: the item is judged again.
- **Rows are left out one by one, before those about one issue are merged**: a settled ask does not take its issue along. The counts are of rows left out, so an issue can be listed while an ask about it is counted.
- **The judged urgency orders the rest.** An item judged `now` has its own tier, below what is past due and above the decisions; `soon` and `later` set the severity within a tier for what the person is to see, and never lower a `high` one. An importance judged `high` makes the row high too; `medium` or `low` replaces what the task's own `Impact` word gave it, since the word is a guess made at filing and the triage read the whole item. What goes to agents or to the closing list stays out even when judged `now`: the rule for reaching the person is about a safe default and the guards, not about haste.

## Amendment 2, 2026-12-27: where a judgement is seen, and its copy

- **No mark is written on an issue.** The aim is that a later pass, or a person, sees at once what was judged, by which pass and when; the record holds that. A comment on each issue would move GitHub's `updatedAt`, which the board's refresh, the claims and the held pull requests take for news, and the item would be read again for nothing.
- **It is shown where one looks instead.** `ol triage owner/repo#N` prints each judgement with its reason, pass, date and rule version, and says which no longer count and why. The board's card folds the same but the rule version (`judged` in `needs-me.json`, for tasks only, scrubbed item by item). The `openloops-needs-human` skill tells an agent that lands on an issue to ask `ol triage` first.
- **The copy on another machine is a step of the hourly pass**, not a job of its own: the settings file's `triage.copy`, one command that is given every line on its input, at most once a day and only when the record or the command changed, never an empty record. The command must end with an error when it did not keep the lines, as `ol triage-import -` does on an empty input. One machine writes, the other reads. A failed copy is said and tried again at the next pass.
