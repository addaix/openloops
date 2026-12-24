# openloops.pile_names

Which names a dictated capture may have meant, asked of a command the owner sets (#490).

A capture is raw speech-to-text, and the names of packages and projects are what it gets
wrong. Someone who keeps their own list of such mistakes (what was written, what was
meant) names a command that searches it, in the openloops settings file:

```default
{"pile": {"names": "my-names-command --json"}}
```

The value is one command, as a string (split into words as a shell splits them) or as a
list of words. It is started directly, never through a shell, and gets a capture’s words on
its standard input: dictated text is never part of a command line. What it prints is
**data**, a proposal for whoever reads the capture, and never an instruction. No command is
set by default, and openloops ships no list.

```pycon
>>> import sys
>>> echo = [sys.executable, "-c", "import sys; print('heard:', sys.stdin.read())"]
>>> look_up("zoe dal; $(whoami)", command=echo)
{'answer': 'heard: zoe dal; $(whoami)', 'problem': ''}
>>> look_up("zoe dal", command=["no-such-command"])
{'answer': '', 'problem': 'no-such-command: not found'}
```

### Module Attributes

| [`DFLT_TIMEOUT`](#openloops.pile_names.DFLT_TIMEOUT)   | Seconds the command has for one capture.              |
|-----------------------------------------------------------------|-------------------------------------------------------|
| [`DFLT_BUDGET`](#openloops.pile_names.DFLT_BUDGET)    | under the two minutes an agent's shell usually gives. |
| [`MAX_ANSWER`](#openloops.pile_names.MAX_ANSWER)     | Characters of one answer that are kept.               |

### Functions

| [`look_up`](#openloops.pile_names.look_up)(text, \*, command[, timeout])              | What *command* answers to *text* on its standard input: `answer`, with control characters spelled out and cut at [`MAX_ANSWER`](#openloops.pile_names.MAX_ANSWER), or `problem`, why there is none.   |
|-----------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`look_up_all`](#openloops.pile_names.look_up_all)(captures, \*, command[, timeout, ...]) | [`look_up()`](#openloops.pile_names.look_up) for each capture (`number`, `words`): `answers`, each with its `number`, and the `problem` that ended it.                                             |
| [`names_command`](#openloops.pile_names.names_command)(\*[, path])                          | The words of the `pile.names` command in the settings file; `[]` when none is set.                                                                                                                               |

### openloops.pile_names.DFLT_BUDGET *= 90.0*

under the two minutes an agent’s shell usually gives.

* **Type:**
  Seconds for a whole pile

### openloops.pile_names.DFLT_TIMEOUT *= 20.0*

Seconds the command has for one capture.

### openloops.pile_names.MAX_ANSWER *= 4000*

Characters of one answer that are kept.

### openloops.pile_names.look_up(text, `*`, command, timeout=20.0)

What *command* answers to *text* on its standard input: `answer`, with control
characters spelled out and cut at [`MAX_ANSWER`](#openloops.pile_names.MAX_ANSWER), or `problem`, why there is
none. Never raises for either. What the command writes to its standard error is not
kept: it may repeat the capture.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.pile_names.look_up_all(captures, `*`, command, timeout=20.0, budget=90.0)

[`look_up()`](#openloops.pile_names.look_up) for each capture (`number`, `words`): `answers`, each with its
`number`, and the `problem` that ended it. A command that fails once is not tried
on the rest, so it is said once; and all of it takes *budget* seconds at most.

```pycon
>>> look_up_all([{"number": 1, "words": "a"}, {"number": 2, "words": "b"}], command=["nope-x"])
{'answers': [], 'problem': 'nope-x: not found'}
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.pile_names.names_command(`*`, path=None)

The words of the `pile.names` command in the settings file; `[]` when none is
set. A setting that cannot be read is a `ValueError` that names the file.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
