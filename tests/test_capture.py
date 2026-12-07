"""The capture inbox, slice 1 (#268): captures into the pile from a notes file, idempotent
and removed from the file only after they are read back from the pile; a capture plan for
typed text; a paste-ready text to dispatch one capture to a session.

What it pins: items are split on lines holding only dashes (em or en) and whitespace; an
item's key is its normalised text, carried as a hidden marker in the pile body; a key
already on the pile (open or closed) is never captured again; removal from the file
happens only for keys read back from the pile, never for what a plan just sent, and never
when the file changed since it was read; the default changes nothing.
"""

from __future__ import annotations

import json
import os
import stat

import pytest

from openloops import capture

NOTES = """first idea: a pile app

—

second, on
two lines
  ——
third — with a dash inside
–
"""


def _gh(issues=(), *, visibility="PRIVATE", outside=0):
    """A fake gh: the pile's issues (any state) for the read-back, its visibility."""
    calls = []

    def run(args, *, timeout=None):
        calls.append(list(args))
        if args[:2] == ["repo", "view"]:
            return visibility + "\n"
        if args[0] == "api" and "collaborators" in " ".join(args):
            return f"{outside}\n"
        if args[:2] == ["api", "graphql"]:
            nodes = [{"body": b, "url": u, "state": s} for b, u, s in issues]
            return json.dumps(
                {
                    "data": {
                        "repository": {
                            "issues": {
                                "nodes": nodes,
                                "pageInfo": {"hasNextPage": False, "endCursor": None},
                            }
                        }
                    }
                }
            )
        raise AssertionError(f"unexpected gh call {args}")

    run.calls = calls
    return run


def _on_pile(text, n, state="OPEN"):
    key = capture.capture_key(text)
    body = f"{text}\n\n{capture.capture_marker(key, source='notes')}"
    return body, f"https://github.com/me/_pile/issues/{n}", state


# ------------------------------------------------------------------ splitting, keys


def test_items_are_split_on_dash_only_lines():
    got = [n.text for n in capture.split_notes(NOTES)]
    assert got == [
        "first idea: a pile app",
        "second, on\ntwo lines",
        "third — with a dash inside",
    ]


def test_hyphen_rules_and_frontmatter_are_not_separators():
    text = "---\ntitle: x\n---\nbody\n- a list item\n--\nmore"
    assert len(capture.split_notes(text)) == 1


def test_the_key_ignores_whitespace_noise_but_not_words():
    a = capture.capture_key("call  Bob\n\n about zodal ")
    assert a == capture.capture_key("call Bob about zodal")
    assert a != capture.capture_key("call Rob about zodal")
    assert len(a) == 16


def test_a_marker_round_trips_and_nothing_else_parses():
    line = capture.capture_marker("0123456789abcdef", source="notes")
    assert capture.parse_capture_marker(line) == {
        "key": "0123456789abcdef",
        "source": "notes",
    }
    for bad in (
        "",
        "<!-- openloops-capture {} -->",
        '<!-- openloops-capture {"v": 2, "key": "0123456789abcdef", "source": "notes"} -->',
        '<!-- openloops-capture {"v": 1, "key": "short", "source": "notes"} -->',
        '<!-- openloops-capture {"v": 1, "key": "0123456789abcdef", "source": "mars"} -->',
    ):
        assert capture.parse_capture_marker(bad) is None
    with pytest.raises(ValueError):
        capture.capture_marker("0123456789abcdef", source="mars")


# --------------------------------------------------------------------- the plan


def test_a_typed_capture_is_one_create_step_on_the_pile():
    step = capture.capture_step(
        "call Bob\nabout zodal", repo="me/_pile", source="typed"
    )
    assert step["op"] == "create_issue" and step["repo"] == "me/_pile"
    assert step["labels"] == ["pile"]
    assert step["title"] == "call Bob"
    assert step["body"].startswith("call Bob\nabout zodal\n")
    last = step["body"].rstrip("\n").split("\n")[-1]
    assert capture.parse_capture_marker(last)["source"] == "typed"


def test_a_long_first_line_makes_a_short_title():
    step = capture.capture_step("x" * 300, repo="me/_pile", source="typed")
    assert len(step["title"]) <= capture.MAX_TITLE


def test_the_import_plan_captures_only_what_the_pile_lacks():
    notes = capture.split_notes(NOTES)
    on_pile = capture.keys_in([_on_pile("first idea: a pile app", 7, "CLOSED")])
    got = capture.import_plan(notes, captured=on_pile, repo="me/_pile")
    assert [s["title"] for s in got["capture"]] == [
        "second, on",
        "third — with a dash inside",
    ]
    assert got["captured"] == [
        {"key": notes[0].key, "url": "https://github.com/me/_pile/issues/7", "line": 1}
    ]


def test_the_same_item_twice_in_a_file_is_captured_once():
    notes = capture.split_notes("same\n—\nsame\n—\nother")
    got = capture.import_plan(notes, captured={}, repo="me/_pile")
    assert [s["title"] for s in got["capture"]] == ["same", "other"]


