---
status: accepted
date: 2026-12-24
---

# ADR-031 — What other people owe comes from sources outside, read each time and stored nowhere

## Context

Every loop openloops knows comes from a session's transcript, one of the owner's GitHub issues, or a reminder. A third kind exists: a question, a data request or a check put to someone else. It is open until they answer, so it is a Waiting For item with a named person. It lives in a register outside openloops, and there can be several: issues of a repository shared with the person asked, a form's answers.

## Decision

1. **A source is a callable with no arguments that returns rows** (`openloops.outside.Source`): `id`, `title`, `state` (`open`: they owe an answer; `answered`: the owner's move), `waiting_on`, `since`, `due`, `url`, `source`. Tools take `loops_sources={name: callable}`.
2. **None is read by default.** The settings file names each one under `loops.sources`, as a JSON file or a command that prints the rows. A command runs without a shell, with a time and a size limit (`openloops.owner_command`, shared with `ol pile-names`).
3. **Nothing is stored and nothing is written.** A row becomes a `Loop` in memory: Waiting For while open, a next action once answered. It is gone when its source stops returning it. It is closed or chased where it is kept.
4. **They show in three places**: `ol blocked` lists all that is owed, with the person and the days; `ol review` has them among the Waiting For items to chase and what is overdue, by the method's own rules; `ol needs-me` lists the answered ones (among the decisions) and those past their date (among what is past due).
5. **They stay on this machine** unless a source's setting says `"publish": true`: then the board's Needs me view and the delivered weekly page have them too. An entry without it is not even judged for these two, so its name is not in their errors. `tools.blocked` and `tools.review` give them to whoever calls: a caller that shows them elsewhere, or keeps them, decides that itself.
6. **A failure is said.** A source that fails, or a row that cannot be read, is named beside the rest and stops nothing. A settings file that is no JSON is said too, whether or not it names a source, since nobody can tell.

## Consequences

- A register is kept by the tool that owns it; openloops needs only the rows.
- Each reading asks each source once, so a source should be cheap: one request per register. All of them together have a minute; the next one is then not asked, and that is said.
- `ol done` and `ol snooze` do not know these loops, and `ol engage` does not offer them.
- A row's words may be someone else's: they are shown on one line, cut at 300 characters, with control characters spelled out, and never followed.

## Alternatives considered

- **A registry of source plugins.** One keyword and one setting do the same with less.
- **Issues with a label.** The asks are not always the owner's issues, and some registers are not issues.
- **Copying the rows into the loops store.** Two copies to keep in step, and a reminder that pushes for something already answered.

Confirmation: `tests/test_outside.py`.
