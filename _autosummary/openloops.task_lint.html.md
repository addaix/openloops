# openloops.task_lint

The manual-task body validator (ADR-024): what is wrong with one body, and what repairs it.

Pure: no I/O, no model, no network. [`check_task()`](#openloops.task_lint.check_task) returns [`Finding`](#openloops.task_lint.Finding) rows (a
stable `code`, a `level`, a one-line `message` that says the fix, who can `repair`
it); [`repair_task()`](#openloops.task_lint.repair_task) applies only the repairs that need no judgement and no words from
anyone (`repair == "auto"`) and says what it left. A body is *filed* when a `ref` is
given (the issue exists, so its Run line can be named); without one it is a draft.

What is checked, by code:

- `verify-missing`, `verify-refused`, `verify-prose-condition`: the `**Verify:**`
  predicate is run unattended, so it must exist, be read-only, and *exit* non-zero when the
  task is not done (`` `cmd` prints `3` `` exits 0 whatever it prints).
- `vacuous-verify`: the Verify command cannot fail ([`openloops.vacuous`](openloops.vacuous.html.md#module-openloops.vacuous)): an
  error when it is certain (`df -h /tmp`, `... | head`, `... || true`, a grep over
  the issue’s own text), a warning when it is likely (`grep -q allowed` also matches
  `"allowed": false`; a device listing that shows simulators). Also a warning for a check
  that reads comments, which cannot tell the person’s answer from an agent’s (ADR-015 §1).
  `ol done` and `ol owed` refuse to read such a check at either level (#400).
- `run-line-missing`: a shell block, or a task done by hand with a Verify command
  (`openloops.obligations.done_by_hand()`), so `ol runbook-issue` should be the
  first line. A task with neither (a decision, a step nobody can check) gets no line:
  the runbook would have nothing to run and nothing to close it by.
- `fence-untagged`: a command in a fence that names no language, so the runbook never
  sees it (`openloops.obligations.untagged_command_fences()`); the repair tags it
  `bash`, and the Run it line follows.
- `run-line-inline`: the runbook command sits inline on the Run it line (the older form),
  not alone in a fenced block the owner can copy in one tap; the repair moves it.
- `command-inline`: the step says “run this” but the command is not in a shell block.
  Not reported on a decision’s own fields and Options list, in a quoted, struck or
  history section (a heading opening with a word of `HISTORY_WORDS`), on a run that is
  a noun or a state, one an agent or a machine does, an index entry, a place in an app or
  a step on a device (#345).
- `not-runnable`: `ol runbook-issue` would refuse the command the body hands out (a
  **Run it:** line over inline code only, a placeholder in a block, a step the risk floor
  refuses, a Verify that writes; [`openloops.obligations.not_runnable()`](openloops.obligations.html.md#openloops.obligations.not_runnable)). Only under
  a Run it line, which promises the run.
- `goes-on`: a command block goes on after a command in it that failed, so a batch leaves
  the task out ([`openloops.block_failures`](openloops.block_failures.html.md#module-openloops.block_failures)). It says how to write the block instead.
  It does not find every such block, and looks only under a Run it line.
- `browser-prompt-missing` / `browser-prompt-unsafe`: browser steps in a list item or
  the Ask line need a `**Browser prompt:**` for Claude in Chrome, with stop rules; the
  escape hatch is `**Browser prompt:** none: <reason>`. Blocking (an error) only when a
  step holds a *console* URL; otherwise a warning, because a phone, a webcam or a decision
  text that says “button” is not browser work.
- `run-line-inline`: the runbook command sits inline on the Run it line (the older
  form), not alone in a `text` block the owner can copy in one tap.
- `expected-cost-missing`: the Ask or a step in a list asks to rotate, revoke, purge or
  harden something, and the body lacks one of the four lines that say what is at stake
  ([`openloops.security_chore`](openloops.security_chore.html.md#module-openloops.security_chore)). Always a warning: it never stops a filing. The escape
  hatch is `**Expected cost:** none: <reason>`. The four lines themselves are no steps:
  no check here reads an ask in them.
- `marker-not-last`, `labels-differ` (auto when the body gives a label the issue
  lacks: `closer.repair_body` adds it, and takes `do/run` off when the body gives
  `do/hands`; any other task label the body does not give is the owner’s to keep or
  remove).

Repairs are additive (every old line survives except a stale `**Run it:**` section:
its field line, its `text` block holding only the runbook command, its fallback line)
and idempotent. The drafted Browser prompt hands the issue’s own step lines verbatim to Claude
in Chrome inside fixed guard rails; no model writes it. The lists that drive detection are
module data (`CONSOLE_HOSTS`, `UI_VERBS` …): a miss is one entry and one test row.

```pycon
>>> body = "**Ask:** x\n**Verify:** `echo 3` prints `3`"
>>> [f.code for f in check_task(body)]
['verify-prose-condition']
>>> repair_task("```bash\nls\n```\n**Verify:** `test -f x`", "a/b#1").applied
('run-line-missing',)
```

### Module Attributes

| [`AUTO_REPAIRS`](#openloops.task_lint.AUTO_REPAIRS)   | What [`repair_task()`](#openloops.task_lint.repair_task) may do with no judgement and no words from anyone.   |
|-----------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------|

### Functions

| [`browser_prompt_draft`](#openloops.task_lint.browser_prompt_draft)(body, \*[, title])    | A `**Browser prompt:**` field drafted from the body's own step lines, or `""` when no step holds a console URL to start from (see `_draft_block()`).                            |
|---------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`browser_steps`](#openloops.task_lint.browser_steps)(body)                        | The lines of *body* that ask for work in a web console: list items and the Ask line, outside code and `<details>`, minus negated lines, the agent's own steps and device steps. |
| [`check_task`](#openloops.task_lint.check_task)(body, \*[, ref, labels])        | Everything wrong with one manual-task body.                                                                                                                                     |
| [`repair_task`](#openloops.task_lint.repair_task)(body, ref, \*[, codes, title]) | *body* with every `auto` repair applied: the Run line put back, a drafted Browser prompt, stop rules appended to one that lacks them, the marker moved last.                    |

### Classes

| [`BrowserStep`](#openloops.task_lint.BrowserStep)(text[, url, console, source, line])   | A line that asks for work in a web console: `url` its first console URL (`""` for none), `console` whether it has one, `source` `"ask"` or `"list"`.                |
|----------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`Finding`](#openloops.task_lint.Finding)(code, level, message[, repair, evidence]) | One thing wrong with a body.                                                                                                                                        |
| [`Repair`](#openloops.task_lint.Repair)(body[, applied, left])                     | The outcome of [`repair_task()`](#openloops.task_lint.repair_task): the new `body`, the codes `applied` and the error/warning codes `left` for a writer. |

### openloops.task_lint.AUTO_REPAIRS *= frozenset({'browser-prompt-missing', 'browser-prompt-unsafe', 'fence-untagged', 'labels-differ', 'marker-not-last', 'run-line-inline', 'run-line-missing'})*

What [`repair_task()`](#openloops.task_lint.repair_task) may do with no judgement and no words from anyone.

### *class* openloops.task_lint.BrowserStep(text, url='', console=False, source='list', line=0)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A line that asks for work in a web console: `url` its first console URL (`""`
for none), `console` whether it has one, `source` `"ask"` or `"list"`.

### *class* openloops.task_lint.Finding(code, level, message, repair='', evidence=())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One thing wrong with a body. `repair` says who can fix it: `auto`
([`repair_task()`](#openloops.task_lint.repair_task)), `author` (only a writer), `""` (nothing to do here).

#### as_dict()

The finding as a flat JSON-ready dict.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`object`](https://docs.python.org/3/builtins/functions.html#object)]

### *class* openloops.task_lint.Repair(body, applied=(), left=())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The outcome of [`repair_task()`](#openloops.task_lint.repair_task): the new `body`, the codes `applied` and the
error/warning codes `left` for a writer.

### openloops.task_lint.browser_prompt_draft(body, `*`, title='')

A `**Browser prompt:**` field drafted from the body’s own step lines, or `""`
when no step holds a console URL to start from (see `_draft_block()`).

```pycon
>>> d = browser_prompt_draft("**Ask:** make a page\n1. Go to https://dash.cloudflare.com/profile and click Save")
>>> "Start at: https://dash.cloudflare.com/profile" in d and "Stop and hand over" in d
True
>>> browser_prompt_draft("1. click the button")
''
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.task_lint.browser_steps(body)

The lines of *body* that ask for work in a web console: list items and the Ask line,
outside code and `<details>`, minus negated lines, the agent’s own steps and device
steps.

```pycon
>>> s = browser_steps("**Ask:** x\n1. Go to https://dash.cloudflare.com/profile and click Save")
>>> [(x.console, x.url) for x in s]
[(True, 'https://dash.cloudflare.com/profile')]
>>> browser_steps("- Tap the button on your iPhone")
()
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`BrowserStep`](#openloops.task_lint.BrowserStep), [`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis)]

### openloops.task_lint.check_task(body, `*`, ref=None, labels=None)

Everything wrong with one manual-task body. Pure.

`ref=None` means a draft: the Run line cannot be checked yet. `labels=None` skips
the label check.

```pycon
>>> [f.code for f in check_task("**Ask:** x")]
['verify-missing']
>>> check_task("**Verify:** `test -f x`")
()
>>> [f.code for f in check_task("```bash\nls\n```\n**Verify:** `test -f x`", ref="a/b#1")]
['run-line-missing']
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`Finding`](#openloops.task_lint.Finding), [`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis)]

### openloops.task_lint.repair_task(body, ref, `*`, codes=frozenset({'browser-prompt-missing', 'browser-prompt-unsafe', 'fence-untagged', 'labels-differ', 'marker-not-last', 'run-line-inline', 'run-line-missing'}), title='')

*body* with every `auto` repair applied: the Run line put back, a drafted Browser
prompt, stop rules appended to one that lacks them, the marker moved last. Additive
and idempotent (a second run changes nothing); never touches the Verify, the Ask, a
command or a label.

```pycon
>>> r = repair_task("```bash\nls\n```\n**Verify:** `test -f x`\n<!-- needs-human -->\nmore", "a/b#1")
>>> r.applied
('run-line-missing', 'marker-not-last')
>>> repair_task(r.body, "a/b#1").body == r.body
True
```

* **Return type:**
  [`Repair`](#openloops.task_lint.Repair)
