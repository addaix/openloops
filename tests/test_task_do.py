"""`ol do <task> -- <command>` (ADR-015 §2-3): check first, the safety seam, a receipt, one report."""

import sys
from datetime import datetime, timezone

import pytest

from openloops import closer, tools
from openloops import task_do as T

from test_runbook import FakeGh, _issue

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
CHECK = "gh issue view 9"


class Checks:
    """A check runner: passes the commands in ``passing`` (a set it can be given later)."""

    def __init__(self, passing=()):
        self.passing = set(passing)
        self.calls = []

    def __call__(self, command):
        self.calls.append(command)
        return closer.PredicateOutcome(0 if command in self.passing else 1, "")


class Runner:
    """The shell runner: records what it ran and answers with ``status``."""

    def __init__(self, status=0, then=None):
        self.status, self.then, self.calls = status, then, []

    def __call__(self, command, *, cwd, timeout, tty, log_path):
        self.calls.append({"command": command, "tty": tty, "timeout": timeout})
        if self.then:
            self.then()
        return self.status, ""


def _gh(body=f"**Verify:** `{CHECK}`", **kw):
    return FakeGh({"me/r#1": _issue(body, **kw)})


def _do(tmp_path, gh, checks, runner, command="npm view x", **kw):
    return T.do_task(
        "me/r#1", command, gh=gh, run_check=checks, runner=runner, owners=("me",),
        login="me", shared_repos=(), receipts_path=tmp_path, now=NOW, **kw,
    )  # fmt: skip


def test_a_command_that_exits_0_and_whose_check_then_passes_closes_the_task(tmp_path):
    checks = Checks()
    runner = Runner(then=lambda: checks.passing.add(CHECK))
    gh = _gh()
    out = _do(tmp_path, gh, checks, runner)
    assert out["action"] == "closed" and out["ran"] and out["status"] == 0
    assert gh.issues["me/r#1"]["state"] == "CLOSED"
    (comment,) = gh.issues["me/r#1"]["comments"]
    assert "outcome **done**" in comment and "Closing: the check passes." in comment
    assert runner.calls == [{"command": "npm view x", "tty": True, "timeout": None}]


def test_its_check_already_passing_runs_nothing_and_closes(tmp_path):
    gh, runner = _gh(), Runner()
    out = _do(tmp_path, gh, Checks({CHECK}), runner)
    assert out["action"] == "closed" and not out["ran"] and runner.calls == []
    assert gh.issues["me/r#1"]["state"] == "CLOSED"
    assert list(tmp_path.glob("*.json")) == []  # no receipt: nothing was attempted


def test_pasting_the_line_twice_is_harmless(tmp_path):
    checks = Checks()
    runner = Runner(then=lambda: checks.passing.add(CHECK))
    gh = _gh()
    _do(tmp_path, gh, checks, runner)
    gh.issues["me/r#1"]["state"] = "OPEN"  # reopened by hand
    again = _do(tmp_path, gh, checks, runner)
    assert again["action"] == "closed" and not again["ran"] and len(runner.calls) == 1


def test_a_closed_or_foreign_task_runs_nothing(tmp_path):
    for kw in ({"state": "CLOSED"}, {"author": "someone-else"}, {"labels": ()}):
        runner = Runner()
        out = _do(tmp_path, _gh(**kw), Checks(), runner)
        assert out["action"] == "refused" and runner.calls == []


@pytest.mark.parametrize(
    "status, kind",
    [
        (1, "failed"),
        (126, "could-not-run"),
        (127, "could-not-run"),
        (130, "interrupted"),
    ],
)
def test_a_command_that_fails_is_recorded_and_writes_nothing_to_the_issue(
    tmp_path, status, kind
):
    gh = _gh()
    out = _do(tmp_path, gh, Checks(), Runner(status))
    assert out["action"] == "open" and out["status"] == status
    assert gh.writes == [] and gh.issues["me/r#1"]["state"] == "OPEN"
    (rec,) = T.receipts(dir=tmp_path)
    assert rec["state"] == kind and rec["status"] == status


def test_the_receipt_is_written_before_the_command_and_a_killed_run_reads_as_stalled(
    tmp_path,
):
    def killed():
        (rec,) = T.receipts(dir=tmp_path)  # what a wrapper killed here would leave
        assert rec["state"] == "stalled" and rec["started"] == "2026-12-06T12:00:00Z"
        raise KeyboardInterrupt

    gh = _gh()
    with pytest.raises(KeyboardInterrupt):
        _do(tmp_path, gh, Checks(), Runner(then=killed))
    (rec,) = T.receipts(dir=tmp_path)
    assert rec["state"] == "stalled" and "finished" not in rec
    assert gh.writes == []


def test_neither_the_receipt_nor_the_comment_carries_the_commands_text(tmp_path):
    checks = Checks()
    gh = _gh()
    command = "deploy --password hunter2 -pS3cretPass"
    _do(
        tmp_path,
        gh,
        checks,
        Runner(then=lambda: checks.passing.add(CHECK)),
        command=command,
    )
    (path,) = tmp_path.glob("*.json")
    assert "hunter2" not in path.read_text()
    if sys.platform != "win32":  # POSIX modes
        assert oct(path.stat().st_mode & 0o777) == "0o600"
    (comment,) = gh.issues["me/r#1"]["comments"]
    assert "hunter2" not in comment and "S3cretPass" not in comment
    assert "a command run with `ol do`" in comment


def test_ctrl_c_reads_as_interrupted_not_could_not_run(tmp_path):
    from openloops import runbook_run

    class CtrlC(Runner):
        def __call__(self, command, **kw):
            return None, runbook_run._INTERRUPTED

    out = _do(tmp_path, _gh(), Checks(), CtrlC())
    assert out["action"] == "open" and "interrupted" in out["reason"]
    assert T.receipts(dir=tmp_path)[0]["state"] == "interrupted"


