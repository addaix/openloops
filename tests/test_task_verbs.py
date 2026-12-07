"""`ol done` / `ol snooze` on a manual task (ADR-015 §1-2): the check decides, one loop per task."""

from datetime import datetime, timedelta, timezone

import pytest

from openloops import closer, tools
from openloops import remind as R

from test_remind import FakeDelivery
from test_remind_until_done import SETTINGS, Issues
from test_runbook import FakeGh, _issue

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
CHECK = "gh issue view 9"


class Checks:
    """A check runner that passes the commands in ``passing`` and counts its calls."""

    def __init__(self, passing=()):
        self.passing = set(passing)
        self.calls = []

    def __call__(self, command):
        self.calls.append(command)
        return closer.PredicateOutcome(0 if command in self.passing else 1, "")


def _done(gh, checks, *, now=NOW, **kw):
    return closer.task_done(
        "me/r#1",
        gh=gh,
        run_check=checks,
        owners=("me",),
        shared_repos=(),
        now=now,
        **kw,
    )


def _gh(body=f"**Verify:** `{CHECK}`", **kw):
    return FakeGh({"me/r#1": _issue(body, **kw)})


# --------------------------------------------------------------------------------
# closer.task_done


def test_a_passing_check_closes_with_one_comment_and_runs_the_check_once():
    gh, checks = _gh(), Checks({CHECK})
    out = _done(gh, checks)
    assert out["kind"] == "task" and out["action"] == "closed"
    assert gh.issues["me/r#1"]["state"] == "CLOSED"
    assert checks.calls == [CHECK]
    (comment,) = gh.issues["me/r#1"]["comments"]
    assert "Closing: the check passes." in comment
    assert "Ran (owner-approved)" not in comment  # a report, not a run
    assert comment.rstrip().endswith("<!-- ol-close:done-20261206-closed -->")


def test_the_same_report_the_same_day_posts_nothing_new():
    gh, checks = _gh(), Checks({CHECK})
    _done(gh, checks)
    gh.issues["me/r#1"]["state"] = "OPEN"  # reopened by hand
    _done(gh, checks, now=NOW + timedelta(hours=3))
    assert len(gh.issues["me/r#1"]["comments"]) == 1


def test_a_failing_check_marks_attempted_and_a_later_pass_still_says_so():
    gh, checks = _gh(), Checks()
    out = _done(gh, checks)
    assert out["action"] == "attempted"
    assert gh.issues["me/r#1"]["state"] == "OPEN"
    assert {"name": "attempted"} in gh.issues["me/r#1"]["labels"]
    _done(gh, checks)  # repeated: no second comment
    assert len(gh.issues["me/r#1"]["comments"]) == 1

    checks.passing.add(CHECK)
    out = _done(gh, checks)
    assert out["action"] == "closed"
    assert len(gh.issues["me/r#1"]["comments"]) == 2
    assert {"name": "attempted"} not in gh.issues["me/r#1"]["labels"]


def test_a_task_with_no_check_is_left_open_and_nothing_is_written():
    gh, checks = _gh(body="Click the button in the console."), Checks()
    out = _done(gh, checks)
    assert out["action"] == "no-check" and "close it yourself" in out["reason"]
    assert gh.writes == [] and checks.calls == []


@pytest.mark.parametrize(
    "issue_kw",
    [{"labels": ()}, {"author": "someone-else"}, {"state": "CLOSED"}],
    ids=["not-a-manual-task", "not-mine", "closed"],
)
def test_a_refused_task_gets_nothing_written(issue_kw):
    gh, checks = _gh(**issue_kw), Checks({CHECK})
    out = _done(gh, checks)
    assert out["action"] == "refused" and gh.writes == []


def test_a_dry_run_decides_and_writes_nothing():
    gh, checks = _gh(), Checks({CHECK})
    out = _done(gh, checks, dry_run=True)
    assert out["action"] == "closed" and gh.writes == []
    assert gh.issues["me/r#1"]["state"] == "OPEN"


# --------------------------------------------------------------------------------
# remind.snooze_task


def _kit():
    return dict(store={}, deliver=FakeDelivery(), settings=SETTINGS)


