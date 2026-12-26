"""Lines that nothing chains are marked before the yes, and a batch leaves the task out (#551)."""

from __future__ import annotations

import html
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
    "block, line",
    [
        ("cd ts\nnpm ci\nnpm publish", "cd ts"),
        ("cd ts; npm publish", "cd ts"),
        ("cd ts ; npm ci && npm publish", "cd ts"),
        ("echo go; cd 'my site'\nmake", "cd 'my site'"),
        ("cd a || exit 1\ngit pull\nmake", "git pull"),
        ("X=1 git pull -q > log  # first\n\n./deploy", "X=1 git pull -q > log"),
        ("cd a && git pull\n./deploy", "cd a && git pull"),
        ("npm ci && \\\n  npm run build\nnpm publish", "npm ci && \\ npm run build"),
        ("> log\ncd a\nmake", "cd a"),
        ("make build\n./run", "make build"),
        ("uv build -q\nuv publish", "uv build -q"),
        ("cd r\ngit stash\ngit pull\ngit stash pop", "cd r"),
        ("cd " + "a" * 80 + "\nmake", "cd " + "a" * 56 + "…"),
    ],
)
def test_a_line_the_next_one_rests_on_is_marked(block, line):
    said = goes_on_after_failure(block)
    assert said.startswith(f"after `{line}`: join it with `&&` to what needs it")


@pytest.mark.parametrize(
    "block",
    [
        "cd ts && npm ci && npm publish",
        "cd ts &&\n  npm publish",
        "cd ts || exit 1\nnpm publish",
        "cd ts || exit 1; npm publish",
        "cd ts && git pull || exit 2  # out\nnpm publish",
        "npm publish",
        "",
        "# nothing",
        "set -e\ncd ts\nnpm publish",
        "echo start\nset -euo pipefail\ncd ts\nnpm publish",
        "bash -c 'cd a\nb'",
        # a failure that is right, or that nothing rests on
        "cd ~\nol runbook-list",
        "cd /tmp; curl -O https://h/x",
        "cd ..\nmake",
        "cd a\nls",
        "make\necho done",
        "make; echo done",
        "git pull; make",
        "git pull\ngit log -3",
        "lsof -i :8000\nnpm run dev",
        "npm outdated\nnpm update",
        "node -v\nnpm -v",
        "docker rm web\ndocker run --name web img",
        "docker network create web\ndocker compose up -d",
        "git remote add up URL\ngit fetch up",
        "git add -A\ngit commit -m x\ngit push",
        "launchctl unload x.plist\nlaunchctl load x.plist",
        "cp a b\ncp c d",
        "make clean\nmake",
        "make stop\nmake start",
        "make help\nmake",
        "git checkout -- a.lock\ngit pull && make",
        "make -n\nmake",
        "git stash\ngit pull\ngit stash pop",
        "git merge --abort\ngit pull && make",
        "docker compose up -d\npytest\ndocker compose down",
        "npm test\nnpm run lint",
        "uv run pytest\nuv run ruff check .",
        "cd ../..\nmake",
        "cd ${HOME}\nmake",
        "cd\nmake",
        "git pull\ncd sub\nls",
        "> make\n./deploy",
        "cd ts && git pull; ./deploy",
        "yes | make install\n./deploy",
        "make | tail\n./deploy",
        "cd a && docker rm web\ndocker run web",
        "make | tail -3\nnpm publish",
        "ssh -T git@github.com",
        # not looked at
        "cd ts || echo no\nnpm publish",
        "cd ts || exit 1 && a\ncd b\nmake",
        "[ -f x ] && { echo there; exit 0; }\ncd a\nmake",
        "if a; then cd b; fi\nmake",
        "for i in a b; do\n  cd $i\n  make\ndone",
        "cat > f <<'EOF'\ncd a\nmake\nEOF",
        "cd a\nX=$(b)\nmake",
        "cd a\nb `c`\nmake",
        'cd a\nb "$(c)"\nmake',
        "a &\ncd b\nmake",
        "(cd a; b)\nmake",
        "f() { cd a; }\nmake",
        "$TOOL a\ncd b\nmake",
        "cd a\nmake 'open",
        "; cd a\nmake",
    ],
)
def test_another_block_gets_no_mark(block):
    assert goes_on_text(block) == ""


