"""The manual-task body validator (ADR-024): one table row per code, repairs additive and
idempotent, and `closer.repair_body`'s refusals. Every body here is synthetic."""

import pytest

from openloops import closer
from openloops.task_lint import (
    browser_prompt_draft,
    browser_steps,
    check_task,
    repair_task,
)
from test_runbook import FakeGh, _issue

REF = "me/r#1"
SHELL = "```bash\nls -l\n```\n"
VERIFY = "**Verify:** `test -f /nonexistent`\n"
CONSOLE = (
    "**Ask:** Create an access key for the widget service.\n\n"
    "1. Go to https://dash.cloudflare.com/profile/api-tokens and click Create Token.\n"
    "2. Choose the Edit template and click Continue.\n"
    "3. Comment done here.\n\n"
    "**Verify:** `test -f /nonexistent`\n"
)
PROMPT = (
    "**Browser prompt:**\n\n```text\nStart at: https://dash.cloudflare.com/x\n"
    "1. click Save\n{rules}\n```\n"
)
STOP = "Stop and hand over to me when the site asks for a password or a 2FA code."


def codes(body, **kw):
    return [f.code for f in check_task(body, **kw)]


# ---------------------------------------------------------------- one row per code


@pytest.mark.parametrize(
    "body, ref, expected",
    [
        ("**Ask:** x\n", None, ["verify-missing"]),
        ("**Verify:** `rm x`\n", None, ["verify-refused"]),
        ("**Verify:** none possible: a judgement call.\n", None, []),
        (VERIFY, None, []),
        # the answer is in prose: `cmd` prints `3` exits 0 whatever it prints
        ("**Verify:** `echo 3` prints `3`\n", None, ["verify-prose-condition"]),
        ("**Verify:** `ls | wc -l` returns 0\n", None, ["verify-prose-condition"]),
        ("**Verify:** `test -f x` (passes when present)\n", None, []),
        ('**Verify:** `test "$(echo 3)" = 3`\n', None, []),
        (SHELL + VERIFY, REF, ["run-line-missing"]),
        (SHELL + VERIFY, None, []),  # a draft has no number yet
        (SHELL + VERIFY.replace("Verify", "Verify"), "me/r#2", ["run-line-missing"]),
        ("Run `make deploy` now.\n" + VERIFY, None, ["command-inline"]),
        (CONSOLE, REF, ["browser-prompt-missing"]),
        (VERIFY + "<!-- needs-human -->\nfooter\n", None, ["marker-not-last"]),
        (VERIFY + "footer\n<!-- needs-human -->\n", None, []),
    ],
)
def test_each_code(body, ref, expected):
    assert codes(body, ref=ref) == expected


def test_levels_and_repair_owner_of_the_console_tier():
    (f,) = check_task(CONSOLE, ref=REF)
    assert (f.level, f.repair) == ("error", "auto")
    (g,) = check_task(CONSOLE, ref=None)  # a draft: only a writer can add it
    assert (g.level, g.repair) == ("error", "author")


def test_maybe_tier_warns_and_does_not_block():
    body = (
        "**Ask:** Pick one.\n\n- Click the Approve button on the review page.\n"
        + VERIFY
    )
    (f,) = check_task(body, ref=REF)
    assert (f.code, f.level, f.repair) == (
        "browser-prompt-missing",
        "warning",
        "author",
    )


def test_the_escape_hatch_and_a_present_prompt_satisfy_the_check():
    assert codes(CONSOLE + "**Browser prompt:** none: needs the phone in hand\n") == []
    ok = CONSOLE + PROMPT.format(rules=STOP)
    assert codes(ok, ref=REF) == []


def test_an_empty_field_counts_as_missing():
    assert codes(CONSOLE + "**Browser prompt:** TODO\n") == ["browser-prompt-missing"]


@pytest.mark.parametrize(
    "prompt, why",
    [
        ("Start somewhere\n" + STOP, "https"),
        ("Start at: https://dash.cloudflare.com/x\nDo it.", "stop rule"),
        (
            "Start at: https://dash.cloudflare.com/x\n"
            + STOP
            + "\nuse AKIA"
            + "ABCDEFGHIJKLMNOP",
            "credential",
        ),
    ],
)
def test_an_unsafe_prompt_is_an_error(prompt, why):
    body = CONSOLE + f"**Browser prompt:**\n\n```text\n{prompt}\n```\n"
    found = [f for f in check_task(body, ref=REF) if f.code == "browser-prompt-unsafe"]
    assert found and why in found[0].message and found[0].level == "error"
    assert found[0].repair == ("auto" if why == "stop rule" else "author")


