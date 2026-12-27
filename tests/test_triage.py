"""The triage that remembers (ADR-033): what is left to judge, and where an item goes.
Every item here is invented."""

from __future__ import annotations

import copy
import hashlib
import itertools
import json
import re
from datetime import date, datetime, timezone

import pytest

from openloops import tools, triage as T, triage_items
from openloops import __main__ as cli
from openloops.obligations import run_line_text
from openloops.stakes import expected_cost

NOW = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)
AT = "2026-12-27T10:00:00Z"
RULES = T.load_rules()
PRINTS = ["1-766caa663e10", "1-1ffb905c7e13", "1-0786b1550935"]
DIGESTS = {
    "urgency": (1, "ceff5d81"),
    "importance": (1, "70c7bc07"),
    "safe_default": (1, "c267356e"),
    "without_owner": (1, "869ddd04"),
    "stale": (1, "eef06048"),
    "duplicate_of": (1, "42f05b81"),
    "guards": (1, "84f84e71"),
}


def item(n=1, **more):
    return {"id": f"acme/widget#{n}", "title": f"Paint shed {n}", "body": "Red or blue?",
            "state": "OPEN", "comments": [], "edited_at": None, **more}  # fmt: skip


def line(dim="urgency", value="later", n=1, **more):
    return {"id": f"acme/widget#{n}", "dim": dim, "value": value, "why": "invented",
            "by": "first pass", "rule": 1, "at": AT, **more}  # fmt: skip


def comment(body, login="me", created="2026-12-27T09:00:00Z", **more):
    return {"login": login, "body": body, "created_at": created, **more}


def put(store, rows, items, **kw):
    return T.import_rows(rows, store=store, items=items, login="me", rules=RULES, now=NOW, **kw)


def exported(store):
    rows, problems = T.export_rows(store)
    assert problems == []
    return rows


def left(items, store, **kw):
    kw = {"rules": RULES, "login": "me", "today": date(2026, 12, 27), **kw}
    return [{d["dim"]: d["reason"] for d in e["due"]} for e in T.due(items, store, **kw)]


CHECKED = (
    'Checked: x\n\n<!-- openloops-check {{"v": 1, "verdict": "{}",'
    ' "at": "2026-12-27T09:00:00+00:00", "n": "0"}} -->'
)

ALL = [
    line("urgency", "later"), line("importance", "low"), line("safe_default", "yes"),
    line("without_owner", "yes"), line("stale", "no"), line("duplicate_of", "none"),
    line("guards", []),
]  # fmt: skip


# -- nothing is judged twice --------------------------------------------------------------


def test_a_judged_item_is_not_due_again():
    store = {}
    assert put(store, ALL, [item()])["added"] == len(ALL)
    assert left([item(), item(2)], store) == [{}, dict.fromkeys(RULES["dimensions"], "never")]


def test_a_new_dimension_is_due_alone_on_every_item():
    store = {}
    put(store, ALL, [item()])
    rules = copy.deepcopy(RULES)
    rules["dimensions"]["effort"] = {"rule": 1, "asks": "How long?", "values": {"s": "", "l": ""}}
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
        {"comments": [comment(CHECKED.format("done"))]},
        # Text that only looks like a tool's: GitHub shows it, or a person wrote it.
        {"body": "Red or blue?\n\n```\n<!-- openloops-price 9000 -->\n```"},
        {"body": "Red or `<!--` green `-->` blue?"},
        {"body": "Red or blue?\n\n<!-- ask me first -->"},
        {"body": f"{run_line_text('acme/widget#2')}\n\nRed or blue?"},
        {"body": run_line_text("acme/widget#1").replace(":**", ":** (it wipes the shed)", 1)
         + "\n\nRed or blue?"},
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
        {"comments": [comment(CHECKED.format("still-needed"))]},
        {"comments": [comment('Mine.\n\n<!-- crowsnest-claim {"v": 1} -->')]},
        {"body": "Red  or\r\nblue?\n\n<!-- needs-human -->"},
        {"body": f"{run_line_text('acme/widget#1')}\n\nRed or blue?"},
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
    assert left([item()], store, dims=dims, today=date(2027, 1, 10)) == [{"urgency": "date"}]


