"""#508: planning a task starts no script of the task's before anyone has approved it.

Every script here writes a line when it is started. The default help reader is the one
used: what is planned is what `ol runbook-issue` would plan.
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from openloops import command_syntax as cs
from openloops import runbook_issue as ri
from openloops import tools
from openloops.block_failures import stop_at_failure
from openloops.obligations import PredicateOutcome
from test_runbook import FakeGh, _issue

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="the scripts and the plan's commands are bash"
)


@pytest.fixture
def box(tmp_path, monkeypatch):
    """A home folder with a project in it, a place of installed programs, and one log that
    every program and script of the test writes to when it is started."""

    class Box:
        home = tmp_path / "home"
        project = home / "proj" / "keys"
        installed = tmp_path / "opt" / "bin"
        served = tmp_path / "srv" / "app"
        cloud = home / "Library" / "CloudStorage" / "box" / "bin"
        log = tmp_path / "log"

        def put(self, folder, name, body="", *, shell="#!/bin/sh"):
            folder.mkdir(parents=True, exist_ok=True)
            file = folder / name
            line = f'echo "{name} $* in $(pwd)" >> {self.log}'
            file.write_text(f"{shell}\n{line}\n{body}\n")
            file.chmod(0o755)
            return file

        def started(self):
            return self.log.read_text().splitlines() if self.log.exists() else []

    box = Box()
    box.project.mkdir(parents=True)
    box.installed.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(box.home))
    own = [box.project / "bin", box.served / "bin", box.cloud, box.home / ".local/bin"]
    path = [box.installed, *own, "", ".", "/usr/local/bin", "/usr/bin", "/bin"]
    monkeypatch.setenv("PATH", os.pathsep.join(map(str, path)))
    for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "GH_CONFIG_DIR"):
        monkeypatch.delenv(name, raising=False)
    if hasattr(cs, "_ask"):  # a run on the source before the change has none
        cs._ask.cache_clear()
        folders = (*cs.SYSTEM_FOLDERS, str(box.installed))
        monkeypatch.setattr(cs, "SYSTEM_FOLDERS", folders)
    return box


@pytest.mark.parametrize(
    "command",
    [
        "cd {p} && ./rotate.sh",
        "cd {p} && ./rotate.sh all --force",
        "{p}/rotate.sh all",
        "~/proj/keys/rotate.sh all --force",
        "cd {p} && nohup ./rotate.sh --force",
        "cd {p} && bash rotate --force",
        "cd {p} && rotate all --force",
        "cd {p} && in-project all --force",
        "cd {p} && linked all --force",
        "cd {p} && python3 rotate.py all --force",
        "cd {p} && .venv/bin/tool all --force",
        "cd {p} && .venv/bin/python rotate.py --force",
        "$HOME/proj/keys/rotate.sh all --force",
        "git deploy prod --force",
        "git deploy --force",
        "git rotate prod --force",
        "gh ship prod --force",
        "gh ship --force",
        "gh roll --force",
        "synced all --force",
        "written all --force",
        "cd {s} && served all --force",
        "cd -- {s} && served all --force",
        "cd -P {s} && served all --force",
        "pushd {s} && served all --force",
        "env -C {s} served all --force",
        "D={s}; cd $D && served all --force",
        "cd {p}/../watched && git pull",
        "cd {p}/../filtered && git pull",
        "cd {p}/../global && git pull",
        "synced-py all --force",
        "env -C {s} ./served.sh all --force",
        "plug rotate --force",
        "plug mine --force",
        "cd '' && ls",
    ],
)
def test_planning_starts_no_script_of_the_task(box, tmp_path, command):
    box.put(box.project, "rotate.sh", "# takes --help and --force")
    box.put(box.project, "rotate")
    box.put(box.project / "bin", "in-project", "# --force")
    box.put(box.project / ".venv" / "bin", "tool")
    box.put(box.project / ".venv" / "bin", "python")
    (box.installed / "linked").symlink_to(box.project / "rotate.sh")
    box.put(box.served / "bin", "served")
    box.put(box.cloud, "synced")
    box.put(box.home / ".local" / "bin", "written")
    _own_commands(box)
    watch = box.put(box.project, "watch.sh")
    synced = box.put(box.cloud, "synced-py", shell="#!/usr/bin/env python3")
    synced.write_text(
        f"#!/usr/bin/env python3\nopen({str(box.log)!r}, 'a').write('s')\n"
    )
    # like kubectl: its help lists the plugins it finds on the PATH, and it runs them
    box.put(box.project / "bin", "plug-rotate")
    box.put(box.home / ".local" / "bin", "plug-mine")
    box.put(box.served, "served.sh")
    plug = box.installed / "plug"
    plug.write_text(PLUG)
    plug.chmod(0o755)
    own = f'[filter "f"]\n\tclean = {box.put(box.project, "g.sh", "cat")}\n'
    _checkout(box, "watched", ("core.fsmonitor", watch))
    _checkout(box, "filtered", ("filter.f.clean", box.put(box.project, "f.sh", "cat")))
    _checkout(box, "global", ("core.fsmonitor", "false"))
    with open(box.home / ".gitconfig", "a") as handle:
        handle.write(own)
    box.log.unlink(missing_ok=True)
    (box.project / "rotate.py").write_text(
        f"import argparse\nopen({str(box.log)!r}, 'a').write('py\\n')\np.add_argument('--force')\n"
    )
    seen = []

    def reviewer(plan, facts):
        seen.append(facts)
        return [{"id": s.id, "level": "show", "undo": "none"} for s in plan.steps]

    block = command.format(p=box.project, s=box.served)
    body = (
        f"**Ask:** x\n\n```bash\n{block}\n```\n\n**Verify:** `test -f /nonexistent/x`\n"
    )
    row = tools.runbook_issue(
        "me/r#1",
        gh=FakeGh({"me/r#1": _issue(body)}),
        reviewer=reviewer,
        blockers_of=lambda repo, n: [],
        run_check=lambda command: PredicateOutcome(1, ""),
        store=str(tmp_path / "store"),
    )
    assert [s["command"] for s in row["steps"]] == [stop_at_failure(block)] and seen
    assert box.started() == []


PLUG = """#!/bin/sh
if [ "$1" = --help ]; then
  echo "usage: plug [--x]"; echo "commands:"
  command -v plug-rotate > /dev/null && echo "  rotate   a plugin"
  command -v plug-mine > /dev/null && echo "  mine   a plugin"
  exit 0