def test_labels_are_compared_only_when_given():
    assert codes(VERIFY) == []
    assert codes(VERIFY, labels=["do/run"]) == ["labels-differ"]


# ------------------------------------------------------------ browser step detection


@pytest.mark.parametrize(
    "line",
    [
        "- Tap the button on your iPhone",  # a device
        "- Never click the Delete button at https://dash.cloudflare.com/x",  # negated
        "- I then click the Save button",  # the agent's own step
        "- See https://github.com/me/r/issues/3 and click the link",  # evidence
    ],
)
def test_lines_that_are_not_browser_steps(line):
    assert browser_steps(line) == ()


def test_an_example_host_is_not_a_console_url():
    (s,) = browser_steps("- Open https://example.com/settings and click Save")
    assert not s.console


def test_steps_are_read_only_from_list_items_and_the_ask_line_outside_code():
    body = (
        "Go to https://dash.cloudflare.com/x and click Save.\n"  # prose: not read
        "```\n- go to https://dash.cloudflare.com/y and click Save\n```\n"  # code
        "<details>\n- go to https://dash.cloudflare.com/z and click Save\n</details>\n"
    )
    assert browser_steps(body) == ()
    (s,) = browser_steps("**Ask:** Open https://dash.cloudflare.com/x and click Save.")
    assert (s.source, s.console) == ("ask", True)


def test_a_console_path_segment_marks_a_console_url():
    (s,) = browser_steps(
        "1. Go to https://app.example-service.dev/settings/tokens and click New"
    )
    assert s.console


# ------------------------------------------------------------------ the drafted prompt


def test_the_draft_uses_the_issues_own_steps_inside_fixed_rules():
    draft = browser_prompt_draft(CONSOLE)
    assert "Start at: https://dash.cloudflare.com/profile/api-tokens" in draft
    # step 1 names a token: handed over to the person, not run
    assert (
        "1. Stop and hand over to me for: Go to https://dash.cloudflare.com/profile/api-tokens"
        in draft
    )
    assert "2. Choose the Edit template" in draft
    assert "Comment done here" not in draft  # "comment done here" is left out
    assert "Stop and hand over to me" in draft and "Never type, paste" in draft
    assert "Create an access key for the widget service" in draft


def test_no_draft_without_a_console_url_to_start_from():
    assert browser_prompt_draft("**Ask:** x\n- Click the Save button\n") == ""


def test_a_step_followed_by_a_shell_block_is_left_out_of_the_draft():
    body = (
        "1. Go to https://dash.cloudflare.com/x and click Save.\n"
        "2. Click Run it below.\n```bash\nls\n```\n"
    )
    assert "Run it below" not in browser_prompt_draft(body)


# ------------------------------------------------------------------------------ repair


ROWS = [
    SHELL + VERIFY,
    CONSOLE,
    CONSOLE + "<!-- needs-human -->\n",
    VERIFY + "<!-- needs-human -->\nfooter\n",
    CONSOLE
    + "**Browser prompt:**\n\n```text\nStart at: https://a.dev/x\nDo it. "
    + STOP
    + "\n```\n<details>\nold\n</details>\n<!-- needs-human -->\n",
    CONSOLE.replace("Verify", "Nope") + SHELL,
    # an empty Browser prompt field (the blocker: a second prompt each run)
    CONSOLE + "**Browser prompt:** TODO\n",
    CONSOLE + "**Browser prompt:** (fill in)\n\nmore text\n",
    # a fence that holds a <details> line and a marker: nothing is inserted into it
    CONSOLE + "```text\n<details>\n<!-- needs-human -->\n```\n",
    # the marker inside a fence, and in inline code, is text, not the marker
    VERIFY + "```\n<!-- needs-human -->\n```\nlast line\n",
    VERIFY + "Write `<!-- needs-human -->` last.\nmore\n",
    # the owner's own Run it prose survives; a stale runbook line is replaced
    "**Run it:** read the notes first\n" + SHELL + VERIFY,
    "**Run it:** `cd ~ && ol runbook-issue me/r#9` x\n"
    + SHELL
    + VERIFY
    + "<!-- needs-human -->\nf\n",
    # duplicated lines are kept as many times as they were
    VERIFY + "same\nsame\n<!-- needs-human -->\nsame\n",
    # a step that touches a secret
    "**Ask:** x\n1. Go to https://dash.cloudflare.com/x and click Create Token, copy the token.\n"
    + VERIFY,
    # CRLF
    "**Ask:** x\r\n" + SHELL.replace("\n", "\r\n") + VERIFY.replace("\n", "\r\n"),
]


