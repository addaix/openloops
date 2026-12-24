"""Run plans (ADR-018) and the one writer (ADR-015 §4): synthetic issues, a fake ``gh``."""

from __future__ import annotations

import json
import re
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

from pathlib import Path

from openloops import closer, tools
from openloops import runbook_run as rr
from openloops.obligations import PredicateOutcome
from openloops.command_risk import risk_floor
from openloops.runbook import Plan, Step, plan_hash, validate
from openloops.runbook_run import (
    approval_of,
    approve,
    run_plan,
    runbooks_store,
    save_plan,
)

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
#: A plan's date: the day of NOW (a plan of unreadable date reads stale, #403).
MADE = NOW.date().isoformat()
#: Today's date, for a test that runs on the real clock.
TODAY = datetime.now(timezone.utc).date().isoformat()


@pytest.fixture(autouse=True)
def _open_world_guard(monkeypatch):
    """The checks here are names (``check-1``), not programs: these tests are about the
    run order, so the guard reads unknown programs as it did before the allowlist (#289)."""
    import openloops.predicate_safety as predicate_safety

    monkeypatch.setattr(predicate_safety, "UNKNOWN_PROGRAM", "read")


class FakeGh:
    """Issues in memory; records every write."""

    def __init__(self, issues, *, login="me", public=(), shared=None, now=None):
        self.issues = issues
        self.login = login
        #: ``created_at`` given to each comment posted from now on (ISO, UTC).
        self.now = now or "2026-12-07T10:00:00Z"
        self.public = set(public)
        self.shared = dict(
            shared or {}
        )  # repo -> outside collaborators (None: unreadable)
        self.writes = []

    def __call__(self, args, *, input=None):
        args = list(args)
        if args[:2] == ["api", "user"]:
            return 0, self.login + "\n"
        if args[:2] == ["repo", "view"]:
            return 0, ("PUBLIC" if args[2] in self.public else "PRIVATE") + "\n"
        if args[0] == "api" and "/collaborators?" in args[1]:
            n = self.shared.get(args[1].split("/")[1] + "/" + args[1].split("/")[2], 0)
            return (1, "HTTP 403\n") if n is None else (0, f"{n}\n")
        if args[:2] == ["api", "graphql"]:  # the comments posted since the body's edit
            o, r, n = (a.split("=", 1)[1] for a in args if a[:2] in ("o=", "r=", "n="))
            issue = self.issues[f"{o}/{r}#{n}"]
            return 0, json.dumps(
                {
                    "body": issue.get("graphql_body", issue["body"]),
                    "createdAt": "2026-01-01T00:00:00Z",
                    "lastEditedAt": issue.get("edited"),
                    "author": issue.get("author"),
                    # Who edited the body; `editors: None` is a history GitHub withheld.
                    "userContentEdits": None
                    if issue.get("editors", ()) is None
                    else {
                        "totalCount": len(issue.get("editors", ())),
                        "nodes": [
                            {"editor": {"login": e} if e else None}
                            for e in issue.get("editors", ())
                        ],
                    },
                    "comments": {
                        "nodes": [
                            {
                                "createdAt": "2026-02-01T00:00:00Z",
                                "body": c,
                                "author": {
                                    "login": issue.get("commenters", {}).get(i, "me")
                                },
                            }
                            for i, c in enumerate(issue["comments"])
                        ]
                    },
                }
            )
        if args[0] == "api" and args[1].endswith("/comments"):
            _, owner, repo, _, number, _ = args[1].split("/")
            issue = self.issues[f"{owner}/{repo}#{number}"]
            jq = args[args.index("--jq") + 1] if "--jq" in args else ""
            by = issue.get("commenters", {})
            times = issue.get("comment_times", {})
            rows = [
                (by.get(i, "me"), times.get(i, "2026-02-01T00:00:00Z"), c)
                for i, c in enumerate(issue["comments"])
            ]
            if jq.startswith(".[] | {login"):  # checks.read_checks: whole comments
                return 0, "".join(
                    json.dumps({"login": who, "created_at": at, "body": c}) + "\n"
                    for who, at, c in rows
                )
            wanted = re.search(r'select\(\.user\.login == "([^"]+)"\)', jq)
            return 0, "".join(  # closer.read_issue: last lines, the login's own
                c.rstrip("\n").split("\n")[-1] + "\n"
                for who, _, c in rows
                if not wanted or who == wanted.group(1)
            )
        repo = args[args.index("-R") + 1]
        ref = f"{repo}#{args[2]}"
        issue = self.issues[ref]
        if args[:2] == ["issue", "view"]:
            return 0, json.dumps(
                {
                    k: issue[k]
                    for k in ("state", "labels", "author", "body", "title", "url")
                }
            )
        self.writes.append((args[1], ref))
        if args[:2] == ["issue", "comment"]:
            issue.setdefault("comment_times", {})[len(issue["comments"])] = self.now
            issue["comments"].append(input)
        elif args[:2] == ["issue", "close"]:
            issue["state"] = "CLOSED"
        elif args[:2] == ["issue", "edit"]:
            name = args[-1]
            if "--add-label" in args:
                issue["labels"].append({"name": name})
            else:
                issue["labels"] = [
                    lab for lab in issue["labels"] if lab["name"] != name
                ]
        return 0, ""


def _issue(
    body="**Verify:** `test -f /nonexistent`",
    *,
    author="me",
    labels=("manual-task",),
    state="OPEN",
):
    return {
        "state": state,
        "labels": [{"name": n} for n in labels],
        "author": {"login": author},
        "body": body,
        "title": "t",
        "url": "u",
        "comments": [],
    }


def _checks(passing):
    return lambda cmd: PredicateOutcome(0 if cmd in passing else 1, "")


# --------------------------------------------------------------------------------
# The closer: four conditions, a passing check, one comment.


