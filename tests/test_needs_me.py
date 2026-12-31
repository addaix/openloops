"""What needs me (#387): one ranked list over every source, the board's Needs me view
over the same rows, and the weekly review packet built, kept, published and announced.

What it pins: the tiers rank before severity and age, and an ask never outranks an
escalation; an issue named by two sources is listed once; each source turns its records
into rows and leaves out what does not need you; a failed source is reported and makes
the list "not listed" (a short list is not "nothing needs you"); the board file is
scrubbed row by row; the packet's page loads nothing; delivery keeps the page, writes the
board file, publishes through the seam and sends one notice a week; the board publishes
and serves ``needs-me.json``; the page shows the view first when the file is there.
"""

from __future__ import annotations

import json
import os
import random
import shutil
import stat
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from openloops import board, board_refresh, needs_me as N, weekly_review as W
from openloops import loops as L
from openloops.triage_places import print_of

UTC = timezone.utc
POSIX = os.name == "posix"
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _r(id, tier, severity="medium", at="2026-12-01T00:00:00Z", ref=None, source="s"):
    return N._row(source, ref or id, tier=tier, severity=severity, at=at, title=id) | {
        "id": id
    }


# -- ranking -----------------------------------------------------------------------


def test_tiers_rank_before_severity_and_age_and_asks_stay_below_escalations():
    rows = [
        _r("ask-high", "asks", "high", "2026-11-01T00:00:00Z"),
        _r("esc-low", "escalated", "low", "2026-12-09T00:00:00Z"),
        _r("decide-old", "decide", "medium", "2026-11-01T00:00:00Z"),
        _r("decide-new", "decide", "medium", "2026-12-01T00:00:00Z"),
        _r("decide-high", "decide", "high", "2026-12-05T00:00:00Z"),
        _r("odd", "nowhere"),
    ]
    ranked = N.rank(rows)
    assert [r["id"] for r in ranked] == [
        "esc-low", "decide-high", "decide-old", "decide-new", "ask-high", "odd",
    ]  # fmt: skip
    assert [r["rank"] for r in ranked] == [1, 2, 3, 4, 5, 6]


def test_an_issue_named_by_two_sources_is_listed_once_in_its_higher_tier():
    rows = [
        _r("asks:x", "asks", ref="Me/Repo#3", source="asks"),
        _r("tasks:x", "decide", ref="me/repo#3", source="tasks"),
    ]
    (only,) = N.rank(rows)
    assert only["source"] == "tasks" and only["also"] == ["asks"]


# -- sources -----------------------------------------------------------------------


def _fired(id, at, **kw):
    loop = L.new_loop(id, remind_at=at, now=at - timedelta(hours=1), id=id, **kw)
    return L.mark(loop, at, "woke", state="input-required")


def test_loop_rows_overdue_stopped_coming_back_and_in():
    policy = L.Rearm(zone=UTC)
    overdue = L.new_loop(
        "pay", now=NOW - timedelta(days=5), id="due", due=NOW - timedelta(days=1)
    )
    stopped = _fired("old", NOW - timedelta(days=5))
    fresh = _fired("new", NOW - timedelta(hours=2))
    captured = L.new_loop("idea", now=NOW, id="cap", list="in")
    done = L.complete(L.new_loop("x", now=NOW, id="gone"), NOW)
    rows = {
        r["ref"]: r
        for r in N.loop_rows(
            [overdue, stopped, fresh, captured, done], NOW, rearm=policy
        )
    }
    assert set(rows) == {"due", "old", "new", "cap"}
    assert (rows["due"]["tier"], rows["due"]["severity"]) == ("escalated", "high")
    assert (
        rows["old"]["tier"] == "escalated" and "stopped reminding" in rows["old"]["why"]
    )
    assert rows["new"]["tier"] == "fired" and "comes back again" in rows["new"]["why"]
    assert (
        rows["cap"]["tier"] == "capture"
        and rows["cap"]["act"] == "ol organise cap next"
    )
    assert rows["new"]["act"] == "ol done new"


TASKS = [
    {"id": "a/b#1", "title": "Pick A or B", "need": "decision", "url": "https://github.com/a/b/issues/1",
     "decision": {"recommendation": "A"}, "created": "2026-11-01", "impact": "costly"},
    {"id": "a/b#2", "title": "Set the key", "manual_task": True, "unblocks": ["a/c#4", "a/c#5"],
     "created": "2026-11-20", "command": "echo hi"},
    {"id": "a/b#3", "title": "Plug the cable", "manual_task": True, "created": "2026-11-25",
     "checked_at": "2026-12-09T00:00:00Z"},
    {"id": "a/b#4", "title": "Old", "manual_task": True, "status": "likely-done"},
    {"id": "a/b#5", "title": "Blocked", "manual_task": True, "blocked_by": ["a/b#2"]},
    {"id": "a/b#6", "title": "Not a manual task", "manual_task": False},
    {"id": "a/b#7", "title": "Pay", "manual_task": True, "task_labels": ["needs/money"], "created": "2026-12-01"},
]  # fmt: skip


