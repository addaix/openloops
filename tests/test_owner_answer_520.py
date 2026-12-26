"""#520: a Verify check that reads comments never answers for the person.

Agents comment under the person's own login, so whoever wrote it, and whatever it says, a
comment is no evidence of the person's answer (ADR-015 §1): the check is a lint warning,
a ``?`` in ``ol owed``, and ``ol done`` and the sweep leave the task open.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from test_runbook import FakeGh, _issue
from test_word_close import close, fake_gh

from openloops import closer, runbook_run
from openloops.obligations import (
    DISCHARGED,
    UNKNOWN,
    PredicateOutcome,
    done_by_hand,
    not_runnable,
    owed,
)
from openloops.runbook import Plan, Step
from openloops.runbook_run import check_command, run_task
from openloops.sweep_close import sweep_and_close
from openloops.task_do import do_task
from openloops.task_lint import check_task
from openloops.vacuous import CANNOT_FAIL, CANNOT_TELL, cannot_fail

REF = "me/r#1"
#: The issue's own example: a check on *another* issue's comments, by association and word.
BY_WORD = (
    "gh issue view 12 -R me/r --json comments --jq '[.comments[] | "
    'select(.authorAssociation=="OWNER" and (.body|test("option [AB]")))] | length > 0\' '
    "| grep -qx true"
)


def _body(command):
    return f"**Ask:** choose A or B\n**Verify:** `{command}`\n\n<!-- needs-human -->\n"


def _row(command):
    return {
        "repository": {"nameWithOwner": "me/r"},
        "number": 1,
        "title": "t",
        "body": _body(command),
        "url": "https://github.com/me/r/issues/1",
        "createdAt": "2026-12-01T00:00:00Z",
        "labels": [{"name": "manual-task"}],
    }


@pytest.mark.parametrize(
    "command",
    [
        BY_WORD,
        # by login, by word, by count; of an issue, a pull request, a discussion
        "gh issue view 12 -R me/r --json comments -q '.comments[].author.login' | grep -qx me",
        "gh issue view 12 -R me/r --comments | grep -qi tested",
        "gh issue view 12 --repo me/r -c | grep -qi tested",
        "gh issue -R me/r view 12 --comments | grep -qi tested",
        "gh pr view 5 -R me/r --comments | grep -q shipped",
        "gh pr view 5 -R me/r --json body,comments -q '.comments[].body' | grep -q yes",
        "gh issue list -R me/r --json 'number,comments' | jq -e '.[0].comments | length > 0'",
        "gh api repos/me/r/issues/12/comments --jq '.[].body' | grep -q 'option A'",
        "gh api 'repos/me/r/issues/12/comments?per_page=100' | jq -e 'length > 0'",
        "gh api /repos/me/r/issues/comments/99 --jq .body | grep -q 'option A'",
        "gh api repos/me/r/issues/12 --jq '.comments > 0' | grep -qx true",
        "curl -fsS https://api.github.com/repos/me/r/issues/12/comments | grep -q 'option A'",
        "gh search issues --repo me/r 'which colour' --comments '>0' --json number --jq length | grep -qx 1",
        "gh search issues --repo me/r --commenter me --json number --jq length | grep -qx 1",
        "gh issue list -R me/r --search 'commenter:me' --json number --jq length | grep -qx 1",
        "gh issue view 12 -R me/r | grep -qE '^comments:[[:space:]]+[1-9]'",
        # inside a substitution, a compound command, a shell, a remote one
        "test \"$(gh issue view 12 -R me/r --json comments --jq '.comments | length')\" -gt 0",
        '[ -n "$(gh api repos/me/r/issues/12/comments --jq \'.[] | select(.user.login=="me")\')" ]',
        'test "$(gh api graphql -f query=\'{repository(owner:"me",name:"r"){discussion(number:6)'
        "{comments{totalCount}}}}' --jq .data.repository.discussion.comments.totalCount)\" -gt 0",
        "test ! -e /x && gh issue view 12 -R me/r --json comments -q '.comments[].body' | grep -q OK",
        "if gh issue view 12 -R me/r --comments | grep -q A; then exit 0; else exit 1; fi",
        "(gh issue view 12 -R me/r --comments | grep -q A)",
        "ssh h 'gh issue view 12 -R me/r --comments' | grep -q A",
        "bash -c 'gh issue view 12 -R me/r --comments | grep -q A'",
        "gh issue view 12 -R me/r \\\n  --comments | grep -q A",
        "gh \\\n  issue view 12 -R me/r --comments | grep -q A",
        # the task's own comments
        "gh issue view 1 -R me/r | grep -q '^state:.*OPEN' && gh issue view 12 -R me/r -c | grep -q A",
        "gh issue view 1 -R me/r --json comments -q '.comments[].author.login' | grep -qx me",
        "gh issue view 1 -R me/r --json comments --jq '.comments | length' | grep -qv '^0$'",
        # a computed number, a variable, another program's filter
        "gh api \"repos/me/r/issues/$(gh issue list -R me/r --json number -q '.[0].number')/comments\""
        " --jq '.[].body' | grep -q A",
        "gh issue view \"$(gh issue list -R me/r --json number -q '.[0].number')\" -R me/r -c | grep -q A",
        "gh issue view 12 -cR me/r | grep -q A",
        "F=comments; gh issue view 12 -R me/r --json $F -q '.[][].body' | grep -q A",
        "R=repos/me/r/issues/12/comments; gh api \"$R\" --jq '.[].body' | grep -q A",
        "gh api repos/me/r/issues/12 | jq -e '.[\"comments\"] > 0'",
        "gh issue view 12 -R me/r --json=comments --jq '.comments[].body' | grep -q A",
        # the other places that hold one
        "gh api repos/me/r/pulls/5/comments --jq '.[].body' | grep -q A",
        "gh api repos/me/r/commits/abc123/comments --jq '.[].body' | grep -q A",
        "gh api repos/me/r/issues/12/timeline --jq '.[] | select(.event==\"commented\") | .body' | grep -q A",
        "gh api repos/me/r/issues/12/timeline --jq '.[].body' | grep -q A",
        "gh pr view 5 -R me/r --json reviews -q '.reviews[].body' | grep -q A",
        "gh pr view 5 -R me/r --json latestReviews -q '.latestReviews[].body' | grep -q A",
        "gh issue list -R me/r --search 'in:comments \"option A\"' --json number --jq length | grep -qx 1",
        "gh search issues 'option A' --match comments --json number --jq length | grep -qx 1",
        "curl -fsS 'https://api.github.com/search/issues?q=repo:me/r+commenter:me' | jq -e '.total_count > 0'",
        "gh api graphql -f query='{node(id:\"I_x\"){... on Issue{timelineItems(last:9){nodes{... on IssueComment{body}}}}}}' | grep -q A",
        'gh api graphql -f query=\'{repository(owner:"me",name:"r"){discussion(number:6){answer{body}}}}\' | grep -q A',
        "curl -fsS https://github.com/me/r/issues/12 | grep -q 'option A'",
    ],
)
def test_a_check_that_reads_comments_cannot_tell_who_answered(command):
    found = cannot_fail(command, ref=REF)
    assert found is not None, command
    assert (found.level, found.fault) == ("warning", CANNOT_TELL), command


@pytest.mark.parametrize(
    "command",
    [
        # what the answer changed
        "gh issue view 12 -R me/r --json state -q .state | grep -qx CLOSED",
        "gh pr view 5 -R me/r --json state -q .state | grep -qx MERGED",
        "gh issue view 12 -R me/r --json labels -q '.labels[].name' | grep -qx option-a",
        "gh pr view 5 -R me/r --json reviewDecision -q .reviewDecision | grep -qx APPROVED",
        "test -f comments/choice.txt",
        "grep -q 'comments: on' settings.yml",
        # `-c` of another program
        "gh issue view 12 -R me/r --json state -q .state | grep -c CLOSED",
        'test "$(gh issue view 12 -R me/r --json state | grep -c CLOSED)" = 1',
        "gh api repos/me/r/issues/12 --jq .state | grep -qx closed",
        "curl -fsS https://me.example/comments/feed | grep -q option",
        "test -f src/issues/comments.ts",
        "bash -c 'gh pr view 5 -R me/r --json state -q .state | grep -qx MERGED'",
        "bash -c 'test \"$(gh pr view 5 -R me/r --json state -q .state)\" = MERGED'",
        "timeout 30 bash -c 'gh release view v1.2 -R me/r'",
        "gh pr view 5 -R me/commentary --json state -q .state | grep -qx MERGED",
        "rg -q 'issues/comments' src/api.py",
        "gh secret list -R me/r --json name -q '.[].name' | grep -qx COMMENT_BOT_TOKEN",
        "gh pr view 5 -R me/r --json reviews -q '.reviews[].state' | grep -qx APPROVED",
        "gh api repos/me/r/issues/12/timeline --jq '.[].event' | grep -qx closed",
        "curl -fsS https://api.github.com/repos/me/r/issues/12 | jq -e '.state==\"closed\"'",
    ],
)
def test_a_check_of_what_the_answer_changed_is_not_judged(command):
    assert cannot_fail(command, ref=REF) is None, command


@pytest.mark.parametrize(
    "command",
    [
        "gh issue view 1 -R me/r --comments | grep -q 'option A'",
        "gh issue view 1 -R me/r --json comments -q '.comments[].body' | grep -q 'option A'",
        "gh api repos/me/r/issues/1/comments --jq '.[].body' | grep -q 'option A'",
        "gh issue view 1 -R me/r --json body,comments -q '.comments[].body' | grep -q 'option A'",
        "gh issue view 1 -R me/r --comments | grep -q '^author:'",
        "gh issue view 1 -cR me/r | grep -q 'option A'",
    ],
)
def test_a_word_in_the_tasks_own_comments_is_an_error_and_can_hold_back(command):
    found = cannot_fail(command, ref=REF)
    assert (found.level, found.of_comments) == ("error", True)
    # with the body, which holds the Verify line, it always passes: a reason for nothing
    for with_text in ("", " -q '.comments[].body, .body'"):
        check = f"gh issue view 1 -R me/r --json body,comments{with_text} | grep -q A"
        assert not cannot_fail(check, ref=REF).of_comments


def test_a_check_that_cannot_fail_keeps_its_own_fault():
    """The stronger finding wins: with no condition at all, a comment read is an error."""
    found = cannot_fail("gh issue view 12 -R me/r --comments | head -1", ref=REF)
    assert (found.level, found.fault) == ("error", CANNOT_FAIL)


def test_the_lint_reports_it():
    (finding,) = [
        f for f in check_task(_body(BY_WORD), ref=REF) if f.code == "vacuous-verify"
    ]
    assert finding.level == "warning" and finding.repair == "author"
    assert CANNOT_TELL in finding.message and "none possible" in finding.message


def _github(private):
    gh = FakeGh({REF: _issue(_body(BY_WORD))})
    gh.public = () if private else ("me/r",)
    return gh


@pytest.mark.parametrize("command", [BY_WORD, BY_WORD.replace("view 12", "view 1")])
def test_the_lint_asks_for_no_run_line_that_could_not_close_it(command):
    """No shell block and a check that never closes: nothing to run, nothing to promise."""
    body = _body(command)
    assert not done_by_hand(body)
    assert "run-line-missing" not in {f.code for f in check_task(body, ref=REF)}


def _passes(ran):
    return lambda command: ran.append(command) or PredicateOutcome(0, "")


@pytest.mark.parametrize("private", [True, False])
def test_ol_done_leaves_the_task_open_and_says_why(private):
    gh, ran = _github(private), []
    out = closer.task_done(
        REF, gh=gh, run_check=_passes(ran), owners=("me",), login="me", shared_repos=()
    )
    assert out["action"] == "no-check"
    assert out["reason"].startswith(f"left open: {CANNOT_TELL}"), out["reason"]
    assert ran == [] and gh.writes == []


@pytest.mark.parametrize("private", [True, False])
def test_the_comment_after_a_run_says_the_same(private):
    """`ol do` ran a command: one comment, no close, and never "cannot fail"."""
    gh = _github(private)
    kw = dict(
        attempt="a", ran="do-it", gh=gh, run_check=_passes([]), owners=("me",),
        login="me", shared_repos=(),
    )  # fmt: skip
    said = closer.report(REF, dry_run=True, **kw)["comment"]
    assert "The check cannot tell who answered" in said and "cannot fail" not in said
    assert ("agents comment" in said) is private
    out = closer.report(REF, **kw)
    assert out["action"] == "no-check" and gh.writes == [("comment", REF)]


def test_ol_owed_says_unknown_and_never_runs_it():
    ran = []
    report = owed(
        owners=["me"],
        issues_source=lambda **_: [_row(BY_WORD)],
        run_predicate=lambda command: ran.append(command) or 0,
    )
    (row,) = report["rows"]
    assert row["state"] == UNKNOWN != DISCHARGED and ran == []
    assert CANNOT_TELL in row["evidence"]


def test_a_vacuity_seam_with_only_a_reason_still_works():
    class Old:
        reason = "because"

    report = owed(
        owners=["me"],
        issues_source=lambda **_: [_row("test -f /x")],
        run_predicate=lambda command: 0,
        vacuity=lambda command, ref=None: Old,
    )
    assert "the check cannot fail (because)" in report["rows"][0]["evidence"]


def test_the_sweep_never_closes_it():
    """Two passes that would both have seen the agent's comment: nothing is closed."""
    store, asked, ran = {}, [], []

    def looks(**kw):
        return owed(run_predicate=lambda command: ran.append(command) or 0, **kw)

    start = datetime(2026, 12, 2, tzinfo=timezone.utc)
    for hours in (0, 1, 2):
        out = sweep_and_close(
            close=True,
            owners=["me"],
            issues=[_row(BY_WORD)],
            store=store,
            owed=looks,
            closer=lambda *a, **k: asked.append(a) or {"action": "closed"},
            now=start + timedelta(hours=hours),
        )
        assert out["closed"] == [] and out["rows"][0]["state"] == UNKNOWN
    assert asked == [] and ran == []


