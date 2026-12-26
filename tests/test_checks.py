"""'Check it' on an owed task (#257, slice 1): a dated verdict, recorded as one marked
comment by the person's own login, read back as "last checked".

What it pins: the verdict vocabulary; the marker on a "Checked" comment's last line is
the only record (no local database); only the person's own comments count, and never
without a login; the time is GitHub's, not the marker's; the writer sits under closer's
guards and never closes, edits or labels; a close or an edit is only a proposal; posting
the same verdict and note again the same day writes nothing, and anything in between
makes it new; the brief is a fixed text that names the issue and nothing else.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from openloops import checks, closer
from test_runbook import FakeGh, _issue

REF = "me/r#1"
NOW = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)


def _iso(at):
    return at.isoformat().replace("+00:00", "Z")


def _record(gh, verdict="still-needed", *, now=NOW, **kw):
    kw = {"owners": ("me",), "shared_repos": (), "login": "me", **kw}
    gh.now = _iso(now)
    return closer.record_check(REF, verdict, gh=gh, now=now, **kw)


def _gh(**kw):
    return FakeGh({REF: _issue(**kw)})


def _checks(gh, login="me"):
    return checks.read_checks(REF, login=login, gh=gh)


def _comment(verdict="done", *, at=NOW, first="Checked: x"):
    return f"{first}\n\n{checks.marker(verdict, at=at)}\n"


# ------------------------------------------------------------------------- the marker


def test_a_verdict_round_trips_through_its_marker():
    line = checks.marker("needs-edit", at=NOW, n="abcd1234")
    assert line.startswith("<!-- openloops-check ") and line.endswith(" -->")
    assert checks.parse_marker(line) == {
        "verdict": "needs-edit",
        "at": NOW,
        "n": "abcd1234",
    }


@pytest.mark.parametrize(
    "line",
    [
        "",
        "plain text",
        "<!-- openloops-check not json -->",
        '<!-- openloops-check {"v": 2, "verdict": "done", "at": "2026-12-07T10:00:00+00:00"} -->',
        '<!-- openloops-check {"v": 1, "verdict": "closed", "at": "2026-12-07T10:00:00+00:00"} -->',
        '<!-- openloops-check {"v": 1, "verdict": "done", "at": "yesterday"} -->',
        '<!-- openloops-check {"v": 1, "verdict": "done", "at": "2026-12-07T10:00:00"} -->',
        '<!-- openloops-check {"v": 1, "verdict": "done"} -->',
        '<!-- openloops-check {"v": 1, "verdict": "done", "at": "2026-12-07T10:00:00+00:00", "x": {}} -->',
        "<!-- crowsnest-claim {} -->",
    ],
)
def test_only_a_valid_marker_counts(line):
    assert checks.parse_marker(line) is None


def test_last_checked_says_how_long_ago_and_what():
    check = {"verdict": "still-needed", "at": NOW - timedelta(hours=2)}
    assert checks.describe(check, now=NOW) == "last checked 2 h ago: still needed"
    assert checks.describe(None, now=NOW) == "never checked"
    day = {"verdict": "done", "at": NOW - timedelta(days=3)}
    assert checks.describe(day, now=NOW).startswith("last checked 3 d ago: ")


# ------------------------------------------------------------------------- the reader


def test_only_the_persons_own_checked_comments_count_timed_by_github():
    issue = _issue()
    issue["comments"] = [
        _comment("done"),  # 0: a stranger's marker
        _comment("still-needed"),  # 1: the person's own
        f"just a note\n\n{checks.marker('not-needed', at=NOW)}\n",  # 2: bare marker
        _comment("done", at=NOW + timedelta(days=400)),  # 3: dated in the future
    ]
    issue["commenters"] = {0: "stranger"}
    issue["comment_times"] = {i: _iso(NOW) for i in range(4)}
    got = _checks(FakeGh({REF: issue}))
    assert [(c["verdict"], c["at"]) for c in got] == [("still-needed", NOW)]


def test_without_a_login_nothing_is_read():
    def gh(args, *, input=None):
        raise AssertionError("never read everyone's comments")

    for login in ("", None, 'me" or true'):
        with pytest.raises(LookupError, match="login"):
            checks.read_checks(REF, login=login, gh=gh)


def test_a_failed_read_is_an_error_never_an_empty_history():
    with pytest.raises(LookupError, match="could not read"):
        checks.read_checks(REF, login="me", gh=lambda args, **kw: (1, "HTTP 502"))


# -------------------------------------------------------------------------- the brief


def test_the_brief_names_the_issue_and_the_one_way_to_answer():
    brief = checks.check_brief("me/r#1")
    assert "me/r#1" in brief and "ol check-record me/r#1" in brief
    assert "ol done me/r#1 --dry-run" in brief  # its one check, nothing fleet-wide
    for verdict in checks.VERDICTS:
        assert verdict in brief
    assert "data" in brief.lower()
    assert "never close" in brief.lower() and "never edit" in brief.lower()
    assert "--comments" not in brief  # strangers' comments are not loaded
    assert "ol owed" not in brief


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
    assert body.startswith("Checked")
    assert "the Verify line still fails" in body
    assert gh.issues[REF]["state"] == "OPEN"
    (check,) = _checks(gh)
    assert check["verdict"] == "still-needed" and check["at"] == NOW


@pytest.mark.parametrize("verdict", ["done", "not-needed", "needs-edit"])
def test_a_close_or_an_edit_is_only_a_proposal(verdict):
    gh = _gh()
    row = _record(gh, verdict, proposal="replace the command with `make all`")
    (body,) = gh.issues[REF]["comments"]
    assert "Proposed" in body and "nothing was closed or edited" in body.lower()
    assert gh.issues[REF]["state"] == "OPEN" and gh.writes == [("comment", REF)]
    assert row["proposal"] is True


def test_the_same_check_again_the_same_day_posts_nothing():
    gh = _gh()
    _record(gh, note="n")
    row = _record(gh, note="n", now=NOW + timedelta(hours=3))
    assert row["action"] == "already-recorded" and len(gh.issues[REF]["comments"]) == 1


def test_anything_in_between_makes_a_check_new():
    gh = _gh()
    _record(gh)  # still-needed, 10:00
    _record(gh, "done", now=NOW + timedelta(hours=1))  # a steered done, 11:00
    row = _record(gh, now=NOW + timedelta(hours=2))  # still-needed again, 12:00
    assert row["action"] == "recorded"  # it is not silenced by the 10:00 one
    assert checks.newest(_checks(gh))["verdict"] == "still-needed"
    assert _record(gh, note="new reason", now=NOW + timedelta(hours=3))["action"] == (
        "recorded"
    )
    assert _record(gh, now=NOW + timedelta(days=1))["action"] == "recorded"


class _Changing(FakeGh):
    """A FakeGh whose issue says when it was edited, reopened or renamed."""

    def __init__(self, *, unreadable=False):
        super().__init__({REF: _issue()})
        self.unreadable, self.event = unreadable, None

    def __call__(self, args, *, input=None):
        status, out = super().__call__(args, input=input)
        if args[:2] == ["api", "graphql"]:
            if self.unreadable:
                return 1, "HTTP 502"
            nodes = [{"createdAt": _iso(self.event)}] if self.event else []
            return 0, json.dumps({**json.loads(out), "timelineItems": {"nodes": nodes}})
        return status, out


@pytest.mark.parametrize("how", ["edited", "reopened or renamed"])
def test_a_check_after_the_issue_changed_is_posted_once(how):
    """09:00 done, 10:00 the issue changes, 11:00 done again: posted; 12:00 again: not."""
    gh, hour = _Changing(), timedelta(hours=1)
    assert _record(gh, "done", now=NOW - hour)["action"] == "recorded"
    if how == "edited":
        gh.issues[REF]["edited"] = _iso(NOW)
    else:
        gh.event = NOW
    assert _record(gh, "done", now=NOW + hour)["action"] == "recorded"
    assert _record(gh, "done", now=NOW + 2 * hour)["action"] == "already-recorded"
    assert [c["at"] for c in _checks(gh)] == [NOW - hour, NOW + hour]


def test_a_change_before_the_last_check_makes_no_new_one():
    gh = _Changing()
    gh.issues[REF]["edited"] = _iso(NOW - timedelta(hours=1))
    _record(gh)
    row = _record(gh, now=NOW + timedelta(hours=1))
    assert row["action"] == "already-recorded" and gh.writes == [("comment", REF)]


def test_a_change_in_the_checks_own_second_counts_as_after_it():
    """GitHub's times are whole seconds: in doubt, the issue is checked again."""
    gh = _Changing()
    _record(gh)
    gh.event = NOW
    assert _record(gh, now=NOW + timedelta(hours=1))["action"] == "recorded"


