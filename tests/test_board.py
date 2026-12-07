"""The board build: runs grouping, the age join, the files it writes, and the CLI path."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from openloops import board
from openloops import job, tools
from openloops.facets import families_payload
from openloops import board_refresh as refresh
from openloops.__main__ import main


def _t(id, *, tier="browser", pattern="api-key", status="open", minutes=3, **kw):
    return {
        "id": id,
        "url": f"https://github.com/{id.replace('#', '/issues/')}",
        "tier": tier,
        "pattern": pattern,
        "status": status,
        "minutes": minutes,
        **kw,
    }


def test_runs_follow_spec_order_and_a_run_of_one_is_not_a_run():
    tasks = [
        _t("a/x#1"),
        _t("a/y#2"),
        _t("a/z#3", pattern="purchase"),  # alone: no run
        _t("a/w#4", status="stale"),  # clean-up, whatever its pattern
        _t("a/v#5", tier="mac-only", pattern="server-chore"),
        _t("a/u#6", tier="mac-only"),
        _t("a/t#7", status="not-for-user"),  # never on a run
    ]
    runs = board.group_runs(tasks)
    assert [(r["key"], r["ids"]) for r in runs] == [
        ("cleanup", ["a/w#4"]),
        ("api-key", ["a/x#1", "a/y#2"]),
        ("mac-only", ["a/u#6", "a/v#5"]),
    ]
    assert runs[1]["minutes_each"] == 3 and runs[1]["tier"] == "browser"


def test_extras_overlay_a_run_and_absorb_another():
    tasks = [_t(f"a/n#{i}", pattern="npm-trusted-publisher") for i in (1, 2)]
    tasks += [
        _t(f"a/f#{i}", pattern="npm-first-publish", tier="session") for i in (3, 4)
    ]
    extras = {
        "npm-trusted-publisher": {
            "absorb": ["npm-first-publish"],
            "prompt": "do it",
            "packages": [{"pkg": "x"}],
        }
    }
    runs = board.group_runs(tasks, extras=extras)
    assert [r["key"] for r in runs] == ["npm-trusted-publisher"]
    assert runs[0]["ids"] == ["a/f#3", "a/f#4", "a/n#1", "a/n#2"]
    assert runs[0]["prompt"] == "do it" and runs[0]["packages"] == [{"pkg": "x"}]


def test_custom_specs_replace_the_packaged_ones(tmp_path):
    specs = tmp_path / "specs.json"
    specs.write_text(
        json.dumps(
            [{"key": "api-key", "title": "Keys", "min_items": 1, "machine": "box"}]
        )
    )
    runs = board.group_runs([_t("a/x#1")], specs=board.run_specs(specs))
    assert runs == [
        {
            "key": "api-key",
            "title": "Keys",
            "why": None,
            "steps": [],
            "tier": "browser",
            "minutes_each": 3,
            "ids": ["a/x#1"],
            "machine": "box",
        }
    ]


def test_every_packaged_spec_names_a_known_pattern():
    from openloops.tasks import PATTERNS

    keys = [s["key"] for s in board.run_specs()]
    assert len(keys) == len(set(keys))
    assert set(keys) <= {*PATTERNS, board.CLEANUP_KEY}


def test_build_writes_the_five_files_sorted_and_dated(tmp_path):
    records = [
        _t("a/s#1", tier="session", minutes=5),
        _t("a/t#2", tier="tap", minutes=2),
    ]
    candidates = [{"url": records[0]["url"], "created": "2026-08-01"}]
    result = board.build_board(
        records,
        tmp_path / "out",
        candidates=candidates,
        session="desk",
        read_only_orgs=["ro-org"],
        machine="box",
    )
    out = tmp_path / "out"
    assert sorted(p.name for p in out.iterdir()) == sorted(board.BOARD_FILES)
    written = json.loads((out / "tasks.json").read_text())
    assert [t["id"] for t in written] == ["a/t#2", "a/s#1"], "cheapest tier first"
    assert written[1]["created"] == "2026-08-01"
    assert json.loads((out / "board.json").read_text()) == {
        "title": board.DFLT_TITLE,
        "session": "desk",
        "read_only_orgs": ["ro-org"],
        "machine": "box",
        "store": {"kind": "artifact"},
        "facets": families_payload(),
    }
    assert all("facets" in t for t in written), "every card carries its facets"
    assert result["tasks"] == 2 and result["counts"]["tier"] == {"tap": 1, "session": 1}


def test_the_page_reads_its_deployment_settings_rather_than_baking_them_in():
    page = (board.board_dir() / "index.html").read_text(encoding="utf-8")
    assert 'fetch("board.json")' in page and "READ_ONLY_ORGS" in page
    # A deployment's own names must not be baked into a public package's page.
    for baked in ('t.org === "', 't.org !== "', 'const SESSION = "', 'machine: "'):
        assert baked not in page


def test_gather_classify_build_end_to_end_through_the_cli(tmp_path, capsys):
    cands = tmp_path / "cands.json"
    cands.write_text(
        json.dumps(
            {
                "listed": True,
                "candidates": [
                    {
                        "url": "https://github.com/acme/w/issues/1",
                        "repo": "acme/w",
                        "title": "Decide the name",
                        "created": "2026-08-01",
                    },
                    {
                        "url": "https://github.com/acme/w/issues/2",
                        "repo": "acme/w",
                        "title": "Create an API key",
                        "created": "2026-08-02",
                    },
                ],
            }
        )
    )
    main(["board-classify", str(cands), "--out", str(tmp_path / "records.json")])
    main(
        [
            "board-build",
            str(tmp_path / "board"),
            str(tmp_path / "records.json"),
            "-c",
            str(cands),
            "--session",
            "desk",
        ]
    )
    printed = capsys.readouterr().out
    assert "wrote 2 records" in printed and "wrote 2 tasks" in printed
    written = json.loads((tmp_path / "board" / "tasks.json").read_text())
    assert [t["pattern"] for t in written] == ["decision", "api-key"]
    assert all(t["created"] for t in written)


def test_tools_board_gather_writes_its_envelope_when_asked(tmp_path):
    out = tmp_path / "g.json"
    report = tools.board_gather(
        owners=["acme"], run_gh=lambda args, *, timeout: "[]", out=str(out)
    )
    assert report["path"] == str(out) and json.loads(out.read_text())["listed"] is True


def test_a_donor_too_small_for_its_own_run_is_still_absorbed_once():
    tasks = [_t(f"a/n#{i}", pattern="npm-trusted-publisher") for i in (1, 2)]
    tasks += [_t("a/f#3", pattern="npm-first-publish")]
    extras = {
        "npm-trusted-publisher": {"absorb": ["npm-first-publish", "npm-first-publish"]}
    }
    runs = board.group_runs(tasks, extras=extras)
    assert [(r["key"], r["ids"]) for r in runs] == [
        ("npm-trusted-publisher", ["a/f#3", "a/n#1", "a/n#2"])
    ]


def test_sloppy_minutes_from_a_classifier_do_not_break_the_sort(tmp_path):
    records = [
        _t("a/x#1", minutes="5"),
        _t("a/y#2", minutes="soon"),
        _t("a/z#3", minutes=None),
    ]
    result = board.build_board(records, tmp_path)
    written = json.loads((tmp_path / "tasks.json").read_text())
    assert result["tasks"] == 3 and {t["minutes"] for t in written} == {5, None}


def test_an_http_board_names_its_api_and_a_moved_board_its_new_home(tmp_path):
    board.build_board([], tmp_path / "h", store="http", api="api")
    assert json.loads((tmp_path / "h" / "board.json").read_text())["store"] == {
        "kind": "http",
        "api": "api",
    }
    board.build_board([], tmp_path / "m", moved_to="https://example.org/board/")
    assert (
        json.loads((tmp_path / "m" / "board.json").read_text())["moved_to"]
        == "https://example.org/board/"
    )


def test_store_options_are_checked_before_anything_is_written(tmp_path):
    import pytest

    for kwargs in (
        {"store": "s3"},
        {"store": "http"},
        {"moved_to": "javascript:alert(1)"},
    ):
        with pytest.raises(ValueError):
            board.build_board([], tmp_path / "x", **kwargs)
    assert not (tmp_path / "x").exists()


def test_the_page_has_both_store_adapters_and_the_forwarding_notice():
    page = (board.board_dir() / "index.html").read_text(encoding="utf-8")
    assert "function httpStore(" in page and 'window.claude.use("db")' in page
    assert "MOVED_TO" in page and 'credentials: "same-origin"' in page


def test_a_self_hosted_page_is_a_full_document_with_a_viewport(tmp_path):
    board.build_board([], tmp_path / "h", store="http", api="board-store")
    page = (tmp_path / "h" / "index.html").read_text(encoding="utf-8")
    assert page.startswith("<!doctype html>")
    assert '<meta charset="utf-8">' in page
    assert 'name="viewport" content="width=device-width, initial-scale=1' in page
    # The Artifact host supplies its own skeleton: the Artifact build stays a fragment.
    board.build_board([], tmp_path / "a")
    assert (
        not (tmp_path / "a" / "index.html")
        .read_text(encoding="utf-8")
        .startswith("<!doctype")
    )


def test_cards_offer_a_snooze_picker_and_the_recommendation_in_one_tap():
    page = (board.board_dir() / "index.html").read_text(encoding="utf-8")
    for label in ("3 hours", "Tomorrow morning", "3 days", "1 week", "1 month"):
        assert f'["{label}"' in page
    assert "Snooze ▾" in page and "Snooze 1 day" not in page
    # Same answer the Decide tab's star writes, so the receiver treats it the same way.
    assert "Do what's recommended" in page
    assert 'const ACCEPT = "Accept the recommendation"' in page


def test_a_cards_own_options_are_answer_buttons():
    """A Keep/Veto (or any optioned) card is answered on the card, with the option itself:
    the receiver matches the answer against the task's options, so it must be one."""
    page = (board.board_dir() / "index.html").read_text(encoding="utf-8")
    assert 'act(t, "answer", { answer: o,' in page
    # The free-text accept appears only when the recommendation is not one of the options.
    assert "!opts.includes(rec)" in page


