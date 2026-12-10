"""#358: how the owner answered the decisions agents made (ADR-010), counted."""

import json
from datetime import datetime, timezone

from openloops import vetoes as V
from openloops.__main__ import vetoes as cli_vetoes

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)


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
    kept = "Kept by the owner.\n<!-- ptb:1 -->"
    vetoed = "Vetoed by the owner. Too early.\n<!-- ptb:2 -->"
    out, gh = _count([
        _node(1, state="CLOSED", comments=[("me", kept)]),
        _node(2, comments=[("me", vetoed)]),
        _node(3, state="CLOSED", comments=[("me", vetoed)]),
        _node(4, state="CLOSED"),  # closed by hand: the decision stands
        _node(5),
    ])  # fmt: skip
    assert out["listed"] and out["counts"] == {
        "kept": 1, "vetoed": 2, "closed": 1, "unanswered": 1, "total": 5, "not_owner": 0
    }  # fmt: skip
    assert out["veto_rate"] == round(2 / 3, 3)
    assert [r["state"] for r in out["rows"]] == [
        "kept", "vetoed", "vetoed", "closed", "unanswered"
    ]  # fmt: skip
    (q,) = gh.queries
    assert (
        "label:agent-decided" in q
        and "created:>=2026-11-10" in q
        and "is:open" not in q
    )


def test_only_my_own_comments_answer_and_the_newest_answer_wins():
    out, _ = _count([
        _node(1, comments=[("stranger", "Vetoed by the owner.")]),
        _node(2, comments=[("me", "Vetoed by the owner."), ("me", "Kept by the owner.")]),
        _node(3, comments=[("me", "I kept by the owner. no")]),  # not the receiver's words
    ])  # fmt: skip
    assert [r["state"] for r in out["rows"]] == ["kept", "unanswered", "unanswered"]
    assert out["veto_rate"] == 0.0


def test_an_issue_someone_else_opened_is_no_record():
    out, _ = _count(
        [_node(1, author="stranger", comments=[("me", "Vetoed by the owner.")])]
    )
    assert out["counts"]["total"] == 0 and out["counts"]["not_owner"] == 1
    assert out["veto_rate"] is None


def test_nothing_read_is_not_reported_as_no_vetoes():
    out = V.veto_counts(owners=["me"], now=NOW, run_gh=Gh({}, fail={"me"}))
    assert out["listed"] is False and out["errors"] == ["me: rate limited"]


def test_the_cli_prints_the_counts_and_the_rate(monkeypatch):
    from openloops import tools

    out, _ = _count([
        _node(1, comments=[("me", "Vetoed by the owner.")]),
        _node(2, author="x"),
    ])  # fmt: skip
    monkeypatch.setattr(tools, "vetoes", lambda **kw: out)
    text = cli_vetoes()
    assert "1 decided since 2026-11-10: 0 kept, 1 vetoed" in text
    assert "veto rate 100% of answered" in text and "1 labelled by someone else" in text
