# openloops.issue_now

Has an issue changed since a saved plan was made from it? (#569, ADR-018)

A plan is a snapshot: it runs the commands it was approved with. When one is corrected in its
issue afterwards, the plan still holds the old one. So a plan keeps a digest of what it was
made from, per issue ([`digest_of()`](#openloops.issue_now.digest_of)), and a run compares it with the issue as it stands
([`compared()`](#openloops.issue_now.compared)), all of them before its first step and each once more just before its own.

`""` means the same. `CHANGED`: a command or the check is another by now, and the
whole plan stops, with the line for a fresh one. `UNKNOWN`: the issue could not be
read, or the plan cannot tell. That is never taken for unchanged: the owner is asked, and
with nobody to ask the plan stops.

An agent may word a command its own way, or take it from anywhere in the text. So it reads
its issues with [`reading()`](#openloops.issue_now.reading) (`ol runbook-read`), which gives their text and the digests
of that very text, the whole of it; it puts them in its plan, and [`unread()`](#openloops.issue_now.unread) refuses the
plan at the save when an issue is another by then. Neither a date nor a command is guessed
from: a plan without such a digest cannot tell, and says so.

[`read_now()`](#openloops.issue_now.read_now) reads any number of issues in one call. The rest is pure.

### Functions

| [`digest_of`](#openloops.issue_now.digest_of)(issue, \*[, whole])                    | A digest of what a plan takes from *issue* (`{body, lastEditedAt, comments}`): its command blocks, its Verify line, and those that only a later comment gives.         |
|---------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`late`](#openloops.issue_now.late)(issue)                                      | Each command and Verify line that a comment gives since the body's last edit and the body does not have: a correction that never reached the body.                     |
| [`compared`](#openloops.issue_now.compared)(plan, ref, now)                         | Is the issue *ref* as it stands *now* (`None`: not read) what *plan* was made from?                                                                                    |
| [`reading`](#openloops.issue_now.reading)(issues)                                  | What an agent plans from: `issues` (the text of each), `taken` (what its plan keeps of them, as it is), and `unread`.                                                  |
| [`unread`](#openloops.issue_now.unread)(plan, issues)                             | Of the *issues* of a *plan* that is about to be saved: those that are another text by now than the plan says it read, and those of which it does not say what it read. |
| [`read_now`](#openloops.issue_now.read_now)(refs, \*[, gh])                         | Each of *refs* as it stands on GitHub, `None` for one that could not be read: one call for up to `PER_CALL` of them, and a few more to find one that does not exist.   |
| [`read_nodes`](#openloops.issue_now.read_nodes)(refs, \*[, fields, pull_fields, ...]) | What GitHub's GraphQL gives of each of *refs*: `(read, why not)`, every ref in one of them.                                                                            |

### Classes

| [`Found`](#openloops.issue_now.Found)(state, why)   | What [`compared()`](#openloops.issue_now.compared) says of an issue: `state` (`""`, `CHANGED` or `UNKNOWN`) and `why`, in words for the owner.   |
|----------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------|

### *class* openloops.issue_now.Found(state, why)

Bases: [`NamedTuple`](https://docs.python.org/3/library/typing.html#typing.NamedTuple)

What [`compared()`](#openloops.issue_now.compared) says of an issue: `state` (`""`, `CHANGED` or
`UNKNOWN`) and `why`, in words for the owner.

#### state *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)*

Alias for field number 0

#### why *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)*

Alias for field number 1

### openloops.issue_now.compared(plan, ref, now)

Is the issue *ref* as it stands *now* (`None`: not read) what *plan* was made from?

* **Return type:**
  [`Found`](#openloops.issue_now.Found)

### openloops.issue_now.digest_of(issue, `*`, whole=False)

A digest of what a plan takes from *issue* (`{body, lastEditedAt, comments}`): its
command blocks, its Verify line, and those that only a later comment gives. Other text
does not count, unless `whole`: then all of the body is in a second digest beside it.

```pycon
>>> a = digest_of({"body": "**Verify:** `test -f x`\n\n```bash\ntouch x\n```"})
>>> a == digest_of({"body": "Why.\n\n**Verify:** `test -f x`\n\n```bash\ntouch x\n```\nMore."})
True
>>> a == digest_of({"body": "**Verify:** `test -f x`\n\n```bash\ntouch y\n```"})
False
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.issue_now.late(issue)

Each command and Verify line that a comment gives since the body’s last edit and the
body does not have: a correction that never reached the body.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.issue_now.read_nodes(refs, `*`, fields='title state body createdAt lastEditedAt comments(last: 100) { nodes { author { login } body createdAt lastEditedAt } }', pull_fields=None, at_once=1, gh=None)

What GitHub’s GraphQL gives of each of *refs*: `(read, why not)`, every ref in one of
them. One call for up to `PER_CALL`, and a few more to find one that cannot be had.
*pull_fields*: read pull requests too, with these fields besides. *at_once*: calls made at the same time (keep it small).

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]], [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### openloops.issue_now.read_now(refs, `*`, gh=None)

Each of *refs* as it stands on GitHub, `None` for one that could not be read: one
call for up to `PER_CALL` of them, and a few more to find one that does not exist.

```pycon
>>> none = {"comments": {"nodes": []}}
>>> data = {"i0": {"issue": {"body": "b", **none}}, "i1": {"issue": {"body": "c", **none}}}
>>> read = read_now(["o/r#1", "o/r#2"], gh=lambda args: (0, json.dumps({"data": data})))
>>> [read["o/r#1"]["body"], read["o/r#2"]["body"]]
['b', 'c']
>>> read_now(["o/r#1"], gh=lambda args: (1, "no network"))
{'o/r#1': None}
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)]

### openloops.issue_now.reading(issues)

What an agent plans from: `issues` (the text of each), `taken` (what its plan
keeps of them, as it is), and `unread`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.issue_now.unread(plan, issues)

Of the *issues* of a *plan* that is about to be saved: those that are another text by
now than the plan says it read, and those of which it does not say what it read.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]