def test_task_rows_decide_unblock_task_and_what_is_left_out():
    rows = {r["ref"]: r for r in N.task_rows(TASKS, NOW)}
    assert set(rows) == {"a/b#1", "a/b#2", "a/b#3", "a/b#7"}
    assert (rows["a/b#1"]["tier"], rows["a/b#1"]["severity"], rows["a/b#1"]["why"]) == (
        "decide", "high", "recommended: A; costly to leave",
    )  # fmt: skip
    assert rows["a/b#2"]["tier"] == "unblock" and rows["a/b#2"]["why"].startswith(
        "frees 2: a/c#4, a/c#5"
    )
    assert (
        "never checked" in rows["a/b#2"]["why"]
        and rows["a/b#2"]["act"] == "ol done a/b#2"
    )
    assert rows["a/b#3"]["tier"] == "task" and "checked" not in rows["a/b#3"]["why"]
    assert rows["a/b#7"]["severity"] == "high"


def test_task_rows_say_when_a_check_is_stale():
    t = {
        "id": "a/b#9",
        "title": "x",
        "manual_task": True,
        "checked_at": "2026-11-01T00:00:00Z",
    }
    (row,) = N.task_rows([t], NOW)
    assert "last checked 5 weeks ago" in row["why"]


def test_pile_rows_rise_once_stale():
    items = [{"number": 1, "title": "new", "created": "2026-12-10T08:00:00Z"},
             {"number": 2, "title": "old", "created": "2026-11-20T08:00:00Z"}]  # fmt: skip
    rows = {r["ref"]: r for r in N.pile_rows(items, NOW, repo="me/_pile")}
    assert (
        rows["pile#1"]["severity"] == "low" and rows["pile#2"]["severity"] == "medium"
    )
    assert rows["pile#2"]["url"] is None  # pile.json carries no link; none is made up


def test_ask_rows_both_directions_and_answered_ones_drop():
    asks = [
        {"id": "q1", "asked_by": "person", "state": "open", "text": "Is it deployed?",
         "session_name": "ol-x", "links": {"turn": "https://example.org/t"}, "said_at": "2026-12-09"},
        {"id": "q2", "asked_by": "person", "state": "unread", "text": "Why?", "session_name": "ol-y"},
        {"id": "a1", "asked_by": "session", "state": "open", "kind": "decision", "text": "A or B?",
         "session_name": "ol-z", "refs": ["a/b#1"], "severity": "review"},
        {"id": "a2", "asked_by": "session", "state": "answered", "text": "done"},
    ]  # fmt: skip
    rows = {r["issue"] or r["ref"]: r for r in N.ask_rows(asks)}
    assert set(rows) == {"q1", "q2", "a/b#1"} and rows["a/b#1"]["ref"] == "a1"
    assert rows["q1"]["kind"] == "question" and "no answer yet" in rows["q1"]["why"]
    assert rows["q1"]["at"] == "2026-12-09T00:00:00Z"  # a bare date is read
    assert "not read" in rows["q2"]["why"]
    assert rows["a/b#1"]["tier"] == "asks" and rows["a/b#1"]["severity"] == "medium"
    # with the task source, the decision shows once, as the filed task
    ranked = N.rank(N.task_rows(TASKS, NOW) + N.ask_rows(asks))
    (merged,) = [r for r in ranked if "a/b#1" in (r["ref"].lower(), r["issue"])]
    assert merged["source"] == "tasks" and merged["merged"][0]["title"] == "A or B?"


# -- the list ----------------------------------------------------------------------


def test_a_failed_source_is_reported_and_the_rest_still_show():
    def broken(now):
        raise OSError("gh is down")

    def missing(now):
        raise N.SourceMissing("not installed")

    out = N.needs_me(
        sources={"ok": lambda now: [_r("x", "task")], "bad": broken, "absent": missing},
        now=NOW,
    )
    assert [r["id"] for r in out["rows"]] == ["x"] and out["listed"] is False
    assert out["sources"]["bad"]["error"] == "OSError: gh is down"
    assert out["sources"]["absent"]["missing"] is True
    calm = N.needs_me(sources={"ok": lambda now: [], "absent": missing}, now=NOW)
    assert calm["listed"] is True and calm["total"] == 0


def test_limit_shows_the_first_rows_and_counts_all():
    rows = [_r(f"r{i}", "task", at=f"2026-12-0{i}T00:00:00Z") for i in range(1, 6)]
    out = N.needs_me(sources={"s": lambda now: rows}, now=NOW, limit=2)
    assert (out["total"], out["shown"], out["counts"]["task"]) == (5, 2, 5)


def test_the_default_sources_read_the_board_files(tmp_path, monkeypatch):
    (tmp_path / "board").mkdir()
    (tmp_path / "board" / "tasks.json").write_text(json.dumps(TASKS))
    (tmp_path / "board" / "pile.json").write_text(json.dumps(
        {"repo": "me/_pile", "items": [{"number": 3, "title": "x", "created": "2026-12-09T00:00:00Z"}]}))  # fmt: skip
    monkeypatch.setattr("openloops.remind.loops_store", lambda: {})
    srcs = N.default_sources(work_dir=tmp_path)
    out = N.needs_me(sources={k: srcs[k] for k in ("loops", "tasks", "pile")}, now=NOW)
    assert out["listed"] and {r["source"] for r in out["rows"]} == {"tasks", "pile"}


