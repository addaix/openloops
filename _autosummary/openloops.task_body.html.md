# openloops.task_body

The body of a `manual-task` issue as a record, and the labels that index it (ADR-015 §7).

A body is written from one template (`**Ask:**`, `**Verify:**`, `**Evidence:**`,
`**Blocks:**` and, for a task with more to it, `**Options:**`, `**Recommendation:**`,
`**Default if no answer:**`, `**Confidence:**`, `**Impact:**`, `**Command:**`,
`**Risk:**`, `**Browser prompt:**`, `**Due:**`, `**Expected cost:**`).
[`parse_task_body()`](#openloops.task_body.parse_task_body) reads those fields and [`labels_of()`](#openloops.task_body.labels_of) maps them to the labels
agents file under, so two of them cannot disagree about a task. Both are pure: no model, no
network, no write. Applying a label is the caller’s; this module only says which.

```pycon
>>> body = "**Ask:** Publish v1\n\n**Verify:** `true`\n\n**Command:**\n```bash\nnpm publish\n```\n"
>>> record = parse_task_body(body)
>>> record.command, labels_of(record)
('npm publish', ('do/hands',))
```

### Module Attributes

| [`CONFIDENCES`](#openloops.task_body.CONFIDENCES)   | The ordinal words of a decision's recommendation, lowest first (ADR-015 §7).                                       |
|----------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------|
| [`LABELS`](#openloops.task_body.LABELS)        | Every label [`labels_of()`](#openloops.task_body.labels_of) can return, in the order it returns them. |
| [`GIVES_WAY_TO`](#openloops.task_body.GIVES_WAY_TO)  | A label that gives way to another.                                                                                 |

### Functions

| [`due_date`](#openloops.task_body.due_date)(value)       | The date a `**Due:**` field opens with, as `YYYY-MM-DD`, or `""`: only that form is read, so no reader has to guess a year or an order of day and month.   |
|------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`due_lines`](#openloops.task_body.due_lines)(body)       | What each `**Due:**` line of a body says, in order, outside code and comments.                                                                             |
| [`labels_of`](#openloops.task_body.labels_of)(record)     | The labels a task's fields give it, in [`LABELS`](#openloops.task_body.LABELS) order; total and deterministic.                             |
| [`parse_task_body`](#openloops.task_body.parse_task_body)(body) | Read the template's fields out of an issue body.                                                                                                           |
| [`shown_text`](#openloops.task_body.shown_text)(body)      | The body as long as it is, with code blocks and HTML comments blanked: where a field, or a line that should have been one, can stand.                      |

### Classes

| [`TaskBody`](#openloops.task_body.TaskBody)([ask, verify, evidence, blocks, ...])   | What a body says, field by field; an absent field is `""` (`[]` for options).   |
|---------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------|

### openloops.task_body.CONFIDENCES *= ('low', 'moderate', 'high')*

The ordinal words of a decision’s recommendation, lowest first (ADR-015 §7).

### openloops.task_body.GIVES_WAY_TO *= {'do/run': 'do/hands'}*

A label that gives way to another. `do/run` and `do/hands` are the two values of one
answer, and the mistake that costs is the owner not being called: `do/hands` wins,
whether the body or a person gave it (only the first command and known patterns are
read, so a body that seems to run unattended proves little).

### openloops.task_body.LABELS *= ('do/decide', 'do/hands', 'do/run', 'do/browse', 'needs/secret', 'needs/money', 'irreversible')*

Every label [`labels_of()`](#openloops.task_body.labels_of) can return, in the order it returns them.

### *class* openloops.task_body.TaskBody(ask='', verify='', evidence='', blocks='', options=list(), recommendation='', default='', confidence='', impact='', command='', risk='', browser_prompt='', due='', expected_cost='')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What a body says, field by field; an absent field is `""` (`[]` for options).

### openloops.task_body.due_date(value)

The date a `**Due:**` field opens with, as `YYYY-MM-DD`, or `""`: only that
form is read, so no reader has to guess a year or an order of day and month.

```pycon
>>> due_date("2027-01-15 (the offer ends)"), due_date("by 2027-01-15"), due_date("15 Jan")
('2027-01-15', '2027-01-15', '')
>>> due_date("2027-02-30"), due_date("not before 2027-01-15")
('', '')
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.task_body.due_lines(body)

What each `**Due:**` line of a body says, in order, outside code and comments.

```pycon
>>> due_lines("**Ask:** x\n**Due:** next week\n\n2027-01-15 was a Friday")
['next week']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.task_body.labels_of(record)

The labels a task’s fields give it, in [`LABELS`](#openloops.task_body.LABELS) order; total and deterministic.

- `do/decide`: it offers options or a recommendation.
- `do/run`: it has a command that can run unattended; `do/hands`: it has one that
  needs the owner at a terminal (a login, a code, a prompt). Never both.
- `do/browse`: it has a browser prompt.
- `needs/secret`: the command reads, sets or creates a credential, or the ask names
  a key, token, secret or password.
- `needs/money`: the command spends (the floor’s `money`) or the ask says to pay,
  buy, subscribe or upgrade a plan.
- `irreversible`: `Impact: irreversible`, or the command’s floor says it is.

```pycon
>>> labels_of(TaskBody(ask="Set the token", impact="irreversible"))
('needs/secret', 'irreversible')
>>> labels_of(TaskBody())
()
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis)]

### openloops.task_body.parse_task_body(body)

Read the template’s fields out of an issue body. Pure; an older body, with none of
the newer fields, gives the same record it always did (those fields empty).

`Command` is the one fenced (or inline) command, else the first shell block of the body
(`openloops.obligations.command_blocks()`, what `tasks.command` reads); `Browser prompt` the one fenced
block; `Options` the bullets under it (or one line); `Confidence` and `Impact`
only if their first word is one of [`CONFIDENCES`](#openloops.task_body.CONFIDENCES) and `IMPACTS`; `Due`
only if its line opens with a date ([`due_date()`](#openloops.task_body.due_date)), wherever that line is.

```pycon
>>> r = parse_task_body("**Ask:** pick\n**Options:**\n- A\n- B\n**Confidence:** High")
>>> r.options, r.confidence, r.impact
(['A', 'B'], 'high', '')
>>> parse_task_body("") == TaskBody()
True
```

* **Return type:**
  [`TaskBody`](#openloops.task_body.TaskBody)

### openloops.task_body.shown_text(body)

The body as long as it is, with code blocks and HTML comments blanked: where a
field, or a line that should have been one, can stand.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
