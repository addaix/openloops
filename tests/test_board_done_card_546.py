"""The card of a Done the closer refused (#546), in a real browser at phone width."""

import pytest

pytest.importorskip("playwright.sync_api")

from board_browser import FakeBoard, a_task  # noqa: E402
from test_board_done_546 import OWNER, SHARED, _refusal  # noqa: E402
from test_board_leftovers import browser, phone  # noqa: E402, F401

E1 = "20261226090000000-d-a"
CARD = "article.card"


def _board(*, reason=None, owners=None, status="recorded", action="done", read_only=()):
    task = a_task(1, manual_task=True, title="Turn it on")
    fake = FakeBoard([task, a_task(2)], read_only_orgs=read_only)
    if owners is not None:
        fake.files["board.json"]["close_owners"] = list(owners)
    if reason is not None:
        fake.docs["outbox"][E1] = {
            "id": E1,
            "schema": 3,
            "task_id": "o/r#1",
            "action": action,
            "createdAt": "2026-12-26T09:00:00.000Z",
        }
        result = {"task": "refused", "reason": reason, "closed": False}
        if status == "failed":
            result = {"error": reason}
        fake.docs["receipts"][E1] = {"status": status, "at": "2026-12-26T09:05:00Z", "result": result}  # fmt: skip
    return fake


@pytest.mark.parametrize(
    "reason, ask",
    [
        (OWNER, "Others may see this repository. Close the issue?"),
        (SHARED, "Others can see this repository. Close the issue?"),
    ],
)
def test_a_refused_done_asks_once_and_the_second_tap_closes(phone, reason, ask):  # noqa: F811
    fake = _board(reason=reason)
    page = phone("#tasks", board=fake)
    card = page.locator(CARD, has_text="Turn it on")
    assert "closer.owners" not in card.inner_text()
    assert card.locator(".asked").inner_text().startswith(ask)
    assert card.get_by_role("button", name="Done", exact=True).count() == 0
    assert card.locator(".btn.primary").all_inner_texts() == ["Close the issue"]
    card.get_by_role("button", name="Close the issue").tap()
    page.wait_for_timeout(500)
    assert [e["action"] for e in fake.events] == ["done", "done_close"]
    assert page.locator(".asked").count() == 0
    assert page.evaluate("stOf(TASKS[0])") == "done"


def test_an_owner_the_board_knows_it_may_not_close_is_asked_before_anything_is_sent(
    phone,  # noqa: F811
):
    fake = _board(owners=["me"])
    page = phone("#tasks", board=fake)
    card = page.locator(CARD, has_text="Turn it on")
    done = card.get_by_role("button", name="Done", exact=True)
    done.tap()
    card.locator(".asked").wait_for()
    assert fake.events == []
    page.wait_for_timeout(500)
    card.get_by_role("button", name="Not now").tap()
    page.wait_for_timeout(500)
    assert page.locator(".asked").count() == 0 and fake.events == []
    done.tap()
    page.wait_for_timeout(500)
    card.get_by_role("button", name="Close the issue").tap()
    page.wait_for_timeout(500)
    assert [e["action"] for e in fake.events] == ["done_close"]


@pytest.mark.parametrize(
    "more", [{"owners": ["O"]}, {}, {"owners": ["me"], "read_only": ["o"]}]
)
def test_done_is_one_tap_where_the_check_may_close_or_nothing_is_written(phone, more):  # noqa: F811
    fake = _board(**more)
    page = phone("#tasks", board=fake)
    page.locator(CARD, has_text="Turn it on").get_by_role("button", name="Done", exact=True).tap()  # fmt: skip
    page.wait_for_timeout(500)
    assert [e["action"] for e in fake.events] == ["done"]
    assert page.locator(".asked").count() == 0


def test_another_refusal_is_said_in_plain_words_and_offers_no_close(phone):  # noqa: F811
    page = phone("#tasks", board=_board(reason=_refusal(author={"login": "someone"})))
    card = page.locator(CARD, has_text="Turn it on")
    said = "Not closed: somebody else opened this issue"
    assert said in card.locator(".receipt").inner_text()
    assert page.locator(".asked").count() == 0


def test_a_close_that_failed_leaves_the_task_to_do_with_its_reason(phone):  # noqa: F811
    fake = _board(reason="no permission", status="failed", action="done_close")
    page = phone("#tasks", board=fake)
    assert page.evaluate("stOf(TASKS[0])") == "todo"
    card = page.locator(CARD, has_text="Turn it on")
    assert "Failed: no permission" in card.locator(".receipt").inner_text()


def test_not_now_after_a_refusal_gives_done_back_and_done_asks_again(phone):  # noqa: F811
    fake = _board(reason=SHARED)
    page = phone("#tasks", board=fake)
    card = page.locator(CARD, has_text="Turn it on")
    page.wait_for_timeout(500)
    card.get_by_role("button", name="Not now").tap()
    page.wait_for_timeout(500)
    assert page.locator(".asked").count() == 0
    assert "it needs your word" in card.locator(".receipt").inner_text()
    card.get_by_role("button", name="Done", exact=True).tap()
    card.locator(".asked").wait_for()
    assert [e["action"] for e in fake.events] == ["done"]  # the one it began with


