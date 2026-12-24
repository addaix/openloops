"""A sign-in step runs attached to the owner's terminal, never piped until it times out.

A step such as ``ssh -t host 'claude auth login'`` prints a link and waits for a pasted
code. Read as unattended, it ran with its input closed and its output captured, so the
owner saw nothing until its time limit. The command itself says it needs him: a sign-in
verb, or ``ssh -t`` (sign-here writes ``-t`` exactly when a step reads from the terminal).
"""

from __future__ import annotations

import time

import pytest

from openloops.command_risk import interactive_reasons
from openloops.facets import task_facets
from openloops.runbook_issue import plan_from_issue
from openloops.runbook_run import approve, run_plan
from openloops.task_body import labels_of, parse_task_body

from test_runbook import NOW, _closes, _store

SIGN_IN = "ssh -t host 'cd ~ && claude auth login'"
BODY = (
    "**Ask:** Sign Claude Code on the server back in. It prints a link; paste the code back:\n\n"
    f"```bash\n{SIGN_IN}\n```\n\n"
    "**Verify:** `ssh host test -s creds.json`\n"
)


@pytest.mark.parametrize(
    "command",
    [
        SIGN_IN,
        "claude auth login",
        "claude setup-token",
        "docker login ghcr.io",
        "ssh -t host tw-edit-secret",
        "ssh -tt host 'sudo true'",
        "ssh -At host x",
        "gh auth login",
    ],
)
def test_a_sign_in_or_a_forced_terminal_needs_the_owner(command):
    assert interactive_reasons(command)


@pytest.mark.parametrize(
    "command",
    [
        "ssh host uptime",
        "ssh -oPort=22 host ls",  # -o takes a value: its 't' is not -t
        "ssh host 'sort -t, -k2 f'",
        "cat login.txt",
        "gh issue view 1",
    ],
)
def test_ordinary_commands_do_not(command):
    assert interactive_reasons(command) == []


def test_gh_auth_login_is_named_once():
    assert interactive_reasons("gh auth login") == ["a cloud login"]


def test_the_task_is_labelled_hands_not_run():
    assert "do/hands" in labels_of(parse_task_body(BODY))
    assert "do/run" not in labels_of(parse_task_body(BODY))


def test_the_sign_in_runs_on_his_terminal_with_no_limit_then_checks_and_closes(
    tmp_path,
):
    plan = plan_from_issue(
        {"ref": "me/r#373", "title": "sign in", "body": BODY}, now=NOW
    )
    (step,) = plan.steps
    assert step.interactive and step.close and step.check
    store = _store(tmp_path)
    approve(plan, via="terminal", store=store, now=NOW)
    seen = {}

    def runner(command, *, cwd, timeout, tty, log_path):
        seen.update(command=command, timeout=timeout, tty=tty)
        return 0, ""

    calls, close = _closes()
    said = []
    report = run_plan(
        plan,
        store=store,
        runner=runner,
        close=close,
        tty=True,
        say=said.append,
        now=NOW,
    )
    assert seen == {"command": SIGN_IN, "timeout": None, "tty": True}
    assert "needs you at this keyboard" in "\n".join(said)
    assert [r["result"] for r in report["steps"]] == ["ok"]
    assert calls[0][:2] == ("me/r#373", "done") and calls[0][2].endswith(step.check)


def test_without_a_terminal_the_sign_in_is_not_run_but_named(tmp_path):
    plan = plan_from_issue(
        {"ref": "me/r#373", "title": "sign in", "body": BODY}, now=NOW
    )
    store = _store(tmp_path)
    approve(plan, via="terminal", store=store, now=NOW)
    ran = []

    def runner(command, **kw):
        ran.append(command)
        return 0, ""

    report = run_plan(
        plan, store=store, runner=runner, close=_closes()[1], tty=False, now=NOW
    )
    assert ran == []
    assert report["steps"][0]["result"] == "needs-terminal"


@pytest.mark.parametrize(
    "command",
    [
        "priv secrets check NAME --source prompt --on tw",
        "priv secrets check NAME --on tw --source=prompt",
        "priv secrets check -s prompt NAME",
        "priv secrets check NAME -sprompt",
        "priv secrets check NAME -ns 'prompt'",
        "priv secrets check NAME --sour prompt",
        "priv secrets check NAME \\\n  --source \\\n  prompt",
        "priv secrets push NAME --source prompt --to iq",
        "ssh tw 'priv secrets check NAME -s prompt'",
        "priv \\\n secrets \\\n push NAME --source prompt --to iq",
        "priv secrets push NAME '--source=prompt' --to iq",
        'priv secrets push NAME "--source" prompt --to iq',
        'bash -c "priv secrets push NAME --source \\"prompt\\" --to iq"',
        "priv secrets check A && priv secrets push B -s prompt --to iq",
    ],
)
def test_a_secret_asked_at_the_terminal_needs_the_owner(command):
    """`--source prompt` waits for the owner to paste the value (#443)."""
    assert interactive_reasons(command) == [
        "credentials: waits for a pasted secret (priv secrets --source prompt)"
    ]


@pytest.mark.parametrize(
    "command",
    [
        "priv secrets check NAME --source tw --on mac",
        "priv secrets check PROMPT_KEY --source prompter",
        "priv secrets check prompt --on tw",
        "priv secrets names --on tw; echo --source prompt",
        "priv secrets check NAME --on tw && x -s prompt",
    ],
)
def test_a_check_from_a_machine_does_not(command):
    assert interactive_reasons(command) == []


def test_a_task_that_asks_for_the_secret_is_a_step_for_the_owners_hands():
    """Filed as a run plan's step, it goes to the terminal half (#443)."""
    body = (
        "**Ask:** Paste the new value once:\n\n"
        "```bash\npriv secrets check NAME --source prompt --on tw\n```\n\n"
        "**Verify:** `ssh host test -s creds.json`\n"
    )
    task = parse_task_body(body)
    assert {"do/hands", "needs/secret"} <= set(labels_of(task))
    assert "secret" in task_facets({"command": task.command})["touches"]


@pytest.mark.parametrize("unit", ["priv secrets check ", "priv secrets check -s ", " "])
def test_a_long_run_of_the_command_takes_linear_time(unit):
    text = "priv secrets push " + unit * (60_000 // len(unit))
    start = time.perf_counter()
    interactive_reasons(text)
    assert time.perf_counter() - start < 2
