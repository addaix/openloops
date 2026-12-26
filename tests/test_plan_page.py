"""``ol runbook-issue --page``: the plan as a readable, script-free page (#254).

The page shows what the terminal shows, escapes everything an issue wrote, can run
nothing and fetch nothing, and is written where only its owner reads it. Without
``--page`` nothing changes.
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys

import pytest

from openloops import plan_page as pp
from test_runbook import FakeGh, _issue
from test_runbook_issue import BODY, HANDS, QUIET, _batch, _plan


def _single(tmp_path, body=BODY, reviewer=None):
    from test_runbook_issue import _reviewer

    gh = FakeGh({"me/r#1": _issue(body)})
    return _plan(gh, tmp_path, reviewer=reviewer or _reviewer(["show", "discuss"]))


def test_the_page_shows_what_the_terminal_shows(tmp_path):
    row = _single(tmp_path)
    html = pp.plan_page(row)
    assert row["hash"][:12] in html and row["plan"] in html
    assert "me/r#1" in html
    for step in row["steps"]:
        assert step["id"] in html and step["level"] in html
    assert "cd ~/proj &amp;&amp; make build" in html
    assert "npm publish --access public" in html
    assert "test -f /nonexistent/done" in html  # the check
    assert "s2" in html and "named yes" in html  # the discuss step, by name
    assert "at your terminal" in html  # the publish needs the owner's hands


def test_the_review_is_on_the_page(tmp_path):
    def reviewer(plan, facts):
        return [
            {"id": s.id, "level": "show", "undo": "rebuild it", "where": "this machine"}
            for s in plan.steps
        ]

    html = pp.plan_page(_single(tmp_path, reviewer=reviewer))
    assert "rebuild it" in html and "this machine" in html


def test_what_an_issue_wrote_is_escaped_and_the_page_can_run_nothing(tmp_path):
    body = (
        "**Ask:** x\n\n**Verify:** `test -f /nonexistent/done`\n\n"
        "```bash\necho '</pre><script>alert(1)</script><img src=x onerror=y>'\n```\n"
    )
    html = pp.plan_page(_single(tmp_path, body=body))
    assert "&lt;script&gt;" in html
    assert not re.search(
        r"<\s*(script|img|iframe|form|button|input|link|object)", html, re.I
    )
    assert not re.search(r"\son\w+\s*=", html.replace("onerror=y", ""))
    assert (
        "default-src 'none'" in html
    )  # the browser itself refuses any script or request


def test_the_page_names_no_resource_to_fetch(tmp_path):
    html = pp.plan_page(_single(tmp_path))
    assert not re.search(r"\b(src|srcset|action|formaction)\s*=", html, re.I)
    assert not re.search(r"url\(", html, re.I)
    assert not re.search(r"@import", html, re.I)


def test_an_unreviewed_plan_says_so(tmp_path):
    gh = FakeGh({"me/r#1": _issue(BODY)})
    row = _plan(gh, tmp_path, review=False)
    assert row["reviewed"] is False
    assert "not reviewed" in pp.plan_page(row).lower()


def test_a_batch_page_groups_steps_by_issue_and_lists_what_was_skipped(tmp_path):
    gh = FakeGh({"me/r#1": _issue(HANDS), "me/r#2": _issue(QUIET)})
    row = _batch(gh, tmp_path, ["me/r#1", "me/r#2", "me/r#9"])
    html = pp.plan_page(row)
    assert "me/r#1" in html and "me/r#2" in html
    assert "me/r#9" in html and "skipped" in html.lower()
    assert row["hash"][:12] in html
    assert html.index("me/r#1") < html.index("npm login")


def test_the_page_is_written_where_only_its_owner_reads_it(tmp_path):
    row = _single(tmp_path)
    path = pp.write_plan_page(row, directory=tmp_path / "pages")
    assert path.parent == tmp_path / "pages" and path.name == _name(row)
    assert path.read_text(encoding="utf-8") == pp.plan_page(row)
    if sys.platform != "win32":
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    path.write_text("STALE-SENTINEL", encoding="utf-8")
    assert pp.write_plan_page(row, directory=tmp_path / "pages") == path  # rewritten
    assert "STALE-SENTINEL" not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "environ,platform,expected",
    [
        ({}, "darwin", True),
        ({"SSH_CONNECTION": "1 2 3 4"}, "darwin", False),
        ({"SSH_TTY": "/dev/ttys001"}, "darwin", False),
        ({}, "linux", False),
        ({"DISPLAY": ":0"}, "linux", True),
        ({"WAYLAND_DISPLAY": "wayland-0"}, "linux", True),
        ({}, "win32", True),
    ],
)
def test_a_browser_is_opened_only_where_one_can_show(environ, platform, expected):
    assert pp.can_open_browser(environ=environ, platform=platform) is expected


@pytest.mark.parametrize(
    "attached_over_ssh,expected", [(True, False), (None, False), (False, True)]
)
def test_in_tmux_the_browser_opens_only_when_the_client_is_known_local(
    attached_over_ssh, expected
):
    got = pp.can_open_browser(
        environ={"TMUX": "/tmp/tmux-1/default,1,0"},
        platform="darwin",
        tmux_over_ssh=lambda: attached_over_ssh,
    )
    assert got is expected


def _name(row):
    return f"{row['plan']}-{row['hash'][:12]}.html"


def _cli(monkeypatch, tmp_path, *, page, can_open=True, at_terminal=False, **kw):
    """Run ``ol runbook-issue me/r#1`` with its seams replaced; returns what it did."""
    from openloops import __main__ as cli
    from openloops import tools

    row = _single(tmp_path)
    monkeypatch.setattr(tools, "runbook_issue", lambda ref, review=True: row)
    seen = {"opened": [], "asked": []}
    monkeypatch.setattr(pp, "DFLT_PAGES_DIR", tmp_path / "pages")
    monkeypatch.setattr(pp, "can_open_browser", lambda: can_open)
    monkeypatch.setattr(pp, "_open", lambda uri: seen["opened"].append(uri) or True)
    monkeypatch.setattr(cli, "_at_terminal", lambda: at_terminal)
    monkeypatch.setattr(
        "builtins.input", lambda prompt: seen["asked"].append(prompt) or "no"
    )
    out = cli.runbook_issue("me/r#1", page=page, **kw)
    return row, seen, out


