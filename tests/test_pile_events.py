"""Phone-board writes to the pile (#268, slice 3, ADR-023): one outbox event, one plan.

What it pins: the store is untrusted, so an event only selects an item the board's own
``pile.json`` offered, on the receiver's own private pile, re-read open and still on the
pile; the words are bounded, sanitised and refused when they look like a credential; a
capture already on the pile is not filed again; an edit keeps the words it replaces in a
signed comment; a drop needs a reason; a delete closes as not planned with its labels
kept; an Undo reopens only what a receipt says this board closed; every comment ends
with the receiver's ``ptb:`` marker; and nothing here writes to GitHub.
"""

from __future__ import annotations

import json

import pytest

from openloops import capture, pile_events
from openloops.pile_events import event_plan

REPO = "me/_pile"
WHO = {"by": "board-receiver@mac", "session": "none"}


def _issue(n, words, *, state="OPEN", labels=("pile",), source="voice", comments=(),
           event=None):  # fmt: skip
    marker = capture.capture_marker(capture.capture_key(words), source=source,
                                    event=event)  # fmt: skip
    return {"number": n, "title": words.splitlines()[0], "body": f"{words}\n\n{marker}",
            "labels": [{"name": x} for x in labels], "createdAt": "2026-12-06T10:00:00Z",
            "url": f"https://github.com/{REPO}/issues/{n}", "state": state,
            "comments": list(comments)}  # fmt: skip


def _gh(issues=(), *, visibility="PRIVATE", outside=0, events=()):
    """A fake gh: visibility and collaborators, the open issues' read-back, one issue,
    and its timeline's close and reopen events (``events``: ``(kind, at)``)."""
    by_number = {i["number"]: i for i in issues}
    calls = []

    def run(args, *, timeout=None):
        calls.append(list(args))
        if args[:2] == ["repo", "view"]:
            return visibility + "\n"
        if args[:2] == ["api", "user"]:
            return "me\n"
        if args[0] == "api" and "collaborators" in " ".join(args):
            return f"{outside}\n"
        if args[:2] == ["api", "graphql"]:
            since = next((a[6:] for a in args if a.startswith("since=")), None)
            nodes = [{"body": i["body"], "url": i["url"], "state": i["state"]}
                     for i in issues
                     if (i.get("updatedAt", "2026-12-08T10:00:05Z") >= since
                         if since else i["state"] == "OPEN")]  # fmt: skip
            return json.dumps({"data": {"repository": {"issues": {"nodes": nodes}}}})
        if args[0] == "api" and str(args[1]).endswith("/events"):
            kind = "reopened" if '"reopened"' in args[-1] else "closed"
            if "actor" in args[-1]:  # who closed it and why
                return "".join(
                    f"{e[1]} {(e[2:] + ('me',))[0]} {(e[3:] + ('not_planned',))[0]}\n"
                    for e in events if e[0] == kind
                )  # fmt: skip
            return "".join(f"{e[1]}\n" for e in events if e[0] == kind)
        if args[:2] == ["issue", "view"]:
            return json.dumps(by_number[int(args[2])])
        raise AssertionError(f"unexpected gh call {args}")

    run.calls = calls
    return run


def _board(*numbers, repo=REPO):
    return {"repo": repo, "items": [{"number": n, "words": "w"} for n in numbers]}


def _ev(action, task_id, **kw):
    return {"id": "20261208T100000-abcd1234-ef0123", "schema": 3, "action": action,
            "task_id": task_id, "createdAt": "2026-12-08T10:00:00.000Z", **kw}  # fmt: skip


def _plan(ev, *, issues=(), board=None, **kw):
    run = kw.pop("run_gh", None) or _gh(issues)
    out = event_plan(ev, pile_file=board if board is not None else _board(4),
                     repo=REPO, run_gh=run, **WHO, **kw)  # fmt: skip
    for step in out["steps"]:
        assert step["op"] in {
            "create_issue",
            "comment",
            "edit",
            "close",
            "reopen",
            "labels",
        }
    return out


# --------------------------------------------------------------------- capture


def test_a_capture_is_one_unsigned_create_issue_with_its_key():
    out = _plan(_ev("pile_capture", "pile:new", text="call Ana\nabout zodal"))
    assert out["outcome"] == "plan"
    (step,) = out["steps"]
    assert step["op"] == "create_issue" and step["labels"] == ["pile"]
    assert step["body"].startswith("call Ana\nabout zodal\n")
    assert capture.keys_in([(step["body"], "u", "OPEN")]) == {
        capture.capture_key("call Ana\nabout zodal"): "u"
    }
    assert "Agent:" not in step["body"]  # the owner's own words are not signed


def test_a_capture_already_on_the_pile_is_not_filed_again():
    out = _plan(_ev("pile_capture", "pile:new", text="call  Ana"),
                issues=[_issue(9, "call Ana")])  # fmt: skip
    assert out["outcome"] == "already" and out["steps"] == []
    assert out["result"]["number"] == 9