@pytest.mark.parametrize("body", ROWS)
def test_repair_is_additive_idempotent_and_leaves_no_auto_finding(body):
    r = repair_task(body, REF)
    assert closer._additive(body, r.body) == ""
    again = repair_task(r.body, REF)
    assert again.body == r.body and again.applied == ()  # repair twice == repair once
    assert not [f for f in check_task(r.body, ref=REF) if f.repair == "auto"]
    if r.applied and "<!-- needs-human -->" in r.body.split("\n"):
        assert (
            r.body.rstrip().endswith("<!-- needs-human -->")
            or "marker-not-last" not in r.applied
        )


def test_an_empty_field_is_filled_not_duplicated():
    r = repair_task(CONSOLE + "**Browser prompt:** TODO\n", REF)
    assert r.body.count("**Browser prompt:**") == 1 and "TODO" in r.body
    assert r.body.count("```text") == 1


def test_nothing_is_inserted_inside_a_fence():
    body = CONSOLE + "```text\n<details>\n<!-- needs-human -->\n```\n"
    r = repair_task(body, REF)
    assert r.body.index("**Browser prompt:**") > body.index(
        "```text"
    ) + 3 or r.body.index("**Browser prompt:**") < body.index("```text")
    # the fence is intact: its three lines still sit together
    assert "```text\n<details>\n<!-- needs-human -->\n```" in r.body


def test_a_marker_in_a_fence_or_inline_code_is_not_the_marker():
    for body in (
        VERIFY + "```\n<!-- needs-human -->\n```\nlast\n",
        VERIFY + "Write `<!-- needs-human -->` last.\nmore\n",
    ):
        assert codes(body) == []
        assert repair_task(body, REF).body == body
    r = repair_task(VERIFY + "<!-- needs-human -->\nmore\n", REF)
    assert (
        r.body.rstrip().endswith("<!-- needs-human -->")
        and r.body.count("needs-human") == 1
    )


def test_owner_run_it_prose_is_kept_and_only_a_runbook_line_is_replaced():
    r = repair_task("**Run it:** read the notes first\n" + SHELL + VERIFY, REF)
    assert "**Run it:** read the notes first" in r.body
    assert r.body.startswith("**Run it:** `cd ~ && ol runbook-issue me/r#1`")


def test_additive_is_a_multiset():
    old = "a\na\nb\n"
    assert closer._additive(old, "a\nb\n") != ""
    assert closer._additive(old, "a\na\nb\nc\n") == ""
    assert closer._additive("**Ask:** x\n", "**Ask:** x\n") == ""
    # only a runbook Run it line may go; the owner's prose may not
    assert closer._additive("**Run it:** my words\nx\n", "x\n") != ""
    assert closer._additive("**Run it:** `ol runbook-issue a/b#1`\nx\n", "x\n") == ""


@pytest.mark.parametrize(
    "line",
    [
        "- See https://dash.cloudflare.com/x and click the button",  # evidence label
        "- Verify: open https://dash.cloudflare.com/x and click the button",
        "- Source: https://dash.cloudflare.com/x (click the button)",
    ],
)
def test_evidence_lines_and_code_spans_are_not_steps(line):
    assert browser_steps(line) == ()


def test_a_url_in_a_code_span_is_not_a_console_url():
    steps = browser_steps("- Click the Save button at `https://dash.cloudflare.com/x`")
    assert not any(s.console for s in steps)


def test_a_console_url_alone_is_not_a_step_without_a_ui_verb():
    assert browser_steps("- The key lives at https://dash.cloudflare.com/profile") == ()
    assert browser_steps("- The API is described at https://pypi.org/project/x") == ()
    (s,) = browser_steps("- Open https://pypi.org/manage/account/token/ and click Add")
    assert s.console


