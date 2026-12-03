---
status: accepted
date: 2026-12-03
---

# ADR-019 — The board's facets are derived, and a run plan splits into what runs without you and what needs you

## Context

The phone board lists the owner's open tasks. Those that carry a shell command can go into a run plan (ADR-018). The owner asked to categorise them and filter on the categories. The first category is whether a task needs him there (2FA, a login, a paste, a browser): he wants to launch everything that runs without him, then do the rest when he is present. He also asked whether dependencies are taken into account.

Before this record, dependencies were only partly there:
- GitHub's `blocked_by` edges were read by `ol blocked`, but neither the board nor the planner used them.
- Each card's `unblocks` list was free text from the classifier, used only to sort.
- A plan's `after` edges were written by hand.

## Decision

1. **Facets are derived, never typed.** `openloops/facets.py` holds the families as data:
   - `presence`, `ready`, `where`, `risk`, `touches`, `org`, `time`;
   - each with its label, its help text and its value labels.

   Each task's values are computed at board build from what the task is:
   - its `command`, read by `command_risk` (the same reading that sets a plan's floor);
   - its open `blocked_by` edges, its `org` and its `minutes`.

   The page draws its filter from `board.json`'s `facets`, so a family added in Python reaches the board with no page change.
2. **Dependencies come from GitHub's edges.** The refresh reads them through a seam: `blockers.blocked_edges`, one search plus one call per blocked issue. It fills each task's `blocked_by`. When they can't be read, the value is `None` and the board says "not read": it is never rounded into "ready".
3. **The Run view.** Presence is a split ("Without you · Needs you · Both"), not a checkbox facet. The other families sit in one filter sheet, as the faceted-filter rules require:
   - conjunctive counts;
   - OR within a family and AND across families, both said in words;
   - the applied filters as removable pills;
   - the state in the address, so Back undoes a filter;
   - an empty state that names what to relax.
4. **Making a plan shows the plan first.** A review sheet adds the selection's open prerequisites, each on its own line with a Remove. A prerequisite with no command is listed as "do first, by hand". Anything that waits on a step needing the owner moves to the terminal half. The event carries the edges and `split: true`.
5. **`runbook.split`** cuts a plan in two:
   - `<id>-terminal` holds every interactive step and every step that waits on one, transitively;
   - `<id>-auto` holds the rest, runs first, and is approved now;
   - each half is hashed, approved and run on its own.

## Consequences

- The owner can launch the unattended half from the phone flow and leave the other for when he is at a terminal. A 2FA prompt never stalls an unattended run.
- The dependency edges cost API calls at refresh. When a blocker closes and the set of open items stays the same, the board keeps the old "waiting" until the next rebuild. The planner re-checks every issue anyway.
- Shared resources (one checkout, the server's deploy lock) aren't edges yet. The executor runs steps one at a time, so they don't collide.

## Not done (candidates)

- An "already in a plan" family, from `ol runbook-plans`.
- A "tried before" family, from the `attempted` label.
- Batch Snooze and Skip on the selection.
- Shared-resource edges.
