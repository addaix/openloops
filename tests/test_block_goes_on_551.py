"""Lines that nothing chains are marked before the yes, and a batch leaves the task out (#551)."""

from __future__ import annotations

import subprocess
import sys
import time

import pytest

from openloops import __main__ as cli
from openloops import plan_approval, tools
from openloops import plan_page as plan_page_module
from openloops.block_failures import goes_on_after_failure, goes_on_text
from openloops.plan_page import plan_page
from openloops.task_lint import check_task
from test_runbook import FakeGh, _issue
from test_runbook_issue import QUIET, _batch, _plan, _reviewer

posix = pytest.mark.skipif(sys.platform == "win32", reason="bash only")


@pytest.mark.parametrize(
    "block, line, advice",
    [
        ("cd ts\nnpm ci\nnpm publish", "cd ts", "set -e"),
        ("cd ts; npm publish", "cd ts", "set -e"),
        ("cd ts ; npm ci && npm publish", "cd ts", "set -e"),
        (
            "X=1 git pull  # first\n\nmake 2>&1 | tee log",
            "X=1 git pull # first",
            "set -e",
        ),
        ("cd a && git pull\nmake", "cd a && git pull", ""),
        ("echo go\ncp a 'b; c'\nmake", "cp a 'b; c'", "set -e"),
        ("a \\\n  --x\nb", "a \\ --x", "set -e"),
        ("gh secret set A < f\nrm f\ngh secret set B", "gh secret set A < f", "set -e"),
    ],
)
def test_a_line_that_nothing_chains_is_marked(block, line, advice):
    said = goes_on_after_failure(block)
    assert said.startswith(f"`{line}` has a command after it: chain them with `&&`")
    assert ("make `set -e` the first line" in said) == bool(advice)


@pytest.mark.parametrize(
    "block",
    [
        "cd ts && npm ci && npm publish",
        "cd ts &&\n  npm publish",
        "cd ts && \\\n  npm publish",
        "npm publish",
        "",
        "# nothing",
        "set -e\ncd ts\nnpm publish",
        "echo start\nset -euo pipefail\ncd ts\nnpm publish",
        "bash -c 'a\nb'",
        "python -c 'import x\nx.y()'",
        # a failure that may be an answer, or that hardly matters
        "cd ts || exit 1\nnpm publish",
        "[ -f x ] && { echo there; exit 0; }\ncd a && b",
        "[ -f x ] && cp x y\nmake",
        "test -d x\nmake",
        "ps aux | grep x\nmake",
        "grep -q K f && exit 0\na\nb",
        "if a; then b; fi\nc",
        "for i in a b; do\n  cp $i d\n  make\ndone",
        "a || true\nb\nc",
        "launchctl unload x.plist\nlaunchctl load x.plist",
        "rm -f x\nmkdir y\nmake",
        "node --version\nnpm --version",
        "git status\ngit log -3",
        "REPO=me/r\nexport A=1\nmake && b",
        "read -rs T\ngh secret set K",
        "make\necho done",
        "pytest | tail -3\nuv publish",
        "docker compose down\nmake",
        "security delete-generic-password -s x\nmake",
        "make; echo done",
        "a; b",
        "cd ts; pwd",
        # not looked at
        "cat > f <<'EOF'\na\nb\nEOF",
        "X=$(a)\nb\nc",
        "a &\nb\nc",
        "(cd a; b)\nc",
        "f() { a; }\nb\nc",
        "$TOOL a\nb",
        "a\nb 'open",
        "a `b`\nc\nd",
        "ssh -T git@github.com",
    ],
)
def test_another_block_gets_no_mark(block):
    assert goes_on_text(block) == ""


@posix
@pytest.mark.parametrize(
    "block, chained",
    [
        ("cd nodir\ntouch M", "cd nodir && touch M"),
        ("cd nodir\ntouch M", "set -e\ncd nodir\ntouch M"),
        ("cd nodir; touch M", "cd nodir && touch M"),
        ("cp nofile a\ntouch M", "cp nofile a && touch M"),
        ("cd nodir && cp a b\ntouch M", "cd nodir && cp a b && touch M"),
    ],
)
def test_in_bash_the_marked_block_goes_on_and_what_the_mark_says_stops(
    block, chained, tmp_path
):
    def runs_on(text):
        subprocess.run(["/bin/bash", "-c", text], cwd=tmp_path, capture_output=True)
        made = (tmp_path / "M").exists()
        (tmp_path / "M").unlink(missing_ok=True)
        return made

    assert goes_on_after_failure(block) and runs_on(block)
    assert not goes_on_after_failure(chained) and not runs_on(chained)