def test_a_secret_step_is_handed_over_not_run():
    body = (
        "**Ask:** x\n1. Go to https://dash.cloudflare.com/x and click Save.\n"
        "2. Copy the token and paste it into the vault.\n3. Enter the payment card.\n"
    )
    draft = browser_prompt_draft(body)
    assert "1. Go to https://dash.cloudflare.com/x and click Save." in draft
    assert "2. Stop and hand over to me for: Copy the token" in draft
    assert "3. Stop and hand over to me for: Enter the payment card" in draft


def test_run_line_missing_needs_a_verify_as_the_spec_says():
    assert codes(SHELL, ref=REF) == ["verify-missing"]
    assert codes(SHELL + VERIFY, ref=REF) == ["run-line-missing"]


def test_prose_condition_operators_need_a_space_and_bare_is_only_warns():
    assert codes("**Verify:** `echo 3` == 3\n") == ["verify-prose-condition"]
    assert codes("**Verify:** `test -f x` =~ done\n") == []
    (f,) = check_task("**Verify:** `cat x` is the version\n")
    assert (f.code, f.level) == ("verify-prose-condition", "warning")


def test_lint_task_keeps_errors_and_label_notes_only():
    from openloops import obligations

    body = "Run `make deploy` now.\n" + VERIFY  # command-inline is a warning
    assert obligations.lint_task(body, ()) == []
    assert obligations.lint_task(VERIFY, ["do/run"])[0].startswith(
        "labels the body gives"
    )


def test_repair_puts_the_run_line_first_and_replaces_a_stale_one():
    stale = "**Run it:** `cd ~ && ol runbook-issue me/r#9` old text\n"
    r = repair_task(stale + SHELL + VERIFY, REF)
    assert r.applied == ("run-line-missing",)
    assert r.body.startswith("**Run it:** `cd ~ && ol runbook-issue me/r#1`")
    assert "me/r#9" not in r.body


def test_repair_inserts_the_prompt_before_details_else_before_the_marker():
    r = repair_task(CONSOLE + "<details>\nx\n</details>\n<!-- needs-human -->\n", REF)
    assert r.body.index("**Browser prompt:**") < r.body.index("<details>")
    r = repair_task(CONSOLE + "<!-- needs-human -->\n", REF)
    assert r.body.index("**Browser prompt:**") < r.body.index("<!-- needs-human -->")


def test_repair_appends_stop_rules_inside_the_existing_prompt():
    body = (
        CONSOLE
        + "**Browser prompt:**\n\n```text\nStart at: https://a.dev/x\nGo.\n```\n"
    )
    r = repair_task(body, REF)
    assert r.applied == ("browser-prompt-unsafe",)
    assert "Go.\nRules:" in r.body and r.body.rstrip().endswith("```")


def test_repair_never_touches_what_only_a_writer_can_fix():
    body = "**Ask:** x\n**Verify:** `echo 3` prints `3`\n"
    r = repair_task(body, REF)
    assert (r.body, r.applied, r.left) == (body, (), ("verify-prose-condition",))


def test_repair_codes_limit_what_is_done():
    r = repair_task(
        SHELL + VERIFY + "<!-- needs-human -->\nx\n", REF, codes={"marker-not-last"}
    )
    assert r.applied == ("marker-not-last",) and "Run it" not in r.body


# --------------------------------------------------------------------- delegation


def test_lint_task_and_lint_body_keep_their_shapes():
    from openloops import obligations, tools

    assert obligations.lint_task("**Ask:** x", ["do/run"])[0] == "no **Verify:** field"
    out = tools.lint_body("**Verify:** `rm x`")
    assert set(out) == {"verify", "problems", "findings"}
    assert out["problems"] == ["the Verify command is refused as a check: rm"]
    assert tools.lint_body(CONSOLE)["problems"][0].startswith("browser steps")


def test_tools_task_lint_reads_the_issue_through_the_seam():
    from openloops import tools

    src = lambda ref: {"body": SHELL + VERIFY, "labels": [{"name": "manual-task"}]}  # noqa: E731
    out = tools.task_lint("me/r#1", issue_source=src)
    assert (out["ok"], out["errors"]) == (False, 1)
    assert out["findings"][0]["code"] == "run-line-missing"
    with pytest.raises(ValueError):
        tools.task_lint()