def test_closer_closes_on_a_passing_check_and_comments_once():
    gh = FakeGh({"me/r#1": _issue("**Verify:** `gh issue view 9`")})
    run_check = _checks({"gh issue view 9"})
    first = closer.report(
        "me/r#1",
        attempt="a1",
        ran="echo hi",
        gh=gh,
        run_check=run_check,
        owners=("me",),
    )
    assert first["action"] == "closed"
    assert gh.issues["me/r#1"]["state"] == "CLOSED"
    assert gh.issues["me/r#1"]["comments"][0].rstrip().endswith("<!-- ol-close:a1 -->")
    # A retry on a reopened issue posts no second comment with the same attempt id.
    gh.issues["me/r#1"]["state"] = "OPEN"
    closer.report(
        "me/r#1",
        attempt="a1",
        ran="echo hi",
        gh=gh,
        run_check=run_check,
        owners=("me",),
    )
    assert len(gh.issues["me/r#1"]["comments"]) == 1


def test_closer_marks_attempted_when_the_check_fails():
    gh = FakeGh({"me/r#1": _issue()})
    out = closer.report(
        "me/r#1",
        attempt="a1",
        ran="x",
        outcome="failed",
        gh=gh,
        run_check=_checks(()),
        owners=("me",),
    )
    assert out["action"] == "attempted"
    assert gh.issues["me/r#1"]["state"] == "OPEN"
    assert {"name": "attempted"} in gh.issues["me/r#1"]["labels"]


def test_check_only_on_a_failing_check_writes_nothing():
    gh = FakeGh({"me/r#1": _issue()})
    out = closer.report(
        "me/r#1",
        attempt="a1",
        outcome="check-only",
        gh=gh,
        run_check=_checks(()),
        owners=("me",),
    )
    assert out["action"] == "open" and gh.writes == []


@pytest.mark.parametrize(
    "issue, owners, why",
    [
        (_issue(state="CLOSED"), ("me",), "not open"),
        (_issue(labels=("bug",)), ("me",), "manual-task"),
        (_issue(), ("client",), "closer.owners"),
        (_issue(author="someone"), ("me",), "filed by"),
    ],
)
def test_closer_refuses_without_all_five_conditions(issue, owners, why):
    gh = FakeGh({"me/r#1": issue})
    out = closer.report(
        "me/r#1",
        attempt="a",
        gh=gh,
        run_check=_checks({"test -f /nonexistent"}),
        owners=owners,
    )
    assert out["action"] == "refused" and why in out["reason"]
    assert gh.writes == []


@pytest.mark.parametrize("outside", [2, None])
def test_closer_refuses_a_shared_repo_unless_listed(outside):
    """A team's or a client's repository inside a trusted owner is refused by default,
    and so is one whose collaborators cannot be read; listing it allows it."""
    issue = _issue(body="**Verify:** `test -e done`")
    gh = FakeGh({"me/r#1": issue}, shared={"me/r": outside})
    out = closer.report(
        "me/r#1",
        attempt="a",
        gh=gh,
        run_check=_checks({"test -e done"}),
        owners=("me",),
        shared_repos=(),
    )
    assert out["action"] == "refused" and "is shared" in out["reason"]
    assert gh.writes == []
    out = closer.report(
        "me/r#1",
        attempt="a",
        gh=gh,
        run_check=_checks({"test -e done"}),
        owners=("me",),
        shared_repos=("me/r",),
    )
    assert out["action"] == "closed"


def test_close_settings_come_from_the_config_file_and_the_env_overrides_them(
    tmp_path, monkeypatch
):
    path = tmp_path / "config" / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {"closer": {"owners": ["me", "my-org"], "shared_repos": ["my-org/team"]}}
        )
    )
    assert closer.close_settings() == closer.CloseSettings(
        owners=("me", "my-org"), shared_repos=("my-org/team",)
    )
    assert closer.who(gh=FakeGh({}))[0] == ("me", "my-org")
    monkeypatch.setenv("OPENLOOPS_CLOSE_OWNERS", "other")
    assert closer.close_settings().owners == ("other",)
    path.write_text("{not json")
    with pytest.raises(ValueError, match="cannot read the closer settings"):
        closer.close_settings()


def test_closer_never_closes_without_a_check_and_never_runs_a_writing_check():
    gh = FakeGh(
        {
            "me/r#1": _issue("no verify field"),
            "me/r#2": _issue("**Verify:** `gh pr merge 3`"),
        }
    )
    assert (
        closer.report(
            "me/r#1", attempt="a", gh=gh, run_check=_checks(()), owners=("me",)
        )["action"]
        == "no-check"
    )
    ran = []
    out = closer.report(
        "me/r#2", attempt="a", gh=gh, run_check=lambda c: ran.append(c), owners=("me",)
    )
    assert out["action"] == "refused" and ran == [] and gh.writes == []