def test_a_dead_receiver_is_shown_on_the_waiting_tap_not_hidden_behind_it():
    """A tap saved while no receiver runs read "Saved · waiting for Claude" for days, so the
    owner could not tell a queued choice from one nothing would ever act on. A missing or
    stale heartbeat must turn the chip red and raise the banner."""
    page = (board.board_dir() / "index.html").read_text(encoding="utf-8")
    assert "Saved · not picked up: Claude last checked" in page
    assert "nothing is picking taps up" in page
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed: the behaviour check needs it")
    start, end = (
        page.index("/* Minutes as a short duration"),
        page.index("function syncLine"),
    )
    consts = page[page.index("const RECEIVER_STALE_MIN") :].split("\n", 1)[0]
    script = (
        consts
        + "\nlet server = {receiver: null, metaSeen: true, outbox: {}, receipts: {}};\n"
        + page[start:end]
        + "\nconst out = {};"
        + "\nout.never = receiverState();"
        + "\nserver.receiver = {at: new Date(Date.now() - 17 * 86400e3).toISOString()};"
        + "\nout.stale = receiverState();"
        + "\nserver.receiver = {at: new Date(Date.now() - 3 * 60e3).toISOString()};"
        + "\nout.live = receiverState();"
        + "\nserver.metaSeen = false; server.receiver = null;"
        + "\nout.unknown = receiverState();"
        + "\nserver.outbox = {a: {id: 'a'}, b: {id: 'b'}}; server.receipts = {a: {status: 'posted'}};"
        + "\nout.waiting = unreceipted();"
        + "\nconsole.log(JSON.stringify(out));"
    )
    res = subprocess.run(
        [node, "-e", script], capture_output=True, text=True, check=True
    )
    out = json.loads(res.stdout)
    assert out["never"] == {"down": True, "mins": None, "seen": "never"}
    assert out["stale"]["down"] and out["stale"]["seen"] == "17 d ago"
    assert not out["live"]["down"] and out["live"]["seen"] == "3 min ago"
    # Before the store answered, nothing is claimed either way.
    assert out["unknown"]["down"] is False
    assert out["waiting"] == 1


def test_the_page_renders_the_review_as_text_only():
    page = (board.board_dir() / "index.html").read_text(encoding="utf-8")
    start = page.index("function reviewLines")
    assert "innerHTML" not in page[start : start + 1400]
    assert page.count("reviewLines(t.review)") >= 3


def test_board_build_reviews_overlay_sets_only_the_review(tmp_path):
    recs = tmp_path / "r.json"
    recs.write_text(
        json.dumps(
            [{"url": "https://github.com/a/b/issues/1", "tier": "tap", "ask": "Do it"}]
        )
    )
    rev = tmp_path / "rev_1.json"
    rev.write_text(
        json.dumps(
            [
                {"id": "a/b#1", "review": {"disagreement_risk": "high", "reason": "x"}},
                {"id": "zz/zz#9", "review": {"disagreement_risk": "low"}},
            ]
        )
    )
    main(
        [
            "board-build",
            str(tmp_path / "b"),
            str(recs),
            "--reviews",
            str(tmp_path / "rev_*.json"),
        ]
    )
    (task,) = json.loads((tmp_path / "b" / "tasks.json").read_text())
    assert task["tier"] == "tap" and task["ask"] == "Do it"
    assert task["review"]["disagreement_risk"] == "high"


def test_the_page_can_show_only_what_was_opened_this_week():
    """An "Opened this week" chip (from Monday), which a link can pre-select with
    `?opened=week`, so "what is new and still to do" is one address."""
    page = (board.board_dir() / "index.html").read_text(encoding="utf-8")
    assert '{ k: "week", label: "Opened this week"' in page
    assert '{ k: "7d", label: "Opened in the last 7 days"' in page
    # Monday-based week start, on the phone's clock.
    assert "d.getDate() - (d.getDay() + 6) % 7" in page
    # `created` has no time: it is read as a local day, never as UTC midnight.
    assert "new Date(+m[1], m[2] - 1, +m[3])" in page
    filt = page[page.index("function viewTasks") :][:1800]
    assert "new Date(t.created)" not in filt and "onOrAfter(t)" in filt
    # The link selects To do as well, and switching the filter off rewrites the address.
    assert (
        'ui.show = SHOWS.some(x => x.k === q.get("show")) ? q.get("show") : "todo"'
        in page
    )
    assert 'u.searchParams.delete("opened")' in page and "history.replaceState" in page
    # The page says what the filter did: the day it counts from, and why a list is empty.
    assert "newest first" in page and "Nothing opened since" in page
    assert "(ui.opened ? 1 : 0)" in page


# --------------------------------------------------------------------------------
# The rebuild on a timer (openloops#39).


