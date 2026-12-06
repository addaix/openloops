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