def test_the_asks_source_is_missing_until_tools_has_it(monkeypatch):
    from openloops import tools

    monkeypatch.delattr(tools, "asks", raising=False)
    with pytest.raises(LookupError):
        N._asks_source()(NOW)
    monkeypatch.setattr(tools, "asks", lambda: {"asks": [{"id": "q", "asked_by": "person", "state": "open", "text": "?"}]}, raising=False)  # fmt: skip
    assert [r["ref"] for r in N._asks_source()(NOW)] == ["q"]


# -- the board file ----------------------------------------------------------------


def test_the_board_file_is_private_scrubbed_and_holds_a_row_with_a_credential(tmp_path):
    home = str(Path.home())
    rows = [_r("ok", "task") | {"why": f"see {home}/notes.txt"},
            _r("leak", "task") | {"title": "token ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"}]  # fmt: skip
    path = N.write_board(tmp_path, N.needs_me(sources={"s": lambda now: rows}, now=NOW))
    data = json.loads(path.read_text())
    assert [r["id"] for r in data["rows"]] == ["ok"] and data["held"] == 1
    assert home not in path.read_text()
    if POSIX:  # Windows has no such modes
        assert (
            stat.S_IMODE(path.stat().st_mode) == 0o644
        )  # the host's web server reads it


def test_the_refresh_publishes_needs_me_and_the_server_serves_it(tmp_path):
    folder = tmp_path / "board"
    folder.mkdir()
    for name in board.BOARD_FILES:
        (folder / name).write_text("{}")
    assert "needs-me.json" not in board_refresh._published(folder)
    N.write_board(folder, {"rows": []})
    assert "needs-me.json" in board_refresh._published(folder)
    import inspect

    from openloops import board_server

    default = inspect.signature(board_server.mk_app).parameters["files"].default
    assert "needs-me.json" in default and "pile.json" in default


# -- the packet --------------------------------------------------------------------


def _packet():
    rows = [_r("<b>x</b>", "escalated", "high") | {"url": "https://example.org/1"},
            _r("y", "task") | {"url": "javascript:alert(1)"}]  # fmt: skip
    needs = N.needs_me(
        sources={"s": lambda now: rows, "bad": lambda now: 1 / 0}, now=NOW
    )
    review = {
        "sections": [
            {
                "group": "get clear",
                "name": "in",
                "rows": [{"id": "l1", "title": "<i>t</i>", "why": "w"}],
            }
        ]
    }
    return N.review_packet(needs=needs, review=review, now=NOW)


def test_the_page_escapes_everything_loads_nothing_and_says_what_failed():
    page = W.render_html(_packet())
    assert "<script" not in page and "default-src 'none'" in page
    assert "&lt;b&gt;x&lt;/b&gt;" in page and "&lt;i&gt;t&lt;/i&gt;" in page
    assert 'href="https://example.org/1"' in page and "javascript:" not in page
    assert "ZeroDivisionError" in page and "Past due or stopped reminding" in page


def test_delivery_keeps_the_page_writes_the_board_publishes_and_notifies_once_a_week(
    tmp_path,
):
    sent, published = [], []

    def notify(title, **kw):
        sent.append((title, kw))
        return {"id": "loop-1", "echo": "now"}

    out = W.deliver_review(
        packet=_packet(), board_dir=tmp_path / "board", out_dir=tmp_path / "reviews",
        publish=lambda path: published.append(path) or "https://docs.example/d/1",
        notify=notify, settings={}, now=NOW,
    )  # fmt: skip
    assert (
        Path(out["page"]).name == "2026-12-10.html"
        and (tmp_path / "reviews" / "2026-12-10.json").exists()
    )
    if POSIX:
        assert stat.S_IMODE(Path(out["page"]).stat().st_mode) == 0o600
    assert (
        json.loads((tmp_path / "board" / "needs-me.json").read_text())["needs_me"][
            "total"
        ]
        == 2
    )
    assert (
        out["link"] == "https://docs.example/d/1"
        and out["published"]
        and not out["errors"]
    )
    ((title, kw),) = sent
    assert title == "Weekly review: 1 urgent, 2 need you"  # never the link in a title
    assert kw["source"]["url"] == "https://docs.example/d/1"
    assert (
        kw["idempotency_key"] == "openloops-weekly-review-2026-W50"
        and kw["reveal"] is True
    )
    assert W.last_review(out_dir=tmp_path / "reviews") == "2026-12-10"


