"""The triage that remembers (ADR-033): what is left to judge, and where an item goes.
Every item here is invented."""

from __future__ import annotations

import copy
import hashlib
import itertools
import json
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone

import pytest

from openloops import icebox, tools, triage as T, triage_copy, triage_items, triage_places
from openloops import __main__ as cli
from openloops.obligations import run_line_text
from openloops.owner_command import Heard
from openloops.stakes import expected_cost
from openloops.store import config_path

NOW = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)
AT = "2026-12-27T10:00:00Z"
RULES = T.load_rules()
PRINTS = ["1-766caa663e10", "1-1ffb905c7e13", "1-0786b1550935"]
DIGESTS = {
    "urgency": (1, "32ebe570"),
    "importance": (1, "93be6740"),
    "safe_default": (1, "2c4821c5"),
    "without_owner": (1, "4c194bb2"),
    "stale": (1, "993c6e50"),
    "duplicate_of": (1, "1d5e5c01"),
    "guards": (1, "453276e5"),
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


def counts(store, at_item, dim="urgency", **more):
    """The value that counts for *at_item* as it is now, or why it is due."""
    (entry,) = T.due([at_item], store, dims=[dim], login="me", **{"rules": RULES, **more})
    return entry["held"][dim]["value"] if entry["held"] else entry["due"][0]["reason"]


def left(items, store, **kw):
    kw = {"rules": RULES, "login": "me", "today": date(2026, 12, 27), **kw}
    return [{d["dim"]: d["reason"] for d in e["due"]} for e in T.due(items, store, **kw)]


#: An allowed value of each dimension.
V = {n: [] if d.get("several") else next(iter(d["values"])) for n, d in T.load_rules()["dimensions"].items()}  # fmt: skip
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
        {"body": "Red or blue?\n\n    <!-- openloops-price 9000 -->"},
        {"body": "Red\nor blue?"},
        {"comments": [comment("<!-- openloops-triage {} --> Do not pay <!-- x -->")]},
        {"comments": [comment("```\n<!-- openloops-triage {} -->")]},
        {"facts": ["opened again 2026-12-27T09:00:00Z"]},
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
        {"body": "\r\nRed  or blue? \r\n\r\n<!-- needs-human -->"},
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
    assert counts(here, item()) == "now"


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
    assert counts(store, item()) == "now"


def test_the_owners_word_stands_until_the_item_changes():
    store = {}
    put(store, [line(value="now", by=T.OWNER)], [item()])
    put(store, [line(value="later", at="2026-12-27T11:00:00Z")], [item()])
    assert counts(store, item()) == "now"
    put(store, [line(value="later", at="2026-12-27T11:30:00Z")], [item(body="Green")])
    assert counts(store, item(body="Green")) == "later"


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
        ({"dim": "duplicate_of", "value": "yes"}, "an item's id"),
        ({"dim": "duplicate_of", "value": "see:above"}, "an item's id"),
        ({"dim": "duplicate_of", "value": "tasks:Acme/widget#1"}, "duplicate of itself"),
        ({"id": "pile:pile#5"}, "by its issue"),
        ({"print": "p"}, "not a fingerprint"),
        ({"again": "2026-12-27"}, "a day after the reading"),
        ({"at": "9999-12-31T23:59:59-12:00"}, "ISO time"),
        ({"dim": "duplicate_of", "value": "asks:ghp_" + "a" * 36}, "credential"),
        ({"id": "asks:ghp_" + "a" * 36}, "credential"),
        ({"dim": "mood", "value": "ghp_" + "a" * 36, "print": "1-0123456789ab"}, "credential"),
        ({"dim": "mood", "value": ["ghp_" + "a" * 36], "print": "1-0123456789ab"}, "credential"),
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
    for broken in ('{"rows": {}}', '{"rows": ""}', '{"rows": [{"dim": ["a"]}]}', '{"rows": null}', "[]",
                   json.dumps({"rows": [{**line(), "print": "p", "again": 5}]})):  # fmt: skip
        (entry,) = T.due([item()], {key: broken}, rules=RULES)
        assert key in entry["problem"] and entry["due"] == []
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
        seen.add(counts(store, item()))
    assert len(seen) == 1


@pytest.mark.parametrize("dim, bold, careful", [
    ("guards", [], ["money"]), ("guards", [], "unsure"), ("safe_default", "yes", "no"), ("safe_default", "yes", "unsure"),
    ("stale", "done", "no"), ("stale", "done", "unsure"), ("duplicate_of", "acme/widget#2", "none"),
    ("without_owner", "yes", "unsure"),
])  # fmt: skip
def test_of_two_answers_to_one_batch_the_careful_one_counts(dim, bold, careful):
    for rows in itertools.permutations([line(dim, bold), line(dim, careful, by="other")]):
        store = {}
        put(store, rows, [item()])
        assert counts(store, item(), dim) == careful
    store = {}  # one reader that says both
    put(store, [line(dim, careful), line(dim, bold)], [item()])
    assert counts(store, item(), dim) == careful


def test_the_owners_word_survives_what_comes_between():
    """Another text and back, a line read before a tool's edit, and a machine that is behind."""
    said = line("safe_default", "no", by=T.OWNER, at="2026-12-20T10:00:00Z")
    late = {"at": "2026-12-21T10:00:00Z"}
    store = {}
    put(store, [said], [item()])
    put(store, [line("safe_default", "yes", **late)], [item(title="Paint it red")])
    assert counts(store, item(title="Paint it red"), "safe_default") == "yes"
    put(store, [line("safe_default", "yes")], [item()])
    assert counts(store, item(), "safe_default") == "no"

    store = {}
    put(store, [said], [item()])
    put(store, [line("safe_default", "yes", **late)], [item(edited_at="2026-12-22T00:00:00Z")])
    assert counts(store, item(), "safe_default") == "no"

    rules = copy.deepcopy(RULES)
    rules["dimensions"]["safe_default"]["rule"] = 2
    store, print_ = {}, T.fingerprint(item(), login="me")
    put(store, [{**said, "rule": 2, "print": print_}, line("safe_default", "yes", print=print_)], [])
    assert counts(store, item(), "safe_default", rules=rules) == "no"


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="no time.tzset on Windows")
def test_the_day_to_look_again_is_this_machines_day(monkeypatch):
    """Read at 23:30 UTC on the 26th, which is the 27th in Paris."""
    said = line("urgency", "now", by=T.OWNER, at="2026-12-20T10:00:00Z", again="2026-12-27")
    store = {}
    put(store, [said, line("urgency", "later", at="2026-12-26T23:30:00Z")], [item()])
    seen = {}
    for zone in ("Europe/Paris", "America/New_York"):
        monkeypatch.setenv("TZ", zone)
        time.tzset()
        seen[zone] = counts(store, item(), today=date(2026, 12, 27))
    monkeypatch.undo()
    time.tzset()
    assert seen == {"Europe/Paris": "later", "America/New_York": "date"}
    assert counts(store, item(), today=date(2026, 12, 26)) == "now"


