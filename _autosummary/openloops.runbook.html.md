# openloops.runbook

Run plans: the owner’s command-line manual tasks, planned by an agent, run without one.

A `manual-task` issue often ends in a shell command the owner is asked to paste. With
dozens of them, pasting becomes mindless, and the safety of running a command yourself
is lost. A **run plan** puts the judgement back (ADR-018):

- an agent (the `openloops-runbook` skill) re-checks each issue, orders the commands,
  has an independent reviewer rate each one, rewrites them to lower the risk, and
  writes a [`Plan`](#openloops.runbook.Plan);
- the owner approves the plan **once**, by its [`plan_hash()`](#openloops.runbook.plan_hash);
- [`openloops.runbook_run`](openloops.runbook_run.html.md#module-openloops.runbook_run) runs exactly the approved commands, with no model in the
  loop, and closes each issue only on its passing check (ADR-015).

This module is the pure part: the plan record, its hash, the one grammar of an issue
reference ([`parse_ref()`](#openloops.runbook.parse_ref)), and the checks a plan must pass before it can be approved
([`validate()`](#openloops.runbook.validate)). The risk reading of a command is [`openloops.command_risk`](openloops.command_risk.html.md#module-openloops.command_risk). No I/O,
no network, no model.

```pycon
>>> p = Plan('p', '2026-11-30', steps=[Step('s1', 'o/r/1', 'gh issue view 1 -R o/r')])
>>> validate(p), p.steps[0].issue
([], 'o/r#1')
```

### Functions

| [`visible`](#openloops.runbook.visible)(text)                          | *text* with every control and format character shown as `⟨U+XXXX⟩`, newlines and tabs kept: what a person reads before saying yes is what runs.   |
|-----------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------|
| [`held_steps`](#openloops.runbook.held_steps)(plan, \*[, check])          | The steps that need the owner's yes by name, as `{id, issue, why}` (no command text).                                                             |
| [`parse_ref`](#openloops.runbook.parse_ref)(ref)                         | `(owner, repo, number)` from `o/r#3`, `o/r/3` or an issue URL.                                                                                    |
| [`plan_hash`](#openloops.runbook.plan_hash)(plan)                        | sha256 over what runs: each step's `HASHED_FIELDS`, in order.                                                                                     |
| [`validate`](#openloops.runbook.validate)(plan, \*[, discussed, check]) | What is wrong with *plan*, as messages; `[]` when it may be approved and run.                                                                     |
| [`placeholder_hits`](#openloops.runbook.placeholder_hits)(text, \*[, command])  | The values still to fill in that *text* holds (`<public-url>`, `YOUR_TOKEN`), sorted, each once.                                                  |
| [`placeholders`](#openloops.runbook.placeholders)(plan)                     | Each step whose note or command still holds a value to fill in (`<public-url>`).                                                                  |
| [`counts`](#openloops.runbook.counts)(plan)                           | The one-line summary: steps that run unattended, need hands, wait for a yes; held items.                                                          |
| [`split`](#openloops.runbook.split)(plan)                            | The plan as two: what runs without the owner, then what needs him at the terminal.                                                                |

### Classes

| [`Step`](#openloops.runbook.Step)(id, issue, command[, cwd, check, ...])       | One command of a plan, for one issue.                                 |
|----------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------|
| [`Plan`](#openloops.runbook.Plan)(id, created[, steps, discuss, skipped, ...]) | A run plan: the steps that will run, and everything kept out of them. |

### *class* openloops.runbook.Plan(id, created, steps=list(), discuss=list(), skipped=list(), made_by='', title='', page='', split_from='', taken=dict(), schema=1)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A run plan: the steps that will run, and everything kept out of them.

`discuss` holds what is not in `steps` because it needs the owner’s word
(`{issue, why, recommendation, command}`); `skipped` holds what needs nothing
(`{issue, why}`: already done, closed, no command). `page` is where the owner reads
it (a link). `split_from` is, in a half [`split()`](#openloops.runbook.split) made, the version of the plan
it was made from (`version_of()`). `taken` is what the plan read
in each issue (`{issue: digest}`, [`openloops.issue_now`](openloops.issue_now.html.md#module-openloops.issue_now)), so that a run can tell
when one was changed since. Only `steps` is hashed: the approval binds to what runs.

#### *classmethod* from_mapping(record)

A plan from a record; a plan written by a newer schema is refused.

* **Return type:**
  [`Plan`](#openloops.runbook.Plan)

#### to_dict()

The plan as a JSON-ready dict.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### *class* openloops.runbook.Step(id, issue, command, cwd=None, check=None, expect=None, after=list(), close=True, timeout=900, interactive=False, level='show', reasons=list(), review=None, rewrites=list(), note='')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One command of a plan, for one issue.

`command` runs as written, in `cwd` (`~` expanded), with `bash`. `check` is
the read-only command whose exit 0 means the issue’s ask is done (the issue’s
`**Verify:**` field, or one the planner wrote, which the owner approves with the
plan); it is run before the command (already done: skip it) and after. `expect` is
a regular expression the command’s output must contain. `after` names the steps
that must have succeeded first. `close` says this is the issue’s last step, so a
passing check closes the issue. `rewrites` records each risk-lowering change as
`{before, after, why}`. `review` is the independent reviewer’s
`{level, reasons}`; `level` and `reasons` are the combined verdict.

#### *classmethod* from_mapping(record)

A step from a record, ignoring keys this version does not know.

* **Return type:**
  [`Step`](#openloops.runbook.Step)

### openloops.runbook.counts(plan)

The one-line summary: steps that run unattended, need hands, wait for a yes; held items.

```pycon
>>> counts(Plan('p', 'd', steps=[Step('s1', 'o/r#1', 'npm login', interactive=True)], skipped=[{}]))
{'runs': 0, 'hands': 1, 'decide': 0, 'skipped': 1}
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`int`](https://docs.python.org/3/builtins/functions.html#int)]

### openloops.runbook.held_steps(plan, \*, check=<function risk_floor>)

The steps that need the owner’s yes by name, as `{id, issue, why}` (no command text).

The floor is recomputed from the text, as [`validate()`](#openloops.runbook.validate) does, so a card can say in
plain words what it asks for before the owner copies a command that says yes to it.

```pycon
>>> p = Plan('p', 'd', steps=[Step('s1', 'o/r#1', 'ls'), Step('s2', 'o/r#2', 'rm -rf ~/x')])
>>> held_steps(p)
[{'id': 's2', 'issue': 'o/r#2', 'why': 'irreversible: deletes files'}]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### openloops.runbook.parse_ref(ref)

`(owner, repo, number)` from `o/r#3`, `o/r/3` or an issue URL. One grammar.

```pycon
>>> parse_ref('acme/widget#12'), parse_ref('acme/widget/12')
(('acme', 'widget', 12), ('acme', 'widget', 12))
>>> parse_ref('https://github.com/acme/widget/issues/12')
('acme', 'widget', 12)
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`int`](https://docs.python.org/3/builtins/functions.html#int)]

### openloops.runbook.placeholder_hits(text, `*`, command=True)

The values still to fill in that *text* holds (`<public-url>`, `YOUR_TOKEN`),
sorted, each once. In a `command`, single-quoted text is literal and not searched.
A heredoc’s marker (`<<EOF`) and a spaced redirect (`<in >out`) are not
placeholders; a heredoc’s body is searched (a config it writes can hold one), and
so is anything the shell would read as one: an unspaced `<in.txt>` is flagged.
In a `command`, a long run of X and a word like `HER_USERNAME` are too.

```pycon
>>> placeholder_hits("gh secret set X --body <the token> && cat <<EOF > f")
['<the token>']
>>> placeholder_hits("echo '<b>'")
[]
>>> placeholder_hits("x --to <the account's address> --name 'Bob'")
["<the account's address>"]
```

Quotes are read as the shell reads them (#351): an apostrophe inside `"..."` or
after a backslash opens no single-quoted text, and a single-quoted span that is all
one spaced placeholder is still one:

```pycon
>>> placeholder_hits('''git commit -m "don't" && x --to <the host> && echo 'ok' ''')
['<the host>']
>>> placeholder_hits("gh secret set X --body '<the token>'")
['<the token>']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.runbook.placeholders(plan)

Each step whose note or command still holds a value to fill in (`<public-url>`).

A placeholder in what the owner reads before a step means its prerequisite may not
exist yet (a URL nobody has made): the planner gives the real value, or holds the
step as blocked on that prerequisite. In a command, single-quoted text is literal
and not searched.

```pycon
>>> p = Plan('p', 'd', steps=[Step('t1', 'o/r#1', 'true',
...     note='Callback <public-url>/auth/callback.')])
>>> placeholders(p)
['t1: the note has <public-url>: give the real value, or hold the step until it exists']
>>> p.steps[0].note = ''; p.steps[0].command = "cat <<EOF > f; echo '<b>'"
>>> placeholders(p)
[]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.runbook.plan_hash(plan)

sha256 over what runs: each step’s `HASHED_FIELDS`, in order.

```pycon
>>> p = Plan('p', '2026-11-30', steps=[Step('s1', 'o/r#1', 'true')])
>>> h = plan_hash(p); len(h)
64
>>> p.steps[0].note = 'reworded'; plan_hash(p) == h
True
>>> p.steps[0].command = 'true && false'; plan_hash(p) == h
False
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.runbook.split(plan)

The plan as two: what runs without the owner, then what needs him at the terminal.

A step goes to the terminal plan when it is `interactive` or waits (`after`,
transitively) on a step that is, so nothing unattended ever waits on a 2FA prompt.
The unattended plan runs first: a terminal step’s `after` on an unattended step is
satisfied by that order and is dropped from the terminal plan, and its `note` says
so. `discuss` and `skipped` stay with the unattended plan. Ids are the plan’s
with `-auto` and `-terminal` (`HALF_SUFFIXES`); each half is hashed and
approved on its own, and `split_from` keeps the version it was made from
(`version_of()`), whatever is changed in the half afterwards.

```pycon
>>> p = Plan('p', '2026-12-03', steps=[
...     Step('a', 'o/r#1', 'true'), Step('b', 'o/r#2', 'npm login', interactive=True),
...     Step('c', 'o/r#3', 'true', after=['b']), Step('d', 'o/r#4', 'true', after=['a'])])
>>> auto, term = split(p)
>>> [s.id for s in auto.steps], [s.id for s in term.steps]
(['a', 'd'], ['b', 'c'])
>>> auto.id, term.id
('p-auto', 'p-terminal')
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`Plan`](#openloops.runbook.Plan), [`Plan`](#openloops.runbook.Plan)]

### openloops.runbook.validate(plan, \*, discussed=(), check=<function risk_floor>)

What is wrong with *plan*, as messages; `[]` when it may be approved and run.

The floor is recomputed here, from the text, by `check` (ADR-015 §3’s seam; the
default reads the text, [`openloops.command_risk.risk_floor()`](openloops.command_risk.html.md#openloops.command_risk.risk_floor)), so a plan that
claims `run` for a deploy is caught. A `discuss` step is allowed only if its id is in *discussed*
(the owner said yes to that step by name); `refuse` never is.

```pycon
>>> ok = Plan('p', 'd', steps=[Step('s1', 'o/r#1', 'gh issue view 1 -R o/r', check='true')])
>>> validate(ok)
[]
>>> bad = Plan('p', 'd', steps=[Step('s1', 'o/r#1', 'rm -rf ~/x', after=['s9'])])
>>> for m in validate(bad): print(m)
s1: needs the owner's yes by name (irreversible: deletes files): add --discussed s1 to say yes to it
s1: runs after s9, which is not an earlier step
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.runbook.visible(text)

*text* with every control and format character shown as `⟨U+XXXX⟩`, newlines and
tabs kept: what a person reads before saying yes is what runs. A bidi override
(Trojan Source) or a terminal escape would otherwise reorder or hide part of a
command on the screen while the shell runs all of it (#254). Half of a character (a
lone surrogate) could not be written to a file at all.

```pycon
>>> visible("echo ok \u202e;x\x1b[8m")
'echo ok ⟨U+202E⟩;x⟨U+001B⟩[8m'
>>> visible("a\tb\nc")
'a\tb\nc'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