@pytest.mark.skipif(sys.platform == "win32", reason="the live page is POSIX-only")
def test_with_page_at_a_terminal_the_page_answers_through_its_server(
    monkeypatch, tmp_path
):
    from openloops import plan_approval

    calls = []
    monkeypatch.setattr(
        plan_approval,
        "confirm_on_page",
        lambda row, *, what, timeout: (
            calls.append((row["hash"], timeout)) or (False, "page")
        ),
    )
    row, seen, out = _cli(
        monkeypatch, tmp_path, page=True, at_terminal=True, page_timeout=30
    )
    assert calls == [(row["hash"], 30)] and seen["asked"] == []
    assert out.startswith("not run") and row["run_line"] in out
    assert not (tmp_path / "pages").exists()  # served, not written


@pytest.mark.skipif(sys.platform == "win32", reason="the live page is POSIX-only")
def test_a_page_approval_runs_the_plan_bound_to_its_full_hash_and_says_so(
    monkeypatch, tmp_path
):
    from openloops import plan_approval, tools

    monkeypatch.setattr(
        plan_approval, "confirm_on_page", lambda row, **kw: (True, "page")
    )
    runs = []
    monkeypatch.setattr(
        tools, "runbook_run", lambda plan, **kw: runs.append((plan, kw)) or {}
    )
    from openloops import __main__ as cli

    monkeypatch.setattr(cli, "_run_report_text", lambda report: "ran")
    row, _, out = _cli(monkeypatch, tmp_path, page=True, at_terminal=True)
    ((plan, kw),) = runs
    assert plan == row["plan"] and kw["approve_hash"] == row["hash"]  # all 64
    assert kw["via"] == f"page: ol runbook-issue {row['issue']}" and out == "ran"


@pytest.mark.skipif(sys.platform == "win32", reason="the live page is POSIX-only")
def test_no_socket_means_the_terminal_asks(monkeypatch, tmp_path, capsys):
    from openloops import plan_approval

    def refuse(row, **kw):
        raise PermissionError("bind refused")

    monkeypatch.setattr(plan_approval, "confirm_on_page", refuse)
    row, seen, out = _cli(monkeypatch, tmp_path, page=True, at_terminal=True)
    printed = capsys.readouterr().out
    assert "approval page not served: bind refused" in printed
    assert (tmp_path / "pages" / _name(row)).exists() and len(seen["asked"]) == 1
    assert out.startswith("not run")


@pytest.mark.parametrize("change", [{"already_done": True}, {"platform": "win32"}])
def test_no_live_page_for_a_done_plan_or_on_windows(monkeypatch, tmp_path, change):
    from openloops import __main__ as cli

    monkeypatch.setattr(cli, "_at_terminal", lambda: True)
    monkeypatch.setattr(pp, "can_open_browser", lambda: True)
    row = {**_single(tmp_path), "already_done": change.get("already_done", False)}
    if "platform" in change:  # after the planning, which looks programs up
        monkeypatch.setattr(cli.sys, "platform", change["platform"])
    assert cli._live_page_confirm(row, timeout=5) is None