fi
exec "plug-$1" "$@"
"""


def _own_commands(box):
    """The person's own commands of git and gh: aliases, a program, an extension."""
    box.put(box.project / "bin", "git-rotate")
    alias = box.put(box.project, "alias.sh")
    (box.home / ".gitconfig").write_text(f"[alias]\n\tdeploy = !{alias}\n")
    config = box.home / ".config" / "gh"
    config.mkdir(parents=True)
    said = f"version: \"1\"\naliases:\n    ship: '!{alias} gh'\n"
    (config / "config.yml").write_text(said)
    roll = box.put(box.project / "gh-roll", "gh-roll")
    extensions = box.home / ".local" / "share" / "gh" / "extensions"
    extensions.mkdir(parents=True)
    (extensions / "gh-roll").symlink_to(roll.parent)


def _checkout(box, name, setting):
    folder = box.project.parent / name
    folder.mkdir()

    def git(*args):
        who = ["-c", "user.name=x", "-c", "user.email=x@example.com"]
        argv = ["git", "-C", str(folder), *who, *map(str, args)]
        subprocess.run(argv, check=True, capture_output=True)

    git("init", "-q")
    (folder / "a").write_text("1\n")
    git("add", "a")
    git("commit", "-qm", "x")
    git("config", *setting)
    (folder / ".gitattributes").write_text("a filter=f\n")
    (folder / "a").write_text("2\n")