def test_a_spoken_close_as_completed_is_refused(tmp_path):
    gh, ran = fake_gh(labels=("manual-task",), body=_body(BY_WORD)), []
    row = close(gh, tmp_path, reason="completed", run_check=_passes(ran))
    assert row["action"] == "refused" and CANNOT_TELL in row["reason"] and ran == []


@pytest.mark.parametrize("status, result", [(0, "not-run"), (1, "ok"), (None, "ok")])
def test_a_run_plan_step_that_looks_done_is_held_back(status, result):
    """A command that posts would post twice; a step that waits on it does not run either."""
    ran = []
    out = run_task(
        Step("s1", REF, "do-it", check=BY_WORD),
        runner=lambda command, **_: ran.append(command) or (0, ""),
        run_check=lambda command: PredicateOutcome(status, ""),
    )
    assert out["result"] == result and bool(ran) is (result == "ok")
    assert result == "ok" or "looks done" in out["why"]


def test_the_check_that_holds_a_step_back_runs_where_the_step_does(tmp_path):
    asked = []
    step = Step("s1", REF, "do-it", check=BY_WORD, cwd=str(tmp_path))
    run_task(
        step,
        runner=lambda command, **_: (0, ""),
        run_check=lambda command: asked.append(command) or PredicateOutcome(1, ""),
    )
    assert asked and asked[0] == check_command(step) != BY_WORD
    asked.clear()  # a pass that runs no command holds none back
    out = run_task(step, checks_only=True, run_check=asked.append)
    assert (out["result"], asked) == ("not-run", [])