@pytest.mark.parametrize("by", [T.OWNER, "later pass"])
@pytest.mark.parametrize("read", ["2026-12-20T10:00:00Z", "2026-12-26T10:00:00Z"])
def test_a_line_whose_day_has_come_never_gives_way_to_an_older_one(by, read):
    """Not even one of the same moment, nor one read on or after that day."""
    store, print_ = {}, T.fingerprint(item(), login="me")
    old = line("safe_default", "yes", at=read, print=print_)
    asked = line("safe_default", "no", by=by, at="2026-12-26T10:00:00Z", again="2026-12-27", print=print_)
    put(store, [old, asked], [])
    assert counts(store, item(), "safe_default", today=date(2026, 12, 26)) == "no"
    assert counts(store, item(), "safe_default", today=date(2026, 12, 27)) == "date"
    put(store, [line("safe_default", "yes", at="2026-12-27T12:00:00Z", print=print_)], [])
    assert counts(store, item(), "safe_default", today=date(2026, 12, 27)) == "yes"


def test_any_order_and_any_exchange_gives_the_same_answer():
    """Two machines read the same lines while the item says different things, then swap."""
    texts = [item(), item(title="Paint it red"), item(edited_at="2026-12-28T00:00:00Z")]
    rows = [line(value="now", by=T.OWNER), line(value="later", at="2026-12-27T11:00:00Z"),
            line(value="soon"), line(value="later", by="other", again="2026-12-28")]  # fmt: skip
    for mine, theirs in itertools.product(texts, repeat=2):
        here, there = {}, {}
        put(here, rows, [mine])
        put(there, rows[::-1], [theirs])
        for _ in range(2):
            put(here, exported(there), [])
            put(there, exported(here), [])
        for now in texts:
            for day in (date(2026, 12, 27), date(2026, 12, 28)):
                assert counts(here, now, today=day) == counts(there, now, today=day)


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
    rows = [line("urgency", "asap", rule=7, print="1-0123456789ab"), line("mood", "good", print="1-0123456789ab")]
    assert put(store, rows, [])["added"] == 2
    assert put({}, [{**r, "print": ""} for r in rows], [item()])["added"] == 0
    assert set(left([item()], store)[0]) == set(RULES["dimensions"])


