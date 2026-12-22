"""The last look at a draft before it is published (openloops-lab#77), and the skill's own block run with it."""

import os
import re
import stat
import subprocess
import sys

import pytest

from openloops import skills
from openloops.draft import DraftRefused, clean_draft

KEY = (
    "gh" + "p_" + "Q7w2" * 9
)  # the shape of one; assembled, as this file is scanned too


def test_a_refusal_names_every_place_and_never_the_credential():
    with pytest.raises(DraftRefused) as refused:
        clean_draft({"body": f"token {KEY}"})
    assert "body" in str(refused.value) and KEY not in str(refused.value)
    with pytest.raises(DraftRefused, match=r"title:1  /srv/app\n  body:2  /opt/x/y"):
        clean_draft({"title": "fix /srv/app.", "body": "a\n/opt/x/y"})


@pytest.mark.parametrize(
    "text",
    [
        "<details>\n<summary>What</summary>",
        "Dict<str, int>",
        '<plist version="1.0">',
        "https://example.org/a/b",
        "docs/a/b.md",
        "~/x/y",
    ],
)
def test_what_is_neither_a_placeholder_nor_a_local_path(text):
    assert clean_draft({"body": text}) == {"body": text}


def test_a_reviewed_path_goes_but_a_credential_or_a_placeholder_does_not():
    route = "GET /api/v1/items"
    assert clean_draft({"body": route}, paths_reviewed=True) == {"body": route}
    for text in (f"{route} {KEY}", f"{route} <the real text>"):
        with pytest.raises(DraftRefused):
            clean_draft({"body": text}, paths_reviewed=True)


def _ol(*args, **env):
    return subprocess.run(
        [sys.executable, "-m", "openloops", *map(str, args)],
        capture_output=True,
        text=True,
        env={**os.environ, **env},
    )


def test_the_command_rewrites_every_file_or_none(tmp_path):
    home = os.path.expanduser("~")
    title, body = tmp_path / "title.txt", tmp_path / "body.md"
    title.write_text(f"Fix {home}/x")
    body.write_text("see /srv/app/log")
    done = _ol("task-scrub", title, body)
    assert done.returncode == 1 and "/srv/app/log" in done.stderr
    assert title.read_text() == f"Fix {home}/x"
    body.write_text(f"in {home}/work/a")
    done = _ol(
        "task-scrub",
        title,
        body,
        "--path-variables",
        "WORK,NOT_SET",
        WORK=f"{home}/work/",
    )
    assert done.returncode == 0, done.stderr
    assert (title.read_text(), body.read_text()) == ("Fix ~/x", "in $WORK/a")


@pytest.mark.parametrize("folder", ["/", ".", "src", "/srv", os.path.expanduser("~")])
def test_a_path_variable_names_a_folder_below_home_or_nothing_happens(tmp_path, folder):
    body = tmp_path / "body.md"
    body.write_text("Fix src and a/b. See https://example.org/srv/app")
    done = _ol("task-scrub", body, "--path-variables", "WORK", WORK=folder)
    assert done.returncode == 1 and "$WORK does not name a folder below" in done.stderr
    assert body.read_text() == "Fix src and a/b. See https://example.org/srv/app"


def test_a_long_body_with_a_stray_bracket_is_quick():
    import time

    start = time.perf_counter()
    clean_draft({"body": "<a " + "word " * 13000})
    assert time.perf_counter() - start < 5


def test_a_path_variable_changes_no_refusal_and_its_value_is_never_shown(tmp_path):
    folder = os.path.expanduser("~") + "/vault-secret"
    body = tmp_path / "body.md"
    body.write_text(f"{folder}=Abc123456789defghi0")
    for options in ([], ["--path-variables", "V"]):
        done = _ol("task-scrub", body, *options, V=folder)
        assert done.returncode == 1 and "REFUSED" in done.stderr
    body.write_text("fine")
    done = _ol("task-scrub", body, "--path-variables", "V", V=KEY)
    assert done.returncode == 1 and KEY not in done.stdout + done.stderr


@pytest.mark.parametrize(
    "filler", ["x" * 900, "word " * 180, "a\n" + "x" * 500 + "\nb"]
)
def test_a_long_placeholder_is_still_one(filler):
    with pytest.raises(DraftRefused, match="placeholder"):
        clean_draft({"body": f"<the failure {filler}end>"})


def test_a_path_variable_leaves_what_the_author_wrote_with_a_tilde():
    work = os.path.expanduser("~") + "/work"
    text = f"scp host:~/work/x . ; ls {work}/y"
    assert clean_draft({"body": text}, folders={work: "$WORK"}) == {
        "body": "scp host:~/work/x . ; ls $WORK/y"
    }


def test_two_redirections_some_lines_apart_are_not_a_placeholder():
    text = "mysql app <dump.sql\necho done\necho more\nls >out.txt"
    assert clean_draft({"body": text}) == {"body": text}


