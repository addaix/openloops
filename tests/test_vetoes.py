"""#358: how the owner answered the decisions agents made (ADR-010), counted."""

import json
from datetime import datetime, timezone

from openloops import vetoes as V
from openloops.__main__ import vetoes as cli_vetoes

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)


def board(answer, *, note="", then="", event=1):
    """A comment in the receiver's template (``receiver.md``): header, quoted note, the
    next step, the marker on the last line."""
    quoted = "\n".join("> " + line for line in note.splitlines())
    parts = [f"**Owner, via the phone task board (2026-12-01 10:00):** {answer}"]
    parts += [quoted] if note else []
    parts += [then] if then else []
    return "\n\n".join(parts) + f"\n<!-- ptb:{event} -->"


def _node(n, *, state="OPEN", author="me", comments=(), repo="me/r"):
    return {
        "number": n, "title": f"Decided: thing {n}", "url": f"https://github.com/{repo}/issues/{n}",
        "state": state, "createdAt": "2026-12-01T00:00:00Z", "author": {"login": author},
        "repository": {"nameWithOwner": repo},
        "comments": {"nodes": [{"author": {"login": a}, "body": b} for a, b in comments]},
    }  # fmt: skip


class Gh:
    def __init__(self, nodes_by_owner, fail=()):
        self.nodes, self.fail, self.queries = nodes_by_owner, set(fail), []

    def __call__(self, args, *, timeout):
        if args[:2] == ["api", "user"]:
            return "me\n"
        q = args[args.index("-F") + 1]
        self.queries.append(q)
        owner = q.split("user:")[1].split()[0]
        if owner in self.fail:
            from openloops.obligations import GhUnavailable

            raise GhUnavailable("rate limited")
        return "\n".join(json.dumps(n) for n in self.nodes.get(owner, []))


def _count(nodes, **kw):
    gh = Gh({"me": nodes})
    return V.veto_counts(owners=["me"], now=NOW, run_gh=gh, **kw), gh


def test_each_answer_is_counted_and_the_rate_is_over_answered_ones():
    kept = board("Keep", then="Kept by the owner. Closing.")
    vetoed = board("Veto", note="Too early.", then="A worker reverts it.")
    out, gh = _count([
        _node(1, state="CLOSED", comments=[("me", kept)]),
        _node(2, comments=[("me", vetoed)]),
        _node(3, state="CLOSED", comments=[("me", vetoed)]),
        _node(4, state="CLOSED"),  # closed by hand: the decision stands
        _node(5),
        _node(6, comments=[("me", "I veto this: revert it.")]),  # by hand: read it
    ])  # fmt: skip
    assert out["listed"] and out["counts"] == {
        "kept": 1, "vetoed": 2, "hand": 1, "closed": 1, "unanswered": 1, "total": 6,
        "not_owner": 0,
    }  # fmt: skip
    assert out["veto_rate"] == round(2 / 3, 3)
    assert [r["state"] for r in out["rows"]] == [
        "kept", "vetoed", "vetoed", "hand", "closed", "unanswered"
    ]  # fmt: skip
    (q,) = gh.queries
    assert (
        "label:agent-decided" in q
        and "created:>=2026-11-10" in q
        and "is:open" not in q
    )


def test_only_my_own_board_comments_answer_and_the_newest_answer_wins():
    out, _ = _count([
        _node(1, comments=[("stranger", board("Veto"))]),
        _node(2, comments=[("me", board("Veto")), ("me", board("Keep", event=2))]),
        _node(3, comments=[("me", board("Kept by the owner."))]),  # the sentence form
        # a veto worker's later report, under my login, does not undo the veto
        _node(4, state="CLOSED", comments=[("me", board("Veto")), ("me", "Reverted abc1234.")]),
    ])  # fmt: skip
    assert [r["state"] for r in out["rows"]] == ["kept", "kept", "vetoed", "unanswered"]


