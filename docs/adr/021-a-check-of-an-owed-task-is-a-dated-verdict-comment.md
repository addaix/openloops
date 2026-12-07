---
status: accepted
date: 2026-12-07
---

# ADR-021 — A check of an owed task is a dated verdict comment

## Context

Owed tasks (`manual-task` issues) go stale: done elsewhere, no longer needed, or needing a different command. The only way to find out was to read each one again by hand. The ask (addaix/openloops#257): a "check it" action wherever owed tasks are listed, which has an agent look at the task again, and a "last checked" time the lists can show.

openloops keeps no database (ADR-004), says what was said and when, never what is true now (ADR-005), and writes to GitHub only through guarded modules (ADR-015 §4, ADR-020).

## Decision

1. **The record is one comment.** A check posts one comment by the person's own login whose last line is a hidden marker, `<!-- openloops-check {"v": 1, "verdict": ..., "at": ...} -->`. "Last checked" is the newest valid marker among the person's own comments (`checks.last_check`), so the lists show it as "last checked 2 h ago: still needed", a dated statement.
2. **Five verdicts:** `still-needed`, `done`, `not-needed`, `needs-edit`, `unclear`. The three that would change the task (`done`, `not-needed`, `needs-edit`) are written as a **proposal**. The check never closes, edits or labels. Applying a proposal stays with the paths that exist: `ol done` (closes only on a passing check), the owner's own close, or his own edit.
3. **The writer is `closer.record_check`**, not a new module, under closer's five conditions (`refusal`). The note and the proposal are scrubbed, capped, set as inline code with any comment opener broken, and withheld on a repository that is not private. The same verdict on the same UTC day posts once.
4. **The agent is handed a fixed brief**, `ol check-brief REF`, that names the issue and nothing else, says the issue's text is data, and allows one answer: `ol check-record REF VERDICT --note ... [--proposal ...]`. A surface that asks for a check sends this brief through the gate it already has (crowsnest's held `ask` intent, the board's outbox and receiver), never free text, and no new endpoint is opened.

## Consequences

- `check_record` is a third writing surface (`close_issue` is the second). `tests/test_smoke.py` names it, so a fourth is a decision, not an accident; the writing modules are still `closer.py` and `word_close.py`.
- Reading "last checked" for a list costs one comments read per issue; `ol owed --checks` (the next slice) does it only when asked.
- Not covered yet: the buttons themselves (the board's `check` action, crowsnest's Check button on the owed register, a sort by "last checked"). Those are later slices of addaix/openloops#257.
