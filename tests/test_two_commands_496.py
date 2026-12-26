"""#496: a Verify field with two commands. Running the first alone would answer for both, so
none is run: the task stays open, and the lint says how to write it.
"""

from __future__ import annotations

import time

import pytest
from test_runbook import FakeGh, _issue

from openloops import closer
from openloops.obligations import (
    TWO_COMMANDS,
    UNKNOWN,
    PredicateOutcome,
    _verdict,
    not_runnable,
    parse_verify,
    second_command,
)
from openloops.runbook_issue import plan_from_issue, trusted_newer_verify
from openloops.sweep_close import recheck_closed
from openloops.task_do import do_task
from openloops.task_lint import check_task
from openloops.word_close import _not_verified

TWO = [
    "`test -f a` and `test -f b`",
    "`test -f a`, `test -f b`",
    "`test -f a` `test -f b`",
    "`test -f a` && `test -f b`",
    "`test -f a`; then `test -f b`.",
    "`test -f a` or `test -f b`",
    "`npm view x version` prints `1.0`, and `gh repo view o/x --json url` prints `y`",
    "`npm view x version` prints `1.0`. Then run `npm trust list x`",
    "`acme show x` (token from `keychain`) and `acme ls --all`",
    "`acme show x` lists it. After the next run, `ssh box 'cat /x'` shows it too",
    "`acme x` prints `3`. After your first try, `acme y`",
    "**`test -f a`** and **`test -f b`**",
    "`test -f a`\nand `test -f b`",
    "`test -f a`\nThen: `test -f b`",
    "`test -f a`\nAnd on the Mac: `test -f b`",
    "`test -f a`\n**and** `test -f b`",
    "`test -f a`\n  and `test -f b`",
    "`test -f a` (and `test -f b`)",
    "`test -f a` / `test -f b`",
    "`test -f a`, as well as `test -f b`",
    "`acme x` followed by `acme y z`",
    "`acme x` prints `3`, then on the server `KEY=1 gh x y`",
    "`acme x` prints `3`, and `./check.sh all` passes",
    "`gh x y` prints `3` and nothing else, and `test -f b` passes",
    "`gh a b` shows the fix to undo, and `gh c d` shows it",
    "`test -f a`, or else `test -f b`",
    "`gh x y`. When it is done, `gh x z` shows it too",
    "`gh x y`. If it is green, `gh x z` is too",
    "`gh x y`. When it is there, `gh x z` lists it",
    "`gh x y`. When it is not red, `gh x z` shows it too",
    "`gh x y` prints `3`. To see it on the server, `ssh h 'cat /x'` prints `3`",
    "`gh x y` prints `1` when it is broken, and `gh x z` prints `0`",
    "`gh x y` shows `on` when it is red and `gh x z` shows `off`",
    "`gh x y`. When it fails over to the standby, `ssh h 'cat /x'` prints `3`",
    "`gh x y`. When it is red no more, `gh x z` lists it",
    "`gh x y`. To see more than the first page, `gh x z` lists it",
    "`gh x y`. If it is red, rerun it, and `gh x z` must print `3`",
    "`gh x y`. When this fails, `gh x z` must list it",
    "`gh x y` prints `1` if it fails, and `gh x z` prints `0`",
    "`gh x y`. If it fails, rerun it, and `gh x z` must print `3`",
    "`gh x y`. If not, wait an hour and then check that `gh x z` prints `3`",
    "`gh x y` prints `1` if it is not there, and `gh x z` prints `0`",
    "`gh x y` prints `1` if it fails, then `gh x z` prints `0`",
    "`gh x y` prints `1` if it fails, as well as `gh x z`",
    "`gh x y` prints `1` if it fails, and on the server `gh x z` prints `0`",
    "`gh x y` prints `1` if it fails, or `gh x z` prints `0`",
    "`gh x y` prints `1` if it fails, and run `gh x z`, which prints `0`",
    "`gh x y`. If it fails, `gh x z` must list it",
    "`gh x y`. If not, `gh x z` must print `3`",
    "`gh x y`. If not, `gh x z` has to list it",
    "`gh x y`. If not, `gh x z` needs to list it",
    "`gh x y`. When it fails, `gh x z` should list it",
    "`gh x y`. If it fails, **`gh x z`** must list it",
    "`gh x y`. If it fails, `gh x z` **must** list it",
    "`gh x y`. If it fails, `gh x z` (on the Mac) must list it",
    "`gh x y` prints `1`\nif it fails, then `gh x z` prints `0`",
    # advice, or the check again? Not to be told apart: two, which costs a check by hand
    "`gh x y`. If it fails, log in and `gh run rerun 3`",
    "`gh x y`. If it fails, log in again and check `gh x z`",
]
ONE = [
    *(
        f"`test -f a`\n{line}"
        for line in (
            "**Default**: `ls x`",
            "**Evidence (tw):** `ls x` shows it",
            "**Run it** (on the Mac): `cd ~ && ol runbook-issue o/r#1`",
            "**What I tried before asking you:** `gh x y`",
            "**Blocks #12:** `gh issue view 12`",
            "_Evidence:_ `ls x`",
            "Step 2: `ls x`",
        )
    ),
    "`test -f a` \u2014 `ls -l a` shows its size",
    "`test -f a`. Example: `cat a`",
    "`test -f a` (or `ls -l a`)",
    "`gh pr view 7 --json state --jq .state`; `MERGED` means done",
    "`gh secret list -R o/r`, `FOO` is listed",
    "`gh pr checks 3`: `all pass`",
    "`dig +short x.com` then `203.0.113.1` appears",
    "`gh run view 3` is green. If not, run `gh run view 3 --log`",
    "`test -f x`. If it fails, `cat /tmp/log` says why",
    "`gh x y`. If not, run `gh run view 3 --log`",
    "`gh x y`. If it fails, log in again and run `gh x z`",
    "`gh x y`. Otherwise, `gh x z` says why",
    "`gh x y` is green; if not, run `gh run view 3 --log`",
    "`gh x y`\nIf it fails, run `gh run view 3 --log`",
    "`gh x y`\nIf not, run `gh run view 3 --log`",
    "`gh x y`\n**Otherwise**, `gh x z` says why",
    "`gh x y` prints `3`, otherwise `gh x z` says why",
    "`gh x y`. **If not**, `gh x z` should show it",
    "`test -f a`. If it is red, `gh run view 3 --log`",
    "`test -f a`. When it fails, `gh run view 3`",
    "`test -f a`. When it turns red, run `gh run view 3`",
    "`test -f x`. To see more, `ls -l x`",
    "`test -f x`. If it fails, `gh run view 3 --log` should tell you why",
    "`test -f x`. To fix, `gh run rerun 3` should do it",
    "`acme show x` prints it, and `/etc/x.conf` is there",
    "`echo 3` prints `3`",
    "`a` (not `b`)",
    "`npm view x version` prints `0.1.0`, and the next run (`[publish]`) is green",
    "`acme show x` (an agent also runs `acme ls --all`: a line)",
    "`acme show x` lists a `hold` or `wait` row",
    "`acme show x` lists no `/etc/x/*.service` lines, and `X_KEY` is set",
    "`test -f a`, not `test -f b`",
    "`test -f a`. `README.md` says why.",
    "`test $(ls (x) | wc -l) = 3`",
    "``a `b` c``",
    "`test -f a`\n\nand `test -f b`",
    "`test -f a`\n**Evidence:** `ls x`, `ls y`",
    "`test -f a`\n- `ls x`, `ls y`",
    "`test -f a`\nBlocks: `ls x` and `ls y`",
]


