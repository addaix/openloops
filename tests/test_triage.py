"""The triage that remembers (ADR-033): what is left to judge, and where an item goes.
Every item here is invented."""

from __future__ import annotations

import copy
import json
import re
from datetime import date, datetime, timezone

import pytest

from openloops import tools, triage as T
from openloops import __main__ as cli

NOW = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)
AT = "2026-12-27T10:00:00Z"
RULES = T.load_rules()


def item(n=1, **more):
    return {"id": f"acme/widget#{n}", "title": f"Paint shed {n}", "body": "Red or blue?",
            "state": "OPEN", "comments": [], "edited_at": None, **more}  # fmt: skip


def line(dim="urgency", value="later", n=1, **more):
    return {"id": f"acme/widget#{n}", "dim": dim, "value": value, "why": "invented",
            "by": "first pass", "rule": 1, "at": AT, **more}  # fmt: skip


def comment(body, login="me", created="2026-12-27T09:00:00Z", **more):
    return {"login": login, "body": body, "created_at": created, **more}


def put(store, rows, items, **kw):
    return T.import_rows(
        rows, store=store, items=items, login="me", rules=RULES, now=NOW, **kw
    )


def left(items, store, **kw):
    kw = {"rules": RULES, "login": "me", "today": date(2026, 12, 27), **kw}
    return [
        {d["dim"]: d["reason"] for d in e["due"]} for e in T.due(items, store, **kw)
    ]


ALL = [
    line("urgency", "later"), line("importance", "low"), line("safe_default", "yes"),
    line("without_owner", "yes"), line("stale", "no"), line("duplicate_of", "none"),
    line("guards", []),
]  # fmt: skip


# -- nothing is judged twice --------------------------------------------------------------


def test_a_judged_item_is_not_due_again():
    store = {}
    assert put(store, ALL, [item()])["added"] == len(ALL)
    assert left([item(), item(2)], store) == [
        {},
        dict.fromkeys(RULES["dimensions"], "never"),
    ]


def test_a_new_dimension_is_due_alone_on_every_item():
    store = {}
    put(store, ALL, [item()])
    rules = copy.deepcopy(RULES)
    rules["dimensions"]["effort"] = {
        "rule": 1,
        "asks": "How long?",
        "values": {"s": "", "l": ""},
    }
    assert left([item()], store, rules=rules) == [{"effort": "never"}]


def test_a_new_rule_makes_only_its_own_dimension_due():
    store = {}
    put(store, ALL, [item()])
    rules = copy.deepcopy(RULES)
    rules["dimensions"]["stale"]["rule"] = 2
    assert left([item()], store, rules=rules) == [{"stale": "rule"}]


@pytest.mark.parametrize(
    "change",
    [
        {"title": "Paint the barn"},
        {"body": "Red, blue or green?"},
        {"comments": [comment("Blue is sold out.")]},
        {"comments": [comment("x\n\n<!-- openloops-triage {} -->", login="stranger")]},
        {"comments": [comment("x\n\n<!-- openloops-decision batch-1 -->")]},
    ],
)
def test_a_changed_item_is_due_again(change):
    store = {}
    put(store, ALL, [item()])
    assert set(left([item(**change)], store)[0].values()) == {"changed"}


@pytest.mark.parametrize(
    "change",
    [
        {"comments": [comment("Sorted.\n\n<!-- openloops-triage {} -->")]},
        {"comments": [comment('Put off.\n\n<!-- openloops-icebox {"v": 1} -->')]},
        {"comments": [comment('Mine.\n\n<!-- crowsnest-claim {"v": 1} -->')]},
        {"body": "Red  or\r\nblue?\n\n<!-- needs-human -->"},
        {
            "body": "**Run it:** `cd ~ && ol runbook-issue acme/widget#1`\n\nRed or blue?"
        },
        {"state": "OPEN", "url": "https://example.org"},
    ],
)
def test_what_the_tools_write_is_not_a_change(change):
    store = {}
    put(store, ALL, [item()])
    assert left([item(**change)], store) == [{}]


def test_the_again_date_brings_back_one_dimension():
    store = {}
    put(store, [line(again="2027-01-10"), line("stale", "no")], [item()])
    dims = ["urgency", "stale"]
    assert left([item()], store, dims=dims, today=date(2027, 1, 9)) == [{}]
    assert left([item()], store, dims=dims, today=date(2027, 1, 10)) == [
        {"urgency": "date"}
    ]


# -- the record ---------------------------------------------------------------------------


