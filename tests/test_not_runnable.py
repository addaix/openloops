"""#347: a manual task whose command ``ol runbook-issue`` would refuse is flagged, in ``ol
owed`` and by the body validator, before anyone types the line."""

import pytest

from openloops import obligations
from openloops.__main__ import _owed_report
from openloops.obligations import not_runnable, run_line_missing, with_run_line
from openloops.runbook import placeholder_hits
from openloops.task_lint import check_task

REF = "acme/widget#7"
VERIFY = "**Verify:** `gh secret list | grep -q X`"
#: The issue's example: a Run it line, and only inline code with a placeholder.
INLINE = with_run_line(
    f"**Ask:** run `acct set --email <the account's address>`.\n\n{VERIFY}\n", REF
)
#: A fenced block that reads its secret from stdin: what runbook-issue plans.
STDIN = with_run_line(
    f'**Ask:** set it\n\n```bash\nread -rs T && gh secret set X <<<"$T"\n```\n\n{VERIFY}\n',
    REF,
)
PLACEHOLDER = with_run_line(
    f"```bash\nacct set --email <the account's address>\n```\n\n{VERIFY}\n", REF
)
REFUSED = with_run_line(f"```bash\nsudo tee /etc/x.conf < x\n```\n\n{VERIFY}\n", REF)


def _issue(body, n):
    return {"number": n, "title": "t", "url": f"https://github.com/acme/widget/issues/{n}",
            "createdAt": "2026-12-01T00:00:00Z", "body": body, "labels": [{"name": "manual-task"}],
            "repository": {"nameWithOwner": "acme/widget"}}  # fmt: skip


def test_inline_code_with_a_placeholder_is_flagged_and_a_stdin_block_is_not():
    assert not_runnable(INLINE) == [
        "no fenced shell block (```bash): ol runbook-issue runs only a block, never inline code"
    ]
    assert not_runnable(STDIN) == []


def test_a_placeholder_in_a_block_and_a_refused_step_are_named_by_step():
    (why,) = not_runnable(PLACEHOLDER)
    assert why.startswith("s1: a placeholder <the account's address>")
    (why,) = not_runnable(REFUSED)
    assert why.startswith("s1: refused by policy (privilege escalation")
    assert "drop the **Run it:** line" in why


def test_a_task_for_hands_with_no_command_is_not_flagged():
    assert not_runnable(f"**Ask:** click Save in the console.\n\n{VERIFY}") == []


def test_heredocs_redirects_and_quoted_text_are_not_placeholders():
    assert placeholder_hits("cat <<EOF > f\nx\nEOF") == []
    assert placeholder_hits("sort <in.txt >out.txt") == []
    assert placeholder_hits("echo '<b>'") == []
    assert placeholder_hits("x --to <host>") == ["<host>"]


def test_owed_says_not_runnable_yet_and_offers_no_run_line_that_refuses():
    out = obligations.owed(
        verify=False, owners=["acme"], trusted_owners=["acme"],
        issues_source=lambda **kw: [_issue(INLINE, 7), _issue(STDIN, 8), _issue(PLACEHOLDER, 9)],
    )  # fmt: skip
    rows = {r["number"]: r for r in out["rows"]}
    assert rows[7]["not_runnable"].startswith("no fenced shell block")
    assert rows[8]["not_runnable"] == "" and rows[8]["run"].endswith("acme/widget#8")
    assert rows[9]["not_runnable"].startswith("s1: a placeholder")
    assert rows[9]["run"] == ""  # a line that refuses is not offered
    text = _owed_report(out)
    assert "not runnable yet: no fenced shell block" in text
    assert "run it: cd ~ && ol runbook-issue acme/widget#9" not in text
    assert "run it: cd ~ && ol runbook-issue acme/widget#8" in text


def test_the_validator_flags_it_an_error_under_a_run_line():
    codes = {f.code: f.level for f in check_task(INLINE, ref=REF)}
    assert codes["not-runnable"] == "error"
    assert "not-runnable" not in {f.code for f in check_task(STDIN, ref=REF)}
    bare = PLACEHOLDER.split("\n\n", 1)[1]  # the same body without its Run it line
    found = {f.code: f.level for f in check_task(bare, ref=REF)}
    assert "not-runnable" not in found  # nothing promises a run: no lint finding
    # nor is a Run it line asked for, or added by --fix, over a command that refuses
    assert "run-line-missing" not in found
    assert not run_line_missing(bare, REF)


def test_a_verify_that_writes_is_named_it_is_every_steps_check():
    body = with_run_line(
        "```bash\nls\n```\n\n**Verify:** `touch x && test -f x`\n", REF
    )
    (why,) = not_runnable(body)
    assert why.startswith("the Verify writes (")


def test_an_apostrophe_in_a_placeholder_does_not_pair_with_a_later_quote():
    assert placeholder_hits("x --to <the account's address> --name 'Bob'") == [
        "<the account's address>"
    ]
    # known: an unspaced redirect reads as a placeholder (runbook-issue refuses it too)
    assert placeholder_hits("sort <in.txt>out.txt") == ["<in.txt>"]