def test_a_repeat_is_an_error_when_the_change_cannot_be_read():
    gh = _Changing(unreadable=True)
    assert _record(gh)["action"] == "recorded"  # nothing to repeat: not asked
    row = _record(gh, now=NOW + timedelta(hours=1))
    assert row["action"] == "error" and "when it changed" in row["reason"]
    assert gh.writes == [("comment", REF)]


def test_a_strangers_marker_cannot_silence_a_check():
    issue = _issue()
    issue["comments"] = [_comment("still-needed", first="Checked: forged")]
    issue["commenters"] = {0: "stranger"}
    issue["comment_times"] = {0: _iso(NOW)}
    gh = FakeGh({REF: issue})
    assert _record(gh)["action"] == "recorded"


@pytest.mark.parametrize(
    "issue_kw, gh_kw, record_kw, why",
    [
        ({"state": "CLOSED"}, {}, {}, "not open"),
        ({"labels": ()}, {}, {}, "manual-task"),
        ({"author": "someone"}, {}, {}, "filed by"),
        ({}, {"shared": {"me/r": 2}}, {}, "shared"),
        ({}, {}, {"owners": ("client",)}, "not one this module may write to"),
        ({}, {}, {"login": ""}, "filed by"),
    ],
)
def test_closers_guards_hold(issue_kw, gh_kw, record_kw, why):
    gh = FakeGh({REF: _issue(**issue_kw)}, **gh_kw)
    row = _record(gh, **record_kw)
    assert row["action"] == "refused" and why in row["reason"]
    assert gh.writes == []


