"""The sweep, when nobody reported (ADR-015 §6, #82): close an unreported task only when
an agent filed it, its check failed once since filing, then passed twice some minutes
apart; otherwise "looks done"."""

import json
from datetime import datetime, timedelta, timezone

import pytest

#: The lock is POSIX `flock`; on Windows one pass at a time is the caller's (no fcntl).
needs_flock = pytest.mark.skipif(
    __import__("importlib").util.find_spec("fcntl") is None, reason="no fcntl"
)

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


def fake_owed(states, predicate="test -f x"):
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
                    "predicate": predicate,
                    "evidence": "",
                }
                for i in issues_source
            ]
        }

    return owed


class Closer:
    """A fake writer: ``calls`` are its real (not dry) calls, ``dry_runs`` all of them;
    it reports running *check*, the body's current Verify command."""

    def __init__(self, action="closed", check="test -f x"):
        self.calls, self.action, self.check, self.dry_runs = [], action, check, []

    def __call__(self, ref, **kwargs):
        assert "check" not in kwargs  # the writer runs the body's own check
        if self.action == "raise":
            raise ValueError("the config cannot be read")
        self.dry_runs.append(kwargs["dry_run"])
        if not kwargs["dry_run"]:
            self.calls.append((ref, kwargs["outcome"], kwargs["attempt"]("closed")))
        reason = "" if self.action == "closed" else "not yours"
        return {"action": self.action, "reason": reason, "check": self.check}


