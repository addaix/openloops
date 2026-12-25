# openloops.vacuous

Checks that cannot fail: a `**Verify:**` command whose exit status says nothing (#400).

`ol done`, `ol sweep-close` and `ol owed` treat a Verify command’s exit status as
the answer to “is this task done?”. A command that exits 0 whatever the world looks like
answers “yes” before anything was done, so a task closes unfinished. This module finds
the shapes of that, from the command’s text alone. Pure: no I/O, no model.

[`cannot_fail()`](#openloops.vacuous.cannot_fail) returns one [`Vacuity`](#openloops.vacuous.Vacuity) (a `level` and a `reason`) or
`None`. The shapes, each a row of module data so that a miss is one entry and one test:

- `error`: **no condition at all.** The exit status comes from a command that only
  reports (`REPORTERS`: `df`, `echo`, `date` …), from a filter at the end of a
  pipeline (`FILTERS`: `| head`, `| wc -l`, `| jq .x` without `-e`), or from an
  `|| true` fallback. `ssh host CMD`, `timeout N CMD`, `sh -c '...'` and the like
  are judged by the command they carry; behind `ssh` or `sudo`, `true` and its kin
  are a real check of getting in (`REACH_CHECKS`), and are not judged.
- `error`: **a value read and not tested.** `gh issue view N --json state` exits 0
  whatever the state is.
- `error`: **a grep over the issue’s own text.** `gh issue view N | grep -q WORD` on
  this very issue: its body holds the Verify line, so WORD is always there. (A
  `warning` when the pattern is anchored with `^`, or when it reads who commented, or
  how many did; a value in the header `gh` prints, `^state:.*CLOSED`, is not judged.)
- `warning`: **a grep for a word both answers contain.** `grep -q allowed` also
  matches `"allowed": false`; `grep -q active` matches `inactive`.
- `warning`: **a check that also accepts a stand-in.** A device listing that shows
  simulators and emulators too (`STAND_INS`), with nothing filtering them out.
- `warning`: **a check that reads comments** ([`COMMENT_READS`](#openloops.vacuous.COMMENT_READS)). It can fail, but its
  pass says nothing about the person: agents comment under the person’s own login, so no
  author, association, word or count tells whose answer it is (ADR-015 §1). Its
  `Vacuity.fault` is `CANNOT_TELL`.

Only what is certain from the text is judged: an unknown program is assumed able to
fail, and text that does not parse, or uses `pipefail`, a subshell or a compound
command, is not judged (`None`). Judging is the cheap direction to be wrong in, but a
false “cannot fail” keeps an honest task open, so each rule stays narrow. The rule on
comments is the exception, and is wide: a question that closes unanswered is lost, so it
looks at the whole text, substitutions and compound commands included.

```pycon
>>> cannot_fail("ssh host df -h /tmp").level
'error'
>>> cannot_fail("hatchway check x | grep -q allowed").level
'warning'
>>> cannot_fail("gh secret list -R o/r --json name -q '.[].name' | grep -qx NAME") is None
True
>>> cannot_fail("gh issue view 12 -R o/r --comments | grep -q 'option A'").fault
'the check cannot tell who answered'
```

### Module Attributes

| [`REPORTERS`](#openloops.vacuous.REPORTERS)         | they print, and exit 0.                                                                                          |
|--------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------|
| [`REACH_CHECKS`](#openloops.vacuous.REACH_CHECKS)      | `ssh host true` exits 255 when the host refuses, `sudo -n true` exits 1 without the right.                       |
| [`GATES`](#openloops.vacuous.GATES)             | The wrappers behind which a [`REACH_CHECKS`](#openloops.vacuous.REACH_CHECKS) program checks access. |
| [`FILTERS`](#openloops.vacuous.FILTERS)           | Programs that read standard input and exit 0 whatever it held.                                                   |
| [`BOTH_ANSWER_WORDS`](#openloops.vacuous.BOTH_ANSWER_WORDS) | Words for which `grep WORD` also matches the other answer in a JSON-ish answer: `"allowed": false`.              |
| [`NEGATED_WORDS`](#openloops.vacuous.NEGATED_WORDS)     | `grep -q active` matches both answers whatever the producer prints.                                              |
| [`STAND_INS`](#openloops.vacuous.STAND_INS)         | `(program words, stand-in)`.                                                                                     |
| [`COMMENT_READS`](#openloops.vacuous.COMMENT_READS)     | What a check that reads comments holds, each row a set of patterns that its text matches in any order.           |
| [`CANNOT_FAIL`](#openloops.vacuous.CANNOT_FAIL)       | its exit 0 is no evidence, because it always comes, or because it does not say whose answer it saw.              |

### Functions

| [`cannot_fail`](#openloops.vacuous.cannot_fail)(command, \*[, ref])   | Why a pass of the check *command* says nothing, or `None` when it does (or is not judged): it cannot fail, or it cannot tell who answered (`CANNOT_TELL`).   |
|------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------|

### Classes

| [`Vacuity`](#openloops.vacuous.Vacuity)(level, reason[, fault, of_comments])   | Why a check's pass says nothing.   |
|-------------------------------------------------------------------------------------------------|------------------------------------|

### openloops.vacuous.BOTH_ANSWER_WORDS *= frozenset({'allowed', 'granted', 'ok'})*

Words for which `grep WORD` also matches the other answer in a JSON-ish answer:
`"allowed": false`. Matched case-insensitively. Not judged when the producer prints
one value (`--jq`, `-q`, `jq -r`): there is no key beside a value then.

### openloops.vacuous.CANNOT_FAIL *= 'the check cannot fail'*

its exit 0 is no evidence, because
it always comes, or because it does not say whose answer it saw.

* **Type:**
  What is wrong with a check, as a surface says it

### openloops.vacuous.COMMENT_READS *= (('\\\\bgh\\\\s+(?:issue|pr|search|api|discussion|status)\\\\b|\\\\bapi\\\\.github\\\\.com\\\\b', '(?i)comment(?!ar)'), ('\\\\bgh\\\\s+(?:issue|pr|search|api|discussion|status)\\\\b|\\\\bapi\\\\.github\\\\.com\\\\b', '\\\\b(?:reviews|latestReviews|timeline\\\\w\*|answer)\\\\b', '\\\\bbody'), ('\\\\b(?:curl|wget)\\\\b', '(?<!api\\\\.)\\\\bgithub\\\\.com/[^\\\\s\\'\\\\"]{1,200}/(?:issues|pull|discussions)/\\\\d'))*

What a check that reads comments holds, each row a set of patterns that its text matches
in any order. Wide on purpose: a GitHub read that names comments in any way counts, so
a variable, a computed number or another program’s filter hides none.

### openloops.vacuous.FILTERS *= frozenset({'awk', 'base64', 'cat', 'column', 'cut', 'expand', 'fmt', 'fold', 'gawk', 'head', 'jq', 'less', 'mawk', 'more', 'nl', 'od', 'paste', 'rev', 'sed', 'sort', 'strings', 'tac', 'tail', 'tee', 'tr', 'unexpand', 'uniq', 'wc', 'xxd', 'yq'})*

Programs that read standard input and exit 0 whatever it held. At the end of a
pipeline they decide its status, so the pipeline cannot fail. (Given file arguments
they can fail on a missing file, so they are judged only after a `|`.)

### openloops.vacuous.GATES *= frozenset({'doas', 'ssh', 'sudo'})*

The wrappers behind which a [`REACH_CHECKS`](#openloops.vacuous.REACH_CHECKS) program checks access.

### openloops.vacuous.NEGATED_WORDS *= frozenset({'active', 'allowed', 'approved', 'authenticated', 'authorized', 'available', 'complete', 'configured', 'connected', 'found', 'healthy', 'installed', 'reachable', 'ready', 'successful', 'valid', 'verified'})*

`grep -q
active` matches both answers whatever the producer prints.

* **Type:**
  Words a negation contains (`inactive`, `unavailable`, `not ready`)

### openloops.vacuous.REACH_CHECKS *= frozenset({':', 'echo', 'hostname', 'printf', 'pwd', 'true', 'uname', 'whoami'})*

`ssh host true` exits 255
when the host refuses, `sudo -n true` exits 1 without the right. `df` and the like
stay reporters there: the task was about what they show, not about getting in.

* **Type:**
  Reporters that are a real check behind `ssh` or `sudo`

### openloops.vacuous.REPORTERS *= frozenset({':', 'cal', 'date', 'df', 'echo', 'env', 'free', 'hostname', 'locale', 'nproc', 'printf', 'pwd', 'sleep', 'sw_vers', 'true', 'uname', 'uptime', 'vm_stat', 'w', 'who', 'whoami'})*

they print, and exit 0.

* **Type:**
  Programs whose exit status reports nothing about a condition

### openloops.vacuous.STAND_INS *= ((('xcrun', 'xctrace', 'list', 'devices'), 'simulators'), (('xctrace', 'list', 'devices'), 'simulators'), (('instruments', '-s', 'devices'), 'simulators'), (('adb', 'devices'), "emulators and its own 'List of devices attached' header"), (('flutter', 'devices'), 'simulators, emulators and the desktop'))*

`(program words, stand-in)`.
A grep over one passes on the stand-in unless something filters it out.

* **Type:**
  Listings that show a stand-in beside the real thing

### *class* openloops.vacuous.Vacuity(level, reason, fault='the check cannot fail', of_comments=False)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Why a check’s pass says nothing. `level` is `error` (certain) or `warning`
(likely); `fault` is the one line to show before the `reason`. `of_comments`: the
check reads comments, so its pass, though no evidence that the task is done, may mean
that a command which posts one has run.

### openloops.vacuous.cannot_fail(command, `*`, ref=None)

Why a pass of the check *command* says nothing, or `None` when it does (or is not
judged): it cannot fail, or it cannot tell who answered (`CANNOT_TELL`).

`ref` (`owner/repo#N`) is the issue the check belongs to: with it, a grep over
that issue’s own text is caught.

```pycon
>>> cannot_fail("df -h /tmp").reason
"`df` exits 0 whatever the task's state: it shows, it does not test"
>>> cannot_fail("test -f x || true").level
'error'
>>> cannot_fail("gh issue view 7 -R a/b | grep -q deployed", ref="a/b#7").level
'error'
>>> cannot_fail("xcrun xctrace list devices | grep -q iPhone").level
'warning'
>>> cannot_fail("test -f x && echo ok") is None
True
```

* **Return type:**
  [`Vacuity`](#openloops.vacuous.Vacuity) | [`None`](https://docs.python.org/3/builtins/constants.html#None)
