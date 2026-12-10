"""The sweep, when nobody reported (ADR-015 §6, #82): close an unreported task only when
an agent filed it, its check failed once since filing, then passed twice some minutes
apart; otherwise "looks done"."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from openloops import sweep_close as sw
from openloops.obligations import DISCHARGED, OPEN, UNKNOWN

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
MARKED = "**Ask:** do it.\n**Verify:** `test -f x`\n<!-- needs-human -->\n"


def issue(n=1, *, body=MARKED, created="2026-11-30T00:00:00Z"):
    return {
        "number": n,
        "repository": {"nameWithOwner": "me/r"},
        "title": f"task {n}",
        "url": f"https://github.com/me/r/issues/{n}",
        "body": body,
        "createdAt": created,
    }


def fake_owed(states):
    """An ``owed`` that reports each issue in the given state, by number."""

    def owed(*, owners, issues_source):
        return {
            "rows": [
                {
                    "repo": "me/r",
                    "number": i["number"],
                    "title": i["title"],
                    "created": i["createdAt"],
                    "state": states[i["number"]],
                    "evidence": "",
                }
                for i in issues_source
            ]
        }

    return owed


class Closer:
    def __init__(self, action="closed"):
        self.calls, self.action = [], action

    def __call__(self, ref, **kwargs):
        self.calls.append((ref, kwargs["outcome"], kwargs["attempt"]("closed")))
        return {"action": self.action}


def run(states, *, store, issues=None, at=T0, close=True, closer=None):
    return sw.sweep(
        close=close,
        owners=["me"],
        issues=issues or [issue()],
        store=store,
        owed=fake_owed(states),
        closer=closer,
        now=at,
    )


def test_fail_then_two_passes_apart_closes_through_the_writer():
    store, closer = {}, Closer()
    run({1: OPEN}, store=store, closer=closer)
    first = run({1: DISCHARGED}, store=store, at=T0 + timedelta(hours=1), closer=closer)
    assert first["rows"][0]["missing"] == ["passed once so far"]
    assert closer.calls == []
    second = run(
        {1: DISCHARGED}, store=store, at=T0 + timedelta(hours=2), closer=closer
    )
    assert second["closed"] == ["me/r#1"]
    assert closer.calls == [("me/r#1", "check-only", "sweep-20261201-closed")]


def test_without_close_it_decides_and_writes_nothing():
    store, closer = {}, Closer()
    for hours, state in ((0, OPEN), (1, DISCHARGED), (2, DISCHARGED)):
        result = run(
            {1: state},
            store=store,
            at=T0 + timedelta(hours=hours),
            close=False,
            closer=closer,
        )
    assert result["rows"][0]["decision"] == sw.CLOSE
    assert result["rows"][0]["action"] == ""
    assert closer.calls == []


@pytest.mark.parametrize(
    ("history", "body", "missing"),
    [
        ([DISCHARGED, DISCHARGED], MARKED, "never seen failing since it was filed"),
        ([OPEN, DISCHARGED, DISCHARGED], "**Verify:** `test -f x`", "not filed by an agent"),
        ([OPEN, DISCHARGED, OPEN, DISCHARGED], MARKED, "passed once so far"),
    ],
)  # fmt: skip
def test_otherwise_it_only_looks_done(history, body, missing):
    store, closer = {}, Closer()
    for hours, state in enumerate(history):
        result = run(
            {1: state},
            store=store,
            issues=[issue(body=body)],
            at=T0 + timedelta(hours=hours),
            closer=closer,
        )
    assert result["looks_done"] == ["me/r#1"]
    assert missing in result["rows"][0]["missing"]
    assert closer.calls == []


def test_two_passes_too_close_together_do_not_close():
    store, closer = {}, Closer()
    run({1: OPEN}, store=store, closer=closer)
    run({1: DISCHARGED}, store=store, at=T0 + timedelta(minutes=30), closer=closer)
    result = run(
        {1: DISCHARGED}, store=store, at=T0 + timedelta(minutes=32), closer=closer
    )
    assert result["rows"][0]["decision"] == sw.LOOKS_DONE
    assert closer.calls == []


def test_an_unknown_check_changes_nothing_and_a_fail_before_filing_does_not_count():
    record = sw.observe({}, OPEN, T0)
    assert sw.observe(record, UNKNOWN, T0 + timedelta(hours=1)) == record
    row = {"state": DISCHARGED, "created": "2026-12-02T00:00:00Z"}
    late = {"failed": "2026-12-01T00:00:00Z", "passes": ["2026-12-03T00:00:00Z"] * 2}
    _, missing = sw.decide(row, late, agent_filed=True)
    assert "never seen failing since it was filed" in missing


def test_what_it_saw_is_kept_one_record_per_task():
    store = {}
    run({1: OPEN, 2: DISCHARGED}, store=store, issues=[issue(1), issue(2)])
    assert sorted(store) == ["me/r/1.json", "me/r/2.json"]
    assert json.loads(store["me/r/2.json"])["passes"] == ["2026-12-01T09:00:00Z"]


def test_the_writer_still_decides():
    """A ``close`` decision goes through the writer, whose conditions can refuse."""
    store, closer = {}, Closer(action="refused")
    for hours, state in ((0, OPEN), (1, DISCHARGED), (2, DISCHARGED)):
        result = run(
            {1: state}, store=store, at=T0 + timedelta(hours=hours), closer=closer
        )
    assert result["closed"] == []
    assert result["rows"][0]["action"] == "refused"


def test_a_closed_task_whose_check_fails_now_comes_back_into_view():
    rows = sw.recheck_closed(
        owners=["me"],
        issues=[issue(1), issue(2)],
        owed=fake_owed({1: OPEN, 2: DISCHARGED}),
        now=T0,
    )
    assert [row["ref"] for row in rows] == ["me/r#1"]


def test_the_cli_lists_what_looks_done_and_what_would_close(monkeypatch):
    from openloops import __main__ as cli

    def fake_sweep(*, close):
        assert close is False
        return {
            "rows": [
                {"ref": "me/r#1", "title": "a", "decision": sw.CLOSE, "missing": [], "action": ""},
                {"ref": "me/r#2", "title": "b", "decision": sw.LOOKS_DONE, "missing": ["passed once so far"], "action": ""},
                {"ref": "me/r#3", "title": "c", "decision": "", "missing": [], "action": ""},
            ],
            "closed": [],
            "looks_done": ["me/r#2"],
        }  # fmt: skip

    monkeypatch.setattr(sw, "sweep", fake_sweep)
    out = cli.sweep_close()
    assert out.splitlines() == [
        "me/r#1  would close (pass --close)  a",
        "me/r#2  looks done (passed once so far)  b",
    ]
