---
status: accepted
date: 2026-11-28
---

# ADR-017 — The organising method is a seam; Getting Things Done is the only method built

## Context

ADR-013 made the loop the record of one commitment and gave it a `list` field with GTD's lists (`in`, `next`, `waiting`, `someday`, `reference`), checked in `Loop.__post_init__`. That made Getting Things Done part of the record. GTD was chosen as the default and the minimum, with the best of other methods to be weighed, so the method was meant to be replaceable from the start; with the lists in the record, a second method would have meant changing the record, every store that holds loops, and every surface that reads them.

Two research reports settle what a replaceable method has to look like:

- [docs/research/gtd-and-organisation-systems.md](../research/gtd-and-organisation-systems.md) (2026-11-19): GTD precisely, the other personal methods and the tools that implement them, and the split between what agents do (capture with a source, a proposed clarification, the review prepared in advance) and what stays with the person (every commitment).
- [docs/research/organising-methods-seam.md](../research/organising-methods-seam.md) (2026-11-28): the operations GTD, PARA, Zettelkasten, the Bullet Journal, Personal Kanban, the Eisenhower matrix, Autofocus and Agile Results share, and how software that lets users swap methods models them.

The finding that decides the shape: every method does some of five things to an item, *capture*, *clarify*, *organise*, *review* and *engage*, and no method does all five with the same weight. Tools that let users switch methods keep one neutral item record and make the method a vocabulary of places plus rules (org mode's per-file keywords, Obsidian Tasks' custom statuses, Amazing Marvin's strategies).

The system serves one person. Their attention is the costly resource; an agent's is cheap. The method decides what reaches the person and when, and agents do the clerical part of each step on the person's behalf. The method organises the person's commitments; it is not a way of organising the agents' own work.

## Decision

1. **The record is neutral.** `Loop.list` is the *place* the method put the loop in: any non-empty string. It is checked against the method where a loop is created (`new_loop`) or moved (`organise`), never when one is read, so a store written under one method stays readable under another. `openloops.loops.LISTS` still reads, from the default method.
2. **`openloops.method`** holds the contract, a `typing.Protocol` named `Method`. The method only decides:
   - `name`; `places` (the vocabulary); `inbox` (where a capture lands); `default_place` (where an item the owner asked for directly lands); `questions` (what clarify asks, as `Question` records that also read an answer by its kind, so `"no"` from a form is `False`); `criteria` (the filters `engage` understands).
   - `clarify(answers) -> {place, changes, do_now, close, why}`: where the answers send the item. Pure; nothing is stored. `close` names a lifecycle state when the item leaves the system (trash is `canceled`).
   - `organise(loop, place, now, *, others, **fields) -> changes`: the field changes a move makes, after the method's own checks; `others` are the other loops, for a rule that counts (a work-in-progress limit).
   - `review(loops, now) -> {method, at, sections: [{group, name, rows}], counts}`: only what needs a decision. Every surface renders that shape, whatever the method.
   - `engage(loops, now, *, limit, **criteria) -> candidates`: what to do now, best first, each with a reason.

   The rules that hold whatever the method live once, in the neutral `openloops.method.organise()`, not in each method: the loop must be open and the place the method's; only an explicit `accepted=True` (the owner's own yes) turns an agent's proposal into a commitment; a fired loop that is accepted or given a new time is scheduled again; every move is logged. `capture()` puts an agent's capture on the inbox as a proposal, which never pushes.
3. **One keyword argument, `method=`,** wherever loops are created, moved, reviewed or chosen (`new_loop`, `method.organise`, `method.capture`, `remind.remind`, `remind.organise`, `remind.capture`, `remind.review`, `remind.engage`, `pile.plan`). The default, `openloops.method.default_method()`, is Getting Things Done.
4. **`openloops.gtd.GTD` is the only method built.** Clarify is GTD's workflow decision tree (trash, incubate, reference; two-minute rule, delegate to Waiting For, defer to a day, Next Actions; projects for outcomes of more than one step). Review is the Weekly Review as an exceptions packet in GTD's three phases (get clear, get current, get creative). Engage is GTD's four criteria (context, time, energy, then priority). Delegating to an agent session is GTD's delegate step: the loop goes on the person's Waiting For, and the review lists it when it is due a chase. Its thresholds (two minutes, a week ahead, a week before a chase, five someday items) are keyword fields of the dataclass.
5. **Surfaces.** `tools.method`, `clarify`, `organise`, `capture`, `cancel`, `review`, `engage`, and the matching `ol` verbs; `ol remind --place` and `ol pile-plan … loop --place` file a loop on any of the method's places, through the method's rules (Waiting For needs someone to wait on; reference takes no reminder). They take and return flat JSON, as every `tools.py` function does. `ol organise --accept` is the only way a surface accepts a proposal, and `--by` defaults to `OPENLOOPS_AGENT`, so an agent's move is logged as the agent's.

## Consequences

- A second method is a class with the same attributes, passed as `method=`; the record, the stores, the reminder runner and the evaluator do not change. `tests/test_method.py` proves it with a small Kanban method written only in the test.
- The reminder side is untouched: `state` (A2A), `remind_at` and `due` are not the method's, so `evaluate` and the tick never ask which method is active. **Condition triggers (`available_when`) belong to that side too**: they decide when a loop is available or fires, which is lifecycle, so they will be added to `evaluate` (a typed condition, evaluated by a fixed evaluator), not to the method; `engage` then reads the result. Typed Waiting For checks go in the `waiting` mapping, which `organise` already merges rather than replaces.
- **Not built, on purpose.** A method chosen by configuration (an environment variable or a registry of methods): one method exists, so the keyword default is the whole selection mechanism. Roles for places (each place declaring whether it is an inbox, actionable, waiting, incubating or reference, as Obsidian Tasks does), which would make switching method a mechanical migration: nothing needs them before a second method exists. The best-of additions the GTD report recommends (a carry-forward limit from the Bullet Journal, a work-in-progress limit from Personal Kanban, a closed daily list): each is a method, or a wrapper around GTD, added at this seam when wanted. A review receipt (when the last review was done) and the time-fits-the-calendar check: they need a store and a calendar the method does not have.
- The roadmap in issue #63 (In as proposals, typed Waiting For checks, the review packet, Next by context, condition triggers) now lands as GTD's operations. The review packet and Next by context exist in a first form; the typed Waiting For predicates and condition triggers remain.
- The pile (ADR-014) keeps its own kinds (loop, idea, issue, work, done, drop, ask): those are routes out of the inbox, not places. A pile item routed as a loop can now go to any GTD list (`ol remind --place`).
