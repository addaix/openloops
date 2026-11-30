"""session_page / ol page (ADR-016): anchored, script-free, credentials withheld.

Synthetic transcripts only. A rendered real session is never a fixture or an example.
"""

from __future__ import annotations

import re

import pytest

from fixtures import (
    assistant,
    compact_summary,
    stamp,
    tool_result,
    tool_use,
    user,
    write_transcripts,
)
from openloops import tools
from openloops.__main__ import main
from openloops.dashboard import Sanitizer
from openloops.session_page import session_page, turn_anchor

# Built from pieces so this file is not itself credential-shaped (see test_egress_repo).
SECRET_PROMPT = "ghp_" + "A" * 36
SECRET_REPLY = "AKIA" + "B" * 16
SECRET_TOOL = "sk-" + "c" * 30


def tool_call(name: str, tool_id: str, **given):
    return {"type": "tool_use", "id": tool_id, "name": name, "input": given}


def simple_session():
    return [
        user("Why is CI slow? Then fix it.", at=stamp(1, 1), uuid="u1"),
        assistant(
            "Looking.",
            at=stamp(1, 2),
            uuid="a1",
            blocks=[tool_call("Bash", "t1", command="pytest -x\nmore")],
        ),
        tool_result("t1", at=stamp(1, 3)),
        assistant("The cache was cold.", at=stamp(1, 4), uuid="a2"),
        user("Thanks.", at=stamp(2, 1), uuid="u2"),
        assistant("You are welcome.", at=stamp(2, 2), uuid="a3"),
    ]


def test_one_anchored_block_per_turn_and_the_anchor_is_documented_format():
    html = session_page(simple_session())
    assert turn_anchor("u1") == "t-u1"
    assert re.findall(r'<section class="turn[^"]*" id="(t-[^"]+)"', html) == [
        "t-u1",
        "t-u2",
    ]
    assert turn_anchor("a b/c") == "t-a_b_c"


def test_the_page_has_no_script_no_handler_and_no_external_request():
    html = session_page(simple_session(), focus="u1")
    low = html.lower()
    assert "<script" not in low
    assert not re.search(r"\son[a-z]+\s*=", low)
    assert "http://" not in low and "https://" not in low
    assert "<link" not in low and "<img" not in low and "<iframe" not in low
    assert ":target" in html


def test_hostile_text_is_escaped_not_rendered():
    recs = [
        user(
            "<script>alert(1)</script> <img src=x onerror=alert(1)>",
            at=stamp(1, 1),
            uuid="u1",
        ),
        assistant("</div><script>x</script>", at=stamp(1, 2), uuid="a1"),
    ]
    html = session_page(recs).lower()
    assert "<script" not in html and "<img" not in html


def test_the_focused_turn_is_marked_and_a_t_prefix_is_accepted():
    for focus in ("u2", "t-u2"):
        html = session_page(simple_session(), focus=focus)
        assert re.search(r'class="turn human focus" id="t-u2"', html)
        assert 'class="turn human focus" id="t-u1"' not in html


def test_tool_results_thinking_sidechains_and_injected_text_are_left_out():
    recs = [
        user("Do it.", at=stamp(1, 1), uuid="u1"),
        assistant(
            "",
            at=stamp(1, 2),
            uuid="a1",
            blocks=[
                {"type": "thinking", "thinking": "SECRET-THOUGHT"},
                tool_call("Read", "t1", file_path="/w/demo/a.py"),
            ],
        ),
        tool_result("t1", at=stamp(1, 3)),
        user("INJECTED-REMINDER", at=stamp(1, 3), isMeta=True, uuid="m1"),
        assistant("SIDECHAIN-WORDS", at=stamp(1, 3), isSidechain=True),
        assistant("Done.", at=stamp(1, 4), uuid="a2"),
    ]
    html = session_page(recs)
    for gone in ("SECRET-THOUGHT", "INJECTED-REMINDER", "SIDECHAIN-WORDS"):
        assert gone not in html
    assert '<div class="tool">Read: /w/demo/a.py</div>' in html
    assert "Done." in html


def test_a_tool_call_is_one_line():
    html = session_page(simple_session())
    assert '<div class="tool">Bash: pytest -x more</div>' in html


def test_a_message_from_another_session_names_the_sender():
    recs = [
        user(
            "Status please?",
            at=stamp(1, 1),
            uuid="u1",
            origin={"kind": "peer", "name": "qa-epic", "msg_id": "m"},
            isMeta=True,
        ),
        assistant("Fine.", at=stamp(1, 2), uuid="a1"),
    ]
    html = session_page(recs)
    assert "from session qa-epic" in html
    assert 'class="turn peer"' in html


def test_a_compaction_summary_is_labelled_not_a_turn():
    recs = [
        user("Start.", at=stamp(1, 1), uuid="u1"),
        assistant("Ok.", at=stamp(1, 2), uuid="a1"),
        compact_summary("Earlier we did X.", at=stamp(1, 3)),
    ]
    html = session_page(recs)
    assert "Compaction summary" in html and "Earlier we did X." in html
    assert html.count('<section class="turn') == 1


def test_questions_in_a_typed_prompt_are_marked():
    html = session_page(simple_session())
    assert "<mark>Why is CI slow?</mark>" in html