def _item(n, title="Add a key"):
    return {
        "id": f"a/b#{n}",
        "url": f"https://github.com/a/b/issues/{n}",
        "repo": "a/b",
        "title": title,
        "src": "label:manual-task",
        "created": "2026-11-01",
    }


def _sweep(*items, listed=True, saturated=(), calls=None):
    def gather(**kw):
        if calls is not None:
            calls.append(kw)
        return {
            "listed": listed,
            "candidates": list(items),
            "error": None if listed else "HTTP 500",
            "saturated": list(saturated),
        }

    return gather


def _seeded(tmp_path, **settings):
    """A WORK dir whose board was built once by hand (empty), as the refresh requires."""
    board.build_board([], tmp_path / "board", **settings)
    return tmp_path


def _ids(tmp_path):
    return [
        t["id"] for t in json.loads((tmp_path / "board" / "tasks.json").read_text())
    ]


def test_refresh_builds_then_leaves_an_unchanged_board_alone(tmp_path):
    _seeded(tmp_path)
    first = refresh.refresh_board(tmp_path, gather=_sweep(_item(1), _item(2)))
    assert first["rebuilt"] and first["added"] == 2 and first["needs_enrichment"] == 2
    stamp = (tmp_path / "board" / "tasks.json").stat().st_mtime_ns
    again = refresh.refresh_board(tmp_path, gather=_sweep(_item(1), _item(2)))
    assert again["rebuilt"] is False and again["status"] == "unchanged"
    assert (tmp_path / "board" / "tasks.json").stat().st_mtime_ns == stamp


def test_refresh_reuses_enriched_records_and_classifies_only_the_new(tmp_path):
    _seeded(tmp_path)
    refresh.refresh_board(tmp_path, gather=_sweep(_item(1), _item(2)))
    path = tmp_path / "board" / "tasks.json"
    tasks = json.loads(path.read_text())
    for t in tasks:
        if t["id"] == "a/b#1":
            t["ask"] = "ENRICHED BY A BRIEF"
    path.write_text(json.dumps(tasks))
    result = refresh.refresh_board(tmp_path, gather=_sweep(_item(1), _item(3)))
    assert (result["added"], result["closed"], result["kept"]) == (1, 1, 1)
    after = {t["id"]: t for t in json.loads(path.read_text())}
    assert set(after) == {"a/b#1", "a/b#3"}
    assert after["a/b#1"]["ask"] == "ENRICHED BY A BRIEF"
    new = json.loads((tmp_path / refresh.NEW_ITEMS_FILE).read_text())
    # a/b#1 is still waiting for the brief from the first build; a/b#2 closed.
    assert [c["id"] for c in new] == ["a/b#1", "a/b#3"]


def test_an_incomplete_sweep_never_rebuilds(tmp_path):
    _seeded(tmp_path)
    refresh.refresh_board(tmp_path, gather=_sweep(_item(1), _item(2)))
    before = (tmp_path / "board" / "tasks.json").read_text()
    result = refresh.refresh_board(tmp_path, gather=_sweep(_item(1), listed=False))
    assert result["rebuilt"] is False and result["status"] == "incomplete"
    assert "incomplete" in result["reason"]
    assert (tmp_path / "board" / "tasks.json").read_text() == before


def test_refresh_keeps_the_boards_own_settings_and_can_publish(tmp_path):
    _seeded(
        tmp_path,
        title="Mine",
        session="s1",
        read_only_orgs=["acme"],
        store="http",
        api="/x/board-store",
    )
    dest = tmp_path / "served"
    result = refresh.refresh_board(
        tmp_path, gather=_sweep(_item(1)), publish=refresh.dir_publisher(str(dest))
    )
    cfg = json.loads((tmp_path / "board" / "board.json").read_text())
    assert cfg["title"] == "Mine" and cfg["read_only_orgs"] == ["acme"]
    assert cfg["store"] == {"kind": "http", "api": "/x/board-store"}
    assert result["published"] and (dest / "tasks.json").is_file()
    assert result["needs_republish"] is False
    assert (dest / "index.html").read_text().startswith("<!doctype html>")


def test_the_refresh_job_runs_board_refresh_on_a_start_interval(tmp_path):
    spec = job.refresh_job_spec(tmp_path, refresh_args=["--owners", "me"])
    xml = spec["xml"]
    assert "<key>StartInterval</key>" in xml and "KeepAlive" not in xml
    assert spec["program_args"][1:4] == ["-m", "openloops", "board-refresh"]
    assert spec["program_args"][-2:] == ["--owners", "me"]
    assert spec["interval"] == job.REFRESH_INTERVAL


# A: the merge is pure.


def test_merge_refresh_is_pure_and_keeps_earlier_records():
    live = [{"id": "a/b#1", "title": "Add a key", "ask": "ENRICHED"}, {"id": "a/b#2"}]
    before = json.dumps(live)
    records, fresh, plan = refresh.merge_refresh(live, [_item(1), _item(3)])
    assert json.dumps(live) == before  # inputs untouched
    assert [r["id"] for r in records] == ["a/b#1", "a/b#3"]
    assert records[0]["ask"] == "ENRICHED" and [f["id"] for f in fresh] == ["a/b#3"]
    assert (plan.kept, plan.added, plan.closed) == (("a/b#1",), ("a/b#3",), ("a/b#2",))


# B: the scope persists in refresh.json; run specs/extras reach every rebuild.


def test_flags_are_saved_in_refresh_json_and_reused_when_absent(tmp_path):
    _seeded(tmp_path)
    calls = []
    refresh.refresh_board(
        tmp_path,
        owners=["me"],
        exclude_repos=["me/secret-*"],
        gather=_sweep(_item(1), calls=calls),
    )
    state = json.loads((tmp_path / refresh.STATE_FILE).read_text())
    assert state["owners"] == ["me"] and state["exclude_repos"] == ["me/secret-*"]
    refresh.refresh_board(tmp_path, gather=_sweep(_item(1), calls=calls))
    assert calls[1]["owners"] == ["me"] and calls[1]["exclude_repos"] == ["me/secret-*"]
    assert calls[1]["review_prs"] is True and calls[1]["searches"]


def test_install_refresh_job_saves_its_flags_and_the_plist_names_only_work(
    tmp_path, monkeypatch
):
    seen = {}

    def fake_install(work_dir, **kw):
        seen.update(work_dir=work_dir, **kw)
        return {"plist": "p", "log": "l", "interval": "60"}

    monkeypatch.setattr(job, "install_refresh", fake_install)
    from openloops import __main__ as cli

    cli.install_refresh_job(str(tmp_path), owners="me,you", publish_to="host:/srv/b")
    assert "refresh_args" not in seen
    state = json.loads((tmp_path / refresh.STATE_FILE).read_text())
    assert state["owners"] == ["me", "you"] and state["publish_to"] == "host:/srv/b"
    spec = job.refresh_job_spec(tmp_path)
    assert spec["program_args"][-1] == str(tmp_path.resolve())


def test_run_extras_reach_every_rebuild_and_an_edited_kit_is_kept(tmp_path):
    _seeded(tmp_path)
    extras = tmp_path / "extras.json"
    extras.write_text(json.dumps({"api-key": {"prompt": "DEPLOYMENT PROMPT"}}))
    kit = tmp_path / "board" / "kit.html"
    kit.write_text("EDITED KIT")
    items = [
        dict(_item(n), title="Add the API key", pattern="api-key", tier="browser")
        for n in (1, 2)
    ]
    refresh.refresh_board(tmp_path, run_extras=str(extras), gather=_sweep(*items))
    refresh.refresh_board(tmp_path, gather=_sweep(*items, _item(3)))
    runs = json.loads((tmp_path / "board" / "runs.json").read_text())
    assert any(r.get("prompt") == "DEPLOYMENT PROMPT" for r in runs), runs
    assert kit.read_text() == "EDITED KIT"