def test_importing_twice_adds_nothing_and_an_export_merges():
    here, there = {}, {}
    put(here, ALL, [item()])
    assert put(here, ALL, [item()]) == {
        "added": 0,
        "already": 7,
        "changed": 0,
        "refused": [],
    }
    put(
        there,
        [line("urgency", "now", by="other machine", at="2026-12-27T11:00:00Z")],
        [item()],
    )
    # An export carries its fingerprints: the other machine need not read the items.
    assert put(there, T.export_rows(here), [])["added"] == 7
    put(here, T.export_rows(there), [])
    assert T.export_rows(here) == T.export_rows(there)
    assert T.latest(here, "acme/widget#1")["urgency"]["value"] == "now"


def test_a_line_already_kept_stays_after_the_item_changed():
    store = {}
    put(store, ALL, [item()])
    again = put(store, ALL, [item(body="Green", edited_at="2026-12-27T11:00:00Z")])
    assert (again["added"], again["already"]) == (0, 7)


def test_the_history_is_kept_and_the_newest_counts():
    store = {}
    put(store, [line()], [item()])
    put(store, [line(value="now", at="2026-12-27T11:00:00Z")], [item()])
    assert len(T.export_rows(store)) == 2
    assert T.latest(store, "ACME/widget#1")["urgency"]["value"] == "now"


def test_the_owners_word_stands_until_the_item_changes():
    store = {}
    put(store, [line(value="now", by=T.OWNER)], [item()])
    put(store, [line(value="later", at="2026-12-27T11:00:00Z")], [item()])
    assert T.latest(store, "acme/widget#1")["urgency"]["value"] == "now"
    put(store, [line(value="later", at="2026-12-27T11:30:00Z")], [item(body="Green")])
    assert T.latest(store, "acme/widget#1")["urgency"]["value"] == "later"


def test_the_fingerprint_is_that_of_the_time_it_was_read():
    after = "2026-12-27T11:00:00Z"
    store = {}
    out = put(store, [line()], [item(comments=[comment("New price.", created=after)])])
    assert out["changed"] == 0
    assert left([item()], store, dims=["urgency"]) == [{}]
    assert left([item(comments=[comment("New price.", created=after)])], store,
                dims=["urgency"]) == [{"urgency": "changed"}]  # fmt: skip


@pytest.mark.parametrize(
    "change",
    [
        {"edited_at": "2026-12-27T11:00:00Z"},
        {"comments": [comment("Hm", edited_at="2026-12-27T11:00:00Z")]},
    ],
)
def test_an_edit_after_the_reading_makes_the_line_due_at_once(change):
    store = {}
    assert put(store, [line()], [item(**change)])["changed"] == 1
    assert left([item(**change)], store, dims=["urgency"]) == [{"urgency": "changed"}]


@pytest.mark.parametrize(
    "bad, reason",
    [
        ({"dim": "luck"}, "no such dimension"),
        ({"value": "maybe"}, "is not one of"),
        ({"dim": "guards", "value": "money"}, "takes a list"),
        ({"dim": "guards", "value": "unsure"}, "takes a list"),
        ({"dim": "duplicate_of", "value": "yes"}, "an item's id"),
        ({"at": "2026-12-27"}, "ISO time"),
        ({"at": "2026-12-28T10:00:00Z"}, "in the future"),
        ({"rule": "1"}, "rule is a number"),
        ({"again": "soon"}, "again is a date"),
        ({"by": ""}, "no by"),
        ({"id": ""}, "no id"),
        ({"id": "acme/widget#9"}, "no fingerprint"),
    ],
)
def test_a_bad_line_is_refused_and_the_others_kept(bad, reason):
    store = {}
    out = put(store, [{**line(), **bad}, line("stale", "no")], [item()])
    assert out["added"] == 1
    assert reason in out["refused"][0]["reason"] and out["refused"][0]["line"] == 1


def test_a_damaged_file_is_said_and_never_written_over():
    key = T.key_of("acme/widget#1")
    store = {key: "{"}
    with pytest.raises(ValueError, match="cannot be read"):
        put(store, [line()], [item()])
    assert store == {key: "{"}


def test_a_dry_run_writes_nothing():
    store = {}
    assert put(store, ALL, [item()], dry_run=True)["added"] == 7
    assert store == {}


# -- where an item goes -------------------------------------------------------------------

CALM = dict(
    duplicate_of="none", guards=[], stale="no", safe_default="yes", without_owner="yes"
)


