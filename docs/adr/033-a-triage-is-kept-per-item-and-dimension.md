---
status: accepted
date: 2026-12-27
---

# ADR-033 — A triage is kept, per item and per dimension, so nothing is judged twice

## Context

`ol needs-me` can list hundreds of rows, and only a few of them need the person. Sorting them takes a reader, usually a model, and until now its judgements were kept nowhere a later pass could use: the board's `tasks.json` holds one value per field, with no author, time or rule, and is rewritten by every refresh; a recorded decision (`ol decide-record`) is a final answer, not a judgement. So each new triage began again from nothing.

## Decision

1. **The unit is one judgement: one item, one dimension.** It holds the value, the reason in a few words, the pass that made it (and its model and brief version, when a reader made it), the version of the dimension's rule, when the item was read, and a fingerprint of the item at that time.
2. **Lines are only added.** The newest one of a dimension counts; two at the same time are ordered by their text, so every machine agrees. The person's own word stands against a pass that read the same item by the same rule, until the day they asked to look again. Two machines' records merge by taking both: `ol triage-export` on one, `ol triage-import` on the other. A line judged by a rule this machine does not have is kept as history.
3. **What is left is computed, per dimension**: never judged, judged before the item changed, judged by another version of the rule, or its `again` date has come. A new dimension is due alone on every item; a new rule makes only its own dimension due.
4. **The fingerprint covers the title, the whole body and all comments.** Left out is only what a tool writes word for word: its `Run it` section, its hidden lines, and the login's own comments that end with the mark of a triage, the icebox or a claim, or of a check that found the task still needed. Text that merely looks like a tool's counts, and nobody else's comment is ever left out: anyone can type a mark. It never uses GitHub's `updatedAt`, which every comment and label moves. It has a scheme number, since another scheme makes every judgement due again.
5. **An item is one thing under one name.** The rows of Needs me are taken before they are merged, because an ask about an issue is not that issue: judging one must not settle the other. A reminder, a capture and an ask bring their whole text; one whose text is not found is said, not judged by its title.
6. **The dimensions, their values, the readers' brief and the rule for reaching the person are data**, in `openloops/data/triage.json`. An item reaches the person when it has no safe default, or is about money, privacy, security, deleting data or a message to someone. A doubt about any dimension the rule needs reaches them too. One exception, as a step of its own: a question a session asked that was **answered** goes to the closing list whatever it was about, since nothing is left to decide; one that is only moot keeps its guard. Finished work goes to a closing list. So does a duplicate, but only when the item it repeats stays on a list, and, if it has a guard, only when the person sees that item: two items that name each other would otherwise both be gone. What only the person can do by hand and can wait goes to a list of their own steps; the rest is for agents. An item that lacks a judgement the rule needs is `unsorted`: counted, never hidden.
7. **Its error costs are data too.** Keeping a decision from the person that was theirs costs 60 minutes, showing one too many costs 2: proposed numbers. `stakes.expected_cost(pairs, matrix=)` compares two versions of the rule by them. There is no labelled set for the readers yet; items judged by both the person and a pass will make one.
8. **No model is called.** `ol triage-batches` writes what is left as files with their instructions, a session hands them to readers, and `ol triage-import --batch` takes the answers, with the batch's own time, versions and fingerprints. Refused: an answer the batch did not ask for, "no guard" or "a safe default" for an item that was cut and not read whole, a line that holds a credential, and a pass that calls itself the person.

## Beside what already existed

- **The sweep's `observations/`** (a record per task, tied to a hash of what it was made from) is the pattern this follows: one JSON file per item, under `<data dir>/triage/`.
- **The board's files** do not fit: they hold one value per field with no author, and cover only tasks. A brief's `status` there (`likely-done`, `stale`, `not-for-user`) still decides what the board shows.
- **A check (ADR-021)** answers one question about one task, on the issue, for people. The triage reads it as news: a verdict other than "still needed" is a change, so the item is judged again with it in view. It does not copy the verdict.

## Consequences

- `openloops.triage` is pure; `openloops.triage_items` reads (GitHub, through `issue_now.read_nodes`, and this machine's records). `ol triage` and `ol triage-export` write nothing; `ol triage-batches` and `ol triage-import` write local files only.
- A batch file holds the text of items, private ones included. It is readable by its owner alone, never written inside a git checkout, and credentials in it are withheld.
- The record is on one machine until its export is imported on another. Nothing here copies or backs it up.
- Next: `ol needs-me` leaves out what a triage settled. It reads no network, so a pass that reads GitHub will keep in each record the last fingerprint it saw and when (`seen`; an import already keeps keys it does not know), and a row whose `seen` is missing, old or different stays on the list. Then a mark on the issue itself, in repositories only the person reads.
