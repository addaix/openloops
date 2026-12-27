# openloops.stakes

What is at stake in a command, and how it should look before somebody approves it.

An approval page that looks the same for a dry run and for an overwritten key gets the
same click. This module reads each step’s stakes on five dimensions and gives it one of
three looks, so that the difference is seen before anything is read (ADR-030):

`undo`   can it be undone: easy, partial, none.
`reach`  how far it goes: this machine, the person’s own accounts, the public, others.
`harm`   what it could hurt: data, money, privacy, access, a running service.
`size`   how bad at its plausible worst: minor, serious, severe.
`sure`   how sure the reading is: yes, partly, disputed, not reviewed.

Each value is **judged** by the independent reviewer (its `stakes` field), **computed**
from the deterministic floor’s reasons ([`openloops.command_risk`](openloops.command_risk.html.md#module-openloops.command_risk)), or `unknown`.
An unknown is shown as one, and a step with an unknown is never calm. Where the rules read
a step worse than the reviewer does, their value stands and the reading is `disputed`,
which is not calm either. `partly` sure is said in the step and does not change its look.

The looks are `calm`, `careful` and `grave`. **A look adds a cue and nothing else**:
it changes no level, no approval and no check, and its words never say that a step is safe.

Everything that is a choice (the values and their words, the rules from dimensions to
look) is data in `data/stakes.json`, which any other approval surface can read. Pure,
but for reading that file.

### Functions

| [`spec`](#openloops.stakes.spec)()                             | `data/stakes.json`: the dimensions, what the floor says of them, the rules.                                                                                                                                                                                                                             |
|-------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`read_step`](#openloops.stakes.read_step)(step)                    | The stakes of one plan step (`command`, `level`, `review`): a value per dimension, `source` (judged, computed or unknown, per dimension), `disputes` (why the rules, or the reviewer's own words, read it worse than its `stakes` do), `look`, `why`, and `because`: the dimensions that gave the look. |
| [`read_plan`](#openloops.stakes.read_plan)(steps)                   | A plan's look: its gravest step's.                                                                                                                                                                                                                                                                      |
| [`look_for`](#openloops.stakes.look_for)(read, \*[, rules])        | The look of a reading, and why: the first of the spec's `rules` that matches.                                                                                                                                                                                                                           |
| [`expected_cost`](#openloops.stakes.expected_cost)(pairs, \*[, matrix]) | The mean cost of `(look deserved, look given)` pairs under the spec's `costs`: how two sets of rules are compared, never by how often they are right (the errors do not cost the same).                                                                                                                 |
| [`budget_report`](#openloops.stakes.budget_report)(looks)               | How often each look was worn over *looks* (one per plan shown, newest first), and a warning for each strong look above its share in the spec's `budget`.                                                                                                                                                |

### openloops.stakes.budget_report(looks)

How often each look was worn over *looks* (one per plan shown, newest first), and a
warning for each strong look above its share in the spec’s `budget`. Too few plans to
say: no warning. Warnings change nothing: no step’s look is held down to fit.

```pycon
>>> budget_report(['grave'] * 5 + ['calm'] * 15)['warnings']
["'Stop and read' was on 25% of the last 20 plans (at most 15% keeps it worth stopping for)"]
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.stakes.expected_cost(pairs, `*`, matrix=None)

The mean cost of `(look deserved, look given)` pairs under the spec’s `costs`:
how two sets of rules are compared, never by how often they are right (the errors do not
cost the same). *matrix*: another component’s costs, truth then decision.

```pycon
>>> expected_cost([('calm', 'calm')])
0.0
```

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

### openloops.stakes.look_for(read, `*`, rules=None)

The look of a reading, and why: the first of the spec’s `rules` that matches.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.stakes.read_plan(steps)

A plan’s look: its gravest step’s. `counts` says how many steps wear each look,
`steps` the ids of those that give the plan its look, worst first, `reads` each
step’s reading.
No steps: the mildest look.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.stakes.read_step(step)

The stakes of one plan step (`command`, `level`, `review`): a value per
dimension, `source` (judged, computed or unknown, per dimension), `disputes` (why
the rules, or the reviewer’s own words, read it worse than its `stakes` do),
`look`, `why`, and `because`: the dimensions that gave the look.

Of two readings of a value the worse one stands, and the step is then `disputed`. The
`level` is the more cautious of the step’s and the floor’s.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.stakes.spec()

`data/stakes.json`: the dimensions, what the floor says of them, the rules.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]