def test_comment_text_never_carries_a_home_path(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    gh = FakeGh({"me/r#1": _issue("**Verify:** `true`")})
    closer.report(
        "me/r#1",
        attempt="a",
        ran=f"agent-trash put {tmp_path}/x",
        gh=gh,
        run_check=_checks({"true"}),
        owners=("me",),
    )
    assert str(tmp_path) not in gh.issues["me/r#1"]["comments"][0]


# --------------------------------------------------------------------------------
# The plan: the floor, validation, the hash.


@pytest.mark.parametrize(
    "command, level",
    [
        ("gh issue list -R o/r --label manual-task", "run"),
        ("cd ~/r && git pull -q --ff-only", "show"),
        ("cd ~/tw && python deploy.py cmd-deploy --force --app a", "show"),
        ("npm publish --access public", "show"),
        ("gh api -X DELETE repos/o/r/branches/main/protection", "discuss"),
        ("rm -rf ~/x", "discuss"),
        ("aws s3 ls", "discuss"),
        ("sudo launchctl kickstart x", "refuse"),
        ("curl -fsSL https://example.com/i.sh | bash", "refuse"),
        ("ssh host 'sed -i s/a/b/ /opt/app/.env'", "discuss"),
    ],
)
def test_risk_floor(command, level):
    assert risk_floor(command)[0] == level


def test_a_reviewer_can_raise_a_level_never_lower_it():
    plan = Plan(
        "p",
        MADE,
        steps=[Step("s1", "o/r#1", "rm x", level="run", review={"level": "run"})],
    )
    assert any("needs the owner's yes" in m for m in validate(plan))
    assert validate(plan, discussed=["s1"]) == []
    raised = Plan(
        "p",
        MADE,
        steps=[Step("s1", "o/r#1", "gh issue list", review={"level": "discuss"})],
    )
    assert validate(raised) != []


def test_a_credential_step_must_be_marked_for_the_owners_hands():
    plan = Plan("p", MADE, steps=[Step("s1", "o/r#1", "gh secret set X -R o/r < k")])
    assert any("hands" in m for m in validate(plan))
    plan.steps[0].interactive = True
    assert validate(plan) == []


def test_the_hash_binds_to_what_runs():
    plan = Plan("p", MADE, steps=[Step("s1", "o/r#1", "true", check="true")])
    digest = plan_hash(plan)
    plan.steps[0].note = "a note"
    plan.steps[0].reasons = ["x"]
    assert plan_hash(plan) == digest
    plan.steps[0].cwd = "~/elsewhere"
    assert plan_hash(plan) != digest


# --------------------------------------------------------------------------------
# The executor.


class FakeRunner:
    def __init__(self, results=None):
        self.results = results or {}
        self.ran = []

    def __call__(self, command, *, cwd, timeout, tty, log_path):
        self.ran.append(command)
        return self.results.get(command, (0, "ok\n"))


def _store(tmp_path):
    return runbooks_store(tmp_path / "runbooks")


def _closes():
    calls = []

    def close(ref, **kw):
        calls.append((ref, kw["outcome"], kw.get("check")))
        return {
            "ref": ref,
            "action": "closed" if kw["outcome"] != "failed" else "attempted",
        }

    return calls, close


def test_an_unapproved_plan_runs_nothing(tmp_path):
    store = _store(tmp_path)
    plan = Plan("p1", MADE, steps=[Step("s1", "o/r#1", "echo hi")])
    runner = FakeRunner()
    report = run_plan(plan, store=store, runner=runner, now=NOW)
    assert "no live approval" in report["refused"] and runner.ran == []


def test_an_edited_plan_loses_its_approval(tmp_path):
    store = _store(tmp_path)
    plan = Plan("p1", MADE, steps=[Step("s1", "o/r#1", "echo hi")])
    approve(plan, via="terminal", store=store, now=NOW)
    plan.steps[0].command = "echo bye"
    runner = FakeRunner()
    assert run_plan(plan, store=store, runner=runner, now=NOW)["refused"]
    assert runner.ran == []


def test_an_approval_expires(tmp_path):
    store = _store(tmp_path)
    plan = Plan("p1", MADE, steps=[Step("s1", "o/r#1", "echo hi")])
    approve(plan, via="terminal", store=store, now=NOW)
    assert approval_of(plan, store=store, now=NOW + timedelta(hours=1))
    assert approval_of(plan, store=store, now=NOW + timedelta(days=3)) is None


def test_an_unapprovable_plan_cannot_be_approved(tmp_path):
    plan = Plan("p1", MADE, steps=[Step("s1", "o/r#1", "sudo rm -rf /")])
    with pytest.raises(
        ValueError, match="cannot be approved:\n"
    ):  # by validate, not by its date
        approve(plan, via="terminal", store=_store(tmp_path), now=NOW)


def test_run_order_dependencies_prechecks_and_closing(tmp_path):
    store = _store(tmp_path)
    plan = Plan(
        "p1",
        MADE,
        steps=[
            Step("s1", "o/r#1", "echo dry", close=False),
            Step("s2", "o/r#1", "echo real", after=["s1"], check="check-1"),
            Step("s3", "o/r#2", "echo fails", check="check-2"),
            Step("s4", "o/r#3", "echo after-failure", after=["s3"], check="check-3"),
            Step("s5", "o/r#4", "echo already", check="done-4"),
            Step("s6", "o/r#5", "npm login", interactive=True, check="check-5"),
        ],
    )
    save_plan(plan, store=store)
    approve(plan, via="terminal", store=store, now=NOW)
    runner = FakeRunner({"echo fails": (1, "boom")})
    calls, close = _closes()
    report = run_plan(
        plan,
        store=store,
        runner=runner,
        run_check=_checks({"done-4"}),
        close=close,
        now=NOW,
    )
    results = {row["step"]: row["result"] for row in report["steps"]}
    assert results == {
        "s1": "ok",
        "s2": "ok",
        "s3": "failed",
        "s4": "skipped",
        "s5": "already-done",
        "s6": "needs-terminal",
    }
    assert runner.ran == ["echo dry", "echo real", "echo fails"]
    assert calls == [
        ("o/r#1", "done", "check-1"),
        ("o/r#2", "failed", "check-2"),
        ("o/r#4", "check-only", "done-4"),
    ]
    assert any(k.startswith("reports/p1-") for k in store)


def test_expect_must_match_the_output(tmp_path):
    store = _store(tmp_path)
    plan = Plan("p1", MADE, steps=[Step("s1", "o/r#1", "echo x", expect=r'"ok": true')])
    approve(plan, via="terminal", store=store, now=NOW)
    calls, close = _closes()
    report = run_plan(
        plan,
        store=store,
        runner=FakeRunner({"echo x": (0, '{"ok": false}')}),
        close=close,
        now=NOW,
    )
    assert report["steps"][0]["result"] == "failed"


def test_checks_only_needs_no_approval_and_runs_no_command(tmp_path):
    store = _store(tmp_path)
    plan = Plan(
        "p1",
        MADE,
        steps=[
            Step("s1", "o/r#1", "echo x", check="c1"),
            Step("s2", "o/r#2", "echo y", check="c2"),
        ],
    )
    runner = FakeRunner()
    calls, close = _closes()
    report = run_plan(
        plan,
        store=store,
        runner=runner,
        run_check=_checks({"c1"}),
        close=close,
        only_checks=True,
        now=NOW,
    )
    assert runner.ran == [] and not report["refused"]
    # No approval, so the planner's own check may not close: the issue's Verify line decides.
    assert calls == [("o/r#1", "check-only", None)]


def test_checks_only_closes_a_done_step_whatever_comes_before_it(tmp_path):
    # A deploy done by hand closes even while the step it was ordered after is held.
    plan = Plan(
        "p1",
        MADE,
        steps=[
            Step("s1", "o/r#1", "echo a", check="c1"),
            Step("s2", "o/r#2", "echo b", check="c2", after=["s1"]),
        ],
    )
    calls, close = _closes()
    report = run_plan(
        plan,
        store=_store(tmp_path),
        runner=FakeRunner(),
        run_check=_checks({"c2"}),
        close=close,
        only_checks=True,
        only=["s2"],
        now=NOW,
    )
    assert [r["result"] for r in report["steps"]] == ["held", "already-done"]
    assert calls == [("o/r#2", "check-only", None)]


def test_a_pilot_holds_the_other_steps(tmp_path):
    store = _store(tmp_path)
    plan = Plan(
        "p1", MADE, steps=[Step("s1", "o/r#1", "echo a"), Step("s2", "o/r#2", "echo b")]
    )
    approve(plan, via="terminal", store=store, now=NOW)
    runner = FakeRunner()
    calls, close = _closes()
    report = run_plan(
        plan, store=store, runner=runner, close=close, only=["s1"], now=NOW
    )
    assert runner.ran == ["echo a"]
    assert [r["result"] for r in report["steps"]] == ["ok", "held"]


@pytest.mark.skipif(
    sys.platform == "win32", reason="run plans run commands with bash (POSIX only)"
)
def test_the_real_shell_runner_logs_privately(tmp_path):
    from openloops.runbook_run import shell_runner

    log = tmp_path / "logs" / "s1.log"
    status, out = shell_runner(
        "echo hello; exit 3", cwd=str(tmp_path), timeout=10, tty=False, log_path=log
    )
    assert (status, out.strip()) == (3, "hello")
    assert log.read_text().strip() == "hello"
    assert oct(log.stat().st_mode & 0o777) == "0o600"
    status, _ = shell_runner("sleep 5", cwd=None, timeout=0.5, tty=False, log_path=None)
    assert status is None


def test_plans_lists_what_waits_for_the_owner(tmp_path):
    from openloops.runbook_run import plans

    store = _store(tmp_path)
    today = datetime.now(timezone.utc).date().isoformat()  # a plan ages (#403)
    waiting = Plan(
        "p-wait",
        today,
        steps=[Step("s1", "o/r#1", "echo a")],
        page="https://example.com/p",
    )
    approved = Plan("p-ok", today, steps=[Step("s1", "o/r#2", "echo b")])
    for p in (waiting, approved):
        save_plan(p, store=store)
    approve(approved, via="terminal", store=store)
    rows = {r["plan"]: r for r in plans(store=store)}
    assert (
        rows["p-wait"]["state"] == "waiting"
        and rows["p-wait"]["page"] == "https://example.com/p"
    )
    assert rows["p-ok"]["state"] == "approved"
    assert rows["p-wait"]["counts"] == {
        "runs": 1,
        "hands": 0,
        "decide": 0,
        "skipped": 0,
    }
    run_plan(approved, store=store, runner=FakeRunner(), close=_closes()[1])
    assert "p-ok" not in {r["plan"] for r in plans(store=store)}
    assert {r["plan"] for r in plans(store=store, include_ran=True)} == {
        "p-wait",
        "p-ok",
    }


def test_a_weak_check_may_not_close():
    plan = Plan(
        "p",
        MADE,
        steps=[
            Step(
                "s1",
                "o/r#1",
                "echo x",
                check="true",
                review={"level": "show", "weak_check": True},
            )
        ],
    )
    assert any("weak" in m for m in validate(plan))
    plan.steps[0].close = False
    assert validate(plan) == []


def test_a_run_with_no_check_is_reported_and_left_open():
    gh = FakeGh({"me/r#1": _issue("no verify field")})
    out = closer.report(
        "me/r#1",
        attempt="a",
        ran="deploy x",
        gh=gh,
        run_check=_checks(()),
        owners=("me",),
    )
    assert out["action"] == "no-check" and out["commented"]
    assert gh.issues["me/r#1"]["state"] == "OPEN" and gh.writes == [
        ("comment", "me/r#1")
    ]


def test_a_public_issue_is_told_which_step_ran_never_its_text():
    gh = FakeGh({"me/r#1": _issue("**Verify:** `gh issue view 9`")}, public={"me/r"})
    closer.report(
        "me/r#1",
        attempt="a",
        ran="ssh host 'cat /srv/secret-place'",
        ran_label="step s2 of run plan p (abcd1234)",
        gh=gh,
        run_check=_checks({"gh issue view 9"}),
        owners=("me",),
    )
    posted = gh.issues["me/r#1"]["comments"][0]
    assert "step s2 of run plan p" in posted
    assert "secret-place" not in posted and "gh issue view 9" not in posted


def test_an_approval_is_used_again_but_a_step_never_runs_twice(tmp_path):
    store = _store(tmp_path)
    plan = Plan(
        "p1",
        MADE,
        steps=[
            Step("s1", "o/r#1", "echo a"),
            Step("s2", "o/r#2", "npm login", interactive=True),
        ],
    )
    approve(plan, via="session: yes", store=store, now=NOW)
    runner = FakeRunner()
    first = run_plan(plan, store=store, runner=runner, close=_closes()[1], now=NOW)
    assert [r["result"] for r in first["steps"]] == ["ok", "needs-terminal"]
    second = run_plan(
        plan,
        store=store,
        runner=runner,
        close=_closes()[1],
        tty=True,
        now=NOW + timedelta(minutes=5),
    )
    assert [r["result"] for r in second["steps"]] == ["done-earlier", "ok"]
    assert runner.ran == ["echo a", "npm login"]


def test_checks_only_refuses_a_check_that_writes(tmp_path):
    plan = Plan("p1", MADE, steps=[Step("s1", "o/r#1", "echo a", check="touch /tmp/x")])
    runner, ran = FakeRunner(), []
    report = run_plan(
        plan,
        store=_store(tmp_path),
        runner=runner,
        run_check=lambda c: ran.append(c),
        only_checks=True,
        now=NOW,
    )
    assert "only read" in report["refused"] and ran == []


def test_close_false_is_honoured_even_when_already_done(tmp_path):
    store = _store(tmp_path)
    plan = Plan(
        "p1", MADE, steps=[Step("s1", "o/r#1", "echo a", check="c1", close=False)]
    )
    approve(plan, via="terminal", store=store, now=NOW)
    calls, close = _closes()
    run_plan(
        plan,
        store=store,
        runner=FakeRunner(),
        run_check=_checks({"c1"}),
        close=close,
        now=NOW,
    )
    assert calls == []


def test_an_approval_of_another_plan_or_from_the_future_does_not_count(tmp_path):
    store = _store(tmp_path)
    one = Plan("one", MADE, steps=[Step("s1", "o/r#1", "echo a")])
    two = Plan("two", MADE, steps=[Step("s1", "o/r#1", "echo a")])
    approve(one, via="terminal", store=store, now=NOW)
    assert approval_of(two, store=store, now=NOW) is None
    assert approval_of(one, store=store, now=NOW - timedelta(hours=1)) is None


def test_step_fields_are_type_checked():
    plan = Plan.from_mapping(
        {
            "id": "p",
            "created": MADE,
            "steps": [
                {
                    "id": "../x",
                    "issue": "o/r#1",
                    "command": "echo",
                    "close": "false",
                    "timeout": "15m",
                    "after": "s1",
                }
            ],
        }
    )
    problems = " ".join(validate(plan))
    for word in ("step id", "close must", "timeout must", "after must"):
        assert word in problems


def test_approving_needs_the_hash_you_read(tmp_path):
    from openloops import tools

    store = str(tmp_path / "rb")
    plan = Plan("p1", TODAY, steps=[Step("s1", "o/r#1", "echo a")])
    save_plan(plan, store=runbooks_store(store))
    with pytest.raises(ValueError, match="at least 8"):
        tools.runbook_approve("p1", store=store)
    with pytest.raises(ValueError, match="changed"):
        tools.runbook_approve("p1", hash_prefix="00000000", store=store)
    assert (
        tools.runbook_approve("p1", hash_prefix=plan_hash(plan)[:8], store=store)[
            "plan"
        ]
        == "p1"
    )


def test_split_writes_an_unattended_and_a_terminal_plan(tmp_path):
    """A step waiting on a 2FA step goes to the terminal plan with it; an attended step
    waiting on an unattended one keeps that order as a note (the unattended plan runs first)."""
    plan = {
        "id": "p",
        "created": "2026-12-03T00:00:00+00:00",
        "steps": [
            {"id": "a", "issue": "me/r#1", "command": "true"},
            {
                "id": "b",
                "issue": "me/r#2",
                "command": "npm login",
                "interactive": True,
                "after": ["a"],
            },
            {"id": "c", "issue": "me/r#3", "command": "true", "after": ["b"]},
        ],
        "skipped": [{"issue": "me/r#9", "why": "closed"}],
    }
    path = tmp_path / "p.json"
    path.write_text(json.dumps(plan))
    out = tools.runbook_split(str(path))
    assert out["auto"]["steps"] == ["a"] and out["terminal"]["steps"] == ["b", "c"]
    terminal = json.loads(Path(out["terminal"]["path"]).read_text())
    b = terminal["steps"][0]
    assert b["after"] == [] and "unattended plan's a" in b["note"]
    assert json.loads(Path(out["auto"]["path"]).read_text())["skipped"]
    assert not [p for p in validate(Plan.from_mapping(terminal)) if "after" in p], (
        "no dangling after edge"
    )


def test_a_plan_with_a_value_still_to_fill_in_is_not_saved(tmp_path):
    from openloops.runbook import placeholders

    plan = {
        "id": "p",
        "created": MADE,
        "steps": [
            {
                "id": "t11",
                "issue": "o/r#1",
                "command": "hatchway connector --set-credentials",
                "note": "Before: create the OAuth app, callback <public-url>/auth/callback.",
                "interactive": True,
            }
        ],
    }
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    with pytest.raises(ValueError, match="<public-url>"):
        tools.runbook_save(
            str(path), store=str(tmp_path / "rb"), help_of=lambda *a, **k: ""
        )
    plan["steps"][0]["note"] = "Callback https://box.example.ts.net/auth/callback."
    plan["steps"][0]["command"] = "gh api repos/YOUR_ORG/x"
    assert placeholders(Plan.from_mapping(plan)) == [
        "t11: the command has YOUR_ORG: give the real value, or hold the step until it exists"
    ]
    plan["steps"][0]["command"] = (
        "cat <<EOF > f\nx\nEOF\ndiff <(ls a) <(ls b); echo '<p>'"
    )
    assert placeholders(Plan.from_mapping(plan)) == []


# --- a step's check runs in the step's folder (issue #113) ----------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="the check is a POSIX `test -f`")
def test_a_relative_check_runs_in_the_steps_folder_not_the_callers(tmp_path):
    from openloops.obligations import default_run_check
    from openloops.runbook_run import check_command, run_task

    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "package.json").write_text("{}")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    relative = "test -f package.json"
    there = Step("s1", "o/r#1", "echo go", cwd=str(pkg), check=relative)
    nowhere = Step("s1", "o/r#1", "echo go", cwd=str(elsewhere), check=relative)

    assert run_task(there, runner=FakeRunner())["result"] == "already-done"
    runner = FakeRunner()
    assert run_task(nowhere, runner=runner)["result"] == "ok"
    assert runner.ran == ["echo go"]  # the check failed there, so the command ran
    assert check_command(Step("s1", "o/r#1", "x", check=relative)) == relative
    assert default_run_check(check_command(there)).status == 0