@posix
@pytest.mark.parametrize("line", ["cd nodir", "make install", "cd ./no && make"])
def test_in_bash_the_marked_line_goes_on_and_both_ways_to_write_it_stop(line, tmp_path):
    def runs_on(text):
        subprocess.run(["/bin/bash", "-c", text], cwd=tmp_path, capture_output=True)
        made = (tmp_path / "M").exists()
        (tmp_path / "M").unlink(missing_ok=True)
        return made

    marked = f"{line}\ntouch M"
    assert goes_on_after_failure(marked) and runs_on(marked)
    for stops in (f"{line} && touch M", f"{line} || exit 1\ntouch M"):
        assert not goes_on_after_failure(stops) and not runs_on(stops)


@pytest.mark.parametrize(
    "text",
    ["a\n", "ls\n", ":\n", "cd a\nls\n", "a && ", "'", '"\\', "a\\\n", "\\", "#", "a;", "<", " ", ">a ", "cd ../", "cd " + "." * 50 + "x\n"],
)  # fmt: skip
def test_a_long_block_is_judged_at_once(text):
    start = time.monotonic()
    goes_on_after_failure(text * (100_000 // len(text)) + "'x'")
    assert time.monotonic() - start < 5


def test_the_mark_hides_nothing_in_the_block():
    said = goes_on_text("cd a\u202eb\nmake")
    assert said.startswith("goes on though a line failed") and "\u202e" not in said


def test_no_mark_says_nothing(tmp_path):
    row = _plan(FakeGh({"me/r#1": _issue(QUIET)}), tmp_path, _reviewer(["show"]))
    assert row["steps"][0]["goes_on"] == ""
    assert "a line failed" not in plan_page(row) + cli._issue_plan_text(row)


# --- in a plan -------------------------------------------------------------------------

GOES_ON = "cd /no/such/folder\ntouch x"
MARK = "goes on though a line failed, after `cd /no/such/folder`: join it with `&&`"


def _body(block):
    return f"**Verify:** `test -f /no/such/done`\n\n```bash\n{block}\n```\n"


def test_one_task_runs_as_it_stands_with_the_mark(tmp_path):
    gh = FakeGh({"me/r#1": _issue(_body(GOES_ON))})
    row = _plan(gh, tmp_path, _reviewer(["show"]))
    (step,) = row["steps"]
    assert step["command"] == GOES_ON and step["goes_on"].startswith(MARK)
    assert MARK in html.unescape(plan_page(row))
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
        seen.append(html.unescape(plan_page(row)))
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
    assert "goes on though a line failed" in left["why"]


def test_a_task_done_by_hand_is_not_marked(tmp_path):
    gh = FakeGh({"me/r#1": _issue("**Verify:** `test -f /no/such/done`\n\nDo it.\n")})
    (step,) = _plan(gh, tmp_path, _reviewer(["show"]))["steps"]
    assert step["goes_on"] == ""


def test_the_lint_says_it_with_how_to_write_it():
    line = "**Run it:**\n\n```text\ncd ~ && ol runbook-issue me/r#1\n```\n\n"
    found = {f.code: f for f in check_task(line + _body(GOES_ON), ref="me/r#1")}
    assert found["goes-on"].level == "warning" and MARK in found["goes-on"].message
    assert "write `|| exit 1` at its end" in found["goes-on"].message
    bare = {f.code for f in check_task(_body(GOES_ON), ref="me/r#1")}
    assert "goes-on" not in bare  # with no Run it line, that line comes first
    stops = check_task(line + _body(GOES_ON.replace("\n", " && ")), ref="me/r#1")
    assert "goes-on" not in {f.code for f in stops}