def test_a_failed_publish_is_reported_and_the_notice_names_the_settings_link(tmp_path):
    sent = []

    def broken(path):
        raise RuntimeError("no network")

    out = W.deliver_review(packet=_packet(), board_dir=tmp_path / "b", out_dir=tmp_path,
                           publish=broken, notify=lambda t, **k: sent.append(t) or {},
                           settings={"link": "https://board.example/#needs"}, now=NOW)  # fmt: skip
    assert out["errors"] == ["publish: no network"]
    assert sent == ["Weekly review: 1 urgent, 2 need you"]


def test_a_second_run_in_the_same_week_sends_no_second_notice(tmp_path):
    from openloops import remind as R

    store = {}

    class Quiet:
        def schedule(self, *a, **k): ...
        def now(self, *a, **k): ...
        def cancel(self, *a, **k): ...

    def notify(title, **kw):
        return R.remind(
            title,
            store=store,
            deliver=Quiet(),
            settings=R.RemindSettings(tz="UTC"),
            **kw,
        )

    kw = dict(
        board_dir=tmp_path / "b",
        out_dir=tmp_path,
        publish=None,
        notify=notify,
        settings={},
    )
    first = W.deliver_review(packet=_packet(), now=NOW, **kw)
    later = _packet()
    later["needs_me"]["total"] = 7  # the count moved during the week
    second = W.deliver_review(packet=later, now=NOW + timedelta(days=1), **kw)
    assert (
        first["notice"]["id"] and second["notice"]["replayed"] and not second["errors"]
    )
    assert len(store) == 1


def test_the_command_publisher_returns_the_printed_link(tmp_path):
    page = tmp_path / "p.html"
    page.write_text("x")
    pub = W.command_publisher("echo published: https://docs.example/d/9 {path}")
    assert pub(page) == "https://docs.example/d/9"
    with pytest.raises(ValueError):
        W.command_publisher("echo no path")
    with pytest.raises(RuntimeError):
        W.command_publisher("false {path}")(page)


# -- the page ----------------------------------------------------------------------


def _page():
    return (Path(board.__file__).parent / "data" / "board" / "index.html").read_text()


def test_the_page_has_a_needs_me_view_first_and_reads_needs_me_json():
    page = _page()
    nav = page[page.index('<nav class="views">') : page.index("</nav>")]
    assert nav.index('id="v-needs"') < nav.index('id="v-tasks"')
    assert 'fetch("needs-me.json")' in page and "viewNeeds(m)" in page
    assert '(location.hash || "#" + defaultView())' in page


def test_the_page_reads_both_shapes_and_sends_each_row_to_its_place():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed: the behaviour check needs it")
    page = _page()
    block = page[
        page.index("/* ---------- Needs me (#387)") : page.index(
            "/* ---------- end needs me view"
        )
    ]
    script = (
        "const el = () => null; const copy = () => null; const ago = () => '';\n"
        "let PILE_PAGE = '../pile/';\n"
        + block
        + """
const plain = needsData({rows: [{title: "a", tier: "task"}, null, {tier: "x"}], total: 1});
const packet = needsData({at: "2026-12-10T12:00:00Z", needs_me: {rows: [{title: "b"}], total: 1}});
console.log(JSON.stringify([
  plain.rows.length, packet.rows[0].title, packet.last_review, needsData(null), needsData({rows: "x"}),
  nmTarget({source: "tasks", ref: "a/b#1"}), nmTarget({source: "pile", ref: "pile#4"}),
  nmTarget({source: "asks", url: "https://t.example/x"}), nmTarget({source: "asks", url: "javascript:x"}),
  nmTarget({source: "loops", url: null}),
  (PILE_PAGE = null, nmTarget({source: "pile", ref: "pile#4"})),
]));
"""
    )
    out = subprocess.run(
        [node, "-e", script], capture_output=True, text=True, check=True
    )
    assert json.loads(out.stdout) == [
        1, "b", "2026-12-10T12:00:00Z", None, None,
        "#tasks?q=a%2Fb%231", "#pile?q=4", "https://t.example/x", None, None,
        None,  # no Pile page beside the board: no link that leads nowhere
    ]  # fmt: skip


# -- the CLI -----------------------------------------------------------------------


def test_the_cli_lists_and_writes_the_board(tmp_path, monkeypatch, capsys):
    from openloops import __main__ as cli
    from openloops import tools

    fake = N.needs_me(sources={"s": lambda now: [_r("x", "decide")]}, now=NOW)
    monkeypatch.setattr(tools, "needs_me", lambda **kw: fake)
    cli.main(["needs-me", "--limit", "5"])
    assert "Decisions (1)" in capsys.readouterr().out
    monkeypatch.setattr(
        N, "default_sources", lambda **kw: {"s": lambda now: [_r("x", "decide")]}
    )
    cli.main(["needs-me", "--board", str(tmp_path), "--write-board"])
    assert "1 need you" in capsys.readouterr().out
    assert (tmp_path / "board" / "needs-me.json").exists()


# -- review findings ---------------------------------------------------------------


