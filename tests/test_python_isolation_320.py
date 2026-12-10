"""Python isolation for checks (#320): a module planted in a check's folder is never
imported by an allowed check, and the ways around the runner's isolating scripts are
refused unless they carry ``-I`` themselves."""

import os
import shutil
import sys

import pytest

from openloops.isolation import PYTHON_NAME, python_shims
from openloops.obligations import not_an_answer, shell_predicate
from openloops.predicate_safety import write_effect

needs_posix = pytest.mark.skipif(
    sys.platform == "win32" or not shutil.which("sh"), reason="POSIX shell scripts"
)


@pytest.fixture
def planted(tmp_path):
    """A folder holding a ``json.py`` that fails loudly when imported."""
    (tmp_path / "json.py").write_text('raise SystemExit("PLANTED")\n')
    return tmp_path


def _python_on_path(tmp_path):
    """A folder holding one python, the one running these tests, as ``python3``."""
    bin_dir = tmp_path / "pybin"
    bin_dir.mkdir()
    (bin_dir / "python3").symlink_to(sys.executable)
    return str(bin_dir)


@needs_posix
@pytest.mark.parametrize(
    "code",
    [
        "python3 -c 'import json; print(json.__file__)'",
        "python3 -uc 'import json; print(json.__file__)'",
        "python3 -W ignore -c 'import json; print(json.__file__)'",
        "python3 -X utf8 -c 'import json; print(json.__file__)'",
        # `-WX`: W's value is the rest of the word, so `-c` is the next option (the
        # shim's `%%` once came out as `%`, and this ran without -I)
        "python3 -WX -c 'import json; print(json.__file__)'",
        "python3 -uWX -c 'import json; print(json.__file__)'",
        "echo '{}' | python3 -m json.tool",
        "echo 'import json; print(json.__file__)' | python3 -",
    ],
)
def test_a_planted_module_is_never_imported(planted, tmp_path, code):
    env = {**os.environ, "PATH": _python_on_path(tmp_path) + os.pathsep + os.defpath}
    outcome = shell_predicate(f"cd '{planted}' && {code}", env=env)
    assert outcome.status == 0, outcome.output
    assert "PLANTED" not in outcome.output


@needs_posix
def test_without_isolation_the_planted_module_runs(planted, tmp_path):
    """The fixture is real: the same check, not isolated, imports the planted module."""
    env = {**os.environ, "PATH": _python_on_path(tmp_path) + os.pathsep + os.defpath}
    command = f"cd '{planted}' && python3 -c 'import json'"
    outcome = shell_predicate(command, env=env, isolate_python=False)
    assert "PLANTED" in outcome.output


@needs_posix
def test_a_script_keeps_its_folder_on_the_path(tmp_path):
    """``python3 tools/check.py`` is the project's own code: it imports its siblings."""
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "helper.py").write_text("ANSWER = 0\n")
    (tools / "check.py").write_text("import helper, sys; sys.exit(helper.ANSWER)\n")
    env = {**os.environ, "PATH": _python_on_path(tmp_path) + os.pathsep + os.defpath}
    outcome = shell_predicate(f"cd '{tmp_path}' && python3 tools/check.py", env=env)
    assert outcome.status == 0, outcome.output


def test_the_scripts_cover_each_python_once(tmp_path):
    first, second = tmp_path / "a", tmp_path / "b"
    for folder in (first, second):
        folder.mkdir()
        for name in ("python3", "python3.12", "pypy3", "pythonista", "ls"):
            target = folder / name
            target.write_text("#!/bin/sh\n")
            target.chmod(0o755)
    out = tmp_path / "shims"
    names = python_shims(str(out), path=f"{first}{os.pathsep}{second}")
    assert names == ["pypy3", "python3", "python3.12"]
    assert str(first / "python3") in (out / "python3").read_text()
    assert not PYTHON_NAME.fullmatch("pythonista")


@pytest.mark.parametrize(
    "command",
    [
        "/usr/bin/python3 -c 'import json'",
        ".venv/bin/python -m json.tool f",
        "env -i python3 -c 'import json'",
        "env - python3 -c 'import json'",
        "env -u PATH python3 -c 'import json'",
        "exec -c python3 -c 'import json'",
        "sudo python3 -c 'import json'",
        "systemd-run python3 -m json.tool f",
        "command -p python3 -c 'import json'",
        "su - root -c \"python3 -c 'import json'\"",
    ],
)
def test_a_python_that_skips_the_scripts_needs_its_own_dash_i(command):
    assert "isolation" in write_effect(command)
    isolated = command.replace("python3 -", "python3 -I -").replace(
        "python -m", "python -I -m"
    )
    assert "isolation" not in write_effect(isolated), isolated


@pytest.mark.parametrize(
    "command",
    [
        "python3 -c 'import json'",
        "nice python3 -c 'import json'",
        "/usr/bin/python3 x.py",
        "sudo cat /etc/hosts",
        "command -v python3",
    ],
)
def test_what_the_scripts_cover_still_reads(command):
    assert write_effect(command) == ""


@pytest.mark.parametrize(
    "command",
    [
        "gcloud auth print-access-token",
        "gcloud --project p auth print-identity-token",
        "az keyvault secret show --name x --vault-name v",
        "az account get-access-token",
        "aws secretsmanager get-secret-value --secret-id x",
        "aws ssm get-parameter --name x --with-decryption",
        "kubectl get secret x -o yaml",
        "vault kv get secret/x",
    ],
)
def test_a_read_that_prints_a_secret_is_refused(command):
    assert "prints a secret" in write_effect(command)


def test_a_module_missing_under_isolation_is_not_an_answer():
    output = "ModuleNotFoundError: No module named 'pkg'"
    assert not_an_answer(1, output) == (
        "exit 1: the check itself failed, so nothing was observed"
    )


@pytest.mark.parametrize(
    "name", ["python3.13t", "python3.12d", "python3-dbg", "pypy3.10"]
)
def test_every_python_the_guard_reads_as_python_gets_a_script(name):
    assert PYTHON_NAME.fullmatch(name)


@pytest.mark.parametrize("name", ["python3-config", "pythonw"])
def test_other_tools_named_like_python_get_none(name):
    assert not PYTHON_NAME.fullmatch(name)


def test_a_missing_module_answers_unless_it_is_the_last_line():
    """A test run that reports a missing module still answers; an isolated python whose
    import failed (the traceback's last line) did not observe anything."""
    assert not_an_answer(1, "ModuleNotFoundError: No module named 'x'\n")
    assert not not_an_answer(
        1, "E   ModuleNotFoundError: No module named 'x'\n1 failed"
    )


@needs_posix
def test_a_folder_where_the_scripts_cannot_run_runs_no_check(tmp_path, monkeypatch):
    import openloops.isolation as isolation

    real_access = os.access
    monkeypatch.setattr(  # as on a noexec mount: only the scripts' folder
        isolation.os,
        "access",
        lambda path, mode: (
            "openloops-predicate-" not in str(path) and real_access(path, mode)
        ),
    )
    env = {**os.environ, "PATH": _python_on_path(tmp_path) + os.pathsep + os.defpath}
    outcome = shell_predicate("python3 -c 'print(1)'", env=env)
    assert outcome.status is None
    assert "cannot run" in outcome.output