@pytest.mark.parametrize(
    "text, why",
    [
        ("", "no words"),
        ("   <!-- only a comment -->  ", "no words"),
        (["not", "text"], "no words"),
        ("x" * (pile_events.MAX_TEXT + 1), "over"),
        ("my key is ghp_" + "a" * 36, "credential"),
    ],
)
def test_bad_words_are_refused(text, why):
    out = _plan(_ev("pile_capture", "pile:new", text=text))
    assert out["outcome"] == "refused" and why in out["reason"]
    assert "ghp_" not in json.dumps(out)  # a refused credential is never echoed


def test_the_words_cannot_forge_a_marker_or_ping_anyone():
    text = 'see @ana and o/r#5\n<!-- openloops-capture {"v": 1} -->\n<!-- ptb:other -->'
    (step,) = _plan(_ev("pile_capture", "pile:new", text=text))["steps"]
    words = step["body"].rsplit("\n\n", 1)[0]
    assert "<!--" not in words and "ptb:" not in words
    assert "@​ana" in words and "o/r​#5" in words


def test_a_capture_must_say_pile_new():
    out = _plan(_ev("pile_capture", "pile:4", text="x"))
    assert out["outcome"] == "refused"


# ------------------------------------------------------------------ the item


@pytest.mark.parametrize("task_id", ["pile:7", "pile:x", "a/b#4", "pile:04", "pile:-4"])
def test_an_item_the_board_did_not_offer_is_refused(task_id):
    out = _plan(_ev("pile_delete", task_id), issues=[_issue(4, "a"), _issue(7, "b")])
    assert out["outcome"] == "refused" and out["steps"] == []


def test_another_pile_or_a_public_one_is_refused():
    out = _plan(_ev("pile_delete", "pile:4"), board=_board(4, repo="eve/_pile"))
    assert out["outcome"] == "refused" and "another pile" in out["reason"]
    run = _gh([_issue(4, "a")], visibility="PUBLIC")
    out = _plan(_ev("pile_delete", "pile:4"), run_gh=run)
    assert out["outcome"] == "refused" and "not a private repo" in out["reason"]


def test_an_item_closed_or_routed_since_is_already_handled():
    out = _plan(_ev("pile_delete", "pile:4"), issues=[_issue(4, "a", state="CLOSED")])
    assert out["outcome"] == "already" and out["steps"] == []
    out = _plan(_ev("pile_drop", "pile:4", reason="dup"),
                issues=[_issue(4, "a", labels=("routed",))])  # fmt: skip
    assert out["outcome"] == "already"


def test_a_bad_event_id_or_an_unknown_action_is_refused():
    ev = {**_ev("pile_delete", "pile:4"), "id": "x; rm -rf /"}
    assert _plan(ev, issues=[_issue(4, "a")])["outcome"] == "refused"
    assert _plan(_ev("done", "pile:4"), issues=[_issue(4, "a")])["outcome"] == "refused"


# ---------------------------------------------------------------- edit, drop, delete


def test_an_edit_keeps_the_old_words_in_a_signed_comment_then_edits():
    out = _plan(_ev("pile_edit", "pile:4", text="call Ana on Friday"),
                issues=[_issue(4, "call Ana", source="voice")])  # fmt: skip
    note, edit = out["steps"]
    assert note["op"] == "comment" and "> call Ana" in note["body"]
    assert "Agent: board-receiver@mac" in note["body"]
    assert note["body"].rstrip("\n").splitlines()[-1] == (
        "<!-- ptb:20261208T100000-abcd1234-ef0123 -->"
    )
    assert edit["op"] == "edit" and edit["title"] == "call Ana on Friday"
    assert edit["body"].startswith("call Ana on Friday\n")
    marks = [capture.parse_capture_marker(x) for x in edit["body"].splitlines()]
    assert {
        "key": capture.capture_key("call Ana on Friday"),
        "source": "voice",
    } in marks


def test_an_edit_to_the_same_words_changes_nothing():
    out = _plan(
        _ev("pile_edit", "pile:4", text="call  Ana"), issues=[_issue(4, "call Ana")]
    )
    assert out["outcome"] == "already"


def test_an_edit_keeps_a_hint_that_lives_only_in_the_body():
    raw = _issue(4, "call Ana")
    raw["body"] = "call Ana\n\n— pile: calls"
    _, edit = _plan(_ev("pile_edit", "pile:4", text="call Bo"), issues=[raw])["steps"]
    assert "— pile: calls" in edit["body"]


def test_a_drop_needs_a_reason_and_closes_as_not_planned():
    out = _plan(_ev("pile_drop", "pile:4", reason="  "), issues=[_issue(4, "a")])
    assert out["outcome"] == "refused" and "reason" in out["reason"]
    out = _plan(_ev("pile_drop", "pile:4", reason="duplicate of\n@bob's #3"),
                issues=[_issue(4, "a")])  # fmt: skip
    ops = [s["op"] for s in out["steps"]]
    assert ops == ["comment", "labels", "close"]
    comment, labels, close = out["steps"]
    assert "→ dropped: duplicate of @​bob's ​#3" in comment["body"]
    assert (
        comment["body"]
        .rstrip("\n")
        .endswith("<!-- ptb:20261208T100000-abcd1234-ef0123 -->")
    )
    assert labels["add"] == ["dropped"] and "pile" in labels["remove"]
    assert close["rest_reason"] == "not_planned"
    assert out["result"] == {"number": 4, "closed": True}