def test_an_untouched_kit_follows_the_packaged_template(tmp_path):
    _seeded(tmp_path)
    refresh.refresh_board(tmp_path, gather=_sweep(_item(1)))
    packaged = (board.board_dir() / "kit.html").read_text()
    assert (tmp_path / "board" / "kit.html").read_text() == packaged


# C: missing is empty, corrupt is an error.


def test_a_corrupt_tasks_json_raises_instead_of_resetting(tmp_path):
    _seeded(tmp_path)
    refresh.refresh_board(tmp_path, gather=_sweep(_item(1)))
    path = tmp_path / "board" / "tasks.json"
    path.write_text(path.read_text()[:-5])
    with pytest.raises(ValueError, match="not valid JSON"):
        refresh.refresh_board(tmp_path, gather=_sweep(_item(1)))


@pytest.mark.parametrize(
    "name, content, match",
    [
        ("tasks.json", '{"a": 1}', "should hold a JSON list"),
        ("tasks.json", "[1, 2]", "not task records"),
        ("board.json", "{oops", "not valid JSON"),
        ("board.json", "[]", "should hold a JSON object"),
    ],
)
def test_a_board_file_of_the_wrong_shape_raises(tmp_path, name, content, match):
    _seeded(tmp_path)
    (tmp_path / "board" / name).write_text(content)
    with pytest.raises(ValueError, match=match):
        refresh.refresh_board(tmp_path, gather=_sweep(_item(1)))


def test_a_corrupt_refresh_json_raises(tmp_path):
    _seeded(tmp_path)
    (tmp_path / refresh.STATE_FILE).write_text("{nope")
    with pytest.raises(ValueError, match="refresh.json"):
        refresh.refresh_board(tmp_path, gather=_sweep(_item(1)))


def test_a_first_run_without_a_board_asks_for_a_build_by_hand(tmp_path):
    published = []
    with pytest.raises(ValueError, match="ol board-build"):
        refresh.refresh_board(
            tmp_path, gather=_sweep(_item(1)), publish=published.append
        )
    assert not published and not (tmp_path / "board").exists()
    # Explicit settings are an explicit choice.
    result = refresh.refresh_board(
        tmp_path, gather=_sweep(_item(1)), settings={"title": "Mine"}
    )
    assert result["rebuilt"]


# D: a saturated sweep never closes; a mass close needs force.


def test_a_saturated_sweep_adds_but_never_closes(tmp_path):
    _seeded(tmp_path)
    refresh.refresh_board(tmp_path, gather=_sweep(_item(1), _item(2), _item(3)))
    result = refresh.refresh_board(
        tmp_path, gather=_sweep(_item(1), _item(4), saturated=["me label"])
    )
    assert result["rebuilt"] and result["closed"] == 0 and result["withheld"] == 2
    assert sorted(_ids(tmp_path)) == ["a/b#1", "a/b#2", "a/b#3", "a/b#4"]


def test_closing_most_of_a_large_board_is_refused_without_force(tmp_path):
    _seeded(tmp_path)
    many = [_item(i) for i in range(1, 50)]
    refresh.refresh_board(tmp_path, gather=_sweep(*many))
    published = []
    result = refresh.refresh_board(tmp_path, gather=_sweep(), publish=published.append)
    assert result["status"] == "refused" and not result["rebuilt"]
    assert "49 of 49" in result["reason"] and len(_ids(tmp_path)) == 49
    forced = refresh.refresh_board(tmp_path, gather=_sweep(), force=True)
    assert forced["rebuilt"] and _ids(tmp_path) == []
    # An empty board that stays empty is not rebuilt on every tick.
    again = refresh.refresh_board(tmp_path, gather=_sweep())
    assert again["status"] == "unchanged"


def test_a_small_board_may_close_everything(tmp_path):
    _seeded(tmp_path)
    refresh.refresh_board(tmp_path, gather=_sweep(_item(1), _item(2)))
    assert refresh.refresh_board(tmp_path, gather=_sweep())["rebuilt"]


# E: new-items.json accumulates.


def test_new_items_accumulate_until_closed(tmp_path):
    _seeded(tmp_path)
    refresh.refresh_board(tmp_path, gather=_sweep(_item(1)))
    refresh.refresh_board(tmp_path, gather=_sweep(_item(1), _item(2)))
    refresh.refresh_board(tmp_path, gather=_sweep(_item(1), _item(2), _item(3)))
    new = tmp_path / refresh.NEW_ITEMS_FILE
    assert [c["id"] for c in json.loads(new.read_text())] == ["a/b#1", "a/b#2", "a/b#3"]
    refresh.refresh_board(tmp_path, gather=_sweep(_item(1), _item(3)), force=True)
    assert [c["id"] for c in json.loads(new.read_text())] == ["a/b#1", "a/b#3"]


# F: publish on a hash mismatch, record only after success; artifact boards say so.


def test_a_failed_publish_is_retried_on_the_next_tick(tmp_path):
    _seeded(tmp_path, store="http", api="/x")
    refresh.refresh_board(tmp_path, gather=_sweep(_item(1)))

    def boom(board_dir):
        raise RuntimeError("scp failed")

    with pytest.raises(refresh.PublishError, match="scp failed"):
        refresh.refresh_board(tmp_path, gather=_sweep(_item(1), _item(2)), publish=boom)
    assert _ids(tmp_path) == ["a/b#1", "a/b#2"]  # the local rebuild stays
    published = []
    result = refresh.refresh_board(
        tmp_path, gather=_sweep(_item(1), _item(2)), publish=published.append
    )
    assert result["status"] == "unchanged" and result["published"] and published
    # Published once: the next tick has nothing to send.
    again = refresh.refresh_board(
        tmp_path, gather=_sweep(_item(1), _item(2)), publish=published.append
    )
    assert again["published"] is False and len(published) == 1


def test_an_artifact_board_needs_a_republish_after_a_rebuild(tmp_path):
    _seeded(tmp_path)  # store defaults to the claude.ai Artifact
    result = refresh.refresh_board(tmp_path, gather=_sweep(_item(1)))
    assert result["rebuilt"] and result["needs_republish"] is True
    assert (
        refresh.refresh_board(tmp_path, gather=_sweep(_item(1)))["needs_republish"]
        is False
    )


def test_board_files_are_replaced_atomically(tmp_path, monkeypatch):
    _seeded(tmp_path)
    replaced = []
    real = refresh.os.replace
    monkeypatch.setattr(
        refresh.os, "replace", lambda a, b: (replaced.append(Path(b).name), real(a, b))
    )
    refresh.refresh_board(tmp_path, gather=_sweep(_item(1)))
    assert "tasks.json" in replaced and replaced.index("tasks.json") > replaced.index(
        "runs.json"
    )
    leftovers = [p.name for p in tmp_path.iterdir() if p.name.startswith(".")]
    assert leftovers == []


def test_scp_publishing_never_prompts(monkeypatch, tmp_path):
    ran = []
    monkeypatch.setattr(refresh.subprocess, "run", lambda args, **kw: ran.append(args))
    refresh.dir_publisher("host:/srv/board")(tmp_path)
    scp = next(a for a in ran if a[0] == "scp")
    assert scp[:4] == ["scp", "-q", "-o", "BatchMode=yes"]