@pytest.mark.parametrize("where", ["prompt", "reply", "tool"])
def test_a_planted_credential_never_reaches_the_output(where):
    secret = {"prompt": SECRET_PROMPT, "reply": SECRET_REPLY, "tool": SECRET_TOOL}[
        where
    ]
    recs = [
        user(
            "Use this: " + secret if where == "prompt" else "Go.",
            at=stamp(1, 1),
            uuid="u1",
        ),
        assistant(
            "Key is " + secret if where == "reply" else "Ok.",
            at=stamp(1, 2),
            uuid="a1",
            blocks=[tool_call("Bash", "t", command="curl -H " + secret)]
            if where == "tool"
            else None,
        ),
    ]
    html = session_page(recs)
    assert secret not in html
    assert "1 passage withheld" in html


def test_every_planted_credential_is_counted_and_none_survives():
    recs = [
        user("a " + SECRET_PROMPT, at=stamp(1, 1), uuid="u1"),
        assistant(
            "b " + SECRET_REPLY,
            at=stamp(1, 2),
            uuid="a1",
            blocks=[tool_call("Bash", "t", command=SECRET_TOOL)],
        ),
    ]
    html = session_page(recs)
    for secret in (SECRET_PROMPT, SECRET_REPLY, SECRET_TOOL):
        assert secret not in html
    assert "3 passages withheld" in html


def test_a_credential_is_cleaned_before_the_cut_so_no_prefix_survives():
    long_field = "x" * 180 + " " + SECRET_PROMPT  # a cut at 200 would leave a prefix
    recs = [
        user("hi", at=stamp(1, 1), uuid="u1"),
        assistant(
            "",
            at=stamp(1, 2),
            uuid="a1",
            blocks=[tool_call("Bash", "t", command=long_field)],
        ),
    ]
    html = session_page(recs)
    assert "ghp_" not in html and "1 passage withheld" in html


def test_each_page_counts_its_own_withheld_passages():
    recs = [user("a " + SECRET_PROMPT, at=stamp(1, 1), uuid="u1")]
    assert "1 passage withheld" in session_page(recs)
    assert "1 passage withheld" in session_page(recs)  # not 2 on the second call
    assert "withheld" not in session_page(simple_session()).replace("Private", "")


def test_a_custom_sanitizer_is_used_and_keeps_the_count():
    s = Sanitizer()
    session_page([user("a " + SECRET_PROMPT, at=stamp(1, 1), uuid="u1")], sanitizer=s)
    assert s.withheld == ["github_token"]


def many_turns(n: int):
    recs = []
    for i in range(n):
        recs.append(
            user(
                f"Question {i}? " + "pad " * 50,
                at=stamp(1, 0)
                if False
                else f"2026-01-01T{i // 60:02d}:{i % 60:02d}:00.000Z",
                uuid=f"u{i}",
            )
        )
    return recs


def test_over_the_size_bound_the_turns_around_focus_stay_and_the_rest_are_counted():
    recs = many_turns(40)
    full = session_page(recs, max_bytes=10**9)
    per_turn = len(full) // 40
    html = session_page(recs, focus="u20", max_bytes=per_turn * 5)
    ids = re.findall(r'id="(t-u\d+)"', html)
    assert "t-u20" in ids and 3 <= len(ids) <= 6
    assert ids == sorted(ids, key=lambda x: int(x[3:]))
    assert re.search(r"\d+ earlier turns and \d+ later turns left out", html)
    assert 't-u0"' not in html


def test_without_focus_over_the_bound_the_latest_turns_are_kept():
    recs = many_turns(30)
    html = session_page(recs, max_bytes=len(session_page(recs)) // 6)
    ids = re.findall(r'id="(t-u\d+)"', html)
    assert ids[-1] == "t-u29" and "t-u0" not in ids
    assert "earlier turns" in html


def test_a_page_under_the_bound_says_nothing_was_left_out():
    assert "left out" not in session_page(simple_session())


def test_the_function_is_pure_it_touches_no_file(tmp_path, monkeypatch):
    import builtins

    def refuse(*a, **k):
        raise AssertionError("session_page opened a file")

    monkeypatch.setattr(builtins, "open", refuse)
    assert "<html" in session_page(simple_session())


def test_the_session_title_cannot_inject_markup():
    assert "<b>" not in session_page(simple_session(), key="<b>x</b>")


def test_tools_page_writes_only_where_asked_and_reads_by_prefix(projects_dir, tmp_path):
    write_transcripts(projects_dir, {"abc123": simple_session()})
    out = tmp_path / "page.html"
    result = tools.page("abc", out=str(out), focus="u1")
    assert result["path"] == str(out) and "html" not in result
    assert 'id="t-u1"' in out.read_text()
    inline = tools.page("abc123")
    assert "html" in inline and "path" not in inline


def test_tools_page_refuses_an_unknown_or_ambiguous_session(projects_dir):
    write_transcripts(
        projects_dir, {"abc1": simple_session(), "abc2": simple_session()}
    )
    with pytest.raises(KeyError):
        tools.page("zzz")
    with pytest.raises(KeyError, match="matches 2"):
        tools.page("abc")


def test_the_cli_prints_the_page_or_writes_it(projects_dir, tmp_path, capsys):
    write_transcripts(projects_dir, {"abc123": simple_session()})
    main(["page", "abc123"])
    assert "<!doctype html>" in capsys.readouterr().out
    out = tmp_path / "p.html"
    main(["page", "abc123", "--out", str(out)])
    assert "wrote" in capsys.readouterr().out and out.exists()
