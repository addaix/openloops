# openloops.inline_code

Inline interpreter code for the write guard (#281): which programs take code on their
command line, and the one form read here, `python -c` code whose syntax tree only reads.

Inline code (`python -c`, `node -e`, `perl -e`, `ruby -e`, `php -r`, `R -e`,
`deno eval`…) can write, delete or send anything, so `predicate_safety` refuses it
by default. The exception is a `python -c` program made only of what this module lists:
imports of a few standard-library modules (`MODULE_ATTRS`, each with the attributes
that read), a few builtins (`SAFE_BUILTINS`), methods that read
(`SAFE_METHODS`), `open` in a read mode, `assert` and `sys.exit` / `raise
SystemExit`. That keeps the common Verify line a read:

```default
curl -fsS https://pypi.org/pypi/x/json | python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin)["info"]["yanked"] else 1)'
```

Anything else (another module, a name not listed, a dunder, a definition, an attribute
set, a module passed around as a value) is refused, with the hint to put the code in a
script file. Pure: no I/O.

```pycon
>>> python_reads('import json,sys; print(json.load(sys.stdin)["a"])')
''
>>> python_reads('import os; os.remove("x")')
'uses os.remove'
>>> runs_inline('node', ['-e', 'x']), runs_inline('perl', ['-Mfeature', 'f.pl'])
('-e', '')
```

### Module Attributes

| [`INLINE_FORMS`](#openloops.inline_code.INLINE_FORMS)   | `python3.12` is `python`) that run code given on their command line, and how.                                               |
|-----------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------|
| [`PYTHONS`](#openloops.inline_code.PYTHONS)        | The programs whose `-c` code is read ([`python_reads()`](#openloops.inline_code.python_reads)) rather than refused. |

### Functions

| [`python_code`](#openloops.inline_code.python_code)(args)       | The code of <br/><br/>```<br/>``<br/>```<br/><br/>python .                          |
|--------------------------------------------------------------------------|-------------------------------------------------------------------------------------|
| [`python_reads`](#openloops.inline_code.python_reads)(code)      | `""` when the `python -c` program *code* only reads, else why not.                  |
| [`runs_inline`](#openloops.inline_code.runs_inline)(name, args) | The option by which *name* (version suffix removed) runs code from *args*, or `""`. |

### Classes

| [`InlineForm`](#openloops.inline_code.InlineForm)([letters, rest, digits, modules, ...])   | How one program takes code on its command line.   |
|------------------------------------------------------------------------------------------------------|---------------------------------------------------|

### openloops.inline_code.INLINE_FORMS *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [InlineForm](#openloops.inline_code.InlineForm)]* *= {'R': InlineForm(letters='e', rest='', digits='', modules='', urls=False, long=frozenset({'--expr'}), subcommands=frozenset()), 'Rscript': InlineForm(letters='e', rest='', digits='', modules='', urls=False, long=frozenset({'--expr'}), subcommands=frozenset()), 'bb': InlineForm(letters='e', rest='', digits='', modules='', urls=False, long=frozenset({'--eval'}), subcommands=frozenset()), 'bun': InlineForm(letters='ep', rest='rC', digits='', modules='', urls=False, long=frozenset({'--import', '--print', '--eval', '--experimental-loader', '--loader'}), subcommands=frozenset()), 'clj': InlineForm(letters='e', rest='', digits='', modules='', urls=False, long=frozenset({'--eval'}), subcommands=frozenset()), 'clojure': InlineForm(letters='e', rest='', digits='', modules='', urls=False, long=frozenset({'--eval'}), subcommands=frozenset()), 'dc': InlineForm(letters='e', rest='', digits='', modules='', urls=False, long=frozenset({'--expression'}), subcommands=frozenset()), 'deno': InlineForm(letters='', rest='', digits='', modules='', urls=True, long=frozenset({'--eval', '--eval-file'}), subcommands=frozenset({'eval'})), 'elixir': InlineForm(letters='e', rest='', digits='', modules='', urls=False, long=frozenset({'--eval'}), subcommands=frozenset()), 'erl': InlineForm(letters='', rest='', digits='', modules='', urls=False, long=frozenset({'-run', '-s', '-eval'}), subcommands=frozenset()), 'ghc': InlineForm(letters='e', rest='', digits='', modules='', urls=False, long=frozenset({'--eval'}), subcommands=frozenset()), 'ghci': InlineForm(letters='e', rest='', digits='', modules='', urls=False, long=frozenset({'--eval'}), subcommands=frozenset()), 'gjs': InlineForm(letters='c', rest='', digits='', modules='', urls=False, long=frozenset({'--command'}), subcommands=frozenset()), 'gnuplot': InlineForm(letters='e', rest='', digits='', modules='', urls=False, long=frozenset(), subcommands=frozenset()), 'graalpy': InlineForm(letters='c', rest='', digits='', modules='', urls=False, long=frozenset(), subcommands=frozenset()), 'groovy': InlineForm(letters='e', rest='', digits='', modules='', urls=False, long=frozenset({'--eval'}), subcommands=frozenset()), 'guile': InlineForm(letters='ce', rest='', digits='', modules='', urls=False, long=frozenset(), subcommands=frozenset()), 'iex': InlineForm(letters='e', rest='', digits='', modules='', urls=False, long=frozenset({'--eval'}), subcommands=frozenset()), 'ipython': InlineForm(letters='c', rest='', digits='', modules='', urls=False, long=frozenset(), subcommands=frozenset()), 'irb': InlineForm(letters='e', rest='IrxCEFKTW', digits='0', modules='', urls=False, long=frozenset(), subcommands=frozenset()), 'jruby': InlineForm(letters='e', rest='IrxCEFKTW', digits='0', modules='', urls=False, long=frozenset(), subcommands=frozenset()), 'julia': InlineForm(letters='eE', rest='ptJLCOg', digits='', modules='', urls=False, long=frozenset({'--eval', '--print'}), subcommands=frozenset()), 'jython': InlineForm(letters='c', rest='', digits='', modules='', urls=False, long=frozenset(), subcommands=frozenset()), 'kotlin': InlineForm(letters='e', rest='', digits='', modules='', urls=False, long=frozenset({'--eval'}), subcommands=frozenset()), 'lua': InlineForm(letters='e', rest='l', digits='', modules='', urls=False, long=frozenset(), subcommands=frozenset()), 'luajit': InlineForm(letters='e', rest='l', digits='', modules='', urls=False, long=frozenset(), subcommands=frozenset()), 'micropython': InlineForm(letters='c', rest='', digits='', modules='', urls=False, long=frozenset(), subcommands=frozenset()), 'node': InlineForm(letters='ep', rest='rC', digits='', modules='', urls=False, long=frozenset({'--import', '--print', '--eval', '--experimental-loader', '--loader'}), subcommands=frozenset()), 'nodejs': InlineForm(letters='ep', rest='rC', digits='', modules='', urls=False, long=frozenset({'--import', '--print', '--eval', '--experimental-loader', '--loader'}), subcommands=frozenset()), 'perl': InlineForm(letters='eE', rest='IxiCdDVF', digits='l0', modules='Mm', urls=False, long=frozenset(), subcommands=frozenset()), 'php': InlineForm(letters='rBRE', rest='fFdcztS', digits='', modules='', urls=False, long=frozenset({'--process-begin', '--process-code', '--process-end'}), subcommands=frozenset()), 'pypy': InlineForm(letters='c', rest='', digits='', modules='', urls=False, long=frozenset(), subcommands=frozenset()), 'python': InlineForm(letters='c', rest='', digits='', modules='', urls=False, long=frozenset(), subcommands=frozenset()), 'pythonw': InlineForm(letters='c', rest='', digits='', modules='', urls=False, long=frozenset(), subcommands=frozenset()), 'qjs': InlineForm(letters='e', rest='', digits='', modules='', urls=False, long=frozenset({'--eval'}), subcommands=frozenset()), 'racket': InlineForm(letters='e', rest='', digits='', modules='', urls=False, long=frozenset({'--eval'}), subcommands=frozenset()), 'ruby': InlineForm(letters='e', rest='IrxCEFKTW', digits='0', modules='', urls=False, long=frozenset(), subcommands=frozenset()), 'sbcl': InlineForm(letters='e', rest='', digits='', modules='', urls=False, long=frozenset({'--eval'}), subcommands=frozenset()), 'scala': InlineForm(letters='e', rest='', digits='', modules='', urls=False, long=frozenset({'--eval'}), subcommands=frozenset()), 'swift': InlineForm(letters='e', rest='', digits='', modules='', urls=False, long=frozenset({'--eval'}), subcommands=frozenset()), 'truffleruby': InlineForm(letters='e', rest='IrxCEFKTW', digits='0', modules='', urls=False, long=frozenset(), subcommands=frozenset()), 'ts-node': InlineForm(letters='ep', rest='rC', digits='', modules='', urls=False, long=frozenset({'--import', '--print', '--eval', '--experimental-loader', '--loader'}), subcommands=frozenset()), 'tsx': InlineForm(letters='ep', rest='rC', digits='', modules='', urls=False, long=frozenset({'--import', '--print', '--eval', '--experimental-loader', '--loader'}), subcommands=frozenset())}*

`python3.12` is `python`) that run code given on
their command line, and how. Every program here other than [`PYTHONS`](#openloops.inline_code.PYTHONS) is refused
whenever the form appears: the code cannot be read here.

* **Type:**
  Programs (version suffix removed

### *class* openloops.inline_code.InlineForm(letters='', rest='', digits='', modules='', urls=False, long=frozenset({}), subcommands=frozenset({}))

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

How one program takes code on its command line.

*letters*: short options that take code (`e` for `-e`, also inside a group such as
`-ne`); *rest*: short options whose value is the rest of their group (`perl
-Mfeature`: the `e` there is part of a module name); *long*: whole option words that
take code (`--eval`, `--eval=CODE`, erl’s `-eval`); *subcommands*: a first
operand that makes what follows code (`deno eval`); *digits*: short options whose
value is the digits that follow them (`perl -l0ne`: `l` takes `0`, then `ne`);
*modules*: short options whose value is a module name and must look like one (`perl
-M`: its text is spliced into `use ...;`); *urls*: an operand that is a `data:` or
`http(s):` URL is code (`deno run https://...`).

### openloops.inline_code.PYTHONS *= frozenset({'pypy', 'python', 'pythonw'})*

The programs whose `-c` code is read ([`python_reads()`](#openloops.inline_code.python_reads)) rather than refused.

### openloops.inline_code.python_code(args)

The code of `python ... -c CODE`, read as CPython reads its options, or `None`.

In a group (`-Ic`), `c` takes the rest of the group or the next word; `-X` /
`-W` take a value; `-m` and the first operand end the options.

```pycon
>>> python_code(['-I', '-c', 'print(1)']), python_code(['-Icprint(1)'])
('print(1)', 'print(1)')
>>> python_code(['-W', 'ignore', '-c', 'x']), python_code(['s.py', '-c', 'x'])
('x', None)
>>> python_code(['-m', 'json.tool', '-c'])
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.inline_code.python_reads(code)

`""` when the `python -c` program *code* only reads, else why not.

```pycon
>>> python_reads('import re,sys; m=re.search("x", sys.stdin.read()); sys.exit(0 if m else 1)')
''
>>> python_reads('open("x", "w")'), python_reads('import subprocess')
('opens a file for writing', 'imports subprocess')
>>> python_reads('from pathlib import Path; Path("x").unlink()')
'uses .unlink'
>>> python_reads('print("a-b".replace("-", "_"))'), python_reads('import pathlib; pathlib.Path("a").replace("b")')
('', 'uses .replace')
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.inline_code.runs_inline(name, args)

The option by which *name* (version suffix removed) runs code from *args*, or `""`.

Every word is scanned, not only those before the first operand: an option taking a
value this table does not know would otherwise hide a later `-e` (refusing a script
that takes an `-e` argument of its own is the price).

```pycon
>>> runs_inline('perl', ['-lne', 'print', 'f']), runs_inline('node', ['--eval=x'])
('-e', '--eval')
>>> runs_inline('perl', ['-l012ne', 'x']), runs_inline('perl', ['-pi.bak', 'f'])
('-e', '')
>>> runs_inline('deno', ['eval', 'x']), runs_inline('deno', ['run', 'x.ts'])
('eval', '')
>>> runs_inline('perl', ['-MList::Util=sum', 'f']), runs_inline('perl', ['-MPOSIX;system(1)'])
('', '-M')
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
