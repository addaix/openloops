"""A plan's commands are checked against their programs' --help before it is saved."""

import json
import sys
import textwrap

import pytest

from openloops import tools
from openloops.command_syntax import help_text, unknown_flags

HELPS = {
    ("crowsnest", "revive"): "usage: crowsnest revive [--cwd CWD] [--home HOME] name",
    ("git", "pull"): "usage: git pull [--ff-only] [-q]",
}


def fake_help(argv, cwd=None):
    return HELPS.get(tuple(argv), "")


def test_an_unknown_flag_is_found_and_a_known_one_is_not():
    assert unknown_flags("crowsnest revive yoga --trust", help_of=fake_help) == [
        {"command": "crowsnest revive yoga", "unknown": ["--trust"]}
    ]
    assert (
        unknown_flags("crowsnest revive yoga --cwd x --home iq", help_of=fake_help)
        == []
    )
    # git's lead options are skipped to find the subcommand
    assert unknown_flags("git -C ~/r pull -q --ff-only", help_of=fake_help) == []


def test_help_is_asked_in_the_folder_the_command_cds_to():
    seen = []
    unknown_flags(
        "cd /a && cd b && tool sub --x",
        cwd="/start",
        help_of=lambda argv, cwd: seen.append(cwd) or "usage: --x",
    )
    assert seen == ["/a/b"]


def _script(tmp_path, body):
    path = tmp_path / "tool.py"
    path.write_text(textwrap.dedent(body))
    return path


def test_a_script_that_ignores_help_is_never_run(tmp_path):
    marker = tmp_path / "ran"
    _script(tmp_path, f"open({str(marker)!r}, 'w').write('x')\n")
    assert help_text([sys.executable, "tool.py"], str(tmp_path)) == ""
    assert not marker.exists()


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="plan commands are bash; a Windows path does not survive shell parsing",
)
def test_an_argparse_script_answers_and_its_flags_are_checked(tmp_path):
    _script(
        tmp_path,
        """
        import argparse
        p = argparse.ArgumentParser()
        p.add_argument("--app")
        p.parse_args()
    """,
    )
    cmd = f"cd {tmp_path} && {sys.executable} tool.py --app x --force"
    assert unknown_flags(cmd) == [
        {"command": f"{sys.executable} tool.py", "unknown": ["--force"]}
    ]


def _plan_file(tmp_path, command):
    plan = {
        "id": "p1",
        "created": "2026-12-03T00:00:00+00:00",
        "steps": [{"id": "s1", "issue": "me/r#1", "command": command, "check": None}],
    }
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    return str(path)


#: The plan's issue is the person's own text (#189): an unedited body, no GitHub read.
MINE = dict(
    history_of=lambda ref: {
        "author": {"login": "me"},
        "userContentEdits": {"totalCount": 0, "nodes": []},
    },
    login="me",
)


def test_save_refuses_a_plan_with_an_unknown_flag_unless_allowed(tmp_path):
    path = _plan_file(tmp_path, "crowsnest revive yoga --trust")
    store = str(tmp_path / "store")
    with pytest.raises(ValueError, match="--trust"):
        tools.runbook_save(path, store=store, help_of=fake_help, **MINE)
    row = tools.runbook_save(
        path, store=store, help_of=fake_help, allow_unknown_flags=True, **MINE
    )
    assert row["plan"] == "p1" and row["syntax"]
    checked = tools.runbook_check("p1", store=store, help_of=fake_help)
    assert checked["syntax"] and "--trust" in checked["syntax"][0]


# A global option placed before the subcommand (``pnpm --filter x run build``) is listed
# in the subcommand's help or in the long help, not always in the short top-level one.
PNPM = {
    ("pnpm",): "Usage: pnpm [command] [flags]\n  --version  print the version",
    (
        "pnpm",
        "run",
    ): "Usage: pnpm run [flags]\n  -F, --filter <selector>  filter\n  --if-present  skip",
    ("pnpm", "install"): "Usage: pnpm install\n  --frozen-lockfile  no lockfile writes",
}


def pnpm_help(argv, cwd=None):
    return PNPM.get(tuple(argv), "")


def test_a_global_option_before_the_subcommand_is_looked_up_in_the_subcommands_help():
    # the value after the option (`raster-trace`) must not be read as the subcommand
    assert (
        unknown_flags("pnpm --filter raster-trace run build", help_of=pnpm_help) == []
    )
    # a flag that takes no value: the subcommand is the next word
    assert unknown_flags("pnpm --if-present run build", help_of=pnpm_help) == []
    assert (
        unknown_flags("pnpm --filter=raster-trace run build", help_of=pnpm_help) == []
    )


def test_a_flag_that_no_help_lists_is_still_found_before_the_subcommand():
    assert unknown_flags("pnpm --bogus x run build", help_of=pnpm_help) == [
        {"command": "pnpm", "unknown": ["--bogus"]}
    ]


def test_the_primary_help_still_decides_when_it_lists_the_flag():
    assert unknown_flags("pnpm install --frozen-lockfile", help_of=pnpm_help) == []
    assert unknown_flags("pnpm install --nope", help_of=pnpm_help) == [
        {"command": "pnpm install", "unknown": ["--nope"]}
    ]
