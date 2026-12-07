"""Environment and tool runners (#283): pyenv, asdf, mise, conda, mamba, micromamba, pixi,
hatch, pipenv, rye, direnv, nix.

A runner that hands a command to an environment (``pyenv exec CMD``, ``asdf exec CMD``,
``conda run -n ENV CMD``) has CMD judged. Every other use of these programs is refused
unless it is one of their listed reads: they install, switch versions, run project tasks
(``pixi run TASK``, ``hatch run``), or evaluate project code (``direnv exec`` loads
``.envrc``, ``nix-shell`` evaluates ``shell.nix``).
"""

import pytest

from openloops.predicate_safety import write_effect

REFUSED = [
    # the inner command is judged
    "pyenv exec rm -rf x",
    "pyenv exec pip install x",
    "asdf exec rm x",
    "conda run rm -rf x",
    "conda run -n env rm x",
    "conda run --name=env rm x",
    "conda run -p /opt/env --no-capture-output rm x",
    "mamba run -n env touch x",
    "micromamba run -n env touch x",
    "micromamba run -a '' -n env touch x",
    "conda run -n env python -c 'import os; os.remove(\"x\")'",
    "env conda run touch x",
    "sudo pyenv exec touch x",
    # a run option the guard does not know, or one that moves the folder
    "conda run --cwd /tmp ls",
    "conda run --frobnicate ls",
    # runners that run project tasks or evaluate project code
    "pixi run test",
    "pixi exec ls",
    "pixi shell",
    "hatch run test",
    "hatch shell",
    "pipenv run ls",
    "rye run ls",
    "mise exec -- ls",
    "mise x node@20 -- node -v",
    "mise run build",
    "rtx exec -- ls",
    "direnv exec . ls",
    "nix-shell --run ls",
    "nix-shell -p hello",
    "nix develop -c ls",
    "nix run nixpkgs#hello",
    "nix shell nixpkgs#hello",
    # their own writes
    "conda install x",
    "conda create -n x",
    "conda env remove -n x",
    "conda env create -f env.yml",
    "conda config --set a b",
    "mamba install x",
    "pyenv install 3.12",
    "pyenv global 3.12",
    "pyenv local 3.12",
    "pyenv uninstall 3.12",
    "pyenv rehash",
    "asdf install",
    "asdf global python 3.12",
    "mise use node@20",
    "mise install",
    "pixi add x",
    "pixi install",
    "hatch version 1.0",
    "hatch env create",
    "hatch env prune",
    "pipenv install",
    "pipenv lock",
    "rye sync",
    "rye add x",
    "rye version 1.0",
    "direnv allow",
    "direnv deny",
    "nix build",
    "nix profile install x",
    # reads that may write or run project code: `pixi list` can update the lock file and
    # install, `hatch version` can run the project's build hooks, mise config can run code
    "pixi list",
    "hatch version",
    "rye version",
    "mise ls",
    "mise current",
    # a subcommand that cannot be read
    "conda $X",
    "pyenv",
]

READS = [
    "pyenv exec python --version",
    "pyenv exec python3 -c 'import sys; print(sys.version)'",
    "conda run -n env python --version",
    "conda run --name=env --no-capture-output pip list",
    "conda run -p /opt/env ls",
    "micromamba run -n env python -V",
    "asdf exec python --version",
    "pyenv --version",
    "pyenv versions",
    "pyenv version",
    "pyenv which python",
    "pyenv root",
    "pyenv prefix 3.12",
    "conda --version",
    "conda -V",
    "conda info",
    "conda info --envs",
    "conda list",
    "conda list -n env",
    "conda env list",
    "mamba --version",
    "micromamba env list",
    "asdf current",
    "asdf list",
    "asdf where python",
    "mise --version",
    "pixi --version",
    "pixi info",
    "pixi task list",
    "hatch --version",
    "hatch env show",
    "hatch status",
    "pipenv --version",
    "pipenv --where",
    "pipenv --venv",
    "pipenv graph",
    "rye --version",
    "rye show",
    "direnv status",
    "direnv version",
    "nix --version",
    "nix-shell --version",
]


@pytest.mark.parametrize("command", REFUSED)
def test_a_runner_that_runs_or_writes_is_refused(command):
    assert write_effect(command) != "", command


@pytest.mark.parametrize("command", READS)
def test_a_runner_that_reads_is_still_a_read(command):
    assert write_effect(command) == "", (command, write_effect(command))