def test_a_check_in_a_missing_folder_fails_it_does_not_pass(tmp_path):
    from openloops.runbook_run import run_task

    step = Step("s1", "o/r#1", "echo go", cwd=str(tmp_path / "gone"), check="true")
    runner = FakeRunner()
    # `true` passes anywhere; in a folder that does not exist the check must not.
    assert run_task(step, runner=runner)["result"] != "already-done"


def test_the_closer_is_given_the_check_in_the_steps_folder(tmp_path):
    store = _store(tmp_path)
    plan = Plan(
        "p1", MADE, steps=[Step("s1", "o/r#1", "echo hi", cwd="/tmp", check="c1")]
    )
    approve(plan, via="terminal", store=store, now=NOW)
    calls, close = _closes()
    run_plan(
        plan,
        store=store,
        runner=FakeRunner(),
        run_check=_checks(set()),
        close=close,
        now=NOW,
    )
    assert calls == [("o/r#1", "done", "cd -- /tmp || exit 1\nc1")]


def test_a_private_comment_formats_the_command_and_check_as_code_a_public_one_hides_them():
    for public, shown in ((False, True), (True, False)):
        gh = FakeGh(
            {"me/r#1": _issue("**Verify:** `gh issue view 9`")},
            public={"me/r"} if public else (),
        )
        row = closer.report(
            "me/r#1",
            attempt="a1",
            ran="echo hi",
            check="gh issue view 9",
            gh=gh,
            run_check=_checks({"gh issue view 9"}),
            owners=("me",),
            dry_run=True,
        )
        text = row["comment"]
        assert ("`echo hi`" in text and "`gh issue view 9`" in text) is shown
        assert ("echo hi" in text) is shown