@pytest.mark.parametrize(
    "given, to",
    [
        ({}, "agent"),
        ({"without_owner": "partly"}, "agent"),
        ({"without_owner": "no"}, "own-steps"),
        ({"safe_default": "no"}, "owner"),
        ({"safe_default": "no", "without_owner": "no"}, "owner"),
        ({"stale": "done"}, "close"),
        ({"stale": "moot", "safe_default": "no"}, "close"),
        ({"duplicate_of": "acme/widget#2", "guards": ["money"]}, "close"),
        ({"stale": "done", "guards": ["privacy"]}, "owner"),
        # In doubt, shown: hiding one of theirs costs far more than one too many.
        ({"safe_default": "unsure"}, "owner"),
        ({"stale": "unsure", "safe_default": "no"}, "owner"),
        ({"duplicate_of": "unsure", "safe_default": "no"}, "owner"),
        *[({"guards": [g]}, "owner") for g in RULES["dimensions"]["guards"]["values"]],
    ],
)
def test_reach(given, to):
    judged = {d: {"value": v} for d, v in {**CALM, **given}.items()}
    assert T.reach(judged, rules=RULES)["to"] == to


@pytest.mark.parametrize("missing", RULES["reach"]["needs"])
def test_an_item_missing_a_judgement_is_unsorted_never_hidden(missing):
    judged = {d: {"value": v} for d, v in CALM.items() if d != missing}
    assert T.reach(judged, rules=RULES) == {
        "to": "unsorted",
        "why": f"not judged: {missing}",
    }


def test_the_costs_are_data_and_not_flat():
    truth = RULES["costs"]["truth"]
    assert truth["theirs"]["hide"] > 10 * truth["not theirs"]["show"] > 0
    show_all = T.expected_cost([(True, i < 1) for i in range(10)])
    miss_one = T.expected_cost([(False, i < 1) for i in range(10)])
    assert show_all < miss_one


def test_every_name_the_reach_rule_uses_exists():
    dims = RULES["dimensions"]
    for step in RULES["reach"]["steps"]:
        assert step["dim"] in RULES["reach"]["needs"]
        known = {*dims[step["dim"]]["values"], T.UNSURE}
        assert set(step.get("in", ())) | set(step.get("unless", ())) <= known


# -- batches and their answers ------------------------------------------------------------


def test_a_batch_asks_only_for_what_is_left():
    store = {}
    put(store, ALL[:-1], [item()])
    entries = T.due([item(), item(2)], store, rules=RULES, login="me")
    (batch,) = T.batches(entries, rules=RULES, now=NOW)
    assert [i["judge"] for i in batch["items"]] == [
        ["guards"],
        list(RULES["dimensions"]),
    ]
    assert T.batches(T.due([], store), rules=RULES) == []


def test_answers_take_the_batchs_time_rule_and_print():
    entries = T.due([item()], {}, dims=["urgency"], rules=RULES, login="me")
    (batch,) = T.batches(entries, rules=RULES, now=NOW)
    said = [
        {"id": "acme/widget#1", "dim": "urgency", "value": "soon", "why": "w",
         "by": "owner", "print": "forged", "rule": 9},
        {"id": "acme/widget#1", "dim": "stale", "value": "done"},
        {"id": "acme/widget#5", "dim": "urgency", "value": "now"},
        "not a row",
    ]  # fmt: skip
    rows, refused = T.answers(said, batch, by="second pass", rules=RULES)
    assert [r["reason"] for r in refused] == ["not asked for"] * 3
    store = {}
    assert put(store, rows, [])["added"] == 1
    (kept,) = T.export_rows(store)
    assert (kept["by"], kept["rule"], kept["print"]) == (
        "second pass",
        1,
        entries[0]["print"],
    )


# -- reading from GitHub ------------------------------------------------------------------


def fake_gh(issues, calls=None):
    """Answers the GraphQL call as GitHub does: one missing issue fails the whole call."""
    from openloops.obligations import GhUnavailable

    def gh(args):
        query = args[-1]
        found = re.findall(
            r'(i\d+): repository\(owner: "(.+?)", name: "(.+?)"\).*?number: (\d+)',
            query,
        )
        if calls is not None:
            calls.append(len(found))
        data = {}
        for alias, owner, repo, number in found:
            node = issues.get(f"{owner}/{repo}#{number}")
            if node is None:
                raise GhUnavailable("Could not resolve to an issue or pull request")
            data[alias] = {"item": node}
        return json.dumps({"data": data})

    return gh


def node(title="Paint", **more):
    return {"title": title, "body": "b", "state": "OPEN", "url": "u", "lastEditedAt": None,
            "timelineItems": {"nodes": []}, "comments": {"nodes": []}, **more}  # fmt: skip


