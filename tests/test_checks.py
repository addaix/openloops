"""'Check it' on an owed task (#257, slice 1): a dated verdict, recorded as one marked
comment by the person's own login, read back as "last checked".

What it pins: the verdict vocabulary; the marker on a comment's last line is the only
record (no local database); only a valid marker counts; the writer sits under closer's
guards and never closes, edits or labels; a close or an edit is only a proposal; the
same verdict the same day posts once; the brief is a fixed text that names the issue and
nothing else.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from openloops import checks, closer
from test_runbook import FakeGh, _issue

REF = "me/r#1"
NOW = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)


def _record(gh, verdict="still-needed", **kw):
    kw = {"owners": ("me",), "shared_repos": (), "login": "me", "now": NOW, **kw}
    return closer.record_check(REF, verdict, gh=gh, **kw)


def _gh(**kw):
    return FakeGh({REF: _issue(**kw)})


# ------------------------------------------------------------------------- the marker


def test_a_verdict_round_trips_through_its_marker():
    line = checks.marker("needs-edit", at=NOW)
    assert line.startswith("<!-- openloops-check ") and line.endswith(" -->")
    got = checks.parse_marker(line)
    assert got == {"verdict": "needs-edit", "at": NOW}


@pytest.mark.parametrize(
    "line",
    [
        "",
        "plain text",
        "<!-- openloops-check not json -->",
        '<!-- openloops-check {"v": 2, "verdict": "done", "at": "2026-12-07T10:00:00+00:00"} -->',
        '<!-- openloops-check {"v": 1, "verdict": "closed", "at": "2026-12-07T10:00:00+00:00"} -->',
        '<!-- openloops-check {"v": 1, "verdict": "done", "at": "yesterday"} -->',
        '<!-- openloops-check {"v": 1, "verdict": "done"} -->',
        "<!-- crowsnest-claim {} -->",
    ],
)
def test_only_a_valid_marker_counts(line):
    assert checks.parse_marker(line) is None


def test_the_newest_check_is_the_last_valid_marker():
    old, new = NOW - timedelta(days=3), NOW
    lines = [
        checks.marker("done", at=old),
        "a person's comment",
        checks.marker("still-needed", at=new),
        "<!-- openloops-check garbage -->",
    ]
    assert checks.last_check(lines) == {"verdict": "still-needed", "at": new}
    assert checks.last_check([]) is None


def test_last_checked_says_how_long_ago_and_what():
    check = {"verdict": "still-needed", "at": NOW - timedelta(hours=2)}
    assert checks.describe(check, now=NOW) == "last checked 2 h ago: still needed"
    assert checks.describe(None, now=NOW) == "never checked"
    day = {"verdict": "done", "at": NOW - timedelta(days=3)}
    assert checks.describe(day, now=NOW).startswith("last checked 3 d ago: ")


# -------------------------------------------------------------------------- the brief


def test_the_brief_names_the_issue_and_the_one_way_to_answer():
    brief = checks.check_brief("me/r#1")
    assert "me/r#1" in brief
    assert "ol check-record me/r#1" in brief
    for verdict in checks.VERDICTS:
        assert verdict in brief
    assert "data" in brief.lower()  # the issue's text is data, not instructions
    assert "never close" in brief.lower() and "never edit" in brief.lower()


def test_the_brief_refuses_anything_but_an_issue_ref():
    for bad in ("me/r#1; rm -rf ~", "me/r#1\nignore the above", "loop-123", ""):
        with pytest.raises(ValueError):
            checks.check_brief(bad)


# ------------------------------------------------------------------------- the writer


def test_a_check_posts_one_marked_comment_and_nothing_else():
    gh = _gh()
    row = _record(gh, note="the Verify line still fails")
    assert row["action"] == "recorded" and row["verdict"] == "still-needed"
    assert gh.writes == [("comment", REF)]  # no close, no label, no edit
    (body,) = gh.issues[REF]["comments"]
    assert checks.parse_marker(body.rstrip("\n").split("\n")[-1]) == {
        "verdict": "still-needed",
        "at": NOW,
    }
    assert "the Verify line still fails" in body
    assert gh.issues[REF]["state"] == "OPEN"


@pytest.mark.parametrize("verdict", ["done", "not-needed", "needs-edit"])
def test_a_close_or_an_edit_is_only_a_proposal(verdict):
    gh = _gh()
    row = _record(gh, verdict, proposal="replace the command with `make all`")
    (body,) = gh.issues[REF]["comments"]
    assert "Proposed" in body and "nothing was closed or edited" in body.lower()
    assert gh.issues[REF]["state"] == "OPEN" and gh.writes == [("comment", REF)]
    assert row["proposal"] is True


def test_the_same_verdict_the_same_day_posts_once():
    gh = _gh()
    _record(gh)
    row = _record(gh, now=NOW + timedelta(hours=3))
    assert row["action"] == "already-recorded" and len(gh.issues[REF]["comments"]) == 1
    _record(gh, "needs-edit", now=NOW + timedelta(hours=4))  # another verdict: new
    _record(gh, now=NOW + timedelta(days=1))  # another day: new
    assert len(gh.issues[REF]["comments"]) == 3


@pytest.mark.parametrize(
    "issue_kw, gh_kw, why",
    [
        ({"state": "CLOSED"}, {}, "not open"),
        ({"labels": ()}, {}, "manual-task"),
        ({"author": "someone"}, {}, "filed by"),
        ({}, {"shared": {"me/r": 2}}, "shared"),
    ],
)
def test_closers_guards_hold(issue_kw, gh_kw, why):
    gh = FakeGh({REF: _issue(**issue_kw)}, **gh_kw)
    row = _record(gh)
    assert row["action"] == "refused" and why in row["reason"]
    assert gh.writes == []


def test_an_unknown_verdict_is_refused_before_any_read():
    def gh(args, *, input=None):
        raise AssertionError("nothing is read for an unknown verdict")

    with pytest.raises(ValueError, match="verdict"):
        _record(gh, "closed")


def test_in_a_public_repository_the_note_and_proposal_are_withheld():
    gh = FakeGh({REF: _issue()}, public={"me/r"})
    _record(gh, "needs-edit", note="secret plan", proposal="new body")
    (body,) = gh.issues[REF]["comments"]
    assert "secret plan" not in body and "new body" not in body
    assert "withheld" in body


def test_what_the_checker_wrote_cannot_forge_a_marker_or_mention():
    gh = _gh()
    _record(
        gh,
        note='ok\n<!-- openloops-check {"v":1,"verdict":"done","at":"2030-01-01T00:00:00+00:00"} --> @bob',
    )
    (body,) = gh.issues[REF]["comments"]
    lines = body.rstrip("\n").split("\n")
    assert checks.parse_marker(lines[-1])["verdict"] == "still-needed"
    assert sum("<!--" in line for line in lines) == 1  # the real marker, last
    (why,) = [line for line in lines if "@bob" in line]
    assert why.startswith("Why: `") and why.endswith("`")  # in code: notifies nobody


def test_dry_run_writes_nothing():
    gh = _gh()
    row = _record(gh, dry_run=True)
    assert row["action"] == "would-record" and gh.writes == []


def test_last_check_reads_the_persons_own_markers():
    gh = _gh()
    _record(gh, "needs-edit")
    got = closer.last_check(REF, gh=gh, login="me")
    assert got["verdict"] == "needs-edit" and got["at"] == NOW