def test_a_remote_publish_stages_then_moves_tasks_json_last_in_one_ssh_call(
    monkeypatch, tmp_path
):
    ran = []
    monkeypatch.setattr(refresh.subprocess, "run", lambda args, **kw: ran.append(args))
    refresh.dir_publisher("me@host:/srv/board/")(tmp_path)
    assert [a[0] for a in ran] == ["ssh", "scp", "ssh"]
    assert ran[1][-1].startswith(
        "me@host:/srv/board/.board-incoming-"
    )  # not the target
    assert ran[1][-1].endswith("/")
    assert all("BatchMode=yes" in a for a in ran)
    assert ran[0][:5] == ["ssh", "-o", "BatchMode=yes", "--", "me@host"]
    moves = ran[2][-1]
    assert moves.index("/runs.json /srv/board/runs.json") < moves.index(
        "/tasks.json /srv/board/tasks.json"
    )
    assert moves.endswith(ran[1][-1].partition(":")[2].rstrip("/"))  # rm -rf staging


def test_a_failed_send_never_reaches_the_move(monkeypatch, tmp_path):
    ran = []

    def run(args, **kw):
        ran.append(args[0])
        if args[0] == "scp":
            raise RuntimeError("connection lost")

    monkeypatch.setattr(refresh.subprocess, "run", run)
    with pytest.raises(RuntimeError):
        refresh.dir_publisher("host:/srv/board")(tmp_path)
    assert ran == ["ssh", "scp"]  # the previous board was never touched


def test_an_unedited_kit_follows_a_release_and_an_edited_one_is_kept(tmp_path):
    built = tmp_path / "built"
    live = tmp_path / "live"
    built.mkdir()
    live.mkdir()
    for n in board.BOARD_FILES:
        (built / n).write_text("new")
    (built / "kit.html").write_bytes((board.board_dir() / "kit.html").read_bytes())
    old = b"KIT FROM AN OLDER RELEASE"
    (live / "kit.html").write_bytes(old)
    sha = refresh._sha
    # built from that older release and never edited: it follows
    out = refresh._install_board(built, live, kit_hash=sha(old))
    assert out["kit"] == "replaced" and (live / "kit.html").read_bytes() != old
    # edited since: kept, and the recorded hash stays the one it was built from
    (live / "kit.html").write_bytes(b"MY EDIT")
    for n in board.BOARD_FILES:
        (built / n).write_text("new")
    (built / "kit.html").write_bytes((board.board_dir() / "kit.html").read_bytes())
    out = refresh._install_board(built, live, kit_hash=sha(old))
    assert out["kit"] == "kept" and out["kit_hash"] == sha(old)
    assert (live / "kit.html").read_bytes() == b"MY EDIT"


# G: kept records follow GitHub's title, and are never re-classified.


def test_a_kept_record_takes_the_new_title_but_keeps_its_enrichment(tmp_path):
    _seeded(tmp_path)
    refresh.refresh_board(tmp_path, gather=_sweep(_item(1, "Add a key")))
    path = tmp_path / "board" / "tasks.json"
    tasks = json.loads(path.read_text())
    tasks[0].update(ask="ENRICHED", tier="session")
    path.write_text(json.dumps(tasks))
    result = refresh.refresh_board(
        tmp_path, gather=_sweep(_item(1, "Decide: rename the package"))
    )
    assert result["rebuilt"] and result["updated"] == 1
    task = json.loads(path.read_text())[0]
    assert task["title"] == "Decide: rename the package"
    assert (task["ask"], task["tier"]) == ("ENRICHED", "session")


# H: the CLI exits non-zero on an incomplete sweep, zero on an unchanged board.


def test_the_cli_exits_nonzero_on_an_incomplete_sweep(tmp_path, monkeypatch, capsys):
    _seeded(tmp_path)
    sweeps = iter([_sweep(_item(1)), _sweep(_item(1)), _sweep(listed=False)])

    def fake(**kw):
        return refresh.refresh_board(kw.pop("work_dir"), gather=next(sweeps), **kw)

    monkeypatch.setattr(tools, "board_refresh", fake)
    main(["board-refresh", str(tmp_path)])
    main(["board-refresh", str(tmp_path)])
    assert "board left as it was" in capsys.readouterr().out
    with pytest.raises(SystemExit) as exit_:
        main(["board-refresh", str(tmp_path)])
    assert exit_.value.code == 1
    assert "incomplete" in capsys.readouterr().err


# I (second review of #57): remote detection, env scope, partial rebuilds, the
# publish marker over every file, refresh.json shapes.


@pytest.mark.parametrize(
    "destination, remote",
    [
        ("C:\\Users\\x\\dest", False),  # a Windows drive, not a host called C
        ("c:/data/dest", False),
        ("/srv/a:b", False),  # a separator before the colon: a local path
        ("board", False),
        ("tw:/srv/board", True),
        ("user@host:dir", True),
    ],
)
def test_a_destination_is_remote_only_when_it_names_a_host(destination, remote):
    assert refresh.is_remote_destination(destination) is remote


@pytest.mark.skipif(
    __import__("os").name == "nt", reason="a colon cannot be in a Windows file name"
)
def test_an_existing_local_dir_with_a_colon_is_local(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "a:b").mkdir()
    assert refresh.is_remote_destination("a:b") is False


@pytest.mark.skipif(
    __import__("os").name == "nt", reason="would write under the real C: drive"
)
def test_a_windows_style_destination_is_copied_locally_not_scped(tmp_path, monkeypatch):
    _seeded(tmp_path, store="http", api="/x")
    refresh.refresh_board(tmp_path, gather=_sweep(_item(1)))
    ran = []
    monkeypatch.setattr(refresh.subprocess, "run", lambda args, **kw: ran.append(args))
    monkeypatch.chdir(tmp_path)  # on POSIX, "C:\\served" is a relative file name
    refresh.dir_publisher("C:\\served")(tmp_path / "board")
    assert ran == [] and (tmp_path / "C:\\served" / "tasks.json").is_file()


def test_the_environments_scope_is_pinned_for_the_timer(tmp_path, monkeypatch):
    _seeded(tmp_path)
    monkeypatch.setenv("OPENLOOPS_OWNERS", "me, org")
    monkeypatch.setenv("OPENLOOPS_EXCLUDE_REPOS", "client/*")
    calls = []
    refresh.refresh_board(tmp_path, gather=_sweep(_item(1), calls=calls))
    state = json.loads((tmp_path / refresh.STATE_FILE).read_text())
    assert state["owners"] == ["me", "org"] and state["exclude_repos"] == ["client/*"]
    # The timer has no such environment, and sweeps the same scope.
    monkeypatch.delenv("OPENLOOPS_OWNERS")
    monkeypatch.delenv("OPENLOOPS_EXCLUDE_REPOS")
    refresh.refresh_board(tmp_path, gather=_sweep(_item(1), calls=calls))
    assert [(c["owners"], c["exclude_repos"]) for c in calls] == [
        (["me", "org"], ["client/*"])
    ] * 2


def test_a_flag_or_saved_value_wins_over_the_environment(tmp_path, monkeypatch):
    _seeded(tmp_path)
    monkeypatch.setenv("OPENLOOPS_OWNERS", "env-owner")
    calls = []
    refresh.refresh_board(tmp_path, owners=["flag"], gather=_sweep(calls=calls))
    refresh.refresh_board(tmp_path, gather=_sweep(calls=calls))
    assert [c["owners"] for c in calls] == [["flag"], ["flag"]]


