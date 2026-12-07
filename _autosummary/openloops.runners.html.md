# openloops.runners

Environment and tool runners for the write guard (#283): pyenv and its clones, asdf, mise,
conda, mamba, micromamba, pixi, hatch, pipenv, rye, direnv, nix, bundle, rustup, tox, nox…

Each runner here is default-deny: a use is a read only when it is one of the runner’s
`Runner.reads` (a subcommand, with any arguments after it) or `Runner.sole`
(read only as the whole argument list: `mise -v` prints the version, but `mise -v run
x` is the verbose flag on a task; `pipenv --venv` reads, `pipenv --venv run x` runs).
The other uses install, switch versions, run a project’s tasks (`pixi run TASK`, `hatch
run`), or evaluate a project’s code (`direnv exec` loads `.envrc`, `nix-shell`
evaluates `shell.nix`, `bundle exec` the `Gemfile`). The exception is a runner that
only hands a command to an environment (`pyenv exec CMD`, `asdf exec CMD`, `conda run
-n ENV CMD`): there CMD is returned to be judged like any command. The variables that
point these runners at other code (`PYENV_ROOT`, `CONDA_EXE`, `CONDARC`…) are
refused by `RUNS_PROGRAM_ENV`. Pure: no I/O.

```pycon
>>> judge('pyenv', ['exec', 'rm', 'x']), judge('pyenv', ['versions'])
(['rm', 'x'], '')
>>> judge('pixi', ['run', 'test'])
'pixi run (runs a task or code the guard cannot read)'
```

### Module Attributes

| [`RUNNERS`](#openloops.runners.RUNNERS)   | The runners, by program name.   |
|------------------------------------------------------------|---------------------------------|

### Functions

| [`judge`](#openloops.runners.judge)(name, args)   | For runner *name* with *args*: the command it hands over (a list of words) to be judged, `""` when it only reads, or the reason it is refused (a string).   |
|----------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------|

### Classes

| [`Runner`](#openloops.runners.Runner)([reads, sole, run, run_values, run_flags])   | What one runner does that reads, and how it hands a command over.   |
|------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------|

### openloops.runners.RUNNERS *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [Runner](#openloops.runners.Runner)]* *= {'asdf': Runner(reads=frozenset({'current', 'info', 'plugin list', 'which', 'where', 'list', 'version'}), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset({'exec'}), run_values=frozenset(), run_flags=frozenset()), 'bundle': Runner(reads=frozenset(), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'conda': Runner(reads=frozenset({'search', 'env list', 'list', 'info'}), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset({'run'}), run_values=frozenset({'--attach', '--label', '-n', '--name', '-a'}), run_flags=frozenset({'--no-capture-output', '-d', '-q', '-v', '--live-stream', '--verbose', '--dev', '--detach', '--quiet', '--debug-wrapper-scripts', '--clean-env'})), 'conda-env': Runner(reads=frozenset(), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'devbox': Runner(reads=frozenset(), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'devenv': Runner(reads=frozenset(), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'direnv': Runner(reads=frozenset({'status', 'version'}), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'flox': Runner(reads=frozenset(), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'fnm': Runner(reads=frozenset(), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'goenv': Runner(reads=frozenset({'latest', 'completions', 'virtualenvs', 'commands', 'versions', 'shims', 'version', 'root', 'prefix', 'version-origin', 'whence', 'version-name', 'which', 'version-file'}), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset({'exec'}), run_values=frozenset(), run_flags=frozenset()), 'hatch': Runner(reads=frozenset({'status'}), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'jenv': Runner(reads=frozenset({'latest', 'completions', 'virtualenvs', 'commands', 'versions', 'shims', 'version', 'root', 'prefix', 'version-origin', 'whence', 'version-name', 'which', 'version-file'}), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset({'exec'}), run_values=frozenset(), run_flags=frozenset()), 'mamba': Runner(reads=frozenset({'search', 'env list', 'list', 'info'}), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset({'run'}), run_values=frozenset({'--attach', '--label', '-n', '--name', '-a'}), run_flags=frozenset({'--no-capture-output', '-d', '-q', '-v', '--live-stream', '--verbose', '--dev', '--detach', '--quiet', '--debug-wrapper-scripts', '--clean-env'})), 'micromamba': Runner(reads=frozenset({'search', 'env list', 'list', 'info'}), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset({'run'}), run_values=frozenset({'--attach', '--label', '-n', '--name', '-a'}), run_flags=frozenset({'--no-capture-output', '-d', '-q', '-v', '--live-stream', '--verbose', '--dev', '--detach', '--quiet', '--debug-wrapper-scripts', '--clean-env'})), 'mise': Runner(reads=frozenset(), sole=frozenset({'-V', '-v', 'version', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'nix': Runner(reads=frozenset(), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'nix-build': Runner(reads=frozenset(), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'nix-channel': Runner(reads=frozenset(), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'nix-collect-garbage': Runner(reads=frozenset(), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'nix-env': Runner(reads=frozenset(), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'nix-instantiate': Runner(reads=frozenset(), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'nix-shell': Runner(reads=frozenset(), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'nix-store': Runner(reads=frozenset(), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'nodenv': Runner(reads=frozenset({'latest', 'completions', 'virtualenvs', 'commands', 'versions', 'shims', 'version', 'root', 'prefix', 'version-origin', 'whence', 'version-name', 'which', 'version-file'}), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset({'exec'}), run_values=frozenset(), run_flags=frozenset()), 'nox': Runner(reads=frozenset(), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'pipenv': Runner(reads=frozenset({'graph'}), sole=frozenset({'-V', '--py', '--where', '-h', '--venv', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'pixi': Runner(reads=frozenset({'search', 'task list', 'info'}), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'pyenv': Runner(reads=frozenset({'latest', 'completions', 'virtualenvs', 'commands', 'versions', 'shims', 'version', 'root', 'prefix', 'version-origin', 'whence', 'version-name', 'which', 'version-file'}), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset({'exec'}), run_values=frozenset(), run_flags=frozenset()), 'rbenv': Runner(reads=frozenset({'latest', 'completions', 'virtualenvs', 'commands', 'versions', 'shims', 'version', 'root', 'prefix', 'version-origin', 'whence', 'version-name', 'which', 'version-file'}), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset({'exec'}), run_values=frozenset(), run_flags=frozenset()), 'rtx': Runner(reads=frozenset(), sole=frozenset({'-V', '-v', 'version', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'rustup': Runner(reads=frozenset(), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'rye': Runner(reads=frozenset({'list', 'toolchain list', 'show'}), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'sdk': Runner(reads=frozenset(), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'spack': Runner(reads=frozenset(), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'tox': Runner(reads=frozenset(), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset()), 'volta': Runner(reads=frozenset(), sole=frozenset({'-V', '-h', '--help', '--version'}), run=frozenset(), run_values=frozenset(), run_flags=frozenset())}*

The runners, by program name.

### *class* openloops.runners.Runner(reads=frozenset({}), sole=frozenset({'--help', '--version', '-V', '-h'}), run=frozenset({}), run_values=frozenset({}), run_flags=frozenset({}))

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What one runner does that reads, and how it hands a command over.

*reads*: subcommands that only read, as one or two words (`"env list"`), with any
arguments after them. *sole*: argument lists of one word that read only on their own.
*run*: subcommands whose remaining words (after the options in *run_values* /
*run_flags*) are a command to judge; any other run option is refused.

### openloops.runners.judge(name, args)

For runner *name* with *args*: the command it hands over (a list of words) to be
judged, `""` when it only reads, or the reason it is refused (a string).

```pycon
>>> judge('conda', ['run', '-n', 'e', 'python', '--version'])
['python', '--version']
>>> judge('conda', ['run', '--cwd', '/tmp', 'ls'])
'conda run --cwd (an option this guard does not know)'
>>> judge('conda', ['env', 'list']), judge('conda', ['install', 'x'])
('', 'conda install (not known to only read)')
>>> judge('mise', ['-v']), judge('mise', ['-v', 'run', 'x'])
('', 'mise -v (not known to only read)')
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)] | [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
