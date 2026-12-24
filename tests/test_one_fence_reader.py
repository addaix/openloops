"""#495: one reader of code fences. What GitHub shows as code is code for every reader here,
and what it shows as text is text: a command is offered only from a block a reader sees as
one, and a field is read only where it is not quoted.
"""

from __future__ import annotations

import time

import pytest

from openloops.browser_text import fence_mask, fenced_blocks, prose_lines
from openloops.obligations import (
    _without_quoted_code,
    command_blocks,
    has_run_line,
    parse_verify,
    run_line_text,
    untagged_command_fences,
)
from openloops.task_body import parse_task_body
from openloops.task_lint import check_task


@pytest.mark.parametrize(
    "body, blocks",
    [
        ("```bash\nls\n```", ["ls"]),
        ("```bash\nls\n  ```\nThen this:\n```bash\npwd\n```", ["ls", "pwd"]),
        ("```bash\nls\n`````\nthen\n```\nout\n```", ["ls"]),
        ("   ```bash\n   ls\n   ```", ["ls"]),
        ("1. do\n\n   ```bash\n   ls\n```\nx", ["ls"]),
        ("```bash setup.sh```\nThen reboot it.\n```\nx\n```", []),
        ("```npm install```\n```bash\nls\n```", ["ls"]),
        ("~~~sh\necho '```'\n~~~", ["echo '```'"]),
        ("````\n```bash\nrm x\n```\n````", []),
        ("> ```bash\n> rm x\n> ```", []),
        ("- ```bash\n  rm x\n  ```\n\n```bash\nls\n```", ["ls"]),
        ("```bash\nrm x", []),
        ("```bash\n\n```", []),
        ("<details open>\n```bash\nrm x\n```\n</details>", []),
        (
            "<details>\n<details>\nx\n</details>\n```bash\nrm x\n```\n</details>",
            [],
        ),
        ("```text\n<details>\n```\n```bash\nls\n```\n</details>", ["ls"]),
        ("```bash\r\nls\r\n```\r\n", ["ls"]),
        # folded on GitHub, whatever closes the section or does not
        ("<details>\n\n```bash\nrm x\n```\n\n```\nlog\n\n</details>", []),
        ("<details>\n<details>\n\n```bash\nrm x\n```\n\n</details>", []),
        (
            "Use a <details> tag.\n\n<details>\n\n```bash\nrm x\n```\n\n</details>",
            [],
        ),
        # another space after a fence closes nothing
        ("```bash\necho a\n```\u00a0\nrm b\n```", ["echo a\n```\u00a0\nrm b"]),
        # four columns in: code of its own outside a list, a block inside one
        ("Type this:\n\n    ```\n\n```bash\nls\n```", ["ls"]),
        ("1. do\n\n    ```bash\n    ls\n    ```", ["ls"]),
        ("1. do\n\nThen:\n\n    ```bash\n    ls\n    ```", []),
    ],
)
def test_a_command_is_what_a_block_shows_as_one(body, blocks):
    assert command_blocks(body) == blocks
    assert parse_task_body(body).command == (blocks[0] if blocks else "")


@pytest.mark.parametrize(
    "before, command",
    [
        ("```\n**Verify:** `quoted`\n```", "ls /x"),
        ("```\n**Verify:** `quoted`\n`````", "ls /x"),
        ("> ```\n> **Verify:** `quoted`\n> ```", "ls /x"),
        ("> ```\n> **Verify:** `quoted`", "ls /x"),
        ("- ```\n  **Verify:** `quoted`\n  ```", "ls /x"),
        ("```npm login``` first", "ls /x"),
        ("```\nnever closed", None),
        ("```\n```\u00a0\n**Verify:** `quoted`\n```", "ls /x"),
        ("```\n```\x0c\n**Verify:** `quoted`\n```", "ls /x"),
        ("Type this line:\n\n    ```", "ls /x"),
        ("1.\n    ```\n   **Verify:** `quoted`\n    ```", "ls /x"),
        ("-\n    ```\n  **Verify:** `quoted`\n    ```", "ls /x"),
    ],
)
def test_a_quoted_field_is_not_the_field(before, command):
    body = f"{before}\n\n**Verify:** `ls /x`\n**Impact:** costly\n"
    assert (parse_verify(body)[0] or None) == command
    assert parse_task_body(body).impact == ("costly" if command else "")
    assert len(_without_quoted_code(body).split("\n")) == len(body.split("\n"))


@pytest.mark.parametrize("quote", ["> {}", "- {}"])
def test_a_quoted_block_is_not_the_command_field_s(quote):
    first, *rest = "```bash\nrm x\n```".split("\n")
    more = [("> " if quote[0] == ">" else "  ") + ln for ln in rest]
    body = "**Command:**\n\n" + "\n".join([quote.format(first), *more])
    assert parse_task_body(body).command == "" and command_blocks(body) == []


def test_a_command_may_write_a_fence():
    code = "cat > x.md <<'EOF'\n```\nls\n```\nEOF"
    body = f"**Command:**\n~~~bash\n{code}\n~~~\n"
    assert parse_task_body(body).command == code and command_blocks(body) == [code]


def test_a_line_of_inline_code_hides_no_missing_run_line():
    body = "```npm install```\n\n```bash\nls\n```\n\n**Verify:** `test -f x`"
    codes = [f.code for f in check_task(body, ref="a/b#1")]
    assert codes == ["run-line-missing"]
    assert untagged_command_fences("```npm i```\n```\ncd ~ && ls\n```") == [1]


def test_the_run_section_is_read_with_the_same_fences():
    text = run_line_text("a/b#1")
    assert has_run_line(text, "a/b#1")
    assert has_run_line(text.replace("page\n```", "page\n````"), "a/b#1")
    other = text.replace("page\n```", "page\nrm x\n```")
    assert not has_run_line(other, "a/b#1")


def test_a_block_ends_with_the_quote_or_the_list_item_it_is_in():
    lines = ["> ```", "> a", "b", "- ```", "  c", "", "  d", "e", "* > ```", "f"]
    assert [(b.start, b.stop, b.end) for b in fenced_blocks(lines)] == [
        (0, 2, None),
        (3, 7, None),
    ]
    assert fence_mask(lines) == [True, True, False] + [True] * 4 + [False] * 3
    assert [ln for _, ln in prose_lines("\n".join(lines))] == ["b", "e", "* > ```", "f"]


UNITS = "` ~ ```\n ~~~\n ```a\n <details> </details> <details\n >```\n -```\n > ```x`".split(
    " "
)


@pytest.mark.parametrize(
    "unit", [*UNITS, "- ", "> ", "<details ", "```bash\nls\n```\n"]
)
@pytest.mark.parametrize("tail", ["", "x`\n```\n"])
def test_every_reader_takes_linear_time(unit, tail):
    body = (unit * 65_000)[:65_000] + tail
    for read in (command_blocks, _without_quoted_code, untagged_command_fences):
        began = time.perf_counter()
        read(body)
        assert time.perf_counter() - began < 2, read.__name__