def test_a_snoozed_task_is_one_loop_sourced_from_the_issue():
    kit, issues = _kit(), Issues()
    at = NOW + timedelta(days=1)
    made = R.snooze_task("me/r/1", until=at, is_closed=issues, now=NOW, **kit)
    assert made["task"] == "me/r#1"
    loop = kit["store"][made["id"]]
    assert loop.source == {"ref": "me/r#1", "kind": "issue"}
    assert loop.done_when == {"issue": "me/r#1"} and loop.repeat
    assert loop.remind_at == "2026-12-07T12:00:00Z"

    again = R.snooze_task(
        "https://github.com/me/r/issues/1",
        for_="3d",
        is_closed=issues,
        now=NOW,
        **kit,
    )
    assert again["id"] == made["id"] and len(kit["store"]) == 1
    assert kit["store"][made["id"]].remind_at == "2026-12-09T12:00:00Z"


def test_a_closed_task_cannot_be_snoozed():
    with pytest.raises(ValueError, match="already closed"):
        R.snooze_task(
            "me/r#1", for_="1d", is_closed=Issues(closed=True), now=NOW, **_kit()
        )


# --------------------------------------------------------------------------------
# Markers: only the person's own comments count


class StrangerGh(FakeGh):
    """FakeGh whose comments have authors, and whose comment read honours the jq select."""

    def __call__(self, args, *, input=None):
        args = list(args)
        if args[0] == "api" and args[1].endswith("/comments"):
            _, owner, repo, _, number, _ = args[1].split("/")
            jq = args[args.index("--jq") + 1]
            return 0, "".join(
                body.rstrip("\n").split("\n")[-1] + "\n"
                for author, body in self.authored.get(f"{owner}/{repo}#{number}", [])
                if f'select(.user.login == "{author}")' in jq or "select(" not in jq
            )
        if args[:2] == ["issue", "comment"]:
            ref = f"{args[args.index('-R') + 1]}#{args[2]}"
            self.authored.setdefault(ref, []).append((self.login, input))
        return super().__call__(args, input=input)


def test_a_strangers_marker_does_not_silence_the_report():
    gh = StrangerGh({"me/r#1": _issue(f"**Verify:** `{CHECK}`")})
    gh.authored = {"me/r#1": [("stranger", "<!-- ol-close:done-20261206-closed -->")]}
    out = _done(gh, Checks({CHECK}))
    assert out["action"] == "closed" and out["commented"]
    assert ("comment", "me/r#1") in gh.writes


def test_a_public_repo_names_the_issues_own_check_not_an_approved_one():
    gh = FakeGh({"me/r#1": _issue(f"**Verify:** `{CHECK}`")}, public={"me/r"})
    _done(gh, Checks({CHECK}))
    (comment,) = gh.issues["me/r#1"]["comments"]
    assert "(the issue's Verify check)" in comment and CHECK not in comment


# --------------------------------------------------------------------------------
# tools and the CLI: loop ids as before, tasks only through `ol`


def test_task_verbs_are_not_on_the_dispatch_list():
    names = {f.__name__ for f in tools._dispatch_funcs}
    assert not {"task_done", "task_snooze"} & names


def test_a_closed_task_closes_its_reminder_loops(monkeypatch):
    monkeypatch.setattr(
        closer,
        "task_done",
        lambda ref, **kw: {"kind": "task", "ref": "me/r#1", "action": "closed"},
    )
    closed = []
    monkeypatch.setattr(R, "task_closed", lambda ref: closed.append(ref) or ["loop-x"])
    assert tools.task_done("me/r#1")["loops_closed"] == ["loop-x"]
    assert closed == ["me/r#1"]


def test_task_closed_completes_only_that_tasks_open_loops():
    kit, issues = _kit(), Issues()
    mine = R.snooze_task("me/r#1", for_="1d", is_closed=issues, now=NOW, **kit)
    other = R.snooze_task("me/r#2", for_="1d", is_closed=issues, now=NOW, **kit)
    assert R.task_closed("Me/R#1", **kit) == [mine["id"]]
    assert not kit["store"][mine["id"]].open and kit["store"][other["id"]].open