def test_a_plan_held_back_half_way_is_not_reported_as_done():
    said = []
    steps = (Step("s1", REF, "first"), Step("s2", REF, "do-it", check=BY_WORD))
    for outcome in ({"s1": "ok", "s2": "not-run"}, {"s1": "ok", "s2": "ok"}):
        runbook_run._report_issues(
            Plan("p", "2026-12-25", steps=steps), outcome, digest="d" * 64, only_checks=False, said={},
            close=lambda ref, **kw: said.append(kw["outcome"]) or {},
            run_check=lambda command: PredicateOutcome(0, ""),
        )  # fmt: skip
    assert said == ["failed", "done"]


def test_a_report_of_a_plan_held_back_is_sent_again_until_it_is_taken():
    """GitHub took no report of the half that ran; a check-only pass sends none."""
    steps = [Step("s1", REF, "first"), Step("s2", REF, "do-it", check=BY_WORD)]
    outcome = {"s1": "done-earlier", "s2": "not-run"}
    last = {REF: {"action": "error", "outcome": "failed", "ran": ["s1"]}}

    def reported(*, only_checks):
        said = []
        runbook_run._report_issues(
            Plan("p", "2026-12-25", steps=steps), outcome, digest="d" * 64, said=last,
            close=lambda ref, **kw: said.append(kw["outcome"]) or {},
            run_check=lambda command: PredicateOutcome(0, ""), only_checks=only_checks,
        )  # fmt: skip
        return said

    assert reported(only_checks=False) == ["failed"]
    assert reported(only_checks=True) == []