def test_the_owners_a_sweep_resolved_are_pinned(tmp_path, monkeypatch):
    _seeded(tmp_path)
    monkeypatch.delenv("OPENLOOPS_OWNERS", raising=False)

    def gather(**kw):
        return {**_sweep(_item(1))(**kw), "owners": ["login"]}

    refresh.refresh_board(tmp_path, gather=gather)
    assert json.loads((tmp_path / refresh.STATE_FILE).read_text())["owners"] == [
        "login"
    ]


def test_install_refresh_job_pins_the_default_owners_and_exclusions(
    tmp_path, monkeypatch
):
    from openloops import __main__ as cli
    from openloops import obligations

    monkeypatch.setattr(
        job,
        "install_refresh",
        lambda *a, **kw: {"interval": "60", "plist": "p", "log": "l"},
    )
    monkeypatch.delenv("OPENLOOPS_OWNERS", raising=False)
    monkeypatch.setenv("OPENLOOPS_EXCLUDE_REPOS", "client/*")
    monkeypatch.setattr(obligations, "configured_owners", lambda **kw: ("alias-owner",))
    cli.install_refresh_job(str(tmp_path))
    state = json.loads((tmp_path / refresh.STATE_FILE).read_text())
    assert state["owners"] == ["alias-owner"] and state["exclude_repos"] == ["client/*"]


def test_a_refused_mass_close_still_applies_additions_and_retitles(
    tmp_path, monkeypatch, capsys
):
    _seeded(tmp_path, store="http", api="/x")
    refresh.refresh_board(tmp_path, gather=_sweep(*[_item(i) for i in range(1, 21)]))
    sweep = _sweep(*[_item(i) for i in range(1, 8)], _item(8, "Retitled"), _item(99))
    published = []
    result = refresh.refresh_board(tmp_path, gather=sweep, publish=published.append)
    assert result["status"] == "partial" and result["rebuilt"] and published
    assert result["refused_closes"] == 12 and result["closed"] == 0
    assert result["refused_close_ids"][0] == "a/b#9" and "--force" in result["remedy"]
    ids = _ids(tmp_path)
    assert "a/b#99" in ids and len(ids) == 21  # added, and nothing closed
    titles = {
        t["id"]: t["title"]
        for t in json.loads((tmp_path / "board" / "tasks.json").read_text())
    }
    assert titles["a/b#8"] == "Retitled"
    state = json.loads((tmp_path / refresh.STATE_FILE).read_text())
    assert state["refused_closes"] == 12 and len(state["refused_close_ids"]) == 12

    # The CLI names it, with the remedy, and exits 0.
    monkeypatch.setattr(tools, "board_refresh", lambda **kw: result)
    out = main(["board-refresh", str(tmp_path)])
    printed = (out or "") + capsys.readouterr().out
    assert "12 closes refused" in printed and "--force" in printed

    # Nothing else changed: refused, board as it was; --force applies the closes.
    again = refresh.refresh_board(tmp_path, gather=sweep)
    assert again["status"] == "refused" and again["refused_closes"] == 12
    forced = refresh.refresh_board(tmp_path, gather=sweep, force=True)
    assert forced["closed"] == 12 and len(_ids(tmp_path)) == 9
    assert "refused_closes" not in json.loads(
        (tmp_path / refresh.STATE_FILE).read_text()
    )


def test_any_board_file_change_is_republished(tmp_path):
    _seeded(tmp_path, store="http", api="/x")
    dest = tmp_path / "served"
    refresh.refresh_board(tmp_path, gather=_sweep(_item(1)), publish_to=str(dest))
    cfg_path = tmp_path / "board" / "board.json"
    cfg = json.loads(cfg_path.read_text())
    cfg["title"] = "Renamed"
    cfg_path.write_text(json.dumps(cfg))
    forced = refresh.refresh_board(tmp_path, gather=_sweep(_item(1)), force=True)
    assert forced["published"]
    assert json.loads((dest / "board.json").read_text())["title"] == "Renamed"
    runs = tmp_path / "board" / "runs.json"
    runs.write_text("[]\n ")
    edited = refresh.refresh_board(tmp_path, gather=_sweep(_item(1)))
    assert edited["status"] == "unchanged" and edited["published"]
    assert (dest / "runs.json").read_text() == "[]\n "


@pytest.mark.parametrize(
    "state, match",
    [
        ({"owners": "thorwhalen"}, "'owners' should be a list of strings"),
        ({"exclude_repos": [1]}, "'exclude_repos' should be a list of strings"),
        ({"searches": None}, "'searches' should be a list of strings"),
        ({"publish_to": 5}, "'publish_to' should be a string"),
        ({"review_prs": "yes"}, "'review_prs' should be true or false"),
    ],
)
def test_a_refresh_json_value_of_the_wrong_shape_raises(tmp_path, state, match):
    _seeded(tmp_path)
    (tmp_path / refresh.STATE_FILE).write_text(json.dumps(state))
    with pytest.raises(ValueError, match=match):
        refresh.refresh_board(tmp_path, gather=_sweep(_item(1)))


def test_without_links_the_page_and_board_json_are_exactly_what_they_were(tmp_path):
    board.build_board([], tmp_path / "a")
    board.build_board([], tmp_path / "b", links=[])
    board.build_board([], tmp_path / "c", links=None)
    template = (board.board_dir() / "index.html").read_bytes()
    for name in "abc":
        assert (tmp_path / name / "index.html").read_bytes() == template
        assert "links" not in json.loads((tmp_path / name / "board.json").read_text())
    assert (tmp_path / "a" / "board.json").read_bytes() == (
        tmp_path / "c" / "board.json"
    ).read_bytes()


def test_links_are_a_row_in_the_header_and_kept_in_board_json(tmp_path):
    links = [
        {"name": "Questions", "url": "/questions/"},
        {"name": "A & B", "url": "https://example.org/x?a=1&b=2"},
    ]
    board.build_board([], tmp_path, links=links)
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    header = page[page.index('<header class="bar">') : page.index("</header>")]
    assert '<nav class="links" aria-label="Other pages">' in header
    assert '<a href="/questions/">Questions</a>' in header
    assert 'href="https://example.org/x?a=1&amp;b=2">A &amp; B</a>' in header
    assert json.loads((tmp_path / "board.json").read_text())["links"] == links
    assert (
        "<script"
        not in page[
            page.index('<nav class="links"') : page.index(
                "</nav>", page.index('<nav class="links"')
            )
        ]
    )


def test_links_may_be_a_name_to_address_object_and_survive_a_self_hosted_page(tmp_path):
    board.build_board([], tmp_path, store="http", api="board-store", links={"Q": "/q/"})
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert page.startswith("<!doctype html>") and '<a href="/q/">Q</a>' in page


def test_a_link_the_page_would_follow_unsafely_is_refused_before_anything_is_written(
    tmp_path,
):
    for bad in (
        [{"name": "x", "url": "javascript:alert(1)"}],
        [{"name": "x", "url": "http://example.org"}],
        [{"name": "x", "url": "//evil.example"}],
        [{"name": "", "url": "/q/"}],
    ):
        with pytest.raises(ValueError):
            board.build_board([], tmp_path / "x", links=bad)
    assert not (tmp_path / "x").exists()


