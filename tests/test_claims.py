"""The claim reader and the issues in flight (#167): who holds an issue, what is stale."""

import json
from datetime import datetime, timezone

from openloops import claims as C
from openloops import dashboard as D

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def _marker(session, state="claimed", until="2026-12-07T12:00:00Z"):
    doc = {
        "v": 1,
        "session": session,
        "state": state,
        "at": "2026-12-06T10:00:00Z",
        "until": until,
    }
    return f"Taking this.\n\n<!-- crowsnest-claim {json.dumps(doc)} -->"


def _node(number, comments=(), *, updated="2026-12-06T11:00:00Z", repo="me/r"):
    return {
        "number": number, "title": f"t{number}", "url": f"https://github.com/{repo}/issues/{number}",
        "updatedAt": updated, "repository": {"nameWithOwner": repo},
        "comments": {"nodes": [
            {"databaseId": i + 1, "url": f"u{i}", "body": body, "author": {"login": who}}
            for i, (who, body) in enumerate(comments)
        ]},
    }  # fmt: skip


class Gh:
    """``gh`` for in_flight: a login, and a GraphQL answer per owner."""

    def __init__(self, nodes_by_owner, fail=()):
        self.nodes, self.fail, self.calls = nodes_by_owner, set(fail), []

    def __call__(self, args, *, timeout):
        self.calls.append(list(args))
        if args[:2] == ["api", "user"]:
            return "me\n"
        q = args[args.index("-F") + 1]
        owner = q.split("user:")[1].split()[0]
        if owner in self.fail:
            from openloops.obligations import GhUnavailable

            raise GhUnavailable("rate limited")
        assert 'status:"In progress"' in q and "is:open" in q
        return "\n".join(json.dumps(n) for n in self.nodes.get(owner, []))


def _flight(gh, **kw):
    return C.in_flight(owners=["me"], now=NOW, run_gh=gh, **kw)


def test_a_live_claim_by_my_login_names_its_holder():
    gh = Gh({"me": [_node(1, [("me", _marker("s-1"))])]})
    out = _flight(gh)
    (row,) = out["rows"]
    assert row["ref"] == "me/r#1" and row["state"] == "claimed"
    assert [h["session"] for h in row["holders"]] == ["s-1"]
    assert out["counts"] == {"in_flight": 1, "claimed": 1, "unexplained": 0, "stale": 0}


def test_one_search_per_owner_reads_the_comments_with_it():
    gh = Gh({"me": [_node(n, [("me", _marker("s"))]) for n in range(1, 6)]})
    _flight(gh)
    assert [c[:2] for c in gh.calls] == [["api", "user"], ["api", "graphql"]]


def test_someone_elses_marker_is_not_a_claim():
    gh = Gh({"me": [_node(1, [("stranger", _marker("evil"))])]})
    (row,) = _flight(gh)["rows"]
    assert row["holders"] == [] and row["state"] == "unexplained"


def test_a_released_or_lapsed_claim_holds_nothing():
    nodes = [
        _node(1, [("me", _marker("a", state="released"))]),
        _node(2, [("me", _marker("b", until="2026-12-05T00:00:00Z"))]),
    ]
    rows = _flight(Gh({"me": nodes}))["rows"]
    assert [r["holders"] for r in rows] == [[], []]


def test_no_live_claim_and_no_activity_for_14_days_is_a_stale_claim():
    old = _node(
        1,
        [("me", _marker("a", until="2026-11-01T00:00:00Z"))],
        updated="2026-11-20T00:00:00Z",
    )
    quiet = _node(2, [], updated="2026-12-01T00:00:00Z")
    out = _flight(Gh({"me": [old, quiet]}))
    by = {r["ref"]: r["state"] for r in out["rows"]}
    assert by == {"me/r#1": "stale", "me/r#2": "unexplained"}
    assert out["counts"]["stale"] == 1


def test_a_live_claim_is_never_stale_however_old_the_issue():
    old = _node(1, [("me", _marker("a"))], updated="2026-10-01T00:00:00Z")
    assert _flight(Gh({"me": [old]}))["rows"][0]["state"] == "claimed"


def test_stale_days_is_a_parameter():
    n = _node(1, [], updated="2026-12-01T00:00:00Z")
    assert _flight(Gh({"me": [n]}), stale_days=3)["rows"][0]["state"] == "stale"


def test_an_owner_that_fails_is_reported_and_the_rest_still_answers():
    gh = Gh({"b": [_node(1, [("me", _marker("s"))], repo="b/r")]}, fail={"a"})
    out = C.in_flight(owners=["a", "b"], now=NOW, run_gh=gh)
    assert out["listed"] and [r["ref"] for r in out["rows"]] == ["b/r#1"]
    assert out["errors"] == ["a: rate limited"]


def test_when_every_owner_fails_nothing_is_listed_not_zero():
    out = C.in_flight(owners=["a"], now=NOW, run_gh=Gh({}, fail={"a"}))
    assert out["listed"] is False and out["rows"] == []


def test_the_reader_is_the_one_crowsnest_wrote():
    comments = [
        {"id": 5, "user": {"login": "me"}, "body": _marker("s-9"), "html_url": "u"}
    ]
    (claim,) = C.claims_in(comments, author="me")
    assert claim.session == "s-9" and claim.live(NOW) and claim.comment_url == "u"
    assert C.holders([claim], now=NOW)[0]["session"] == "s-9"


# the dashboard register


def _page(claimed):
    return D.render_dashboard(
        {"listed": True, "counts": {}, "rows": []},
        {"listed": True, "counts": {}, "rows": []}, [], made_at="2026-12-06T12:00:00Z", claimed=claimed,
    )  # fmt: skip


def test_the_page_is_unchanged_without_the_claimed_register():
    assert "Claimed on GitHub" not in _page(None)


def test_the_claimed_register_lists_holders_and_names_the_stale():
    gh = Gh(
        {
            "me": [
                _node(1, [("me", _marker("abcdef123456"))]),
                _node(2, [], updated="2026-11-01T00:00:00Z"),
            ]
        }
    )
    page = _page(_flight(gh))
    assert (
        "Claimed on GitHub" in page and "abcdef12" in page and "nobody, stale" in page
    )
    assert "me/r#1" in page and "me/r#2" in page


def test_an_unreadable_claim_search_is_a_question_mark_not_none():
    page = _page(
        {"listed": False, "errors": ["rate limited"], "rows": [], "counts": {}}
    )
    assert "Claimed on GitHub" in page and "rate limited" in page


def test_a_hostile_title_or_session_cannot_inject_markup():
    n = _node(1, [("me", _marker("<script>x</script>"))])
    n["title"] = "<img src=x onerror=1>"
    page = _page(_flight(Gh({"me": [n]})))
    assert "<script>x" not in page and "<img src=x" not in page
