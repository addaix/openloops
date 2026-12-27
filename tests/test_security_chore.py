"""A security chore asked of a person carries its expected cost (ADR-024): which asks are
one, what settles the finding, and that it never stops a filing. Every body is synthetic."""

import time

import pytest

from openloops import skills
from openloops.__main__ import main
from openloops.security_chore import (
    COST_LINES,
    chore_of,
    missing_lines,
    without_cost_lines,
)
from openloops.task_body import parse_task_body
from openloops.task_lint import check_task, repair_task

CODE = "expected-cost-missing"
VERIFY = "**Verify:** `test -f /nonexistent`\n"
ASK = "**Ask:** Rotate the `WIDGET_API_KEY` of the hobby dashboard.\n\n"
FOUR = (
    "**Expected cost:** (estimates)\n"
    "- **Chance in a year:** about 2 %: two people can read the log\n"
    "- **Worst loss:** 30 a month, the provider's limit\n"
    "- **Noticed:** the same day, by mail\n"
    "- **Now or later:** 5 minutes now, the same 5 if it happens\n\n"
)


def found(body):
    return [f for f in check_task(body) if f.code == CODE]


@pytest.mark.parametrize(
    "ask",
    [
        "Rotate the `WIDGET_API_KEY` secret",
        "Decide whether to rotate the deploy key",
        "Approve the key rotation",
        "Regenerate the registry token at the provider",
        "Rotate the leaked value of the release job",
        "Make a new key, put it in the env file, and revoke the old one",
        "Revoke the app's access to the calendar",
        "Purge the old commits from the history",
        "Ask support to purge pull request 7's refs",
        "Harden the ssh settings of the build host",
        "Create a new key pair and remove the old public key",
        "Roll the signing key",
        "Reissue the client certificate",
        "Scrub the transcripts",
        "Replace the old password",
        "Delete the leaked `WIDGET_API_KEY`",
        "Remove the exposed certs",
        "Delete the compromised cookie",
        "Rotate `DEPLOY_PAT`",
        "Rotate the exposed value",
        "Rotate the compromised value",
        "Do the hardening of the build host",
        "Purge the leaked file",
        "Purge the personal data from the index",
        "Purge the private and the sensitive rows",
        "Rotate, once the release of this week is out of the door, the signing key",
        "Decide whether or not to rotate the key",
        "Why not revoke the token",
        "Do not rotate the key today; rotate the key on Monday",
    ],
)
def test_each_security_chore_is_reported(ask):
    (f,) = found(f"**Ask:** {ask}.\n\n{VERIFY}")
    assert (f.level, f.repair) == ("warning", "author")
    assert all(label in f.message for label in COST_LINES)
    assert "none: <reason>" in f.message  # the one line that answers a false alarm


@pytest.mark.parametrize(
    "ask",
    [
        "Rotate the picture by 90 degrees",
        "Purge the CDN after the deploy",
        "Do the owner's steps after the runner hardening",
        "Set the `WIDGET_API_KEY` secret on the release repository",
        "Create an API key and paste it when asked",
        "Merge the change; do not rotate the key",
        "Set a spending limit instead of rotating the key",
        "Open https://example.com/keys/revoke and read what it says",
        "Remove the old page about tokens",
        "Remove the old cookie banner",
        "Roll out the new key page",
        "Rotate the model with the arrow keys",
        "Regenerate the token usage report",
        "Test the revoke button",
        "Never rotate the key",
        "Don't rotate the key",
        "There is no need to rotate the key",
        "Move the site without rotating the key",
        "Set an alert rather than rotate the key",
        "Approve; we won't rotate the key",
        "Approve (no key rotation)",
        "**Source:** revoke the token, said the vendor",
    ],
)
def test_other_asks_are_not(ask):
    assert not found(f"**Ask:** {ask}.\n\n{VERIFY}")


def test_a_step_in_a_list_counts_and_a_done_or_an_agents_step_does_not():
    head = "**Ask:** Finish the clean-up.\n\n"
    assert found(f"{head}1. Open the console.\n2. Revoke the old grant.\n\n{VERIFY}")
    assert not found(f"{head}- [x] Revoke the old grant.\n- [ ] Read it.\n\n{VERIFY}")
    assert not found(f"{head}- The agent will revoke the old grant.\n\n{VERIFY}")
    assert not found(f"{head}## History\n\n- Revoke the old grant.\n\n{VERIFY}")
    assert not found(f"{head}```text\n- Revoke the old grant.\n```\n\n{VERIFY}")


