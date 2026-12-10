"""#361: a duplicate is a repeat of an earlier item or loop, and the earlier one counts it."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from openloops import pile as P
from openloops import remind as R
from openloops import tools
from openloops.loops import new_loop

from test_pile import ME, REPO, FakeGh, _issue

NOW = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)


def test_a_repeat_of_a_pile_item_records_the_return_there_then_closes():
    gh = FakeGh([_issue(1, "call the bank"), _issue(5, "call the bank again")])
    plan = P.plan(
        5, "repeat", reading="same as #1", of="#1", repo=REPO, run_gh=gh, now=NOW, **ME
    )
    first, note, labels, close = plan["steps"]
    assert first == {
        "op": "comment", "repo": REPO, "number": 1,
        "body": P.returned_comment(f"https://github.com/{REPO}/issues/5", "2026-12-10T08:00:00Z"),
    }  # fmt: skip
    assert (
        note["number"] == 5
        and f"repeat of https://github.com/{REPO}/issues/1" in note["body"]
    )
    assert labels["add"] == [P.ROUTED] and close["reason"] == "not planned"
    assert all(c[:2] != ["issue", "comment"] for c in gh.calls)  # planned, not written


def test_a_repeat_of_a_loop_names_the_loop_step():
    gh = FakeGh([_issue(5, "call the bank again")])
    plan = P.plan(
        5, "repeat", reading="r", of="loop-20261201-abc123", repo=REPO, run_gh=gh, **ME
    )
    assert plan["steps"][0] == {
        "op": "loop_returned", "loop": "loop-20261201-abc123", "by": ME["by"],
        "source": f"https://github.com/{REPO}/issues/5",
    }  # fmt: skip


@pytest.mark.parametrize(
    "of", [None, "", "5", "#5", "abc", "123x", "loop-x;rm", "$(id)"]
)
def test_a_repeat_needs_another_original(of):
    gh = FakeGh([_issue(5, "x")])
    with pytest.raises(ValueError):
        P.plan(5, "repeat", reading="r", of=of, repo=REPO, run_gh=gh, **ME)


def test_the_listing_counts_returns_once_per_capture_and_sorts_by_them(monkeypatch):
    def back(n, at, how="OWNER"):
        body = P.returned_comment(f"https://github.com/{REPO}/issues/{n}", "2099-01-01")
        return {"body": body, "createdAt": at, "authorAssociation": how}

    one = _issue(1, "first")
    two = _issue(2, "second", created="2026-11-22T00:00:00Z")
    two["comments"] = [back(7, "2026-12-01T00:00:00Z"), back(7, "2026-12-01T00:00:00Z"),
                       back(8, "2026-12-03T00:00:00Z"), {"body": "Came back, said by hand"},
                       back(9, "2026-12-09T00:00:00Z", how="NONE")]  # fmt: skip
    gh = FakeGh([one, two])
    found = P.items(repo=REPO, run_gh=gh)
    assert [(i.number, i.returns, i.last_returned) for i in found] == [
        (1, 0, None), (2, 2, "2026-12-03T00:00:00Z")
    ]  # fmt: skip
    assert all(i.comments == () for i in found)  # listed as before, without them
    monkeypatch.setattr(P, "items", lambda **kw: found)
    monkeypatch.setattr(P, "pile_repo", lambda repo=None, **kw: REPO)
    assert [i["number"] for i in tools.pile(sort="returns")["items"]] == [2, 1]
    with pytest.raises(ValueError):
        tools.pile(sort="newest")


def test_a_loop_counts_each_capture_that_came_back_once():
    store = {}
    a = new_loop("Call the bank", now=NOW, id="loop-a")
    b = new_loop("Renew the card", now=NOW, id="loop-b")
    store.update({a.id: a, b.id: b})
    first = R.returned("loop-b", source="u/1", store=store, now=NOW)
    again = R.returned("loop-b", source="u/1", store=store, now=NOW)
    R.returned("loop-b", source="u/2", store=store, now=NOW)
    assert first["recorded"] and not again["recorded"]
    assert store["loop-b"].state == b.state and store["loop-b"].list == b.list
    rows = R.list_loops(state="all", sort="returns", store=store)
    assert [(r["id"], r["returns"]) for r in rows] == [("loop-b", 2), ("loop-a", 0)]
    assert rows[0]["last_returned"] == "2026-12-10T08:00:00Z"
    with pytest.raises(ValueError):
        R.returned("loop-a", source=" ", store=store)
    with pytest.raises(ValueError):
        R.list_loops(sort="newest", store=store)


def test_a_closed_original_is_refused_and_says_where_it_went():
    done = _issue(1, "call the bank", state="CLOSED")
    done["comments"] = [{"body": "read it\n\n→ loop loop-20261201-abc123\nAgent: x",
                         "author": {"login": "owner"}}]  # fmt: skip
    gh = FakeGh([done, _issue(5, "call the bank again")])
    with pytest.raises(ValueError, match="closed .*loop-20261201-abc123"):
        P.plan(5, "repeat", reading="r", of="1", repo=REPO, run_gh=gh, **ME)


def test_a_repeat_already_planned_or_routed_is_not_planned_again():
    half = _issue(5, "again")
    half["comments"] = [{"body": "r\n\n→ repeat of https://x/1\nAgent: tester@mac",
                         "author": {"login": "owner"}}]  # fmt: skip
    gh = FakeGh([_issue(1, "first"), half])
    with pytest.raises(ValueError, match="already records a destination"):
        P.plan(5, "repeat", reading="r", of="1", repo=REPO, run_gh=gh, **ME)


def test_a_finished_loop_takes_no_return():
    store = {}
    loop = new_loop("Call the bank", now=NOW, id="loop-a")
    store[loop.id] = R._loops.complete(loop, NOW, by="owner")
    with pytest.raises(ValueError, match="new loop"):
        R.returned("loop-a", source="u/1", store=store, now=NOW)
    assert R.returned  # the step's signer is kept in the log
    store["loop-b"] = new_loop("Renew", now=NOW, id="loop-b")
    R.returned("loop-b", source="u/1", by="agent@box", store=store, now=NOW)
    assert store["loop-b"].log[-1]["by"] == "agent@box"


def test_a_member_of_an_org_owned_pile_counts_and_show_agrees_with_the_listing():
    item = _issue(2, "second")
    item["comments"] = [
        {"body": P.returned_comment("u/7", "x"), "createdAt": "2026-12-01T00:00:00Z",
         "authorAssociation": "MEMBER", "author": {"login": "someone"}},
        {"body": P.returned_comment("u/8", "x"), "createdAt": "2026-12-02T00:00:00Z",
         "authorAssociation": "CONTRIBUTOR", "author": {"login": "bot"}},
    ]  # fmt: skip
    gh = FakeGh([item])
    (listed,) = P.items(repo=REPO, run_gh=gh)
    shown = P.show(2, repo=REPO, run_gh=gh)
    assert listed.returns == shown.returns == 1