@pytest.mark.parametrize(
    "command",
    [
        "awk '$2<10' data > small.txt && sed -i 's/<br>//g' small.txt",
        "grep '<title' page.html > t.txt && sed 's/<title>//' t.txt",
        "python3 -c 'print(1<2)' > out && printf '<p>%s</p>' x",
    ],
)
def test_quoted_angle_text_across_a_redirect_is_not_a_placeholder(command):
    assert placeholder_hits(command) == []


def test_a_raw_refused_block_is_told_to_stay_raw():
    raw = REFUSED.split("\n\n", 1)[1]  # no Run it line
    (why,) = not_runnable(raw)
    assert "hand it over as the raw block" in why and "drop the" not in why


def test_run_line_fix_says_why_no_line_is_added(capsys):
    from openloops import tools

    bare = PLACEHOLDER.split("\n\n", 1)[1]
    result = tools.run_line_fix(
        REF, issue_source=lambda ref: {"body": bare, "state": "OPEN"}
    )
    assert not result["missing"] and result["not_runnable"][0].startswith(
        "s1: a placeholder"
    )


def test_the_board_offers_no_runbook_line_for_a_command_that_would_refuse():
    from openloops.tasks import Task, heuristic_classify

    url = "https://github.com/a/b/issues/3"
    two = with_run_line(
        f"```bash\nls\n```\n\n```bash\nsudo tee /etc/x < y\n```\n{VERIFY}", "a/b#3"
    )
    record = heuristic_classify({"url": url, "repo": "a/b", "id": "a/b#3", "body": two})
    assert record["not_runnable"].startswith("s2: refused by policy")
    assert Task.from_mapping(record).run is None
    assert Task.from_mapping({"url": url, "command": "ls"}).run.endswith("a/b#3")
    # a record with no body-derived reason (an older tasks.json) is read from its command
    assert Task.from_mapping({"url": url, "command": "x --to <host>"}).run is None


def test_an_inline_only_body_gets_one_finding_not_two():
    found = [f.code for f in check_task(INLINE, ref=REF)]
    assert "not-runnable" in found and "command-inline" not in found


def test_a_raw_refused_block_is_offered_no_run_line_and_no_nag():
    raw = REFUSED.split("\n\n", 1)[1]
    out = obligations.owed(
        verify=False, owners=["acme"], trusted_owners=["acme"],
        issues_source=lambda **kw: [_issue(raw, 7)],
    )  # fmt: skip
    (row,) = out["rows"]
    assert row["run"] == "" and row["not_runnable"] == ""


# #351: what the reviews of #348 and #349 left open.
@pytest.mark.parametrize(
    "command, hits",
    [
        ("""git commit -m "don't" && x --to <the host> && echo 'ok'""", ["<the host>"]),
        ("echo it\\'s && x --to <the host> && echo 'ok'", ["<the host>"]),
        ("gh secret set X --body '<the token>'", ["<the token>"]),
        ("x --to '<the account's address>'", ["<the account's address>"]),
        ("echo '<b>' && grep 'see <tag>' f", []),  # literal text stays literal
        # a spaced placeholder inside quoted text is still one (review of #363)
        (
            """git commit -m "don't" && curl -H 'Authorization: Bearer <the token>' u""",
            ["<the token>"],
        ),
        ("""echo "it's" 'Bearer <the token>'""", ["<the token>"]),
        # an apostrophe in a comment or a heredoc body opens no quote
        (
            "# don't skip this\ncat > cfg <<EOF\nhost = <the host>\nEOF\nchmod 600 'cfg'",
            ["<the host>"],
        ),
        ("cat <<'EOF' > f\nit's <the host>\nEOF\necho 'done'", ["<the host>"]),
        ("cat <<EOF\nx\nEOF\necho '<the host>' # it's", ["<the host>"]),
        ("echo \"it's\" '<b>'", []),
        ("echo 'unclosed <the host>", ["<the host>"]),
        # a here-string and a shift are no heredoc (fix review of #363)
        ("echo $((1<<2))\necho it's\n2\n' <x> 'y'", ["<x>"]),
        ("cat <<<EOF\necho it's\nEOF\n' <x> 'y'", ["<x>"]),
        ("echo $((1<<n))\necho '<b>'", []),
        ("cat <<\\EOF\nit's <the host>\nEOF\necho 'ok'", ["<the host>"]),
        # a (( in quotes opens no arithmetic (second fix review of #363)
        ('echo "((" ; cat <<EOF\nT=<tok>\nEOF', ["<tok>"]),
        ("echo '((' ; cat <<EOF\nT='<tok>'\nEOF", ["<tok>"]),
        ("(( x=1<<2 )) && cat <<EOF\nit's <the host>\nEOF\necho 'ok'", ["<the host>"]),
    ],
)
def test_quotes_are_read_as_the_shell_reads_them(command, hits):
    assert placeholder_hits(command) == hits


def test_an_unspaced_redirect_is_still_read_as_a_placeholder_as_runbook_issue_does():
    assert placeholder_hits("sort <in.txt>out.txt") == ["<in.txt>"]
    assert not_runnable(f"```bash\nsort <in.txt>out.txt\n```\n{VERIFY}")


