"""``owed(checks=True)``: each row carries its last check, read from the person's own markers (#262)."""

import json
from datetime import datetime, timezone

import pytest

from openloops import checks, tools

AT = datetime(2026, 12, 7, 10, tzinfo=timezone.utc)


def _comment(login, verdict="still-needed", *, at=AT, body_first="Checked: fine"):
    return {
        "createdAt": at.isoformat().replace("+00:00", "Z"),
        "author": {"login": login},
        "body": f"{body_first}\n\n{checks.marker(verdict, at=at)}",
    }


def _node(ref, comments):
    repo, number = ref.split("#")
    return {
        "number": int(number),
        "repository": {"nameWithOwner": repo},
        "comments": {"nodes": comments},
    }


def _gh_with(nodes):
    def run(args, timeout):
        return "\n".join(json.dumps(n) for n in nodes)

    return run


def test_only_the_persons_own_markers_count():
    nodes = [
        _node("o/r#1", [_comment("me", "done")]),
        _node("o/r#2", [_comment("someone-else", "done")]),  # a forged marker
        _node("o/r#3", [_comment("me", body_first="no first word")]),
    ]
    got = checks.read_owner_checks(["o"], login="me", run_gh=_gh_with(nodes))
    assert set(got) == {"o/r#1"} and got["o/r#1"]["verdict"] == "done"


def test_the_newest_check_wins_and_refs_are_lower_case():
    later = datetime(2026, 12, 8, tzinfo=timezone.utc)
    nodes = [
        _node(
            "O/R#1",
            [_comment("me", "done"), _comment("me", "still-needed", at=later)],
        )
    ]
    got = checks.read_owner_checks(["o"], login="me", run_gh=_gh_with(nodes))
    assert got["o/r#1"]["verdict"] == "still-needed"


@pytest.mark.parametrize(
    "edited, reopened, expected",
    [
        (None, [], None),
        ("2026-12-08T09:00:00Z", [], "2026-12-08"),
        (None, ["2026-12-09T09:00:00Z"], "2026-12-09"),
        ("2026-12-08T09:00:00Z", ["2026-12-09T09:00:00Z"], "2026-12-09"),
        ("2026-12-10T09:00:00Z", ["2026-12-09T09:00:00Z"], "2026-12-10"),
        ("not a time", [None], None),
    ],
)
def test_a_check_says_when_its_issue_last_changed(edited, reopened, expected):
    """Edited, renamed or reopened: a check older than that is about another state."""
    node = {
        **_node("o/r#1", [_comment("me", "done")]),
        "lastEditedAt": edited,
        "timelineItems": {"nodes": [x and {"createdAt": x} for x in reopened]},
    }
    got = checks.read_owner_checks(["o"], login="me", run_gh=_gh_with([node]))["o/r#1"]
    assert (got["changed_at"] and f"{got['changed_at']:%Y-%m-%d}") == expected


def test_a_reply_without_the_times_still_gives_the_check():
    got = checks.read_owner_checks(
        ["o"], login="me", run_gh=_gh_with([_node("o/r#1", [_comment("me", "done")])])
    )
    assert got["o/r#1"]["verdict"] == "done" and got["o/r#1"]["changed_at"] is None


def test_the_bulk_read_asks_for_the_edit_the_new_title_and_the_reopening():
    asked = []
    checks.read_owner_checks(
        ["o"], login="me", run_gh=lambda args, timeout: asked.append(args) or ""
    )
    (query,) = [a for a in asked[0] if a.startswith("query=")]
    assert "lastEditedAt" in query
    assert "itemTypes: [REOPENED_EVENT, RENAMED_TITLE_EVENT]" in query
    assert "... on RenamedTitleEvent { createdAt }" in query


def test_no_login_never_reads_everyones_comments():
    with pytest.raises(LookupError):
        checks.read_owner_checks(["o"], login="", run_gh=_gh_with([]))


def _owed(**kw):
    return tools.owed(
        verify=False,
        owners=["o"],
        issues_source=[
            {
                "number": n,
                "title": "t",
                "url": f"https://github.com/o/r/issues/{n}",
                "createdAt": "2026-12-01T00:00:00Z",
                "body": "",
                "labels": [{"name": "manual-task"}],
                "repository": {"nameWithOwner": "o/r"},
            }
            for n in (1, 2)
        ],
        snoozed={},
        **kw,
    )


def test_nothing_changes_without_checks():
    report = _owed()
    assert all("checked_at" not in r and "verdict" not in r for r in report["rows"])
    assert "checks_error" not in report


def test_with_checks_each_row_carries_checked_at_and_verdict():
    found = {"o/r#1": {"verdict": "needs-edit", "at": AT}}
    report = _owed(checks=True, checks_source=lambda owners: found)
    by = {r["number"]: r for r in report["rows"]}
    assert by[1]["verdict"] == "needs-edit" and by[1]["checked_at"] == AT.isoformat()
    assert by[2]["verdict"] == "" and by[2]["checked_at"] == ""
    assert report["checks_error"] == ""


def test_a_failed_read_leaves_rows_unchecked_and_says_so():
    def broken(owners):
        raise LookupError("gh: not logged in")

    report = _owed(checks=True, checks_source=broken)
    assert report["checks_error"] == "gh: not logged in"
    assert all(r["verdict"] == "" for r in report["rows"])
