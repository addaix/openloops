"""#496: a Verify field with two commands. Running the first alone would answer for both, so
none is run: the task stays open, and the lint says how to write it.
"""

from __future__ import annotations

import pytest
from test_runbook import FakeGh, _issue

from openloops import closer
from openloops.obligations import (
    TWO_COMMANDS,
    UNKNOWN,
    _verdict,
    parse_verify,
    second_command,
)
from openloops.obligations import PredicateOutcome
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
]
ONE = [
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
    for unit in ("`a` and ", "(`a`) ", "((", "`ls a` ", " and"):
        second_command((unit * 65_000)[:65_000])
