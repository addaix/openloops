"""A batch leaves out what a sitting does, and a value nobody filled in is seen (#551)."""

from __future__ import annotations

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
        "**Part of:** me/r#1",  # itself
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
        ("x login --user HER_USERNAME", ["HER_USERNAME"]),
        ("x login --user=HER_USERNAME", ["HER_USERNAME"]),
        ("ssh ADMIN_USER@h ls", ["ADMIN_USER"]),
        ("curl 'https://h/ACCOUNT_ID/x'", ["ACCOUNT_ID"]),
        ("v=$(gh api users/HER_USERNAME)", ["HER_USERNAME"]),
        ("gh secret set K < ~/AuthKey_XXXXXXXXXX.p8", ["AuthKey_XXXXXXXXXX"]),
        ("aws --role arn:aws:iam::XXXXXXXXXXXX:role/r", ["XXXXXXXXXXXX"]),
    ],
)
def test_a_value_nobody_filled_in_is_seen(tmp_path, command, hits):
    assert placeholder_hits(command, environ={}) == hits
    body = f"**Verify:** `test -f /no/such/x`\n\n```bash\n{command}\n```\n"
    assert any(hits[0] in problem for problem in not_runnable(body))
    with pytest.raises(ValueError, match=hits[0]):
        _plan(FakeGh({"me/r#1": _issue(body)}), tmp_path, _reviewer(["show"]))


@pytest.mark.parametrize(
    "command",
    [
        "gh secret set ASC_KEY_ID -R o/r",
        "printf %s x | gh secret set ASC_ISSUER_ID -R o/r",
        "export API_URL=https://h; curl $API_URL",
        "API_URL=https://h x --flag",
        'read -r USER_NAME && x --user "$USER_NAME"',
        'read -r USER_NAME && x --user "${USER_NAME}"',
        "s=$(mktemp /tmp/sign-here.XXXXXX) && echo ok",
        "mktemp -d -t a.XXXXXXXX",
        "docker run -e ACCOUNT_ID img",
        "grep -q ACCOUNT_ID settings.py",
        "python - <<'PY'\nfrom a import BODY_SCHEMA_URL, KEY_ID\nPY",
        "python -c 'from a import KEY_ID'",
        "echo done  # HER_USERNAME",
        "gh issue view 1 -R o/README",
        "x --size XXL",
    ],
)
def test_a_name_or_a_template_is_no_missing_value(command):
    assert placeholder_hits(command, environ={}) == []


def test_a_name_that_is_set_is_no_missing_value(monkeypatch):
    command = "x login --user HER_USERNAME"
    assert placeholder_hits(command, environ={"HER_USERNAME": "h"}) == []
    monkeypatch.setenv("HER_USERNAME", "h")
    assert placeholder_hits(command) == []


def test_a_command_that_nests_too_deep_is_read_no_further():
    assert placeholder_hits("x=" + "$(echo " * 600 + ")" * 600) == []


def test_a_name_in_a_here_documents_command_is_no_word_of_the_block():
    from openloops.shell_words import commands_in

    read = commands_in("cat <<EOF > f\n$(a b)\nEOF\nc d")
    assert read == [["cat", "f"], ["c", "d"]]
