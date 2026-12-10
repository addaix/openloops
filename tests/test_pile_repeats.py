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
    plan = P.plan(5, "repeat", reading="r", of="loop-abc", repo=REPO, run_gh=gh, **ME)
    assert plan["steps"][0] == {
        "op": "loop_returned", "loop": "loop-abc",
        "source": f"https://github.com/{REPO}/issues/5",
    }  # fmt: skip


@pytest.mark.parametrize("of", [None, "", "5", "#5"])
def test_a_repeat_needs_another_original(of):
    gh = FakeGh([_issue(5, "x")])
    with pytest.raises(ValueError):
        P.plan(5, "repeat", reading="r", of=of, repo=REPO, run_gh=gh, **ME)


def test_the_listing_counts_returns_once_per_capture_and_sorts_by_them(monkeypatch):
    def back(n, at):
        return {"body": P.returned_comment(f"https://github.com/{REPO}/issues/{n}", at)}

    one = _issue(1, "first")
    two = _issue(2, "second", created="2026-11-22T00:00:00Z")
    two["comments"] = [back(7, "2026-12-01T00:00:00Z"), back(7, "2026-12-01T00:00:00Z"),
                       back(8, "2026-12-03T00:00:00Z"), {"body": "Came back, said by hand"}]  # fmt: skip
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