# -- the record ---------------------------------------------------------------------------


def test_importing_twice_adds_nothing_and_an_export_merges():
    here, there = {}, {}
    put(here, ALL, [item()])
    assert put(here, ALL, [item()]) == {"added": 0, "already": 7, "changed": 0, "refused": []}
    put(there, [line("urgency", "now", by="other machine", at="2026-12-27T11:00:00Z")], [item()])
    # An export carries its fingerprints: the other machine need not read the items.
    assert put(there, exported(here), [])["added"] == 7
    put(here, exported(there), [])
    assert exported(here) == exported(there)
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
    assert len(exported(store)) == 2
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
        ({"dim": "duplicate_of", "value": "see:above"}, "an item's id"),
        ({"dim": "duplicate_of", "value": "tasks:Acme/widget#1"}, "duplicate of itself"),
        ({"why": "the key is ghp_" + "a" * 36}, "holds a credential"),
        ({"detail": "token ghp_" + "a" * 36}, "holds a credential"),
        ({"at": "2026-12-27"}, "ISO time"),
        ({"at": "2026-12-28T10:00:00Z"}, "in the future"),
        ({"rule": "1"}, "rule is a number"),
        ({"again": "soon"}, "again is a date"),
        ({"by": ""}, "no by"),
        ({"id": ""}, "no item is called"),
        ({"id": "acme/widget#9"}, "no fingerprint"),
    ],
)
def test_a_bad_line_is_refused_and_the_others_kept(bad, reason):
    store = {}
    out = put(store, [{**line(), **bad}, line("stale", "no")], [item()])
    assert out["added"] == 1
    assert reason in out["refused"][0]["reason"] and out["refused"][0]["line"] == 1


def test_a_damaged_file_stops_only_its_own_item():
    key = T.key_of("acme/widget#1")
    store = {key: "{"}
    out = put(store, [line(), line(n=2)], [item(), item(2)])
    assert out["added"] == 1 and "cannot be read" in out["refused"][0]["reason"]
    assert store[key] == "{"  # never written over
    first, second = T.sort_out(T.due([item(), item(2)], store, rules=RULES, login="me"))
    assert (first["to"], first["due"]) == ("unsorted", []) and "cannot be read" in first["why"]
    assert second["problem"] == ""
    rows, problems = T.export_rows(store)
    assert len(rows) == 1 and len(problems) == 1


def test_two_machines_agree_whatever_the_order():
    """Every answer to a batch has the batch's time, so ties are the ordinary case."""
    rows = [line(value=v, by=b) for v, b in [("later", "one"), ("now", "two"), ("soon", "six")]]
    seen = set()
    for order in itertools.permutations(rows):
        store = {}
        for row in order:
            put(store, [row], [item()])
        seen.add(T.latest(store, "acme/widget#1")["urgency"]["value"])
    assert len(seen) == 1


def test_a_line_read_as_changed_takes_the_print_another_machine_has():
    late = item(edited_at="2026-12-27T11:00:00Z")
    good, poor = {}, {}
    put(good, [line()], [item()])
    put(poor, [line()], [late])
    assert left([item()], poor, dims=["urgency"]) == [{"urgency": "changed"}]
    put(poor, exported(good), [])
    put(good, exported(poor), [])
    assert left([item()], poor, dims=["urgency"]) == left([item()], good, dims=["urgency"]) == [{}]


def test_the_owners_word_gives_way_when_its_date_or_rule_is_past():
    rules = copy.deepcopy(RULES)
    rules["dimensions"]["urgency"]["rule"] = 2
    for old, new, rules_now in [
        ({"again": "2026-12-27"}, {}, RULES),
        ({}, {"rule": 2}, rules),
    ]:
        store = {}
        put(store, [line(value="now", by=T.OWNER, at="2026-12-26T10:00:00Z", **old)], [item()])
        assert left([item()], store, dims=["urgency"], rules=rules_now) != [{}]
        T.import_rows([line(value="later", **new)], store=store, items=[item()], login="me",
                      rules=rules_now, now=NOW)  # fmt: skip
        assert left([item()], store, dims=["urgency"], rules=rules_now) == [{}]