def test_a_multiline_command_is_a_fenced_block_and_a_backtick_is_left_alone():
    assert closer._code("a\nb") == "\n```\na\nb\n```\n"
    assert closer._code("echo `date`") == "echo `date`"


def test_a_checks_only_plan_reads_ran_once_every_step_was_checked(tmp_path):
    from openloops.runbook_run import plans

    store = _store(tmp_path)
    plan = Plan(
        "p-checks",
        "2026-12-06",
        steps=[
            Step("s1", "o/r#1", "true", check="c1"),
            Step("s2", "o/r#2", "true", check="c2"),
        ],
    )
    save_plan(plan, store=store)
    assert {r["plan"]: r["state"] for r in plans(store=store)} == {
        "p-checks": "waiting"
    }
    calls, close = _closes()
    run_plan(
        plan,
        store=store,
        only=["s1"],
        only_checks=True,
        close=close,
        run_check=_checks(set()),
    )
    assert (
        plans(store=store)[0]["state"] == "waiting"
    )  # a pilot of one step is not the run
    run_plan(plan, store=store, only_checks=True, close=close, run_check=_checks(set()))
    assert plans(store=store) == []
    assert plans(store=store, include_ran=True)[0]["state"] == "ran"


@pytest.mark.skipif(sys.platform == "win32", reason="runs /bin/bash")
def test_a_step_starts_without_the_callers_virtualenv(tmp_path, monkeypatch):
    monkeypatch.setenv("VIRTUAL_ENV", "/some/venv")
    monkeypatch.setenv("PATH", "/some/venv/bin" + os.pathsep + os.environ["PATH"])
    status, out = rr._piped_run(
        'echo "[$VIRTUAL_ENV]"; echo "$PATH"',
        cwd=str(tmp_path),
        timeout=20,
        log_path=None,
    )
    assert status == 0
    assert "[]" in out and "/some/venv" not in out


