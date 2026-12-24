"""Coverage for the run-plan executor and the issue-to-plan builder: failures and refusals.

What runs is what was approved, so these pin the edges: a plan id that cannot be a file
name, an unreadable store entry, a step that cannot start or runs out of time, a reviewer
that cannot be run or answers badly, and a comment history GitHub does not give.
"""

import json
import os
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from openloops import runbook_issue as ri
from openloops import runbook_run as rr
from openloops.runbook import Plan, Step

posix_only = pytest.mark.skipif(
    not os.path.exists("/bin/bash") or not hasattr(os, "getpgid"),
    reason="run plans run their commands with /bin/bash",
)

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def _plan(pid="p1", command="echo hi"):
    return Plan(
        pid, NOW.isoformat(), steps=[Step("s1", "me/r#1", command, level="run")]
    )


# ------------------------------------------------------------------------- the store


def test_a_plan_id_that_is_not_a_file_name_is_refused(tmp_path):
    with pytest.raises(ValueError, match="use letters, digits"):
        rr.save_plan(_plan("../evil"), store=rr.runbooks_store(tmp_path))


def test_a_plan_loads_by_id_or_by_file_and_a_missing_one_says_where_it_looked(tmp_path):
    store = rr.runbooks_store(tmp_path / "rb")
    plan = _plan()
    rr.save_plan(plan, store=store)
    assert rr.load_plan("p1", store=store).id == "p1"
    file = tmp_path / "plan.json"
    file.write_text(json.dumps(plan.to_dict()))
    assert rr.load_plan(str(file), store=store).steps[0].command == "echo hi"
    with pytest.raises(KeyError, match="no run plan 'nope'"):
        rr.load_plan("nope", store=store)


def test_approving_twice_does_not_stretch_the_window(tmp_path):
    store = rr.runbooks_store(tmp_path)
    plan = _plan()
    first = rr.approve(plan, via="terminal", store=store, now=NOW)
    again = rr.approve(
        plan, via="terminal", store=store, now=NOW + timedelta(minutes=5)
    )
    assert again == first


def test_an_unreadable_plan_is_skipped_and_an_unreadable_report_is_said(tmp_path):
    store = rr.runbooks_store(tmp_path)
    rr.save_plan(_plan(), store=store)
    store["plans/broken.json"] = "{not json"
    store["reports/p1-20261206T120000.json"] = "{not json"
    assert [row["plan"] for row in rr.plans(store=store, now=NOW)] == ["p1"]
    with pytest.raises(ValueError, match="may say what already ran"):
        rr._reports(store, _plan(), digest="x")


# ------------------------------------------------------------------------- the steps


def _stub(status, output=""):
    return lambda command, **kw: (status, output)


@pytest.mark.parametrize(
    "status, output, ok, says",
    [
        (0, "fine", True, ""),
        (3, "boom\n", False, "exited 3 after: boom"),
        (None, rr._INTERRUPTED, False, "you stopped it"),
        (None, f"{rr._TIMED_OUT} 5s]", False, "ran out of time (900s)"),
        (None, "could not start: nope", False, "could not run: could not start"),
    ],
)
def test_a_step_result_says_why_it_failed(status, output, ok, says):
    row = rr.run_step(
        Step("s1", "me/r#1", "x", level="run"), runner=_stub(status, output)
    )
    assert row["ok"] is ok and says in row["why"]
    assert row.get("interrupted", False) is (output == rr._INTERRUPTED)


def test_a_step_whose_output_does_not_match_what_it_expects_fails():
    step = Step("s1", "me/r#1", "x", level="run", expect="^done$")
    row = rr.run_step(step, runner=_stub(0, "something else"))
    assert not row["ok"] and "does not match" in row["why"]


@posix_only
def test_the_shell_runner_refuses_a_missing_working_directory(tmp_path):
    status, why = rr.shell_runner(
        "true", cwd=str(tmp_path / "gone"), timeout=5, tty=False, log_path=None
    )
    assert status is None and "working directory does not exist" in why


@posix_only
def test_a_step_that_runs_out_of_time_is_killed_and_said_so(tmp_path):
    log = tmp_path / "logs" / "step.log"
    status, out = rr.shell_runner(
        "sleep 30", cwd=None, timeout=0.3, tty=False, log_path=log
    )
    assert status is None and rr._TIMED_OUT in out and log.exists()


