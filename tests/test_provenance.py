"""The reverse index behind ``ol who-made``: which session made a PR or a branch."""

import json

from openloops._sync import sync
from openloops.base import Session
from openloops.provenance import Ref, extract_refs, record_refs, who_made
from openloops.transcripts import parse_session


def _use(uid, command, at="T1"):
    return {
        "type": "assistant",
        "timestamp": at,
        "cwd": "/w/r",
        "message": {
            "content": [
                {
                    "type": "tool_use",
                    "id": uid,
                    "name": "Bash",
                    "input": {"command": command},
                }
            ]
        },
    }


def _result(uid, text, at="T2"):
    return {
        "type": "user",
        "timestamp": at,
        "message": {
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": uid,
                    "content": [{"type": "text", "text": text}],
                }
            ]
        },
    }


URL = "https://github.com/O/R/pull/7"


def test_a_pr_printed_by_gh_pr_create_is_created():
    refs = extract_refs([_use("u", "gh pr create --head b -t x"), _result("u", URL)])
    assert ("pr", "o/r#7", "created") in [(r.kind, r.ref, r.role) for r in refs]


def test_quoted_or_heredoc_mentions_do_not_make_a_pr():
    for command in (
        'rg -c "gh pr create" f',
        "python - <<'EOF'\nx = 'gh pr create'\nEOF",
    ):
        refs = extract_refs([_use("u", command), _result("u", URL)])
        assert [r.role for r in refs if r.kind == "pr"] == ["seen"]


def test_a_pr_link_record_is_linked_not_created():
    refs = extract_refs([{"type": "pr-link", "prUrl": URL, "timestamp": "T"}])
    assert [(r.ref, r.role) for r in refs] == [("o/r#7", "linked")]


def test_pushed_and_branched_names_and_a_delete_is_not_a_push():
    refs = extract_refs(
        [
            _use(
                "u",
                "git switch -q -c feat-a && git push -q -u origin feat-a 2>&1 | tail -1",
            ),
            _use("v", "git push origin --delete old-b"),
        ]
    )
    got = {(r.ref, r.role) for r in refs if r.kind == "branch"}
    assert ("feat-a", "pushed") in got
    assert not any(ref == "old-b" for ref, _ in got)


def test_a_script_made_pr_is_traced_to_the_earliest_sighting():
    store = {}
    record_refs(store, "m", "later", [Ref("pr", "o/r#7", "linked", at="2026-12-03")])
    record_refs(store, "m", "maker", [Ref("pr", "o/r#7", "seen", at="2026-11-21")])
    assert [h["session"] for h in who_made(URL, store=store)] == ["maker", "later"]


def test_created_outranks_an_earlier_mention():
    store = {}
    record_refs(store, "m", "early", [Ref("pr", "o/r#7", "seen", at="T1")])
    record_refs(store, "m", "maker", [Ref("pr", "o/r#7", "created", at="T2")])
    assert who_made("o/r#7", store=store)[0]["session"] == "maker"


def test_parse_session_carries_unbounded_refs():
    records = [_use(f"u{i}", "gh pr create") for i in range(20)]
    records += [_result(f"u{i}", f"https://github.com/o/r/pull/{i}") for i in range(20)]
    assert len(parse_session(records, key="s").refs) == 20


def test_sync_writes_provenance_only_where_told(tmp_path):
    session = Session(
        key="s1",
        turn_count=1,
        last_assistant_text="done",
        refs=(Ref("pr", "o/r#7", "created", at="T"),),
    )
    prov = {}
    sync(
        transcript_source={"s1": session},
        digests_store={},
        source="m",
        state_dir=str(tmp_path),
        force=True,
        provenance_store=prov,
    )
    assert json.loads(prov["m/s1.json"])["refs"][0]["ref"] == "o/r#7"
    # A redirected digest store with no provenance store writes no provenance at all.
    sync(
        transcript_source={"s1": session},
        digests_store={},
        source="m",
        state_dir=str(tmp_path),
        force=True,
    )


def test_gh_with_a_repo_flag_still_creates_and_a_colon_push_is_a_delete():
    refs = extract_refs(
        [
            _use("u", "gh -R o/r pr create --fill"),
            _result("u", URL),
            _use("v", "git push origin :gone; x=$(git push origin keep)"),
        ]
    )
    got = {(r.ref, r.role) for r in refs}
    assert ("o/r#7", "created") in got and ("keep", "pushed") in got
    assert not any(ref in ("gone", "keep)") for ref, _ in got)


def test_an_empty_session_does_not_erase_its_provenance(tmp_path):
    prov = {}
    record_refs(prov, "m", "s1", [Ref("pr", "o/r#7", "created", at="T")])
    empty = Session(key="s1", refs=())
    sync(
        transcript_source={"s1": empty},
        digests_store={"m/open/s1.md": "x"},
        source="m",
        state_dir=str(tmp_path),
        force=True,
        provenance_store=prov,
    )
    assert json.loads(prov["m/s1.json"])["refs"][0]["ref"] == "o/r#7"


def test_who_made_passes_an_origin_through():
    store = {}
    record_refs(
        store, "m", "s", [Ref("pr", "o/r#7", "created", "T", origin="hook:iq@mac")]
    )
    assert who_made("o/r#7", store=store)[0]["origin"] == "hook:iq@mac"


def test_session_as_dict_leaves_refs_out():
    assert "refs" not in Session(key="s", refs=(Ref("pr", "o/r#1", "seen"),)).as_dict()