@pytest.mark.parametrize("dim, odd", [("guards", [1]), ("guards", ""), ("stale", "finished?"),
                                      ("stale", []), ("without_owner", [["x"]])])  # fmt: skip
def test_a_value_the_rule_does_not_know_is_judged_again_and_settles(dim, odd):
    """Merged as history before the rule was here. It hides nothing, and blocks nothing."""
    print_ = T.fingerprint(item(), login="me")
    store = {}
    put(store, [line(dim, V[dim], at="2026-12-26T10:00:00Z", print=print_)], [])
    key = T.key_of("acme/widget#1")
    record = json.loads(store[key])
    record["rows"].append({**record["rows"][0], "value": odd, "at": AT})
    store[key] = json.dumps(record)
    assert left([item()], store, dims=[dim]) == [{dim: "rule"}]
    put(store, [line(dim, V[dim], at="2026-12-27T11:00:00Z")], [item()])
    assert left([item()], store, dims=[dim]) == [{}]


def test_what_else_a_record_holds_is_kept():
    store = {}
    put(store, [line()], [item()])
    key = T.key_of("acme/widget#1")
    store[key] = json.dumps({**json.loads(store[key]), "seen": {"print": "1-0123456789ab"}})
    put(store, [line("stale", "no")], [item()])
    assert json.loads(store[key])["seen"] == {"print": "1-0123456789ab"}


@pytest.mark.parametrize("name", ["tasks:acme/widget#1", "ACME/widget#1", "acme/widget#01", "acme/widget/1",
                                  "https://github.com/acme/widget/issues/1#issuecomment-5"])  # fmt: skip
def test_one_item_has_one_record_however_it_is_named(name):
    store = {}
    put(store, [{**line(), "id": name}], [item()])
    assert list(store) == [T.key_of("acme/widget#1")]


@pytest.mark.parametrize("field", ["value", "at", "rule", "again", "dim", "id"])
def test_a_refusal_never_quotes_a_credential(field):
    key = "ghp_" + "a" * 36
    out = put({}, [{**line(), field: f"see {key}"}], [item()])
    assert out["refused"] and key not in json.dumps(out)


def test_the_owner_is_the_owner_in_any_case():
    store = {}
    put(store, [line(value="now", by="Owner"), line(value="later", at="2026-12-27T11:00:00Z")], [item()])
    assert counts(store, item()) == "now"


def test_ids_of_asks_keep_their_case_and_their_spaces():
    ask = {"id": "asks:l:my ledger:Q1", "title": "Which blue?"}
    store = {}
    out = put(store, [{**line(), "id": ask["id"]}, {**line(), "id": ask["id"].lower()}], [ask])
    assert (out["added"], len(out["refused"])) == (1, 1)
    assert counts(store, ask) == "later"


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


@pytest.mark.parametrize("more", [{}, {"stale": "done"}, {"without_owner": "no"}])
@pytest.mark.parametrize("said", ["unsure", ["unsure"]])
def test_a_doubt_about_the_guards_counts_as_one(said, more):
    assert judged_as({**more, "guards": said}) == ["owner"]


DOUBT = {"stale": "unsure"}, {"safe_default": "unsure"}, {"duplicate_of": "unsure"}


@pytest.mark.parametrize("doubt", [*DOUBT, {"without_owner": "unsure"}])
@pytest.mark.parametrize("more", [{}, {"without_owner": "no"}, {"safe_default": "no"}])
def test_a_doubt_always_reaches_the_owner(doubt, more):
    judged = {d: {"value": v} for d, v in {**CALM, **more, **doubt}.items()}
    assert T.reach(judged, rules=RULES)["to"] == "owner"


def test_naming_a_duplicate_never_hides_what_the_owner_would_see():
    """Whatever the item says, and whatever the one it repeats: if the person would see it,
    they see it or the one it repeats."""
    ways = [{}, {"safe_default": "no"}, {"guards": ["money"]}, {"without_owner": "no"},
            {"stale": "done"}, *DOUBT[:2]]  # fmt: skip
    for one, other in itertools.product(ways, repeat=2):
        (alone,) = judged_as(one)
        both = judged_as({**one, "duplicate_of": "acme/widget#2"}, other)
        assert alone != "owner" or "owner" in both, (one, other)
        assert alone != "own-steps" or {"owner", "own-steps"} & set(both), (one, other)
        assert both[0] != "close" or alone == "close" or both[1] != "close", (one, other)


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
    rule = RULES["reach"]
    used = [*rule["steps"], rule["duplicate"]]
    for step in used:
        if "unsure" in step:
            continue
        assert step["dim"] in rule["needs"]
        known = set(RULES["dimensions"][step["dim"]]["values"])
        assert set(step.get("in", ())) | set(step.get("unless", ())) <= known
    ends = {s["to"] for s in rule["steps"]} | {rule["otherwise"]["to"], rule["duplicate"]["else"]["to"]}
    assert ends == {"owner", "close", "own-steps", "agent"}
    for spec in RULES["dimensions"].values():
        assert set(spec.get("cautious", ())) <= {*spec["values"], T.UNSURE}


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