def test_a_run_line_no_run_could_follow_says_why():
    body = _body(BY_WORD) + "\n**Run it:** `cd ~ && ol runbook-issue me/r#1`\n"
    assert ["its Verify could not close it" in why for why in not_runnable(body)] == [
        True
    ]


@pytest.mark.parametrize("check_of", [12, 1])
def test_ol_do_twice_posts_once(tmp_path, check_of):
    """The command posts the comment its check looks for: the second run holds it back."""
    check = f"gh issue view {check_of} -R me/r --comments | grep -q 'option A'"
    gh, posted = _github(True), []
    gh.issues[REF]["body"] = _body(check)

    def run():
        return do_task(
            REF, "gh issue comment 12 -R me/r --body A", ask=lambda _: "1",
            runner=lambda command, **_: posted.append(command) or (0, ""),
            run_check=lambda command: PredicateOutcome(0 if posted else 1, ""),
            receipts_path=tmp_path, gh=gh, owners=("me",), login="me", shared_repos=(),
        )  # fmt: skip

    first, second = run(), run()
    assert (first["action"], first["ran"]) == ("open", True)
    assert (second["action"], second["ran"]) == ("refused", False)
    assert "looks done" in second["reason"] and len(posted) == 1
    assert gh.issues[REF]["state"] == "OPEN"


def test_a_long_text_is_judged_in_no_time():
    """The patterns read whatever an issue holds, so no text may make them backtrack."""
    import time

    start = time.process_time()
    for unit in ("gh view ", "gh ", "gh search ", "issues/1 ", "--json a,", "view -x "):
        cannot_fail("gh " + unit * (20_000 // len(unit)))
    assert time.process_time() - start < 10