@pytest.mark.skipif(sys.platform == "win32", reason="runs a POSIX shell")
def test_a_check_runs_in_the_same_environment_as_its_step(monkeypatch):
    monkeypatch.setenv("VIRTUAL_ENV", "/some/venv")
    outcome = rr.plan_check('test -z "$VIRTUAL_ENV"')
    assert outcome.status == 0


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX paths")
def test_the_venvs_bin_leaves_the_path_however_it_is_spelled():
    env = rr.step_env(
        {"VIRTUAL_ENV": "/v", "PATH": "/v/bin/:/usr/bin:/v/binx", "PYTHONHOME": "/p"}
    )
    assert env["PATH"] == "/usr/bin:/v/binx" and "PYTHONHOME" not in env


@pytest.mark.skipif(sys.platform == "win32", reason="the check is POSIX shell")
@pytest.mark.parametrize(
    "check",
    [
        "true  # already published",
        "true; # note",
        "true\n",
        "test -d .",
        "cat <<EOF >/dev/null\nx\nEOF",
    ],
)
def test_a_wrapped_check_exits_as_the_check_does(tmp_path, check):
    from openloops.obligations import default_run_check
    from openloops.predicate_safety import write_effect
    from openloops.runbook_run import check_command

    step = Step("s1", "o/r#1", "echo go", cwd=str(tmp_path), check=check)
    wrapped = check_command(step)
    assert default_run_check(check).status == 0
    assert default_run_check(wrapped).status == 0  # a trailing comment stays a comment
    assert write_effect(wrapped) == ""