def test_two_asks_about_one_issue_stay_two_and_asks_without_an_id_stay_apart():
    asks = [{"id": "a", "asked_by": "session", "text": "first", "refs": ["o/r#5"]},
            {"id": "b", "asked_by": "session", "text": "second", "refs": ["o/r#5"]},
            {"asked_by": "session", "text": "no id one", "session_id": "s"},
            {"asked_by": "session", "text": "no id two", "session_id": "s"}]  # fmt: skip
    assert len(N.rank(N.ask_rows(asks))) == 4


def test_a_bug_in_a_source_is_a_failure_never_missing():
    def buggy(now):
        return {}["repo"]  # KeyError, a LookupError

    out = N.needs_me(sources={"tasks": buggy}, now=NOW)
    assert out["listed"] is False and "missing" not in out["sources"]["tasks"]


def test_a_partial_source_keeps_its_rows_and_says_so():
    part = {"rows": [_r("x", "task")], "partial": "2 files unread"}
    out = N.needs_me(sources={"s": lambda now: part}, now=NOW)
    assert out["total"] == 1 and out["listed"] is False
    assert out["sources"]["s"]["error"] == "2 files unread"


def test_a_row_without_a_tier_is_counted_not_raised():
    out = N.needs_me(sources={"s": lambda now: [{"id": "odd", "title": "t"}]}, now=NOW)
    assert out["total"] == 1 and out["counts"][None] == 1


def test_task_records_are_read_leniently_and_use_their_run_line():
    t = {"id": "a/b#9", "title": "x", "manual_task": True, "unblocks": "a/b#10",
         "run": "cd ~ && ol runbook-issue a/b#9 --page"}  # fmt: skip
    (row,) = N.task_rows([t], NOW)
    assert row["why"].startswith("frees 1: a/b#10") and row["act"] == t["run"]
    odd = {"id": "a/b#8", "title": "y", "decision": "pick A"}
    assert N.task_rows([odd], NOW)[0]["tier"] == "decide"


def test_for_the_board_the_pile_is_read_only_from_pile_json(tmp_path, monkeypatch):
    import openloops.pile as P

    monkeypatch.setattr(P, "items", lambda **kw: pytest.fail("the pile repo was read"))
    src = N.default_sources(work_dir=tmp_path, board_only=True)["pile"]
    out = N.needs_me(sources={"pile": src}, now=NOW)
    assert out["sources"]["pile"]["missing"] is True and out["listed"] is True
    # turned off, the file stays with nothing in it: still not on the board, not empty (#536)
    (tmp_path / "board").mkdir()
    off = {"items": [], "held": 0, "repo": None}
    (tmp_path / "board" / "pile.json").write_text(json.dumps(off), encoding="utf-8")
    out = N.needs_me(sources={"pile": src}, now=NOW)
    assert out["sources"]["pile"]["missing"] is True


def test_the_published_page_kept_packet_and_board_are_scrubbed(tmp_path):
    home = str(Path.home())
    token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    rows = [_r("ok", "task") | {"why": f"see {home}/notes.txt"},
            _r("leak", "task") | {"title": f"use {token}"}]  # fmt: skip

    def bad(now):
        raise FileNotFoundError(f"{home}/nope/x")

    needs = N.needs_me(sources={"s": lambda now: rows, "bad": bad}, now=NOW)
    out = W.deliver_review(packet=N.review_packet(needs=needs, review={"sections": []}, now=NOW),
                           board_dir=tmp_path / "b", out_dir=tmp_path / "r", publish=None,
                           notify=lambda t, **k: {}, settings={}, now=NOW)  # fmt: skip
    kept = (
        Path(out["page"]),
        tmp_path / "r" / "2026-12-10.json",
        tmp_path / "b" / "needs-me.json",
    )
    for f in kept:
        text = f.read_text()
        assert home not in text and token not in text, f.name


def test_a_bare_needs_me_result_can_be_delivered(tmp_path):
    needs = N.needs_me(sources={"s": lambda now: [_r("x", "task")]}, now=NOW)
    out = W.deliver_review(packet=needs, board_dir=tmp_path / "b", out_dir=tmp_path,
                           publish=None, notify=lambda t, **k: {}, settings={}, now=NOW)  # fmt: skip
    assert out["total"] == 1 and not out["errors"]


def test_the_board_file_carries_the_last_weekly_review(tmp_path, monkeypatch):
    from openloops import tools

    monkeypatch.setattr(N, "default_sources", lambda **kw: {"s": lambda now: []})
    monkeypatch.setattr(W, "last_review", lambda **kw: "2026-12-04")
    out = tools.needs_me_board(work_dir=str(tmp_path))
    assert json.loads(Path(out["path"]).read_text())["last_review"] == "2026-12-04"


# -- what a triage settled (ADR-033) -------------------------------------------------


def _by_impact(**impacts):
    """Decisions with these Impact words, the first the oldest."""
    tasks = [{"id": f"a/b#{i}", "title": title, "need": "decision", "impact": word,
              "created": f"2026-11-{i:02}"}
             for i, (title, word) in enumerate(impacts.items(), 1)]  # fmt: skip
    return N.task_rows(tasks, NOW)


