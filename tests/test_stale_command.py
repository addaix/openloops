"""A manual task whose command was corrected in a comment is flagged, never from a stranger (#276)."""

import json

from openloops import board, runbook_issue as ri, tasks, tools

BODY = "```bash\nold-command\n```"


def _node(comments, *, number=1, body=BODY):
    return {
        "number": number,
        "body": body,
        "createdAt": "2026-01-01T00:00:00Z",
        "lastEditedAt": None,
        "repository": {"nameWithOwner": "o/r"},
        "comments": {"nodes": comments},
    }


def _comment(login, code, *, editors=(), at="2026-01-02T00:00:00Z"):
    return {
        "createdAt": at,
        "author": {"login": login},
        "body": f"Corrected:\n```bash\n{code}\n```",
        "userContentEdits": {
            "totalCount": len(editors),
            "nodes": [{"editor": {"login": e}} for e in editors],
        },
    }


def test_the_persons_own_comment_gives_the_current_command():
    node = _node([_comment("me", "new-command")])
    assert ri.trusted_newer_command(node, "me") == "new-command"


def test_a_strangers_comment_is_never_shown():
    assert ri.trusted_newer_command(_node([_comment("mallory", "evil")]), "me") is None


def test_the_persons_comment_that_someone_else_edited_is_not_trusted():
    node = _node([_comment("me", "evil", editors=["mallory"])])
    assert ri.trusted_newer_command(node, "me") is None


def test_the_newest_of_the_persons_corrections_wins_and_a_stranger_cannot_displace_it():
    node = _node(
        [
            _comment("me", "first", at="2026-01-02T00:00:00Z"),
            _comment("me", "second", at="2026-01-03T00:00:00Z"),
            _comment("mallory", "evil", at="2026-01-04T00:00:00Z"),
        ]
    )
    assert ri.trusted_newer_command(node, "me") == "second"


def test_a_comment_older_than_the_last_body_edit_is_folded_in():
    node = _node([_comment("me", "new-command")])
    node["lastEditedAt"] = "2026-01-05T00:00:00Z"
    assert ri.trusted_newer_command(node, "me") is None


def test_bulk_read_returns_only_stale_trusted_refs():
    nodes = [
        _node([_comment("me", "new")], number=1),
        _node([_comment("mallory", "evil")], number=2),
        _node([], number=3),
    ]
    run = lambda args, timeout: "\n".join(json.dumps(n) for n in nodes)
    got = ri.read_stale_commands(["o"], login="me", run_gh=run)
    assert got == {"o/r#1": "new"}


def test_owed_rows_carry_the_newer_command_only_with_checks():
    issues = [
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
    ]
    kw = dict(verify=False, owners=["o"], issues_source=issues, snoozed={})
    assert all("newer_command" not in r for r in tools.owed(**kw)["rows"])
    report = tools.owed(
        **kw,
        checks=True,
        checks_source=lambda owners: {},
        stale_source=lambda owners: {"o/r#1": "new-command"},
    )
    by = {r["number"]: r for r in report["rows"]}
    assert by[1]["newer_command"] == "new-command" and by[2]["newer_command"] == ""


def test_the_board_task_keeps_it_and_the_card_flags_the_body():
    cands = [
        {"id": "o/r#1", "manual_task": True},
        {"id": "o/r#2", "manual_task": False},
    ]
    got = tasks.with_stale_commands(
        cands, owners=["o"], read=lambda owners: {"o/r#1": "new", "o/r#2": "x"}
    )
    assert got[0]["newer_command"] == "new" and "newer_command" not in got[1]
    page = (board.board_dir() / "index.html").read_text(encoding="utf-8")
    assert "Body stale" in page and "t.newer_command" in page


# ---- the Verify line, same provenance rule

VBODY = "**Verify:** `test -f old`"


def _vcomment(login, predicate, *, editors=(), at="2026-01-02T00:00:00Z"):
    return {
        **_comment(login, "x", editors=editors, at=at),
        "body": f"Now:\n**Verify:** `{predicate}`",
    }


def test_a_verify_corrected_in_the_persons_comment_is_flagged():
    node = _node([_vcomment("me", "test -f new")], body=VBODY)
    assert ri.trusted_newer_verify(node, "me") == "test -f new"


def test_a_strangers_or_foreign_edited_verify_is_never_shown():
    assert (
        ri.trusted_newer_verify(_node([_vcomment("mallory", "true")], body=VBODY), "me")
        is None
    )
    edited = _node([_vcomment("me", "true", editors=["mallory"])], body=VBODY)
    assert ri.trusted_newer_verify(edited, "me") is None


def test_the_same_verify_in_a_comment_is_not_stale():
    node = _node([_vcomment("me", "test  -f old")], body=VBODY)
    assert ri.trusted_newer_verify(node, "me") is None


def test_bulk_verify_read_and_owed_rows_and_board_task():
    nodes = [
        _node([_vcomment("me", "test -f new")], number=1, body=VBODY),
        _node([_vcomment("mallory", "true")], number=2, body=VBODY),
    ]
    run = lambda args, timeout: "\n".join(json.dumps(n) for n in nodes)
    assert ri.read_stale_verifies(["o"], login="me", run_gh=run) == {
        "o/r#1": "test -f new"
    }
    issues = [
        {
            "number": 1,
            "title": "t",
            "url": "https://github.com/o/r/issues/1",
            "createdAt": "2026-12-01T00:00:00Z",
            "body": "",
            "labels": [{"name": "manual-task"}],
            "repository": {"nameWithOwner": "o/r"},
        }
    ]
    report = tools.owed(
        verify=False,
        owners=["o"],
        issues_source=issues,
        snoozed={},
        checks=True,
        checks_source=lambda o: {},
        stale_source=lambda o: {},
        verify_source=lambda o: {"o/r#1": "test -f new"},
    )
    assert report["rows"][0]["newer_verify"] == "test -f new"
    got = tasks.with_stale_commands(
        [{"id": "o/r#1", "manual_task": True}],
        owners=["o"],
        read=lambda o: {"o/r#1": "p"},
        field="newer_verify",
    )
    assert got[0]["newer_verify"] == "p"
    assert "t.newer_verify" in (board.board_dir() / "index.html").read_text(
        encoding="utf-8"
    )