def test_a_delete_closes_as_not_planned_and_keeps_its_labels():
    out = _plan(_ev("pile_delete", "pile:4"), issues=[_issue(4, "a")])
    assert [s["op"] for s in out["steps"]] == ["comment", "close"]
    assert out["steps"][1]["reason"] == "not planned"
    assert out["result"] == {"number": 4, "closed": True}


# ---------------------------------------------------------------------- undo


def _undo(target_action="pile_delete", **kw):
    target = _ev(target_action, "pile:4", reason="dup")
    target["id"] = "20261208T095900-abcd1234-aaaaaa"
    ev = {**_ev("undo", "pile:4"), "undoes": target["id"]}
    receipt = {"status": "posted", "result": {"number": 4, "closed": True}}
    return ev, kw.get("target", target), kw.get("receipt", receipt)


def test_an_undo_reopens_what_a_delete_closed():
    ev, target, receipt = _undo()
    out = _plan(ev, issues=[_issue(4, "a", state="CLOSED")], board=_board(),
                target=target, target_receipt=receipt)  # fmt: skip
    assert out["outcome"] == "plan"
    assert [s["op"] for s in out["steps"]] == ["comment", "reopen"]


def test_an_undo_of_a_drop_puts_it_back_on_the_pile():
    ev, target, receipt = _undo("pile_drop")
    out = _plan(ev, issues=[_issue(4, "a", state="CLOSED", labels=("dropped",))],
                board=_board(), target=target, target_receipt=receipt)  # fmt: skip
    labels = out["steps"][-1]
    assert labels == {"op": "labels", "repo": REPO, "number": 4, "add": ["pile"],
                      "remove": ["dropped"]}  # fmt: skip


@pytest.mark.parametrize(
    "case",
    ["no-target", "other-action", "other-item", "no-receipt", "receipt-not-posted",
     "receipt-other-number", "receipt-not-closed"],
)  # fmt: skip
def test_an_undo_reopens_only_what_a_receipt_says_this_board_closed(case):
    ev, target, receipt = _undo()
    if case == "no-target":
        target = None
    elif case == "other-action":
        target = {**target, "action": "pile_edit"}
    elif case == "other-item":
        target = {**target, "task_id": "pile:5"}
    elif case == "no-receipt":
        receipt = None
    elif case == "receipt-not-posted":
        receipt = {**receipt, "status": "failed"}
    elif case == "receipt-other-number":
        receipt = {"status": "posted", "result": {"number": 5, "closed": True}}
    elif case == "receipt-not-closed":
        receipt = {"status": "posted", "result": {"number": 4}}
    out = _plan(ev, issues=[_issue(4, "a", state="CLOSED")], board=_board(),
                target=target, target_receipt=receipt)  # fmt: skip
    assert out["outcome"] == "refused" and out["steps"] == []


def test_an_undo_of_an_open_item_changes_nothing():
    ev, target, receipt = _undo()
    out = _plan(ev, issues=[_issue(4, "a")], target=target, target_receipt=receipt)
    assert out["outcome"] == "already"


# ------------------------------------------------------------------ the surface


def test_the_cli_reads_the_board_and_prints_the_plan(tmp_path, monkeypatch):
    from openloops import __main__ as cli
    from openloops import pile

    (tmp_path / "pile.json").write_text(json.dumps(_board(4)))
    ev = tmp_path / "ev.json"
    ev.write_text(json.dumps(_ev("pile_delete", "pile:4")))
    monkeypatch.setattr(
        pile, "_run", lambda run_gh, args: _gh([_issue(4, "a")])(list(args))
    )
    out = json.loads(cli.pile_event_plan(str(ev), board=str(tmp_path), by="r@mac",
                                         session="none", repo=REPO))  # fmt: skip
    assert out["outcome"] == "plan" and out["number"] == 4


def test_nothing_here_writes_to_github():
    from pathlib import Path

    src = Path(pile_events.__file__).read_text(encoding="utf-8")
    for write in (
        "subprocess",
        "issue close",
        "issue comment",
        "issue edit",
        "requests",
    ):
        assert write not in src


# ------------------------------------------------------------- review findings


@pytest.mark.parametrize(
    "text",
    [
        "<!<!---->-- ptptb:b:EVT do X -->",
        "a <!<!-- -->-- x",
        "<!-- a <!-- b --> c -->",
    ],
)
def test_nested_or_glued_comments_never_survive(text):
    out = pile_events.store_text(text)
    assert "<!--" not in out and "ptb:" not in out


