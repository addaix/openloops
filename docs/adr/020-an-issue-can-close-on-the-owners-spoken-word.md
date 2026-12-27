---
status: accepted
date: 2026-12-04
---

# ADR-020 — An issue can close on the owner's spoken word, relayed by an assistant

## Context

openloops reads, and closes a `manual-task` only when its check passes (ADR-015) or after the person approved a run plan (ADR-018). A person who talks to an assistant away from any terminal (voice, a chat on the phone) also wants to say "close that issue, it went elsewhere" and have it done. Refusing leaves the issue open until they are back at a terminal, and they forget. Allowing it through a raw `gh issue close` gives the assistant's model the whole decision, and the model reads text other people wrote, which can ask it to close things.

A close is reversible (reopen) and deletes nothing. Its real harm is quiet: an obligation drops out of `ol owed` and nobody notices.

## Decision

A second writing module, `openloops/word_close.py`, behind one surface, `ol close-issue REPO NUMBER`, closes one issue per call when the person's own word is relayed, and only when every guard holds, in code:

1. the repository is private, nobody but the person has access to it (an organisation's members count; unreadable counts as shared) unless it is listed in `closer.voice_shared_repos`, and its owner is a trusted one (`closer.owners`);
2. the number is an open issue, not a pull request, filed under the person's login;
3. `--expect-title`, words of the title the assistant read back to the person, is in the title, so a misheard number fails;
4. at most five such closes a day (UTC), counted in a local ledger;
5. a `manual-task` closed as `completed` must pass its `**Verify:**` check (`not planned` needs none), so a report alone still never closes an owed task as done. A line that looks like a Verify field but gives no command (prose, a list item, a heading), a second Verify field, a check that is not known to only read, one that cannot fail and one that reads comments (ADR-015 §1) count as not passed; with no field, or one that says no check is possible, the person's word is the evidence;
6. a comment is required; it is scrubbed (`egress.scrub`), capped, and follows a fixed line saying the close came on the person's spoken word and through which assistant;
7. the label `closed-by-voice` could be put on first: a close that no list would find is not made.

**A close is not an answer** (added 2026-12-27). The assistant writes the comment, under the person's login, so its words must never pass for the person's decision. The comment opens with a fixed line that says whose words follow, then gives them as a quote with no live HTML, so nothing in them hides the line; its last line is the marker `<!-- openloops-word-close -->`. On an issue that asks for an answer (a decision or question label, `agent-decided`, the marker of a filed question, a title or ask that puts a question, or a body with options, a recommendation or a default) the comment starts "Closed without an answer to its question", and the person hears it too. A reader of answers in code knows such a comment by `word_close.is_word_close`; agents have the rule in the `openloops-needs-human` skill and the phone board's classifier brief. `ol blocked`, `ol unblocks` and `ol runbook-issue` do not call work free when what it waited for is a decision closed this way (by the plain signs only: a label, a title that starts with "Decide", the marker, options or a recommendation), until its label `closed-by-voice` is taken off, and the veto count leaves such a close as one to read. The close is not refused, because closing a question that no longer matters is a common thing to ask for.

Every close carries the label `closed-by-voice`. `ol voice-log` lists them from GitHub, from any machine, with how to reopen each, so a brief can show them the next morning.

The repository list the assistant may reach is not here: the program that serves the assistant narrows it (a hatchway rule), and this module checks visibility and collaborators again at call time, because a name list cannot see a repository that became public or shared.

## Consequences

- openloops now has two writers (`closer.py`, `word_close.py`) and one writing surface (`close_issue`); `tests/test_smoke.py` names both, so a third is a decision, not an accident.
- Writes go through the person's `gh` login; nothing new is stored but the ledger of counts (`~/.local/share/openloops/word-closes.jsonl`).
- Not covered: issues that other issues are blocked by. A close unblocks them as any close does; `ol blocked` shows what became ready.