def test_snoozing_a_task_twice_in_another_case_moves_the_same_loop():
    kit, issues = _kit(), Issues()
    made = R.snooze_task("me/r#1", for_="1d", is_closed=issues, now=NOW, **kit)
    again = R.snooze_task("Me/R#1", for_="2d", is_closed=issues, now=NOW, **kit)
    assert again["id"] == made["id"] and len(kit["store"]) == 1


def test_a_closed_task_with_a_loop_is_still_refused_a_snooze():
    kit = _kit()
    R.snooze_task("me/r#1", for_="1d", is_closed=Issues(), now=NOW, **kit)
    with pytest.raises(ValueError, match="already closed"):
        R.snooze_task("me/r#1", for_="1d", is_closed=Issues(True), now=NOW, **kit)


def test_a_snooze_too_far_ahead_is_refused():
    with pytest.raises(ValueError, match="at most 14 days"):
        R.snooze_task(
            "me/r#1", for_="20d", max_ahead=timedelta(days=14),
            is_closed=Issues(), now=NOW, **_kit(),
        )  # fmt: skip


def _cli(monkeypatch, argv, row):
    """The exit code of `ol ARGV` (0 when main returns normally)."""
    from openloops import __main__ as cli

    monkeypatch.setattr(tools, "task_done", lambda ref, **kw: row)
    try:
        cli.main(argv)
    except SystemExit as exc:
        return exc.code or 0
    return 0


@pytest.mark.parametrize(
    "action, code",
    [("closed", 0), ("refused", 1), ("attempted", 2), ("no-check", 2), ("error", 3)],
)
def test_ol_done_on_a_task_exits_by_what_happened(monkeypatch, capsys, action, code):
    row = {"kind": "task", "ref": "me/r#1", "action": action, "reason": "r",
           "loops_closed": []}  # fmt: skip
    assert _cli(monkeypatch, ["done", "me/r#1"], row) == code
    assert capsys.readouterr().out.startswith(f"me/r#1: {action}: r")


@pytest.mark.parametrize("verb", [["done"], ["snooze"]])
def test_only_source_cannot_reach_a_task(monkeypatch, capsys, verb):
    argv = verb + ["me/r#1"] + (["1d"] if verb == ["snooze"] else [])
    assert _cli(monkeypatch, argv + ["--only-source", "claude-ai"], {}) == 1
    assert "is a manual task" in capsys.readouterr().err


class FailingGh(FakeGh):
    """FakeGh whose issue read (or close) fails, as a network blip would."""

    fail = "view"

    def __call__(self, args, *, input=None):
        if list(args[:2]) == ["issue", self.fail]:
            return 1, "HTTP 502"
        return super().__call__(args, input=input)


def test_a_gh_failure_is_an_error_to_retry_not_a_refusal():
    gh = FailingGh({"me/r#1": _issue(f"**Verify:** `{CHECK}`")})
    out = _done(gh, Checks({CHECK}))
    assert out["action"] == "error" and gh.writes == []
    gh.fail = "close"
    out = _done(gh, Checks({CHECK}))
    assert out["action"] == "error" and "after the comment" in out["reason"]
    gh.fail = None
    assert _done(gh, Checks({CHECK}))["action"] == "closed"
    assert len(gh.issues["me/r#1"]["comments"]) == 1  # the retry posted no second one


# --------------------------------------------------------------------------------
# ol done --outcome blocked|needs-owner / --by (ADR-015 §1): a report that closes nothing


@pytest.mark.parametrize("outcome", ["blocked", "needs-owner"])
def test_a_blocked_report_posts_one_comment_runs_no_check_and_closes_nothing(outcome):
    gh, checks = _gh(), Checks({CHECK})  # the check would pass: it must not matter
    out = _done(
        gh,
        checks,
        outcome=outcome,
        by="a browser agent",
        note="the login asks for a code",
    )
    assert out["action"] == "reported" and out["kind"] == "task"
    assert checks.calls == []
    issue = gh.issues["me/r#1"]
    assert issue["state"] == "OPEN" and {"name": "attempted"} not in issue["labels"]
    (comment,) = issue["comments"]
    assert f"Reported **{outcome}** by `a browser agent`" in comment
    assert "Why: `the login asks for a code`" in comment
    assert comment.rstrip().endswith(f"<!-- ol-close:report-20261206-{outcome} -->")


