"""A batch leaves out what a sitting does, and a value nobody filled in is seen (#551)."""

from __future__ import annotations

import time

import pytest

from openloops.obligations import not_runnable
from openloops.runbook import placeholder_hits
from openloops.unblocks import sitting_of
from test_runbook import FakeGh, _issue
from test_runbook_issue import QUIET, _batch, _plan, _reviewer


@pytest.mark.parametrize(
    "line",
    [
        "**Part of:** me/r#9",
        "**Part of:** #9",
        "**Now part of one sitting:** #9 does it with the others, and #8 too.",
        "**part of:** https://github.com/me/r/issues/9",
        "**Part of:** `me/r#9`",
        "**Part of:** [me/r#9](https://github.com/me/r/issues/9)",
    ],
)
def test_a_task_that_a_sitting_does_is_left_out_of_a_batch_with_the_reason(
    tmp_path, line
):
    gh = FakeGh({"me/r#1": _issue(f"{line}\n\n{QUIET}"), "me/r#2": _issue(QUIET)})
    rows = [{"repo": "me/r", "number": n, "run": "x"} for n in (1, 2)]
    for how in (
        {"refs": ["me/r#1", "me/r#2"]},
        {"refs": [], "from_owed": True, "owed_rows": lambda: rows},
    ):
        row = _batch(gh, tmp_path, **how)
        assert [s["issue"] for s in row["steps"]] == ["me/r#2"]
        (left,) = row["skipped"]
        assert left["issue"] == "me/r#1" and "me/r#9" in left["why"]
        assert "ol runbook-issue me/r#1" in left["why"]
    # asked for by name, alone, it is planned
    row = _plan(gh, tmp_path, _reviewer(["show"]))
    assert [s["issue"] for s in row["steps"]] == ["me/r#1"]


@pytest.mark.parametrize(
    "body",
    [
        "It is part of me/r#9, in a way.",
        "```\n**Part of:** me/r#9\n```",
        "**Part of:** nothing",
        "**Part of:** nothing (it was #9)",
        "**Part of:** the release, step #9",
        "<!--\n**Part of:** #9\n-->",
        "**Part of:** me/r#1",  # itself
        "**Part of:** ME/R#1",
    ],
)
def test_what_names_no_sitting_leaves_nothing_out(tmp_path, body):
    gh = FakeGh({"me/r#1": _issue(f"{body}\n\n{QUIET}")})
    assert _batch(gh, tmp_path, ["me/r#1"])["skipped"] == []


def test_the_sitting_itself_is_planned():
    assert sitting_of("**Blocks:** me/r#2\n\n" + QUIET, repo="me/r") == ""


@pytest.mark.parametrize(
    "command, hits",
    [
        ("gh api -X PUT repos/o/r/collaborators/HER_USERNAME", ["HER_USERNAME"]),
        ("x login --user=HIS_LOGIN", ["HIS_LOGIN"]),
        ('x "to THEIR_EMAIL"', ["THEIR_EMAIL"]),
        ("v=$(gh api users/HER_USERNAME)", ["HER_USERNAME"]),
        ("gh secret set K < ~/AuthKey_XXXXXXXXXX.p8", ["AuthKey_XXXXXXXXXX"]),
        ("aws --role arn:aws:iam::XXXXXXXXXXXX:role/r", ["XXXXXXXXXXXX"]),
    ],
)
def test_a_value_nobody_filled_in_is_seen(tmp_path, command, hits):
    assert placeholder_hits(command) == hits
    body = f"**Verify:** `test -f /no/such/x`\n\n```bash\n{command}\n```\n"
    assert any(hits[0] in problem for problem in not_runnable(body))
    with pytest.raises(ValueError, match=hits[0]):
        _plan(FakeGh({"me/r#1": _issue(body)}), tmp_path, _reviewer(["show"]))


@pytest.mark.parametrize(
    "command",
    [
        "gh secret set ASC_KEY_ID -R o/r",
        'for k in APNS_KEY_ID APNS_TEAM_ID; do gh secret set "$k"; done',
        "gh api -X DELETE repos/o/r/actions/secrets/ASC_KEY_ID",
        "jq -r .CLIENT_ID f",
        "sed -i 's/OLD_NAME/NEW_NAME/' f",
        "[ -v DB_HOST ] && docker run --env=DB_HOST img",
        "git add docs/HOW_TO_NAME.md && cat BUILD_NUMBER",
        'read -r HER_NAME && x --user "$HER_NAME"',
        'HER_NAME=h; export HER_NAME; x "${HER_NAME}"',
        "x BROTHER_NAME OTHER_ID",
        "TMPDIR=/x mktemp a.XXXXXXXXXX",
        'T=/tmp/a.XXXXXXXXXX; d=$(mktemp "$T")',
        "! grep -q XXXXXXXXXX settings.py",
        "sed s/XXXXXXXX/abcd/ f",
        "x --size XXL --mask XXXX",
        "echo done  # HER_USERNAME",
    ],
)
def test_a_name_or_a_template_is_no_missing_value(command):
    assert placeholder_hits(command) == []


def test_a_text_for_the_owner_is_not_searched_for_them():
    assert placeholder_hits("Ask for HER_USERNAME", command=False) == []


@pytest.mark.parametrize(
    "piece", ["X", "a", "X-", "A_", "HER_", "HER_A ", "<!--", "**Part of:** "]
)
def test_a_long_text_is_read_in_no_time(piece):
    text, before = piece * 40_000, time.monotonic()
    placeholder_hits(f"echo {text}")
    sitting_of(text, repo="me/r")
    assert time.monotonic() - before < 5