def test_a_tap_too_soon_keeps_the_question(phone):  # noqa: F811
    fake = _board(owners=["me"])
    page = phone("#tasks", board=fake)
    said = page.evaluate(
        """() => { askClose.add(TASKS[0].id); render();
        document.querySelector('.asked .btn.primary').click();
        render(); return document.querySelectorAll('.asked').length; }"""
    )
    assert said == 1 and fake.events == []


def test_an_owner_allowed_since_the_refusal_gets_done_and_its_check(phone):  # noqa: F811
    fake = _board(reason=OWNER, owners=["me", "o"])
    page = phone("#tasks", board=fake)
    card = page.locator(CARD, has_text="Turn it on")
    page.wait_for_timeout(500)
    assert page.locator(".asked").count() == 0
    card.get_by_role("button", name="Done", exact=True).tap()
    page.wait_for_timeout(500)
    assert [e["action"] for e in fake.events] == ["done", "done"]


def test_the_runs_view_asks_too(phone):  # noqa: F811
    fake = _board(owners=["me"])
    run = {"key": "one", "title": "One run", "tier": "tap", "minutes_each": 2}
    fake.files["runs.json"] = [{**run, "ids": ["o/r#1"], "items": 1}]
    page = phone("#runs", board=fake)
    page.wait_for_timeout(500)
    page.locator(".item").get_by_role("button", name="Done", exact=True).tap()
    page.locator(".item .asked").wait_for()
    assert fake.events == []


def test_the_question_before_a_done_of_many_says_which_will_ask(phone):  # noqa: F811
    page = phone("#tasks", board=_board(owners=["me"]))
    lines = page.evaluate(
        "selAskText(selPlan('done', [TASKS[0]], new Set()), {}).lines"
    )
    assert any("others may see: its card asks before" in line for line in lines)
    assert not any("when the check passes" in line for line in lines)
    # a read-only task is never closed, so it is not among those that ask; the others are named
    lines = page.evaluate(
        """() => { READ_ONLY_ORGS = ["ro"]; CLOSE_OWNERS = ["me", "o"];
        const ro = n => ({...TASKS[0], id: "ro/r#" + n, org: "ro"});
        return selAskText(selPlan("done", [TASKS[0], ro(1), ro(2)], new Set()), {}).lines; }"""
    )
    assert any(line.startswith("1 is a manual task: Claude checks") for line in lines)
    assert not any("others may see" in line or "-" in line[:2] for line in lines)


@pytest.mark.parametrize("action", ["answer", "run", "done_close"])
def test_a_tap_that_failed_for_good_leaves_what_stood_before(phone, action):  # noqa: F811
    fake = _board(reason="gone", status="failed", action=action)
    fake.docs["outbox"][E1].update(answer="Ship it", note="on Monday")
    page = phone("#tasks", board=fake)
    assert page.evaluate("stOf(TASKS[0])") == "todo"
    assert "on Monday" in page.locator(".failedtap").inner_text()
    # one that may still work is not given up
    page.evaluate(f"server.receipts['{E1}'].result.transient = true; evCache = null")
    assert page.evaluate("stOf(TASKS[0])") == "done"
    # a Done that stood before it still stands
    page.evaluate(
        f"""() => {{ delete server.receipts['{E1}'].result.transient;
        const id = '20260101000000000-d-a';
        server.outbox[id] = {{...server.outbox['{E1}'], id, action: 'done'}};
        evCache = null; }}"""
    )
    assert page.evaluate("stOf(TASKS[0])") == "done"


def test_a_close_that_failed_after_its_comment_says_so_on_both_views(phone):  # noqa: F811
    fake = _board(reason=OWNER)
    e2 = "20261226091000000-d-b"
    fake.docs["outbox"][e2] = {**fake.docs["outbox"][E1], "id": e2, "action": "done_close", "note": "all set"}  # fmt: skip
    result = {"error": "403", "comment_url": "https://github.com/o/r/issues/1#c"}
    fake.docs["receipts"][e2] = {"status": "failed", "at": "2026-12-26T09:15:00Z", "result": result}  # fmt: skip
    run = {"key": "one", "title": "One run", "tier": "tap", "minutes_each": 2}
    fake.files["runs.json"] = [{**run, "ids": ["o/r#1"], "items": 1}]
    page = phone("#tasks", board=fake)
    card = page.locator(CARD, has_text="Turn it on")
    assert "Failed: 403" in card.locator(".receipt").inner_text()
    assert "Posted on the issue" in card.locator(".failedtap").inner_text()
    assert card.locator(".asked").count() == 1
    page = phone("#runs", board=fake)
    assert "Failed: 403" in page.locator(".item .receipt").inner_text()