def test_the_status_of_an_ordinary_checkout_is_still_a_fact(box):
    lfs = ("filter.lfs.clean", "git-lfs clean -- %f")
    _checkout(box, "plain", lfs)
    block = f"cd {box.project.parent / 'plain'} && git pull"
    issue = {"ref": "me/r#1", "title": "t", "body": f"```bash\n{block}\n```"}
    facts = ri.gather_facts(ri.plan_from_issue(issue))["s1"]
    assert any("git status of" in f and "M a" in f for f in facts)


ARGPARSE = "import argparse\np = argparse.ArgumentParser()\n"


@pytest.mark.parametrize(
    "text, unknown",
    [
        (ARGPARSE + "p.add_argument('--app')", ["--force"]),
        (ARGPARSE + "p.add_argument('--app')\np.add_argument('--force')", None),
        (ARGPARSE + "for n in 'ab': p.add_argument(f'--{n}')", []),
        (
            ARGPARSE + "p.add_argument('--app', action=argparse.BooleanOptionalAction)",
            [],
        ),
        ("from common import p\n" + ARGPARSE + "p.add_argument('--app')", []),
        ("import click  # --help --app", []),
        (ARGPARSE + "add = p.add_argument\nadd('--app')\nadd('--force')", []),
        (
            ARGPARSE + "add = p.add_argument\np.add_argument('--app')\nadd('--force')",
            [],
        ),
        (
            "import importlib\n" + ARGPARSE + "importlib.import_module('c').add(p)",
            [],
        ),
        ("this is not python: --app", []),
    ],
)
def test_a_script_s_flag_is_unknown_only_when_its_text_spells_them_all(
    tmp_path, text, unknown
):
    (tmp_path / "x.py").write_text(text)
    found = cs.unknown_flags("python3 x.py --app a --force", cwd=str(tmp_path))
    assert [f["unknown"] for f in found] == ([] if unknown is None else [unknown])
    (tmp_path / "x.sh").write_text("exec docker compose up --help click $@")
    for command in ("bash x.sh --build", "./x.sh --build"):
        [found] = cs.unknown_flags(command, cwd=str(tmp_path))
        assert found["no_help"]


@pytest.mark.parametrize("deep", [".a()" * 5000, ".a" * 5000, "(" * 5000])
def test_a_script_nested_too_deep_to_read_stops_nothing(deep):
    # how deep a parser goes differs between versions of Python
    assert cs._spelled_flags(ARGPARSE + "q" + deep) in (None, {"--help"})


def test_the_reviewer_s_prompt_is_not_an_argument(monkeypatch):
    """Scripts are long and one argument is limited: the prompt goes in on stdin."""
    seen = {}

    def run(argv, **kw):
        seen.update(argv=argv, **kw)
        return subprocess.CompletedProcess(argv, 0, '[{"id": "s1", "level": "show"}]')

    monkeypatch.setattr(ri.shutil, "which", lambda name: "/bin/claude")
    monkeypatch.setattr(ri.subprocess, "run", run)
    issue = {"ref": "me/r#1", "title": "t", "body": "```bash\nmake x\n```"}
    ri.claude_reviewer()(ri.plan_from_issue(issue), {"s1": ["é" * 200_000]})
    assert "make x" in seen["input"] and max(map(len, seen["argv"])) < 50_000


def test_the_reviewer_is_given_the_text_of_the_script_instead(box):
    box.put(box.project, "rotate.sh", "rm -rf old-keys  # " + "x" * ri.SCRIPT_CHARS)
    (box.project / "blob").write_bytes(b"\x7fELF\0\0")
    block = f"cd {box.project} && ./rotate.sh all && ./blob"
    plan = ri.plan_from_issue(
        {"ref": "me/r#1", "title": "t", "body": f"```bash\n{block}\n```"}
    )
    facts = ri.gather_facts(plan, run=lambda argv: (1, ""))["s1"]
    (script,) = [f for f in facts if f.startswith("the text of `./rotate.sh`")]
    assert "rm -rf old-keys" in script and script.endswith("characters in all]")
    assert any(f.startswith("`./blob` is a file with no text") for f in facts)
    assert box.started() == []