def test_brackets_a_blank_line_apart_are_not_a_placeholder():
    text = "if x <y then stop\n\nand 3 > 2"
    assert clean_draft({"body": text}) == {"body": text}


def test_a_failed_write_changes_no_file_and_a_link_is_written_through(tmp_path):
    home = os.path.expanduser("~")
    (tmp_path / "locked").mkdir()
    title, body = tmp_path / "title.txt", tmp_path / "locked" / "body.md"
    title.write_text(f"{home}/a")
    title.chmod(0o600)
    body.write_text(f"{home}/b")
    (tmp_path / "locked").chmod(0o500)
    if os.access(tmp_path / "locked", os.W_OK):
        pytest.skip("this user may write anywhere")
    done = _ol("task-scrub", title, body)
    (tmp_path / "locked").chmod(0o700)
    assert done.returncode == 1 and "Traceback" not in done.stderr
    assert title.read_text() == f"{home}/a"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["locked", "title.txt"]
    link = tmp_path / "link.txt"
    link.symlink_to(title)
    assert _ol("task-scrub", link).returncode == 0
    assert link.is_symlink() and title.read_text() == "~/a"
    assert stat.S_IMODE(title.stat().st_mode) == 0o600
    loop = tmp_path / "loop"
    loop.symlink_to(loop)
    done = _ol("task-scrub", loop)
    assert done.returncode == 1 and "Traceback" not in done.stderr


def test_a_file_that_is_not_text_is_named_and_the_way_out_of_a_path_is(tmp_path):
    odd, route = tmp_path / "odd.md", tmp_path / "route.md"
    odd.write_bytes(b"a\xff")
    route.write_text("GET /api/v1/items")
    assert "odd.md is not UTF-8" in _ol("task-scrub", odd).stderr
    assert "--paths-reviewed" in _ol("task-scrub", route).stderr
    assert _ol("task-scrub", route, "--paths-reviewed").returncode == 0


# -- the block an agent runs -------------------------------------------------------------


@pytest.fixture
def filed(tmp_path):
    """Run the skill's step 7 with a stand-in ``gh``; returns ``(run, what gh was asked)``."""
    if os.name == "nt":
        pytest.skip("the skill's block is for a POSIX shell")
    bin_dir, log = tmp_path / "bin", tmp_path / "gh.log"
    bin_dir.mkdir()
    scripts = {
        "gh": f'printf "%s " "$@" >> "{log}"; echo >> "{log}"\n'
        f'while [ $# -gt 0 ]; do [ "$1" = --body-file ] && cat "$2" >> "{log}"; shift; done\n'
        "echo https://github.com/OWNER/REPO/issues/7",
        "ol": f'exec "{sys.executable}" -m openloops "$@"',
    }
    for name, text in scripts.items():
        (bin_dir / name).write_text(f"#!/bin/bash\n{text}\n")
        (bin_dir / name).chmod(stat.S_IRWXU)
    text = (skills.skills_dir() / "openloops-needs-human" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    (block,) = [
        b
        for b in re.findall(r"```bash\n(.*?)```\n", text, re.S)
        if "gh issue create" in b
    ]

    def run(*, without="", **fill):
        assert without in block
        script = block.replace(without, "", 1)
        for start, value in fill.items():
            script, n = re.subn(rf"<{start}[^<>]*>", lambda m: value, script)
            assert n, start
        env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
        done = subprocess.run(
            ["bash", "-c", script],
            capture_output=True,
            text=True,
            env=env,
            cwd=tmp_path,
        )
        return done, log.read_text() if log.exists() else ""

    return run


FILLED = {
    "the ask": "Set the token on o/r",
    "one line, imperative": "set it",
    "command whose": "gh secret list -R o/r",
    "a plain URL": "https://github.com/o/r/actions",
    'one line, or "Nothing"': "Nothing",
    "the failure": "it failed",
}


def test_the_block_files_a_clean_draft(filed):
    home = os.path.expanduser("~")
    done, asked = filed(**{**FILLED, "the failure": f"in {home}/x"})
    assert (
        "issue create --repo OWNER/REPO --label manual-task --title Set the token on o/r"
        in asked
    ), done.stderr
    assert "in ~/x" in asked and home not in asked.split("issue view")[0]


@pytest.mark.parametrize(
    "bad",
    [
        {"the failure": f"with {KEY}"},
        {"the failure": "in /srv/app/log"},
        {"the failure": "<what you saw>"},
        {"the failure": "<what you saw,\nand why>"},
        {"command whose": "rm -rf build"},
    ],
)
def test_the_block_files_nothing_when_the_draft_is_refused(filed, bad):
    done, asked = filed(**{**FILLED, **bad})
    assert done.returncode != 0 and "issue create" not in asked


def test_the_block_files_nothing_when_the_marker_is_not_the_last_line(filed):
    done, asked = filed(without="\n<!-- needs-human -->", **FILLED)
    assert done.returncode != 0 and "the marker" in done.stdout and asked == ""
