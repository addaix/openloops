"""The task body's fields and the labels they give (ADR-015 §7). Every item is invented."""

from __future__ import annotations

import pytest

from openloops.task_body import LABELS, TaskBody, labels_of, parse_task_body

FULL = """**Ask:** Choose the retry window

**Options:**
- 30 seconds
- 5 minutes

**Recommendation:** 30 seconds, because the queue drains in 20.

**Default if no answer:** 30 seconds

**Confidence:** High, the logs agree.

**Impact:** reversible

**Command:**
```bash
echo hi
```

**Risk:** none

**Browser prompt:**
```
Open the settings page and read me the retry field.
```

**Verify:** `true`

**Evidence:** https://example.com/x

**Blocks:** Nothing
"""


def test_a_body_written_from_the_template_parses_field_by_field():
    r = parse_task_body(FULL)
    assert r.ask == "Choose the retry window"
    assert r.options == ["30 seconds", "5 minutes"]
    assert r.recommendation.startswith("30 seconds, because")
    assert (r.default, r.confidence, r.impact) == ("30 seconds", "high", "reversible")
    assert (r.command, r.risk) == ("echo hi", "none")
    assert r.browser_prompt == "Open the settings page and read me the retry field."
    assert (r.verify, r.evidence, r.blocks) == (
        "`true`",
        "https://example.com/x",
        "Nothing",
    )


def test_an_older_body_with_none_of_the_new_fields_parses_with_them_empty():
    r = parse_task_body("**Ask:** Add the key\n\n**Verify:** `gh secret list`\n")
    assert r == TaskBody(ask="Add the key", verify="`gh secret list`")
    assert parse_task_body("") == parse_task_body(None) == TaskBody()


def test_a_field_inside_a_code_block_is_not_a_field():
    body = "**Ask:** x\n```\n**Impact:** irreversible\n```\n"
    assert parse_task_body(body).impact == ""


def test_confidence_and_impact_keep_only_their_ordinal_word():
    r = parse_task_body("**Confidence:** certain\n**Impact:** Costly, maybe")
    assert (r.confidence, r.impact) == ("", "costly")


def test_a_command_may_be_inline_and_one_option_line_is_one_option():
    r = parse_task_body("**Command:** `ls -la`\n**Options:** just this one")
    assert (r.command, r.options) == ("ls -la", ["just this one"])


@pytest.mark.parametrize(
    "record, expected",
    [
        (TaskBody(options=["a", "b"]), ("do/decide",)),
        (TaskBody(recommendation="a"), ("do/decide",)),
        (TaskBody(command="ls"), ("do/run",)),
        (TaskBody(command="npm publish"), ("do/hands",)),
        (TaskBody(browser_prompt="open it"), ("do/browse",)),
        (TaskBody(ask="Paste the API key into the repo"), ("needs/secret",)),
        (TaskBody(command="gh secret set X"), ("do/hands", "needs/secret")),
        (TaskBody(ask="Subscribe to the paid plan"), ("needs/money",)),
        (TaskBody(impact="irreversible"), ("irreversible",)),
        (TaskBody(command="rm -rf ~/x"), ("do/run", "irreversible")),
        (TaskBody(), ()),
    ],
)
def test_each_label_follows_from_its_fields(record, expected):
    assert labels_of(record) == expected


def test_labels_are_total_deterministic_and_in_one_order():
    labels = labels_of(parse_task_body(FULL))
    assert labels == ("do/decide", "do/run", "do/browse")
    assert labels == labels_of(parse_task_body(FULL))
    assert all(label in LABELS for label in labels)
    assert list(labels) == [lab for lab in LABELS if lab in labels]
    everything = TaskBody(
        ask="pay for it",
        command="gh secret set X",
        impact="irreversible",
        options=["a"],
        browser_prompt="b",
    )
    assert set(labels_of(everything)) >= {
        "do/decide",
        "do/browse",
        "needs/secret",
        "needs/money",
        "irreversible",
    }


def test_a_template_shaped_body_gets_its_command_labels_from_the_shell_block():
    body = (
        "**Ask:** set the secret\n\n```bash\ngh secret set PYPI_TOKEN --repo a/b\n```\n"
    )
    rec = parse_task_body(body)
    assert rec.command == "gh secret set PYPI_TOKEN --repo a/b"
    assert "needs/secret" in labels_of(rec) and (
        "do/run" in labels_of(rec) or "do/hands" in labels_of(rec)
    )


def test_a_crlf_body_reads_as_an_lf_one_and_a_fence_still_masks_fields():
    body = "**Ask:** real\r\n```\r\n**Impact:** irreversible\r\n```\r\n"
    rec = parse_task_body(body)
    assert rec.impact == "" and "\r" not in rec.ask and rec.ask.startswith("real")
    cmd = parse_task_body("**Command:**\r\n```bash\r\necho hi\r\n```\r\n").command
    assert cmd == "echo hi" and "\r" not in cmd


