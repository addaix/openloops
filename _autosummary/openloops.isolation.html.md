# openloops.isolation

Python isolation for the checks openloops runs (#320).

A check runs in a folder that may hold anything, and `python3 -c 'import json; ...'`
imports a `json.py` planted there before the real one. [`python_shims()`](#openloops.isolation.python_shims) writes, into
a folder of the runner’s own, one small shell script per python found on `PATH`
(`python`, `python3`, `python3.12`, `pypy3`…), and [`isolated_env()`](#openloops.isolation.isolated_env) puts that
folder first on `PATH`. Each script runs the real interpreter with `-I` (isolated mode,
since Python 3.4: no current folder, no user site, no `PYTHON*` variables) when the
code comes from the command line or the input (`-c`, `-m`, `-`, nothing); a script
(`python3 tools/check.py`) is the project’s own code and keeps its folder on the path.

A python reached some other way (by a path, `env -i`, `sudo`, `command -p`…)
skips the scripts: the write guard refuses those forms unless they carry `-I` themselves
([`openloops.predicate_safety.write_effect()`](openloops.predicate_safety.html.md#openloops.predicate_safety.write_effect)).

### Module Attributes

| [`PYTHON_NAME`](#openloops.isolation.PYTHON_NAME)   | CPython and PyPy by name, versioned or not, with the build suffixes the write guard reads as python too (free-threaded `python3.13t`, debug `python3.13d` and `python3-dbg`: `predicate_safety._BUILD_SUFFIX`).   |
|----------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|

### Functions

| [`isolated_env`](#openloops.isolation.isolated_env)(folder[, env])      | *env* (default: this process's) with the scripts of [`python_shims()`](#openloops.isolation.python_shims) written into *folder* and that folder first on `PATH`.   |
|-----------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`python_shims`](#openloops.isolation.python_shims)(folder, \*[, path]) | Write one isolating script per python on *path* (default `$PATH`) into *folder*; return the names written.                                                                   |

### openloops.isolation.PYTHON_NAME *= re.compile('(?:python|pypy)(?:\\\\d+(?:\\\\.\\\\d+)\*(?:t|d)?)?(?:-dbg)?')*

CPython and PyPy by name, versioned or not, with the
build suffixes the write guard reads as python too (free-threaded `python3.13t`,
debug `python3.13d` and `python3-dbg`: `predicate_safety._BUILD_SUFFIX`).

* **Type:**
  The interpreters given a script

### openloops.isolation.isolated_env(folder, env=None)

*env* (default: this process’s) with the scripts of [`python_shims()`](#openloops.isolation.python_shims) written
into *folder* and that folder first on `PATH`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.isolation.python_shims(folder, `*`, path=None)

Write one isolating script per python on *path* (default `$PATH`) into
*folder*; return the names written. The first of each name on the path wins, as the
shell’s own lookup would pick it.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