def test_links_come_from_a_file_through_the_cli_and_the_refresh_keeps_them(tmp_path):
    f = tmp_path / "links.json"
    f.write_text(json.dumps({"Questions": "/questions/"}))
    rec = tmp_path / "r.json"
    rec.write_text("[]")
    main(["board-build", str(tmp_path / "b"), str(rec), "--links", str(f)])
    assert json.loads((tmp_path / "b" / "board.json").read_text())["links"] == [
        {"name": "Questions", "url": "/questions/"}
    ]
    assert "Questions" in (tmp_path / "b" / "index.html").read_text(encoding="utf-8")


def test_the_links_row_is_a_menu_on_a_phone_with_44px_targets_and_marks_this_page(
    tmp_path,
):
    board.build_board([], tmp_path, links={"Here": "/board/", "Q": "/q/"})
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "<details><summary>Pages</summary>" in page
    assert "min-height:44px" in page and "@media (min-width:601px)" in page
    assert "setAttribute('aria-current','page')" in page
    nav = page[page.index('<nav class="links"') : page.index("</nav>")]
    assert "<script" not in nav


def test_a_kept_item_changed_on_github_is_listed_for_re_enrichment_not_reclassified(
    tmp_path,
):
    _seeded(tmp_path)
    one = {**_item(1), "updated": "2026-12-01"}
    first = refresh.refresh_board(tmp_path, gather=_sweep(one))
    assert first["reenrich"] == 0  # nothing was seen before
    tasks_before = (tmp_path / "board" / "tasks.json").read_text()
    quiet = refresh.refresh_board(tmp_path, gather=_sweep(one))
    assert quiet["status"] == "unchanged"
    moved = {**one, "updated": "2026-12-05"}
    again = refresh.refresh_board(tmp_path, gather=_sweep(moved))
    assert again["reenrich"] == 1 and again["added"] == 0
    assert not again["rebuilt"] and not again["needs_republish"]  # no card changed
    assert (tmp_path / "board" / "tasks.json").read_text() == tasks_before
    listed = json.loads((tmp_path / refresh.NEW_ITEMS_FILE).read_text())
    assert [(i["id"], i.get("reenrich")) for i in listed][-1] == ("a/b#1", True)
    # and it is listed once, not at every tick
    assert (
        refresh.refresh_board(tmp_path, gather=_sweep(moved))["status"] == "unchanged"
    )


def test_refresh_status_says_what_the_job_and_the_board_are_doing(tmp_path):
    from openloops import tools

    assert tools.refresh_status(work_dir=str(tmp_path))["last_run"] is None
    _seeded(tmp_path)
    refresh.refresh_board(tmp_path, gather=_sweep(_item(1)))
    out = tmp_path / "published"
    refresh.refresh_board(tmp_path, gather=_sweep(_item(1)), publish_to=str(out))
    row = refresh.refresh_status(
        tmp_path, job_status=lambda **kw: {"installed": True, "loaded": True}
    )
    assert row["installed"] and row["loaded"] and row["tasks"] == 1
    assert row["last_status"] == "unchanged" and row["last_run"]
    assert row["published"] is True and row["pending_enrichment"] == 1
    (tmp_path / "board" / "tasks.json").write_text("[]")
    assert (
        refresh.refresh_status(tmp_path, job_status=lambda **kw: {})["published"]
        is False
    )


# --------------------------------------------------------------------------------
# The manual-task card (#170, #171): the check's verdict, Close anyway, the snooze limit, the bulk set


def _page_text():
    return (board.board_dir() / "index.html").read_text(encoding="utf-8")