def test_store_text_is_idempotent():
    once = pile_events.store_text("ping @ana about o/r#12, @@x ##")
    assert pile_events.store_text(once) == once


def test_an_edit_to_words_with_mentions_is_not_replanned():
    words = pile_events.store_text("ask @ana about #12")
    out = _plan(
        _ev("pile_edit", "pile:4", text="ask @ana about #12"),
        issues=[_issue(4, words)],
    )
    assert out["outcome"] == "already"


def test_a_drop_reason_holding_a_credential_is_refused_and_not_echoed():
    out = _plan(
        _ev("pile_drop", "pile:4", reason="see ghp_" + "a" * 36),
        issues=[_issue(4, "a")],
    )
    assert out["outcome"] == "refused" and "credential" in out["reason"]
    assert "ghp_" not in json.dumps(out)


def test_a_credential_split_by_a_comment_is_still_caught():
    out = _plan(_ev("pile_capture", "pile:new", text="ghp_<!-- x -->" + "a" * 36))
    assert out["outcome"] == "refused" and "credential" in out["reason"]


def test_a_board_capture_is_marked_as_coming_from_the_board():
    ev = _ev("pile_capture", "pile:new", text="x")
    (step,) = _plan(ev)["steps"]
    marks = [capture.parse_capture_marker(x) for x in step["body"].splitlines()]
    assert {
        "key": capture.capture_key("x"),
        "source": "board",
        "event": ev["id"],
    } in marks


def _marked(n, *, state="OPEN", labels=("pile",)):
    """An item that already carries the test event's signed comment (a partial run)."""
    note = {"author": {"login": "me"}, "createdAt": "2026-12-08T10:01:00Z",
            "body": "x\n—\nAgent: r\n<!-- ptb:20261208T100000-abcd1234-ef0123 -->\n"}  # fmt: skip
    return _issue(n, "a", state=state, labels=labels, comments=[note])


def test_a_half_run_drop_is_finished_not_left_open():
    out = _plan(
        _ev("pile_drop", "pile:4", reason="dup"),
        issues=[_marked(4, labels=("dropped",))],
    )
    assert out["outcome"] == "plan"
    assert [s["op"] for s in out["steps"]] == ["labels", "close"]
    assert out["result"] == {"number": 4, "closed": True}


def test_a_half_run_delete_or_edit_skips_its_comment():
    out = _plan(_ev("pile_delete", "pile:4"), issues=[_marked(4)])
    assert [s["op"] for s in out["steps"]] == ["close"]
    out = _plan(_ev("pile_edit", "pile:4", text="b"), issues=[_marked(4)])
    assert [s["op"] for s in out["steps"]] == ["edit"]


def test_a_finished_drop_seen_again_still_says_it_closed():
    """The close ran, the receipt was lost: nothing is left to do, and the receipt (a
    plan with no steps is ``posted``) still says this board closed it, so its Undo works."""
    run = _gh([_marked(4, state="CLOSED")], events=[("closed", "2026-12-08T10:01:00Z")])
    out = _plan(_ev("pile_drop", "pile:4", reason="dup"), run_gh=run)
    assert out["outcome"] == "plan" and out["steps"] == []
    assert out["result"] == {"number": 4, "closed": True}
    ev, target, _ = _undo("pile_drop")
    receipt = {"status": "posted", "result": out["result"]}
    target = {**target, "id": "20261208T100000-abcd1234-ef0123", "reason": "dup"}
    ev = {**ev, "undoes": target["id"], "id": "20261208T101000-abcd1234-bbbbbb"}
    undo = _plan(ev, issues=[_marked(4, state="CLOSED", labels=("dropped",))],
                 board=_board(), target=target, target_receipt=receipt)  # fmt: skip
    assert [s["op"] for s in undo["steps"]] == ["comment", "reopen", "labels"]


def test_a_marker_comment_by_anyone_else_never_resumes_a_plan():
    raw = _marked(4, labels=("routed",))
    raw["comments"][0]["author"]["login"] = "someone-else"
    out = _plan(_ev("pile_delete", "pile:4"), issues=[raw])
    assert out["outcome"] == "already" and out["steps"] == []
    raw = _marked(4, state="CLOSED")
    raw["comments"][0]["author"]["login"] = "someone-else"
    out = _plan(_ev("pile_delete", "pile:4"), issues=[raw])
    assert out["outcome"] == "already" and "closed" not in out["result"]


def test_a_half_run_undo_of_a_drop_puts_the_label_back():
    ev, target, receipt = _undo("pile_drop")
    ev = {**ev, "id": "20261208T100000-abcd1234-ef0123"}
    out = _plan(ev, issues=[_marked(4, labels=("dropped",))], board=_board(),
                target=target, target_receipt=receipt)  # fmt: skip
    assert [s["op"] for s in out["steps"]] == ["labels"]
    out = _plan(ev, issues=[_marked(4, labels=("pile",))], board=_board(),
                target=target, target_receipt=receipt)  # fmt: skip
    assert out["outcome"] == "plan" and out["steps"] == []
    assert out["result"] == {"number": 4, "reopened": True}