def test_a_costly_task_stands_above_a_reversible_one_whatever_their_age():
    data = _needs(_by_impact(colour="reversible", none="", odd="cheap", backup="costly", gone="irreversible"))
    assert [r["title"] for r in data["rows"]] == ["backup", "gone", "colour", "none", "odd"]
    said = {r["title"]: (r["severity"], "costly to leave" in r["why"]) for r in data["rows"]}
    assert said["backup"] == ("high", True) and said["colour"] == said["odd"] == said["none"] == ("medium", False)
    assert "unweighed" not in data["rows"][0]


def test_a_judged_importance_raises_a_task_within_its_tier():
    rows = _tasks("colour", "backup")
    data = _needs(rows, colour={"to": "owner", "urgency": "soon", "importance": "low"},
                  backup={"to": "owner", "urgency": "soon", "importance": "high"})  # fmt: skip
    assert [(r["title"], r["tier"], r["severity"]) for r in data["rows"]] == [
        ("backup", "decide", "high"), ("colour", "decide", "medium")]  # fmt: skip
    assert data["rows"][0]["why"].endswith("judged important")


@pytest.mark.parametrize("judged, severity", [
    ({"importance": "low", "urgency": "later"}, "low"), ({"importance": "medium", "urgency": "soon"}, "medium"),
    ({"importance": "high", "urgency": "later"}, "high"), ({"importance": "unsure"}, "high"), ({}, "high")])  # fmt: skip
def test_a_judged_importance_replaces_the_word_of_the_body(judged, severity):
    [row] = _needs(_by_impact(a="costly"), a={"to": "owner", **judged})["rows"]
    assert (row["severity"], "costly to leave" in row["why"]) == (severity, severity == "high")


def test_what_cannot_be_undone_or_costs_money_stays_high_when_judged_unimportant():
    task = {"id": "a/b#1", "title": "a", "need": "decision", "impact": "costly", "task_labels": ["needs/money"]}
    [row] = _needs(N.task_rows([task], NOW), a={"to": "owner", "importance": "low", "urgency": "later"})["rows"]
    assert row["severity"] == "high"


def _tasks(*ids, tier="decide", **more):
    return [{**_r(i, tier, source="tasks"), "id": f"tasks:{i}", **more} for i in ids]


def _places(rows, **places):
    """The place of each row, by its title: ``a={"to": "agent"}``."""
    return {
        r["id"]: {"item": r["ref"], "print": print_of(r), **places[r["title"]]}
        for r in rows
        if r["title"] in places
    }


def _needs(rows, **places):
    return N.needs_me(sources={"s": lambda now: rows}, now=NOW, places=_places(rows, **places))


def test_what_a_triage_settled_is_counted_not_listed():
    rows = _tasks(*"abcdef")
    data = _needs(rows, a={"to": "agent"}, b={"to": "own-steps"}, c={"to": "close"},
                  d={"to": "owner"}, e={"to": "unsorted"})  # fmt: skip
    assert [r["title"] for r in data["rows"]] == ["d", "e", "f"]  # f: not in the triage
    assert data["settled"] == {"agent": 1, "own-steps": 1, "close": 1}
    assert data["total"] == data["counts"]["decide"] == 3
    text = N.render_text(data)
    assert "1 to close" in text and "ol needs-me --all" in text


def test_a_reminder_and_what_is_past_due_are_never_left_out():
    rows = [{**_r("x", "fired", source="loops"), "id": "loops:x"},
            *_tasks("y", tier="escalated")]  # fmt: skip
    data = _needs(rows, x={"to": "close"}, y={"to": "agent"})
    assert data["total"] == 2 and data["settled"] == {}


def test_a_task_past_its_due_day_is_past_due():
    task = {"id": "a/b#1", "title": "Pay", "manual_task": True}
    row = lambda due, **k: N.task_rows([{**task, "due": due, **k}], NOW)[0]
    today = NOW.date()
    late = row(str(today - timedelta(days=1)))
    assert (late["tier"], late["act"]) == ("escalated", "ol done a/b#1")
    assert late["why"].startswith("was due 1 day ago; open")
    for due in (str(today), "9999-12-31", "someday", 7, ["x"], {}, None):
        assert row(due)["tier"] == "task", due  # not over yet, or not a date
    choice = row("2026-12-01", manual_task=False, need="decision")
    assert (choice["tier"], choice["kind"]) == ("escalated", "decision")


def test_the_persons_own_urgent_step_is_shown():
    data = _needs(_tasks("a", "b"), a={"to": "own-steps", "urgency": "now"},
                  b={"to": "own-steps", "urgency": "later"})  # fmt: skip
    assert [(r["title"], r["tier"]) for r in data["rows"]] == [("a", "now")]


def test_the_judged_urgency_orders_what_is_left():
    rows = _tasks("later", "soon") + _tasks("now", tier="capture") + _tasks("late", tier="escalated")
    data = _needs(rows, **{u: {"to": "owner", "urgency": u} for u in ("later", "soon", "now")})
    assert [r["title"] for r in data["rows"]] == ["late", "now", "soon", "later"]
    assert set(data["labels"]) == set(N.TIERS)