def test_the_four_lines_settle_it_in_any_of_their_shapes():
    table = "| | |\n|---|---|\n" + "".join(f"| **{x}** | no |\n" for x in COST_LINES)
    after = "".join(f"- **{x}** (estimate): low\n" for x in COST_LINES)
    plain = "".join(f"{x} (estimate): low\n" for x in COST_LINES)
    numbered = "".join(f"{n}. **{x}:** no\n" for n, x in enumerate(COST_LINES, 1))
    below = "".join(f"**{x}:**\nlow\n\n" for x in COST_LINES)
    address = "".join(f"- **{x}:** <https://example.com/a>\n" for x in COST_LINES)
    shapes = (
        FOUR,
        FOUR.replace("- **", "**"),
        table,
        plain,
        after,
        numbered,
        below,
        address,
    )
    for lines in shapes:
        assert not found(ASK + lines + "\n" + VERIFY), lines


def test_a_line_left_out_or_left_as_the_template_is_named():
    (f,) = found(ASK + FOUR.replace("- **Noticed:** the same day, by mail\n", ""))
    assert "missing: Noticed (" in f.message
    template = "".join(f"- **{label}:** <how much>\n" for label in COST_LINES)
    assert missing_lines(template) == COST_LINES
    assert missing_lines(f"```text\n{FOUR}```\n<!--\n{FOUR}-->\n") == COST_LINES


@pytest.mark.parametrize(
    "said", ["none: it expires on 3 March", "None : no key here", "none — it expires"]
)
def test_one_line_answers_a_false_alarm(said):
    assert not found(f"{ASK}**Expected cost:** {said}\n\n{VERIFY}")


@pytest.mark.parametrize("said", ["none", "none:", "none: <reason>", "low"])
def test_an_answer_with_no_reason_does_not(said):
    assert found(f"{ASK}**Expected cost:** {said}\n\n{VERIFY}")


def _file(folder, text):
    path = folder / "body.md"
    path.write_text(text, encoding="utf-8")
    return path


def test_it_never_refuses_a_filing_and_nothing_repairs_it(tmp_path, capsys):
    assert CODE in [f.code for f in check_task(ASK + VERIFY)]
    assert not main(["task-lint", "--body-file", str(_file(tmp_path, ASK + VERIFY))])
    assert CODE in capsys.readouterr().out
    repaired = repair_task(ASK + VERIFY, "me/r#1")
    assert CODE in repaired.left and CODE not in repaired.applied


def test_the_field_is_read_and_is_no_part_of_the_one_before_it():
    record = parse_task_body(f"{ASK}**Blocks:** Nothing\n\n{FOUR}{VERIFY}")
    assert record.blocks == "Nothing"
    assert record.expected_cost.startswith("(estimates)")
    assert "Now or later" in record.expected_cost


def test_the_filing_rules_name_the_four_lines_as_the_lint_reads_them():
    rules = skills.skills_dir() / "openloops-needs-human" / "SKILL.md"
    text = rules.read_text(encoding="utf-8")
    assert CODE in text and "`**Expected cost:** none: <reason>`" in text
    assert all(f"- **{label}:** <" in text for label in COST_LINES)


@pytest.mark.parametrize("label", COST_LINES)
def test_a_cost_line_is_never_read_as_a_step(label):
    """What a line names (a billing page, a command) asks nobody to go there or run it."""
    said = "log in to https://console.cloud.google.com/billing and run `make rotate`"
    lines = "".join(f"- **{x}:** {said if x == label else 'low'}\n" for x in COST_LINES)
    body = f"{ASK}{lines}\n{VERIFY}"
    assert check_task(body) == ()
    assert "Browser prompt" not in repair_task(body, "me/r#1").body
    step = "1. Go to https://dash.cloudflare.com/profile and click Save\n\n"
    drafted = repair_task(ASK + step + lines + "\n" + VERIFY, "me/r#1").body
    assert "Start at: https://dash.cloudflare.com/profile" in drafted
    assert drafted.count("billing") == 1  # the line itself, not a step of the prompt


STEP = "go to https://dash.cloudflare.com/profile and click Save"


