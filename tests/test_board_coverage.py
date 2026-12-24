"""Coverage of the phone board: one owner list, asks gathered, derived fields refreshed."""

import json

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
