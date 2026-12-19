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
    assert fixed.startswith(obligations.run_line_text(REF))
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


def test_a_run_line_for_another_issue_is_replaced_not_kept():
    copied = with_run_line(LOST, "acme/widget#8")
    fixed = with_run_line(copied, REF)
    assert has_run_line(fixed, REF) and not has_run_line(fixed, "acme/widget#8")
    assert fixed.count("**Run it:**") == 1


@pytest.mark.parametrize(
    "where",
    [
        "Do not use ol runbook-issue acme/widget#7 for this.\n\n",  # prose
        "<details>\n**Run it:** `cd ~ && ol runbook-issue acme/widget#7`\n</details>\n\n",
        "```text\n**Run it:** `cd ~ && ol runbook-issue acme/widget#7`\n```\n\n",
    ],
)
def test_a_mention_out_of_sight_is_not_the_run_line(where):
    assert run_line_missing(where + LOST, REF)


def test_a_crlf_body_is_repaired_with_one_kind_of_line_end():
    fixed = with_run_line(LOST.replace("\n", "\r\n"), REF)
    assert "\r" not in fixed and not run_line_missing(fixed, REF)


def test_ol_owed_prints_the_flag(monkeypatch):
    from openloops.__main__ import _owed_report

    row = {"state": "open", "age_days": 3, "repo": "acme/widget", "number": 7,
           "title": "Set the secret", "run_line_missing": True,
           "predicate": "", "evidence": ""}  # fmt: skip
    report = {"listed": True, "rows": [row], "checked": True, "truncated": False,
              "owners": ["acme"], "counts": {"open": 1, "discharged": 0, "unknown": 0,
              "with_predicate": 1, "total": 1}}  # fmt: skip
    assert "ol run-line-fix acme/widget#7" in _owed_report(report)


def test_a_board_refresh_reads_the_flag_afresh_both_ways():
    from openloops.board_refresh import merge_refresh

    url = "https://github.com/acme/widget/issues/7"
    live = [{"id": REF, "title": "t", "url": url, "run_line_missing": False}]
    lost = [{"id": REF, "title": "t", "url": url, "body": LOST}]
    records, _, _ = merge_refresh(live, lost)
    assert records[0]["run_line_missing"] is True
    back = [{**lost[0], "body": with_run_line(LOST, REF)}]
    records, _, _ = merge_refresh(records, back)
    assert records[0]["run_line_missing"] is False


def test_the_cli_says_a_closed_issue_has_nothing_to_fix(monkeypatch, capsys):
    from openloops import __main__ as cli

    monkeypatch.setattr(
        cli.tools, "run_line_fix",
        lambda ref: {"ref": REF, "state": "closed", "missing": True, "body": "x"},
    )  # fmt: skip
    with pytest.raises(SystemExit) as exit_:
        cli.run_line_fix(REF)
    assert exit_.value.code == 1 and "closed" in capsys.readouterr().err


def test_the_command_is_alone_in_a_block_that_is_never_a_step():
    """The owner copies the command in one tap; `ol runbook-issue` never runs it as a step."""
    fixed = with_run_line(LOST, REF)
    assert f"```text\ncd ~ && ol runbook-issue {REF} --page\n```" in fixed
    assert all(
        "runbook-issue" not in block for block in obligations.command_blocks(fixed)
    )
    assert obligations.command_blocks(fixed) == obligations.command_blocks(LOST)


def test_the_old_inline_line_still_counts_and_the_lint_offers_to_move_it():
    from openloops.task_lint import check_task, repair_task

    old = (
        f"**Run it:** `cd ~ && ol runbook-issue {REF}` (checks...). Or paste the command below.\n\n"
        + LOST
    )
    assert has_run_line(old, REF) and obligations.run_line_inline(old)
    assert "run-line-inline" in {f.code for f in check_task(old, ref=REF)}
    r = repair_task(old, REF)
    assert r.applied == ("run-line-inline",) and r.body == with_run_line(LOST, REF)
    assert not obligations.run_line_inline(r.body)
    from openloops import closer

    assert closer._additive(old, r.body) == ""


def test_a_run_section_inside_details_or_a_shell_fence_is_not_the_line():
    folded = "<details>\n" + obligations.run_line_text(REF) + "\n</details>\n" + LOST
    assert not has_run_line(folded, REF)
    fenced = "```bash\n**Run it:** x\n```\n"
    assert obligations.run_sections(fenced) == []