@pytest.mark.parametrize("field", TWO)
def test_two_commands_are_no_check(field):
    body = f"**Ask:** do it\n\n**Verify:** {field}\n"
    command, text = parse_verify(body)
    assert command == "" and text == field.split("\n")[0]
    [found] = [f for f in check_task(body, ref="o/r#1") if f.code.startswith("verify")]
    assert (found.code, found.level) == ("verify-two-commands", "error")
    state, why = _verdict(
        command=command,
        verify_text=text,
        owner="o",
        trusted_owners=frozenset({"o"}),
        verify=True,
        run_predicate=lambda c: 0,
        write_guard=lambda c: "",
    )
    assert state == UNKNOWN and TWO_COMMANDS in why
    said = _not_verified(body, ref="o/r#1", run_check=lambda c: PredicateOutcome(0))
    assert "more than one command" in said


@pytest.mark.parametrize("field", ONE)
def test_one_command_stays_the_check(field):
    body = f"**Ask:** do it\n\n**Verify:** {field}\n"
    assert parse_verify(body)[0], field
    codes = [f.code for f in check_task(body, ref="o/r#1")]
    assert "verify-two-commands" not in codes


def test_done_leaves_the_task_open_and_runs_neither():
    body = "**Ask:** do it\n\n**Verify:** `test -f a` and `test -f b`\n"
    gh, ran = FakeGh({"me/r#1": _issue(body)}), []

    def run_check(command):
        ran.append(command)
        return PredicateOutcome(0, "")

    kw = dict(gh=gh, run_check=run_check, owners=("me",), login="me", shared_repos=())
    out = closer.task_done("me/r#1", **kw)
    assert out["action"] == "no-check" and TWO_COMMANDS in out["reason"]
    assert ran == [] and gh.writes == []