def test_history_by_another_rule_merges_and_is_due():
    store = {}
    rows = [line("urgency", "asap", rule=7, print="1-abc"), line("mood", "good", print="1-abc")]
    assert put(store, rows, [])["added"] == 2
    assert put({}, [{**r, "print": ""} for r in rows], [item()])["added"] == 0
    assert set(left([item()], store)[0]) == set(RULES["dimensions"])


def test_what_else_a_record_holds_is_kept():
    store = {}
    put(store, [line()], [item()])
    key = T.key_of("acme/widget#1")
    store[key] = json.dumps({**json.loads(store[key]), "seen": {"print": "1-x"}})
    put(store, [line("stale", "no")], [item()])
    assert json.loads(store[key])["seen"] == {"print": "1-x"}


@pytest.mark.parametrize("name", ["tasks:acme/widget#1", "ACME/widget#1",
                                  "https://github.com/acme/widget/issues/1#issuecomment-5"])  # fmt: skip
def test_one_item_has_one_record_however_it_is_named(name):
    store = {}
    put(store, [{**line(), "id": name}], [item()])
    assert list(store) == [T.key_of("acme/widget#1")]


def test_a_home_path_does_not_reach_the_record():
    store = {}
    path = "/" + "Users/someone/notes.md"
    put(store, [line(why=f"see {path}")], [item()])
    assert path not in json.dumps(exported(store))


def test_the_fingerprints_and_the_rules_change_only_on_purpose():
    """Another print makes every judgement ever kept due again: raise PRINT_SCHEME, and say so.
    Another wording of a dimension asks another question: raise its rule number."""
    prints = [T.fingerprint(i, login="me") for i in (
        {"title": "T"},
        item(comments=[comment("one"), comment("Sorted.\n\n<!-- openloops-triage {} -->")]),
        item(body=f"{run_line_text('acme/widget#1')}\n\nRed\n\n<!-- needs-human -->"),
    )]  # fmt: skip
    assert prints == PRINTS
    digests = {
        name: (d["rule"], hashlib.sha256(json.dumps({**d, "rule": 0}).encode()).hexdigest()[:8])
        for name, d in RULES["dimensions"].items()
    }
    assert digests == DIGESTS


def test_a_dry_run_writes_nothing():
    store = {}
    assert put(store, ALL, [item()], dry_run=True)["added"] == 7
    assert store == {}


# -- where an item goes -------------------------------------------------------------------

CALM = dict(duplicate_of="none", guards=[], stale="no", safe_default="yes", without_owner="yes")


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
        ({"stale": "done", "guards": ["privacy"]}, "owner"),
        # In doubt, shown: hiding one of theirs costs far more than one too many.
        ({"safe_default": "unsure"}, "owner"),
        ({"stale": "unsure"}, "owner"),
        ({"duplicate_of": "unsure"}, "owner"),
        ({"without_owner": "unsure"}, "owner"),
        *[({"guards": [g]}, "owner") for g in RULES["dimensions"]["guards"]["values"]],
    ],
)
def test_reach(given, to):
    judged = {d: {"value": v} for d, v in {**CALM, **given}.items()}
    assert T.reach(judged, rules=RULES)["to"] == to


@pytest.mark.parametrize("missing", RULES["reach"]["needs"])
def test_an_item_missing_a_judgement_is_unsorted_never_hidden(missing):
    judged = {d: {"value": v} for d, v in CALM.items() if d != missing}
    assert T.reach(judged, rules=RULES) == {"to": "unsorted", "why": f"not judged: {missing}"}


def judged_as(*given):
    """Items 1, 2... each calm but for what is given, sorted out together."""
    store, items = {}, [item(n) for n in range(1, len(given) + 1)]
    for n, more in enumerate(given, start=1):
        put(store, [line(d, v, n) for d, v in {"urgency": "later", "importance": "low",
                                               **CALM, **more}.items()], items)  # fmt: skip
    return [e["to"] for e in T.sort_out(T.due(items, store, rules=RULES, login="me"))]