@pytest.mark.parametrize(
    "text", ["a\n", "a && ", "'", '"\\', "a\\\n", "\\", "#", "a;", "<", " "]
)
def test_a_long_block_is_judged_at_once(text):
    start = time.monotonic()
    goes_on_after_failure(text * (100_000 // len(text)) + "'x'")
    assert time.monotonic() - start < 5


def test_no_mark_says_nothing(tmp_path):
    row = _plan(FakeGh({"me/r#1": _issue(QUIET)}), tmp_path, _reviewer(["show"]))
    assert row["steps"][0]["goes_on"] == ""
    assert "failed command" not in plan_page(row) + cli._issue_plan_text(row)


# --- in a plan -------------------------------------------------------------------------

GOES_ON = "cd /no/such/folder\ntouch x"
MARK = "goes on after a failed command: `cd /no/such/folder` has a command after it"


def _body(block):
    return f"**Verify:** `test -f /no/such/done`\n\n```bash\n{block}\n```\n"


def test_one_task_runs_as_it_stands_with_the_mark(tmp_path):
    gh = FakeGh({"me/r#1": _issue(_body(GOES_ON))})
    row = _plan(gh, tmp_path, _reviewer(["show"]))
    (step,) = row["steps"]
    assert step["command"] == GOES_ON and step["goes_on"].startswith(MARK)
    assert MARK in plan_page(row).replace("&#x27;", "'")
    (checked,) = tools.runbook_check(row["plan"], store=str(tmp_path))["steps"]
    assert checked["goes_on"] == step["goes_on"]


@pytest.mark.parametrize("page", [False, pytest.param(True, marks=posix)])
def test_the_mark_stands_before_the_question_when_one_task_is_run(
    page, tmp_path, monkeypatch, capsys
):
    gh = FakeGh({"me/r#1": _issue(_body(GOES_ON))})
    row = _plan(gh, tmp_path, _reviewer(["show"]))
    seen = []

    def question(prompt):
        seen.append(capsys.readouterr().out)
        return "no"

    def question_on_page(row, **kw):
        question("")
        seen.append(plan_page(row).replace("&#x27;", "'"))
        return False, "page"

    monkeypatch.setattr(tools, "runbook_issue", lambda ref, review=True: row)
    monkeypatch.setattr(cli, "_at_terminal", lambda: True)
    monkeypatch.setattr(plan_page_module, "can_open_browser", lambda: True)
    monkeypatch.setattr(plan_approval, "confirm_on_page", question_on_page)
    monkeypatch.setattr("builtins.input", question)
    assert cli.runbook_issue("me/r#1", page=page).startswith("not run")
    assert len(seen) == 1 + page and all(MARK in text for text in seen)


def test_a_batch_leaves_the_task_out_and_says_how_to_run_it_alone(tmp_path):
    gh = FakeGh({"me/r#1": _issue(_body(GOES_ON)), "me/r#2": _issue(QUIET)})
    row = _batch(gh, tmp_path, ["me/r#1", "me/r#2"])
    assert [s["issue"] for s in row["steps"]] == ["me/r#2"]
    (left,) = row["skipped"]
    assert left["issue"] == "me/r#1" and f"s1 {MARK}" in left["why"]
    assert "run it alone: cd ~ && ol runbook-issue me/r#1" in left["why"]
    alone = _batch(gh, tmp_path, ["me/r#2"])
    assert (row["plan"], row["hash"]) == (alone["plan"], alone["hash"])


def test_a_batch_leaves_out_a_command_with_no_issue_that_goes_on(tmp_path):
    gh = FakeGh({"me/r#2": _issue(QUIET)})
    row = _batch(gh, tmp_path, ["me/r#2"], also=["cd a; touch b", "touch c"])
    assert [s["command"] for s in row["steps"] if not s["issue"]] == ["touch c"]
    (left,) = row["skipped"]
    assert left["command"] == "cd a; touch b"
    assert "goes on after a failed command" in left["why"]


def test_a_task_done_by_hand_is_not_marked(tmp_path):
    gh = FakeGh({"me/r#1": _issue("**Verify:** `test -f /no/such/done`\n\nDo it.\n")})
    (step,) = _plan(gh, tmp_path, _reviewer(["show"]))["steps"]
    assert step["goes_on"] == ""


def test_the_lint_says_it_with_how_to_write_it():
    line = "**Run it:**\n\n```text\ncd ~ && ol runbook-issue me/r#1\n```\n\n"
    found = {f.code: f for f in check_task(line + _body(GOES_ON), ref="me/r#1")}
    assert found["goes-on"].level == "warning" and MARK in found["goes-on"].message
    assert "make `set -e` the first line" in found["goes-on"].message
    stops = check_task(line + _body(f"set -e\n{GOES_ON}"), ref="me/r#1")
    assert "goes-on" not in {f.code for f in stops}