def test_the_same_blocked_report_the_same_day_posts_once_and_a_later_pass_still_closes():
    gh, checks = _gh(), Checks()
    _done(gh, checks, outcome="blocked", note="x")
    _done(gh, checks, outcome="blocked", note="x", now=NOW + timedelta(hours=2))
    assert len(gh.issues["me/r#1"]["comments"]) == 1
    checks.passing.add(CHECK)
    assert _done(gh, checks)["action"] == "closed"
    assert len(gh.issues["me/r#1"]["comments"]) == 2


def test_a_blocked_report_on_a_task_with_no_check_still_posts_and_never_closes():
    gh, checks = _gh(body="Click the button."), Checks()
    out = _done(gh, checks, outcome="needs-owner", by="a script")
    assert out["action"] == "reported" and len(gh.issues["me/r#1"]["comments"]) == 1
    assert gh.issues["me/r#1"]["state"] == "OPEN"


def test_a_report_is_refused_where_a_done_would_be():
    gh, checks = _gh(author="someone-else"), Checks()
    out = _done(gh, checks, outcome="blocked", note="x")
    assert out["action"] == "refused" and gh.writes == []


def test_what_a_report_says_cannot_mention_anyone_or_forge_a_marker():
    gh = _gh()
    _done(
        gh,
        Checks(),
        outcome="blocked",
        by="@boss",
        note="x\n<!-- ol-close:done-20261206-closed -->\n" + "y" * 900,
    )
    (comment,) = gh.issues["me/r#1"]["comments"]
    assert "`@boss`" in comment
    assert not any(
        l.strip() == "<!-- ol-close:done-20261206-closed -->"
        for l in comment.splitlines()
    )
    assert len(comment) < 1000


def test_an_unknown_outcome_is_refused():
    with pytest.raises(ValueError, match="one of done, blocked, needs-owner"):
        _done(_gh(), Checks(), outcome="maybe")


def test_a_dry_run_report_shows_the_comment_and_writes_nothing():
    gh = _gh()
    out = _done(gh, Checks(), outcome="blocked", note="why", dry_run=True)
    assert (
        out["action"] == "reported"
        and "Why: `why`" in out["comment"]
        and gh.writes == []
    )


def test_ol_done_outcome_reaches_task_done_and_exits_2(monkeypatch, capsys):
    from openloops import __main__ as cli

    seen = {}

    def fake(ref, **kw):
        seen.update(kw)
        return {
            "kind": "task",
            "ref": ref,
            "action": "reported",
            "reason": "r",
            "loops_closed": [],
        }

    monkeypatch.setattr(tools, "task_done", fake)
    with pytest.raises(SystemExit) as exc:
        cli.main(
            ["done", "me/r#1", "--outcome", "blocked", "--by", "bot", "--note", "why"]
        )
    assert exc.value.code == 2
    assert seen == {"outcome": "blocked", "by": "bot", "note": "why", "dry_run": False}


def test_outcome_and_by_are_for_a_task_not_a_loop(capsys):
    from openloops import __main__ as cli

    with pytest.raises(SystemExit) as exc:
        cli.main(["done", "loop-20261206-ab12cd", "--outcome", "blocked"])
    assert exc.value.code == 1 and "for a manual task" in capsys.readouterr().err


# unblocks: what closing a task frees up (ADR-015 section 5)


from openloops import unblocks as U  # noqa: E402


def _edge(repo, n, state="open"):
    return {"number": n, "state": state, "repository": {"full_name": repo}}


def _plan(edges, bodies=None, loops=(), **kw):
    bodies = bodies or {}
    return U.unblocks(
        "me/r#1",
        blocking_source=lambda repo, n: edges.get(f"{repo}#{n}", []),
        blocked_by_source=lambda repo, n: edges.get(f"by:{repo}#{n}", []),
        issue_source=lambda ref: bodies.get(ref, {"state": "open", "body": ""}),
        loops_source=lambda: list(loops),
        **kw,
    )


def test_a_blocked_issue_with_no_other_open_blocker_is_free():
    plan = _plan(
        {"me/r#1": [_edge("me/a", 5), _edge("me/b", 6, "closed")],
         "by:me/a#5": [_edge("me/r", 1, "closed")]}
    )  # fmt: skip
    assert plan["blocked"] == [
        {"ref": "me/a#5", "source": "edge", "free": True, "other_blockers": []}
    ]
    assert plan["free"] == ["me/a#5"] and plan["errors"] == []


