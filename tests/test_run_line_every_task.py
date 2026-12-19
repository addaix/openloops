"""Every manual task the runbook can track carries its Run it line (#178 in the owner's tracker).

Two kinds lacked it: a command in a fence that names no language (the runbook never saw
it), and a task done by hand (a browser step, an app) whose Verify line names a command.
The first gets its fence tagged ``bash``; the second is planned as one step that waits for
the owner's Enter, then the Verify line runs and closes the issue. A task with neither a
command nor a Verify command (a decision) gets no line: nothing could close it.
"""

from __future__ import annotations

from openloops.obligations import (
    HAND_STEP,
    done_by_hand,
    has_run_line,
    not_runnable,
    run_line_missing,
    untagged_command_fences,
)
from openloops.runbook_issue import plan_from_issue
from openloops.runbook_run import approve, run_plan
from openloops.task_lint import check_task, repair_task

from test_runbook import NOW, _closes, _store

REF = "me/r#7"
UNTAGGED = (
    "**Ask:** make the app, then store its token.\n\n"
    "**1.** Open [the page](https://example.com/apps) and click Create.\n\n"
    "**2.** Run this:\n```\ncd ~ && security add-generic-password -U -s x -a y -w && tool sync x\n```\n\n"
    "**Verify:** `test -f /nonexistent/x`\n\n<!-- needs-human -->\n"
)
BY_HAND = (
    "**Ask:** turn on the setting in the app.\n\n"
    "1. Open Settings, then Capabilities.\n2. Switch on Files.\n\n"
    "**Verify:** `test -f /nonexistent/files`\n\n<!-- needs-human -->\n"
)
DECISION = "**Ask:** pick A or B.\n\n**Recommendation:** A\n\n<!-- needs-human -->\n"


def test_an_untagged_command_fence_is_found_and_prose_or_settings_are_not():
    assert untagged_command_fences(UNTAGGED)
    assert not untagged_command_fences("```\nGo to https://a.b and click Save\n```")
    assert not untagged_command_fences("```\nKEY=\nOTHER=\n```")
    assert not untagged_command_fences("<details>\n```\ncd ~ && ls\n```\n</details>")


def test_the_lint_flags_it_and_the_fix_tags_it_then_adds_the_run_line():
    assert "fence-untagged" in [f.code for f in check_task(UNTAGGED, ref=REF)]
    fixed = repair_task(UNTAGGED, REF)
    assert fixed.applied[:2] == ("fence-untagged", "run-line-missing")
    assert "```bash\ncd ~ && security" in fixed.body
    assert f"cd ~ && ol runbook-issue {REF} --page" in fixed.body
    assert has_run_line(fixed.body, REF)
    assert repair_task(fixed.body, REF).body == fixed.body  # idempotent
    step = plan_from_issue({"ref": REF, "title": "t", "body": fixed.body}).steps[0]
    assert step.command.startswith("cd ~ && security") and step.interactive


def test_a_task_done_by_hand_gets_the_line_and_a_step_that_waits_for_him(tmp_path):
    assert done_by_hand(BY_HAND) and run_line_missing(BY_HAND, REF)
    fixed = repair_task(BY_HAND, REF)
    assert "run-line-missing" in fixed.applied
    assert "waits while you do the steps below" in fixed.body
    assert "Or paste the command below." not in fixed.body
    assert not not_runnable(fixed.body)  # the line does not read as a promise broken
    assert "run-line-missing" not in [f.code for f in check_task(fixed.body, ref=REF)]

    plan = plan_from_issue({"ref": REF, "title": "t", "body": fixed.body}, now=NOW)
    (step,) = plan.steps
    assert step.command == HAND_STEP and step.interactive and step.close
    assert step.check == "test -f /nonexistent/files"
    store = _store(tmp_path)
    approve(plan, via="terminal", store=store, now=NOW)
    seen = {}

    def runner(command, *, cwd, timeout, tty, log_path):
        seen.update(command=command, tty=tty, timeout=timeout)
        return 0, ""

    calls, close = _closes()
    report = run_plan(plan, store=store, runner=runner, close=close, tty=True, now=NOW)
    assert seen == {"command": HAND_STEP, "tty": True, "timeout": None}
    assert report["steps"][0]["result"] == "ok"
    assert calls[0][:2] == (REF, "done")


def test_a_decision_with_no_check_gets_no_line():
    assert not run_line_missing(DECISION, REF)
    assert "run-line-missing" not in [f.code for f in check_task(DECISION, ref=REF)]
    assert (
        repair_task(DECISION, REF).body == DECISION
        or "Run it" not in repair_task(DECISION, REF).body
    )


def test_the_writer_accepts_the_fence_tag_and_still_refuses_a_lost_line(
    monkeypatch, tmp_path
):
    from openloops import closer

    from test_runbook import _issue
    from test_task_lint import EditGh

    monkeypatch.setenv("OPENLOOPS_STATE_DIR", str(tmp_path))
    gh = EditGh({REF: _issue(UNTAGGED)})
    kw = {"owners": ("me",), "login": "me", "shared_repos": ()}
    row = closer.repair_body(REF, gh=gh, **kw)
    assert row["action"] == "repaired", row
    assert row["applied"][:2] == ["fence-untagged", "run-line-missing"]
    assert "```bash\ncd ~ && security" in gh.issues[REF]["body"]
    assert closer._additive(UNTAGGED, UNTAGGED.replace("tool sync x", "")).startswith(
        "the repair would drop"
    )