def test_a_judged_urgency_never_lowers_what_is_at_stake():
    rows = _tasks("money", severity="high") + _tasks("half-judged", "font")
    data = _needs(rows, money={"to": "owner", "urgency": "later"},
                  **{"half-judged": {"to": "unsorted", "urgency": "later"}})  # fmt: skip
    assert {r["title"]: r["severity"] for r in data["rows"]} == {
        "money": "high", "half-judged": "medium", "font": "medium"}  # fmt: skip


@pytest.mark.parametrize("change", [{"title": "Call the bank"}, {"says": "2e"}, {"tier": "asks"}])
def test_a_row_that_says_something_else_now_is_listed(change):
    rows = _tasks("a")
    places = _places(rows, a={"to": "agent"})
    data = N.needs_me(sources={"s": lambda now: [{**rows[0], **change}]}, now=NOW, places=places)
    assert data["total"] == 1 and data["settled"] == {}


def test_a_duplicate_is_left_out_only_beside_what_it_repeats():
    rows = _tasks("kept", "twin")
    places = _places(rows, kept={"to": "owner"}, twin={"to": "close", "repeats": "kept"})
    titles = lambda rows: [r["title"] for r in N.settle(rows, places)[0]]
    assert titles(rows) == ["kept"] and titles(rows[1:]) == ["twin"]


def test_an_urgent_duplicate_is_left_out_only_beside_one_that_is_shown():
    rows = _tasks("twin", "kept")  # whatever their order
    twin = {"to": "close", "repeats": "kept", "urgency": "now"}
    waits = _needs(rows, kept={"to": "own-steps", "urgency": "later"}, twin=twin)
    assert [r["title"] for r in waits["rows"]] == ["twin"]
    shown = _needs(rows, kept={"to": "owner"}, twin=twin)
    assert [r["title"] for r in shown["rows"]] == ["kept"]


def test_two_asks_about_one_issue_are_two_things():
    ask = lambda t: {**_r(t, "asks", source="asks"), "id": f"asks:{t}", "issue": "a/b#1"}
    rows = [ask("Rotate the key?"), ask("Which colour?")]
    data = _needs(rows, **{"Rotate the key?": {"to": "agent"}})
    assert (data["total"], data["settled"]) == (1, {"agent": 1})


def test_nothing_is_neither_listed_nor_counted():
    """Any mix of rows about two issues: what is listed and what is counted make the whole
    list, and `--all` tells of every row."""
    for seed in range(1500):
        rnd = random.Random(seed)
        rows, places = {}, {}
        for n in range(rnd.randint(1, 6)):
            source, issue = rnd.choice(["tasks", "asks", "pile"]), f"a/b#{rnd.randint(1, 2)}"
            ref = issue if source == "tasks" else f"{source}{n}"
            row = N._row(source, ref, title=f"t{n}", tier=rnd.choice(N.TIERS),
                         issue=issue if source == "asks" else None)  # fmt: skip
            rows[row["id"]] = row
            places[row["id"]] = {
                "item": ref, "print": print_of(row), "urgency": rnd.choice(["now", "later"]),
                "to": rnd.choice(["owner", "agent", "close", "own-steps", "unsorted"])}  # fmt: skip
        source = {"s": lambda now: list(rows.values())}
        untouched = N.needs_me(sources=source, now=NOW)
        some = N.needs_me(sources=source, now=NOW, places=places)
        whole = N.needs_me(sources=source, now=NOW, places=places, everything=True)
        told = lambda d: {t for r in d["rows"] for t in (
            r["title"], *(m["title"] for m in r.get("merged", ())))}  # fmt: skip
        assert told(whole) == told(untouched) == {r["title"] for r in rows.values()}
        assert whole["total"] <= some["total"] + sum(some["settled"].values()), seed
        kept = {r["title"] for r in rows.values() if r["title"] in told(some)}
        assert all(r["title"] not in kept for r in whole["rows"] if r.get("settled")), seed


def test_a_settled_ask_does_not_take_its_issue_along():
    """Judged apart (ADR-033), so left out before two rows about one issue are merged."""
    ask = {**_r("ask", "asks"), "id": "asks:q", "source": "asks", "issue": "a/b#1"}
    task = {**_r("task", "task"), "id": "tasks:a/b#1", "source": "tasks", "ref": "a/b#1"}
    data = _needs([ask, task], ask={"to": "close"})
    assert [r["title"] for r in data["rows"]] == ["task"]
    assert data["settled"] == {"close": 1}  # the ask is what was left out
    both = _needs([ask, task], ask={"to": "close"}, task={"to": "agent"})
    assert both["total"] == 0 and sum(both["settled"].values()) == 1


def test_everything_lists_the_settled_ones_and_says_where_they_went():
    rows = _tasks("a", "b", "c")
    places = _places(rows, a={"to": "agent"}, b={"to": "owner", "urgency": "now"})
    data = N.needs_me(sources={"s": lambda now: rows}, now=NOW, places=places, everything=True)
    assert [(r["title"], r.get("settled")) for r in data["rows"]] == [
        ("b", None), ("a", "agent"), ("c", None)]  # fmt: skip
    text = N.render_text(data)
    assert "[a]  (for agents)" in text and "Not shown" not in text


