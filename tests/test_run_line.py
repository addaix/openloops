"""#299: a manual task whose body lost its ``**Run it:**`` line is flagged, and given back."""

import pytest

from openloops import obligations, tools
from openloops.obligations import has_run_line, run_line_missing, with_run_line

REF = "acme/widget#7"
LOST = "**Ask:** set the secret\n\n```bash\ngh secret set X\n```\n\n**Verify:** `gh secret list | grep -q X`\n"


def test_a_body_with_a_command_and_a_check_but_no_run_line_is_flagged():
    assert run_line_missing(LOST, REF)
    assert not run_line_missing(with_run_line(LOST, REF), REF)
    assert not run_line_missing(
        "**Ask:** click Save\n\n**Verify:** `true`", REF
    )  # no command
    assert not run_line_missing(
        "```bash\nls\n```", REF
    )  # no check: nothing to close it
    other = with_run_line(
        LOST, "acme/widget#8"
    )  # a line for another issue does not count
    assert run_line_missing(other, REF)


def test_the_repair_puts_the_line_first_and_is_idempotent():
    fixed = with_run_line(LOST, REF)
    assert fixed.splitlines()[0].startswith(
        f"**Run it:** `cd ~ && ol runbook-issue {REF}`"
    )
    assert fixed.endswith(LOST) and with_run_line(fixed, REF) == fixed
    assert has_run_line(
        fixed.upper().replace("OL RUNBOOK-ISSUE", "ol runbook-issue"), REF
    )


def _issue(body, n=7):
    return {"number": n, "title": "t", "url": f"https://github.com/acme/widget/issues/{n}",
            "createdAt": "2026-12-01T00:00:00Z", "body": body, "labels": [{"name": "manual-task"}],
            "repository": {"nameWithOwner": "acme/widget"}}  # fmt: skip


def test_owed_and_lint_flag_it():
    out = obligations.owed(verify=False, owners=["acme"], trusted_owners=["acme"],
                           issues_source=lambda **kw: [_issue(LOST), _issue(with_run_line(LOST, "acme/widget#8"), 8)])  # fmt: skip
    flags = {r["number"]: r["run_line_missing"] for r in out["rows"]}
    assert flags == {7: True, 8: False}
    assert any("Run it" in p for p in obligations.lint_task(LOST))
    assert not any(
        "Run it" in p for p in obligations.lint_task(with_run_line(LOST, REF))
    )


def test_run_line_fix_gives_the_body_back_and_writes_nothing():
    calls = []

    def source(ref):
        calls.append(ref)
        return {"body": LOST, "state": "OPEN"}

    out = tools.run_line_fix("acme/widget#7", issue_source=source)
    assert out["missing"] and out["changed"] and out["body"] == with_run_line(LOST, REF)
    again = tools.run_line_fix(
        "acme/widget#7", issue_source=lambda ref: {"body": out["body"]}
    )
    assert (
        not again["missing"] and not again["changed"] and again["body"] == out["body"]
    )
    assert calls == [REF]


def test_the_board_card_says_the_body_lost_its_run_line():
    from openloops.tasks import heuristic_classify

    cand = {"url": "https://github.com/acme/widget/issues/7", "title": "Set the secret",
            "body": LOST, "labels": ["manual-task"]}  # fmt: skip
    assert heuristic_classify(cand)["run_line_missing"] is True
    cand["body"] = with_run_line(LOST, REF)
    assert heuristic_classify(cand)["run_line_missing"] is False


@pytest.mark.parametrize("body", ["", "no command at all"])
def test_nothing_to_fix_is_said_plainly(body):
    out = tools.run_line_fix(REF, issue_source=lambda ref: {"body": body})
    assert not out["missing"] and out["body"] == body