def test_a_step_that_cannot_start_is_reported_not_raised(monkeypatch, tmp_path):
    def boom(*a, **k):
        raise OSError("no fork")

    monkeypatch.setattr(rr.subprocess, "Popen", boom)
    status, out = rr._piped_run("true", cwd=None, timeout=5, log_path=tmp_path / "l")
    assert status is None and "could not start: no fork" in out


@posix_only
def test_killing_a_step_falls_back_to_the_process_when_its_group_is_gone(monkeypatch):
    killed = []

    class Process:
        pid = 1

        def kill(self):
            killed.append("kill")

        def wait(self, timeout):
            return 0

    def no_group(*a):
        raise ProcessLookupError

    monkeypatch.setattr(rr.os, "getpgid", no_group)
    rr._kill(Process(), group=True)
    assert killed == ["kill"]


# ---------------------------------------------------------------- the issue history


def _gh(status, out):
    return lambda args, **kw: (status, out)


@pytest.mark.parametrize(
    "status, out, says",
    [
        (1, "HTTP 502", "could not read its comments (HTTP 502"),
        (0, "{not json", "could not read its comments"),
        (0, "null", "(no issue)"),
    ],
)
def test_an_issue_history_that_cannot_be_read_is_an_error_not_an_empty_history(
    status, out, says
):
    with pytest.raises(LookupError, match="could not read its comments"):
        ri.issue_history("me/r#1", gh=_gh(status, out))


def test_comment_bodies_are_the_text_of_the_comments_since_the_body_was_edited():
    history = {
        "body": "x",
        "createdAt": "2026-01-01T00:00:00Z",
        "lastEditedAt": None,
        "comments": {
            "nodes": [
                {
                    "createdAt": "2026-02-01T00:00:00Z",
                    "body": "hello",
                    "author": {"login": "me"},
                }
            ]
        },
    }
    assert ri.comment_bodies("me/r#1", history=history) == ["hello"]


# ------------------------------------------------------------------- the reviewer


def test_facts_are_gathered_with_a_real_git_call_that_may_fail(monkeypatch, tmp_path):
    plan = Plan(
        "p", "now", steps=[Step("s1", "me/r#1", f"cd {tmp_path} && ls", level="run")]
    )
    calls = []

    def run(argv, **kw):
        calls.append(argv[0])
        raise OSError("no git")

    monkeypatch.setattr(ri.subprocess, "run", run)
    facts = ri.gather_facts(plan)
    assert isinstance(facts, dict)


class _Done:
    def __init__(self, code, out="", err=""):
        self.returncode, self.stdout, self.stderr = code, out, err


def _reviewer_run(monkeypatch, behaviour):
    monkeypatch.setattr(ri.shutil, "which", lambda name: "/bin/claude")
    monkeypatch.setattr(ri.subprocess, "run", behaviour)
    return ri.claude_reviewer(timeout=5)(_plan(), {})


def test_the_reviewer_runs_claude_with_no_tools_and_returns_its_judgement(monkeypatch):
    seen = {}

    def run(argv, **kw):
        seen.update(argv=argv, env=kw["env"])
        return _Done(0, '[{"id": "s1", "level": "run"}]')

    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CODE_X", "1")
    rows = _reviewer_run(monkeypatch, run)
    assert rows == [{"id": "s1", "level": "run"}]
    assert seen["argv"][:2] == ["/bin/claude", "-p"] and "--tools" in seen["argv"]
    assert "CLAUDECODE" not in seen["env"] and "CLAUDE_CODE_X" not in seen["env"]


@pytest.mark.parametrize(
    "behaviour, says",
    [
        (
            lambda a, **k: (_ for _ in ()).throw(subprocess.TimeoutExpired("c", 5)),
            "no answer in",
        ),
        (
            lambda a, **k: (_ for _ in ()).throw(OSError("too long")),
            "could not be started",
        ),
        (lambda a, **k: _Done(1, "", "model overloaded"), "the reviewer failed"),
    ],
)
def test_a_reviewer_that_cannot_answer_stops_the_plan(monkeypatch, behaviour, says):
    with pytest.raises(RuntimeError, match=says):
        _reviewer_run(monkeypatch, behaviour)


def test_the_shipped_reviewer_instructions_lose_their_front_matter():
    text = ri._agent_prompt()
    assert text and not text.startswith("---")
