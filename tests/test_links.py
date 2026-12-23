"""A reminder carries addresses a phone can open, and each channel gets only its share.

What it pins: the words of a title become addresses (a full reference, a short one that
only one repository matches), what cannot be found is said and never guessed; a loop keeps
them and hands them over only to a delivery that knows what a link is; the default ntfy
delivery sends none, even for a revealed loop; the note does not repeat the title; and the
loops already open get theirs quietly, their state and times untouched.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from openloops import links as K, loops as L, remind as R

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
OPEN = "https://board.example/#needs?loop={short}"
SETTINGS = R.RemindSettings(tz="UTC", open_url=OPEN)
ISSUE = "https://github.com/acme/desk/issues/8"


def _find(ref):
    known = {"acme/desk#8": ISSUE, "desk#8": ISSUE}
    return (known[ref], None) if ref in known else (None, "no such thing")


class Quiet:
    """A delivery that takes links and can change a copy without alerting."""

    redacts = True

    def __init__(self):
        self.calls = []

    def schedule(self, loop, *, at, title, text, public=None, links=None, page=None):
        self.calls.append(("schedule", title, text, links, page, public))

    def now(self, loop, *, title, text, public=None, links=None, page=None):
        self.calls.append(("now", title, text, links, page, public))

    def amend(self, loop, *, title, text, public=None, links=None, page=None):
        self.calls.append(("amend", title, text, links, page, public))
        return [{"channel": "todo", "amended": True, "why": ""}]

    def cancel(self, loop):
        self.calls.append(("cancel",))


# --- finding what the words mention ---------------------------------------------------
@pytest.mark.parametrize(
    "text, expect",
    [
        ("Answer (acme/_desk#8)", [("ref", "acme/_desk#8")]),
        ("a plan, garden_plan#7)", [("ref", "garden_plan#7")]),
        ("link on allotment #12", [("bare", "#12")]),
        ("see https://github.com/a/b/issues/7#issuecomment-1.",
         [("url", "https://github.com/a/b/issues/7#issuecomment-1")]),
        ("https://b.example/#needs?loop=ab12cd, then", [("url", "https://b.example/#needs?loop=ab12cd")]),
        ("(#31), (#32), seed-list #9", [("bare", "#31"), ("bare", "#32"), ("bare", "#9")]),
        ("a/b/c#1 and C# 7 and x#y", []),
        ("", []),
    ],
)  # fmt: skip
def test_what_a_title_points_at(text, expect):
    assert K.references(text) == expect


def test_a_given_link_comes_first_and_a_bad_one_is_refused():
    found, missing = K.gather(
        "Read acme/desk#8", ["The recording=https://x.example/d"], lookup=_find
    )
    assert [x["url"] for x in found] == ["https://x.example/d", ISSUE] and not missing
    assert found[0]["label"] == "The recording"
    for bad in ("http://x.example", "allotment #12", "javascript:alert(1)", ""):
        with pytest.raises(ValueError, match="not a link"):
            K.gather("t", [bad], lookup=_find)


def test_what_has_no_address_is_said_and_a_number_already_linked_is_not():
    found, missing = K.gather("Listen (link on allotment #12)", lookup=_find)
    assert found == [] and missing[0]["words"] == "#12"
    assert "owner/repo#12" in missing[0]["why"]
    url = "https://github.com/acme/allotment/issues/12"
    assert K.gather("Listen (link on allotment #12)", [url], lookup=_find)[1] == []


# --- asking GitHub --------------------------------------------------------------------
def _github(**repos):
    def query(q):
        query.asked = q
        return {f"r{i}": r for i, r in enumerate(repos.values())}

    return query


def _repo(name, **item):
    return {
        "nameWithOwner": name,
        "issueOrPullRequest": None,
        "discussion": None,
        **item,
    }


def test_a_short_reference_is_found_when_one_account_has_that_repository():
    pull = {"url": "https://github.com/acme/desk/pull/5"}
    query = _github(a=None, b=_repo("acme/desk", issueOrPullRequest=pull))
    assert K.github_lookup("desk#5", owners=["x", "acme"], query=query) == (
        pull["url"],
        None,
    )
    assert 'owner:"x",name:"desk"' in query.asked and "number:5" in query.asked


def test_a_short_reference_is_never_guessed():
    two = _github(a=_repo("x/desk"), b=_repo("acme/desk", discussion={"url": ISSUE}))
    url, why = K.github_lookup("desk#5", owners=["x", "acme"], query=two)
    assert url is None and "acme/desk and x/desk" in why
    url, why = K.github_lookup("desk#5", owners=["x"], query=_github(a=None))
    assert url is None and "no repository desk" in why
    url, why = K.github_lookup("acme/desk#5", query=_github(a=_repo("acme/desk")))
    assert url is None and "no item 5" in why


def test_with_github_out_of_reach_only_a_full_reference_has_an_address():
    # a test run asks nothing of GitHub, so the default lookup is out of reach here
    assert K.github_lookup("acme/desk#8") == (ISSUE, None)
    url, why = K.github_lookup("desk#8", owners=["acme"])
    assert url is None and "write owner/desk#8" in why


# --- a loop keeps them ----------------------------------------------------------------
def _remind(title="Check the paint order (acme/desk#8)", deliver=None, **kw):
    store, deliver = kw.pop("store", {}), deliver or Quiet()
    row = R.remind(title, in_="2h", store=store, deliver=deliver, settings=SETTINGS,
                   now=NOW, lookup=_find, **kw)  # fmt: skip
    return row, store, deliver


def test_a_reminder_hands_over_its_links_and_its_page_and_says_nothing_twice():
    row, store, deliver = _remind()
    [(op, title, text, links, page, public)] = deliver.calls
    assert (op, title, text) == ("schedule", "Check the paint order (acme/desk#8)", "")
    assert links == [{"url": ISSUE}] == row["links"]
    assert (
        page == OPEN.replace("{short}", row["id"].rsplit("-", 1)[-1]) == public["url"]
    )
    again = L.Loop.from_dict(json.loads(json.dumps(store[row["id"]].to_dict())))
    assert again.links == ({"url": ISSUE},)


def test_a_loop_written_before_links_still_reads():
    old = L.new_loop("x", now=NOW, id="l-1").to_dict()
    del old["links"]
    assert L.Loop.from_dict(old).links == ()


def test_a_reference_without_an_address_is_said_in_the_result():
    row, *_ = _remind("Listen (link on allotment #12)")
    assert row["links_missing"][0]["words"] == "#12" and row["links"] == []


def test_the_source_and_the_closing_issue_are_links_too():
    loop = L.new_loop("x", now=NOW, id="l", done_when={"issue": "acme/desk#8"},
                      source={"kind": "review", "url": "https://x.example/r"})  # fmt: skip
    assert [x["url"] for x in R.links_of(loop)] == ["https://x.example/r", ISSUE]
    named = L.new_loop(
        "x", now=NOW, id="l", source={"kind": "ref", "ref": "some-session"}
    )
    assert R.links_of(named) == []


@pytest.mark.parametrize("reveal", [False, True])
def test_the_public_relay_never_gets_an_address(reveal):
    sent = []

    def send(ref, text, **kw):
        sent.append((text, kw))
        return SimpleNamespace(ok=True, error=None)

    ntfy = R.NtfyDelivery(send=send, get_channel=lambda name: None)
    R.remind("Stretch", in_="2h", store={}, deliver=ntfy, settings=SETTINGS, now=NOW,
             lookup=_find, reveal=reveal, links=["The plan=" + ISSUE],
             source={"kind": "ref", "url": "https://x.example/private"})  # fmt: skip
    assert sent and "acme" not in repr(sent) and "x.example/private" not in repr(sent)


def test_a_replay_with_other_links_is_another_request():
    _, store, deliver = _remind(idempotency_key="k")
    with pytest.raises(ValueError, match="different reminder"):
        _remind(store=store, deliver=deliver, idempotency_key="k", links=[ISSUE])
    assert _remind(store=store, deliver=deliver, idempotency_key="k")[0]["replayed"]


# --- the note -------------------------------------------------------------------------
def _fired(times, **kw):
    loop = L.new_loop("Answer them", now=NOW, id="loop-1-ab12", **kw)
    for _ in range(times - 1):
        loop = L.mark(loop, NOW, "rearmed")
    return loop


def test_the_note_is_short_says_how_often_and_when_it_ends():
    assert R._note(_fired(1), SETTINGS) == ""
    assert R._note(_fired(2), SETTINGS) == "Back a 2nd time, still open."
    third = R._note(_fired(3), SETTINGS)
    assert third.startswith("Back a 3rd time, still open. The last push")
    for note in (R._note(_fired(n), SETTINGS, late_minutes=9) for n in (1, 2, 3)):
        assert "ol done" not in note and "Answer them" not in note and "9 min" in note
    assert "ol done ab12" in R._note(_fired(2), R.RemindSettings(tz="UTC"))
    repeats = _fired(1, repeat={"asked": 3}, done_when={"issue": "acme/desk#8"})
    assert R._note(repeats, SETTINGS) == (
        "Back a 4th time, until its issue is closed or you drop it."
    )


def test_a_long_title_reaches_a_private_list_whole():
    title = "Review the remaining decisions " + "and then some more " * 8
    _, _, deliver = _remind(title)
    assert deliver.calls[0][1] == " ".join(title.split())


# --- the loops already open -----------------------------------------------------------
def test_an_open_loop_gets_its_links_quietly():
    row, store, deliver = _remind("Listen (link on allotment #12)")
    before = store[row["id"]]
    out = R.link_loop(row["id"].rsplit("-", 1)[-1], ["The recording=https://x.example/d"],
                      store=store, deliver=deliver, settings=SETTINGS, now=NOW, lookup=_find)  # fmt: skip
    assert [c[0] for c in deliver.calls] == ["schedule", "amend"]
    assert deliver.calls[-1][3] == [
        {"url": "https://x.example/d", "label": "The recording"}
    ]
    assert out["copies"] == [{"channel": "todo", "amended": True, "why": ""}]
    after = store[row["id"]]
    for kept in ("state", "remind_at", "due", "armed", "snoozes", "title", "list"):
        assert getattr(after, kept) == getattr(before, kept)
    assert after.log[-1]["event"] == "linked"
    R.link_loop(
        row["id"],
        store=store,
        deliver=deliver,
        settings=SETTINGS,
        now=NOW,
        lookup=_find,
    )
    assert len(store[row["id"]].log) == len(after.log)  # nothing new to record
    assert store[row["id"]].links == after.links  # and what was given stays


def test_relink_does_every_open_loop_and_brings_none_back():
    store, deliver = {}, Quiet()
    fired = L.mark(L.new_loop("Answer acme/desk#8", now=NOW, id="l-1", remind_at=NOW),
                   NOW, "woke", state="input-required")  # fmt: skip
    closed = L.complete(L.new_loop("acme/desk#8", now=NOW, id="l-2"), NOW)
    plain = L.new_loop("Stretch", now=NOW, id="l-3")
    for loop in (fired, closed, plain):
        store[loop.id] = loop
    rows = R.relink(
        store=store, deliver=deliver, settings=SETTINGS, now=NOW, lookup=_find
    )
    assert [r["id"] for r in rows] == ["l-1", "l-3"]
    assert {c[0] for c in deliver.calls} == {"amend"}
    assert store["l-1"].state == "input-required" and store["l-1"].links
    assert L.rearm_left(store["l-1"], NOW) == L.rearm_left(fired, NOW)
    assert store["l-2"] == closed and store["l-3"] == plain


def test_one_loop_that_fails_does_not_stop_the_others():
    store = {
        i: L.new_loop(t, now=NOW, id=i)
        for i, t in (("l-1", "x#1"), ("l-2", "Answer desk#8"))
    }

    def lookup(ref):
        if ref == "x#1":
            raise RuntimeError("boom")
        return _find(ref)

    rows = R.relink(
        store=store, deliver=Quiet(), settings=SETTINGS, now=NOW, lookup=lookup
    )
    assert "boom" in rows[0]["error"] and rows[1]["links"] == [{"url": ISSUE}]


def test_a_delivery_that_cannot_change_a_copy_is_not_asked_to():
    class Older:
        def now(self, loop, *, title, text): ...
        def schedule(self, loop, *, at, title, text): ...
        def cancel(self, loop): ...

    store = {"l-1": L.new_loop("Answer desk#8", now=NOW, id="l-1")}
    out = R.link_loop(
        "l-1", store=store, deliver=Older(), settings=SETTINGS, now=NOW, lookup=_find
    )
    assert out["copies"] == [] and store["l-1"].links


def test_a_closed_loop_is_refused():
    store = {"l-1": L.complete(L.new_loop("x", now=NOW, id="l-1"), NOW)}
    with pytest.raises(ValueError, match="already completed"):
        R.link_loop("l-1", store=store, deliver=Quiet(), settings=SETTINGS, now=NOW)


# --- the command line -----------------------------------------------------------------
def test_ol_remind_says_what_opens_and_what_does_not(monkeypatch, capsys):
    from openloops import __main__ as cli, tools

    seen = {}

    def fake(title, **kw):
        seen.update(kw)
        return {"id": "l-1", "title": title, "echo": "soon", "links": [{"url": ISSUE, "label": "The order"}],
                "links_missing": [{"words": "#12", "why": "no repository named"}]}  # fmt: skip

    monkeypatch.setattr(tools, "remind", fake)
    cli.main(["remind", "T", "--link", "a/b#1", "The plan=https://x.example/p"])
    out = capsys.readouterr().out
    assert seen["links"] == ["a/b#1", "The plan=https://x.example/p"]
    assert f"opens: The order: {ISSUE}" in out and "no address for '#12'" in out
    with pytest.raises(SystemExit):
        cli.main(["remind", "T", "--link", "a/b#1", "--link", "a/b#2"])


def test_soon_enough_to_be_in_a_list_is_soon_enough_for_the_board():
    from openloops import needs_me as N

    at = NOW + L.MAX_HORIZON - timedelta(hours=1)
    loop = L.new_loop(
        "Answer", now=NOW, id="l-1", remind_at=at, links=({"url": ISSUE},)
    )
    [row] = N.coming_rows([loop], NOW)
    assert row["url"] == ISSUE and row["links"] == [{"url": ISSUE}]


# --- what a review found ----------------------------------------------------------------
def _files(tmp_path):
    return R.loops_store(tmp_path / "loops")


def test_a_done_given_during_a_slow_push_is_not_overwritten(tmp_path):
    store, others = _files(tmp_path), []

    class Slow(Quiet):
        def schedule(self, loop, **kw):
            super().schedule(loop, **kw)
            t = threading.Thread(target=R.done, args=(loop.id,), kwargs=dict(
                store=_files(tmp_path), deliver=Quiet(), settings=SETTINGS, now=NOW))  # fmt: skip
            t.start()
            t.join(0.3)  # it waits for the tick's own write
            others.append(t)

    store["l-1"] = L.new_loop(
        "Stretch", now=NOW, id="l-1", remind_at=NOW + timedelta(hours=2)
    )
    R.tick(store=store, deliver=Slow(), settings=SETTINGS, now=NOW)
    others[0].join(5)
    assert store["l-1"].state == "completed"


def test_a_loop_finished_while_github_was_asked_keeps_its_own_ending(tmp_path):
    store = _files(tmp_path)
    store["l-1"] = L.new_loop(
        "x", now=NOW, id="l-1", done_when={"issue": "acme/desk#8"}
    )

    def is_closed(ref):
        R.done(
            "l-1",
            note="by hand",
            store=store,
            deliver=Quiet(),
            settings=SETTINGS,
            now=NOW,
        )
        return False

    R.tick(
        store=store, deliver=Quiet(), settings=SETTINGS, now=NOW, is_closed=is_closed
    )
    assert store["l-1"].state == "completed"


def test_a_retry_during_the_lookup_makes_one_reminder(tmp_path):
    deliver, again = Quiet(), []

    def make(lookup):
        return R.remind("Read desk#8", in_="2h", idempotency_key="k", store=_files(tmp_path),
                        deliver=deliver, settings=SETTINGS, now=NOW, lookup=lookup)  # fmt: skip

    def slow(ref):
        t = threading.Thread(target=lambda: again.append(make(_find)))
        t.start()
        t.join(0.3)
        slow.thread = t
        return _find(ref)

    first = make(slow)
    slow.thread.join(5)
    assert first["replayed"] and first["id"] == again[0]["id"]
    assert len(_files(tmp_path)) == 1 and len(deliver.calls) == 1


def test_a_hung_writer_does_not_stop_the_others(tmp_path, capsys):
    path = tmp_path / ".lock"
    ran = []

    def second():
        with R._file_lock(path, wait=timedelta(seconds=0.1)):
            ran.append(True)

    with R._file_lock(path):
        t = threading.Thread(target=second)
        t.start()
        t.join(5)
    assert ran


def test_one_bad_address_stops_no_reminder():
    esc = chr(27)
    with pytest.raises(ValueError, match="not a link"):
        K.parse_link(f"https://x.example/a{esc}[0m")
    bad = L.new_loop("x", now=NOW, id="l-1", remind_at=NOW + timedelta(hours=1),
                     links=({"url": f"https://x.example/{esc}"},))  # fmt: skip
    assert R.links_of(bad) == []

    class Picky(Quiet):
        def schedule(self, loop, **kw):
            if loop.id == "l-1":
                raise ValueError("no")
            super().schedule(loop, **kw)

    good = L.new_loop("y", now=NOW, id="l-2", remind_at=NOW + timedelta(hours=2))
    store = {"l-1": bad, "l-2": good}
    out = R.tick(store=store, deliver=Picky(), settings=SETTINGS, now=NOW)
    assert out["failed"] == ["l-1"] and store["l-2"].armed


@pytest.mark.parametrize(
    "title", ["Read acme/desk#8", "Read https://x.example/private", "Read desk#8"]
)
def test_a_revealed_title_that_names_a_place_is_not_revealed_to_a_relay(title):
    sent = []
    ntfy = R.NtfyDelivery(
        send=lambda ref, text, **kw: (
            sent.append((text, kw)) or SimpleNamespace(ok=True, error=None)
        ),
        get_channel=lambda name: None,
    )
    kw = dict(settings=SETTINGS, now=NOW, lookup=_find, reveal=True, in_="2h")
    R.remind(title, store={}, deliver=ntfy, **kw)
    assert sent and "desk" not in repr(sent) and "x.example" not in repr(sent)
    quiet = Quiet()  # a delivery that decides per channel still gets the real title
    R.remind(title, store={}, deliver=quiet, **kw)
    assert quiet.calls[0][1] == title and quiet.calls[0][5]["title"] != title
    R.remind("Stretch", store={}, deliver=(plain := Quiet()), **kw)
    assert plain.calls[0][5] is None  # a plain revealed title travels as before


def test_a_number_is_not_hidden_by_another_repository_with_the_same_one():
    missing = K.gather("Read acme/desk#8 and garden #8", lookup=_find)[1]
    assert [m["words"] for m in missing] == ["#8"]


def test_links_given_as_a_generator_with_a_key_are_kept():
    row, *_ = _remind("Read", idempotency_key="k", links=(x for x in [ISSUE]))
    assert row["links"] == [{"url": ISSUE}]


def test_a_slow_lookup_keeps_nobody_waiting(tmp_path):
    store = _files(tmp_path)
    store["l-1"] = L.new_loop("Read desk#8", now=NOW, id="l-1")
    waited = []

    def slow(ref):
        t = threading.Thread(target=R.done, args=("l-2",), kwargs=dict(
            store=_files(tmp_path), deliver=Quiet(), settings=SETTINGS, now=NOW))  # fmt: skip
        store["l-2"] = L.new_loop("x", now=NOW, id="l-2")
        t.start()
        t.join(3)
        waited.append(t.is_alive())
        return _find(ref)

    kw = dict(store=store, deliver=Quiet(), settings=SETTINGS, now=NOW, lookup=slow)
    R.link_loop("l-1", **kw)
    R.remind("Read desk#8", in_="2h", **kw)
    assert waited == [False, False]


@pytest.mark.parametrize(
    "title",
    ["Review acme/secret", "Merge acme/secret #12", "see github.com/acme/x", "HTTPS://x.example/p",
     "http://x.example/p", "a/b/secret#12", "Look at secret.example"],
)  # fmt: skip
def test_any_form_of_a_place_hides_a_revealed_title(title):
    loop = L.new_loop(title, now=NOW, id="l-1", reveal=True)
    assert R._as_pushed(loop).reveal is False
    row = R.remind(title, in_="2h", reveal=True, store={}, deliver=Quiet(), settings=SETTINGS,
                   now=NOW, lookup=_find)  # fmt: skip
    assert "title not sent" in row["echo"]


def test_a_channel_that_breaks_while_closing_one_loop_does_not_stop_the_tick():
    class Broken(Quiet):
        def cancel(self, loop):
            raise TimeoutError("held")

    armed = {"sequence_id": "l-1", "at": L.iso(NOW + timedelta(hours=1))}
    store = {
        "l-1": L.new_loop("x", now=NOW, id="l-1", remind_at=NOW + timedelta(hours=1),
                          armed=armed, done_when={"issue": "acme/desk#8"}),
        "l-2": L.new_loop("y", now=NOW, id="l-2", remind_at=NOW + timedelta(hours=2)),
    }  # fmt: skip
    out = R.tick(
        store=store,
        deliver=Broken(),
        settings=SETTINGS,
        now=NOW,
        is_closed=lambda ref: True,
    )
    assert store["l-2"].armed and store["l-1"].open  # and l-1 is tried again
    assert out["failed"] == ["l-1"]


def test_a_push_that_went_out_is_not_repeated_because_its_record_is_damaged():
    loop = L.new_loop("x", now=NOW, id="l-1", remind_at=NOW - timedelta(minutes=5),
                      repeat={"asked": 0, "at": "nonsense"})  # fmt: skip
    store, deliver = {"l-1": loop}, Quiet()
    for minute in range(3):
        R.tick(
            store=store,
            deliver=deliver,
            settings=SETTINGS,
            now=NOW + timedelta(minutes=minute),
        )
    assert [c[0] for c in deliver.calls] == ["now"]


def test_a_second_pass_leaves_links_given_by_hand_first():
    store = {"l-1": L.new_loop("Read acme/desk#8", now=NOW, id="l-1")}
    kw = dict(store=store, deliver=Quiet(), settings=SETTINGS, now=NOW, lookup=_find)
    R.link_loop("l-1", ["The notes=https://docs.example.org/n"], **kw)
    first = store["l-1"]
    assert first.links[0]["label"] == "The notes" and len(first.links) == 2
    R.relink(**kw)
    assert store["l-1"] == first, "nothing moved, nothing logged"
