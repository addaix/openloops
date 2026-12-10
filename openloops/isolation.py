"""Python isolation for the checks openloops runs (#320).

A check runs in a folder that may hold anything, and ``python3 -c 'import json; ...'``
imports a ``json.py`` planted there before the real one. :func:`python_shims` writes, into
a folder of the runner's own, one small shell script per python found on ``PATH``
(``python``, ``python3``, ``python3.12``, ``pypy3``...), and :func:`isolated_env` puts that
folder first on ``PATH``. Each script runs the real interpreter with ``-I`` (isolated mode,
since Python 3.4: no current folder, no user site, no ``PYTHON*`` variables) when the
code comes from the command line or the input (``-c``, ``-m``, ``-``, nothing); a script
(``python3 tools/check.py``) is the project's own code and keeps its folder on the path.

A python reached some other way (by a path, ``env -i``, ``sudo``, ``command -p``...)
skips the scripts: the write guard refuses those forms unless they carry ``-I`` themselves
(:func:`openloops.predicate_safety.write_effect`).
"""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Mapping

#: The interpreters given a script: CPython and PyPy by name, versioned or not, with the
#: build suffixes the write guard reads as python too (free-threaded ``python3.13t``,
#: debug ``python3.13d`` and ``python3-dbg``: ``predicate_safety._BUILD_SUFFIX``).
PYTHON_NAME = re.compile(r"(?:python|pypy)(?:\d+(?:\.\d+)*(?:t|d)?)?(?:-dbg)?")

#: The script: ``-I`` unless the first operand is a script file. Options are read as
#: CPython does: a cluster (``-uc``) up to ``W`` or ``X``, whose value is the rest of the
#: word or, when nothing is left, the next word.
_SHIM = r"""#!/bin/sh
# openloops: python isolated (-I) for code given on the command line or the input (#320)
iso=-I
skip=
for a in "$@"; do
  if [ -n "$skip" ]; then skip=; continue; fi
  case $a in
    --check-hash-based-pycs) skip=1 ;;
    --) ;;
    --*) ;;
    -) break ;;
    -*)
      head=${a%%[WX]*}
      case $head in *c*|*m*) break ;; esac
      case $a in "$head"W|"$head"X) skip=1 ;; esac ;;
    *) iso= ; break ;;
  esac
done
exec @REAL@ $iso "$@"
"""


def _quoted(path: str) -> str:
    return "'" + path.replace("'", "'\\''") + "'"


def python_shims(folder: str, *, path: str | None = None) -> list[str]:
    """Write one isolating script per python on *path* (default ``$PATH``) into
    *folder*; return the names written. The first of each name on the path wins, as the
    shell's own lookup would pick it."""
    path = os.environ.get("PATH", os.defpath) if path is None else path
    written: dict[str, str] = {}
    for directory in path.split(os.pathsep):
        if not directory or os.path.abspath(directory) == os.path.abspath(folder):
            continue
        try:
            entries = os.listdir(directory)
        except OSError:
            continue
        for name in sorted(entries):
            if name in written or not PYTHON_NAME.fullmatch(name):
                continue
            real = os.path.join(directory, name)
            if os.path.isfile(real) and os.access(real, os.X_OK):
                written[name] = real
    os.makedirs(folder, exist_ok=True)
    for name, real in written.items():
        shim = os.path.join(folder, name)
        with open(shim, "w", encoding="utf-8") as stream:
            stream.write(_SHIM.replace("@REAL@", _quoted(real)))
        os.chmod(shim, stat.S_IRWXU)
    return sorted(written)


def isolated_env(folder: str, env: Mapping[str, str] | None = None) -> dict[str, str]:
    """*env* (default: this process's) with the scripts of :func:`python_shims` written
    into *folder* and that folder first on ``PATH``."""
    out = dict(os.environ if env is None else env)
    path = out.get("PATH", os.defpath)
    for name in python_shims(folder, path=path):
        if not os.access(os.path.join(folder, name), os.X_OK):
            # a folder on a `noexec` mount: the shell would skip the script and run the
            # real python without -I, so no check runs at all
            raise OSError(f"the isolation scripts in {folder} cannot run (noexec?)")
    out["PATH"] = folder + os.pathsep + path
    return out


__all__ = ["PYTHON_NAME", "isolated_env", "python_shims"]