def test_task_lint_all_counts_by_code_over_the_listing():
    from openloops import tools

    def row(n, body):
        return {"number": n, "body": body, "labels": [{"name": "manual-task"}],
                "repository": {"nameWithOwner": "me/r"}, "url": f"u{n}"}  # fmt: skip

    rows = [row(1, SHELL + VERIFY), row(2, "**Ask:** x"), row(3, VERIFY)]
    out = tools.task_lint_all(owners=["me"], issues_source=lambda **kw: rows)
    assert out["checked"] == 3 and [r["ref"] for r in out["rows"]] == [
        "me/r#1",
        "me/r#2",
    ]
    assert out["counts"] == {"run-line-missing": 1, "verify-missing": 1} | {
        k: v for k, v in out["counts"].items() if k == "labels-differ"
    }


# ---------------------------------------------------------- closer.repair_body (ADR-024)


class EditGh(FakeGh):
    """FakeGh that also answers `issue view --jq .body` and records body edits."""

    def __call__(self, args, *, input=None):
        args = list(args)
        if args[:2] == ["issue", "view"] and "--jq" in args:
            repo = args[args.index("-R") + 1]
            return 0, self.issues[f"{repo}#{args[2]}"]["body"] + "\n"
        if args[:2] == ["issue", "edit"] and "--body-file" in args:
            repo = args[args.index("-R") + 1]
            ref = f"{repo}#{args[2]}"
            self.issues[ref]["body"] = input
            self.writes.append(("body", ref))
            return 0, ""
        return super().__call__(args, input=input)


def _repair(body, *, gh=None, **kw):
    gh = gh or EditGh({REF: _issue(body)})
    kw = {"owners": ("me",), "login": "me", "shared_repos": (), **kw}
    return gh, closer.repair_body(REF, gh=gh, **kw)


