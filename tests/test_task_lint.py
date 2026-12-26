"""The manual-task body validator (ADR-024): one table row per code, repairs additive and
idempotent, and `closer.repair_body`'s refusals. Every body here is synthetic."""

import pytest

from openloops.obligations import run_line_text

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
#: A browser task done by hand: it carries its Run it line, so these tests see only the
#: browser codes (a task done by hand with a Verify command gets one, #178).
CONSOLE = (
    run_line_text(REF, by_hand=True)
    + "\n\n**Ask:** Create an access key for the widget service.\n\n"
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
        (
            VERIFY,
            REF,
            ["run-line-missing"],
        ),  # done by hand: the runbook waits, then checks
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
        run_line_text(REF, by_hand=True)
        + "\n\n**Ask:** Pick one.\n\n- Click the Approve button on the review page.\n"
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
    assert r.body.count("```text") == 2  # the Run it block and the drafted prompt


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
        assert repair_task(body, REF, codes={"marker-not-last"}).body == body
    r = repair_task(VERIFY + "<!-- needs-human -->\nmore\n", REF)
    assert (
        r.body.rstrip().endswith("<!-- needs-human -->")
        and r.body.count("needs-human") == 1
    )


def test_owner_run_it_prose_is_kept_and_only_a_runbook_line_is_replaced():
    r = repair_task("**Run it:** read the notes first\n" + SHELL + VERIFY, REF)
    assert "**Run it:** read the notes first" in r.body
    assert r.body.startswith(run_line_text(REF))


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
    assert r.body.startswith(run_line_text(REF))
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
        "me/r#3",  # done by hand: it lacks its Run it line too (#178)
    ]
    assert out["counts"] == {"run-line-missing": 2, "verify-missing": 1} | {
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
    assert gh.writes == [
        ("body", REF),
        ("edit", REF),
    ]  # the body, then its do/run label
    assert row["labels_added"] == ["do/run"]
    assert gh.issues[REF]["comments"] == []
    assert gh.issues[REF]["body"].startswith("**Run it:**")
    assert "run-line-missing" in (tmp_path / "task-lint-receipts.jsonl").read_text()
    _, again = _repair("", gh=gh)  # idempotent: nothing more is written
    assert again["action"] == "unchanged" and len(gh.writes) == 2


def test_repair_body_adds_the_task_labels_and_leaves_the_owners(monkeypatch, tmp_path):
    """The body gives the labels; one the owner put on by hand stays, named as extra;
    labels that are not task labels are never touched."""
    monkeypatch.setenv("OPENLOOPS_STATE_DIR", str(tmp_path))
    gh, row = _repair(SHELL + VERIFY)
    issue = gh.issues[REF]
    issue["labels"] += [{"name": "Irreversible"}, {"name": "enhancement"}]
    _, again = _repair("", gh=gh)
    assert again["labels_extra"] == ["irreversible"] and again["action"] == "unchanged"
    names = {lab["name"] for lab in issue["labels"]}
    assert names == {"manual-task", "do/run", "Irreversible", "enhancement"}


def test_a_labels_failure_does_not_hide_a_written_body(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENLOOPS_STATE_DIR", str(tmp_path))

    class NoLabels(closer.GhDeliver):
        def label(self, ref, name, *, add):
            return False, "HTTP 403: secondary rate limit"

        def ensure_label(self, ref, name, *, color, description):
            return False, "HTTP 403: secondary rate limit"

    gh = EditGh({REF: _issue(SHELL + VERIFY)})
    row = closer.repair_body(REF, gh=gh, deliver=NoLabels(gh), owners=("me",), login="me",
                             shared_repos=())  # fmt: skip
    assert row["action"] == "repaired" and "rate limit" in row["labels_error"]
    assert row["labels_added"] == []


def test_a_dry_run_names_the_label_moves_and_writes_nothing(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENLOOPS_STATE_DIR", str(tmp_path))
    body = run_line_text(REF) + "\n\n" + SHELL + VERIFY
    gh, row = _repair(body, dry_run=True)
    assert row["labels_added"] == ["do/run"] and row["action"] == "would-repair"
    assert gh.writes == []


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


def test_exit_zero_on_findings_tells_findings_from_a_failed_run(
    tmp_path, capsys, monkeypatch
):
    from openloops import __main__ as cli, tools

    bad = tmp_path / "bad.md"
    bad.write_text("**Ask:** x\n")
    with pytest.raises(SystemExit) as exc:  # default: an error finding exits 1
        cli.task_lint(body_file=str(bad))
    assert exc.value.code == 1
    capsys.readouterr()
    assert cli.task_lint(body_file=str(bad), exit_zero_on_findings=True) is None
    assert "verify-missing" in capsys.readouterr().out  # still reported, exit 0
    # a run that could not list is still a failure (2), whatever the flag says
    monkeypatch.setattr(
        tools, "task_lint_all", lambda **kw: {"listed": False, "error": "no gh"}
    )
    with pytest.raises(SystemExit) as exc:
        cli.task_lint(all=True, exit_zero_on_findings=True)
    assert exc.value.code == 2


def test_exit_zero_on_findings_still_fails_when_a_repair_or_the_re_list_failed(
    monkeypatch, capsys
):
    from openloops import __main__ as cli, closer, tools

    row = {"ref": "me/r#1", "errors": 1, "findings": [{"repair": "auto", "code": "x"}]}
    listing = {"listed": True, "rows": [row], "checked": 1, "counts": {}}
    monkeypatch.setattr(tools, "task_lint_all", lambda **kw: listing)
    monkeypatch.setattr(
        closer,
        "repair_body",
        lambda ref, **kw: {"ref": ref, "action": "error", "reason": "r"},
    )
    # findings remain, the repair wrote nothing: a failed run (2), not a clean sweep
    with pytest.raises(SystemExit) as exc:
        cli.task_lint(all=True, fix=True, exit_zero_on_findings=True)
    assert exc.value.code == 2
    # findings remain and nothing failed: exit 0
    monkeypatch.setattr(
        closer,
        "repair_body",
        lambda ref, **kw: {"ref": ref, "action": "skipped", "reason": "r"},
    )
    assert cli.task_lint(all=True, fix=True, exit_zero_on_findings=True) is None
    # a repair succeeded but the re-list failed: the report is stale, so a failed run
    calls = []

    def flaky(**kw):
        calls.append(1)
        return listing if len(calls) == 1 else {"listed": False, "error": "gh"}

    monkeypatch.setattr(tools, "task_lint_all", flaky)
    monkeypatch.setattr(
        closer,
        "repair_body",
        lambda ref, **kw: {"ref": ref, "action": "repaired", "reason": "r"},
    )
    with pytest.raises(SystemExit) as exc:
        cli.task_lint(all=True, fix=True, exit_zero_on_findings=True)
    assert exc.value.code == 2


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


# #345: command-inline only where the owner has a command to run.
_V = "\n**Verify:** `test -f x`\n"


@pytest.mark.parametrize(
    "shape, body",
    [
        ("decision: options", "**Ask:** pick one.\n**Options:**\n- A: run `make a`\n- B: run `make b`" + _V),
        ("decision: recommendation", "**Ask:** which?\n**Recommendation:** A, then I run `make a`." + _V),
        ("decision: default", "**Ask:** ok?\n**Default if no answer:** run `make a` on Friday." + _V),
        ("index of tasks", "**Ask:** do these in order.\n- acme/widget#3: run `gh secret set X`\n- acme/widget#4: paste `ol done`" + _V),
        ("agent runs it", "**Ask:** say yes. After your answer the agent runs `make deploy`." + _V),
        ("I run it", "**Ask:** approve. Then I will run `make deploy` for you." + _V),
        ("run by a session", "**Ask:** approve. `make deploy` is then run by the session." + _V),
        ("device checklist", "**Ask:** on the iPhone, type `hello` in the field." + _V),
        ("app path", "**Ask:** run `Settings > Privacy > Camera` and allow it." + _V),
        ("quoted history", "**Ask:** decide.\n\n> Old ask: run `make deploy`." + _V),
        ("history section", "**Ask:** decide.\n\n## History\nRun `make deploy` first." + _V),
        ("an older dated section", "**Ask:** decide.\n\n### History (2026-12-01)\nRun `make deploy` first.\n\n### 2026-12-09\nDecide." + _V),
        ("struck", "**Ask:** decide.\n~~Run `make deploy` first.~~" + _V),
    ],
)  # fmt: skip
def test_command_inline_skips_what_the_owner_does_not_run(shape, body):
    assert "command-inline" not in codes(body), shape


def test_command_inline_still_flags_a_command_the_owner_must_run():
    body = (
        "**Ask:** run `gh secret set X` in your terminal.\n\n## History\nnothing" + _V
    )
    assert "command-inline" in codes(body)
    after = (
        "**Ask:** decide.\n\n## 2026-12-01\nold\n\n## Now\nPaste `make deploy`." + _V
    )
    assert "command-inline" in codes(after)  # a later heading ends the record


def test_a_heading_that_only_contains_a_history_word_is_not_a_record():
    body = "**Ask:** x\n\n## Login\nRun `gh auth login` now." + _V
    assert "command-inline" in codes(body)


@pytest.mark.parametrize(
    "line",
    [
        "Its other run, `B4H6`, says 1 pct.",  # run as a noun
        "a print run's `printed_on` is the day of the page.",
        "Node columns: `id`, `type`, `label`.",  # the verb inside code
        "**Then:** the session reruns `python run.py run --only x`.",
        "Run against the live site. Production is `main`.",  # another sentence
    ],
)
def test_run_as_a_noun_or_in_code_is_not_an_ask(line):
    assert "command-inline" not in codes(f"**Ask:** read this.\n{line}" + _V)


@pytest.mark.parametrize(
    "line",
    [
        "Run `make deploy` now.",
        "- [ ] Paste `BOOTSTRAP.md` into Claude Code.",
        "1. **The hook.** Run `liaise hook install` once.",
        "**Alternative:** run `powershell -File x.ps1`.",
        "Subscribe, then run `keeptabs resolve-action w a`.",
    ],
)
def test_an_ask_to_run_inline_code_still_flags(line):
    assert "command-inline" in codes(f"**Ask:** do it.\n{line}" + _V)


@pytest.mark.parametrize(
    "line",
    [
        "In a terminal, run `gh auth refresh -s project`.",
        "Next, run `gh auth refresh`.",
        "Now run `gh auth refresh`.",
        "Once merged, run `make release`.",
        "Run the script in ~/.config: `bash setup.sh`.",
        "Run `gh api user > ~/me.json`.",  # a redirect is no app path
        "Run `ol done addaix/openloops#12`.",  # an issue named in the code
        "Step #2: run `brew upgrade gh`.",  # a step number is no issue
        "Run `lsof -i :8080` to see what listens there.",
        "Once you approve, we can run `x`; meanwhile run `gh auth login`.",
    ],
)
def test_an_owner_ask_is_not_missed(line):
    assert "command-inline" in codes(f"**Ask:** do it.\n{line}" + _V)


def test_a_dated_heading_is_current_and_was_is_no_history_word():
    body = "**Ask:** x\n\n### Update 2026-12-09\nRun `gh auth refresh`." + _V
    assert "command-inline" in codes(body)
    body = (
        "**Ask:** x\n\n## What's needed (the old key was revoked)\nRun `gh secret set X`."
        + _V
    )
    assert "command-inline" in codes(body)


def test_an_app_path_in_code_is_a_place_not_a_command():
    assert "command-inline" not in codes(
        "**Ask:** run `Settings > Privacy > Camera`." + _V
    )


@pytest.mark.parametrize(
    "line",
    [
        "Then re-run `priv git_ops set-repo-secrets`.",
        "- [ ] Re-run the scan on the whole history: `git log -p | rg x`",
        "and rerun `pricewright card`.",
        "Run as root on tw, per routed repo: `priv ci-runner add o/r`.",
        "I need you to run `gh auth login`.",
        "We are blocked on your token: run `gh auth login`.",
        "Claude Code needs a fresh login: run `claude login`.",
        "The bot cannot run until you run `gh auth refresh`.",
        "On the Mac (not your phone), run `sudo pmset -a sleep 0`.",
        "Run `gh auth login --web` (works from your phone too).",
        "In a terminal on the Mac run `x`.",
        "If it fails run `x`.",
        "This blocks thorwhalen/foo#12: run `gh auth refresh -s delete_repo`.",
        "- ~~Old: wait~~ run `gh auth login`.",
    ],
)
def test_real_owner_asks_the_second_review_found_missed(line):
    assert "command-inline" in codes(f"**Ask:** do it.\n{line}" + _V)


def test_a_decision_exempts_only_its_own_fields():
    body = (
        "**Ask:** pick.\n**Options:**\n- A: run `make a`\n- B\n\n3. Run `listen` on a test channel."
        + _V
    )
    assert "command-inline" in codes(body)


@pytest.mark.parametrize(
    "body",
    [
        "**Ask:** x\n## History\n### Attempt 1\nThen run `x`." + _V,
        "**Ask:** x\n## History\n**Attempt 1:**\nThen run `x`." + _V,
        "**Ask:** x\n- ~~Run `gh auth login`~~ done" + _V,
        "**Ask:** x\nThe default is guaranteed to run out of gas once `data` grows."
        + _V,
        "**Ask:** x\nCI will then run `pytest`." + _V,
        "**Ask:** x\nThe hook will run `ruff` on save." + _V,
        "**Ask:** x\nIts other run, `B4H6`, agrees." + _V,
    ],
)
def test_records_strikes_nouns_and_machines_are_not_asks(body):
    assert "command-inline" not in codes(body)


def test_a_recommendations_steps_are_still_asks():
    body = (
        "**Ask:** ok?\n**Recommendation** (reversible):\n1. Turn it on.\n2. Run `listen` on a test channel."
        + _V
    )
    assert "command-inline" in codes(body)


@pytest.mark.parametrize(
    "line",
    [
        "Fix: a deliberate `X=1` run of `tests/test_live_api.py` on a keyed machine.",
        "First run `gh auth login` on the Mac.",
        "After that run `priv align`.",
        "Open a session then run `/merge-agent`.",
        "Run the test suite (e.g. `pytest -q`) on the Mac.",
    ],
)
def test_the_third_reviews_missed_asks(line):
    assert "command-inline" in codes(f"**Ask:** do it.\n{line}" + _V)


@pytest.mark.parametrize(
    "line",
    [
        "Its migrate step has not run (issue still open), and `il_pleut` waits.",
        "No credentials reachable at run time: `thorwhalen` is a user.",
        "What type of `id` is it?",
    ],
)
def test_a_state_is_no_ask(line):
    assert "command-inline" not in codes(f"**Ask:** decide.\n{line}" + _V)


def test_a_heading_that_only_starts_like_history_is_current():
    body = "**Ask:** x\n## Previously blocked, now ready\n\nRun `priv sync`." + _V
    assert "command-inline" in codes(body)  # "previously" is no history word
    body = "**Ask:** x\n## Previous ask\n\nRun `priv sync`." + _V
    assert "command-inline" not in codes(body)


# #353: the misses and extra warnings left after #350's reviews.
@pytest.mark.parametrize(
    "line",
    [
        "Why not run `priv align` now?",
        "Once you have run `gh auth login` the board works.",
        # a skipped verb's gap does not swallow a later ask (review of #362)
        "The last run of the suite failed, so run `make test` again.",
        "That run of the build broke; please run `make clean`.",
        "No run of the job passed, so run `pytest -x` yourself.",
        "We then run the build, and you run `make deploy`.",
        # an agent in a subordinate clause, or a new doer before then (third review of #362)
        "If we run `a` and it fails, run `b`.",
        "Once we paste `a`, run `b` yourself.",
        "After we run `a`, then run `b`.",
        "We will run `a` and you then paste `b`.",
        "Claude will run `a`, and you should then type `b`.",
        "We will run `a`; then run `b`.",
        "We will run `a`. Then run `b`.",
        "It has not run yet, so run `x`.",
        "Do one run of `make test` and paste the output.",
        "Try any run of `pytest`.",
    ],
)
def test_an_owner_ask_after_not_or_you_have_is_flagged(line):
    assert "command-inline" in codes(f"**Ask:** do it.\n{line}" + _V)


@pytest.mark.parametrize(
    "heading", ["## Old asks", "## Original asks", "### Previous asks"]
)
def test_a_plural_history_heading_keeps_a_record(heading):
    body = f"**Ask:** decide.\n\n{heading}\nRun `make deploy` first." + _V
    assert "command-inline" not in codes(body)


@pytest.mark.parametrize(
    "line",
    [
        "The last run of `ol sync` took 3 min.",
        "That run of `make` broke CI.",
        "No run of `pytest` has passed.",
        "It has not run `make` yet.",
        "Run the migrations etc. The `foo` table is new.",
        "We then run `x` ourselves.",
        "When you had run `make x`, nothing changed.",
        "You must not run `x` before `y`.",
        "This will not run `make` on its own.",
        "It hasn't run `make` yet.",
        "The hook didn't run `x`.",
        "Don't run `make deploy` yet.",
        "Don\u2019t run `make deploy` yet.",
        "You shan't run `x`.",
        # a verb joined to an agent's is the agent's (review of #362)
        "The agent will run the build, then type `x`.",
        "We will run it and paste `x`.",
        "We\u2019ll run `x`.",
        "We will run it then paste `x`.",
    ],
)
def test_a_past_run_a_sentence_end_or_an_agent_is_no_ask(line):
    assert "command-inline" not in codes(f"**Ask:** read this.\n{line}" + _V)


@pytest.mark.parametrize(
    "line",
    [
        "First run `make setup`.",
        "That run `make` again.",  # no ``of``: still a verb
        "Run the migrations etc. with `make migrate`.",
        "Open the session then run `make x`.",
    ],
)
def test_the_new_exceptions_stay_narrow(line):
    assert "command-inline" in codes(f"**Ask:** do it.\n{line}" + _V)


@pytest.mark.parametrize("word", ["tests.sh", "setup.py", "v1.2", "a.b.c", "what?x"])
def test_a_dot_inside_the_object_word_does_not_end_the_agents_sentence(word):
    """A mark before a lowercase letter, digit or `_` ends no sentence (#364)."""
    body = f"**Ask:** approve. We will run {word} then run `make b`." + _V
    assert "command-inline" not in codes(body), word


@pytest.mark.parametrize(
    "body",
    [
        "**Ask:** approve. We will run `make a`. Then run `make b`." + _V,
        "**Ask:** approve. We will run `make a`! Then run `make b`." + _V,
        "**Ask:** approve. **We will run `make a`.** Then run `make b`." + _V,
        "**Ask:** approve. (We will run `make a`.) Then run `make b`." + _V,
        '**Ask:** approve. We said "we will run `make a`." Then run `make b`.' + _V,
        "**Ask:** approve. We will run `make a`.) And run `make b` yourself." + _V,
        "**Ask:** approve. We will run `make a`.Then run `make b`." + _V,
    ],
)
def test_a_dot_before_a_space_still_ends_the_agents_sentence(body):
    """A new sentence after the agent's is the owner's to run (#364)."""
    assert "command-inline" in codes(body), body


def test_an_owners_block_after_an_old_run_line_is_never_taken():
    """Only a text block holding the runbook command alone is the section's (review #1)."""
    from openloops.obligations import run_sections, with_run_line

    for lang in ("python", "json", "", "text"):
        owner = f"```{lang}\nprint('mine')\n```"
        old = (
            f"**Run it:** `cd ~ && ol runbook-issue {REF}` (...)\n\n{owner}\n\n"
            + SHELL
            + VERIFY
        )
        assert run_sections(old)[0]["end"] == 1
        new = with_run_line(old, REF, reformat=True)
        assert owner in new and closer._additive(old, new) == ""
        assert repair_task(old, REF).body.count("print('mine')") == 1


def test_a_quoted_details_tag_hides_no_run_section():
    """A prose mention of `<details>` is not a section (review #7)."""
    from openloops.obligations import has_run_line

    body = (
        "Notes on `<details>` use.\n\n" + run_line_text(REF) + "\n\n" + SHELL + VERIFY
    )
    assert has_run_line(body, REF) and repair_task(body, REF).body == body


#: A code block the way a list item holds one, and one whose closing fence has spaces.
INDENTED = "   ```text\n   the widget's name: demo\n   ```\n"
TRAILING = "```text\nthe widget's name: demo\n```  \n"


@pytest.mark.parametrize("block", [INDENTED, TRAILING], ids=["indented", "trailing"])
def test_a_block_with_an_indented_or_spaced_closing_fence_ends_there(block):
    steps = "1. Copy this name:\n\n" + block + "\n"
    later = "2. Go to https://dash.cloudflare.com/profile and click Create Token.\n"
    assert [s.console for s in browser_steps(steps + later)] == [True]

    body = steps + CONSOLE + "\n" + PROMPT.format(rules=STOP)
    assert not {"browser-prompt-missing", "browser-prompt-unsafe"} & set(codes(body))
    # the prompt is there: no second one is drafted
    assert repair_task(body, REF).body.count("**Browser prompt:**") == 1

    bare = steps + CONSOLE + "\n" + PROMPT.format(rules="2. click Done")
    fixed = repair_task(bare, REF)
    assert fixed.applied == ("browser-prompt-unsafe",)
    assert "2. click Done\nRules:\n- Stop and hand over" in fixed.body
    assert repair_task(fixed.body, REF).body == fixed.body


@pytest.mark.parametrize("indent, end", [("   ", ""), ("", "  ")])
def test_stop_rules_go_inside_a_prompt_whose_fence_is_indented_or_spaced(indent, end):
    block = ["```text", "Start at: https://dash.cloudflare.com/x", "1. click Save"]
    block = "\n".join(indent + ln for ln in [*block, "```" + end])
    body = f"{CONSOLE}\n{indent}**Browser prompt:**\n\n{block}\n\nAfter it.\n"
    fixed = repair_task(body, REF)
    assert fixed.applied == ("browser-prompt-unsafe",)
    assert closer._additive(body, fixed.body) == ""
    lines = fixed.body.split("\n")
    first, last = lines.index(indent + "Rules:"), lines.index(indent + "```" + end)
    # inside the block, and as far in as the block, or the list item would end there
    assert first < last < lines.index("After it.")
    assert all(ln.startswith(indent) for ln in lines[first:last])
    assert repair_task(fixed.body, REF).body == fixed.body


HANDS = run_line_text(REF) + "\n\n```bash\nnpm login\n```\n" + VERIFY


def _labels(gh):
    return {lab["name"] for lab in gh.issues[REF]["labels"]}


@pytest.mark.parametrize("before", [["do/run"], ["do/run", "do/hands"]])
def test_a_task_that_now_needs_hands_loses_the_label_that_says_it_does_not(
    monkeypatch, tmp_path, before
):
    """`do/run` and `do/hands` are one answer with two values: never both."""
    monkeypatch.setenv("OPENLOOPS_STATE_DIR", str(tmp_path))
    issue = _issue(HANDS)
    issue["labels"] += [{"name": n} for n in [*before, "irreversible", "mine"]]
    gh = EditGh({REF: issue})
    _, dry = _repair("", gh=gh, dry_run=True)
    assert dry["labels_swapped"] == ["do/run"] and dry["action"] == "would-repair"
    assert gh.writes == []
    _, row = _repair("", gh=gh)
    assert row["labels_swapped"] == ["do/run"] and row["action"] == "repaired"
    assert row["labels_extra"] == ["irreversible"]  # still the owner's to judge
    assert _labels(gh) == {"manual-task", "do/hands", "irreversible", "mine"}
    _, again = _repair("", gh=gh)
    assert again["action"] == "unchanged" and again["labels_swapped"] == []


def test_the_swap_is_one_way_only_when_the_body_gives_the_other(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENLOOPS_STATE_DIR", str(tmp_path))
    issue = _issue("**Ask:** pick one\n**Verify:** none possible\n")
    issue["labels"] += [{"name": "do/hands"}]  # the body has no command: no answer
    gh = EditGh({REF: issue})
    _, row = _repair("", gh=gh)
    assert row["labels_swapped"] == [] and row["labels_extra"] == ["do/hands"]
    assert "do/hands" in _labels(gh)


def test_the_old_label_stays_when_the_new_one_cannot_be_added(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENLOOPS_STATE_DIR", str(tmp_path))

    class NoAdd(closer.GhDeliver):
        def label(self, ref, name, *, add):
            return (False, "HTTP 403") if add else super().label(ref, name, add=add)

        def ensure_label(self, ref, name, *, color, description):
            return False, "HTTP 403"

    issue = _issue(HANDS)
    issue["labels"] += [{"name": "do/run"}]
    gh = EditGh({REF: issue})
    _, row = _repair("", gh=gh, deliver=NoAdd(gh))
    assert row["labels_swapped"] == [] and "HTTP 403" in row["labels_error"]
    assert "do/run" in _labels(gh)


def test_a_body_saved_with_crlf_is_repaired(monkeypatch, tmp_path):
    """GitHub's web editor saves CRLF; `gh`'s plain text output reads it back as LF."""
    monkeypatch.setenv("OPENLOOPS_STATE_DIR", str(tmp_path))

    class TextGh(EditGh):
        def __call__(self, args, *, input=None):
            status, out = super().__call__(args, input=input)
            return status, out.replace("\r\n", "\n")

    body = (SHELL + VERIFY).replace("\n", "\r\n")
    gh, row = _repair("", gh=TextGh({REF: _issue(body)}))
    assert (row["action"], row["applied"]) == ("repaired", ["run-line-missing"]), row
    assert gh.issues[REF]["body"].startswith("**Run it:**")


_CONSOLE = (
    "1. Open https://github.com/settings/tokens and click Generate.\n\n"
    "```text\nPaste this:\n\n    ```bash\n    make\n    ```\n```\n"
)
_PROMPT = "\n**Browser prompt:**\n\n```text\nOpen https://github.com/settings/tokens.\n{stop}```\n"
_STOP_RULE = "Stop and hand over to me when it asks for a password.\n"


def test_a_fence_far_inside_a_block_is_a_line_of_the_block():
    good = _CONSOLE + _PROMPT.format(stop=_STOP_RULE)
    assert not [f for f in codes(good) if f.startswith("browser-prompt")]
    assert repair_task(good, REF).body.count("**Browser prompt:**") == 1
    unsafe = repair_task(_CONSOLE + _PROMPT.format(stop=""), REF)
    assert "browser-prompt-unsafe" in unsafe.applied
    assert unsafe.body.count("**Browser prompt:**") == 1


@pytest.mark.parametrize("body", [_CONSOLE, _CONSOLE + "\n```text\nnever closed\n"])
def test_a_drafted_prompt_is_drafted_once_at_most(body):
    first = repair_task(body, REF)
    assert first.body.count("**Browser prompt:**") <= 1
    assert repair_task(first.body, REF).body == first.body


def test_a_hands_label_a_person_set_is_kept_and_do_run_not_put_beside_it(
    monkeypatch, tmp_path
):
    """The body's first command seems to run unattended; a later one needs the owner."""
    monkeypatch.setenv("OPENLOOPS_STATE_DIR", str(tmp_path))
    body = SHELL + "\n```bash\nnpm login\n```\n" + VERIFY
    issue = _issue(run_line_text(REF) + "\n\n" + body)
    issue["labels"] += [{"name": "do/hands"}]
    gh = EditGh({REF: issue})
    _, row = _repair("", gh=gh)
    assert row["labels_swapped"] == [] and row["labels_added"] == []
    assert row["labels_extra"] == ["do/hands"]
    assert _labels(gh) == {"manual-task", "do/hands"}


def test_the_labels_moved_and_the_ones_that_could_not_be_are_printed():
    from openloops.__main__ import _task_lint_lines

    fixed = {"action": "repaired", "reason": "repaired: marker-not-last",
             "labels_added": ["do/hands"], "labels_swapped": ["do/run"]}  # fmt: skip
    said = _task_lint_lines({"findings": [], "fixed": fixed})
    assert said.endswith("marker-not-last; labels: +do/hands, -do/run")
    failed = {"action": "unchanged", "reason": "nothing", "labels_added": [],
              "labels_swapped": [], "labels_error": "-do/run: HTTP 502"}  # fmt: skip
    said = _task_lint_lines({"findings": [], "fixed": failed})
    assert "HTTP 502" in said and "do/run" in said


def test_a_block_that_holds_a_fence_is_not_reopened_by_the_command_repair():
    """The prose after it opens with a program's word: its real end is no opener."""
    good = _PROMPT.format(stop=_STOP_RULE)
    body = _CONSOLE + "\nopen the page; make | wait for the mail\n" + good
    first = repair_task(body, REF)
    assert first.body.count("**Browser prompt:**") == 1
    assert "fence-untagged" not in first.applied
    assert repair_task(first.body, REF).body == first.body


def test_with_a_block_left_open_the_missing_prompt_is_the_authors():
    (found,) = [
        f
        for f in check_task(_CONSOLE + "\n```text\nnever closed\n", ref=REF)
        if f.code == "browser-prompt-missing"
    ]
    assert found.repair == "author" and "never closed" in found.message


@pytest.mark.parametrize("opener", ["```text title=demo", "```yaml {1,2}", "~~~ text x"])
def test_the_end_of_a_block_with_a_title_is_no_command(opener):
    good = _PROMPT.format(stop=_STOP_RULE)
    body = f"{opener}\nname: demo\n{opener[:3]}\n\nopen the page; make | wait\n\n{good}"
    assert "fence-untagged" not in {f.code for f in check_task(body, ref=REF)}
    first = repair_task(body, REF).body
    assert first.count("**Browser prompt:**") == 1
    assert repair_task(first, REF).body == first


def test_a_command_between_backticks_on_one_line_opens_no_block():
    """GitHub shows it as inline code: an info string holds no backtick."""
    body = (
        "```npm install```\n\n```\ncd ~ && make\n```\n\n"
        "then open the page; wait for the mail\n\n```text\nname: demo\n```\n"
    )
    fixed = repair_task(body, REF).body
    assert "```bash\ncd ~ && make\n```\n" in fixed
    assert fixed.count("```bash") == 1


# ------------------------------------------------------------------- #364: what was left


@pytest.mark.parametrize(
    "line",
    [
        "We will run `a` if it passes, and then run `b` yourself.",
        "We will run `a` and it will fail, then run `b`.",
        "We will run `a` but that may stop, then run `b`.",
        "We will run `a` and it won't pass, then run `b`.",
        "We will run `a`, and then run `b` on tw yourself.",
        "While we run `a` in the background run `b`.",
        "In the background run `b`.",
    ],
)
def test_an_ask_after_the_agents_command_is_the_owners(line):
    """A new subject, `yourself`, or a place before the verb: the step is the owner's."""
    assert "command-inline" in codes(f"**Ask:** do it.\n{line}" + _V)


@pytest.mark.parametrize(
    "line",
    [
        "We will run `a` if it passes, and then run `b`.",
        "We will run `a` and then run `b`.",
        "We will run `a`, paste it, then run `b`.",
        "The background run of `make` failed.",
        "The agent will run `a` and then run `b`. Do the rest yourself.",
        "The error showed up in the background run of `make`.",
        "Nothing changed in the background run: `make` passed.",
        "The agent saw it in the background run (`make`).",
        "We will run `a` and then run `b`, so you do not have to do it yourself.",
        "We will run `a`, then run `b` so you need not do anything yourself.",
        "We will run `a` and then run `b` (no need to run it yourself).",
        "The agent will run `a` and this will refresh the cache, then run `b`.",
        "We will run `a` and this will stop the old server, then run `b`.",
        "We will run `a` and it will break the cache, then run `b` to rebuild it.",
        "We will run `a` and it stops when done, then run `b`.",
        "We will run `a` and in the background run `b`.",
        "The agent will in the background run `b`.",
        "When CI is green the agent will in the background run `b`.",
        "While we run `a` we will in the background run `b`.",
        "We will run `a` and it will fail, then we'll fix it and run `b`.",
        "We will run `a`, then run `b` instead of yourself.",
        "The error showed up in the background run `make` started.",
        "We will run `a` and it may take a while, then run `b`.",
    ],
)
def test_the_agents_second_command_stays_the_agents(line):
    assert "command-inline" not in codes(f"**Ask:** read this.\n{line}" + _V)


@pytest.mark.parametrize("unit", ["a", "a.b", "a, ", "a ", "and ", "then "])
def test_a_long_run_between_two_commands_takes_linear_time(unit):
    """A run without a space was split at each of its characters."""
    import time

    from openloops.task_lint import _owner_runs

    line = "We will run`" + (unit * 20_000)[:20_000] + "` please run `b`."
    start = time.perf_counter()
    _owner_runs(line)
    assert time.perf_counter() - start < 2


@pytest.mark.parametrize(
    "unit",
    ["while ", "while in the background run `a` ", "`a` and it will fail, then run "],
)
def test_long_runs_of_the_new_words_take_linear_time(unit):
    import time

    from openloops.task_lint import _owner_runs

    line = "We will run `a` " + (unit * 20_000)[:20_000] + "in the background run `b`."
    start = time.perf_counter()
    _owner_runs(line)
    assert time.perf_counter() - start < 2
