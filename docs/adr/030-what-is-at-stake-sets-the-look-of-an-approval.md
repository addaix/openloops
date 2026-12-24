---
status: accepted
date: 2026-12-24
---

# ADR-030 — What is at stake sets the look of an approval

## Context

The run-plan page coloured each step by its level (run, show, discuss, refuse). A level says what the rules allow without a named yes, not what could go wrong: a grant that one command takes back and a bucket deleted for good are both `discuss`, in the same orange. A look worn by many plans stops being seen within a couple of dozen views, and carries that numbness to everything that resembles it. The person then clicks Approve on the rare plan that matters as on all the others.

## Decision

1. **Five dimensions per step, apart from the level**: can it be undone, how far it reaches, what it could hurt, how bad it would be at worst, how sure the reading is (`openloops.stakes`). The independent reviewer judges them as fixed words (`review.stakes`); the deterministic floor's reasons bound them.
2. **What is not known is said, and is never calm.** A missing or unreadable value is `unknown`. What the floor sees is the least it could be, so it never answers for a reviewer's `unknown`. Where it reads a step worse than the reviewer, the worse value stands and the reading is `disputed`, which is not calm either, and the page says what they disagree on: a reviewer cannot talk a rule down to an everyday look. A review that says there is no undo, by its value or in its own words, means so for the level (`discuss`) and the look alike. One thing short of certain can be calm: `partly` sure (a script the reviewer was not shown): that is an ordinary limit of any review, so the step says it and it gets no look of its own. A calm page whose facts still matter says the two that matter most: "Routine, but no undo".
3. **Three looks, far apart**: calm (neutral, not green, never "safe"), careful (amber, triangle), grave (red, octagon, another silhouette). Colour never stands alone: each look has its own word and shape, each fact its words.
4. **Which facts give which look is data in one file** (`openloops/data/stakes.json`), with the words, colours, icons, the cost of each error and the budget. The first rule that matches wins; a plan wears its gravest step's look. There is no override file: what an approval looks like changes as code does, with a review, not by any process that can write a settings file.
5. **The errors do not cost the same, and the file says so.** A grave step that looks calm costs far more than a calm one that looks grave, but the second happens more often and causes the first over time. Rule sets are compared by expected cost (`expected_cost`), not by how often they are right. The numbers are a proposal for the person who approves to change. The budget is a constraint: expected cost ranks only the rule sets that keep the calm look the usual one.
6. **Strong looks have a budget, and going over it is a warning, never a cap.** `ol runbook-looks` counts the last plans, and the weekly review says when a strong look has become common. The answer is to review the rules; no step's look is held down to fit.
7. **The gravest look needs its facts typed** (`no undo, data`) before Approve, on the page and checked by its server. Acting on the fact that matters keeps its effect over repeats, while a wait or one more click does not. It is a step more: floors, the plan's hash and the terminal's typed yes are unchanged, and Decline never asks for anything. `looks.grave.gesture.type` set to `false` turns it off.
8. **The component is separate from the page** (`openloops.stake_cues`: a band, chips, a line of text, css with its own prefix), so another approval surface can show the same looks from the same rows. `tools` adds `reading` to each step's row: the resolved values, apart from the reviewer's own `review.stakes`. The page works the reading out again from the step rather than trust a stored one. A step with no command to read is unknown, not harmless.

## Consequences

- A plan saved before this, or a step the reviewer gave no `stakes`, reads as not known and looks careful: only a command the rules know to read looks calm without a reading.
- A model gives the dimensions, so they can be wrong. The page shows the reading fact by fact, with the reviewer's own sentence and the command beside it.
- The rules were tuned against a second model's blind reading, not against the judgement of the person who approves; expect the first corrections from there.
- The floor names what it knows. A destructive command it has no reason for (a database dropped through its own client, infrastructure torn down) looks as the reviewer reads it.