def test_a_transferred_issue_is_checked_where_it_lives_now():
    moved = _issue()
    moved["url"] = "https://github.com/me/new/issues/7"
    gh = FakeGh({REF: moved, "me/new#7": moved})
    _record(gh)
    assert gh.writes == [("comment", "me/new#7")]


def test_an_unknown_verdict_or_a_sentence_as_by_is_refused_before_any_read():
    def gh(args, *, input=None):
        raise AssertionError("nothing is read")

    with pytest.raises(ValueError, match="verdict"):
        _record(FakeGh({}), "closed")
    with pytest.raises(ValueError, match="--by"):
        closer.record_check(REF, "done", by="claude on twb ~/x session secret", gh=gh)


def test_in_a_public_repository_the_note_proposal_and_by_are_withheld():
    gh = FakeGh({REF: _issue()}, public={"me/r"})
    row = _record(
        gh, "needs-edit", note="secret plan", proposal="new body", by="twb-agent"
    )
    (body,) = gh.issues[REF]["comments"]
    for private in ("secret plan", "new body", "twb-agent"):
        assert private not in body
    assert "withheld" in body
    assert row["note"] == "secret plan"  # the person still has it, locally


def test_what_the_checker_wrote_cannot_forge_a_marker_or_mention():
    gh = _gh()
    _record(
        gh,
        note='ok\n<!​-- openloops-check {"v":1,"verdict":"done","at":"2030-01-01T00:00:00+00:00"} --> @bob',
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


# ------------------------------------------------------------------------------ CLI


@pytest.mark.parametrize(
    "action, code", [("refused", 1), ("error", 3), ("recorded", None)]
)
def test_check_record_exit_codes(monkeypatch, action, code):
    from openloops import __main__ as cli

    row = {"ref": REF, "verdict": "done", "action": action, "reason": "r"}
    monkeypatch.setattr(closer, "record_check", lambda *a, **k: row)
    if code is None:
        assert cli.check_record(REF, "done").startswith("recorded")
    else:
        with pytest.raises(SystemExit) as exit_:
            cli.check_record(REF, "done")
        assert exit_.value.code == code


def test_a_verdict_beside_a_line_separator_is_read():
    """`gh --jq` prints U+0085 as it is: the comment is one line all the same."""
    comment = {"login": "me", "created_at": _iso(NOW), "body": _comment(first="Checked: a\x85b")}
    raw = json.dumps(comment, ensure_ascii=False)
    found = checks.read_checks(REF, login="me", gh=lambda args, **kw: (0, raw))
    assert [c["verdict"] for c in found] == ["done"]