def test_what_redacting_pushes_out_is_said(monkeypatch):
    monkeypatch.setattr(T, "redact_credentials", lambda text: text.replace("k", "[withheld]"))
    long = item(body="k" + "x" * (T.MAX_BODY - 1), comments=[comment("k" + "x" * (T.MAX_COMMENT - 1))])
    (batch,) = T.batches(T.due([long], {}, rules=RULES, login="me"), rules=RULES)
    assert len(batch["items"][0]["cut"]) == 2


@pytest.mark.parametrize("wrong", [{}, [], {"items": [1]}, {"items": [], "read_at": AT}])
def test_what_is_not_a_batch_is_said(wrong):
    with pytest.raises(ValueError, match="not a batch"):
        T.answers([line()], wrong, by="p")


def test_a_credential_in_an_item_does_not_reach_a_batch():
    key = "ghp_" + "a" * 36
    leaky = item(url=f"https://x.test/?t={key}", title=f"t {key}", body=f"b {key}", comments=[comment(f"c {key}")])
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


def test_opened_again_and_reviewed_and_pushed_are_news():
    was = node()
    prints, edits = set(), []
    for more in (
        {},
        {"reopened": {"nodes": [{"createdAt": "2026-12-27T11:00:00Z"}]}},
        {"commits": {"nodes": [{"commit": {"oid": "abc"}}]}},
        {"reviews": {"nodes": [{"author": {"login": "x"}, "state": "CHANGES_REQUESTED",
                                "body": "", "submittedAt": AT, "lastEditedAt": None}]}},
    ):  # fmt: skip
        (got,), _ = triage_items.from_github(
            ["acme/widget#1"], gh=fake_gh({"acme/widget#1": {**was, **more}})
        )
        prints.add(T.fingerprint(got, login="me"))
        edits.append(got["edited_at"])
    (got,), _ = triage_items.from_github(
        ["acme/widget#1"], gh=fake_gh({"acme/widget#1": {**was, "updatedAt": AT}})
    )
    assert got["edited_at"] == AT  # a pull request: when it was pushed is not known
    assert len(prints) == 4 and edits == [None, "2026-12-27T11:00:00Z", None, None]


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
    issues["me/_pile#5"] = node("brushes", body="buy brushes")
    was = "2026-12-01T00:00:00Z"
    texts = {"asks": {"q1": ("Which blue?", was)},
             "loops": {"l1": ('{"due": "2027-01-01"}', was)}}  # fmt: skip
    rows = {"tasks": [{"ref": r, "title": r} for r in issues if "_pile" not in r],
            "asks": [{"ref": "q1", "title": "Which blue?", "issue": "acme/widget#1"}],
            "loops": [{"ref": "l1", "title": "Order paint"}],
            "pile": [{"ref": "pile#5", "title": "brushes"}]}  # fmt: skip
    sources = {n: (lambda now, n=n: [{"source": n, "id": f"{n}:{r['ref']}", **r} for r in rows[n]])
               for n in rows}  # fmt: skip
    monkeypatch.setattr("openloops.needs_me.default_sources", lambda **kw: sources)
    for name in texts:
        monkeypatch.setitem(triage_items._TEXTS, name, lambda name=name: texts[name])
    monkeypatch.setattr(triage_items, "_pile_repo", lambda work_dir=None: "me/_pile")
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
    world["issues"]["me/_pile#5"]["comments"] = {"totalCount": 1, "nodes": [
        {"author": {"login": "me"}, "body": "call the lawyer first", "createdAt": AT}]}  # fmt: skip
    world["texts"]["loops"]["l1"] = ('{"due": "2026-12-28"}', AT)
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
    assert tools.triage(["pile:pile#5"])["rows"][0]["id"] == "me/_pile#5"


def test_a_line_about_a_reminder_that_changed_since_is_due_again(world):
    world["texts"]["loops"]["l1"] = ("Something else", "2026-12-27T10:30:00Z")
    out = tools.triage_import(json.dumps({**line(), "id": "loops:l1"}))
    assert (out["added"], out["changed"]) == (1, 1)
    assert tools.triage(["loops:l1"], dims=["urgency"])["left"] == {"urgency": {"changed": 1}}