def test_repair_body_writes_the_repaired_body_once_and_posts_no_comment(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("OPENLOOPS_STATE_DIR", str(tmp_path))
    gh, row = _repair(SHELL + VERIFY)
    assert (row["action"], row["applied"]) == ("repaired", ["run-line-missing"])
    assert gh.writes == [("body", REF)]
    assert gh.issues[REF]["comments"] == []
    assert gh.issues[REF]["body"].startswith("**Run it:**")
    assert "run-line-missing" in (tmp_path / "task-lint-receipts.jsonl").read_text()
    _, again = _repair("", gh=gh)  # idempotent: nothing more is written
    assert again["action"] == "unchanged" and gh.writes == [("body", REF)]


def test_repair_body_has_no_argument_that_takes_text():
    import inspect

    names = set(inspect.signature(closer.repair_body).parameters)
    assert not names & {"body", "text", "new_body", "content"}


@pytest.mark.parametrize(
    "issue_kw, kw, reason",
    [
        ({"state": "CLOSED"}, {}, "not open"),
        ({"labels": ()}, {}, "manual-task"),
        ({"author": "someone"}, {}, "filed by"),
        ({}, {"owners": ("client",)}, "not one this module"),
    ],
)
def test_repair_body_refuses_what_closer_refuses_everywhere(issue_kw, kw, reason):
    gh = EditGh({REF: _issue(SHELL + VERIFY, **issue_kw)})
    _, row = _repair("", gh=gh, **kw)
    assert row["action"] == "refused" and reason in row["reason"]
    assert gh.writes == []


def test_repair_body_refuses_a_shared_repository_unless_listed():
    gh = EditGh({REF: _issue(SHELL + VERIFY)}, shared={"me/r": 2})
    assert _repair("", gh=gh)[1]["action"] == "refused"
    assert _repair("", gh=gh, shared_repos=("me/r",))[1]["action"] == "repaired"


def test_repair_body_dry_run_writes_nothing():
    gh, row = _repair(SHELL + VERIFY, dry_run=True)
    assert row["action"] == "would-repair" and gh.writes == []


def test_repair_body_refuses_a_repair_that_would_drop_a_line(monkeypatch):
    import openloops.task_lint as tl

    monkeypatch.setattr(
        tl,
        "repair_task",
        lambda body, ref, **kw: tl.Repair("**Ask:** other\n", ("x",), ()),
    )
    gh, row = _repair(SHELL + VERIFY)
    assert row["action"] == "refused" and "drop" in row["reason"] and gh.writes == []


def test_repair_body_refuses_added_text_that_is_not_clean(monkeypatch):
    import openloops.task_lint as tl

    monkeypatch.setattr(
        tl, "repair_task",
        lambda body, ref, **kw: tl.Repair(body + "\nkey AKIA" + "ABCDEFGHIJKLMNOP\n", ("x",), ()),
    )  # fmt: skip
    gh, row = _repair(SHELL + VERIFY)
    assert row["action"] == "refused" and "credential" in row["reason"]
    assert gh.writes == []


def test_repair_body_writes_nothing_when_the_body_changed_meanwhile():
    class Racy(EditGh):
        def __call__(self, args, *, input=None):
            if list(args)[:2] == ["issue", "view"] and "--jq" in args:
                return 0, "somebody edited this\n"
            return super().__call__(args, input=input)

    gh = Racy({REF: _issue(SHELL + VERIFY)})
    _, row = _repair("", gh=gh)
    assert row["action"] == "error" and gh.writes == []


def test_repair_body_keeps_the_marker_last_and_the_body_clean_of_old_run_lines():
    body = (
        "**Run it:** `cd ~ && ol runbook-issue me/r#9` x\n"
        + SHELL
        + VERIFY
        + "<!-- needs-human -->\nfooter\n"
    )
    gh, row = _repair(body)
    new = gh.issues[REF]["body"]
    assert row["action"] == "repaired" and new.rstrip().endswith("<!-- needs-human -->")
    assert "me/r#9" not in new and "footer" in new


# --------------------------------------------------------------------------------- CLI


def test_the_cli_exits_1_on_an_error_finding_and_0_on_a_clean_draft(tmp_path, capsys):
    from openloops import __main__ as cli

    bad, good = tmp_path / "bad.md", tmp_path / "good.md"
    bad.write_text("**Ask:** x\n")
    good.write_text(VERIFY)
    with pytest.raises(SystemExit) as exc:
        cli.task_lint(body_file=str(bad))
    assert exc.value.code == 1 and "verify-missing" in capsys.readouterr().out
    assert cli.task_lint(body_file=str(good)) == "ok"


def test_the_cli_writes_the_repaired_body_without_touching_github(tmp_path):
    from openloops import __main__ as cli

    src, out = tmp_path / "in.md", tmp_path / "out.md"
    src.write_text(SHELL + VERIFY)
    with pytest.raises(SystemExit):  # the draft itself still has the error
        cli.task_lint(body_file=str(src), ref=REF, body_out=str(out))
    assert out.read_text().startswith("**Run it:**")


def test_the_cli_refuses_fix_with_a_body_file(tmp_path):
    from openloops import __main__ as cli

    f = tmp_path / "b.md"
    f.write_text(VERIFY)
    with pytest.raises(ValueError, match="--fix"):
        cli.task_lint(body_file=str(f), fix=True)


def test_all_fix_relints_for_its_exit_code_and_dry_run_writes_nothing(monkeypatch):
    from openloops import __main__ as cli
    from openloops import tools

    state = {"body": SHELL + VERIFY}

    def listing(**kw):
        body = state["body"]
        found = check_task(body, ref=REF)
        errors = sum(f.level == "error" for f in found)
        rows = (
            [{"ref": REF, "url": "", "errors": errors, "warnings": 0,
              "findings": [f.as_dict() for f in found]}]
            if found else []
        )  # fmt: skip
        return {
            "listed": True,
            "error": "",
            "checked": 1,
            "owners": [],
            "counts": {},
            "rows": rows,
        }

    calls = []

    def fake_repair(ref, *, dry_run=False, **kw):
        calls.append(dry_run)
        if not dry_run:
            state["body"] = repair_task(state["body"], ref).body
        return {
            "ref": ref,
            "action": "would-repair" if dry_run else "repaired",
            "reason": "",
        }

    monkeypatch.setattr(tools, "task_lint_all", listing)
    monkeypatch.setattr(closer, "repair_body", fake_repair)
    with pytest.raises(SystemExit):  # dry run: still an error, nothing written
        cli.task_lint(all=True, fix=True, dry_run=True)
    assert calls == [True] and state["body"] == SHELL + VERIFY
    out = cli.task_lint(all=True, fix=True)  # repaired, so the re-lint finds no error
    assert calls == [True, False] and "run-line-missing" not in out