def test_a_long_field_takes_linear_time():
    units = (
        "`a` and ",
        "(`a`) ",
        "((",
        "`ls a` ",
        " and",
        "on the ",
        " ",
        "( ",
        "if not ",
    )
    for unit in units:
        long = (unit * 65_000)[:65_000]
        began = time.perf_counter()
        second_command(long)
        second_command(f"`a b` x{long}x `y`")
        assert time.perf_counter() - began < 5, unit  # a second or less; quadratic: 35
    began = time.perf_counter()
    second_command("`test -f a`\n" + "`" * 60_000)
    assert time.perf_counter() - began < 5


BODY = "**Ask:** do it\n\n**Verify:** {}\n\n```bash\ntouch a b\n```\n"
TWO_CHECKS = BODY.format("`test -f a` and `test -f b`")


def test_no_run_is_planned_that_could_not_check_first():
    """Its command would run again on a task that is done already."""
    assert not_runnable(TWO_CHECKS) == [TWO_COMMANDS]
    by_hand = "**Run it:** `cd ~ && ol runbook-issue o/r#1`\n" + TWO_CHECKS
    assert not_runnable(by_hand.partition("```")[0]) == [TWO_COMMANDS]
    with pytest.raises(ValueError, match="more than one command"):
        plan_from_issue({"ref": "o/r#1", "title": "t", "body": TWO_CHECKS})


@pytest.mark.parametrize(
    "said, newer",
    [
        ("`test -f new` and `test -f new2`", "`test -f new` and `test -f new2`"),
        ("`test -f a` and `test -f b`", None),
    ],
)
def test_a_correction_with_two_commands_still_corrects(said, newer):
    comment = {
        "createdAt": "2026-01-02T00:00:00Z",
        "author": {"login": "me"},
        "body": f"**Verify:** {said}",
        "userContentEdits": {"totalCount": 0, "nodes": []},
    }
    issue = {
        "body": TWO_CHECKS,
        "createdAt": "2026-01-01T00:00:00Z",
        "comments": {"nodes": [comment]},
    }
    assert trusted_newer_verify(issue, "me") == newer


def test_a_closed_task_with_two_commands_is_said_by_the_recheck():
    row = {"number": 1, "title": "t", "repository": {"nameWithOwner": "o/r"}}
    [found] = recheck_closed(owners=["o"], issues=[{**row, "body": TWO_CHECKS}])
    assert (found["ref"], found["state"]) == ("o/r#1", "?")
    assert TWO_COMMANDS in found["evidence"]


def test_what_ran_is_told_with_why_nothing_was_checked():
    gh = FakeGh({"me/r#1": _issue(TWO_CHECKS)})
    kw = dict(gh=gh, owners=("me",), login="me", shared_repos=())
    closer.report("me/r#1", outcome="done", attempt="a1", ran="touch a b", **kw)
    written = " ".join(gh.issues["me/r#1"]["comments"])
    assert "more than one command" in written and "has no check" not in written


def test_ol_do_runs_nothing_it_could_not_check_first(tmp_path):
    gh, ran = FakeGh({"me/r#1": _issue(TWO_CHECKS)}), []
    out = do_task(
        "me/r#1", "touch a b", attended=True, gh=gh, owners=("me",), login="me",
        shared_repos=(), receipts_path=tmp_path, runner=lambda *a, **k: ran.append(a),
    )  # fmt: skip
    assert out["action"] == "refused" and TWO_COMMANDS in out["reason"]
    assert (ran, gh.writes, list(tmp_path.iterdir())) == ([], [], [])