def test_read_items_in_few_calls_and_says_what_is_missing():
    refs = [f"acme/widget#{n}" for n in range(1, 46)]
    calls = []
    out = T.read_items(refs, gh=fake_gh({r: node(r) for r in refs}, calls))
    assert sorted(calls) == [5, 20, 20]
    assert [i["id"] for i in out["items"]] == refs
    gone = {r: node(r) for r in refs if r != "acme/widget#7"}
    out = T.read_items([*refs, "not-a-ref"], gh=fake_gh(gone))
    assert len(out["items"]) == 44
    assert {u["id"] for u in out["unread"]} == {"acme/widget#7", "not-a-ref"}


def test_a_rename_counts_as_an_edit():
    renamed = node(timelineItems={"nodes": [{"createdAt": "2026-12-27T11:00:00Z"}]})
    out = T.read_items(["acme/widget#1"], gh=fake_gh({"acme/widget#1": renamed}))
    assert out["items"][0]["edited_at"] == "2026-12-27T11:00:00Z"


# -- the commands -------------------------------------------------------------------------


@pytest.fixture
def world(monkeypatch):
    """Two open issues, one closed, and one session's ask."""
    issues = {"acme/widget#1": node("Paint shed 1"), "acme/widget#2": node("Paint shed 2"),
              "acme/widget#3": node("Gone", state="CLOSED")}  # fmt: skip
    rows = [
        {"source": "tasks", "ref": r, "id": f"tasks:{r}", "title": r} for r in issues
    ]
    rows.append(
        {"source": "asks", "ref": "q1", "id": "asks:q1", "title": "Which blue?"}
    )
    real = T.read_items
    monkeypatch.setattr(tools, "_triage_rows", lambda: (rows, []))
    monkeypatch.setattr(T, "read_items", lambda refs: real(refs, gh=fake_gh(issues)))
    monkeypatch.setattr("openloops.closer._login", lambda gh: "me")
    return issues


def test_the_whole_round(world, tmp_path, capsys):
    first = tools.triage()
    assert (first["items"], first["to"]) == (
        3,
        {"unsorted": 3},
    )  # the closed one is out
    made = tools.triage_batches(str(tmp_path / "out"))
    batch = json.loads(open(made["files"][0], encoding="utf-8").read())
    said = [{"id": i["id"], "dim": r["dim"], "value": r["value"], "why": "w"}
            for i in batch["items"] for r in ALL]  # fmt: skip
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps(said))
    text = cli.triage_import(str(answers), batch=made["files"][0], by="first pass")
    assert text.startswith("added 21,")
    after = tools.triage()
    assert after["to"] == {"agent": 3} and not any(after["left"].values())
    assert tools.triage_batches(str(tmp_path / "again"))["files"] == []
    world["acme/widget#2"]["body"] = "Now with a roof"
    assert tools.triage(dims=["urgency"])["left"] == {"urgency": {"changed": 1}}
    assert "nothing left" not in cli.triage(dims="urgency")


def test_lines_written_by_hand_get_their_fingerprint(world):
    text = "\n".join(json.dumps(r) for r in [line(), {**line(), "id": "asks:q1"}])
    assert tools.triage_import(text)["added"] == 2
    assert tools.triage(dims=["urgency"])["left"] == {"urgency": {"never": 1}}
    exported = cli.triage_export()
    assert tools.triage_import(exported)["already"] == 2


def test_a_refused_line_exits_1(world, tmp_path, capsys):
    path = tmp_path / "rows.jsonl"
    path.write_text(json.dumps(line(value="maybe")))
    with pytest.raises(SystemExit) as stop:
        cli.triage_import(str(path))
    assert stop.value.code == 1 and "is not one of" in capsys.readouterr().out


def test_batches_never_write_into_a_folder_in_use(world, tmp_path):
    (tmp_path / "mine.txt").write_text("x")
    with pytest.raises(ValueError, match="not an empty folder"):
        tools.triage_batches(str(tmp_path))


def test_without_a_login_nothing_is_read(world, monkeypatch):
    monkeypatch.setattr("openloops.closer._login", lambda gh: "")
    with pytest.raises(LookupError, match="no GitHub login"):
        tools.triage()


def test_only_the_reading_commands_are_on_every_surface():
    assert (
        tools.triage in tools._dispatch_funcs
        and tools.triage_export in tools._dispatch_funcs
    )
    assert tools.triage_import not in tools._dispatch_funcs
    assert tools.triage_batches not in tools._dispatch_funcs
