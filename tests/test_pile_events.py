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


def _issue(n, words, *, state="OPEN", labels=("pile",), source="voice", comments=()):
    marker = capture.capture_marker(capture.capture_key(words), source=source)
    return {"number": n, "title": words.splitlines()[0], "body": f"{words}\n\n{marker}",
            "labels": [{"name": x} for x in labels], "createdAt": "2026-12-06T10:00:00Z",
            "url": f"https://github.com/{REPO}/issues/{n}", "state": state,
            "comments": list(comments)}  # fmt: skip


def _gh(issues=(), *, visibility="PRIVATE", outside=0):
    """A fake gh: visibility and collaborators, the open issues' read-back, one issue."""
    by_number = {i["number"]: i for i in issues}
    calls = []

    def run(args, *, timeout=None):
        calls.append(list(args))
        if args[:2] == ["repo", "view"]:
            return visibility + "\n"
        if args[0] == "api" and "collaborators" in " ".join(args):
            return f"{outside}\n"
        if args[:2] == ["api", "graphql"]:
            nodes = [{"body": i["body"], "url": i["url"], "state": i["state"]}
                     for i in issues if i["state"] == "OPEN"]  # fmt: skip
            return json.dumps({"data": {"repository": {"issues": {"nodes": nodes}}}})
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