def test_an_answered_ask_is_closed_whatever_it_was_about():
    def goes(ident, **more):
        judged = {d: {"id": ident, "value": v} for d, v in {**CALM, **more}.items()}
        return T.reach(judged, rules=RULES)["to"]

    assert goes("asks:q1", stale="done", guards=["security"]) == "close"
    assert goes("asks:q1", stale="moot", guards=["security"]) == "owner"
    assert goes("asks:q1", guards=["security"]) == "owner"
    assert goes("acme/widget#1", stale="done", guards=["security"]) == "owner"


def test_a_duplicate_is_closed_only_when_the_other_one_stays():
    def twin(n, **more):
        return {"duplicate_of": f"acme/widget#{n}", **more}

    assert judged_as(twin(2), {}) == ["close", "agent"]
    # Each says the other is the one to keep: both would be gone.
    assert judged_as(twin(2, guards=["money"]), twin(1)) == ["owner", "owner"]
    assert judged_as(twin(2), {"stale": "done"}) == ["owner", "close"]
    assert judged_as(twin(9)) == ["owner"]  # not on the list
    # What only the person may settle must still reach them through the one that is kept.
    assert judged_as(twin(2, guards=["money"]), {}) == ["owner", "agent"]
    assert judged_as(twin(2, guards=["money"]), {"guards": ["money"]}) == ["close", "owner"]


def test_the_costs_are_data_and_not_flat():
    matrix = RULES["costs"]["matrix"]
    assert matrix["theirs"]["hide"] > 10 * matrix["not theirs"]["show"] > 0
    truth = ["theirs"] + ["not theirs"] * 9
    show_all = expected_cost([(t, "show") for t in truth], matrix=matrix)
    miss_one = expected_cost([(t, "hide") for t in truth], matrix=matrix)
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
    assert [i["judge"] for i in batch["items"]] == [["guards"], list(RULES["dimensions"])]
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
    rows, refused = T.answers(said, batch, by="second pass", model="m-1")
    assert [r["reason"] for r in refused] == ["not asked for"] * 3
    store = {}
    assert put(store, rows, [])["added"] == 1
    (kept,) = exported(store)
    assert (kept["by"], kept["model"], kept["brief"], kept["rule"], kept["print"]) == (
        "second pass", "m-1", RULES["brief"]["version"], 1, entries[0]["print"],
    )  # fmt: skip


@pytest.mark.parametrize("by", ["", "owner", " Owner "])
def test_a_reader_never_speaks_as_the_owner(by):
    (batch,) = T.batches(T.due([item()], {}, rules=RULES), rules=RULES)
    with pytest.raises(ValueError, match="the person's own word"):
        T.answers([], batch, by=by)


def test_a_cut_item_is_not_settled_by_what_was_shown():
    long = item(body="x " * T.MAX_BODY, comments=[comment(str(n)) for n in range(20)])
    (batch,) = T.batches(T.due([long], {}, rules=RULES, login="me"), rules=RULES)
    assert len(batch["items"][0]["cut"]) == 2
    said = [line("guards", []), line("safe_default", "yes"), line("guards", ["money"]),
            line("urgency", "later")]  # fmt: skip
    rows, refused = T.answers(said, batch, by="p")
    assert [r["dim"] for r in refused] == ["guards", "safe_default"]
    rows, refused = T.answers([{**r, "read_whole": True} for r in said], batch, by="p")
    assert refused == [] and len(rows) == 4


def test_a_credential_in_an_item_does_not_reach_a_batch():
    key = "ghp_" + "a" * 36
    leaky = item(title=f"t {key}", body=f"b {key}", comments=[comment(f"c {key}")])
    assert key not in json.dumps(T.batches(T.due([leaky], {}, rules=RULES), rules=RULES))


# -- reading from GitHub ------------------------------------------------------------------


def fake_gh(issues, calls=None, comments=None):
    """Answers as ``gh`` does: one missing issue fails the whole GraphQL call."""

    def gh(args, **kw):
        if args[1] != "graphql":
            return (0, "\n".join(map(json.dumps, comments))) if comments else (1, "HTTP 500")
        found = re.findall(r'(i\d+): repository\(owner: "(.+?)", name: "(.+?)"\).*?number: (\d+)', args[-1])  # fmt: skip
        if calls is not None:
            calls.append(len(found))
        refs = {alias: f"{o}/{r}#{n}" for alias, o, r, n in found}
        if missing := [r for r in refs.values() if r not in issues]:
            return 1, f"gh: Could not resolve to an issue ({missing[0]})"
        return 0, json.dumps({"data": {a: {"issueOrPullRequest": issues[r]} for a, r in refs.items()}})  # fmt: skip

    return gh