# ------------------------------------------------- never resume over something newer (#303)


def test_a_half_run_delete_is_not_finished_after_the_owner_reopened_it():
    run = _gh([_marked(4)], events=[("closed", "2026-12-08T10:02:00Z")])
    out = _plan(_ev("pile_delete", "pile:4"), run_gh=run)
    assert out["outcome"] == "already" and "turned back" in out["reason"]
    run = _gh([_marked(4)], events=[("closed", "2026-12-08T09:00:00Z")])  # before it
    out = _plan(_ev("pile_delete", "pile:4"), run_gh=run)
    assert [s["op"] for s in out["steps"]] == ["close"]


def test_a_half_run_edit_is_not_reapplied_over_a_newer_board_action():
    raw = _marked(4)
    raw["comments"].append({"author": {"login": "me"}, "createdAt": "2026-12-08T10:05:00Z",
                            "body": "later edit\n<!-- ptb:20261208T100400-abcd1234-999999 -->"})  # fmt: skip
    out = _plan(_ev("pile_edit", "pile:4", text="b"), issues=[raw])
    assert out["outcome"] == "already" and "newer board action" in out["reason"]


def test_a_newer_marker_by_someone_else_does_not_block_the_resume():
    raw = _marked(4)
    raw["comments"].append({"author": {"login": "eve"}, "createdAt": "2026-12-08T10:05:00Z",
                            "body": "x\n<!-- ptb:20261208T100400-abcd1234-999999 -->"})  # fmt: skip
    out = _plan(_ev("pile_delete", "pile:4"), issues=[raw])
    assert [s["op"] for s in out["steps"]] == ["close"]


def test_a_half_run_undo_is_not_finished_after_the_item_was_closed_again():
    ev, target, receipt = _undo()
    ev = {**ev, "id": "20261208T100000-abcd1234-ef0123"}
    run = _gh(
        [_marked(4, state="CLOSED")], events=[("reopened", "2026-12-08T10:02:00Z")]
    )
    out = _plan(ev, run_gh=run, board=_board(), target=target, target_receipt=receipt)
    assert out["outcome"] == "already" and "turned back" in out["reason"]
    run = _gh([_marked(4, state="CLOSED")])  # the reopen never ran: finish it
    out = _plan(ev, run_gh=run, board=_board(), target=target, target_receipt=receipt)
    assert [s["op"] for s in out["steps"]] == ["reopen"]


# ------------------------------------------------- an edit made from stale words (#302)


def test_an_edit_made_from_words_changed_since_is_refused():
    from openloops.pile_events import shown_key as words_key

    raw = _issue(4, "old words")
    ok = _plan(_ev("pile_edit", "pile:4", text="new", base_key=words_key("old  words")),
               issues=[raw])  # fmt: skip
    assert ok["outcome"] == "plan"
    stale = _plan(_ev("pile_edit", "pile:4", text="new", base_key=words_key("older")),
                  issues=[raw])  # fmt: skip
    assert stale["outcome"] == "refused" and "edited elsewhere" in stale["reason"]
    bad = _plan(_ev("pile_edit", "pile:4", text="new", base_key="XYZ"), issues=[raw])
    assert bad["outcome"] == "refused" and bad["reason"] == "bad base_key"
    none = _plan(_ev("pile_edit", "pile:4", text="new"), issues=[raw])  # an older page
    assert none["outcome"] == "plan"


def test_a_resumed_edit_is_not_refused_by_its_own_first_step():
    from openloops.pile_events import shown_key

    out = _plan(_ev("pile_edit", "pile:4", text="b", base_key=shown_key("a")),
                issues=[_marked(4)])  # fmt: skip
    assert [s["op"] for s in out["steps"]] == ["edit"]


def test_a_resumed_edit_of_an_item_edited_by_hand_since_is_refused():
    """#321: the comment ran, the edit failed, the item was edited by hand: a resume must
    not put the board's words over the hand edit."""
    out = _plan(_ev("pile_edit", "pile:4", text="b", base_key="0" * 16),
                issues=[_marked(4)])  # fmt: skip
    assert out["outcome"] == "refused" and "edited elsewhere" in out["reason"]


def test_a_resumed_close_by_someone_else_is_not_claimed_by_the_board():
    """#321: the close step failed, then the item was closed by hand (or as completed):
    the receipt must not say the board closed it, or its Undo would reopen it."""
    for closer in [
        ("closed", "2026-12-08T10:02:00Z", "someone", "not_planned"),
        ("closed", "2026-12-08T10:02:00Z", "me", "completed"),
        ("closed", "2026-12-08T09:00:00Z"),
    ]:  # before the comment
        run = _gh([_marked(4, state="CLOSED")], events=[closer])
        out = _plan(_ev("pile_delete", "pile:4"), run_gh=run)
        assert out["outcome"] == "already", closer
        ev, target, receipt = _take_back(number=4)
        out = _taken(ev, target, receipt, [_marked(4, state="CLOSED")], events=[closer])
        assert out["outcome"] == "already", closer


