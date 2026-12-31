# Architecture decision records

These restate the decisions openloops is built on, with the evidence that produced them
left where it belongs. The reasoning is here; the fleet statistics, incident records and
session identifiers that motivated it are not, and never will be — see
[ADR-003](003-the-public-private-boundary.md).

| ADR | Decides | Status |
|---|---|---|
| [ADR-001](001-the-name.md) | The name, and two collisions accepted on purpose | accepted |
| [ADR-002](002-what-the-first-release-contains.md) | What v0.1.0 contains, and what is withheld | accepted |
| [ADR-003](003-the-public-private-boundary.md) | The public/private boundary and the egress rule | accepted |
| [ADR-004](004-loop-state-not-process-state.md) | Loop state, not process state | accepted |
| [ADR-005](005-a-digest-is-dated-never-current.md) | A digest is dated, never current | accepted |
| [ADR-006](006-a-periodic-job-not-a-daemon.md) | A periodic job, not a daemon | accepted |
| [ADR-007](007-the-two-seams.md) | The two seams, and what is deliberately not one | accepted |
| [ADR-008](008-the-board-write-side-lives-in-a-skill.md) | The phone board's write side lives in a skill, not in code | accepted |
| [ADR-009](009-a-self-hosted-board-store.md) | A self-hosted board: the store seam, the rules, the host's login | accepted |
| [ADR-010](010-agents-decide-what-is-reversible-and-clear.md) | Agents decide what is reversible and clearly recommended; the owner can veto | accepted |
| [ADR-011](011-the-board-receiver-is-a-periodic-job-with-a-free-check.md) | The board receiver is a periodic job whose idle ticks cost nothing | accepted |
| [ADR-012](012-the-board-rebuild-is-a-free-timer-job.md) | The board rebuild is a model-free timer job that reuses what it already knows | accepted |
| [ADR-013](013-loops-and-reminders.md) | Loops and reminders a channel holds | accepted |
| [ADR-014](014-the-pile-reads-and-plans-the-caller-writes.md) | The pile: openloops reads and plans, the caller writes | accepted |
| [ADR-015](015-a-manual-task-can-close-itself.md) | A manual task can close itself: the act reports, the check decides, one module writes | accepted |
| [ADR-016](016-a-session-can-be-rendered-as-a-private-page.md) | A session can be rendered as a page: pure, script-free, and private by rule | accepted |
| [ADR-017](017-the-organising-method-is-a-seam.md) | The organising method is a seam; GTD is the only method built | accepted |
| [ADR-018](018-run-plans-approved-once-run-by-code.md) | Run plans: an agent plans the commands, the owner approves the plan once, code runs it | accepted |
| [ADR-019](019-board-facets-and-split-plans.md) | The board's facets are derived, and a run plan splits into what runs without you and what needs you | accepted |
| [ADR-020](020-an-issue-can-close-on-the-owners-spoken-word.md) | An issue can close on the owner's spoken word, relayed by an assistant | accepted |
| [ADR-021](021-a-check-of-an-owed-task-is-a-dated-verdict-comment.md) | A check of an owed task is a dated verdict comment | accepted |
| [ADR-022](022-the-capture-inbox-is-the-pile.md) | The capture inbox is the pile, and a notes file empties into it in two passes | accepted |
| [ADR-023](023-the-board-writes-the-pile-through-signed-plans.md) | The phone board writes the pile: one outbox event, one signed pile plan | accepted |
| [ADR-024](024-a-manual-tasks-body-can-be-repaired.md) | A manual task's body can be repaired: the lint decides, closer writes | accepted |
| [ADR-025](025-questions-and-asks-are-kept-loops.md) | Questions and asks are kept loops: openloops keeps them, crowsnest's register is read, not copied | accepted |
| [ADR-026](026-what-needs-me-is-one-ranked-list.md) | What needs me is one ranked list over sources; the weekly review is a packet built on a schedule | accepted |
| [ADR-027](027-the-icebox-keeps-an-issue-open-and-out-of-the-lists.md) | The icebox keeps an issue open and out of the lists until its revisit date | accepted |
| [ADR-028](028-a-reminder-carries-links-each-channel-its-share.md) | A reminder carries links, and each channel gets its share | accepted |
| [ADR-029](029-steps-in-a-browser-come-with-a-prompt.md) | Steps in a browser come with a prompt, wherever they are written | accepted |
| [ADR-030](030-what-is-at-stake-sets-the-look-of-an-approval.md) | What is at stake sets the look of an approval | accepted |
| [ADR-031](031-what-other-people-owe-comes-from-sources-outside.md) | What other people owe comes from sources outside, read each time and stored nowhere | accepted |
| [ADR-032](032-replies-come-from-the-asks-ledger-on-a-symptom.md) | Replies awaited, replies owed and questions asked come from the asks ledger, on a symptom only | accepted |
| [ADR-033](033-a-triage-is-kept-per-item-and-dimension.md) | A triage is kept, per item and per dimension, so nothing is judged twice | accepted |
| [ADR-034](034-what-was-built-is-a-list-to-try.md) | What was built for you is a list to try, and trying it clears it | accepted |
| [ADR-035](035-a-hand-over-is-answered.md) | A hand-over is answered: taken, declined or done, and what nobody took comes back | accepted |

## Where these came from

openloops was designed before it was built, in a private repository that stays private.
That repository holds the research, the measurements, the incident that produced
[ADR-005](005-a-digest-is-dated-never-current.md), and eighteen ADRs of which these
seven are the ones a user of the package needs. It is not published, because publishing
it would mean publishing a lot of somebody's private working life.

The consequence for contributors is stated in
[ADR-003](003-the-public-private-boundary.md) and worth repeating here: **this repository
cannot accept a bug report containing a real transcript.** Reproductions must be
synthetic, as every fixture in `tests/` is.