def run(
    states, *, store, issues=None, at=T0, close=True, closer=None, predicate="test -f x"
):
    return sw.sweep_and_close(
        close=close,
        owners=["me"],
        issues=issues or [issue()],
        store=store,
        owed=fake_owed(states, predicate),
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


def test_without_close_it_asks_the_writer_only_as_a_dry_run():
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
    assert result["closed"] == []
    assert closer.dry_runs == [True] and closer.calls == []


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


def test_an_unknown_result_breaks_the_run_of_passes():
    """It may have hidden a fail: pass, unknown, pass is one pass."""
    store, closer = {}, Closer()
    for hours, state in ((0, OPEN), (1, DISCHARGED), (2, UNKNOWN), (3, DISCHARGED)):
        result = run(
            {1: state}, store=store, at=T0 + timedelta(hours=hours), closer=closer
        )
    assert result["rows"][0]["missing"] == ["passed once so far"]
    assert closer.calls == []


def test_a_fail_before_filing_does_not_count_and_a_naive_time_reads_as_utc():
    row = {"state": DISCHARGED, "created": "2026-12-02T00:00:00"}
    late = {
        "last_failed": "2026-12-01T00:00:00Z",
        "passes": ["2026-12-03T00:00:00Z", "2026-12-03T01:00:00Z"],
    }
    _, missing = sw.decide(row, late, agent_filed=True)
    assert missing == ["never seen failing since it was filed"]


def test_a_reused_key_counts_the_latest_fail_not_the_first():
    row = {"state": DISCHARGED, "created": "2026-12-02T00:00:00Z"}
    record = {"failed": "2026-01-01T00:00:00Z", "last_failed": "2026-12-02T01:00:00Z",
              "passes": ["2026-12-03T00:00:00Z", "2026-12-03T01:00:00Z"]}  # fmt: skip
    assert sw.decide(row, record, agent_filed=True) == (sw.CLOSE, [])


def test_an_edited_verify_line_starts_the_record_again():
    """The fail and the passes must come from the same check."""
    store, closer = {}, Closer()
    run({1: OPEN}, store=store, closer=closer, predicate="test -f /nonexistent")
    for hours in (1, 2):
        result = run({1: DISCHARGED}, store=store, at=T0 + timedelta(hours=hours),
                     closer=closer, predicate="true")  # fmt: skip
    assert "never seen failing since it was filed" in result["rows"][0]["missing"]
    assert closer.calls == []


def test_frequent_passes_still_close_once_the_first_is_far_enough_back():
    """A job every five minutes: the gap is from the first pass since the fail."""
    store, closer = {}, Closer()
    run({1: OPEN}, store=store, closer=closer)
    for minutes in (5, 10, 15):
        result = run(
            {1: DISCHARGED},
            store=store,
            at=T0 + timedelta(minutes=minutes),
            closer=closer,
        )
    assert result["closed"] == ["me/r#1"]


@pytest.mark.parametrize(
    ("body", "filed"),
    [
        (MARKED, True),
        ("**Ask:** x.\n\n<!-- needs-human -->", True),
        ("Agents write `<!-- needs-human -->` at the end.", False),
        ("Example:\n```\n<!-- needs-human -->\n```", False),
        ("<!-- needs-human -->\n\nmore prose after it", False),
    ],
)
def test_the_marker_counts_only_alone_on_the_last_line_outside_code(body, filed):
    assert sw.agent_filed(body) is filed


def test_a_bad_record_is_reported_and_the_pass_goes_on():
    store = {"me/r/1.json": "[1, 2]", "me/r/2.json": '{"passes": null}'}
    result = run({1: OPEN, 2: OPEN}, store=store, issues=[issue(1), issue(2)])
    assert [r["action"] for r in result["rows"]] == ["", ""]
    assert json.loads(store["me/r/1.json"])["last_failed"]


def test_a_record_the_store_refuses_is_an_error_row(tmp_path):
    store = sw.observations_store(tmp_path / "obs")
    bad = dict(issue(1), repository={"nameWithOwner": "../../evil"})

    def owed(*, owners, issues_source):
        return {
            "rows": [
                {
                    "repo": "../../evil",
                    "number": 1,
                    "title": "t",
                    "state": OPEN,
                    "predicate": "x",
                }
            ]
        }

    result = sw.sweep_and_close(
        owners=["me"], issues=[bad], store=store, owed=owed, now=T0
    )
    assert result["rows"][0]["action"] == "error"


@needs_flock
def test_two_passes_never_interleave(tmp_path):
    store = sw.observations_store(tmp_path / "obs")
    with sw._one_pass_at_a_time(store), pytest.raises(BlockingIOError):
        run({1: OPEN}, store=store)


def test_what_it_saw_is_kept_one_record_per_task():
    store = {}
    run({1: OPEN, 2: DISCHARGED}, store=store, issues=[issue(1), issue(2)])
    assert sorted(store) == ["me/r/1.json", "me/r/2.json"]
    assert json.loads(store["me/r/2.json"])["passes"] == ["2026-12-01T09:00:00Z"]


def test_the_writer_still_decides():
    """A ``close`` decision goes through the writer, whose conditions can refuse: the
    row then looks done, with the writer's reason."""
    store, closer = {}, Closer(action="refused")
    for hours, state in ((0, OPEN), (1, DISCHARGED), (2, DISCHARGED)):
        result = run(
            {1: state}, store=store, at=T0 + timedelta(hours=hours), closer=closer
        )
    assert result["closed"] == []
    assert result["looks_done"] == ["me/r#1"]
    assert result["rows"][0]["action"] == "refused"
    assert result["rows"][0]["missing"] == ["not yours"]


def test_a_closed_task_whose_check_fails_now_comes_back_into_view():
    rows = sw.recheck_closed(
        owners=["me"],
        issues=[issue(1), issue(2)],
        owed=fake_owed({1: OPEN, 2: DISCHARGED}),
        now=T0,
    )
    assert [row["ref"] for row in rows] == ["me/r#1"]


def test_a_closed_task_whose_check_gives_no_answer_is_said_not_dropped():
    rows = sw.recheck_closed(
        owners=["me"], issues=[issue(1)], owed=fake_owed({1: UNKNOWN}), now=T0
    )
    assert [(row["ref"], row["state"]) for row in rows] == [("me/r#1", "?")]


def test_the_cli_lists_what_looks_done_and_what_would_close(monkeypatch):
    from openloops import __main__ as cli

    def fake_sweep(*, close):
        assert close is False  # the CLI's default
        return {
            "rows": [
                {"ref": "me/r#1", "title": "a", "decision": sw.CLOSE, "missing": [], "action": "closed"},
                {"ref": "me/r#2", "title": "b", "decision": sw.LOOKS_DONE, "missing": ["passed once so far"], "action": ""},
                {"ref": "me/r#3", "title": "c", "decision": "", "missing": [], "action": ""},
                {"ref": "me/r#4", "title": "d", "decision": "", "missing": [], "action": "error", "reason": "its record: bad"},
            ],
            "closed": [],
            "looks_done": ["me/r#2"],
        }  # fmt: skip

    monkeypatch.setattr(sw, "sweep_and_close", fake_sweep)
    out = cli.sweep_close()
    assert out.splitlines() == [
        "me/r#1  would close (pass --close)  a",
        "me/r#2  looks done (passed once so far)  b",
        "me/r#4  error (its record: bad)  d",
    ]


def test_an_owner_the_recheck_could_not_read_is_a_row_of_its_own(monkeypatch):
    import subprocess

    class Done:
        returncode, stdout, stderr = 1, "", "HTTP 502"

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: Done())
    rows = sw.recheck_closed(owners=["me"], owed=fake_owed({}), now=T0)
    assert [(r["ref"], r["state"]) for r in rows] == [("me", "?")]
    assert "HTTP 502" in rows[0]["evidence"]