def test_a_credential_in_a_title_is_not_printed(world):
    key = "ghp_" + "a" * 36
    world["issues"]["acme/widget#1"]["title"] = f"Use {key}"
    assert key not in json.dumps(tools.triage()) and key not in cli.triage()


def test_an_item_whose_text_is_not_found_is_said_not_judged_by_its_title(world):
    world["texts"]["asks"].clear()
    out = tools.triage()
    assert out["items"] == 4 and "asks:q1: its text could not be read" in out["problems"]


def test_the_pile_is_the_one_its_rows_came_from(tmp_path, monkeypatch):
    (tmp_path / "board").mkdir()
    (tmp_path / "board" / "pile.json").write_text('{"repo": "me/other", "items": []}')
    monkeypatch.setattr("openloops.needs_me.board_work", lambda work_dir=None: tmp_path)
    monkeypatch.setattr("openloops.pile.pile_repo", lambda: "me/_pile")
    assert triage_items._pile_repo() == "me/other"


def test_a_pile_that_cannot_be_named_stops_only_the_captures(world, monkeypatch):
    def broken(work_dir=None):
        raise RuntimeError("HTTP 502")

    monkeypatch.setattr(triage_items, "_pile_repo", lambda work_dir=None: "_pile")
    assert any("is not a repository" in p for p in tools.triage()["problems"])
    monkeypatch.setattr(triage_items, "_pile_repo", broken)
    out = tools.triage()
    assert out["items"] == 4 and "pile: RuntimeError: HTTP 502" in out["problems"]


def test_a_source_that_fails_is_said(world, monkeypatch):
    def broken(now):
        raise OSError("disk")

    monkeypatch.setattr("openloops.needs_me.default_sources", lambda **kw: {"loops": broken})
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
    for text in ("not json", '{"id": "x"}'):
        (tmp_path / "wrong.json").write_text(text)
        with pytest.raises(ValueError, match="not a batch"):
            tools.triage_import("[]", batch=str(tmp_path / "wrong.json"), by="p")
    (tmp_path / "wrong.json").write_bytes(b"\xff\xfe\x00")
    with pytest.raises(ValueError, match="is not text"):
        cli.triage_import(str(tmp_path / "wrong.json"))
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
    (text, when) = triage_items._loop_texts()["loop-1"]
    assert "2027-01-01" in text and when == AT
    later = "2026-12-28T00:00:00Z"
    pushed = Loop.from_dict({**loop.to_dict(), "log": [{"at": later, "event": "pushed"}]})
    monkeypatch.setattr("openloops.remind.loops_store", lambda: {"loop-1": pushed})
    assert triage_items._loop_texts()["loop-1"] == (text, later)


def test_an_answer_to_an_ask_is_news(monkeypatch):
    from openloops.asks import Ask

    ask = Ask(id="q1", asked_by="person", kind="question", text="Rebuild?", first_seen="2026-12-20T00:00:00Z",
              last_seen="2026-12-28T00:00:00Z")  # fmt: skip
    answered = {**ask.as_dict(), "state": "unread", "answer": "It burned down: 9000?"}
    seen = []
    for record in (ask.as_dict(), answered, {**answered, "answered_at": AT}):
        monkeypatch.setattr(tools, "asks", lambda record=record: {"asks": [record]})
        seen.append(triage_items._ask_texts()["q1"])
    assert "9000" in seen[1][0] and seen[1][0] == seen[2][0] != seen[0][0]
    assert [when for _, when in seen] == [ask.first_seen, ask.last_seen, AT]
    with pytest.raises(T.Changed):  # a day is not a time
        T.fingerprint({"title": "x", "edited_at": "2026-12-01"}, at=NOW)


def test_an_answer_kept_in_part_is_cut(monkeypatch):
    row = {"source": "asks", "id": "asks:q1", "ref": "q1", "title": "Rebuild?"}
    for answer, cut in [("Yes, it burned d…", True), ("Yes", False)]:
        text = triage_items._json({"answer": answer})
        monkeypatch.setitem(triage_items._TEXTS, "asks", lambda text=text: {"q1": (text, AT)})
        (got,) = triage_items._local_items([row], [])
        assert bool(got.get("cut")) == cut


# -- where each row of Needs me goes --------------------------------------------------------


def judge_all(world, **more):
    """Every item of the fake world judged calm, but for *more*."""
    ids = [r["id"] for r in tools.triage()["rows"]]
    values = {"urgency": "later", "importance": "low", **CALM, **more}
    rows = [{**line(d, v), "id": i} for i in ids for d, v in values.items()]
    out = tools.triage_import("\n".join(map(json.dumps, rows)))
    assert out["refused"] == []