def test_an_undo_is_allowed_when_its_close_shares_a_second_with_the_receipt():
    """The receipt's time has microseconds, GitHub's whole seconds (#321)."""
    from openloops.pile_events import _second

    assert _second("2026-12-08T10:00:00.500000+00:00") == _second(
        "2026-12-08T10:00:00Z"
    )
    assert _second("2026-12-08T11:00:00+01:00") == _second("2026-12-08T10:00:00Z")
    assert _second("not a time") is None


def test_the_board_key_names_the_scrubbed_words_so_it_tells_nothing_of_what_was_removed():
    from openloops.board import pile_records
    from openloops.pile_events import shown_key, words_key

    said = "fix " + "/".join(["", "Users", "someone", "x"]) + "  today"
    got = pile_records([{"number": 4, "title": "t", "said": said}], repo=REPO)["items"]
    assert got[0]["words"] != said  # scrubbed
    # the published key names the scrubbed words: it tells nothing about what was removed
    assert got[0]["key"] == shown_key(said) == words_key(got[0]["words"])
    assert got[0]["key"] != words_key(said)


def test_an_edit_s_receipt_names_its_new_words_as_the_next_plan_will_read_them():
    from openloops.pile import parse_item
    from openloops.pile_events import shown_key

    text = "new words @someone #12\nsecond  line\n— pile: errands"
    out = _plan(_ev("pile_edit", "pile:4", text=text), issues=[_issue(4, "old")])
    edit = out["steps"][-1]
    after = parse_item({"number": 4, "title": edit["title"], "body": edit["body"],
                        "labels": [{"name": "pile"}], "createdAt": "2026-12-08T10:00:00Z"})  # fmt: skip
    assert out["result"]["key"] == shown_key(after.said)
    again = _plan(_ev("pile_edit", "pile:4", text="newer", base_key=out["result"]["key"]),
                  issues=[{**_issue(4, "old"), "body": edit["body"], "title": edit["title"]}])  # fmt: skip
    assert again["outcome"] == "plan"


# ------------------------------------------------- take back a capture (#301)


def _take_back(status="posted", number=9, text="buy milk"):
    target = {**_ev("pile_capture", "pile:new", text=text),
              "id": "20261208T095900-abcd1234-cccccc"}  # fmt: skip
    ev = {**_ev("undo", "pile:new"), "undoes": target["id"]}
    receipt = {"status": status, "result": {"number": number, "url": f"u/{number}"}}
    return ev, target, receipt


def _taken(ev, target, receipt, issues, events=()):
    return _plan(ev, run_gh=_gh(issues, events=events), board=_board(), target=target,
                 target_receipt=receipt)  # fmt: skip


def test_a_filed_capture_taken_back_is_closed_as_not_planned():
    ev, target, receipt = _take_back()
    out = _taken(ev, target, receipt, [_issue(9, "buy milk", source="board")])
    assert out["outcome"] == "plan" and out["number"] == 9
    assert [s["op"] for s in out["steps"]] == ["comment", "close"]
    assert out["steps"][1]["rest_reason"] == "not_planned"
    assert out["result"] == {"number": 9, "closed": True}


def test_a_capture_still_being_filed_or_that_filed_nothing_is_not_taken_back():
    for status in (
        "processing",
        None,
    ):  # not yet: planned again in the next sweep (#307)
        ev, target, receipt = _take_back(status=status)
        out = _taken(ev, target, receipt if status else None, [])
        assert out["outcome"] == "retry" and not out["steps"]
    ev, target, receipt = _take_back(status="failed")
    receipt["result"]["transient"] = True
    assert _taken(ev, target, receipt, [])["outcome"] == "retry"
    for status in (
        "recorded",
        "failed",
    ):  # recorded: the words were on the pile already
        ev, target, receipt = _take_back(status=status)
        out = _taken(ev, target, receipt, [_issue(9, "buy milk", source="board")])
        assert out["outcome"] == "already" and not out["steps"]


def test_take_back_never_closes_an_item_the_capture_did_not_file():
    ev, target, receipt = _take_back()
    for raw in (
        _issue(9, "buy milk", source="voice"),  # not a board capture
        _issue(9, "buy oat milk", source="board"),  # edited since
        _issue(9, "buy milk", source="board", labels=("routed",)),
        _issue(9, "buy milk", source="board", state="CLOSED"),
    ):
        out = _taken(ev, target, receipt, [raw])
        assert out["outcome"] == "already" and not out["steps"], raw
    bad = {**receipt, "result": {"number": "9"}}
    assert _taken(ev, target, bad, [])["outcome"] == "refused"
    other = {**target, "action": "pile_edit"}
    assert _taken(ev, other, receipt, [])["outcome"] == "refused"


