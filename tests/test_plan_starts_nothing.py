"""#508: planning a task starts nothing of the task's own before anyone has approved it.

Every script here writes a line when it is started. The default help reader is the one
used: what is planned is what `ol runbook-issue` would plan.
"""

from __future__ import annotations

import os
import sys

import pytest

from openloops import command_syntax as cs
from openloops import runbook_issue as ri
from openloops import tools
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
    path = [str(box.installed), str(box.project / "bin"), "", ".", "/usr/bin", "/bin"]
    monkeypatch.setenv("PATH", os.pathsep.join(path))
    if hasattr(cs, "_ask"):  # a run on the source before the change has none
        cs._ask.cache_clear()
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
    ],
)
def test_planning_starts_no_script_of_the_task(box, tmp_path, command):
    box.put(box.project, "rotate.sh", "# takes --help and --force")
    box.put(box.project, "rotate")
    box.put(box.project / "bin", "in-project", "# --force")
    box.put(box.project / ".venv" / "bin", "tool")
    box.put(box.project / ".venv" / "bin", "python")
    (box.installed / "linked").symlink_to(box.project / "rotate.sh")
    (box.project / "rotate.py").write_text(
        f"import argparse\nopen({str(box.log)!r}, 'a').write('py\\n')\n# --force\n"
    )
    seen = []

    def reviewer(plan, facts):
        seen.append(facts)
        return [{"id": s.id, "level": "show", "undo": "none"} for s in plan.steps]

    block = command.format(p=box.project)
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
    assert [s["command"] for s in row["steps"]] == [block] and seen
    assert box.started() == []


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
    box.put(box.home / ".local" / "bin", "mine", HELP)
    hidden = str(box.home / ".local" / "bin")
    monkeypatch.setenv("PATH", os.environ["PATH"] + os.pathsep + hidden)
    assert cs.help_text(["mine", "rotate"], str(box.home))
    so_far = box.started()
    cs._ask.cache_clear()
    cs.help_text(["mine", "rotate"], str(box.home / ".local"))  # now the task's own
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
