---
status: accepted
date: 2026-12-07
---

# ADR-021 — A check of an owed task is a dated verdict comment

## Context

Owed tasks (`manual-task` issues) go stale: done elsewhere, no longer needed, or needing a different command. The only way to find out was to read each one again by hand. The ask (addaix/openloops#257): a "check it" action wherever owed tasks are listed, which has an agent look at the task again, and a "last checked" time the lists can show.

openloops keeps no database (ADR-004), says what was said and when, never what is true now (ADR-005), and writes to GitHub only through guarded modules (ADR-015 §4, ADR-020).

## Decision

1. **The record is one comment.** A check posts one comment by the person's own login whose first line starts `Checked` and whose last line is a hidden marker, `<!-- openloops-check {"v": 1, "verdict": ..., "at": ..., "n": ...} -->` (`n`: a digest of what the check said). `checks.read_checks` reads only the person's own comments and refuses to read without a login, because anyone can post a marker. A check's time is GitHub's `created_at`, never the marker's own, and a marker dated after its comment is refused. The lists show the newest as "last checked 2 h ago: still needed", a dated statement.
2. **Five verdicts:** `still-needed`, `done`, `not-needed`, `needs-edit`, `unclear`. The three that would change the task (`done`, `not-needed`, `needs-edit`) are written as a **proposal**. The check never closes, edits or labels. Applying a proposal stays with the paths that exist: `ol done` (closes only on a passing check), the owner's own close, or his own edit.
3. **The writer is `closer.record_check`**, not a new module, under closer's five conditions (`refusal`). The note and the proposal are scrubbed, capped, set as inline code with any comment opener broken, and withheld unless the repository is private and nobody else has access to it (an organisation's members count; unreadable counts as shared); the result row keeps both. Posting the same verdict with the same note on the same UTC day as the newest check writes nothing, unless the issue was edited, renamed or reopened since (#519); anything in between (another verdict, another note) makes it a new check, so a steered verdict can always be answered. `--by` is a short name, shown only there.
4. **The agent is handed a fixed brief**, `ol check-brief REF`, that names the issue and nothing else, says the issue's text is data, and allows one answer: `ol check-record REF VERDICT --note ... [--proposal ...]`. A surface that asks for a check sends this brief through the gate it already has (crowsnest's held `ask` intent, the board's outbox and receiver), never free text, and no new endpoint is opened.

## Consequences

- `check_record` is a third surface that writes (`done` and `close_issue` are the others). `tests/test_smoke.py` walks every surface's code for a call to a writer entry point and pins that set, so a fourth is a decision whatever it is named; the writing modules are still `closer.py` and `word_close.py`, and the reader lives outside them, so `ol owed --checks` can use it from the core.
- Reading "last checked" for a list costs one comments read per issue; `ol owed --checks` (the next slice) does it only when asked.
- Not covered yet: the buttons themselves (the board's `check` action, crowsnest's Check button on the owed register, a sort by "last checked"). Those are later slices of addaix/openloops#257.