def test_a_report_that_fails_after_the_run_says_the_command_ran(tmp_path):
    gh = _gh()
    runner = Runner(
        then=lambda: gh.issues["me/r#1"].update(state="CLOSED")
    )  # closed under it
    out = _do(tmp_path, gh, Checks(), runner)
    assert (
        out["ran"]
        and out["action"] == "ran-unreported"
        and "ol done me/r#1" in out["reason"]
    )
    assert T.EXIT["ran-unreported"] == 2
    (rec,) = T.receipts(dir=tmp_path)
    assert rec["state"] == "ok" and rec["reported"] == "refused"


def test_nothing_runs_without_a_terminal(tmp_path):
    runner = Runner()
    out = _do(tmp_path, _gh(), Checks(), runner, attended=False)
    assert (
        out["action"] == "refused"
        and "only at a terminal" in out["reason"]
        and runner.calls == []
    )


def test_a_task_this_cannot_touch_is_refused_before_any_question(tmp_path):
    asked = []
    out = _do(
        tmp_path, _gh(state="CLOSED"), Checks(), Runner(),
        check=lambda c: ("discuss", ["it deletes"]), ask=lambda p: asked.append(p) or "1",
    )  # fmt: skip
    assert out["action"] == "refused" and asked == []


def test_a_dry_run_with_a_passing_check_says_it_would_close_and_closes_nothing(
    tmp_path,
):
    gh = _gh()
    out = _do(tmp_path, gh, Checks({CHECK}), Runner(), dry_run=True)
    assert out["action"] == "open" and "dry run: would close" in out["reason"]
    assert gh.writes == [] and gh.issues["me/r#1"]["state"] == "OPEN"


def test_a_command_the_safety_check_refuses_does_not_run(tmp_path):
    runner = Runner()
    out = _do(tmp_path, _gh(), Checks(), runner, check=lambda c: ("refuse", ["no"]))
    assert (
        out["action"] == "refused" and "refuses" in out["reason"] and runner.calls == []
    )


def test_a_command_that_needs_the_persons_word_asks_for_the_task_number(tmp_path):
    ask_for = lambda answer: lambda prompt: answer  # noqa: E731
    discuss = lambda c: ("discuss", ["it deletes"])  # noqa: E731
    for answer, ran in (("1", True), ("#1", True), ("2", False), ("", False)):
        runner = Runner()
        out = _do(tmp_path, _gh(), Checks(), runner, check=discuss, ask=ask_for(answer))
        assert bool(runner.calls) is ran, answer
    runner = Runner()  # no terminal: refused, never run
    out = _do(tmp_path, _gh(), Checks(), runner, check=discuss)
    assert (
        out["action"] == "refused"
        and "no terminal" in out["reason"]
        and runner.calls == []
    )


def test_the_default_safety_check_is_the_deterministic_floor(tmp_path):
    runner = Runner()
    out = _do(tmp_path, _gh(), Checks(), runner, command="sudo rm -rf /")
    assert out["level"] in ("refuse", "discuss") and runner.calls == []


def test_a_task_with_no_check_gets_a_comment_but_is_never_closed(tmp_path):
    gh, runner = _gh(body="Click the button."), Runner()
    out = _do(tmp_path, gh, Checks(), runner)
    assert (
        out["ran"]
        and out["action"] == "open"
        and gh.issues["me/r#1"]["state"] == "OPEN"
    )
    assert len(gh.issues["me/r#1"]["comments"]) == 1


def test_a_failing_check_after_a_clean_exit_marks_attempted(tmp_path):
    gh = _gh()
    out = _do(tmp_path, gh, Checks(), Runner())
    assert (
        out["action"] == "open"
        and {"name": "attempted"} in gh.issues["me/r#1"]["labels"]
    )


def test_a_dry_run_runs_nothing_and_writes_nothing(tmp_path):
    gh, runner = _gh(), Runner()
    out = _do(tmp_path, gh, Checks(), runner, dry_run=True)
    assert out["action"] == "open" and "dry run" in out["reason"]
    assert (
        runner.calls == [] and gh.writes == [] and list(tmp_path.glob("*.json")) == []
    )


def test_a_missing_command_is_refused(tmp_path):
    assert _do(tmp_path, _gh(), Checks(), Runner(), command="  ")["action"] == "refused"


def _cli(monkeypatch, argv, row):
    from openloops import __main__ as cli

    seen = {}

    def fake(ref, command, **kw):
        seen.update(ref=ref, command=command, **kw)
        return row

    monkeypatch.setattr(tools, "task_do", fake)
    try:
        cli.main(argv)
    except SystemExit as exc:
        return exc.code or 0, seen
    return 0, seen


@pytest.mark.parametrize(
    "action, code", [("closed", 0), ("refused", 1), ("open", 2), ("error", 3)]
)
def test_ol_do_exits_by_what_happened(monkeypatch, capsys, action, code):
    row = {"ref": "me/r#1", "action": action, "reason": "r", "loops_closed": []}
    status, seen = _cli(monkeypatch, ["do", "me/r/1", "--", "npm", "view", "x y"], row)
    assert (
        status == code
        and seen["command"] == "npm view 'x y'"
        and seen["ref"] == "me/r/1"
    )
    assert capsys.readouterr().out.startswith(f"me/r#1: {action}: r")


def test_ol_do_takes_one_quoted_command_line_as_written(monkeypatch):
    row = {"ref": "me/r#1", "action": "closed", "reason": "r", "loops_closed": []}
    _, seen = _cli(monkeypatch, ["do", "me/r/1", "--", "cd /x && make -j2"], row)
    assert seen["command"] == "cd /x && make -j2"