def test_the_page_says_what_is_not_listed():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed: the behaviour check needs it")
    page = _page()
    i = page.index("/* What a triage left out of the list")
    block = page[i : page.index("/* The loop a hidden reminder's tap opens")]
    script = block + """
console.log(JSON.stringify([nmSettled({}), nmSettled({settled: {agent: 2, "own-steps": 30, close: 0}}),
  nmSettled({settled: "x", settled_note: "the last triage is from 1 Dec"})]));
"""
    out = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
    assert json.loads(out.stdout) == [
        "",
        "Not listed here, already sorted: 30 your own steps that can wait, 2 for agents.",
        "Note: the last triage is from 1 Dec.",
    ]


def test_the_weekly_review_asks_the_icebox(monkeypatch):
    from openloops import tools

    monkeypatch.setattr(N, "default_sources", lambda **kw: {})
    due = {"ref": "a/b#1", "title": "Later", "until": "2026-12-01", "due": True}
    monkeypatch.setattr(N, "_icebox_source", lambda: lambda now: N.icebox_rows([due]))
    assert [r["ref"] for r in tools.weekly_review()["needs_me"]["rows"]] == ["a/b#1"]


def test_the_weekly_page_says_what_is_not_listed_and_a_note_with_a_secret_stays_here():
    from openloops.weekly_review import render_html

    needs = N.needs_me(sources={"s": lambda now: []}, now=NOW)
    needs |= {"settled": {"close": 3}, "settled_note": "old <b>"}
    page = render_html({"at": needs["at"], "needs_me": needs, "review": {}})
    assert "3 to close" in page and "old &lt;b&gt;" in page
    leaked = needs | {"settled_note": "failed: ghp_" + "a1B2" * 9}
    assert "ghp_" not in json.dumps(N.scrubbed(leaked))


def test_what_the_row_does_not_show_is_in_its_digest_and_not_in_the_list():
    ask = {"id": "q", "text": "Which rows?", "state": "unread", "answer": "The first",
           "asked_by": "person"}  # fmt: skip
    task = {"id": "a/b#1", "title": "Pay", "manual_task": True}
    seen = lambda rows: print_of(rows[0])
    assert seen(N.ask_rows([ask])) != seen(N.ask_rows([{**ask, "answer": "All: call the bank"}]))
    assert seen(N.task_rows([task], NOW)) != seen(
        N.task_rows([{**task, "task_labels": ["irreversible"]}], NOW))  # fmt: skip
    assert seen(N.task_rows([task], NOW)) == seen(
        N.task_rows([{**task, "checked_at": "2026-12-09"}], NOW + timedelta(days=9)))  # fmt: skip
    capture = {"number": 5, "title": "Friday", "words": "buy brushes"}
    assert seen(N.pile_rows([capture], NOW)) != seen(
        N.pile_rows([{**capture, "words": "call the lawyer by noon"}], NOW))  # fmt: skip
    assert print_of({"title": "half an emoji \ud83d"})
    data = N.needs_me(sources={"s": lambda now: N.ask_rows([ask])}, now=NOW)
    assert "says" not in data["rows"][0]


def test_a_card_folds_what_a_triage_judged_of_it():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed: the behaviour check needs it")
    page = _page()
    block = page[page.index("/* What a triage judged of this item") : page.index("/* Everything else a card knows")]
    script = "const el = (t, a, ...k) => k.flat().filter(Boolean).join('|');\n" + block + """
const j = {to: "agent", why: "has a safe default", passes: [{by: "p1", at: "2026-12-01T09:00:00Z", says: [["stale", "no", "asked", "ask again"]]}]};
console.log(JSON.stringify([judgedLines(undefined), judgedLines({to: "agent", why: ""}), judgedLines(j)]));
"""
    out = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
    none, empty, told = json.loads(out.stdout)
    assert none is None and empty is None
    assert told == "Triage: for an agent (has a safe default)|p1, 2026-12-01|stale: no| asked| (ask again)"


def test_the_weekly_review_leaves_the_cards_what_a_triage_told_them(tmp_path):
    N.write_board(tmp_path, {**N.needs_me(sources={}, now=NOW), "judged": {
        "a/b#1": {"to": "agent"}, "a/b#2": {"why": "ghp_" + "a1B2" * 9}}})  # fmt: skip
    first = json.loads((tmp_path / "needs-me.json").read_text())
    assert (list(first["judged"]), first["held"]) == (["a/b#1"], 1)
    packet = {"at": "x", "needs_me": N.needs_me(sources={}, now=NOW), "review": {}}
    N.write_board(tmp_path, packet)
    told = lambda: json.loads((tmp_path / "needs-me.json").read_text())["needs_me"]
    assert list(told()["judged"]) == ["a/b#1"]
    N.write_board(tmp_path, packet)
    assert list(told()["judged"]) == ["a/b#1"]