def _to_close(store, closer, *, until=2, predicate="test -f x"):
    """Fail, then passes an hour apart: the last result."""
    for hours, state in [(0, OPEN)] + [(h, DISCHARGED) for h in range(1, until + 1)]:
        result = run({1: state}, store=store, at=T0 + timedelta(hours=hours),
                     closer=closer, predicate=predicate)  # fmt: skip
    return result


def test_the_writers_own_failing_run_counts_as_a_fail():
    store = {}
    result = _to_close(store, Closer(action="open"))
    assert result["looks_done"] == ["me/r#1"]
    assert json.loads(store["me/r/1.json"])["passes"] == []
    nxt = run({1: DISCHARGED}, store=store, at=T0 + timedelta(hours=3), closer=Closer())
    assert nxt["closed"] == []


def test_a_closer_that_raises_is_that_rows_error():
    result = _to_close({}, Closer(action="raise"))
    assert result["rows"][0]["action"] == "error"
    assert "config" in result["rows"][0]["reason"]


def test_a_listing_that_failed_or_was_cut_says_so():
    def owed(*, owners, issues_source):
        return {"listed": True, "truncated": True, "rows": []}

    result = sw.sweep_and_close(owners=["me"], issues=[], store={}, owed=owed, now=T0)
    assert "some were not seen" in result["incomplete"]


@needs_flock
def test_the_lock_is_taken_before_any_check_runs(tmp_path):
    store, ran = sw.observations_store(tmp_path / "obs"), []

    def owed(*, owners, issues_source):
        ran.append(1)
        return {"rows": []}

    with sw._one_pass_at_a_time(store), pytest.raises(BlockingIOError):
        sw.sweep_and_close(owners=["me"], issues=[], store=store, owed=owed, now=T0)
    assert ran == []


def test_a_check_not_known_to_only_read_never_closes():
    closer = Closer(check="ffmpeg -i a b.mp3")
    result = _to_close({}, closer, predicate="ffmpeg -i a b.mp3")
    assert "its check is not known to only read" in result["rows"][0]["missing"]
    assert result["closed"] == []


def test_a_refusal_is_remembered_for_a_day_then_asked_again():
    store, closer = {}, Closer(action="refused")
    _to_close(store, closer, until=4)
    assert len(closer.dry_runs) == 1
    at = T0 + timedelta(hours=5)
    result = run({1: DISCHARGED}, store=store, at=at, closer=closer)
    assert any("the writer refused it" in m for m in result["rows"][0]["missing"])
    closer.action = "closed"
    at = T0 + timedelta(days=1, hours=3)
    result = run({1: DISCHARGED}, store=store, at=at, closer=closer)
    assert result["closed"] == ["me/r#1"]


def test_a_body_whose_check_changed_since_the_passes_does_not_close():
    """The listing can lag an edit: the writer's dry run reads the body now."""
    store, closer = {}, Closer(check="gh api new")
    result = _to_close(store, closer)
    assert result["closed"] == [] and closer.calls == []
    assert "changed since its passes were counted" in result["rows"][0]["missing"][0]
    assert json.loads(store["me/r/1.json"])["check"] == sw.check_id("gh api new")


def test_a_saturated_listing_says_so():
    class Rows(list):
        saturated = ("me",)

    def owed(*, owners, issues_source):
        return {"listed": True, "rows": []}

    result = sw.sweep_and_close(
        owners=["me"], issues=Rows(), store={}, owed=owed, now=T0
    )
    assert result["incomplete"]