# -------------------------------------------------------- removing from the file


def test_removal_keeps_everything_but_the_captured_items():
    notes = capture.split_notes(NOTES)
    kept, removed = capture.without(NOTES, {notes[1].key})
    assert removed == 1
    assert [n.text for n in capture.split_notes(kept)] == [
        "first idea: a pile app",
        "third — with a dash inside",
    ]
    assert "two lines" not in kept


def test_removing_every_item_leaves_an_empty_file():
    keys = {n.key for n in capture.split_notes(NOTES)}
    kept, removed = capture.without(NOTES, keys)
    assert removed == 3 and kept.strip() == ""


def _import(path, run, **kw):
    return capture.import_notes(
        path, repo="me/_pile", run_gh=run, backups_dir=path.parent / "bk", **kw
    )


def test_by_default_the_import_changes_nothing(tmp_path):
    path = tmp_path / "notes.md"
    path.write_text(NOTES)
    row = _import(path, _gh([_on_pile("first idea: a pile app", 7)]))
    assert path.read_text() == NOTES
    assert len(row["capture"]) == 2 and len(row["captured"]) == 1
    assert row["removed"] == 0


def test_only_items_read_back_from_the_pile_leave_the_file(tmp_path):
    path = tmp_path / "notes.md"
    path.write_text(NOTES)
    row = _import(
        path, _gh([_on_pile("first idea: a pile app", 7)]), remove_captured=True
    )
    assert row["removed"] == 1
    assert [n.text for n in capture.split_notes(path.read_text())] == [
        "second, on\ntwo lines",
        "third — with a dash inside",
    ]
    (backup,) = (tmp_path / "bk").iterdir()
    assert backup.read_text() == NOTES
    assert stat.S_IMODE(os.stat(backup).st_mode) == 0o600


def test_nothing_is_removed_when_the_pile_cannot_be_read(tmp_path):
    path = tmp_path / "notes.md"
    path.write_text(NOTES)

    def broken(args, *, timeout=None):
        if args[:2] == ["repo", "view"]:
            return "PRIVATE\n"
        if "collaborators" in " ".join(args):
            return "0\n"
        raise RuntimeError("HTTP 502")

    with pytest.raises(RuntimeError):
        _import(path, broken, remove_captured=True)
    assert path.read_text() == NOTES


def test_a_file_changed_since_it_was_read_is_not_rewritten(tmp_path, monkeypatch):
    path = tmp_path / "notes.md"
    path.write_text(NOTES)
    run = _gh([_on_pile("first idea: a pile app", 7)])

    def typing_meanwhile(args, *, timeout=None):
        out = run(args, timeout=timeout)
        if args[:2] == ["api", "graphql"]:
            path.write_text(NOTES + "a new line typed meanwhile\n")
        return out

    row = _import(path, typing_meanwhile, remove_captured=True)
    assert row["removed"] == 0 and "changed" in row["reason"]
    assert path.read_text().endswith("a new line typed meanwhile\n")


def test_a_pile_that_is_not_private_gets_nothing(tmp_path):
    path = tmp_path / "notes.md"
    path.write_text(NOTES)
    with pytest.raises(ValueError, match="not a private"):
        _import(path, _gh(visibility="PUBLIC"))


def test_a_link_is_not_followed(tmp_path):
    real = tmp_path / "real.md"
    real.write_text(NOTES)
    link = tmp_path / "notes.md"
    link.symlink_to(real)
    with pytest.raises(ValueError, match="link"):
        _import(link, _gh())


# ------------------------------------------------------------- copy for dispatch


def test_the_dispatch_text_is_the_words_and_where_to_sign_back():
    from openloops.pile import parse_item

    item = parse_item(
        {
            "number": 12,
            "title": "call Bob",
            "body": "call Bob about zodal\n\n"
            + capture.capture_marker("0123456789abcdef", source="voice"),
            "labels": [{"name": "pile"}],
            "createdAt": "2026-12-05T10:00:00Z",
            "url": "https://github.com/me/_pile/issues/12",
        }
    )
    text = capture.dispatch_text(item, repo="me/_pile")
    assert text.startswith("call Bob about zodal\n")
    assert "openloops-capture" not in text
    assert "me/_pile#12" in text and "ol pile-sign" in text


def test_the_pile_reads_a_capture_without_its_hidden_key():
    from openloops.pile import parse_item

    marker = capture.capture_marker("0123456789abcdef", source="notes")
    item = parse_item(
        {
            "number": 1,
            "title": "t",
            "body": f"words\n\n{marker}\n",
            "labels": [],
            "createdAt": "2026-12-05T10:00:00Z",
            "url": "u",
        }  # fmt: skip
    )
    assert item.said == "words"


def test_the_dispatched_surfaces_only_plan_and_read():
    """`--remove-captured` rewrites a local file: only the CLI reaches it."""
    import inspect

    from openloops import tools

    for f in (tools.pile_capture, tools.pile_import, tools.pile_copy):
        assert f in tools._dispatch_funcs
        assert "remove_captured" not in inspect.signature(f).parameters
