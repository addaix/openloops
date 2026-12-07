"""``ol runbook-issue --page``: the plan as a readable, script-free page (#254).

The page shows what the terminal shows, escapes everything an issue wrote, can run
nothing and fetch nothing, and is written where only its owner reads it. Without
``--page`` nothing changes.
"""

from __future__ import annotations

import os
import re
import stat
import sys

import pytest

from openloops import plan_page as pp
from test_runbook import FakeGh, _issue
from test_runbook_issue import BODY, QUIET, _batch, _plan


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
    gh = FakeGh({"me/r#1": _issue(BODY), "me/r#2": _issue(QUIET)})
    row = _batch(gh, tmp_path, ["me/r#1", "me/r#2", "me/r#9"])
    html = pp.plan_page(row)
    assert "me/r#1" in html and "me/r#2" in html
    assert "me/r#9" in html and "skipped" in html.lower()
    assert row["hash"][:12] in html
    assert html.index("me/r#1") < html.index("npm publish")


def test_the_page_is_written_where_only_its_owner_reads_it(tmp_path):
    row = _single(tmp_path)
    path = pp.write_plan_page(row, directory=tmp_path / "pages")
    assert path.parent == tmp_path / "pages" and path.name == f"{row['plan']}.html"
    assert path.read_text(encoding="utf-8") == pp.plan_page(row)
    if sys.platform != "win32":
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    path.write_text("old", encoding="utf-8")
    assert pp.write_plan_page(row, directory=tmp_path / "pages") == path  # rewritten
    assert "old" not in path.read_text(encoding="utf-8")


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


def _cli(monkeypatch, tmp_path, *, page, environ):
    from openloops import __main__ as cli
    from openloops import tools

    row = _single(tmp_path)
    monkeypatch.setattr(tools, "runbook_issue", lambda ref, review=True: row)
    opened = []
    monkeypatch.setattr(pp, "DFLT_PAGES_DIR", tmp_path / "pages")
    monkeypatch.setattr(pp, "_open", lambda uri: opened.append(uri) or True)
    monkeypatch.setattr(pp.os, "environ", environ)
    out = (
        cli.runbook_issue("me/r#1", page=page) if page else cli.runbook_issue("me/r#1")
    )
    return row, opened, out


def test_with_page_the_plan_opens_in_the_browser_and_the_terminal_still_asks(
    monkeypatch, tmp_path, capsys
):
    row, opened, out = _cli(
        monkeypatch, tmp_path, page=True, environ={"DISPLAY": ":0", "HOME": "/h"}
    )
    assert opened == [(tmp_path / "pages" / f"{row['plan']}.html").as_uri()]
    assert row["run_line"] in out  # not a tty here: the line to run it, as today


def test_over_ssh_the_page_is_written_and_its_path_printed(
    monkeypatch, tmp_path, capsys
):
    row, opened, out = _cli(
        monkeypatch, tmp_path, page=True, environ={"SSH_CONNECTION": "a b c d"}
    )
    assert opened == []
    assert str(tmp_path / "pages" / f"{row['plan']}.html") in capsys.readouterr().out


def test_without_page_nothing_changes(monkeypatch, tmp_path, capsys):
    row, opened, out = _cli(
        monkeypatch, tmp_path, page=False, environ={"DISPLAY": ":0"}
    )
    assert opened == [] and not (tmp_path / "pages").exists()
    assert row["run_line"] in out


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
    (pages / f"{row['plan']}.html").symlink_to(target)
    with pytest.raises(OSError):
        pp.write_plan_page(row, directory=pages)
    assert target.read_text(encoding="utf-8") == "keep"
