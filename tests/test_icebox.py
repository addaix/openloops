"""The icebox (ADR-027): an issue put off on purpose stays open, carries the ``icebox``
label and a dated marker comment, and is left out of every list until its revisit date.

What it pins: the revisit date grammar; the marker round-trips and only the person's own
comments count; the writer adds the label and one comment, never closes or edits, sits
under closer's guards, and writes nothing on a repeat; a thaw removes the label and says
so; ``owed`` and the board's ``gather`` skip an iceboxed issue; the weekly review's rows
name only due revisits.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone

import pytest

from openloops import closer, icebox, needs_me
from test_runbook import FakeGh, _issue

REF = "me/r#1"
NOW = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
TODAY = NOW.date()


def _box(gh, **kw):
    kw = {"owners": ("me",), "shared_repos": (), "login": "me", "now": NOW, **kw}
    return closer.icebox_issue(REF, gh=gh, **kw)


class SoleReader(FakeGh):
    """A private repository only the person reads (``readers``: how many can)."""

    def __init__(self, *a, readers=1, **kw):
        super().__init__(*a, **kw)
        self.readers = readers

    def __call__(self, args, *, input=None):
        if args[0] == "api" and "affiliation=all" in args[1]:
            return 0, f"{self.shared.get('me/r', self.readers - 1)}\n"  # the others
        return super().__call__(args, input=input)


def _gh(readers=1, **kw):
    return SoleReader({REF: _issue(**kw)}, readers=readers)


# --------------------------------------------------------------------- the date grammar


@pytest.mark.parametrize(
    "text, want",
    [
        ("2027-03-01", date(2027, 3, 1)),
        ("90d", date(2027, 3, 16)),
        ("2w", date(2026, 12, 30)),
        ("3m", date(2027, 3, 16)),
        ("1y", date(2027, 12, 16)),
        (None, date(2027, 3, 16)),
        ("", date(2027, 3, 16)),
    ],
)
def test_a_revisit_date_is_a_day_or_a_span(text, want):
    assert icebox.parse_until(text, today=TODAY) == want


def test_a_month_span_keeps_to_the_months_last_day():
    assert icebox.parse_until("1m", today=date(2027, 1, 31)) == date(2027, 2, 28)


@pytest.mark.parametrize("text", ["2026-12-16", "2026-01-01", "soon", "0d", "-3d"])
def test_a_revisit_date_must_be_a_later_day(text):
    with pytest.raises(ValueError):
        icebox.parse_until(text, today=TODAY)


# --------------------------------------------------------------------------- the marker


def test_the_marker_round_trips():
    line = icebox.marker(until=date(2027, 3, 1), at=NOW)
    assert icebox.parse_marker(line) == {"until": date(2027, 3, 1), "at": NOW, "thawed": False}
    thawed = icebox.parse_marker(icebox.marker(until=None, at=NOW, thawed=True))
    assert thawed == {"until": None, "at": NOW, "thawed": True}


@pytest.mark.parametrize(
    "line",
    [
        "",
        "<!-- openloops-icebox not json -->",
        '<!-- openloops-icebox {"v": 2, "until": null, "at": "2026-12-16T10:00:00+00:00"} -->',
        '<!-- openloops-icebox {"v": 1, "until": "soon", "at": "2026-12-16T10:00:00+00:00"} -->',
        '<!-- openloops-icebox {"v": 1, "until": null, "at": "2026-12-16T10:00:00"} -->',
        "<!-- openloops-check {} -->",
    ],
)
def test_only_a_valid_marker_counts(line):
    assert icebox.parse_marker(line) is None


def test_only_the_persons_own_markers_are_read():
    issue = _issue()
    issue["comments"] = [
        "x\n\n" + icebox.marker(until=date(2030, 1, 1), at=NOW),  # a stranger's
        "y\n\n" + icebox.marker(until=date(2027, 2, 1), at=NOW),
    ]
    issue["commenters"] = {0: "stranger"}
    marks = icebox.read_marks(REF, login="me", gh=FakeGh({REF: issue}))
    assert [m["until"] for m in marks] == [date(2027, 2, 1)]
    with pytest.raises(LookupError, match="login"):
        icebox.read_marks(REF, login="", gh=FakeGh({REF: issue}))


@pytest.mark.parametrize(
    "labels, want",
    [([{"name": "icebox"}], True), (["Icebox"], True), ([{"name": "manual-task"}], False), (None, False)],
)
def test_is_iceboxed_reads_names_or_label_records(labels, want):
    assert icebox.is_iceboxed(labels) is want


# --------------------------------------------------------------------------- the writer


def test_iceboxing_adds_the_label_and_one_dated_comment_and_nothing_else():
    gh = _gh(labels=())
    row = _box(gh, until="2027-03-01", why="after the demo")
    assert row["action"] == "iceboxed" and row["until"] == "2027-03-01"
    issue = gh.issues[REF]
    assert issue["state"] == "OPEN"
    assert {lab["name"] for lab in issue["labels"]} == {"icebox"}
    assert [w[0] for w in gh.writes] == ["edit", "comment"]
    comment = issue["comments"][-1]
    assert comment.startswith("**Iceboxed** until 2027-03-01")
    assert "after the demo" in comment and row["why_shown"]  # only the person reads it
    assert icebox.parse_marker(comment.rstrip().split("\n")[-1])["until"] == date(2027, 3, 1)


def test_on_a_public_repository_the_comment_is_neutral_and_keeps_the_reason_back():
    gh = SoleReader({REF: _issue(labels=())}, public={"me/r"})
    row = _box(gh, until="2027-03-01", why="client name here")
    comment = gh.issues[REF]["comments"][-1]
    assert comment.startswith("Put off until 2027-03-01; kept open.")
    assert "client name" not in comment and "Needs me" not in comment and "ol thaw" not in comment
    assert not row["why_shown"]


def test_the_reason_is_kept_back_where_others_read_the_repository():
    gh = _gh(readers=6, labels=())  # an organisation's private repository
    row = _box(gh, until="90d", why="the client's budget", shared_repos=("me/r",))
    assert "budget" not in gh.issues[REF]["comments"][-1] and not row["why_shown"]


def test_a_missing_label_is_created_without_overwriting_one():
    class NoLabel(SoleReader):
        made = []

        def __call__(self, args, *, input=None):
            if args[:2] == ["label", "create"]:
                self.made.append(list(args))
                self.ok = True
                return 0, ""
            if args[:2] == ["issue", "edit"] and not getattr(self, "ok", False):
                return 1, "label not found"
            return super().__call__(args, input=input)

    gh = NoLabel({REF: _issue(labels=())})
    assert _box(gh, until="90d")["action"] == "iceboxed"
    assert gh.made and "--force" not in gh.made[0]


def test_iceboxing_again_until_the_same_day_writes_nothing():
    gh = _gh(labels=())
    _box(gh, until="2027-03-01")
    writes = list(gh.writes)
    again = _box(gh, until="2027-03-01")
    assert again["action"] == "already" and gh.writes == writes
    later = _box(gh, until="2027-04-01")  # a new date is a new comment, not a new label
    assert later["action"] == "iceboxed" and [w[0] for w in gh.writes[len(writes):]] == ["comment"]


def test_a_thaw_removes_the_label_and_says_so():
    gh = _gh(labels=())
    _box(gh, until="90d")
    row = _box(gh, thaw=True)
    assert row["action"] == "thawed"
    assert gh.issues[REF]["labels"] == []
    last = gh.issues[REF]["comments"][-1]
    assert last.startswith("**Thawed:**") and icebox.parse_marker(last.split("\n")[-1])["thawed"]
    assert _box(gh, thaw=True)["action"] == "already"


@pytest.mark.parametrize(
    "kw, gh_kw, reason",
    [
        ({}, {"state": "CLOSED"}, "not open"),
        ({"owners": ("client",)}, {}, "closer.owners"),
    ],
)
def test_the_writer_keeps_closers_guards(kw, gh_kw, reason):
    gh = _gh(**gh_kw)
    row = _box(gh, until="90d", **kw)
    assert row["action"] == "refused" and reason in row["reason"]
    assert gh.writes == []


def test_a_shared_repository_is_refused():
    gh = SoleReader({REF: _issue()}, shared={"me/r": 2})
    assert _box(gh, until="90d")["action"] == "refused" and gh.writes == []


def test_any_open_issue_can_be_iceboxed_not_only_a_manual_task():
    gh = _gh(labels=("enhancement",), author="someone")
    assert _box(gh, until="90d")["action"] == "iceboxed"


def test_a_bad_date_is_refused_before_anything_is_read():
    def gh(args, *, input=None):
        raise AssertionError("nothing read for a bad date")

    row = closer.icebox_issue(REF, until="yesterday", gh=gh, login="me", owners=("me",),
                              shared_repos=(), now=NOW)  # fmt: skip
    assert row["action"] == "refused" and "revisit date" in row["reason"]


def test_a_dry_run_writes_nothing():
    gh = _gh(labels=())
    row = _box(gh, until="90d", dry_run=True)
    assert row["action"] == "would-icebox" and "Iceboxed" in row["comment"] and gh.writes == []


# -------------------------------------------------------------------------- the readers


def test_owed_leaves_an_iceboxed_task_out():
    from openloops import obligations

    issues = [
        {"number": 1, "title": "kept", "url": "https://github.com/me/r/issues/1",
         "repository": {"nameWithOwner": "me/r"}, "body": "", "labels": [{"name": "manual-task"}]},
        {"number": 2, "title": "put off", "url": "https://github.com/me/r/issues/2",
         "repository": {"nameWithOwner": "me/r"}, "body": "",
         "labels": [{"name": "manual-task"}, {"name": "icebox"}]},
    ]  # fmt: skip
    out = obligations.owed(issues_source=lambda **kw: issues, verify=False, owners=["me"])
    assert [r["title"] for r in out["rows"]] == ["kept"]


def test_the_boards_gather_leaves_an_iceboxed_issue_out(monkeypatch):
    from openloops import tasks

    rows = [
        {"number": 1, "title": "kept", "url": "u1", "repository": {"nameWithOwner": "me/r"},
         "body": "", "labels": [{"name": "manual-task"}], "createdAt": "2026-12-01T00:00:00Z"},
        {"number": 2, "title": "put off", "url": "u2", "repository": {"nameWithOwner": "me/r"},
         "body": "", "labels": [{"name": "manual-task"}, {"name": "icebox"}],
         "createdAt": "2026-12-01T00:00:00Z"},
    ]  # fmt: skip

    def run(args, *, timeout=None):
        return json.dumps(rows if "issues" in args else [])

    out = tasks.gather(owners=["me"], run_gh=run, exclude_repos=())
    assert [c["id"] for c in out["candidates"]] == ["u1"]


def test_a_pull_request_with_the_label_stays_on_the_board():
    from openloops import tasks

    pr = {"number": 3, "title": "a PR", "url": "https://github.com/me/r/pull/3",
          "repository": {"nameWithOwner": "me/r"}, "body": "",
          "labels": [{"name": "icebox"}], "createdAt": "2026-12-01T00:00:00Z"}  # fmt: skip

    def run(args, *, timeout=None):
        return json.dumps([pr] if "prs" in args else [])

    out = tasks.gather(owners=["me"], run_gh=run, exclude_repos=(), review_prs=True)
    assert [c["title"] for c in out["candidates"]] == ["a PR"]


def test_the_weekly_review_names_only_due_revisits():
    found = [
        {"ref": "me/r#1", "title": "due", "url": "u", "until": "2026-12-10", "due": True},
        {"ref": "me/r#2", "title": "later", "url": "u", "until": "2027-03-01", "due": False},
        {"ref": "me/r#3", "title": "no date", "url": "u", "until": None, "due": True},
    ]
    rows = needs_me.icebox_rows(found)
    assert [r["title"] for r in rows] == ["due", "no date"]
    assert all(r["tier"] == "decide" for r in rows)


def test_iceboxed_lists_dates_from_the_markers():
    issue = _issue(labels=("icebox",))
    issue["comments"] = ["x\n\n" + icebox.marker(until=date(2026, 12, 1), at=NOW)]

    def gh(args, *, input=None):
        if args[:2] == ["search", "issues"]:
            return 0, json.dumps([{"number": 1, "title": "t", "url": "u",
                                   "repository": {"nameWithOwner": "me/r"}}])  # fmt: skip
        return FakeGh({REF: issue})(args, input=input)

    out = icebox.iceboxed(["me"], login="me", gh=gh, today=TODAY)
    assert out["rows"] == [{"ref": REF, "url": "u", "title": "t", "until": "2026-12-01",
                            "due": True, "marked": True}]  # fmt: skip
    assert icebox.iceboxed(["me"], login="me", gh=gh, today=TODAY, exclude_repos=["ME/*"])["rows"] == []


def test_a_cut_short_search_is_said():
    def gh(args, *, input=None):
        return 0, json.dumps([])

    def full(args, *, input=None):
        if args[0] != "search":
            return 0, ""
        n = int(args[args.index("--limit") + 1])
        rows = [{"number": i, "title": "t", "url": "u", "repository": {"nameWithOwner": "o/r"}}
                for i in range(n)]  # fmt: skip
        return 0, json.dumps(rows)

    assert icebox.iceboxed(["o"], login="me", gh=gh)["errors"] == []
    assert "cut short" in icebox.iceboxed(["o"], login="me", gh=full, limit=3)["errors"][0]


def test_the_newest_marker_is_the_last_comment_not_the_latest_claimed_time():
    issue = _issue()
    issue["comments"] = [
        "a\n\n" + icebox.marker(until=date(2027, 6, 1), at=NOW.replace(year=2030)),  # a fast clock
        "b\n\n" + icebox.marker(until=date(2027, 2, 1), at=NOW),
    ]
    marks = icebox.read_marks(REF, login="me", gh=FakeGh({REF: issue}))
    assert icebox.newest(marks)["until"] == date(2027, 2, 1)


# ---------------------------------------------------------------- reminders follow it


def _kit():
    from openloops import remind
    from test_remind import FakeDelivery

    return dict(store={}, deliver=FakeDelivery(), settings=remind.RemindSettings(tz="UTC"), now=NOW)


def test_iceboxing_moves_only_the_reminders_that_would_come_back_sooner():
    from openloops import remind

    kit = _kit()
    for title, at in (("soon", "2026-12-20T09:00"), ("late", "2027-06-01T09:00")):
        remind.remind(title, at=at, issue=REF, is_closed=lambda ref: False, **kit)
    out = remind.follow_issue(REF, "2027-03-01T09:00", move="later", **kit)
    by_title = {r["title"]: r for r in remind.list_loops(store=kit["store"])}
    assert out["moved"] == [by_title["soon"]["id"]] and out["kept"] == [by_title["late"]["id"]]
    assert by_title["soon"]["remind_at"].startswith("2027-03-01T09:00")
    back = remind.follow_issue(REF, "2026-12-17T09:00", move="earlier", **kit)
    assert sorted(back["moved"]) == sorted(r["id"] for r in by_title.values())
