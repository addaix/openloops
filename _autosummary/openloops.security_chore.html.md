# openloops.security_chore

A security chore asked of a person: which asks are one, and what a body leaves out (ADR-024).

Asking a person to rotate a key, revoke a token, purge a history or harden a server spends
their time against something that may never happen. Whether that is worth it depends on four
things ([`COST_LINES`](#openloops.security_chore.COST_LINES)): how likely it is in a year, the worst loss and what caps it,
whether it would be noticed, and what acting now costs against acting only if it happens.
[`chore_of()`](#openloops.security_chore.chore_of) finds such an ask in a line of a task, [`missing_lines()`](#openloops.security_chore.missing_lines) names the
lines its body lacks, and [`without_cost_lines()`](#openloops.security_chore.without_cost_lines) takes them out for a reader of steps:
they say what is at stake and ask for nothing. [`openloops.task_lint`](openloops.task_lint.html.md#module-openloops.task_lint) reports a chore
without them, as a warning. Whether the numbers are right is the reader’s to judge: only
that they are there is checked here.

Pure: no I/O, no model. What counts as such a chore is data ([`CHORES`](#openloops.security_chore.CHORES)): a miss is one
entry and one test row. An ask that matches and is none, or that has another reason (a key
that expires), is settled by one line: `**Expected cost:** none: <reason>`.

```pycon
>>> chore_of("Rotate the `DEPLOY_TOKEN` secret of the release job")
'Rotate'
>>> chore_of("Rotate the picture by 90 degrees")
''
>>> missing_lines("**Chance in a year:** 2 %\n**Worst loss:** 30, capped\n**Noticed:** same day")
('Now or later',)
>>> missing_lines("**Expected cost:** none: the key expires on 3 March")
()
```

### Module Attributes

| [`COST_LINES`](#openloops.security_chore.COST_LINES)   | The four lines, by their labels, in the order a body gives them.   |
|---------------------------------------------------------------|--------------------------------------------------------------------|
| [`CHORES`](#openloops.security_chore.CHORES)       | anything).                                                         |

### Functions

| [`chore_of`](#openloops.security_chore.chore_of)(line)           | The word that makes *line* ask for a security chore, as written, or `""`.                                                                                                              |
|---------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`missing_lines`](#openloops.security_chore.missing_lines)(body)      | The labels of [`COST_LINES`](#openloops.security_chore.COST_LINES) that *body* does not give, outside code and comments; none when it says `**Expected cost:** none: <reason>`. |
| [`without_cost_lines`](#openloops.security_chore.without_cost_lines)(body) | *body* with its block of cost lines left empty, line for line: what they name (a billing page, a command) is no step.                                                                  |

### openloops.security_chore.CHORES *= (('rotat(?:e|ing|ion)|re-?generat(?:e|ing)|re-?issu(?:e|ing)|roll(?![ ](?:out|back)\\\\b)', '(?<![a-z])(?<!arrow )(?:api)?(?:key|token|secret|password|passphrase|credential|cert|certificate|cookie|pat|jwt)s?(?![a-z])(?![ ](?:usage|banner|report|page)s?\\\\b)|\\\\b(?:leaked|exposed|compromised)\\\\b'), ('revo(?:ke|king|cation)(?![ ](?:button|link|page|endpoint)\\\\b)', ''), ('purg(?:e|ing)|scrub(?:bing)?', '\\\\b(?:history|leak(?:s|ed)?|exposed|personal|private|sensitive|secrets?|credentials?|tokens?|keys?|unreachable|refs?|commits?|transcripts?)\\\\b'), ('harden|hardening(?=[ ](?:the|our|your|of)\\\\b)', ''), ('delet(?:e|ing)|remov(?:e|ing)|replac(?:e|ing)', '\\\\b(?:old|leaked|exposed|compromised)[ ](?:(?!(?:about|of|for|on|in|with)\\\\b)[\\\\w-]{1,40}[ ]){0,2}[\`\*\\\\"\\']{0,3}[\\\\w-]{0,40}?(?<![a-z])(?<!arrow )(?:api)?(?:key|token|secret|password|passphrase|credential|cert|certificate|cookie|pat|jwt)s?(?![a-z])(?![ ](?:usage|banner|report|page)s?\\\\b)'))*

anything).
“Rotate” and “purge” are said of pictures and caches too, and “hardening” is more often
the name of a piece of work (“after the runner hardening”) than an ask.

* **Type:**
  The verbs of a security chore, and what one must be about to count (`""`

### openloops.security_chore.COST_LINES *= ('Chance in a year', 'Worst loss', 'Noticed', 'Now or later')*

The four lines, by their labels, in the order a body gives them.

### openloops.security_chore.chore_of(line)

The word that makes *line* ask for a security chore, as written, or `""`.

```pycon
>>> chore_of("Approve the key rotation"), chore_of("Do not revoke the grant")
('key rotation', '')
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.security_chore.missing_lines(body)

The labels of [`COST_LINES`](#openloops.security_chore.COST_LINES) that *body* does not give, outside code and
comments; none when it says `**Expected cost:** none: <reason>`.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis)]

### openloops.security_chore.without_cost_lines(body)

*body* with its block of cost lines left empty, line for line: what they name (a
billing page, a command) is no step.

A block is a run of such lines, the field’s line first and each label once, with
nothing but blank lines, a table’s rule and indented lines between them. It holds the
field’s line or at least three of the four: a step that only starts like one stays one,
and no other line is ever emptied.

```pycon
>>> without_cost_lines("**Expected cost:** (estimates)\n- **Noticed:** no, log in to see it\n- Click Save")
'\n\n- Click Save'
>>> without_cost_lines("- Noticed: the alert is off, log in and click Save")
'- Noticed: the alert is off, log in and click Save'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