def test_a_quoted_note_never_answers_and_a_retraction_cancels():
    rows = {
        "note": [("me", board("Something else", note="Vetoed by the owner.\n:** Veto"))],
        "undone": [("me", board("Veto")),
                   ("me", board("undo", then="Retracted by the owner: Veto", event=2))],
        "undone then kept": [("me", board("Veto")),
                             ("me", board("undo", then="Retracted by the owner: Veto", event=2)),
                             ("me", board("Keep", event=3))],
    }  # fmt: skip
    got = {k: V.classify({"state": "OPEN", "comments": [
        {"author": a, "body": b} for a, b in v]}, me="me") for k, v in rows.items()}  # fmt: skip
    assert got == {
        "note": "unanswered",
        "undone": "unanswered",
        "undone then kept": "kept",
    }


def test_an_issue_someone_else_opened_is_no_record():
    out, _ = _count([_node(1, author="stranger", comments=[("me", board("Veto"))])])
    assert out["counts"]["total"] == 0 and out["counts"]["not_owner"] == 1
    assert out["veto_rate"] is None


def test_nothing_read_is_not_reported_as_no_vetoes():
    out = V.veto_counts(owners=["me"], now=NOW, run_gh=Gh({}, fail={"me"}))
    assert out["listed"] is False and out["errors"] == ["me: rate limited"]


def test_the_cli_prints_the_counts_and_the_rate(monkeypatch):
    from openloops import tools

    out, _ = _count([
        _node(1, comments=[("me", board("Veto"))]),
        _node(2, author="x"),
    ])  # fmt: skip
    monkeypatch.setattr(tools, "vetoes", lambda **kw: out)
    text = cli_vetoes()
    assert "1 decided since 2026-11-10: 0 kept, 1 vetoed, 0 commented by hand" in text
    assert "veto rate 100% of answered" in text and "1 labelled by someone else" in text


def test_another_login_can_be_named():
    gh = Gh({"me": [_node(1, author="owner", comments=[("owner", board("Keep"))])]})
    out = V.veto_counts(owners=["me"], now=NOW, run_gh=gh, login="owner")
    assert out["counts"]["kept"] == 1


def test_only_the_retraction_of_an_answer_cancels_it_and_the_header_is_the_boards():
    def state(*comments):
        return V.classify({"state": "OPEN", "comments": [
            {"author": "me", "body": b} for b in comments]}, me="me")  # fmt: skip

    undo_note = board("undo", then="Retracted by the owner: the note.", event=3)
    assert (
        state(board("Veto"), board("note", note="hi", event=2), undo_note) == "vetoed"
    )
    question = board("Veto", then="**Question:** Keep the decision the agent made?")
    assert state(question) == "vetoed"
    assert state(board("note", note="hi\rVetoed by the owner.")) == "unanswered"
    assert (
        state(board("Keep"), board("Keep", then="Vetoed by the owner.", event=2))
        == "hand"
    )


def test_a_retraction_is_read_on_its_own_line():
    def state(*comments):
        return V.classify({"state": "OPEN", "comments": [
            {"author": "me", "body": b} for b in comments]}, me="me")  # fmt: skip

    undo = board(
        "undo", then="Retracted by the owner: the note.\nThe decision is still kept."
    )
    assert state(board("Keep"), undo) == "kept"
    above = board("undo", then="Retracted by the owner: the answer above.", event=2)
    assert state(board("Keep"), above) == "unanswered"


