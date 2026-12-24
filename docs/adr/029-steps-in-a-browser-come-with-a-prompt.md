---
status: accepted
date: 2026-12-24
---

# ADR-029 — Steps in a browser come with a prompt, wherever they are written

## Context

ADR-024 made `ol task-lint` ask for a `**Browser prompt:**` on a `manual-task` body whose steps are clicks in a web console. Agents hand over the same kind of steps in many other places: a comment on an ordinary issue, a chat reply, a published page, a note. Nothing asked there, and the lint could not have been reused as it was: its steps need a console URL or a click verb, and people write click paths (`Netlify dashboard: Domains → Aliases → Add alias`), which it did not see.

## Decision

1. **One detector, for any text: `openloops.browser_ask`.** Pure (no I/O, no model), it returns a verdict (`sure`, `maybe`, `none`), the state of the prompt (`present`, `none: <reason>`, `unsafe`, `absent`) and a decision (`ask`, `note`, `pass`). Hooks and connectors call it, and none has word lists, a pre-filter or a wording of its own: `tools.browser_ask` also returns the `advice` to print and the blank `template`. What it shares with the lint (console pages, Markdown lines, the prompt field, the stop rule) is a leaf module, `openloops.browser_text`.
2. **Code, not a model.** It runs at the end of every reply and before every post, so it must be free, fast and the same each time. A model could judge the `maybe` tier later, behind the same function.
3. **It asks where it is sure, and never refuses twice.** `ask` means: stop once and say what is missing. The writer adds the prompt, or writes `**Browser prompt:** none: <reason>`, or sends the same text again. A caller must let the second attempt through: a false alarm costs one turn, never the text.
4. **The error costs are data**: `openloops/data/costs/browser-ask.toml`, in minutes of the person's time, status `proposed`. A miss is steps done by hand and nothing later catches it; a false ask costs a turn. At those costs `ask` is the cheapest action once more than about one alarm in four is right.
5. **What is not a step for the reader is part of the contract**: quoted text, code, a table row, `<details>`, a link to read, what someone else did, a negated step, a step on a device or in a desktop app, the person's own apps (`own_hosts`), and a flow that is only signing in. In a pull request, whose readers are reviewers, a step must also be addressed to its reader.
6. **One template: `openloops.browser_prompt`**, used by the lint's drafts, `ol browser-prompt`, `tools.browser_prompt`, the advice and the skill. It replaces the lint's own draft text; no other template was found in this package. The lint's drafts skip its input checks, since a body is drafted from as it stands. The rule's text has one owner, the `openloops-needs-human` skill's `references/console-asks.md`.
7. **A stop rule is one sentence that says to stop, and at what.** "Click Stop instance" and "do not stop for a password" are not, and a block without one is `unsafe` whatever its header says.
8. **In `ol task-lint` the wider detector only warns** (`browser-prompt-missing`, level `warning`), so a hook that denies on errors keeps the reach ADR-024 gave it.

## Measured

On samples of agent-written texts, two for tuning and a third read once by the detector as it was then frozen. On that unseen sample, 84 % of the `ask` verdicts were right. Reading half of what a wide word net caught among the texts it had passed puts recall at about 58 % for `ask`, and 76 % with `note`. Labels are one reader's, and recall is an estimate. A few general forms (console host names, a click path that starts at a product's name) were added after that reading and are not in these figures. The former detector saw almost none of these steps. The `maybe` tier (`note`) is right about one time in three; there the table puts `ask` slightly ahead of `note`, by less than the labels' error, and `note` was kept because a check that stops people wrongly two times in three gets ignored. A surface that can add a line without stopping (a hook after a post, a tool's answer) shows it; the end of a chat reply cannot, and stays silent.

## Consequences

- A text can still hand over browser steps unseen: about four in ten are not asked about. The rule stays the writer's to follow, and the skill says so.
- **Two step readers remain.** `ol task-lint` still reads a body with its own, narrower `browser_steps` first, because its findings refuse a filing and its reach was agreed (ADR-024); this detector only adds a warning there. Merging them means deciding which `sure` steps may refuse.
- The word lists are English with a few French verbs. Another language passes silently.
- `place="note"` accepts a note that *is* a prompt: an `https://` page and a stop rule in its body.
