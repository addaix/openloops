---
status: accepted
date: 2026-12-31
---

# ADR-034 — What was built for you is a list to try, and trying it clears it

## Context

Agents can add a feature without waiting for a go-ahead when it is additive and easy to switch off. The person then learns of it from a message that scrolls away, and the feature is as good as not built. It is not a commitment: nobody owes anything and nothing is late, so none of the lists openloops has is the place for it. In one of them it would be a task to tick off, and there would soon be more of them than of real ones.

## Decision

1. **An item is a record of its own** (`openloops.to_try.ToTry`), a sibling of the loop as the ask is (ADR-025), in a store of its own (`<data dir>/to-try/`). It is therefore in none of the lists of what is owed: `ol loops`, `ol needs-me`, `ol review`, `ol engage`, the board. Nothing is pushed and nothing ages.
2. **It says how to try it and how to switch it off.** `what`, `how` and `off` are required: the exact words, link or command, and "nothing to switch off" when that is so.
3. **Use clears it.** An item may name features as `app/feature`. A usage event is `{at, app, feature, by}` with an optional count `n`. The first one whose `by` is `person`, from the time the item was built, marks it tried; later ones are counted.
4. **An agent's use clears nothing.** It is counted beside the person's. The two errors do not cost the same: an item left on the list costs a glance, one cleared by an agent's own test is a feature the person never hears of again. So whatever is not surely a person's use does not count: another actor, a day without a time, a time without an offset, a time to come, or the day of building itself when only the day is known.
5. **The events come from sources outside**, named in the settings file under `to_try.usage` as those of ADR-031 are: a command that prints a JSON list, or a file. A source is asked for what matters (`{"since", "features"}`, which a command gets on its standard input) and may say more; every row is judged here. None is read by default. openloops records no use itself and depends on no recorder.
6. **By hand it is one word**: `ol tried`, with a note of what the person thought, and who passed it on when an agent did; `ol to-try-drop` puts an item away untried; `ol to-try-back` undoes both, and from then on only a later use counts. A person may name the item by words of its title; a program passes `--by-id`, since a word it guessed can fit another item, and that is the costly error of point 4.
7. **Reading marks.** `ol to-try` reads the sources and stores what it learnt in the item's record, so an item stays tried when a log is pruned or a machine is away. It writes nothing else.

## Consequences

- A feature with no name that is recorded, such as one tapped in an app that records nothing, is cleared by hand.
- The list is on the machine that keeps the loops. `ol to-try --json-out` and `ol to-try-import` carry it to another.
- An item is as true as what the agent wrote. It is added once the feature is live, not when it is merged.

## Alternatives considered

- **A GTD list, or a label on loops.** Every reader of the loops store would have to leave them out, and one that forgets nags.
- **GitHub issues with a label.** They would be open issues, which other tools count and list.
- **Clearing by a model that reads transcripts.** It costs, and a fact is there to be read.

## Kept open

- A line in the weekly review ("7 to try"), through `tools.to_try()`: when the list is browsed too rarely. No reminder.
- A page of the list on the phone board, over the same rows: when it is asked for on the phone more than by voice.

Confirmation: `tests/test_to_try.py`.