@pytest.mark.parametrize(
    "stated, read",
    [
        ("2027-01-15", "2027-01-15"),
        ("`2027-01-15`, the offer ends", "2027-01-15"),
        ("before **2027-01-15**", "2027-01-15"),
        ("2027-01-15T09:00:00Z", "2027-01-15"),
        ("2027-02-30", ""),
        ("2027-01-150", ""),
        ("15/01/2027", ""),
        ("not before 2027-01-15", ""),
        ("next week", ""),
        ("", ""),
    ],
)
def test_the_due_line_gives_a_date_or_nothing(stated, read):
    from openloops.task_lint import check_task

    body = f"**Ask:** Sign it.\r\n**Due:** {stated}\r\n**Verify:** `test -f x`\r\n"
    record = parse_task_body(body)
    assert (record.due, record.ask) == (read, "Sign it.")
    unreadable = "due-unreadable" in [f.code for f in check_task(body)]
    assert unreadable is (not read)


def test_a_due_line_in_an_example_or_a_sentence_is_none():
    for body in ("```\n**Due:** 2027-01-15\n```", "It is **Due:** 2027-01-15."):
        assert parse_task_body(body).due == ""


def test_a_due_line_never_cuts_the_field_it_stands_in_short():
    body = (
        "**Ask:** Renew the domain?\n**Due:** 2027-01-15\n\nYou will pay 40 euros.\n"
        "**Options:**\n- yes\n**Due:** 2027-01-15\n- no\n**Recommendation:** yes"
    )
    record = parse_task_body(body)
    bare = parse_task_body(body.replace("**Due:** 2027-01-15\n", ""))
    assert record.due == "2027-01-15" and record.options == ["yes", "no"]
    assert record.ask == bare.ask and "40 euros" in record.ask
    assert labels_of(record) == labels_of(bare) and "needs/money" in labels_of(bare)


@pytest.mark.parametrize(
    "body, due, code",
    [
        ("**Due:**\n\n2026-12-01 is when it broke.", "", "due-unreadable"),
        ("**Due:** 2026-12-01, now 2027-01-15", "2026-12-01", "due-ambiguous"),
        ("**Due:** 2026-12-01\n**Due:** 2027-01-15", "2026-12-01", "due-ambiguous"),
        ("**Due:** 2027-01-15 (told 2027-01-15)", "2027-01-15", None),
        ("<!--\n**Due:** 2027-01-15\n-->\nx", "", None),
        ("<!-- **Due:** a\n**Due:** 2027-01-15", "", None),
        ("**Due**: 2027-01-15", "", "due-unreadable"),
        ("- **Due:** 2027-01-15", "", "due-unreadable"),
        ("> **Due:** 2027-01-15", "", "due-unreadable"),
        ("- Deadline: 15 January", "", "due-unreadable"),
        ("Deadline: Friday, Jan 15th", "", "due-unreadable"),
        ("Due: 15/1/2027 <!-- x -->", "", "due-unreadable"),
        ("**Due** 2027-01-15", "", "due-unreadable"),
        ("**Due by 2027-01-15**", "", "due-unreadable"),
        ("**Due :** 2027-01-15", "", "due-unreadable"),
        ("- [ ] Due: 2027-01-15", "", "due-unreadable"),
        ("## Due: 2027-01-15", "", "due-unreadable"),
        ("- Deadline: none; the study is valid to 2027-03-18.", "", None),
        ("- **Deadline**: none is confirmed, the earliest is 2027-06-22", "", None),
        ("Due: 3 invoices failed, see #45", "", None),
        ("Due: #45 landed first", "", None),
        ("    due: 2027-01-15", "", None),
        ("**Due:** 2027-01-15 <!-- was 2026-12-01 -->", "2027-01-15", None),
        ("**Due date:** 2027-01-15", "", "due-unreadable"),
        ("Deadline: none", "", None),
        ("It was due: 3 of them failed", "", None),
    ],
)
def test_a_deadline_that_is_not_read_or_not_sure_is_said(body, due, code):
    from openloops.task_lint import check_task

    body = f"**Ask:** x\n\n{body}\n\n**Verify:** `test -f x`"
    assert parse_task_body(body).due == due
    codes = [f.code for f in check_task(body) if f.code.startswith("due")]
    assert codes == ([code] if code else [])


@pytest.mark.parametrize(
    "unit",
    [
        "*",
        "_*",
        "`",
        " ",
        "by ",
        "<!--",
        "- ",
        "due:",
        "\n**Due:** ",
        "1/",
        "- 1. ",
        "[ ] ",
        "jan 1",
    ],
)
def test_a_long_due_line_is_read_in_a_moment(unit):
    import time

    from openloops.task_lint import check_task

    for start in ("**Due:** ", "Deadline: ", ""):
        body = start + unit * (65_000 // len(unit))
        began = time.perf_counter()
        parse_task_body(body), check_task(body)
        assert time.perf_counter() - began < 5