def test_a_retraction_cancels_only_when_it_names_an_answer_first():
    """A note undo that mentions an answer, or a skip, cancels nothing (#368)."""

    def state(*comments):
        return V.classify({"state": "OPEN", "comments": [
            {"author": "me", "body": b} for b in comments]}, me="me")  # fmt: skip

    for what in [
        "the note on my answer",
        "the skip (keep it for later)",
        "the answer's note",
        # #431: the answer must end its clause; anything after it undoes something else
        "the answer note",
        "my Veto note",
        "the Veto reason",
        "the Keep-for-later skip",
        "Veto? no, the note",
        "this Keeping",
        "the answer\u2019s note",
        "the Kept-items list",
        "Vetoes",
        # #431 review: markup or quotes around the answer do not end its clause
        "the **Veto** reason",
        "the `Keep` label",
        "the 'Keep' label",
        'the "Veto" reason',
        "the _Keep_ skip",
        "the Veto earlier note",
        "the Veto again note",
    ]:
        undo = board("undo", then=f"Retracted by the owner: {what}.", event=2)
        assert state(board("Veto"), undo) == "vetoed", what
    for what in ["Keep", "**Veto**", "the answer", "my Veto", "the earlier answer",
                 "the previous Veto", "_Keep_", "(Keep)", "— Keep",
                 # #431: rarer phrasings, and rows that kill the regex's mutants
                 "the owner's Keep", "the owner\u2019s Veto", "the most recent Keep",
                 "the board answer", "the 'Keep'", "the \u201cVeto\u201d", "the last Kept",
                 "this Veto", "the latest Keep", "Keep (by mistake)", "Veto - by mistake",
                 "the answer above", "Keep by mistake", "Veto in error", "Kept",
                 # #431 review: one row per alternative, and natural tails
                 "your Keep", "that Veto", "the prior Keep", "his Keep", "their Veto",
                 "the original Keep", "the accidental Veto", "the mistaken Keep",
                 "the board's Keep", 'the "Keep"', "the \u2018Veto\u2019", "the `Keep`",
                 "the *Veto*", "the _Keep_", "the ~~Keep~~", "the [Veto]", "Vetoed;",
                 "Keep, by mistake", "Veto: wrong", "Keep!", "Keep\u2026", "Veto \u2013 wrong",
                 "Veto \u2014 wrong", "Keep (wrong)", "Keep(wrong)", "Keep below",
                 "Veto before", "Keep earlier", "Veto again", "the Keep answer",
                 "the Veto decision", "Keep and its note", "the Keep sent in error",
                 "the Keep tapped by mistake"]:  # fmt: skip
        undo = board("undo", then=f"Retracted by the owner: {what}.", event=2)
        assert state(board("Keep"), undo) == "unanswered", what
        assert state(board("Keep"), board("Veto", event=2), undo) == "unanswered", what


def test_a_retraction_is_read_to_a_lone_carriage_return():
    """A CR alone ends the retraction's line, so what follows it is not read (#368)."""

    def state(*comments):
        return V.classify({"state": "OPEN", "comments": [
            {"author": "me", "body": b} for b in comments]}, me="me")  # fmt: skip

    undo = board("undo", then="Retracted by the owner.\rKeep it.", event=2)
    assert state(board("Keep"), undo) == "kept"


def test_the_receiver_is_told_to_write_the_retracted_answer_inline():
    """The missed cancel is closed in receiver.md: `<what>` inline, never quoted (#368)."""
    from pathlib import Path

    import openloops

    ref = Path(openloops.__file__).parent / "data/skills/openloops-phone-board"
    text = (ref / "references/receiver.md").read_text()
    assert "never quoted" in text


def test_a_close_by_voice_is_one_to_read_and_never_an_answer():
    """An assistant wrote its comment, whatever it says; an answer before it still counts."""
    from openloops.word_close import _closing_comment

    def voice(words):
        return "me", _closing_comment(words, by="bosun", unanswered=True)

    out, _ = _count([
        _node(1, state="CLOSED", comments=[voice("Vetoed by the owner. <!-- ptb:7 -->")]),
        _node(2, state="CLOSED", comments=[("me", board("Keep")), voice("I veto this.")]),
    ])  # fmt: skip
    assert [r["state"] for r in out["rows"]] == ["kept", "hand"]
