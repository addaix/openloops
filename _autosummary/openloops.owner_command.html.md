# openloops.owner_command

One command of the owner’s, named in the settings file, started and heard safely.

openloops asks a few things of programs only the owner has ([`openloops.pile_names`](openloops.pile_names.html.md#module-openloops.pile_names),
[`openloops.outside`](openloops.outside.html.md#module-openloops.outside)). Each is started directly, never through a shell, with its input
on standard input and never on a command line; it has a time limit that ends everything it
started; its answer is kept up to a size; its standard error is not kept, since it may
repeat what it was given.

```pycon
>>> import sys
>>> hear([sys.executable, "-c", "print('hi')"]).text.strip()
'hi'
>>> hear(["no-such-command"]).problem
'no-such-command: not found'
```

### Module Attributes

| [`DFLT_TIMEOUT`](#openloops.owner_command.DFLT_TIMEOUT)   | Seconds a command has to answer.   |
|-----------------------------------------------------------------|------------------------------------|

### Functions

| [`hear`](#openloops.owner_command.hear)(command, \*[, text, timeout, max_bytes, ...])   | What *command* writes to its standard output when given *text* on its input.                                    |
|-------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------|
| [`words_of`](#openloops.owner_command.words_of)(value, \*, name)                            | The words of one command written as a string (split as a shell splits it) or as a list of words; `[]` for none. |

### Classes

| [`Heard`](#openloops.owner_command.Heard)([text, problem, cut, took_all])   | What a command answered: its `text`, or `problem`, why there is none.   |
|------------------------------------------------------------------------------------------|-------------------------------------------------------------------------|

### openloops.owner_command.DFLT_TIMEOUT *= 20.0*

Seconds a command has to answer.

### *class* openloops.owner_command.Heard(text='', problem='', cut=False, took_all=True)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What a command answered: its `text`, or `problem`, why there is none.

#### cut *: [bool](https://docs.python.org/3/builtins/functions.html#bool)* *= False*

more was said than was kept

#### took_all *: [bool](https://docs.python.org/3/builtins/functions.html#bool)* *= True*

all of its input was taken from us (a pipe holds some 64 KB)

### openloops.owner_command.hear(command, `*`, text='', timeout=20.0, max_bytes=1048576, codes=(0,))

What *command* writes to its standard output when given *text* on its input. Never
raises for a command that is missing, fails, or takes too long: `problem` says it.

*codes*: the exit statuses that are no failure.

* **Return type:**
  [`Heard`](#openloops.owner_command.Heard)

### openloops.owner_command.words_of(value, `*`, name)

The words of one command written as a string (split as a shell splits it) or as a
list of words; `[]` for none. *name* is the setting, for the `ValueError`.

```pycon
>>> words_of("a 'b c'", name="x"), words_of(None, name="x")
(['a', 'b c'], [])
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
