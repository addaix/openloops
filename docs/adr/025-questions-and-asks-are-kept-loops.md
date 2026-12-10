---
status: accepted
date: 2026-12-10
---

# ADR-025 — Questions and asks are kept loops: openloops keeps them, crowsnest's register is read, not copied

## Context

Two kinds of open loop lived only in tools that forget:

- **A question the person typed into a session.** crowsnest's questions register pairs it with the reply its turn ended with, knows which answers were probably not read, and shows it for two weeks. After that the question leaves the register, answered or not.
- **An ask a session made of the person**: a decision, a question or a manual step, written in the session's ledger (`open questions:`) or said at the end of its last turn. A live-session triage shows it while it can see it; nothing keeps it.

An earlier attempt made the second kind into items by reading the live-session triage list, and was closed after a review on live data. It taught four lessons, each now a test:

1. **Read each ledger and transcript directly.** Triage files a busy session as "working" before it reads the ledger, so a standing ask disappeared whenever its session was busy and came back later.
2. **A "said at" can be a bare date.** Dropping it ranked those asks as the oldest.
3. **A ledger heading, or the word "none", is not an ask.**
4. **Asks rank below escalations.** Given the "today" band, they pushed every escalation out of view.

## Decision

### 1. One record, two directions, kept until resolved

`openloops.asks.Ask` holds both directions (`asked_by: person | session`), with `kind` (`decision`, `manual`, `question`), the words, `said_at` and its basis, the session, the turn (the prompt record's id; its page anchor is `t-<id>`, [ADR-016](016-a-session-can-be-rendered-as-a-private-page.md)), links, the issue references the words name, and `severity: review`, the band below `today`.

A record is listed while `open` (nobody answered) or `unread` (a person's question was answered and the answer probably not read). It is resolved as `answered`, `filed` (it names an open `manual-task` issue, which the board already shows), `dropped` (the person said so: `ol asks-drop`) or `withdrawn` (the session's ledger stopped listing it, or a later turn replaced it). Nothing is forgotten for not being seen: a source whose scope could not be read, or a question past the register's window, leaves the record as it was. Resolved records are kept a while so a source still showing them does not bring them back; `dropped` and `filed` are never undone by a reading.

Records are JSON files under `<data dir>/asks/records/`, one per ask, through a `MutableMapping` seam.

### 2. The person's questions come from crowsnest's register, read through a seam

The register stays in crowsnest. It knows what openloops does not and should not: every home, which first prompts were a parent session's brief, whether a turn is still running, an answer given in another session, and the person's read marks. openloops runs `crowsnest questions --json --all-homes` (reads only, calls no model) and keeps the rows that are open loops. This is the recommendation of the design note behind the register (the register is not moved into openloops), with one change: the board now shows the questions, as records openloops keeps, since the owner asked for them beside the tasks.

When crowsnest is not installed, the source reports that and the other sources still run. There is no second register in openloops.

### 3. A session's asks are read from its ledger and its transcript, directly

- **The ledger**: the `open questions` field only, one ask per bullet (a one-line value is one ask). The free part below the first heading, a `Label:` line, an empty field and "none" are not asks. A bullet may carry its own time (`2026-12-04 · ...`), else it takes the time the ledger was written; a bare date is a time.
- **The transcript**: what the last turn said at the end of its reply, when the person typed in that session at some point and has not typed since (a later typed prompt answers it in conversation), and the turn was not answering another session. A session whose ledger lists asks is not also read here: the ledger is the session's own list.

The ledger format belongs to crowsnest, but it is a plain file with documented fields, and openloops cannot import crowsnest (crowsnest imports openloops). Reading one field is reading a format, not copying a parser.

### 4. Reached through `tools.py`, cheap by default

`tools.asks(refresh=False, state="listed", asked_by=None)` returns `{asks, counts, refreshed_at, sources, withheld}`. Without `refresh` it reads only the kept records: no subprocess, no network, no model, so the board's Needs me job can call it every hour. `refresh=True` (`ol asks --refresh`) reads every source once, then one `gh` search for the owed issues the asks may name. Credential-shaped text is withheld per field before a row leaves.

The board shows asks through the Needs me view, which maps each listed ask to one row below escalations; openloops writes no board file of its own for them.

## Seams

| Seam (keyword of `asks.refresh`) | Default | The replacement that already exists |
|---|---|---|
| `store=` | JSON files under the data dir | any `MutableMapping[str, str]` (a dict in tests) |
| `questions=` | `crowsnest questions --json --all-homes` | any callable returning register-shaped rows |
| `ledgers=` | the ledger folder (`$CROWSNEST_DATA_DIR/ledger`, else XDG) | a mirror of another machine's ledgers |
| `transcripts=` | every Claude Code home's `projects` folder, with a per-file cache | a turn store that outlives deleted transcripts |
| `filed=` | one `gh` search per owner for open `manual-task` issues | `owed()` with verification |

## Consequences

- An unanswered question, or an ask a session left in its ledger, stays listed until something says it was answered, filed or dropped.
- openloops now runs one local read-only command (`crowsnest questions`) during a refresh. It calls no model and reaches no network.
- The transcript reading is a heuristic and errs toward precision: only the last paragraph of the last turn, sentences that end in a question mark or hand something over, no negations. An ask said earlier in a reply and followed by a statement is missed; the ledger is the session's reliable channel.
- Asks whose words name an owed issue are counted once, as that issue.

## Alternatives considered

- **Read the live-session triage list.** Rejected by the closed attempt's review (lesson 1).
- **Move the register into openloops.** It would bring crowsnest's knowledge of homes, live sessions and read marks into a package that reads files and keeps loops. The split works; only persistence was missing.
- **Make each ask a `Loop` (ADR-013).** A loop is a commitment with a reminder and an organising method's place; an ask is a reading of what was said, resolved by later readings. The board can turn an ask into a loop or a capture later, through the existing paths.