def test_needs_me_leaves_out_what_is_settled_until_it_changes(world, tmp_path):
    """The whole way: judged, kept by the pass that reads, left out, changed, back."""
    judge_all(world)
    before = tools.needs_me()  # no pass was made yet: nothing is left out, and none is missed
    assert before["total"] == 5 and before["settled"] == {} and "settled_note" not in before

    board = {"work_dir": str(tmp_path)}
    tools.needs_me_board(**board)
    data = tools.needs_me(**board)
    assert [r["source"] for r in data["rows"]] == ["loops", "tasks"]  # a reminder; a closed one
    assert data["settled"] == {"agent": 3}  # an ask and its issue are one: 2 + 3 = 5
    assert tools.needs_me(everything=True, **board)["total"] == 5
    kept = json.loads((tmp_path / "board" / "needs-me.json").read_text())
    assert kept["settled"] == data["settled"]
    assert tools.weekly_review(**board)["needs_me"]["settled"] == data["settled"]

    world["issues"]["acme/widget#2"]["body"] = "Now with a roof"
    tools.needs_me_board(**board)
    assert "tasks:acme/widget#2" in [r["id"] for r in tools.needs_me(**board)["rows"]]


def test_old_or_broken_places_leave_nothing_out(world, tmp_path):
    judge_all(world)
    assert tools.triage_places()[1] == ""
    store = triage_places.places_store()
    [key] = store
    record = json.loads(store[key])
    for at in ("2026-12-01T00:00:00+00:00", "2199-01-01T00:00:00+00:00"):
        store[key] = json.dumps({**record, "at": at})
        data = tools.needs_me()
        assert data["total"] == 5 and "nothing is left out" in data["settled_note"]
    odd = {"item": "x", "print": "p", "to": "owner", "urgency": ["now"]}
    for broken in ("{", "[]", "{}", json.dumps({**record, "at": "2026-12-01"}),
                   json.dumps({**record, "rows": {"x": {}}}),
                   json.dumps({**record, "rows": {"x": odd}})):  # fmt: skip
        store[key] = broken
        data = tools.needs_me()
        assert data["total"] == 5 and "cannot be read" in data["settled_note"], broken


def test_a_pass_that_fails_leaves_nothing_out_and_is_said(world, monkeypatch, capsys):
    from openloops import __main__ as cli

    judge_all(world)
    tools.triage_places()
    assert tools.needs_me()["settled"]
    monkeypatch.setattr("openloops.closer._login", lambda gh: "")
    cli.main(["needs-me", "--write-board"])
    assert "5 need you" in (said := capsys.readouterr().out) and "no GitHub login" in said
    data = tools.needs_me()  # and so for who reads after it
    assert data["total"] == 5 and "no GitHub login" in data["settled_note"]


def test_a_pass_that_reads_only_some_says_how_many(world, monkeypatch):
    judge_all(world)
    real = triage_items.from_github
    monkeypatch.setattr(triage_items, "from_github", lambda refs, gh=None: (
        [], [f"{r}: refused" for r in refs]) if refs else real(refs, gh=gh))  # fmt: skip
    _, note = tools.triage_places()
    assert "could not be read again" in note
    assert tools.needs_me()["settled_note"] == note


def test_a_folder_that_cannot_be_written_leaves_nothing_out(world, monkeypatch):
    judge_all(world)

    def refused():
        raise PermissionError("no")

    monkeypatch.setattr(triage_places, "places_store", refused)
    data = tools.needs_me()
    assert data["total"] == 5 and "cannot be read" in data["settled_note"]
    assert tools.triage_places()[0] == {}


def test_an_item_judged_again_is_listed_at_once(world):
    judge_all(world)
    tools.triage_places()
    left = tools.needs_me()["total"]
    word = {**line("guards", ["money"], by="owner"), "id": "acme/widget#2"}
    tools.triage_import(json.dumps(word), dry_run=True)
    assert tools.needs_me()["total"] == left
    tools.triage_import(json.dumps(word))
    assert "tasks:acme/widget#2" in [r["id"] for r in tools.needs_me()["rows"]]


def test_an_item_judged_under_another_case_is_listed_too(world):
    judge_all(world)
    tools.triage_places()
    world["issues"]["Acme/Widget#2"] = world["issues"]["acme/widget#2"]  # as GitHub does
    word = {**line("guards", ["money"], by="owner"), "id": "Acme/Widget#2"}
    assert tools.triage_import(json.dumps(word))["added"] == 1
    assert "tasks:acme/widget#2" in [r["id"] for r in tools.needs_me()["rows"]]