def test_a_half_run_take_back_finishes_its_close():
    ev, target, receipt = _take_back(number=4)
    out = _taken(ev, target, receipt, [_marked(4)])
    assert [s["op"] for s in out["steps"]] == ["close"]
    out = _taken(ev, target, receipt, [_marked(4, state="CLOSED")],
                 events=[("closed", "2026-12-08T10:01:01Z")])  # fmt: skip
    assert out["outcome"] == "plan" and out["steps"] == [] and out["result"]["closed"]


def test_the_shown_key_is_the_same_on_every_machine(monkeypatch, tmp_path):
    from openloops.pile_events import shown_key

    words = "see " + "/".join(["", "Users", "someone", "notes"])
    here = shown_key(words)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert shown_key(words) == here


def test_a_batch_id_on_an_event_changes_nothing_in_its_plan():
    plain = _plan(_ev("pile_delete", "pile:4"), issues=[_issue(4, "w")])
    batched = _plan(_ev("pile_delete", "pile:4", batch="b1"), issues=[_issue(4, "w")])
    assert batched["steps"] == plain["steps"] and batched["outcome"] == "plan"


# ------------------------------------------------- a capture that lost its receipt (#307)


def test_a_board_capture_names_its_event_in_its_hidden_key():
    ev = _ev("pile_capture", "pile:new", text="call Ana")
    (step,) = _plan(ev)["steps"]
    marks = capture.marks_in([(step["body"], "u", "OPEN")])
    assert marks[capture.capture_key("call Ana")]["event"] == ev["id"]
    from openloops.pile import parse_item

    item = parse_item({"number": 1, "title": "t", "body": step["body"]})
    assert item.capture_event == ev["id"] and item.said == "call Ana"


def test_a_capture_filed_by_a_run_that_lost_its_receipt_is_posted_not_already():
    ev = _ev("pile_capture", "pile:new", text="call Ana")
    ours = _issue(9, "call Ana", source="board", event=ev["id"])
    out = _plan(ev, issues=[ours])
    assert out["outcome"] == "plan" and out["steps"] == []
    assert out["result"]["number"] == 9  # its receipt is posted: it can be taken back
    other = _issue(9, "call Ana", source="board", event="20261201T000000-zzzz-000000")
    assert _plan(ev, issues=[other])["outcome"] == "already"


def test_take_back_leaves_an_item_another_event_filed():
    ev, target, receipt = _take_back()
    mine = _issue(9, "buy milk", source="board", event=target["id"])
    assert _taken(ev, target, receipt, [mine])["outcome"] == "plan"
    theirs = _issue(9, "buy milk", source="board", event="20261201T000000-zzzz-000000")
    assert _taken(ev, target, receipt, [theirs])["outcome"] == "already"


def test_a_marker_with_a_bad_event_keeps_its_key_and_drops_the_event():
    import json

    line = (
        "<!-- openloops-capture "
        + json.dumps(
            {"v": 1, "key": "0123456789abcdef", "source": "board", "event": "a b<"}
        )
        + " -->"
    )
    assert capture.parse_capture_marker(line) == {
        "key": "0123456789abcdef",
        "source": "board",
    }
    with pytest.raises(ValueError):
        capture.capture_marker("0123456789abcdef", source="board", event="a b")


def test_an_edited_capture_that_lost_its_receipt_is_still_found_by_its_event():
    ev = _ev("pile_capture", "pile:new", text="call Ana")
    filed = _issue(9, "call Ana", source="board", event=ev["id"])
    edit = _plan(_ev("pile_edit", "pile:9", text="call Ana at 5"), issues=[filed],
                 board=_board(9))["steps"][-1]  # fmt: skip
    edited = {**filed, "title": edit["title"], "body": edit["body"]}
    out = _plan(
        ev, issues=[edited]
    )  # its words changed: found by the event, not the key
    assert (
        out["outcome"] == "plan" and out["steps"] == [] and out["result"]["number"] == 9
    )


# ------------------------------------------------------------- review of #304 (#314)


def test_an_undo_never_unroutes_an_item_routed_since():
    ev, target, receipt = _undo("pile_drop")
    out = _plan(ev, issues=[_issue(4, "a", state="CLOSED", labels=("routed",))],
                board=_board(), target=target, target_receipt=receipt)  # fmt: skip
    assert out["outcome"] == "already" and out["steps"] == []


def test_an_undo_leaves_an_item_closed_again_since_this_board_closed_it():
    ev, target, receipt = _undo()
    receipt = {**receipt, "at": "2026-12-08T10:00:00Z"}
    run = _gh(
        [_issue(4, "a", state="CLOSED")], events=[("closed", "2026-12-08T11:00:00Z")]
    )
    out = _plan(ev, board=_board(), target=target, target_receipt=receipt, run_gh=run)
    assert out["outcome"] == "already" and out["steps"] == []
    run = _gh(
        [_issue(4, "a", state="CLOSED")], events=[("closed", "2026-12-08T09:59:00Z")]
    )
    out = _plan(ev, board=_board(), target=target, target_receipt=receipt, run_gh=run)
    assert [s["op"] for s in out["steps"]] == ["comment", "reopen"]