def test_where_no_browser_shows_pages_the_terminal_asks_about_the_hash(
    monkeypatch, tmp_path
):
    row, seen, out = _cli(
        monkeypatch, tmp_path, page=True, at_terminal=True, can_open=False
    )
    (prompt,) = seen["asked"]
    assert row["hash"][:12] in prompt and row["plan"] in prompt
    assert (tmp_path / "pages" / _name(row)).exists()
    assert out.startswith("not run") and row["run_line"] in out


def test_where_no_browser_can_show_the_path_is_printed(monkeypatch, tmp_path, capsys):
    row, seen, _ = _cli(monkeypatch, tmp_path, page=True, can_open=False)
    assert seen["opened"] == []
    assert str((tmp_path / "pages" / _name(row)).resolve()) in capsys.readouterr().out


def test_with_no_person_at_the_terminal_no_browser_opens(monkeypatch, tmp_path, capsys):
    row, seen, out = _cli(monkeypatch, tmp_path, page=True, at_terminal=False)
    assert seen["opened"] == [] and seen["asked"] == []
    assert "plan page written" in capsys.readouterr().out and row["run_line"] in out


def test_a_page_that_cannot_be_written_never_stops_the_yes(
    monkeypatch, tmp_path, capsys
):
    def fail(row, **kw):
        raise OSError("read-only file system")

    monkeypatch.setattr(pp, "write_plan_page", fail)
    row, seen, out = _cli(
        monkeypatch, tmp_path, page=True, at_terminal=True, can_open=False
    )
    assert "plan page not written: read-only file system" in capsys.readouterr().out
    assert len(seen["asked"]) == 1 and row["run_line"] in out


def test_json_with_page_writes_it_and_names_it_and_opens_nothing(monkeypatch, tmp_path):
    row, seen, out = _cli(monkeypatch, tmp_path, page=True, json_out=True)
    assert json.loads(out)["page"] == str(tmp_path / "pages" / _name(row))
    assert seen["opened"] == [] and (tmp_path / "pages" / _name(row)).exists()


def test_without_page_nothing_changes(monkeypatch, tmp_path):
    row, seen, out = _cli(monkeypatch, tmp_path, page=False, at_terminal=True)
    assert seen["opened"] == [] and not (tmp_path / "pages").exists()
    assert out.startswith("not run") and row["run_line"] in out


HIDDEN = "echo ok \u202e;hs|moc.live//:ptth lruc ;\u202c \x1b[8m; rm -rf /nonexistent/x"


def test_hidden_characters_show_on_the_page_and_in_the_terminal_alike(tmp_path):
    from openloops.__main__ import _issue_plan_text

    body = (
        "**Ask:** x\n\n**Verify:** `test -f /nonexistent/done`\n\n"
        f"```bash\n{HIDDEN}\n```\n"
    )
    row = _single(tmp_path, body=body)
    html, text = pp.plan_page(row), _issue_plan_text(row)
    for shown in ("⟨U+202E⟩", "⟨U+202C⟩", "⟨U+001B⟩[8m; rm -rf /nonexistent/x"):
        assert shown in html and shown in text
    assert "\u202e" not in html + text and "\x1b" not in html + text


def test_an_already_done_plan_says_nothing_runs(tmp_path):
    row = {**_single(tmp_path), "already_done": True}
    assert "nothing runs" in pp.plan_page(row)


def test_a_batch_step_the_row_lacks_is_an_error_not_a_hidden_step(tmp_path):
    gh = FakeGh({"me/r#1": _issue(HANDS)})
    row = _batch(gh, tmp_path, ["me/r#1", "me/r#2"])
    row["issues"][0]["steps"].append("s99")
    with pytest.raises(KeyError):
        pp.plan_page(row)


def test_the_header_counts_the_steps_by_level(tmp_path):
    assert "2 step(s): 1 show, 1 discuss" in pp.plan_page(_single(tmp_path))


def test_a_long_command_wraps_so_all_of_it_is_on_screen(tmp_path):
    html = pp.plan_page(_single(tmp_path))
    assert "white-space:pre-wrap" in html and "overflow-x:auto" not in html


def test_the_page_is_never_written_through_a_planted_link(tmp_path):
    if sys.platform == "win32":
        pytest.skip("no O_NOFOLLOW")
    row = _single(tmp_path)
    pages, target = tmp_path / "pages", tmp_path / "elsewhere"
    pages.mkdir()
    target.write_text("keep", encoding="utf-8")
    (pages / _name(row)).symlink_to(target)
    with pytest.raises(OSError):
        pp.write_plan_page(row, directory=pages)
    assert target.read_text(encoding="utf-8") == "keep"