def node(title="Paint", **more):
    return {"title": title, "body": "b", "state": "OPEN", "url": "u", "lastEditedAt": None,
            "timelineItems": {"nodes": []}, "comments": {"totalCount": 0, "nodes": []}, **more}  # fmt: skip


def test_issues_are_read_in_few_calls_and_what_is_missing_is_said():
    refs, calls = [f"acme/widget#{n}" for n in range(1, 46)], []
    items, problems = triage_items.from_github(refs, gh=fake_gh({r: node(r) for r in refs}, calls))
    assert sorted(calls) == [5, 20, 20] and problems == []
    assert [i["id"] for i in items] == refs
    some = {r: node(r) for r in refs if r != "acme/widget#7"}
    some["acme/widget#8"]["state"] = "CLOSED"
    items, problems = triage_items.from_github(refs, gh=fake_gh(some))
    assert len(items) == 43
    assert "Could not resolve" in problems[0] and problems[1] == "acme/widget#8: closed"


def test_a_failed_call_leaves_its_issues_unread():
    items, problems = triage_items.from_github(["acme/widget#1"], gh=lambda a: (1, "rate limit"))
    assert (items, problems) == ([], ["acme/widget#1: rate limit"])


def test_a_rename_counts_as_an_edit():
    renamed = node(lastEditedAt="2026-12-27T09:00:00Z",
                   timelineItems={"nodes": [{"createdAt": "2026-12-27T11:00:00Z"}]})  # fmt: skip
    (got,), _ = triage_items.from_github(["acme/widget#1"], gh=fake_gh({"acme/widget#1": renamed}))
    assert got["edited_at"] == "2026-12-27T11:00:00Z"


def test_an_issue_with_many_comments_is_read_whole_or_not_at_all():
    many = {"acme/widget#1": node(comments={"totalCount": 101, "nodes": []})}
    every = [{"login": "me", "body": str(n), "created_at": AT, "edited_at": AT} for n in range(101)]
    (got,), _ = triage_items.from_github(many, gh=fake_gh(many, comments=every))
    assert len(got["comments"]) == 101 and got["comments"][0]["edited_at"] is None
    items, problems = triage_items.from_github(many, gh=fake_gh(many))
    assert items == [] and "comments could not be read" in problems[0]


# -- the commands -------------------------------------------------------------------------


@pytest.fixture
def world(monkeypatch):
    """Two open issues, one closed; an ask about the first issue, a reminder, a capture."""
    issues = {"acme/widget#1": node("Paint shed 1"), "acme/widget#2": node("Paint shed 2"),
              "acme/widget#3": node("Gone", state="CLOSED")}  # fmt: skip
    texts = {"asks": {"q1": "Which blue?"}, "loops": {"l1": '{"due": "2027-01-01"}'},
             "pile": {"pile#5": "buy brushes"}}  # fmt: skip
    rows = {"tasks": [{"ref": r, "title": r} for r in issues],
            "asks": [{"ref": "q1", "title": "Which blue?", "issue": "acme/widget#1"}],
            "loops": [{"ref": "l1", "title": "Order paint"}],
            "pile": [{"ref": "pile#5", "title": "brushes"}]}  # fmt: skip
    sources = {n: (lambda now, n=n: [{"source": n, "id": f"{n}:{r['ref']}", **r} for r in rows[n]])
               for n in rows}  # fmt: skip
    monkeypatch.setattr("openloops.needs_me.default_sources", lambda: sources)
    for name in texts:
        monkeypatch.setitem(triage_items._TEXTS, name, lambda name=name: texts[name])
    monkeypatch.setattr("openloops.closer._gh_cli", fake_gh(issues))
    monkeypatch.setattr("openloops.closer._login", lambda gh: "me")
    return {"issues": issues, "texts": texts}