def _node_json(script_tail):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed: the behaviour check needs it")
    page = _page_text()
    block = page[
        page.index("/* ---------- manual-task cards") : page.index(
            "const snoozeOpen = new Set();"
        )
    ]
    res = subprocess.run(
        [node, "-e", block + "\n" + script_tail],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(res.stdout)


def test_the_pages_script_still_parses(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed: the syntax check needs it")
    import re

    scripts = re.findall(r"<script[^>]*>(.*?)</script>", _page_text(), flags=re.S)
    path = tmp_path / "page.js"
    path.write_text("\n".join(scripts), encoding="utf-8")
    subprocess.run([node, "--check", str(path)], check=True)


def test_a_done_the_check_refused_reads_as_its_verdict_and_leaves_the_task_open():
    out = _node_json(
        """
const evs = [{id: "e1", action: "done"}, {id: "e2", action: "snooze"}];
const ok = {e1: {result: {task: "closed", reason: "the check passes"}}};
const bad = {e1: {result: {task: "attempted", reason: "the check does not pass yet"}}};
const none = {e1: {result: {task: "no-check"}}};
console.log(JSON.stringify({
  closed: leftOpen(doneVerdict(evs, ok)), attempted: leftOpen(doneVerdict(evs, bad)),
  nocheck: leftOpen(doneVerdict(evs, none)), noreceipt: doneVerdict(evs, {}),
  undone: doneVerdict([...evs, {id: "e3", action: "undo", undoes: "e1"}], bad),
  label: verdictLabel(doneVerdict(evs, bad)),
  refused: verdictLabel({task: "refused", reason: "not your task"}),
}));
"""
    )
    assert out["closed"] is False and out["attempted"] and out["nocheck"]
    assert out["noreceipt"] is None and out["undone"] is None
    assert out["label"] == "Left open: its check does not pass yet"
    assert out["refused"] == "Not done: not your task"


def test_every_verdict_but_closed_keeps_the_task_in_to_do_and_a_failed_receipt_counts():
    out = _node_json(
        """
const evs = [{id: "e1", action: "done"}];
const v = r => doneVerdict(evs, {e1: r});
console.log(JSON.stringify({
  refused: leftOpen(v({status: "recorded", result: {task: "refused", reason: "x"}})),
  failed: leftOpen(v({status: "failed", result: {error: "gh down"}})),
  closed: leftOpen(v({status: "posted", result: {task: "closed"}})),
  failedLabel: verdictLabel(v({status: "failed", result: {error: "gh down"}})),
}));
"""
    )
    assert out == {
        "refused": True,
        "failed": True,
        "closed": False,
        "failedLabel": "Failed: gh down",
    }


def test_the_fourth_snooze_is_counted_from_the_tasks_live_snoozes():
    out = _node_json(
        """
const s = n => ({id: "s" + n, action: "snooze"});
const evs = [s(1), s(2), s(3), {id: "u", action: "undo", undoes: "s2"}, {id: "d", action: "done"}];
console.log(JSON.stringify({live: snoozeCount(evs), limit: SNOOZE_LIMIT, three: snoozeCount([s(1), s(2), s(3)])}));
"""
    )
    assert out == {"live": 2, "limit": 3, "three": 3}


def test_the_bulk_set_never_holds_an_irreversible_or_money_task_whatever_its_words():
    out = _node_json(
        """
const base = {manual_task: true, decision: {recommendation: "Do it"}, impact: "reversible", confidence: "high", task_labels: ["do/decide"]};
const t = over => ({...base, ...over});
console.log(JSON.stringify({
  sure: bulkAcceptable(base), moderate: bulkAcceptable(t({confidence: "moderate"})),
  low: bulkAcceptable(t({confidence: "low"})), costly: bulkAcceptable(t({impact: "costly"})),
  irreversibleLabel: bulkAcceptable(t({task_labels: ["do/decide", "irreversible"]})),
  money: bulkAcceptable(t({task_labels: ["needs/money"]})),
  noRecommendation: bulkAcceptable(t({decision: {recommendation: null}})),
  notManual: bulkAcceptable(t({manual_task: false})), plain: bulkAcceptable({}),
}));
"""
    )
    assert out["sure"] and out["moderate"]
    assert not any(
        out[k]
        for k in (
            "low costly irreversibleLabel money noRecommendation notManual plain".split()
        )
    )


def test_the_card_offers_close_anyway_only_after_a_done_the_check_refused():
    page = _page_text()
    assert (
        't.manual_task ? ["attempted", "no-check"].includes(d.verdict?.task) : !isOn'
        in page
    )
    assert '"Close anyway" : "Done & close issue"' in page
    # the tier chip is replaced by the do/* chips only when the task has them
    assert "function tierChips" in page and "dos.length ? dos.map" in page
    # a bulk accept needs a second tap and sends only the answers the set allows
    assert (
        "Tap again to accept" in page and "list.filter(t => bulkAcceptable(t)" in page
    )


def test_the_receiver_logs_each_answer_beside_the_recommendation_and_its_two_words():
    ref = (
        board.board_dir().parent / "skills/openloops-phone-board/references/receiver.md"
    ).read_text(encoding="utf-8")
    assert "result.answered = {recommended, confidence, impact, answer}" in ref
    assert "never from the event" in ref


def test_a_processed_receipt_renders_its_label_not_a_reference_error():
    """`receipt()` read `verdict` before declaring it, so every card whose newest receipt
    was processed (`posted`, `recorded`, `failed`...) threw and the list stopped rendering
    (#180). Run the function itself, with its neighbours stubbed."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed: the behaviour check needs it")
    page = _page_text()
    fn = page[page.index("function receipt(taskId)") : page.index("function score(t)")]
    consts = "\n".join(
        line
        for line in page.splitlines()
        if line.startswith(("const RECEIPT", "const FINAL"))
    )
    script = (
        consts
        + "\nconst server = {receipts: {e1: {status: 'posted', result: {task: 'attempted'}},"
        + " e2: {status: 'recorded'}}};"
        + "\nconst evsOf = {a: [{id: 'e1', action: 'done'}], b: [{id: 'e2', action: 'skip'}]};"
        + "\nconst eventsByTask = () => evsOf;"
        + "\nconst receiverState = () => ({down: false, seen: ''});"
        + "\nconst verdictLabel = v => 'verdict:' + v.task;"
        + "\nconst el = (tag, attrs, text) => ({tag, cls: attrs.class, text});"
        + "\n"
        + fn
        + "\nconsole.log(JSON.stringify([receipt('a'), receipt('b')]));"
    )
    res = subprocess.run([node, "-e", script], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    with_verdict, plain = json.loads(res.stdout)
    assert with_verdict["text"].startswith("verdict:attempted")
    assert "failed" in with_verdict["cls"]
    assert plain["text"].startswith("Recorded")


def test_the_links_menu_opens_when_the_width_crosses_the_breakpoint():
    """A page loaded narrow and then widened (a phone turned to landscape) must not leave
    a closed menu whose button is hidden: the script listens for the media query's change."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed: the behaviour check needs it")
    script = board._LINKS_SCRIPT.removeprefix("<script>").removesuffix("</script>")
    harness = (
        "let listener = null, wide = false;"
        "const d = {open: false};"
        "const nav = {querySelector: s => s === 'details' ? d : null, querySelectorAll: () => []};"
        "global.document = {querySelector: () => nav};"
        "global.location = {origin: 'x', pathname: '/'};"
        "global.matchMedia = () => ({get matches() { return wide }, addEventListener: (t, f) => listener = f});"
        + script
        + ";const out = {before: d.open}; wide = true; listener({matches: true}); out.after = d.open;"
        "console.log(JSON.stringify(out))"
    )
    res = subprocess.run(
        [node, "-e", harness], capture_output=True, text=True, check=True
    )
    assert json.loads(res.stdout) == {"before": False, "after": True}


def test_unchanged_runs_record_the_dates_so_a_board_without_them_starts_noticing(
    tmp_path,
):
    _seeded(tmp_path)
    state_path = tmp_path / "refresh.json"
    one = {**_item(1), "updated": "2026-12-03"}
    refresh.refresh_board(tmp_path, gather=_sweep(one))
    state = json.loads(state_path.read_text())
    state.pop("seen_updated", None)  # a board from before this was recorded
    state_path.write_text(json.dumps(state))
    assert refresh.refresh_board(tmp_path, gather=_sweep(one))["status"] == "unchanged"
    assert json.loads(state_path.read_text())["seen_updated"] == {"a/b#1": "2026-12-03"}
    moved = {**one, "updated": "2026-12-04"}
    assert refresh.refresh_board(tmp_path, gather=_sweep(moved))["reenrich"] == 1


def test_status_is_not_published_when_the_destination_moved(tmp_path):
    work = tmp_path
    (work / "board").mkdir()
    (work / "board" / "tasks.json").write_text("[]")
    digest = refresh._board_digest(work / "board")
    state = {
        "last_published": digest,
        "last_published_to": "old:/d",
        "publish_to": "new:/d",
    }
    (work / "refresh.json").write_text(json.dumps(state))
    row = refresh.refresh_status(work, job_status=lambda **kw: {"installed": False})
    assert row["published"] is False
    state["last_published_to"] = "new:/d"
    (work / "refresh.json").write_text(json.dumps(state))
    row = refresh.refresh_status(work, job_status=lambda **kw: {"installed": False})
    assert row["published"] is True


def test_a_remote_home_relative_destination_is_not_quoted_into_a_literal_tilde(
    monkeypatch, tmp_path
):
    ran = []
    monkeypatch.setattr(refresh.subprocess, "run", lambda args, **kw: ran.append(args))
    refresh.dir_publisher("tw:~/board")(tmp_path)
    assert "'~" not in " ".join(map(str, ran))
    assert ran[1][-1].startswith("tw:board/.board-incoming-")
    refresh.dir_publisher("tw:~")(tmp_path)
    assert ran[-2][-1].startswith("tw:./.board-incoming-")
    refresh.dir_publisher("tw:/")(tmp_path)
    assert ran[-2][-1].startswith("tw:/.board-incoming-")
    uniq = {a[-1] for a in ran if a[0] == "scp"}
    assert len(uniq) == 3  # each run stages in its own folder


def test_every_task_card_has_a_copy_reference_button_and_held_steps_show():
    page = (board.board_dir() / "index.html").read_text(encoding="utf-8")
    assert '"Copy reference"' in page and "t.ref" in page
    assert "Needs your yes by name" in page and "pl.held" in page


def test_a_task_carries_a_two_line_reference():
    from openloops.tasks import Task

    t = Task.from_mapping(
        {"url": "https://github.com/a/b/issues/3", "title": "Renew\nthe cert " * 40}
    )
    what, where = t.ref.split("\n")
    assert where == "https://github.com/a/b/issues/3" and len(what) <= 120
    assert Task.from_mapping({"id": "x"}).ref == "x"


def test_a_new_check_reaches_a_card_already_on_the_board():
    """A kept card takes its newest check from the sweep, and that counts as an update (#273)."""
    from openloops.board_refresh import merge_refresh

    live = [{"id": "a/b#1", "title": "T", "manual_task": True}]
    seen = [{**live[0], "checked_at": "2026-12-07T10:00:00+00:00", "verdict": "done"}]
    records, _, plan = merge_refresh(live, seen)
    assert (records[0]["checked_at"], records[0]["verdict"]) == (
        "2026-12-07T10:00:00+00:00",
        "done",
    )
    assert plan.updated == ("a/b#1",)