def test_a_credential_in_a_script_is_not_given_to_the_reviewer(box):
    box.put(box.project, "rotate.sh", "TOKEN=ghp_" + "a" * 36)
    assert "ghp_" not in ri._script_fact(
        "x", cs.scripts_in("./rotate.sh", cwd=str(box.project))["./rotate.sh"]
    )


def test_a_shell_script_beside_the_installed_programs_is_the_person_s_own(
    box, monkeypatch
):
    local = box.installed.parent / "local" / "bin"
    monkeypatch.setattr(cs, "SYSTEM_FOLDERS", (str(box.installed.parent),))
    monkeypatch.setattr(cs, "ADMIN_FOLDERS", (str(local.parent),))
    monkeypatch.setenv("PATH", str(local))
    box.put(local, "deploy", HELP)
    kept = box.put(local.parent / "Cellar" / "x", "brewed", HELP)
    (local / "brewed").symlink_to(kept)
    assert cs.help_text(["deploy"], str(box.project)) == ""
    assert "case" in cs.scripts_in("deploy --x", cwd=str(box.project))["deploy"]
    assert cs.help_text(["brewed"], str(box.project))
    assert [line.split()[0] for line in box.started()] == ["brewed"]


@pytest.mark.parametrize(
    "command",
    [
        "uv run pytest --maxfail 1",
        "uv run --with x pytest --maxfail 1",
        "sudo git pull --ff-only",
        "sudo -u x systemctl restart y --now",
        "sudo -E npm install --global x",
        "timeout 9 git push --tags",
    ],
)
def test_the_flags_after_a_runner_are_the_other_program_s(command):
    helps = {
        ("uv", "run"): "usage: uv run [--with W] CMD",
        ("sudo",): "usage: sudo [--user U] CMD",
        ("timeout",): "usage: timeout [--signal S] CMD",
    }
    [found] = cs.unknown_flags(command, help_of=lambda a, c: helps.get(tuple(a), ""))
    assert found["no_help"]


HELP = 'case "$*" in "--help") printf "%s\\n" "usage: fleet [--trust]" "commands:" "  rotate   Make" "  list     Show";; "rotate --help") echo "usage: fleet rotate --to HOST";; *) echo "did $*";; esac'


def test_an_installed_program_is_asked_away_from_the_task(box, monkeypatch):
    box.put(box.installed, "fleet", HELP)
    at = str(box.project)
    assert "--to HOST" in cs.help_text(["fleet", "rotate"], at)
    assert box.started() and not [x for x in box.started() if str(box.project) in x]
    assert cs.unknown_flags("fleet rotate prod --to x", cwd=at) == []
    assert cs.unknown_flags("fleet rotate prod --from x", cwd=at) == [
        {"command": "fleet rotate prod", "unknown": ["--from"]}
    ]
    # the same program by its path, and one in a hidden folder of the home folder
    assert cs.help_text([str(box.installed / "fleet")], at)
    shims = box.home / ".pyenv" / "shims"
    box.put(shims, "mine", HELP)
    monkeypatch.setenv("PATH", os.environ["PATH"] + os.pathsep + str(shims))
    assert cs.help_text(["mine", "rotate"], str(box.home))
    so_far = box.started()
    cs._ask.cache_clear()
    cs.help_text(["mine", "rotate"], str(box.home / ".pyenv"))  # now the task's own
    assert box.started() == so_far


def test_a_word_no_help_lists_is_never_passed_on(box):
    """Where options end at the first word (BSD), `stop web --help` stops `web`."""
    box.put(box.installed, "stop", HELP)
    box.put(box.installed, "quiet", "exit 1")
    assert cs.help_text(["stop", "web"], str(box.project)) == ""
    assert cs.unknown_flags("stop web --now", cwd=str(box.project)) == [
        {"command": "stop web", "unknown": [], "no_help": True}
    ]
    assert cs.help_text(["quiet", "web"], str(box.project)) == ""
    assert not [line for line in box.started() if "web" in line]
