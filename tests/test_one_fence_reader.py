"""#495: one reader of code fences. What GitHub shows as code is code for every reader here,
and what it shows as text is text: a command is offered only from a block a reader sees as
one, and a field is read only where it is not quoted.
"""

from __future__ import annotations

import time

import pytest

from openloops.browser_text import fence_mask, fenced_blocks, folded_mask, prose_lines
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


BLOCK = "\n\n```bash\nls\n```"


@pytest.mark.parametrize(
    "before",
    [
        "Write ``<details>`` or ```</details> <details>``` here.",
        "Write \\<details> here.",
        "<!-- <details> -->",
        "<!--\n<details>\n\n-->",
        "Text <!-- a <details> --> b",
        "Text:\n\n    <details>",
        "> <details>\n> a",
        "- <details>\n  a",
        "1. a\n   - b\n\n     <details>",
        "<details>\n\na\n\n> </details>",
        "<details>\n<summary>s</summary>\n\na\n\n</details>",
        "* * *\n<details>\n\na\n</details>",
        "<sub>Filed here.</sub>\nIt opens a `<details>` section.",
        "- a\n<!-- x -->\n- `<details>`",
        "<https://x.example/z>\nIt said `<details>` there",
        "<me@x.example>\nIt said `<details>` there",
        "Text\n<br>\nIt said `<details>` there",
    ],
)
def test_a_details_that_opens_no_section_hides_no_command(before):
    """#512: each as GitHub renders it (its Markdown API, 25 December 2026)."""
    assert command_blocks(before + BLOCK) == ["ls"]


@pytest.mark.parametrize(
    "before",
    [
        "<details>",
        "a <details> b",
        "Text\n    <details>",
        "Write \\\\<details> here.",
        "<details\nopen>",
        "<details>\n`</details>`\n\n<details>",
        "<details>\n\n    </details>",
        "<details>\n\n- a\n\n> b",
        "<details>\n\n`</details>` and \\</details>",
        "> a\n\n<details>",
        "- a\n\n<details>",
        "Text\n- \n<details>",
        "* * *\n  <details>",
        "Text <!-- a\n<details> --> b",
        # a tag that starts no block of HTML: what is in backticks after it is code
        "<details>\n\n<b>Note</b>: close it with `</details>`.",
        "<details>\n\n- <b>x</b> `</details>`",
        "<details>\n\n<br> `</details>`",
        "<details>\n\n<https://x.example/z>\nIt ends at `</details>`.",
        "<br>\nIt said `<details>` there",
        # under a line of text, these start no list item
        "Text\n7. <details>",
        "Text:\n3. a\n   <details>",
        "Text\n    - c\n      <details>",
        # a list in a quote ends with it
        "> - a\n\n  <details>",
        # a run of code ends with its paragraph
        "Text\n    ```\n<details>\n    ```",
        "Text\n    ```\n---\n<details>\n    ```",
        "Text\n    ```\n===\n<details>\n    ```",
        "Text\n    ```\n* * *\nSee <details> b\n    ```",
        # a comment is a block for its line only, and ends where a browser ends it
        "- a\n<!-- x -->\nSee <details> b",
        "<!-- x --> \\<details>",
        "<!--> <details> -->",
        "<!-- a --!> <details> -->",
        "> <!--\n\n<details>\n\n-->",
        "- <!--\n\ntext\n\n-->",
        # a heading is no text to go on with
        "<details>\n\na\n===\n    </details>",
        # no end tag, and one with an attribute
        "<details>\n\n</details-x>",
        "<details>\n\na </details foo> b",
        '<details title="<b>">',
        # an unfinished code span: in doubt, hidden
        "a `b\n`<details>`",
        # a comment
        "<!--",
        "<!-- a\n\n- <details>",
    ],
)
def test_a_command_that_a_section_or_a_comment_hides_is_not_offered(before):
    assert command_blocks(before + BLOCK) == []


def test_a_command_inside_a_comment_is_not_offered():
    assert command_blocks("<!--\n```bash\nrm x\n```\n-->" + BLOCK) == ["ls"]


@pytest.mark.parametrize("columns", [4, 5, 6])
def test_a_fence_four_columns_in_closes_no_block_outside_a_list(columns):
    """#512: the columns before a block are taken off its lines, and off no fence."""
    fence = " " * columns + "```"
    body = f"   ```bash\n   ls\n{fence}\n   pwd\n   ```"
    (command,) = command_blocks(body)
    assert [line.strip() for line in command.split("\n")] == ["ls", "```", "pwd"]
    assert command_blocks(f"1. a\n\n   ```bash\n   ls\n{fence}") == ["ls"]


def test_backticks_four_columns_in_under_a_line_of_text_are_code_in_it():
    """#512: one code span, to the next run as long, so a field in it is quoted."""
    quoted = "Write it so:\n    ```\n**Verify:** `rm x`\n    ```\n"
    assert parse_verify(quoted) == ("", "")
    assert parse_verify(quoted + "\n**Verify:** `test -f x`")[0] == "test -f x"
    assert untagged_command_fences(quoted.replace("**Verify:** `rm x`", "ls -l")) == []
    for ends in ("\n    ```", "    ````", "- a\n    ```", "# a\n    ```"):
        text = f"Text\n    ```\n**Verify:** `test -f x`\n{ends}\n"
        assert parse_verify(text)[0] == "test -f x", ends


@pytest.mark.parametrize(
    "unit", ["<details>\n", "- <details>\n", "`<details", "<!--\n"]
)
@pytest.mark.parametrize("before", ["", "- " * 8_000 + "\n"])
def test_the_hidden_lines_are_found_in_linear_time(unit, before):
    lines = (before + (unit * 65_000)[:65_000] + ">\nx").split("\n")
    began = time.perf_counter()
    folded_mask(lines, open_folds=True)
    assert time.perf_counter() - began < 2


def test_runs_of_backticks_in_a_long_paragraph_take_linear_time():
    runs = "".join(f"    {'`' * k}\n" for k in range(3, 240))
    began = time.perf_counter()
    assert command_blocks("a\n" + runs + "x\n" * 15_000 + BLOCK) == ["ls"]
    assert time.perf_counter() - began < 2