@pytest.mark.parametrize(
    "line, code",
    [
        (f"- Noticed that alerts are off: {STEP}", "browser-prompt-missing"),
        (f"2. Now or later (10 minutes): {STEP}", "browser-prompt-missing"),
        (f"- Noticed: {STEP}", "browser-prompt-missing"),
        ("- Noticed on the box that it is off: run `make fix`", "command-inline"),
        ("- Noticed the leak: revoke the old token", CODE),
    ],
)
def test_a_step_that_only_starts_like_a_cost_line_stays_a_step(line, code):
    body = f"**Ask:** Finish the clean-up.\n\n{line}\n\n{VERIFY}"
    assert code in [f.code for f in check_task(body)]
    # ... and beside a block of cost lines, before or after it
    for text in (f"{line}\n\n{FOUR}", f"{FOUR}{line}\n\n"):
        found = [f.code for f in check_task(f"**Ask:** Finish.\n\n{text}{VERIFY}")]
        assert code in found or code == CODE


NONE = "**Expected cost:** none: it expires\n"
A, B, C, D = (f"- **{label}:** low" for label in COST_LINES)


@pytest.mark.parametrize(
    "body, left",
    [
        ([A, B, C, D, "- x"], ["", "", "", "", "- x"]),
        ([A, B, C, "- x"], ["", "", "", "- x"]),  # three are enough
        ([A, B, "- x"], [A, B, "- x"]),  # two are not
        ([NONE.strip(), "- x"], ["", "- x"]),  # the field alone is
        ([A, B, "", "|---|---|", C], ["", "", "", "|---|---|", ""]),
        ([A, B, "prose", C], [A, B, "prose", C]),  # prose ends it
        ([A, "  the rest of it", B, C], ["", "  the rest of it", "", ""]),
        ([A, B, C, "", "  1. x"], ["", "", "", "", "  1. x"]),
        ([A, B, C, "  ```text", "x", "```"], ["", "", "", "  ```text", "x", "```"]),
        ([C, "**Expected cost:** (estimates)", A], [C, "", ""]),
        ([A, B, C, C], ["", "", "", C]),  # each label once
        ([A, B, C + "</details>"], ["", "", "</details>"]),
        (["- **Noticed that** x: low", A, B], ["- **Noticed that** x: low", A, B]),
    ],
)
def test_only_the_lines_of_a_block_are_emptied(body, left):
    assert without_cost_lines("\n".join(body)).split("\n") == left


@pytest.mark.parametrize(
    "body",
    [
        f"**Ask:** Finish.\n\n{FOUR}  1. Now {STEP}\n",
        f"**Ask:** Finish.\n\n{NONE}\n  1. Now {STEP}\n",
        f"**Ask:** Finish.\n\n1. Rotate the key.\n   {NONE}   - Now {STEP}\n",
        f"  **Ask:** Finish.\n\n  {NONE}\n  - Now {STEP}\n",
    ],
)
def test_an_indented_step_after_the_block_is_still_read(body):
    assert "browser-prompt-missing" in [
        f.code for f in check_task(body + "\n" + VERIFY)
    ]


def test_a_drafted_prompt_keeps_a_step_that_starts_like_a_cost_line():
    steps = f"1. Now {STEP}\n2. Now or later (10 minutes): click the Save button\n\n"
    drafted = repair_task(f"**Ask:** Finish.\n\n{steps}{VERIFY}", "me/r#1").body
    assert drafted.count("click the Save button") == 2


def test_a_folded_blocks_end_is_kept():
    lines = FOUR.rstrip("\n") + "</details>\n\n"
    body = f"**Ask:** Finish.\n\n<details>\n{lines}1. Now {STEP}\n\n{VERIFY}"
    assert "browser-prompt-missing" in [f.code for f in check_task(body)]


@pytest.mark.parametrize(
    "start, unit",
    [("", u) for u in ("rotate ", "rotate the ", "a.b", "key ", "- **", "<", "a-")]
    + [("", "never revoke "), ("", "delete the old "), ("", "revoke no need to ")]
    + [
        ("Worst loss: ", "<"),
        ("Worst loss: ", "< "),
        ("**Expected cost:** none: ", "<"),
    ]
    + [("", "Worst loss\n"), ("delete the old ", "a-")],
)
def test_a_long_body_takes_linear_time(start, unit):
    line = start + unit * (60_000 // len(unit))
    start = time.perf_counter()
    chore_of(line)
    missing_lines(line)
    without_cost_lines(line)
    assert time.perf_counter() - start < 5