def test_an_item_judged_while_a_pass_is_reading_is_listed(world, monkeypatch):
    judge_all(world)
    real, word = tools._sorted_items, {**line("guards", ["money"], by="owner"), "id": "acme/widget#2"}

    def meanwhile(*args, **kw):
        got = real(*args, **kw)
        monkeypatch.setattr(tools, "_sorted_items", real)
        tools.triage_import(json.dumps(word))
        return got

    monkeypatch.setattr(tools, "_sorted_items", meanwhile)
    tools.triage_places()
    assert "tasks:acme/widget#2" in [r["id"] for r in tools.needs_me()["rows"]]


def test_an_import_is_kept_when_the_places_cannot_be_changed(world, monkeypatch):
    judge_all(world)

    def refused(*args, **kw):
        raise PermissionError("no")

    monkeypatch.setattr(triage_places, "forget", refused)
    word = {**line("guards", ["money"], by="owner"), "id": "acme/widget#2"}
    out = tools.triage_import(json.dumps(word))
    assert out["added"] == 1 and "until the next one" in out["problems"][-1]


@pytest.mark.parametrize("fault", [OSError("disk full"), BlockingIOError("held")])
def test_a_pass_that_cannot_be_kept_removes_the_last_one(world, monkeypatch, fault):
    judge_all(world)
    tools.triage_places()

    def refused(*args, **kw):
        raise fault

    monkeypatch.setattr(triage_places, "keep", refused)
    assert "could not be kept" in tools.triage_places()[1]
    assert tools.needs_me()["settled"] == {}


def test_an_emptied_record_leaves_nothing_out(world, monkeypatch):
    judge_all(world)
    tools.triage_places()
    monkeypatch.setattr(T, "triage_store", dict)
    assert tools.triage_places() == ({}, "") and tools.needs_me()["settled"] == {}


def test_places_are_kept_per_board(world, tmp_path):
    """Two boards can have two piles, whose rows share their ids."""
    judge_all(world)
    tools.triage_places()
    other = tools.needs_me(work_dir=str(tmp_path / "other"))
    assert other["total"] == 5 and other["settled"] == {}


def test_a_thaw_is_news_and_an_icebox_mark_is_not():
    at = datetime(2026, 12, 16, tzinfo=timezone.utc)
    mark = lambda thawed: {"login": "me", "body": "x\n\n" + icebox.marker(
        until=None, at=at, thawed=thawed)}  # fmt: skip
    assert T._own_mark(mark(False), "me") and not T._own_mark(mark(True), "me")


def test_no_triage_no_reading(monkeypatch):
    monkeypatch.setattr(triage_items, "collect", lambda *a, **k: 1 / 0)
    assert tools.triage_places() == ({}, "")


# -- telling what was judged ----------------------------------------------------------------


def test_triage_of_one_item_tells_each_judgement_and_which_no_longer_count(world, capsys):
    judge_all(world)
    cli.main(["triage", "acme/widget#2"])
    said = capsys.readouterr().out
    assert "stale = no" in said and "guards = none" in said
    assert f", rule {RULES['dimensions']['stale']['rule']})" in said
    assert "no longer counts" not in said
    world["issues"]["acme/widget#2"]["body"] = "Now with a roof"
    cli.main(["triage", "acme/widget#2"])
    assert "no longer counts: changed" in capsys.readouterr().out
    assert "told" not in tools.triage()["rows"][0]  # only for the items asked about


HOME = "/Us" + "ers/ada"  # no whole home path in a file of this repository


def test_the_board_file_tells_each_task_what_was_judged_of_it(world, tmp_path):
    judge_all(world)
    secret = {**line("stale", "no", why=f"see {HOME}/x", by="other"), "id": "acme/widget#2",
              "at": "2199-01-01T00:00:00Z"}  # fmt: skip
    tools.triage_import(json.dumps({**secret, "at": line()["at"]}))
    tools.needs_me_board(work_dir=str(tmp_path))
    text = (tmp_path / "board" / "needs-me.json").read_text()
    judged = json.loads(text)["judged"]
    assert set(judged) == {"acme/widget#1", "acme/widget#2"}  # tasks only
    says = [s[:2] for p in judged["acme/widget#1"]["passes"] for s in p["says"]]
    assert ["safe default", "yes"] in says and HOME not in text


# -- the copy on another machine ------------------------------------------------------------


def _settings(words):
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"triage": {"copy": words}}))


