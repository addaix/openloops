# openloops.runbook_issue

One manual-task issue, from its number to a reviewed run plan, with no agent in between.

ADR-018 amendment (2026-12-04). The `openloops-runbook` skill plans many issues at once
and rewrites their commands; for **one** issue whose body already carries the command, an
agent in between costs the owner more attention than it saves. `ol runbook-issue REF`
does the planner’s mechanical part in code and keeps the parts that matter:

- **still needed?** the issue must be open, a `manual-task`, filed by the owner’s own
  login, and waiting on no open issue; and every step’s check is the issue’s own
  `**Verify:**` line, so a task that is already done runs nothing;
- **safe?** the deterministic floor ([`openloops.command_risk.risk_floor()`](openloops.command_risk.html.md#openloops.command_risk.risk_floor)), then the
  independent reviewer (the shipped `openloops-risk-reviewer` agent, run as
  `claude -p`), which can only raise a level; a weak check means the issue is not closed;
- **run, watched**: the plan is shown, the owner’s one yes approves it at its hash, and
  [`openloops.runbook_run`](openloops.runbook_run.html.md#module-openloops.runbook_run) runs it at his terminal;
- **done?** the Verify line is run again, and [`openloops.closer`](openloops.closer.html.md#module-openloops.closer) closes the issue only
  when it passes.

Pure: [`plan_from_issue()`](#openloops.runbook_issue.plan_from_issue), [`apply_review()`](#openloops.runbook_issue.apply_review), [`review_prompt()`](#openloops.runbook_issue.review_prompt),
[`parse_review()`](#openloops.runbook_issue.parse_review). I/O: [`gather_facts()`](#openloops.runbook_issue.gather_facts), [`claude_reviewer()`](#openloops.runbook_issue.claude_reviewer). Imported by
nothing in the core; `tools.runbook_issue` loads it lazily. [`claude_reviewer()`](#openloops.runbook_issue.claude_reviewer) is
the one place openloops asks a model, and only when the owner runs this command.

### Module Attributes

| [`DFLT_REVIEW_MODEL`](#openloops.runbook_issue.DFLT_REVIEW_MODEL)   | The reviewer runs on the strongest tier (the agent definition says `model: opus`).   |
|----------------------------------------------------------------------|--------------------------------------------------------------------------------------|
| [`DFLT_REVIEW_TIMEOUT`](#openloops.runbook_issue.DFLT_REVIEW_TIMEOUT) | Seconds the reviewer may take before the plan is refused for want of a review.       |

### Functions

| [`plan_id`](#openloops.runbook_issue.plan_id)(ref)                                  | The plan id for an issue: one plan per issue, replaced when planned again.                                                                                                                                                                                                                                                                                                                                                                               |
|------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`plan_from_issue`](#openloops.runbook_issue.plan_from_issue)(issue, \*[, keep_open, ...])  | A plan of one step per shell block of *issue*'s body, in order, each checked first by the issue's own `**Verify:**` line.                                                                                                                                                                                                                                                                                                                                |
| [`batch_id`](#openloops.runbook_issue.batch_id)(refs[, also])                        | The plan id of a batch: the same set of issues is the same batch, in any order.                                                                                                                                                                                                                                                                                                                                                                          |
| [`merge_plans`](#openloops.runbook_issue.merge_plans)(plans, \*[, also, in_order, ...]) | One plan from several one-issue plans, run one after another.                                                                                                                                                                                                                                                                                                                                                                                            |
| [`gather_facts`](#openloops.runbook_issue.gather_facts)(plan, \*[, run, help_of])        | Facts a tool gathered for each step, for the reviewer: the hosts it reaches by `ssh`, for each folder it works in that is a git checkout, its status and remote, and the head of the help of a program it cannot know (else it judges a command by its name), and the text of a script it starts, which is read, not started ([`openloops.command_syntax.help_text()`](openloops.command_syntax.html.md#openloops.command_syntax.help_text)). |
| [`review_prompt`](#openloops.runbook_issue.review_prompt)(plan, facts)                    | What the reviewer is given: each step's command, folder and check, and the facts.                                                                                                                                                                                                                                                                                                                                                                        |
| [`parse_review`](#openloops.runbook_issue.parse_review)(text, \*, ids)                   | The reviewer's JSON list, one object per step id in *ids*; an error otherwise.                                                                                                                                                                                                                                                                                                                                                                           |
| [`apply_review`](#openloops.runbook_issue.apply_review)(plan, reviews)                   | *plan* with each step's `review` stored and its level raised to the reviewer's.                                                                                                                                                                                                                                                                                                                                                                          |
| [`claude_reviewer`](#openloops.runbook_issue.claude_reviewer)(\*[, claude, model, timeout]) | The default reviewer: the shipped `openloops-risk-reviewer` instructions, run as `claude -p` with no tools and no saved session.                                                                                                                                                                                                                                                                                                                         |
| [`newer_commands`](#openloops.runbook_issue.newer_commands)(body, comments)                | Each shell block a comment gives that the body does not, oldest first.                                                                                                                                                                                                                                                                                                                                                                                   |
| [`trusted_newer_command`](#openloops.runbook_issue.trusted_newer_command)(issue, login)           | The newest shell block that a comment of *login* alone gives and the body does not, or `None` (#276).                                                                                                                                                                                                                                                                                                                                                    |
| [`trusted_newer_verify`](#openloops.runbook_issue.trusted_newer_verify)(issue, login)            | The newest `**Verify:**` predicate that a comment of *login* alone gives and the body does not, or `None` (#276): the same provenance rule as [`trusted_newer_command()`](#openloops.runbook_issue.trusted_newer_command).                                                                                                                                                                                                                                  |
| [`read_stale_verifies`](#openloops.runbook_issue.read_stale_verifies)(owners, \*, login[, ...]) | As [`read_stale_commands()`](#openloops.runbook_issue.read_stale_commands), for the `**Verify:**` predicate.                                                                                                                                                                                                                                                                                                                                              |
| [`read_stale_commands`](#openloops.runbook_issue.read_stale_commands)(owners, \*, login[, ...]) | `{"owner/repo#N" (lower case): the current command}` for each open *label* issue of *owners* whose command was corrected in a comment by *login* alone (one GraphQL search per owner).                                                                                                                                                                                                                                                                   |
| [`comment_bodies`](#openloops.runbook_issue.comment_bodies)(ref, \*[, gh, history])        | The comments of issue *ref* posted after its body was last edited, oldest first.                                                                                                                                                                                                                                                                                                                                                                         |
| [`comments_since_edit`](#openloops.runbook_issue.comments_since_edit)(ref, \*[, gh, history])   | [`comment_bodies()`](#openloops.runbook_issue.comment_bodies) with each comment's author and the others who edited it: `[{body, author, editors}]`, oldest first; a deleted account is `"ghost"`.                                                                                                                                                                                                                                                    |
| [`foreign_editors`](#openloops.runbook_issue.foreign_editors)(history, login)               | Who, other than *login*, edited the issue's body: its text is then not only the person's own, and a command in it is not theirs to run from a plan (#189).                                                                                                                                                                                                                                                                                               |
| [`foreign_edit_refusal`](#openloops.runbook_issue.foreign_edit_refusal)(ref, history, login, \*) | Why issue *ref*'s body is not the person's own text to run, or `""` (#189).                                                                                                                                                                                                                                                                                                                                                                              |
| [`issue_history`](#openloops.runbook_issue.issue_history)(ref, \*[, gh])                  | Issue *ref*'s body edits and comments, as GitHub's GraphQL gives them (one read).                                                                                                                                                                                                                                                                                                                                                                        |

### openloops.runbook_issue.DFLT_REVIEW_MODEL *= 'opus'*

The reviewer runs on the strongest tier (the agent definition says `model: opus`).

### openloops.runbook_issue.DFLT_REVIEW_TIMEOUT *= 300*

Seconds the reviewer may take before the plan is refused for want of a review.

### openloops.runbook_issue.apply_review(plan, reviews)

*plan* with each step’s `review` stored and its level raised to the reviewer’s.

A review can only raise a level. No undo named, or none by its words or its
`stakes`, means `discuss`. A weak check on the
issue’s last step means the issue is not closed by this run (`close: false`).

```pycon
>>> p = Plan('p', 'now', steps=[Step('s1', 'o/r#1', 'echo hi', level='run')])
>>> q = apply_review(p, [{'id': 's1', 'level': 'show', 'undo': 'none',
...                       'weak_check': True}])
>>> q.steps[0].level, q.steps[0].close
('discuss', False)
```

* **Return type:**
  [`Plan`](openloops.runbook.html.md#openloops.runbook.Plan)

### openloops.runbook_issue.batch_id(refs, also=())

The plan id of a batch: the same set of issues is the same batch, in any order.

```pycon
>>> batch_id(['o/r#2', 'o/r#1']) == batch_id(['o/r#1', 'o/r#2'])
True
>>> batch_id(['o/r#1']).startswith('batch-')
True
>>> batch_id(['o/r#1'], ['rm x']) != batch_id(['o/r#1'])
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.runbook_issue.claude_reviewer(`*`, claude='claude', model='opus', timeout=300)

The default reviewer: the shipped `openloops-risk-reviewer` instructions, run as
`claude -p` with no tools and no saved session. Raises when it cannot run or its
answer cannot be read: a plan without its review is refused, never run on the floor
alone unless the owner says so (`--no-review`).

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`Plan`](openloops.runbook.html.md#openloops.runbook.Plan), [`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Sequence`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Sequence)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]], [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]]

### openloops.runbook_issue.comment_bodies(ref, `*`, gh=None, history=None)

The comments of issue *ref* posted after its body was last edited, oldest first.

Read only to find shell blocks in them ([`newer_commands()`](#openloops.runbook_issue.newer_commands)). A comment older than
the body’s last edit was already folded into it, or superseded by it. `history`
([`issue_history()`](#openloops.runbook_issue.issue_history)) saves the read when the caller already has it.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.runbook_issue.comments_since_edit(ref, `*`, gh=None, history=None)

[`comment_bodies()`](#openloops.runbook_issue.comment_bodies) with each comment’s author and the others who edited it:
`[{body, author, editors}]`, oldest first; a deleted account is `"ghost"`. An edit
list that could not be read whole reads `["(unread)"]` among the editors.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### openloops.runbook_issue.foreign_edit_refusal(ref, history, login, `*`, body=None)

Why issue *ref*’s body is not the person’s own text to run, or `""` (#189).

*body* (the body as another read gave it) must be the one the history describes:
two reads that disagree saw an edit land between them.

```pycon
>>> h = {'body': 'x', 'author': {'login': 'me'},
...      'userContentEdits': {'totalCount': 0, 'nodes': []}}
>>> foreign_edit_refusal('o/r#1', h, 'me', body='x')
''
>>> foreign_edit_refusal('o/r#1', {**h, 'userContentEdits': None}, 'me')[:52]
'o/r#1: its edit history could not be read whole, so '
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.runbook_issue.foreign_editors(history, login)

Who, other than *login*, edited the issue’s body: its text is then not only the
person’s own, and a command in it is not theirs to run from a plan (#189).

Anyone with write access to a repository (an organisation member, an outside
collaborator) can edit a body the person filed. An edit history that could not be read
whole (missing, or more edits than were read) counts as foreign: `["(unread)"]`. A
deleted account reads as `"ghost"`.

```pycon
>>> edits = lambda *who: {'userContentEdits': {'totalCount': len(who),
...     'nodes': [{'editor': {'login': w} if w else None} for w in who]}}
>>> foreign_editors(edits(), 'me'), foreign_editors(edits('me', 'me'), 'me')
([], [])
>>> foreign_editors(edits('me', 'mallory', None), 'me')
['ghost', 'mallory']
>>> foreign_editors({}, 'me')
['(unread)']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.runbook_issue.gather_facts(plan, \*, run=None, help_of=<function help_text>)

Facts a tool gathered for each step, for the reviewer: the hosts it reaches by
`ssh`, for each folder it works in that is a git checkout, its status and remote, and
the head of the help of a program it cannot know (else it judges a command by its
name), and the text of a script it starts, which is read, not started
([`openloops.command_syntax.help_text()`](openloops.command_syntax.html.md#openloops.command_syntax.help_text)). Reads only.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### openloops.runbook_issue.issue_history(ref, `*`, gh=None)

Issue *ref*’s body edits and comments, as GitHub’s GraphQL gives them (one read).

[`comment_bodies()`](#openloops.runbook_issue.comment_bodies) and [`foreign_editors()`](#openloops.runbook_issue.foreign_editors) take it, so a plan reads it once.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.runbook_issue.merge_plans(plans, `*`, also=(), in_order=False, plan_id_=None, made_by='ol runbook-issue (batch)', now=None)

One plan from several one-issue plans, run one after another. Pure.

Issues whose steps need the owner’s hands (a login, a one-time code) come last, so the
unattended ones are done before he is asked; within each group they are sorted by
reference, so the same set of issues is the same plan (and hash) in any order. Each
issue’s steps keep their own order and `after` links (renamed `i1.s1`, `i1.s2`,
`i2.s1` …) and never wait on another issue’s, so one failed issue holds only
itself. Each issue keeps its own `close` step: the batch closes what passes. `also`
are commands that belong to no issue: each is an untracked step (`u1`, `u2` …,
`issue=""`, never closing anything) after the issues’ steps, with its own risk floor.
`in_order` keeps the plans in the order given.

```pycon
>>> a = plan_from_issue({'ref': 'o/r#1', 'title': 'A', 'body': '**Verify:** `true`\n```bash\nnpm publish\n```'})
>>> b = plan_from_issue({'ref': 'o/r#2', 'title': 'B', 'body': '**Verify:** `true`\n```bash\ntouch x\n```'})
>>> m = merge_plans([a, b])
>>> [(s.id, s.issue) for s in m.steps]
[('i1.s1', 'o/r#2'), ('i2.s1', 'o/r#1')]
>>> merge_plans([b, a]).steps == m.steps
True
>>> [(s.id, s.issue, s.close) for s in merge_plans([b], also=['ls']).steps[-1:]]
[('u1', '', False)]
```

* **Return type:**
  [`Plan`](openloops.runbook.html.md#openloops.runbook.Plan)

### openloops.runbook_issue.newer_commands(body, comments)

Each shell block a comment gives that the body does not, oldest first.

A plan runs the body’s blocks only. An agent that refreshed the ask in a comment (a
corrected command, a new Verify) left the body stale: running it would run the old
command. Whitespace is ignored when comparing.

```pycon
>>> body = "```bash\nnpm trust github x\n```"
>>> newer_commands(body, ["Fixed:\n```bash\nnpm publish && npm trust github x\n```"])
['npm publish && npm trust github x']
>>> newer_commands(body, ["Same:\n```bash\nnpm  trust github x\n```", "no code"])
[]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.runbook_issue.parse_review(text, `*`, ids)

The reviewer’s JSON list, one object per step id in *ids*; an error otherwise.

```pycon
>>> parse_review('```json\n[{"id": "s1", "level": "show"}]\n```', ids=['s1'])
[{'id': 's1', 'level': 'show'}]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.runbook_issue.plan_from_issue(issue, `*`, keep_open='', made_by='ol runbook-issue', now=None)

A plan of one step per shell block of *issue*’s body, in order, each checked first
by the issue’s own `**Verify:**` line. Pure.

`issue` is what [`openloops.closer.read_issue()`](openloops.closer.html.md#openloops.closer.read_issue) returns (`ref`, `title`,
`body`). `keep_open` is a reason the issue must stay open after the run (the
closer would refuse it, or it has no Verify line); the last step then has
`close: false` and the reason in its note.

```pycon
>>> body = '**Verify:** `test -f done`\n\n```bash\ntouch done\n```'
>>> p = plan_from_issue({'ref': 'o/r#3', 'title': 'Make it', 'body': body})
>>> [(s.id, s.command, s.check, s.close) for s in p.steps]
[('s1', 'touch done', 'test -f done', True)]
```

* **Return type:**
  [`Plan`](openloops.runbook.html.md#openloops.runbook.Plan)

### openloops.runbook_issue.plan_id(ref)

The plan id for an issue: one plan per issue, replaced when planned again.

```pycon
>>> plan_id('thorwhalen/_private-issues#202')
'issue-thorwhalen-_private-issues-202'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.runbook_issue.read_stale_commands(owners, `*`, login, label='manual-task', run_gh=None)

`{"owner/repo#N" (lower case): the current command}` for each open *label* issue
of *owners* whose command was corrected in a comment by *login* alone (one GraphQL
search per owner). Raises `LookupError` with no login or when no owner could be read.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.runbook_issue.read_stale_verifies(owners, `*`, login, label='manual-task', run_gh=None)

As [`read_stale_commands()`](#openloops.runbook_issue.read_stale_commands), for the `**Verify:**` predicate.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.runbook_issue.review_prompt(plan, facts)

What the reviewer is given: each step’s command, folder and check, and the facts.
Not the issue’s text, not the floor’s levels: a second opinion has not read the first.

```pycon
>>> p = Plan('p', 'now', steps=[Step('s1', 'o/r#1', 'echo hi', cwd='~')])
>>> text = review_prompt(p, {'s1': ['clean checkout']})
>>> 'echo hi' in text, 'clean checkout' in text, 'o/r#1' in text
(True, True, False)
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.runbook_issue.trusted_newer_command(issue, login)

The newest shell block that a comment of *login* alone gives and the body does not,
or `None` (#276). Same provenance rule as a plan: a comment another account wrote or
edited is theirs, never shown; only comments posted after the body’s last edit count.

```pycon
>>> node = {'body': '```bash\nold\n```', 'createdAt': '2026-01-01T00:00:00Z',
...   'comments': {'nodes': [{'createdAt': '2026-01-02T00:00:00Z', 'author': {'login': 'me'},
...     'body': '```bash\nnew\n```', 'userContentEdits': {'totalCount': 0, 'nodes': []}}]}}
>>> trusted_newer_command(node, 'me'), trusted_newer_command(node, 'someone')
('new', None)
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.runbook_issue.trusted_newer_verify(issue, login)

The newest `**Verify:**` predicate that a comment of *login* alone gives and the
body does not, or `None` (#276): the same provenance rule as
[`trusted_newer_command()`](#openloops.runbook_issue.trusted_newer_command). Whitespace is ignored when comparing.

```pycon
>>> node = {'body': '**Verify:** `test -f old`', 'createdAt': '2026-01-01T00:00:00Z',
...   'comments': {'nodes': [{'createdAt': '2026-01-02T00:00:00Z', 'author': {'login': 'me'},
...     'body': 'Now:\n**Verify:** `test -f new`', 'userContentEdits': {'totalCount': 0, 'nodes': []}}]}}
>>> trusted_newer_verify(node, 'me'), trusted_newer_verify(node, 'someone')
('test -f new', None)
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)
