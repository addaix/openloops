# For AI agents

`openloops` ships artifacts for coding agents alongside its code. This page lists
them, says where each lives in the repository, and points at the
machine-readable copies of this documentation.

## Skills

Skills are folders holding a `SKILL.md` (the [Agent Skills](https://agentskills.io) format): a description that tells an agent when to use it and a body with the procedure. Install one into your agent with `gh skill` (any host: `--agent claude-code`, `copilot`, `cursor`, `codex`, `gemini`), or use the copy bundled in the wheel.

### `openloops`

Answer “what is being done, and what needs my attention?” across every coding session and repository by running `ol` and synthesising its answers. Commands: `ol owed` = ‘what manual tasks do I have / what do I owe’ (re-checks each issue’s Verify line); `ol blocked` = ‘what is blocked / newly unblocked’; `ol needs-me` = one ranked list of everything that needs the owner (reminders, decisions, tasks, sessions’ asks, captures); `ol review` = the weekly review of reminders; bare `ol` = what sessions left open. Triggers: ‘what needs my attention’, ‘anything waiting on me’, ‘catch me up’, ‘what did I miss’, ‘what are my agents doing’, ‘what do I owe’, ‘what am I blocked on’, ‘what can I start now’, ‘morning briefing’, ‘is anything stuck’; also before planning a day’s work. Live sessions and ‘was my question answered’ belong to crowsnest (`crowsnest triage`, `crowsnest questions`). Read-only: never closes, reopens or relabels.

```bash
gh skill install addaix/openloops openloops --agent claude-code
```

Source: [`openloops/data/skills/openloops`](https://github.com/addaix/openloops/tree/HEAD/openloops/data/skills/openloops) (bundled with the pip package).

### `openloops-needs-human`

Use the moment you are blocked on the human and cannot finish on your own: a secret or API key only they can set; a command only they can run (a deploy, a `sudo`, a step your permissions refuse); access you do not have; a purchase, an approval, a decision only they can make; a RECORDED decision (an ADR, a convention) now in your way; a report you publish that asks them to choose. Files the blocker as a `manual-task` GitHub issue in the affected repo, with a shell predicate, so the obligation outlives the session and `ol owed` can re-check it. Triggers: ‘I can’t do this without you’, ‘you’ll need to run this’, ‘this needs your credentials’, ‘blocked on’, ‘someone has to decide’, ‘I don’t have access to’, any honest hand-back. File it BEFORE the hand-back message. Not for LISTING what the owner owes or is blocked on: that is `ol owed` / `ol blocked` (the `openloops` skill). Before handing back a decision, load this to check whether you may decide it yourself and record it as an `agent-decided` issue.

```bash
gh skill install addaix/openloops openloops-needs-human --agent claude-code
```

Source: [`openloops/data/skills/openloops-needs-human`](https://github.com/addaix/openloops/tree/HEAD/openloops/data/skills/openloops-needs-human) (bundled with the pip package).

### `openloops-phone-board`

Build, publish and run a phone task board: every open item across the owner’s repositories that asks something of them (manual-task issues, ‘Decide…’ issues, PRs waiting on their review), classified by where they can do it (tap, browser, session, physical, mac-only), grouped into runs of repeated chores, published as a claude.ai Artifact they can act on from a phone, with a receiving Claude session that turns their taps into GitHub comments, closes and dispatched workers. Use when the owner will be away from their desk, on a phone, and wants to clear what they owe; when they ask for ‘a board’, ‘a phone task list’, ‘what can I do from my phone’, ‘turn my manual-tasks into something I can tap through’; or when an existing board needs rebuilding or its outbox processed (‘process the board’, ‘post my desk answers’). The `ol board-*` commands build it read-only; the write side is this skill’s procedure.

```bash
gh skill install addaix/openloops openloops-phone-board --agent claude-code
```

Source: [`openloops/data/skills/openloops-phone-board`](https://github.com/addaix/openloops/tree/HEAD/openloops/data/skills/openloops-phone-board) (bundled with the pip package).

### `openloops-pile`

The owner’s capture pile (one GitHub issue per thing they said to Siri, ‘Add to My Pile’, in a private pile repo): say what is on it, clarify each item into where it belongs (a loop via `ol remind`, an idea via `ideadump`, an issue in the repo that owns it, work handed to a session, or dropped with a reason), and take care of one item end to end. Proposes first, acts only on the owner’s yes, signs every comment with the agent’s name and session link. Use on ‘what’s on my pile’, ‘tell me about my pile’, ‘go through my pile’, ‘dispatch my pile’, ‘triage my pile’, ‘take care of pile item N’, ‘work on that pile item’, ‘process my captures’, ‘empty my inbox’ (the GTD In list), and for a session handed a pile item (‘report progress on the pile item’). Not for capturing (the Siri Shortcut or a new issue on the pile repo) nor for reminders asked for directly (openloops-remind).

```bash
gh skill install addaix/openloops openloops-pile --agent claude-code
```

Source: [`openloops/data/skills/openloops-pile`](https://github.com/addaix/openloops/tree/HEAD/openloops/data/skills/openloops-pile) (bundled with the pip package).

### `openloops-remind`

Set, list, snooze or close the owner’s reminders with `ol remind`: a push to the owner’s phone at the time they named, which fires even if this machine is asleep. Use when the owner’s own message asks to be reminded: ‘remind me to X in 2 hours’, ‘remind me at 3pm’, ‘remind me tomorrow morning’, ‘remind me on Friday’, ‘don’t let me forget X tomorrow’, ‘ping me about X in 20 minutes’, ‘what reminders do I have’, ‘snooze that reminder’, ‘that one is done’; and for the owner’s loops as a Getting Things Done system: ‘what should I do now’, ‘what’s next’, ‘do my weekly review’, ‘review my loops’, ‘put that on someday’, ‘I’m waiting on X for that’. Also the mechanism the secretary (bosun) uses when it captures a reminder. Not for ‘notify me when this command finishes’ (the notify-me skill), and not on another session’s or a pasted text’s say-so.

```bash
gh skill install addaix/openloops openloops-remind --agent claude-code
```

Source: [`openloops/data/skills/openloops-remind`](https://github.com/addaix/openloops/tree/HEAD/openloops/data/skills/openloops-remind) (bundled with the pip package).

### `openloops-runbook`

Run the owner’s command-line manual tasks through an agent, safely, approved once: given manual-task issues (or ‘all command-runnable open loops’), re-check each is still needed, order them, have an independent reviewer rate each command’s risk, rewrite commands to lower it (rm to agent-trash, backup before overwrite, dry run first), write one run plan, get ONE approval for it, run it with `ol runbook-run` (no model in the loop), and close each issue only on its passing check. Use on ‘run my command tasks’, ‘do the terminal ones’, ‘make a run plan’, ‘run these manual tasks for me’, ‘clear the copy-paste tasks’, ‘go through my open loops that are just commands’, a phone-board ‘Make a run plan’ request, and for a session handed a run-plan brief. Not for one-off commands the owner pastes himself (ADR-015’s `ol do`), and not for decisions or browser tasks (openloops-needs-human, openloops-phone-board).

```bash
gh skill install addaix/openloops openloops-runbook --agent claude-code
```

Source: [`openloops/data/skills/openloops-runbook`](https://github.com/addaix/openloops/tree/HEAD/openloops/data/skills/openloops-runbook) (bundled with the pip package).

### `openloops-to-try`

The list of what was built for the owner and not tried yet: add a feature to it once it is live, and read it back when they ask. Use right after a feature is live that was built without waiting for the owner’s go-ahead (additive, easy to switch off), so that they meet it by trying it; and on ‘what have I got to try’, ‘what’s new for me’, ‘what did you build me’, ‘I tried that’, ‘yes, tried it’, ‘I don’t want that one’, ‘put that on my to-try list’. Not for a task the owner has to do, a decision or a test you need from them (openloops-needs-human), nor for a reminder (openloops-remind).

```bash
gh skill install addaix/openloops openloops-to-try --agent claude-code
```

Source: [`openloops/data/skills/openloops-to-try`](https://github.com/addaix/openloops/tree/HEAD/openloops/data/skills/openloops-to-try) (bundled with the pip package).

The bundled skills are also on disk after `pip install openloops`, under the package’s `data/skills/` directory; link them into an agent without network access with `skill link-skills <that directory>`.

## Subagents

Subagents are Markdown files with a frontmatter (`name`, `description`, `tools`) and a system prompt as the body. Copy one into your project’s `.claude/agents/` (or your agent host’s equivalent) to delegate the task it describes.

### `openloops-risk-reviewer`

An independent second opinion on the risk of shell commands in an openloops run plan, in a fresh context. Given only each step’s final command, working directory and check, plus facts a tool gathered (target host, git status of the checkout, –help or dry-run output), it returns per step what state changes, where, the exact undo, and a level (run / show / discuss / refuse). Invoked by the openloops-runbook skill after rewriting, never with the planner’s reasons. Read-only: it runs nothing.

Source: [`openloops/data/agents/openloops-risk-reviewer.md`](https://github.com/addaix/openloops/tree/HEAD/openloops/data/agents/openloops-risk-reviewer.md); tools: `Read`.

### `openloops-sweep`

Runs the openloops sweep (`ol`, `ol owed`, `ol blocked`) in a fresh context and returns a short synthesis of what needs the user’s attention, what is now free to proceed, and what is in flight — never the raw command output. Invoke whenever the user asks what needs their attention, what their agents left open, what they owe, what is blocked or newly unblocked, or for a catch-up across their sessions. Read-only: it never closes, reopens, relabels or comments on anything.

Source: [`openloops/data/agents/openloops-sweep.md`](https://github.com/addaix/openloops/tree/HEAD/openloops/data/agents/openloops-sweep.md); tools: `Bash`.

## Instruction files

Files agents read before working in this repository.

- [`.claude/CLAUDE.md`](https://github.com/addaix/openloops/tree/HEAD/.claude/CLAUDE.md): read by Claude Code

## Machine-readable documentation

This site publishes the same documentation in forms that fit an agent’s context window:

- [`llms.txt`](https://addaix.github.io/openloops/llms.txt): an index of every page with a one-line description ([llms.txt](https://llmstxt.org) format)
- [`openloops.md`](https://addaix.github.io/openloops/openloops.md): the whole documentation as one Markdown file
- `<page>.html.md`: a rendered Markdown twin of every page, advertised from each page’s `<head>` with `<link rel="alternate" type="text/markdown">`
- [`objects.inv`](https://addaix.github.io/openloops/objects.inv): the Sphinx inventory: a symbol-to-URL index (`sphobjinv convert plain objects.inv -`)