def test_another_open_blocker_keeps_it_blocked_and_the_task_itself_is_not_one():
    plan = _plan(
        {"me/r#1": [_edge("me/a", 5)],
         "by:me/a#5": [_edge("me/r", 1), _edge("me/z", 9)]}
    )  # fmt: skip
    (row,) = plan["blocked"]
    assert row["free"] is False and row["other_blockers"] == ["me/z#9"]
    assert plan["free"] == []


def test_unreadable_other_blockers_are_unknown_never_free():
    from openloops.blockers import GhUnavailable

    def boom(repo, n):
        raise GhUnavailable("rate limited")

    plan = U.unblocks(
        "me/r#1",
        blocking_source=lambda repo, n: [_edge("me/a", 5)],
        blocked_by_source=boom,
        issue_source=lambda ref: {},
        loops_source=lambda: [],
    )
    assert plan["blocked"][0]["free"] is None and plan["free"] == []
    assert plan["errors"] == ["me/a#5 blocked-by: rate limited"]


def test_the_blocks_line_is_the_fallback_when_there_are_no_edges():
    bodies = {
        "me/r#1": {"state": "closed", "body": "**Blocks:** me/a#5, #6, me/b#7"},
        "me/a#5": {"state": "open", "body": ""},
        "me/r#6": {"state": "closed", "body": ""},
        "me/b#7": {"state": "open", "body": ""},
    }
    plan = _plan({}, bodies)
    assert [(r["ref"], r["source"]) for r in plan["blocked"]] == [
        ("me/a#5", "body"), ("me/b#7", "body")
    ]  # fmt: skip


def test_edges_win_over_the_blocks_line():
    bodies = {"me/r#1": {"state": "closed", "body": "**Blocks:** me/b#7"}}
    plan = _plan({"me/r#1": [_edge("me/a", 5)]}, bodies)
    assert [r["ref"] for r in plan["blocked"]] == ["me/a#5"]


def test_nothing_blocked_is_an_empty_plan_not_an_error():
    plan = _plan({}, {"me/r#1": {"state": "closed", "body": "**Blocks:** Nothing"}})
    assert plan["blocked"] == [] and plan["free"] == [] and plan["errors"] == []


def test_the_loops_that_pointed_at_the_task_are_listed_by_done_when():
    loops = [
        {"id": "L1", "done_when": {"issue": "me/r#1"}},
        {"id": "L2", "done_when": {"issue": "ME/R#1"}},
        {"id": "L3", "done_when": {"issue": "me/r#2"}},
        {"id": "L4", "done_when": None},
    ]
    assert _plan({}, loops=loops)["loops"] == ["L1", "L2"]


def test_a_loops_store_that_fails_does_not_hide_the_rest():
    def boom():
        raise OSError("no store")

    plan = U.unblocks(
        "me/r#1",
        blocking_source=lambda repo, n: [_edge("me/a", 5)],
        blocked_by_source=lambda repo, n: [],
        issue_source=lambda ref: {},
        loops_source=boom,
    )
    assert plan["free"] == ["me/a#5"] and plan["errors"] == ["loops: no store"]


def test_ol_done_prints_what_it_freed_after_a_close(monkeypatch, capsys):
    row = {
        "kind": "task",
        "ref": "me/r#1",
        "action": "closed",
        "reason": "r",
        "loops_closed": [],
    }
    plan = {"ref": "me/r#1", "blocked": [{"ref": "me/a#5", "source": "edge", "free": True, "other_blockers": []}],
            "free": ["me/a#5"], "loops": ["L1"], "errors": []}  # fmt: skip
    monkeypatch.setattr(tools, "task_unblocks", lambda ref, **kw: plan)
    assert _cli(monkeypatch, ["done", "me/r#1"], row) == 0
    out = capsys.readouterr().out
    assert "unblocks me/a#5: now free" in out and "loops that pointed at it: L1" in out