@pytest.mark.parametrize(
    "body",
    [
        f"```bash\nls\n```\n\n```bash\nsudo tee /etc/x < y\n```\n{VERIFY}",
        "```bash\nls\n```\n**Verify:** `touch /tmp/x && test -f /tmp/x`",
    ],
)
def test_a_raw_body_that_would_refuse_gets_no_board_line_and_no_nag(body):
    from openloops.tasks import Task, heuristic_classify

    url = "https://github.com/a/b/issues/3"
    record = heuristic_classify(
        {"url": url, "repo": "a/b", "id": "a/b#3", "body": body}
    )
    assert record["not_runnable"] == "" and record["run_refused"]
    assert Task.from_mapping(record).run is None


def test_a_brief_naming_a_command_does_not_bring_back_a_refused_line():
    from openloops.tasks import heuristic_classify, merge_records

    url = "https://github.com/a/b/issues/3"
    body = with_run_line(f"```bash\nsudo tee /etc/x < y\n```\n{VERIFY}", "a/b#3")
    gathered = heuristic_classify(
        {"url": url, "repo": "a/b", "id": "a/b#3", "body": body}
    )
    assert gathered["run"] is None
    brief = {"id": "a/b#3", "url": url, "command": "ls"}
    (merged,) = merge_records([gathered], [brief], briefs={1})
    assert merged["not_runnable"] and merged["run"] is None


@pytest.mark.parametrize(
    "marker", ['E"OF"', "'E'OF", "E\\OF", '"EO"F', "\\EOF", '"EOF"', "'EOF'"]
)
def test_a_partly_quoted_heredoc_word_is_a_marker(marker):
    """Its body is text, where an apostrophe opens no quote (#364)."""
    command = f"cat <<{marker} > f\nit's <the host>\nEOF\necho '<b>' 'ok'"
    assert placeholder_hits(command) == ["<the host>"]


@pytest.mark.parametrize(
    "command, hits",
    [
        # two subshells, not arithmetic: the inner one closes before the outer one's end
        ("((cd a; ls); cat <<EOF)\nT='<tok>'\nEOF", ["<tok>"]),
        ("((cd a; ls) ; (cat <<EOF))\nT='<tok>'\nEOF", ["<tok>"]),
        ("((cd a; ls) ; cat <<EOF > $(echo $(date))\nT='<tok>'\nEOF\n)", ["<tok>"]),
        ("((cd a; ls) ; echo $((1+1)) ; cat <<EOF)\nT='<tok>'\nEOF", ["<tok>"]),
        ("((echo a); cat <<EOF) # see (f(x))\nT='<tok>'\nEOF", ["<tok>"]),
        # arithmetic, as before
        ("echo $((1<<n))\necho '<b>'", []),
        ("(( x=1<<2 )) && (( y=1<<3 ))\necho '<b>'", []),
        ("(((1+2)<<n))\necho '<b>'", []),
        # ... after a heredoc whose body holds an odd quote
        ("cat <<EOF\nit's\nEOF\nx=$((1<<2))\necho '<b>'", []),
        ('cat > f <<EOF\nsay "hi\nEOF\nx=$((1<<n))\necho \'<b>\' "q"', []),
        ("cat <<A <<'B'\n(\nA\n'\nB\nx=$((1<<n))\necho '<b>'", []),
        # ... whose operand stands alone on a later line
        ("x=$((1<<2))\ncat <<EOF\n2\nit's\nEOF\ny=$((1<<3))\necho '<b>'", []),
        ("x=$((1<<n))\ny=$((1<<3))\ncat <<EOF\nn\nEOF\necho '<b>'", []),
        (
            "x=$((1<<2 +\n 1))\necho $((3<<2)); cat <<'EOF'\n2\nx=$((1<<2))\n"
            "url='<host>'\nit's\nEOF",
            ["<host>"],
        ),
        # ... over several lines too
        ("x=$((1<<2 +\n 3))\necho '<b>'", []),
        ("(( x = 1<<n |\n 2 ))\necho '<b>'", []),
        ("for ((i=1<<3;\n i<9; i++)); do echo '<b>'; done\necho '<c>'", []),
        ("echo ')' $((1<<n)) \")\"  # )\necho '<b>'", []),
        ("x=$((1<<2)); ((cd a; ls) ; cat <<EOF\nT='<tok>'\nEOF", ["<tok>"]),
    ],
)
def test_two_subshells_are_no_arithmetic(command, hits):
    assert placeholder_hits(command) == hits


@pytest.mark.parametrize(
    "unit",
    ["((", "(( ", "((a", "))", "()", "<<", "<<'", '<<"', "\\", "#", "<<a\n", "((<<a "],
)
def test_a_long_run_of_openers_takes_linear_time(unit):
    import time

    from openloops.runbook import _outside_single_quotes

    for tail in ("", "))"):
        start = time.perf_counter()
        _outside_single_quotes((unit * 65_000)[:65_000] + tail)
        assert time.perf_counter() - start < 2
