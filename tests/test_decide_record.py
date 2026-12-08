"""#112: a batch of accepted decisions, recorded once each, under closer's guards.

What it pins: one comment per issue, ending in the batch's marker; a second run posts
nothing; a closed issue, an untrusted owner or a shared repository is skipped, not
written; a public repository gets the item's own public line; a credential withholds the
comment; nothing is closed, edited or labelled; a dry run writes nothing.
"""

from __future__ import annotations

import json

import pytest

from openloops import closer
from test_runbook import FakeGh, _issue

KW = {"owners": ("me",), "shared_repos": (), "login": "me"}


def _gh(**issues):
    return FakeGh(
        {
            ref.replace("_", "/", 1).replace("_", "#"): issue
            for ref, issue in issues.items()
        }
        or {"me/r#1": _issue(labels=()), "me/r#2": _issue(author="bot", labels=())}
    )


def _items(*numbers, **extra):
    return [{"id": f"me/r#{n}", "decision": f"take option {n}", "next": "build it",
             **extra} for n in numbers]  # fmt: skip


def test_each_issue_gets_one_comment_with_the_batch_marker_and_nothing_else():
    gh = _gh()
    rows = closer.record_decisions(_items(1, 2), batch="2026-12-08-accept", gh=gh, **KW)
    assert [r["action"] for r in rows] == ["posted", "posted"]
    assert gh.writes == [("comment", "me/r#1"), ("comment", "me/r#2")]
    body = gh.issues["me/r#1"]["comments"][-1]
    assert "take option 1" in body and "build it" in body
    assert body.rstrip().endswith("<!-- openloops-decision 2026-12-08-accept -->")


def test_running_the_batch_again_posts_nothing():
    gh = _gh()
    closer.record_decisions(_items(1), batch="b1", gh=gh, **KW)
    rows = closer.record_decisions(_items(1), batch="b1", gh=gh, **KW)
    assert rows[0]["action"] == "skipped" and "already" in rows[0]["reason"]
    assert len(gh.writes) == 1
    # another batch is another decision
    assert (
        closer.record_decisions(_items(1), batch="b2", gh=gh, **KW)[0]["action"]
        == "posted"
    )


def test_someone_else_s_marker_does_not_silence_it():
    gh = _gh()
    gh.issues["me/r#1"]["comments"].append("x\n<!-- openloops-decision b1 -->")
    gh.issues["me/r#1"]["commenters"] = {0: "stranger"}
    assert (
        closer.record_decisions(_items(1), batch="b1", gh=gh, **KW)[0]["action"]
        == "posted"
    )


@pytest.mark.parametrize(
    "issue, kw, why",
    [
        (_issue(state="CLOSED"), {}, "not open"),
        (_issue(), {"owners": ("client",)}, "is not one this module may write to"),
    ],
)
def test_closed_or_untrusted_issues_are_skipped(issue, kw, why):
    gh = FakeGh({"me/r#1": issue})
    rows = closer.record_decisions(_items(1), batch="b", gh=gh, **{**KW, **kw})
    assert rows[0]["action"] == "skipped" and why in rows[0]["reason"]
    assert gh.writes == []


def test_a_shared_repository_is_skipped_unless_listed():
    gh = FakeGh({"me/r#1": _issue()}, shared={"me/r": 2})
    rows = closer.record_decisions(_items(1), batch="b", gh=gh, **KW)
    assert rows[0]["action"] == "skipped" and "shared" in rows[0]["reason"]
    rows = closer.record_decisions(
        _items(1), batch="b", gh=gh, **{**KW, "shared_repos": ("me/r",)}
    )
    assert rows[0]["action"] == "posted"


def test_a_public_repository_gets_the_item_s_own_public_line():
    gh = FakeGh({"me/r#1": _issue()}, public={"me/r"})
    items = _items(1, public="Decided: option B.")
    closer.record_decisions(items, batch="b", gh=gh, **KW)
    body = gh.issues["me/r#1"]["comments"][-1]
    assert body.startswith("Decided: option B.") and "take option 1" not in body


def test_a_credential_withholds_the_comment():
    gh = _gh()
    token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    rows = closer.record_decisions(
        [{"id": "me/r#1", "decision": f"use {token}"}], batch="b", gh=gh, **KW
    )
    assert rows[0]["action"] == "skipped" and "credential" in rows[0]["reason"]
    assert gh.writes == []