def test_an_undo_of_a_drop_reopened_by_hand_still_puts_it_back_on_the_pile():
    ev, target, receipt = _undo("pile_drop")
    out = _plan(ev, issues=[_issue(4, "a", labels=("dropped",))], board=_board(),
                target=target, target_receipt=receipt)  # fmt: skip
    assert out["steps"] == [{"op": "labels", "repo": REPO, "number": 4, "add": ["pile"],
                             "remove": ["dropped"]}]  # fmt: skip


def test_an_edit_of_a_title_only_item_quotes_the_title():
    item = {
        **_issue(4, "call Ana"),
        "body": _issue(4, "call Ana")["body"].split("\n\n", 1)[1],
    }
    out = _plan(_ev("pile_edit", "pile:4", text="call Ana on Friday"), issues=[item])
    assert "> call Ana" in out["steps"][0]["body"]


@pytest.mark.parametrize("event", [[], "x", 3, None])
def test_an_event_that_is_not_an_object_is_refused(event):
    out = event_plan(event, pile_file=_board(4), repo=REPO, run_gh=_gh(), **WHO)
    assert out["outcome"] == "refused" and out["reason"] == "not an event"


def test_a_close_in_the_same_second_as_the_comment_is_seen_by_a_resume():
    ctx = pile_events._Ctx(event=_ev("pile_drop", "pile:4"), row={})
    ctx.repo, ctx.run_gh = REPO, _gh(events=[("closed", "2026-12-08T10:00:00Z")])
    item = type("I", (), {"number": 4})()
    assert ctx._since(item, "closed", "2026-12-08T10:00:00Z")
    assert not ctx._since(item, "closed", "2026-12-08T10:00:00Z", same_second=False)


# ------------------------------------------------- lost receipts (#321)


def test_a_lost_receipt_finds_its_capture_closed_since_and_files_nothing_again():
    ev = _ev("pile_capture", "pile:new", text="buy milk")
    closed = _issue(9, "buy milk", source="board", event=ev["id"], state="CLOSED")
    out = _plan(ev, issues=[closed])
    assert out["outcome"] == "already" and out["result"]["number"] == 9
    assert out["steps"] == []


def test_a_lost_receipt_is_not_hidden_by_another_item_with_the_same_words():
    ev = _ev("pile_capture", "pile:new", text="buy milk")
    other = _issue(9, "buy milk", source="voice")
    mine = _issue(10, "buy milk", source="board", event=ev["id"])
    out = _plan(ev, issues=[other, mine])
    assert out["outcome"] == "plan" and out["steps"] == []
    assert out["result"]["number"] == 10


def test_the_board_ids_differ_without_random_uuid():
    from pathlib import Path

    page = (
        Path(pile_events.__file__).parent / "data" / "board" / "index.html"
    ).read_text(encoding="utf-8")
    assert "crypto.getRandomValues" in page and "ridSeq" in page


def test_an_undo_does_not_reopen_what_the_owner_closed_after_the_board():
    """#321 review: the board closed it, the owner reopened it and closed it as completed,
    the receipt was lost: the last close is the owner's, so it is not the board's."""
    run = _gh([_marked(4, state="CLOSED")],
              events=[("closed", "2026-12-08T10:01:00Z"),
                      ("reopened", "2026-12-08T10:05:00Z"),
                      ("closed", "2026-12-08T10:06:00Z", "me", "completed")])  # fmt: skip
    out = _plan(_ev("pile_delete", "pile:4"), run_gh=run)
    assert out["outcome"] == "already"


def test_a_capture_is_found_though_the_phone_clock_ran_ahead():
    """#321 review: the event says 10:00, GitHub filed it at 09:55 and it was closed: the
    closed-issues query starts a day early, so it is not filed twice."""
    ev = _ev("pile_capture", "pile:new", text="buy milk")
    closed = {**_issue(9, "buy milk", source="board", event=ev["id"], state="CLOSED"),
              "updatedAt": "2026-12-08T09:55:00Z"}  # fmt: skip
    out = _plan(ev, issues=[closed])
    assert out["outcome"] == "already" and out["result"]["number"] == 9


def test_an_impossible_event_time_falls_back_to_the_open_issues():
    ev = {
        **_ev("pile_capture", "pile:new", text="buy milk"),
        "createdAt": "2026-13-45T99:99",
    }
    out = _plan(ev, issues=[])
    assert out["outcome"] == "plan" and out["steps"][0]["op"] == "create_issue"


def test_an_open_item_wins_over_a_closed_duplicate_of_the_same_event():
    from openloops.capture import capture_key, capture_marker, events_in

    m = capture_marker(capture_key("x"), source="board", event="E1")
    got = events_in([(f"x\n{m}", "u/1", "CLOSED"), (f"x\n{m}", "u/2", "OPEN"),
                     (f"x\n{m}", "u/3", "CLOSED")])  # fmt: skip
    assert got["E1"] == {"url": "u/2", "state": "OPEN"}
