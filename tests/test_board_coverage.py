"""Coverage of the phone board: one owner list, asks gathered, derived fields refreshed."""

import json

import pytest

from openloops import board_refresh, obligations, tasks


def _row(number, labels=(), body="", repo="acme/w"):
    return {
        "number": number,
        "title": f"T{number}",
        "url": f"https://github.com/{repo}/issues/{number}",
        "repository": {"nameWithOwner": repo},
        "labels": [{"name": n} for n in labels],
        "body": body,
    }


def test_owners_default_is_one_list_and_the_settings_file_replaces_it(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("OPENLOOPS_OWNERS", raising=False)
    monkeypatch.setenv("OPENLOOPS_CONFIG", str(tmp_path / "c.json"))
    monkeypatch.setattr(obligations, "owners_in_gh_alias", lambda **kw: ("extra",))
    got = obligations.configured_owners()
    assert got[: len(obligations.DFLT_OWNERS)] == obligations.DFLT_OWNERS
    assert "inoocq" in got and "cosmograph-org" in got and got[-1] == "extra"
    (tmp_path / "c.json").write_text(json.dumps({"owners": ["mine", "yours"]}))
    assert obligations.configured_owners() == ("mine", "yours")
    monkeypatch.setenv("OPENLOOPS_OWNERS", "env-owner")
    assert obligations.configured_owners() == ("env-owner",)


def test_gather_reads_asks_in_one_or_query_and_checks_the_marker():
    seen = []

    def gh(args, *, timeout):
        seen.append(args)
        if "label:question,decision,needs-decision,do/decide" in args:
            return json.dumps([_row(1, ["question"]), _row(2, ["needs-decision"])])
        if '"needs-human"' in args:
            return json.dumps(
                [_row(3, body="x <!-- needs-human -->"), _row(4, body="needs-human")]
            )
        return "[]"

    out = tasks.gather(
        owners=["acme"],
        searches=["asks", "needs-human-marker"],
        run_gh=gh,
        limit=50,
    )
    assert out["listed"]
    ids = {c["id"]: tasks.heuristic_classify(c) for c in out["candidates"]}
    assert sorted(ids) == ["acme/w#1", "acme/w#2", "acme/w#3"]
    assert [ids[i]["need"] for i in sorted(ids)] == ["question", "decision", "question"]
    # one query for all the labels, not one per label
    assert (
        sum("label:question,decision,needs-decision,do/decide" in a for a in seen) == 1
    )


def test_old_task_json_without_need_loads():
    t = tasks.Task.from_mapping({"id": "a/b#1"})
    assert (
        t.need == ""
        and tasks.Task.from_mapping({"id": "a/b#1", "need": "x"}).need == ""
    )


def test_merge_refresh_corrects_derived_fields_and_keeps_classifier_ones():
    live = [
        {
            "id": "acme/w#1",
            "manual_task": False,
            "confidence": "high",
            "ask": "KEPT",
            "need": "",
        }
    ]
    cand = [
        {
            "id": "acme/w#1",
            "url": "https://github.com/acme/w/issues/1",
            "repo": "acme/w",
            "title": "T",
            "body": "plain",
            "labels": ["manual-task", "decision"],
        }
    ]
    (record,), _, plan = board_refresh.merge_refresh(live, cand)
    assert record["manual_task"] is True and record["need"] == "decision"
    assert record["confidence"] == "high" and record["ask"] == "KEPT"
    assert plan.updated == ("acme/w#1",)


def test_a_question_at_the_end_of_a_long_issue_reaches_the_board():
    """The marker is the last line by convention: past the part of the body kept."""
    long = "What we found, line by line.\n" * 400
    assert len(long) > tasks.DFLT_BODY_CHARS
    rows = [
        _row(1, body=f"{long}\n<!-- needs-human -->"),
        _row(2, body=f"{long}\nneeds-human, but no marker"),
        _row(3, ["manual-task"], body=f"{long}\n<!-- needs-human -->"),
    ]

    def gh(args, *, timeout):
        return json.dumps(rows) if '"needs-human"' in args else "[]"

    out = tasks.gather(
        owners=["acme"], searches=["needs-human-marker"], run_gh=gh, limit=50
    )
    need = {c["id"]: tasks.heuristic_classify(c)["need"] for c in out["candidates"]}
    # on a manual task the marker names the filing skill, never a question
    assert need == {"acme/w#1": "question", "acme/w#3": ""}


def test_candidates_saved_before_the_marker_field_still_read_it_from_the_body():
    saved = {"url": "https://github.com/acme/w/issues/1", "title": "t", "labels": []}
    saved["body"] = "x <!-- needs-human -->"
    assert tasks.heuristic_classify(saved)["need"] == "question"


def _gathered(body, labels=("manual-task",)):
    rows = [_row(1, list(labels), body=body)]

    def gh(args, *, timeout):
        return json.dumps(rows)

    out = tasks.gather(owners=["acme"], searches=["asks"], run_gh=gh, limit=50)
    (candidate,) = out["candidates"]
    assert len(candidate["body"]) <= tasks.DFLT_BODY_CHARS
    return candidate


LONG = "What we found, line by line.\n" * 400


def test_a_long_tasks_card_shows_what_stands_at_its_end():
    body = (
        f"**Ask:** log in\n\n{LONG}\n\n```bash\ncd ~ && make login\n```\n\n"
        "**Verify:** `test -f /srv/done`\n**Confidence:** high\n"
        "**Recommendation:** yes\n"
    )
    card = tasks.heuristic_classify(_gathered(body))
    assert card["command"] == "cd ~ && make login"
    assert card["confidence"] == "high" and card["run_line_missing"] is True
    short = tasks.heuristic_classify(_gathered(body.replace(LONG, "")))
    same = ("command", "confidence", "impact", "task_labels", "run_line_missing",
            "not_runnable", "run_refused")  # fmt: skip
    assert {k: card[k] for k in same} == {k: short[k] for k in same}


def test_a_kept_card_takes_them_too():
    live = [{"id": "acme/w#1", "ask": "KEPT"}]
    cand = [_gathered(f"{LONG}\n\n```bash\nmake\n```\n**Verify:** `test -f x`\n**Confidence:** high\n")]
    (record,), _, _ = board_refresh.merge_refresh(live, cand)
    assert record["ask"] == "KEPT" and record["confidence"] == "high"
    assert record["run_line_missing"] is True


def test_what_a_veto_undoes_is_read_at_the_end_of_a_long_issue():
    undo = "**Reverse:** `git revert abc1234`\n"
    seen = tasks.heuristic_classify(_gathered(LONG + undo, ["agent-decided"]))
    assert "git revert abc1234" in seen["note"]
    none = tasks.heuristic_classify(_gathered(LONG, ["agent-decided"]))
    assert none["note"] == "No Reverse line in the issue: a Veto reverts nothing"


def test_a_classifiers_record_does_not_wipe_what_an_issue_needs():
    sweep = [{"id": "acme/w#1", "title": "T", "need": "decision"}]
    brief = [{"id": "acme/w#1", "title": "T", "ask": "Pick one"}]
    (merged,) = tasks.merge_records(sweep, brief)
    assert merged["ask"] == "Pick one" and merged["need"] == "decision"


@pytest.mark.parametrize("what", ["(" * 60000, "`" * 60000], ids=["parens", "ticks"])
def test_a_body_made_to_be_slow_to_judge_does_not_hold_the_sweep(what):
    """The checks are quadratic on unclosed parentheses, and anyone can file an issue."""
    import time

    run_line = "**Run it:** `cd ~ && ol runbook-issue acme/w#1`"
    body = f"```bash\n{what}\n```\n**Verify:** `test -f x`\n{run_line}\n"
    start = time.monotonic()
    card = tasks.heuristic_classify(_gathered(body))
    assert time.monotonic() - start < 10  # minutes when all of it was judged
    if "(" in what:
        assert "too long to check" in card["not_runnable"]
        assert card["run_refused"] is True and card["run_line_missing"] is False


def test_facts_are_read_only_for_what_is_kept(monkeypatch):
    read = []
    monkeypatch.setattr(tasks, "body_facts", lambda body, ref: read.append(ref) or {})
    rows = [_row(1, ["manual-task"]), _row(2, ["manual-task"], repo="other/x")]
    tasks.gather(
        owners=["acme"],
        searches=["asks", "decide"],
        exclude_repos=["other/*"],
        run_gh=lambda args, *, timeout: json.dumps(rows),
        limit=50,
    )
    assert read == ["acme/w#1"]