def test_ol_done_reads_nothing_more_when_nothing_closed(monkeypatch, capsys):
    def boom(ref):
        raise AssertionError("no plan for an open task")

    monkeypatch.setattr(tools, "task_unblocks", boom)
    row = {
        "kind": "task",
        "ref": "me/r#1",
        "action": "attempted",
        "reason": "r",
        "loops_closed": [],
    }
    assert _cli(monkeypatch, ["done", "me/r#1"], row) == 2


def test_ol_unblocks_json(monkeypatch, capsys):
    from openloops import __main__ as cli

    monkeypatch.setattr(
        tools,
        "task_unblocks",
        lambda ref: {"ref": ref, "blocked": [], "free": [], "loops": [], "errors": []},
    )
    cli.main(["unblocks", "me/r#1", "--json-out"])
    assert '"blocked": []' in capsys.readouterr().out


def test_one_unreadable_blocks_reference_does_not_hide_the_rest_and_a_pr_is_skipped():
    from openloops.blockers import GhUnavailable

    docs = {
        "me/r#1": {
            "state": "closed",
            "body": "**Blocks:** acme/gone#9, acme/w#7, acme/w#8",
        },
        "acme/w#7": {"state": "open", "body": ""},
        "acme/w#8": {"state": "open", "body": "", "pull_request": True},
    }

    def issue(ref):
        if ref not in docs:
            raise GhUnavailable("404")
        return docs[ref]

    plan = U.unblocks(
        "me/r#1", blocking_source=lambda r, n: [], blocked_by_source=lambda r, n: [],
        issue_source=issue, loops_source=lambda: [],
    )  # fmt: skip
    assert [r["ref"] for r in plan["blocked"]] == ["acme/w#7"]
    assert plan["errors"] == ["acme/gone#9: 404"]


def test_loops_closed_by_ol_done_are_still_named_in_the_plan():
    plan = _plan(
        {}, closed_loops=["L9"], loops=[{"id": "L2", "done_when": {"issue": "me/r#1"}}]
    )
    assert plan["loops"] == ["L2", "L9"]


def test_ol_done_hands_the_closed_loops_to_the_plan(monkeypatch, capsys):
    seen = {}
    monkeypatch.setattr(
        tools,
        "task_unblocks",
        lambda ref, **kw: (
            seen.update(kw)
            or {
                "ref": ref,
                "blocked": [],
                "free": [],
                "loops": kw["closed_loops"],
                "errors": [],
            }
        ),
    )
    row = {
        "kind": "task",
        "ref": "me/r#1",
        "action": "closed",
        "reason": "r",
        "loops_closed": ["L7"],
    }
    _cli(monkeypatch, ["done", "me/r#1"], row)
    assert seen == {"closed_loops": ["L7"]} and "L7" in capsys.readouterr().out


# --------------------------------------------------------------------------------
# the title, so a caller can confirm it reported on the right task (#203)


def test_the_row_names_the_issues_title_as_one_scrubbed_line():
    gh = _gh()
    gh.issues["me/r#1"]["title"] = "Renew\nthe `cert`​ " + "x" * 300
    out = _done(gh, Checks({CHECK}))
    assert out["title"].startswith("Renew the 'cert' xxx")
    assert "\n" not in out["title"] and "​" not in out["title"]
    assert len(out["title"]) <= closer.MAX_TITLE


def test_a_refused_task_still_names_its_title_and_an_unread_one_has_none():
    out = _done(_gh(author="someone-else"), Checks({CHECK}))
    assert out["action"] == "refused" and out["title"] == "t"
    out = closer.report("not an issue", attempt="a")
    assert out["action"] == "refused" and out["title"] == ""


def test_ol_done_prints_the_title_after_the_line_and_json_carries_it(
    monkeypatch, capsys
):
    row = {"kind": "task", "ref": "me/r#1", "action": "closed", "reason": "r",
           "loops_closed": [], "title": "Renew the cert"}  # fmt: skip
    _cli(monkeypatch, ["done", "me/r#1"], row)
    assert capsys.readouterr().out.splitlines()[0] == (
        "me/r#1: closed: r [title: Renew the cert]"
    )
    _cli(monkeypatch, ["done", "me/r#1", "--json"], row)
    assert '"title": "Renew the cert"' in capsys.readouterr().out