def test_the_whole_round(world, tmp_path, capsys):
    first = tools.triage()
    # The closed one is out, and the ask about an issue does not stand in for it.
    assert (first["items"], first["to"]) == (5, {"unsorted": 5})
    assert first["problems"] == ["acme/widget#3: closed"]
    made = tools.triage_batches(str(tmp_path / "out"))
    batch = json.loads(open(made["files"][0], encoding="utf-8").read())
    said = [{"id": i["id"], "dim": r["dim"], "value": r["value"], "why": "w"}
            for i in batch["items"] for r in ALL]  # fmt: skip
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps(said))
    text = cli.triage_import(str(answers), batch=made["files"][0], by="first pass")
    assert text.startswith("added 35,")
    after = tools.triage()
    assert after["to"] == {"agent": 5} and not any(after["left"].values())
    assert tools.triage_batches(str(tmp_path / "again"))["files"] == []
    world["issues"]["acme/widget#2"]["body"] = "Now with a roof"
    world["texts"]["pile"]["pile#5"] = "buy brushes, and call the lawyer"
    world["texts"]["loops"]["l1"] = '{"due": "2026-12-28"}'
    changed = tools.triage(dims=["urgency"])
    assert changed["left"] == {"urgency": {"changed": 3}}
    assert changed["to"] == {"agent": 2, "unsorted": 3}
    assert "nothing left" not in cli.triage(dims="urgency")


def test_lines_written_by_hand_get_their_fingerprint(world):
    text = "\n".join(json.dumps({**line(), "id": i}) for i in ("tasks:acme/widget#1", "asks:q1"))
    assert tools.triage_import(text)["added"] == 2
    assert tools.triage(dims=["urgency"])["left"] == {"urgency": {"never": 3}}
    assert tools.triage(["tasks:acme/widget#1"], dims=["urgency"])["left"] == {"urgency": {}}
    assert tools.triage_import(cli.triage_export())["already"] == 2


def test_an_item_whose_text_is_not_found_is_said_not_judged_by_its_title(world):
    world["texts"]["asks"].clear()
    out = tools.triage()
    assert out["items"] == 4 and "asks:q1: its text could not be read" in out["problems"]


def test_a_source_that_fails_is_said(world, monkeypatch):
    def broken(now):
        raise OSError("disk")

    monkeypatch.setattr("openloops.needs_me.default_sources", lambda: {"loops": broken})
    assert tools.triage()["problems"] == ["loops: OSError: disk"]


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


def test_batches_are_never_written_in_a_git_checkout(world, tmp_path):
    (tmp_path / ".git").mkdir()
    with pytest.raises(ValueError, match="git checkout"):
        tools.triage_batches(str(tmp_path / "deep" / "out"))
    assert not (tmp_path / "deep").exists()


def test_ordinary_mistakes_are_said_in_one_line(world, monkeypatch, tmp_path):
    with pytest.raises(ValueError, match="No such file"):
        cli.triage_import(str(tmp_path / "none.jsonl"))
    assert "not a judgement" in tools.triage_import("[1, 2]")["refused"][0]["reason"]
    monkeypatch.setattr("openloops.closer._login", lambda gh: "")
    with pytest.raises(ValueError, match="no GitHub login"):
        tools.triage()


def test_only_the_reading_commands_are_on_every_surface():
    assert tools.triage in tools._dispatch_funcs and tools.triage_export in tools._dispatch_funcs
    assert tools.triage_import not in tools._dispatch_funcs
    assert tools.triage_batches not in tools._dispatch_funcs


def test_the_text_of_a_reminder_comes_from_the_real_store(monkeypatch):
    """Not faked: the shape of a stored loop is what the reader has to know."""
    from openloops.loops import Loop

    loop = Loop.from_dict({"id": "loop-1", "title": "Order paint",
                           "created": AT, "due": "2027-01-01"})  # fmt: skip
    monkeypatch.setattr("openloops.remind.loops_store", lambda: {"loop-1": loop})
    before = triage_items._loop_texts()
    assert "2027-01-01" in before["loop-1"]
    pushed = Loop.from_dict({**loop.to_dict(), "log": [{"at": AT, "event": "pushed"}]})
    monkeypatch.setattr("openloops.remind.loops_store", lambda: {"loop-1": pushed})
    assert triage_items._loop_texts() == before