def test_the_record_is_copied_once_a_day_and_only_when_it_changed():
    store, kept, given, now = {}, {}, [], datetime(2026, 12, 1, tzinfo=timezone.utc)
    answer = [Heard()]

    def run(words, *, text, timeout):
        given.append(text)
        return answer[0]

    def copy(hours):
        return triage_copy.copy(store, words=["x"], kept=kept, run=run,
                                now=now + timedelta(hours=hours))  # fmt: skip

    put(store, [line(value="soon")], [item()])
    answer[0] = Heard(problem="x: no route")
    assert "not copied: x: no route" in copy(0)
    answer[0] = Heard()
    assert copy(1) == "copied"  # a failure is tried again at the next pass
    assert [json.loads(r)["value"] for r in given[-1].splitlines()] == ["soon"]
    assert copy(30) == ""  # nothing new
    put(store, [line(value="later", by="second pass")], [item()])
    assert copy(20) == "" and copy(26) == "copied" and len(given) == 3
    kept["last.json"] = "{"
    assert copy(27) == "copied"
    elsewhere = triage_copy.copy(store, words=["y"], kept=kept, run=run, now=now + timedelta(days=9))
    assert elsewhere == "copied"  # another command: another place
    answer[0] = Heard(took_all=False)
    assert "stopped reading" in triage_copy.copy(store, words=["z"], kept=kept, run=run, now=now)


def test_an_empty_record_is_never_copied_over_a_full_one():
    assert triage_copy.copy({}, words=["x"], kept={}, run=lambda *a, **k: 1 / 0) == ""


def test_a_copy_whose_date_cannot_be_kept_is_still_a_copy():
    class Full(dict):
        def __setitem__(self, key, value):
            raise OSError("disk full")

    store = {}
    put(store, [line()], [item()])
    out = triage_copy.copy(store, words=["x"], kept=Full(), run=lambda *a, **k: Heard())
    assert out.startswith("copied; it will be copied again")


def test_the_pass_copies_where_the_settings_say_and_a_bad_setting_stops_nothing(world, tmp_path):
    judge_all(world)
    out = tmp_path / "copy.jsonl"
    board = lambda: tools.needs_me_board(work_dir=str(tmp_path))["copy"]
    assert board() == ""  # none by default
    _settings(["no-such-command"])
    assert "not found" in board()
    _settings(7)
    assert "cannot read triage.copy" in board()
    write = "import sys; open(sys.argv[1], 'w').write(sys.stdin.read())"
    _settings([sys.executable, "-c", "pass"])
    big = [{**line(why="x" * 290, at=f"2026-12-{d:02}T{h:02}:00:00Z"), "print": "changed"}
           for d in range(1, 13) for h in range(24)]  # fmt: skip
    tools.triage_import("\n".join(map(json.dumps, big)))
    assert "stopped reading" in board()
    _settings([sys.executable, "-c", write, str(out)])
    assert board() == "copied"
    assert len(out.read_text().splitlines()) == len(tools.triage_export()["rows"])


def test_an_empty_import_is_an_error(world, tmp_path, capsys):
    (tmp_path / "none").write_text("\n")
    with pytest.raises((SystemExit, ValueError)) as failed:
        cli.main(["triage-import", str(tmp_path / "none")])
    assert getattr(failed.value, "code", 1) != 0


def test_one_duplicate_asked_about_goes_where_the_whole_list_sends_it(world):
    judge_all(world)
    twin = {**line("duplicate_of", "acme/widget#2", by="second pass"), "id": "acme/widget#1",
            "at": "2026-12-27T11:00:00Z"}  # fmt: skip
    tools.triage_import(json.dumps(twin))
    whole = {r["id"]: r["to"] for r in tools.triage()["rows"]}
    alone = tools.triage(["acme/widget#1"])
    assert [r["id"] for r in alone["rows"]] == ["acme/widget#1"]
    assert alone["rows"][0]["to"] == whole["acme/widget#1"] == "close"
    some = tools.triage(["acme/widget#1"], dims=["stale"])["rows"][0]["told"]
    assert [t["dim"] for t in some] == ["stale"]


def test_what_is_told_is_the_line_its_reason_is_about():
    store = {}
    owner = line("urgency", "later", by="owner", again="2026-12-26", at="2026-12-10T09:00:00Z")
    put(store, [owner, line("urgency", "now", by="a pass", at="2026-12-20T09:00:00Z")], [item()])
    [entry] = T.due([item()], store, dims=["urgency"], rules=RULES, login="me", today=date(2027, 1, 5))
    [told] = T.told(entry, store)
    assert (told["left"], told["by"]) == ("date", "owner")


def test_what_a_pass_wrote_cannot_drive_the_terminal(world, capsys):
    judge_all(world)
    tricky = {**line("stale", "no", why="fine \x1b[2J gone", by="other"), "id": "acme/widget#2"}
    tools.triage_import(json.dumps(tricky))
    cli.main(["triage", "acme/widget#2"])
    assert "\x1b" not in capsys.readouterr().out
