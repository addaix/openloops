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

from openloops import closer
from openloops.obligations import DISCHARGED, UNKNOWN, PredicateOutcome, owed
from openloops.runbook import Step
from openloops.runbook_run import run_task
from openloops.sweep_close import sweep_and_close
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
        "gh issue view 12 -R me/r --comments | grep -qi listened",
        "gh issue view 12 --repo me/r -c | grep -qi listened",
        "gh issue -R me/r view 12 --comments | grep -qi listened",
        "gh pr view 5 -R me/r --comments | grep -q shipped",
        "gh pr view 5 -R me/r --json body,comments -q '.comments[].body' | grep -q yes",
        "gh issue list -R me/r --json 'number,comments' | jq -e '.[0].comments | length > 0'",
        "gh api repos/me/r/issues/12/comments --jq '.[].body' | grep -q 'option A'",
        "gh api 'repos/me/r/issues/12/comments?per_page=100' | jq -e 'length > 0'",
        "gh api /repos/me/r/issues/comments/99 --jq .body | grep -q 'option A'",
        "gh api repos/me/r/issues/12 --jq '.comments > 0' | grep -qx true",
        "curl -fsS https://api.github.com/repos/me/r/issues/12/comments | grep -q 'option A'",
        "gh search issues --repo me/r 'which tray' --comments '>0' --json number --jq length | grep -qx 1",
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
    ],
)
def test_a_check_of_what_the_answer_changed_is_not_judged(command):
    assert cannot_fail(command, ref=REF) is None, command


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
    assert ("agent's comment" in said) is private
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


def test_a_run_plan_step_is_not_taken_as_already_done():
    ran = []
    out = run_task(
        Step("s1", REF, "do-it", check=BY_WORD),
        runner=lambda command, **_: ran.append(command) or (0, ""),
        run_check=_passes([]),
    )
    assert out["result"] == "ok" and ran == ["do-it"]


def test_a_long_text_is_judged_in_no_time():
    """The patterns read whatever an issue holds, so no text may make them backtrack."""
    import time

    start = time.process_time()
    for unit in ("gh view ", "gh ", "gh search ", "issues/1 ", "--json a,", "view -x "):
        cannot_fail("gh " + unit * (20_000 // len(unit)))
    assert time.process_time() - start < 10