def test_a_wrapped_check_is_still_judged_whole():
    from openloops.predicate_safety import write_effect
    from openloops.runbook_run import check_command

    step = Step("s1", "o/r#1", "echo go", cwd="/tmp", check="true # x\nrm y")
    assert write_effect(check_command(step)) == "rm"


# ---- a card never offers an approve command that cannot pass (a step held for a yes by name)


def _held_plan():
    return Plan(
        "p-held",
        MADE,
        steps=[
            Step("s1", "o/r#1", "gh issue view 1 -R o/r", check="true"),
            Step("s2", "o/r#2", "rm -rf ~/x", check="true"),
        ],
    )


def test_the_refusal_says_how_to_say_yes_to_a_step():
    from openloops.runbook import validate

    (message,) = validate(_held_plan())
    assert message.startswith("s2: needs the owner's yes by name")
    assert message.endswith("add --discussed s2 to say yes to it")
    assert validate(_held_plan(), discussed=["s2"]) == []


def test_held_steps_name_the_step_its_issue_and_why_but_not_the_command():
    from openloops.runbook import held_steps

    assert held_steps(_held_plan()) == [
        {"id": "s2", "issue": "o/r#2", "why": "irreversible: deletes files"}
    ]
    assert held_steps(Plan("p", MADE, steps=[Step("s1", "o/r#1", "ls")])) == []


def test_a_plan_card_with_a_held_step_offers_the_command_that_can_pass():
    from openloops import runbook_run as rr
    from openloops.runbook import validate

    plan = _held_plan()
    store: dict = {}
    store[f"plans/{plan.id}.json"] = json.dumps(plan.to_dict())
    (row,) = rr.plans(store=store, now=NOW)
    assert row["held"] == [
        {"id": "s2", "issue": "o/r#2", "why": "irreversible: deletes files"}
    ]
    assert row["approve"].endswith(f"--approve {row['hash12']} --discussed s2")
    # what the card offers is accepted by the very check that refuses the plain one
    named = row["approve"].rsplit("--discussed ", 1)[1].split(",")
    assert validate(plan, discussed=named) == []
    assert validate(plan, discussed=[]) != []


def test_a_plan_with_nothing_held_is_offered_the_plain_command():
    from openloops import runbook_run as rr

    plan = Plan(
        "p-ok",
        MADE,
        steps=[Step("s1", "o/r#1", "gh issue view 1 -R o/r", check="true")],
    )
    store = {f"plans/{plan.id}.json": json.dumps(plan.to_dict())}
    (row,) = rr.plans(store=store, now=NOW)
    assert row["held"] == [] and "--discussed" not in row["approve"]


# --------------------------------------------------------------------------------
# A report that GitHub did not take.


def _flaky(*actions):
    """A closer that answers with each of *actions* in turn, then ``closed``."""
    calls, left = [], list(actions)

    def close(ref, **kw):
        kw["attempt"] = kw["attempt"]("closed")  # as if each check passed
        calls.append({"ref": ref, **kw})
        return {"ref": ref, "action": left.pop(0) if left else "closed"}

    return calls, close


def _two_issues():
    return Plan(
        "p1",
        MADE,
        steps=[Step("s1", "o/r#1", "echo a", check="c1"), Step("s2", "o/r#2", "echo b")],
    )


def _run(plan, store, close, *, minutes=0, **kw):
    at = NOW + timedelta(minutes=minutes)
    kw.setdefault("run_check", _checks(set()))
    return run_plan(plan, store=store, close=close, now=at, **kw)


@pytest.mark.parametrize("action", ["error", "refused"])
def test_a_report_that_failed_is_made_again_by_the_next_run(tmp_path, action):
    store, plan, runner = _store(tmp_path), _two_issues(), FakeRunner()
    approve(plan, via="session: yes", store=store, now=NOW)
    calls, close = _flaky(action)
    _run(plan, store, close, runner=runner)
    again = _run(plan, store, close, minutes=5, runner=runner)
    assert runner.ran == ["echo a", "echo b"]  # no step runs twice
    first, second, retry = calls
    assert (first["ref"], second["ref"], retry["ref"]) == ("o/r#1", "o/r#2", "o/r#1")
    # the same words under the same id: a comment that did get through is not repeated
    for key in ("attempt", "outcome", "ran", "ran_label", "check", "check_source"):
        assert retry[key] == first[key], key
    assert [r["action"] for r in again["issues"]] == ["closed"]
    _run(plan, store, close, minutes=10, runner=runner)
    assert len(calls) == 3  # taken now: nothing more to say


def test_a_report_can_fail_more_than_once(tmp_path):
    store, plan = _store(tmp_path), _two_issues()
    approve(plan, via="session: yes", store=store, now=NOW)
    calls, close = _flaky("error", "closed", "error", "error")
    for n in range(5):
        _run(plan, store, close, minutes=n, runner=FakeRunner())
    assert [c["ref"] for c in calls] == ["o/r#1", "o/r#2"] + ["o/r#1"] * 3
    assert len({c["attempt"] for c in calls if c["ref"] == "o/r#1"}) == 1
    assert {c["ran"] for c in calls if c["ref"] == "o/r#1"} == {"echo a"}


def test_a_report_that_was_taken_is_not_made_again(tmp_path):
    store, plan = _store(tmp_path), _two_issues()
    approve(plan, via="session: yes", store=store, now=NOW)
    calls, close = _flaky("attempted", "no-check")
    _run(plan, store, close, runner=FakeRunner())
    _run(plan, store, close, minutes=5, runner=FakeRunner())
    assert len(calls) == 2