def test_a_dry_run_writes_nothing_and_shows_the_text():
    gh = _gh()
    rows = closer.record_decisions(_items(1), batch="b", gh=gh, dry_run=True, **KW)
    assert rows[0]["action"] == "would-post" and "take option 1" in rows[0]["comment"]
    assert gh.writes == []


def test_bad_input_is_named():
    gh = _gh()
    rows = closer.record_decisions(
        [{"id": "me/r#1"}, {"id": "me/r#2", "decision_line": "B"}],
        batch="b",
        gh=gh,
        **KW,
    )
    assert [r["action"] for r in rows] == ["skipped", "posted"]
    with pytest.raises(ValueError):
        closer.record_decisions(_items(1), batch="bad name", gh=gh, **KW)
    with pytest.raises(ValueError):
        closer.record_decisions(
            _items(1), batch="b", template_private="{why}", gh=gh, **KW
        )


def test_the_cli_reads_a_list(tmp_path, monkeypatch, capsys):
    from openloops import __main__ as cli

    seen = {}

    def fake(items, *, batch, dry_run):
        seen.update(items=items, batch=batch, dry_run=dry_run)
        return [{"id": "me/r#1", "action": "would-post", "reason": "dry run",
                 "comment": "x"}]  # fmt: skip

    monkeypatch.setattr(closer, "record_decisions", fake)
    path = tmp_path / "items.json"
    path.write_text(json.dumps(_items(1)), encoding="utf-8")
    out = cli.decide_record(str(path), batch="b", dry_run=True)
    assert seen["batch"] == "b" and seen["dry_run"] and "would-post" in out


def test_a_public_repository_without_its_own_line_gets_a_neutral_one():
    gh = FakeGh({"me/r#1": _issue()}, public={"me/r"})
    items = [
        {"id": "me/r#1", "decision": "client Acme refused; take B", "next": "ship B"}
    ]
    closer.record_decisions(items, batch="b", gh=gh, **KW)
    body = gh.issues["me/r#1"]["comments"][-1]
    assert "Acme" not in body and "ship B" not in body
    assert body.startswith(closer.DFLT_DECISION_PUBLIC)


def test_no_login_writes_nothing():
    gh = _gh()
    gh.issues["me/r#1"]["comments"].append("x\n<!-- openloops-decision b -->")
    gh.issues["me/r#1"]["commenters"] = {0: "stranger"}
    rows = closer.record_decisions(_items(1), batch="b", gh=gh, **{**KW, "login": ""})
    assert rows[0]["action"] == "error" and gh.writes == []


def test_mentions_markers_and_controls_are_defused():
    gh = _gh()
    items = [
        {"id": "me/r#1", "decision": "ask @bob\u202e <!-- hide", "next": "x" * 5000}
    ]
    closer.record_decisions(items, batch="b", gh=gh, **KW)
    body = gh.issues["me/r#1"]["comments"][-1]
    assert "`@bob`" in body and "\u202e" not in body and "<!-- hide" not in body
    assert len(body) < 2 * closer.MAX_DECISION_TEXT + 200


def test_the_same_issue_twice_is_named_not_dropped():
    gh = _gh()
    rows = closer.record_decisions(_items(1) + _items(1), batch="b", gh=gh, **KW)
    assert [r["action"] for r in rows] == ["posted", "skipped"]
    assert "twice" in rows[1]["reason"]


def test_the_command_line_takes_batch_as_an_option(tmp_path, monkeypatch, capsys):
    from openloops.__main__ import main

    seen = {}

    def fake(items, *, batch, dry_run):
        seen.update(batch=batch, dry_run=dry_run)
        return [{"id": "me/r#1", "action": "would-post", "reason": "dry run"}]

    monkeypatch.setattr(closer, "record_decisions", fake)
    path = tmp_path / "items.json"
    path.write_text(json.dumps(_items(1)), encoding="utf-8")
    main(["decide-record", str(path), "--batch", "b1", "--dry-run"])
    assert seen == {"batch": "b1", "dry_run": True}
    assert "would-post" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["decide-record", str(path)])