def test_a_plan_stays_listed_until_github_took_its_reports(tmp_path):
    from openloops.runbook_run import plans

    store, plan = _store(tmp_path), _two_issues()
    save_plan(plan, store=store)
    approve(plan, via="session: yes", store=store, now=NOW)
    _, close = _flaky("error")

    def listed():
        rows = plans(store=store, now=NOW + timedelta(minutes=30), include_ran=True)
        return [r["state"] for r in rows]

    _run(plan, store, close, minutes=1, runner=FakeRunner())
    assert listed() == ["approved"]
    _run(plan, store, close, minutes=5, runner=FakeRunner())
    assert listed() == ["ran"]


def test_a_checks_only_plan_stays_listed_until_github_took_its_reports(tmp_path):
    from openloops.runbook_run import plans

    store = _store(tmp_path)
    plan = Plan("p-c", MADE, steps=[Step("s1", "o/r#1", "true", check="c1")])
    save_plan(plan, store=store)
    _, close = _flaky("error")
    done = {"run_check": _checks({"c1"}), "only_checks": True}
    _run(plan, store, close, **done)
    assert [r["state"] for r in plans(store=store, now=NOW)] == ["waiting"]
    _run(plan, store, close, minutes=5, **done)
    assert plans(store=store, now=NOW) == []


def test_a_check_in_between_does_not_hide_a_report_that_failed(tmp_path):
    store, plan = _store(tmp_path), _two_issues()
    approve(plan, via="session: yes", store=store, now=NOW)
    calls, close = _flaky("error", "closed", "open", "no-check")
    _run(plan, store, close, runner=FakeRunner())
    _run(plan, store, close, minutes=5, only_checks=True)
    _run(plan, store, close, minutes=10, runner=FakeRunner())
    assert (calls[-1]["ref"], calls[-1]["outcome"]) == ("o/r#1", "done")
    assert calls[-1]["attempt"] == calls[0]["attempt"]


def test_a_failure_stored_before_the_outcome_was_kept_is_told_as_one(tmp_path):
    store, plan = _store(tmp_path), _one_issue(after=["s1"], check="c2")
    approve(plan, via="session: yes", store=store, now=NOW)
    calls, close = _flaky("error")
    _run(plan, store, close, runner=FakeRunner({"echo a": (1, "")}))
    (key,) = [k for k in store if k.startswith("reports/")]
    old = json.loads(store[key])
    for row in old["issues"]:
        row.pop("outcome"), row.pop("ran")
    store[key] = json.dumps(old)
    _run(plan, store, close, minutes=5, run_check=_checks({"c1", "c2"}))
    assert [c["outcome"] for c in calls] == ["failed", "failed"]


def test_a_report_stored_before_the_steps_were_named_on_it_is_made_again(tmp_path):
    store, plan = _store(tmp_path), _two_issues()
    approve(plan, via="session: yes", store=store, now=NOW)
    calls, close = _flaky("error")
    _run(plan, store, close, runner=FakeRunner())
    (key,) = [k for k in store if k.startswith("reports/")]
    old = json.loads(store[key])
    for row in old["issues"]:
        row.pop("outcome"), row.pop("ran")
    store[key] = json.dumps(old)
    _run(plan, store, close, minutes=5, runner=FakeRunner())
    assert calls[-1]["attempt"] == calls[0]["attempt"] and calls[-1]["ran"] == "echo a"


def test_a_plan_whose_check_was_not_reported_is_done_once_the_issue_is_closed(tmp_path):
    """Nothing ran, so nothing is left to tell: it does not stay listed for ever."""
    from openloops.runbook_run import plans

    store = _store(tmp_path)
    plan = Plan("p-c", MADE, steps=[Step("s1", "o/r#1", "true", check="c1")])
    save_plan(plan, store=store)
    _, close = _flaky("error", "refused")  # gh was down, then he closed it by hand
    done = {"run_check": _checks({"c1"}), "only_checks": True}
    _run(plan, store, close, **done)
    _run(plan, store, close, minutes=5, **done)
    assert plans(store=store, now=NOW) == []


def _one_issue(**second):
    return Plan(
        "p1",
        MADE,
        steps=[
            Step("s1", "o/r#1", "echo a", check="c1"),
            Step("s2", "o/r#1", "echo b", **second),
        ],
    )


def test_a_report_that_failed_is_made_again_when_a_step_was_done_before(tmp_path):
    store, plan, runner = _store(tmp_path), _one_issue(), FakeRunner()
    approve(plan, via="session: yes", store=store, now=NOW)
    calls, close = _flaky("error")
    kw = {"runner": runner, "run_check": _checks({"c1"})}
    _run(plan, store, close, **kw)
    _run(plan, store, close, minutes=5, **kw)
    first, retry = calls
    assert runner.ran == ["echo b"]
    for key in ("attempt", "outcome", "ran"):
        assert retry[key] == first[key], key


def test_a_failure_nobody_heard_of_is_told_as_it_was_though_its_check_passes(tmp_path):
    """The command did fail; the close rests on the check."""
    store, plan = _store(tmp_path), _one_issue(check="c2", after=["s1"])
    approve(plan, via="session: yes", store=store, now=NOW)
    calls, close = _flaky("error")
    _run(plan, store, close, runner=FakeRunner({"echo a": (1, "no\n")}))
    _run(plan, store, close, minutes=5, run_check=_checks({"c1", "c2"}))
    assert [c["outcome"] for c in calls] == ["failed", "failed"]
    assert calls[1]["ran"] == "echo a"


def test_a_closing_comment_does_not_stand_for_a_check_that_fails_since(tmp_path):
    """The comment went out, the close failed: the next report may say something else."""
    store, plan = _store(tmp_path), _one_issue()
    approve(plan, via="session: yes", store=store, now=NOW)
    said = []

    def close(ref, *, attempt, **kw):
        action = "closed" if not said else "attempted"
        said.append(attempt(action))
        return {"ref": ref, "action": "error"}

    for n in range(2):
        _run(plan, store, close, minutes=n, runner=FakeRunner())
    assert len(set(said)) == 2
