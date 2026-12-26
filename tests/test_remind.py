"""Reminders: a loop is armed on the channel within the horizon, cancelled when done, re-armed when snoozed, delivered late (and said so) when it was never armed, and never pushed when it is a proposal or has no time."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from openloops import loops as L
from openloops import remind as R

NOW = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)
SETTINGS = R.RemindSettings(tz="UTC")


class FakeDelivery:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def _record(self, *call):
        if self.fail:
            raise R.DeliveryError("offline")
        self.calls.append(call)

    def schedule(self, loop, *, at, title, text):
        self._record("schedule", loop.id, at, title, text)

    def now(self, loop, *, title, text):
        self._record("now", loop.id, title, text)

    def cancel(self, loop):
        self._record("cancel", loop.id)


def _kit(**kw):
    return dict(store={}, deliver=FakeDelivery(**kw), settings=SETTINGS)


def test_a_reminder_within_three_days_is_scheduled_on_the_channel_at_once():
    kit = _kit()
    made = R.remind("Send the signed draft", in_="3h", now=NOW, **kit)
    (call,) = kit["deliver"].calls
    assert call[0] == "schedule" and call[2] == NOW + timedelta(hours=3)
    assert made["armed"] and made["state"] == "submitted"
    assert (
        made["echo"].startswith("Thu 19 Nov 15:00") and "push via ntfy:" in made["echo"]
    )


def test_the_title_stays_off_the_public_relay_unless_revealed():
    kit = _kit()
    R.remind("Call the lawyer about Acme", in_="1h", now=NOW, **kit)
    R.remind("Stretch", in_="1h", reveal=True, now=NOW, **kit)
    hidden, shown = kit["deliver"].calls
    assert "Acme" not in hidden[3] + hidden[4]
    assert shown[3] == "Stretch" and shown[4] == "Stretch"


def test_done_before_the_time_cancels_the_scheduled_push():
    kit = _kit()
    made = R.remind("t2", in_="5m", now=NOW, **kit)
    closed = R.done(made["id"], now=NOW + timedelta(minutes=1), **kit)
    assert closed["state"] == "completed" and not closed["armed"]
    assert [c[0] for c in kit["deliver"].calls] == ["schedule", "cancel"]
    # ntfy.sh delivers a cancelled scheduled push anyway: the owner is told, not misled.
    assert "may arrive at Thu 19 Nov 12:05" in closed["warning"]
    with pytest.raises(ValueError, match="already completed"):
        R.done(made["id"], now=NOW, **kit)


def test_snooze_rearms_under_the_same_id():
    kit = _kit()
    made = R.remind("x", in_="10m", now=NOW, **kit)
    later = R.snooze(made["id"], for_="1h", now=NOW + timedelta(minutes=10), **kit)
    first, second = kit["deliver"].calls
    assert first[1] == second[1] == made["id"]
    assert second[2] == NOW + timedelta(minutes=70) and later["snoozes"] == 1
    # Snoozed after it fired: nothing scheduled was left behind, so no warning.
    assert "warning" not in later


def test_far_reminders_wait_for_the_tick_then_fire_records_and_late_ones_say_so():
    kit = _kit()
    far = R.remind("far", in_="5d", now=NOW, **kit)
    assert not far["armed"] and not kit["deliver"].calls
    assert "hourly tick arms it" in far["echo"]
    # Three days later the tick arms it; after its time the tick records it as fired.
    report = R.tick(now=NOW + timedelta(days=3), **kit)
    assert report["actions"] == {"arm": 1}
    report = R.tick(now=NOW + timedelta(days=5, minutes=1), **kit)
    assert report["actions"] == {"woke": 1}
    assert kit["store"][far["id"]].state == "input-required"
    # A loop never armed (the machine slept past it) is delivered late, saying how late.
    kit["store"]["late"] = L.new_loop(
        "late", remind_at=NOW + timedelta(days=4), now=NOW, id="late"
    )
    R.tick(now=NOW + timedelta(days=4, minutes=30), **kit)
    last = kit["deliver"].calls[-1]
    assert last[0] == "now" and "late by 30 min" in last[3]


def test_a_failed_channel_is_logged_and_retried_by_the_next_tick():
    kit = _kit(fail=True)
    made = R.remind("x", in_="2h", now=NOW, **kit)
    assert not made["armed"] and "NOT scheduled" in made["echo"]
    kit["deliver"].fail = False
    report = R.tick(now=NOW + timedelta(minutes=5), **kit)
    assert report["actions"] == {"arm": 1} and not report["failed"]


def test_proposals_and_untimed_loops_never_push():
    kit = _kit()
    kit["store"]["p"] = L.new_loop(
        "maybe",
        remind_at=NOW + timedelta(hours=1),
        proposed_by="agent",
        now=NOW,
        id="p",
    )
    R.remind("someday", now=NOW, **kit)
    R.tick(now=NOW + timedelta(hours=2), **kit)
    assert not kit["deliver"].calls


def test_times_and_durations():
    assert R.parse_in("1h30m") == timedelta(minutes=90)
    for bad in ("soon", "3x", "1h 3"):
        with pytest.raises(ValueError):
            R.parse_in(bad)
    assert R.parse_at("09:30", now=NOW, zone=timezone.utc) == datetime(
        2026, 11, 20, 9, 30, tzinfo=timezone.utc
    )
    with pytest.raises(ValueError, match="not in the future"):
        R.remind("x", at="2020-01-01T00:00", now=NOW, **_kit())
    with pytest.raises(ValueError, match="not both"):
        R.remind("x", at="10:00", in_="1h", now=NOW, **_kit())


def test_the_file_store_round_trips_and_lists(tmp_path):
    store = R.loops_store(tmp_path)
    kit = dict(store=store, deliver=FakeDelivery(), settings=SETTINGS)
    made = R.remind("persisted", in_="1h", now=NOW, **kit)
    assert (tmp_path / f"{made['id']}.json").exists()
    assert [r["id"] for r in R.list_loops(store=store)] == [made["id"]]
    R.done(made["id"][:12], now=NOW, **kit)  # a unique prefix finds it
    assert R.list_loops(store=store) == []
    assert R.list_loops(state="closed", store=store)[0]["state"] == "completed"


def test_the_ntfy_delivery_uses_one_sequence_id_per_loop_and_cancels_by_it():
    sent, cancelled = [], []

    class Result:
        ok, error = True, None

    class Channel:
        def parse_ref(self, topic):
            return topic

        def cancel(self, ref, sequence_id):
            cancelled.append((ref, sequence_id))

    delivery = R.NtfyDelivery(
        "ntfy:",
        send=lambda ref, text, **kw: sent.append((ref, text, kw)) or Result(),
        get_channel=lambda name: Channel(),
    )
    loop = L.new_loop("x", now=NOW, id="loop-1")
    delivery.schedule(loop, at=NOW, title="Reminder", text="due")
    delivery.cancel(loop)
    assert sent[0][2]["native"] == {"sequence_id": "loop-1", "at": int(NOW.timestamp())}
    assert cancelled == [("", "loop-1")]


def test_a_loop_is_validated_and_survives_unknown_keys():
    with pytest.raises(ValueError):
        L.new_loop("x", state="done")
    loop = L.new_loop("x", now=NOW, id="a")
    again = L.Loop.from_dict({**loop.to_dict(), "a_future_field": 1})
    assert again.extra == {"a_future_field": 1}
    # Written back, a newer writer's field survives an older reader.
    assert L.Loop.from_dict(again.to_dict()).to_dict()["a_future_field"] == 1


def test_snoozing_an_armed_loop_beyond_the_horizon_cancels_its_old_push():
    kit = _kit()
    made = R.remind("x", in_="1h", now=NOW, **kit)
    later = R.snooze(made["id"], for_="5d", now=NOW + timedelta(minutes=5), **kit)
    assert [c[0] for c in kit["deliver"].calls] == ["schedule", "cancel"]
    assert not later["armed"] and "hourly tick arms it" in later["echo"]


def test_one_unreadable_file_does_not_stop_the_others(tmp_path):
    store = R.loops_store(tmp_path)
    kit = dict(store=store, deliver=FakeDelivery(), settings=SETTINGS)
    good = R.remind("good", in_="5d", now=NOW, **kit)
    (tmp_path / "broken.json").write_text("{not json")
    report = R.tick(now=NOW + timedelta(days=3), **kit)
    assert report["actions"] == {"arm": 1} and report["skipped"] == [
        "broken: JSONDecodeError"
    ]
    assert [r["id"] for r in R.list_loops(store=store)] == [good["id"]]


GOOD = {"title": "x", "created": "2026-12-01T00:00:00Z", "id": "bad"}


@pytest.mark.parametrize(
    "text",
    [
        "",
        '{"id": "bad", "tit',
        b"\xff\xfe",
        "null",
        "[]",
        '"x"',
        "5",
        "{}",
        "[" * 100_000,
        *(
            json.dumps({**GOOD, **wrong})
            for wrong in (
                {"title": 5},
                {"title": None},
                {"created": "last week"},
                {"due": 5},
                {"due": "soon"},
                {"remind_at": 5},
                {"remind_at": "0001-01-01T00:00:00+14:00"},
                {"remind_at": "2026-12-25"[::-1]},
                {"armed": "x"},
                {"armed": {"at": 5}},
                {"done_when": ["a/b#1"]},
                {"done_when": {"issue": "a/b#1", "checked": 5}},
                {"source": "voice"},
                {"project": ["x"]},
                {"contexts": [["x"]]},
                {"log": "x"},
                {"log": [5]},
                {"log": [{"event": ["x"]}]},
                {"log": [{"event": "woke", "at": "x"}], "state": "input-required"},
                {"log": [{"event": "rearmed", "for": 5}]},
                {"snoozes": "2"},
                {
                    "log": [{"event": "woke", "at": "9999-12-31T23:59:59Z"}],
                    "state": "input-required",
                },
                {"log": [{"event": "rearmed", "for": "0001-01-01T00:00:00Z"}]},
                {"list": "waiting", "waiting": {"on": "x", "chase_at": "soon"}},
                {"repeat": 5},
            )
        ),
    ],
)
def test_a_damaged_file_never_keeps_a_good_reminder_from_coming(tmp_path, text, capsys):
    store = R.loops_store(tmp_path)
    kit = dict(store=store, deliver=FakeDelivery(), settings=SETTINGS)
    source = {"kind": "x", "ref": "voice"}
    good = R.remind("good", in_="5d", source=source, now=NOW, **kit)["id"]
    raw = text if isinstance(text, bytes) else text.encode()
    (tmp_path / "bad.json").write_bytes(raw)
    later = NOW + timedelta(days=5, minutes=5)
    report = R.tick(now=later, is_closed=lambda issue: False, **kit)
    assert report["actions"] == {"deliver": 1} and len(report["skipped"]) == 1
    assert report["skipped"][0].startswith("bad: ")
    assert [r["id"] for r in R.list_loops(store=store)] == [good]
    assert "could not be read: bad: " in capsys.readouterr().err
    assert R.review(store=store, now=later) and R.engage(store=store, now=later)
    assert R.find(store, good, only_source="voice").id == good
    R.snooze(good, for_="1h", only_source="voice", now=later, **kit)
    assert (tmp_path / "bad.json").read_bytes() == raw  # left for someone to look at


def test_a_file_that_cannot_be_opened_is_skipped_and_its_reply_kept():
    kit = _kit()
    good = R.remind("good", in_="5d", now=NOW, **kit)["id"]
    acked = []

    class Locked(dict):
        def __getitem__(self, key):
            if key == "bad":
                raise PermissionError(13, "denied")
            return super().__getitem__(key)

    kit["store"] = Locked({**kit["store"], "bad": None})
    kit["deliver"].replies = lambda: [{"key": "k1", "type": "done", "loop": "bad"}]
    kit["deliver"].ack = acked.extend
    report = R.tick(now=NOW + timedelta(days=5), **kit)
    assert report["actions"] == {"deliver": 1} and good in kit["store"]
    assert report["skipped"] == ["bad: PermissionError"]
    assert acked == [] and "PermissionError" in report["replies"]["errors"][0]


def test_an_old_file_with_a_null_or_an_unknown_key_still_reads():
    old = {**GOOD, "log": None, "contexts": None, "snoozes": None, "minutes": "30"}
    loop = L.Loop.from_dict({**old, "from_later": 1})
    assert (loop.log, loop.contexts, loop.snoozes) == ((), (), 0)
    assert loop.extra == {"from_later": 1}
    store = {loop.id: loop}
    assert R.engage(store=store, now=NOW + timedelta(days=30), minutes=5)


def test_a_done_that_lands_while_the_tick_runs_is_not_undone():
    kit = _kit()
    made = R.remind("x", in_="5d", now=NOW, **kit)

    class DoneMidway(dict):
        """Hands the tick the open loop first, then the version an `ol done` wrote."""

        reads = 0

        def __getitem__(self, key):
            self.reads += 1
            loop = super().__getitem__(key)
            if self.reads == 2:  # the tick's re-read just before applying
                closed = L.complete(loop, NOW + timedelta(days=3))
                super().__setitem__(key, closed)
                return closed
            return loop

    store = DoneMidway(kit["store"])
    R.tick(
        store=store,
        deliver=kit["deliver"],
        settings=SETTINGS,
        now=NOW + timedelta(days=3),
    )
    assert store[made["id"]].state == "completed"
    assert not kit["deliver"].calls  # it was never armed, so nothing to cancel either


def test_a_named_zone_applies_its_own_daylight_saving():
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        paris = ZoneInfo("Europe/Paris")
    except ZoneInfoNotFoundError:  # Windows without the tzdata package
        pytest.skip("no IANA time zone database here")
    summer = R.parse_at("2027-07-01", now=NOW, zone=paris)
    winter = R.parse_at("2027-01-04", now=NOW, zone=paris)
    assert summer.utcoffset() == timedelta(hours=2) and winter.utcoffset() == timedelta(
        hours=1
    )
    assert (
        R.attach(datetime(2027, 7, 1, 9), None).utcoffset()
        == datetime(2027, 7, 1, 9).astimezone().utcoffset()
    )


def test_bad_references_and_times_are_refused_plainly():
    kit = _kit()
    made = R.remind("x", in_="1h", now=NOW, **kit)
    with pytest.raises(KeyError):
        R.done("", now=NOW, **kit)
    assert R.find(kit["store"], made["id"].rsplit("-", 1)[1]).id == made["id"]
    for bad in ("24:00", "20261120", "tomorrow", "10"):
        with pytest.raises(ValueError, match="not a time"):
            R.parse_at(bad, now=NOW, zone=None)


def test_the_topic_never_appears_in_the_echo():
    settings = R.RemindSettings(channel="ntfy:secret-topic-123", tz="UTC")
    made = R.remind(
        "x", in_="1h", now=NOW, store={}, deliver=FakeDelivery(), settings=settings
    )
    assert "secret-topic-123" not in made["echo"] + str(made["last_note"])


def test_a_failing_channel_is_counted_not_logged_every_hour():
    kit = _kit(fail=True)
    made = R.remind("x", in_="2h", now=NOW, **kit)
    for minutes in (60, 61, 62):
        R.tick(now=NOW + timedelta(minutes=minutes - 59), **kit)
    log = kit["store"][made["id"]].log
    assert [e["event"] for e in log] == ["created", "delivery-failed"]
    assert log[-1]["count"] == 4


def test_the_cli_lists_times_in_the_owners_zone(monkeypatch):
    from openloops.__main__ import _loop_line

    monkeypatch.setenv("OPENLOOPS_TZ", "UTC")
    row = {
        "id": "a",
        "state": "submitted",
        "remind_at": "2026-11-20T08:00:00Z",
        "title": "t",
        "armed": True,
        "reveal": True,
    }
    assert "2026-11-20 08:00" in _loop_line(row)


def test_a_surface_touches_only_the_loops_it_set_itself():
    """A voice connector closes or moves its own reminders; every other loop is not there."""
    kit = _kit()
    mine = R.remind(
        "x", in_="1h", source={"kind": "ref", "ref": "claude-ai"}, now=NOW, **kit
    )
    theirs = R.remind(
        "y", in_="1h", source={"kind": "ref", "ref": "a-session"}, now=NOW, **kit
    )
    with pytest.raises(KeyError, match="set from claude-ai"):
        R.done(theirs["id"], only_source="claude-ai", now=NOW, **kit)
    with pytest.raises(KeyError, match="set from claude-ai"):
        R.snooze(theirs["id"], for_="1h", only_source="claude-ai", now=NOW, **kit)
    assert (
        R.done(mine["id"], only_source="claude-ai", now=NOW, **kit)["state"]
        == "completed"
    )


def test_a_snooze_from_a_capped_surface_cannot_push_a_loop_far_away():
    kit = _kit()
    made = R.remind("x", in_="1h", now=NOW, **kit)
    with pytest.raises(ValueError, match="at most 14 days"):
        R.snooze(made["id"], for_="999d", max_ahead=timedelta(days=14), now=NOW, **kit)
    assert R.snooze(made["id"], for_="2d", max_ahead=timedelta(days=14), now=NOW, **kit)


def test_a_daily_cap_per_source_stops_a_flood():
    kit = _kit()
    src = {"kind": "ref", "ref": "claude-ai"}
    for i in range(3):
        R.remind(f"r{i}", in_="1h", source=src, daily_cap=3, now=NOW, **kit)
    with pytest.raises(ValueError, match="cap"):
        R.remind("r3", in_="1h", source=src, daily_cap=3, now=NOW, **kit)
    # another source is not counted, and the window moves
    R.remind(
        "other",
        in_="1h",
        source={"kind": "ref", "ref": "x"},
        daily_cap=3,
        now=NOW,
        **kit,
    )
    R.remind(
        "r4",
        in_="1h",
        source=src,
        daily_cap=3,
        now=NOW + timedelta(days=1, minutes=1),
        **kit,
    )


# --- a test can never send a real push (issue #128) -----------------------------------


def _loop():
    from openloops.loops import Loop

    return Loop(id="l1", title="t", created="2026-12-06T00:00:00+00:00")


def test_the_default_sender_is_held_under_pytest(monkeypatch):
    import sys
    import types

    from openloops.remind import DeliveryError, NtfyDelivery

    sent = []
    fake = types.SimpleNamespace(
        send=lambda *a, **k: sent.append((a, k)), get_channel=lambda name: None
    )
    monkeypatch.setitem(
        sys.modules, "correspond", fake
    )  # what a forgetful test reaches
    monkeypatch.delenv("OPENLOOPS_ALLOW_SEND_UNDER_TEST", raising=False)
    delivery = NtfyDelivery()
    for call in (
        lambda: delivery.now(_loop(), title="t", text="x"),
        lambda: delivery.cancel(_loop()),
    ):
        with pytest.raises(DeliveryError, match="not sent"):
            call()
    assert sent == []  # the transport recorder is empty


def test_opting_in_sends_through_the_faked_transport(monkeypatch):
    import sys
    import types

    from openloops.remind import NtfyDelivery

    sent = []

    class Result:
        ok = True

    fake = types.SimpleNamespace(
        send=lambda *a, **k: (sent.append(a), Result())[1],
        get_channel=lambda name: None,
    )
    monkeypatch.setitem(sys.modules, "correspond", fake)
    monkeypatch.setenv("OPENLOOPS_ALLOW_SEND_UNDER_TEST", "1")
    NtfyDelivery().now(_loop(), title="t", text="x")
    assert len(sent) == 1


def test_an_injected_fake_is_never_held(monkeypatch):
    from openloops.remind import NtfyDelivery

    class Result:
        ok = True

    sent = []
    delivery = NtfyDelivery(
        send=lambda *a, **k: (sent.append(a), Result())[1], get_channel=lambda n: None
    )
    delivery.now(_loop(), title="t", text="x")
    assert len(sent) == 1


# --- a retried request makes no second reminder (issue #69) ----------------------------


def test_the_same_key_returns_the_first_loop_and_pushes_once():
    kit = _kit()
    first = R.remind("Call back", in_="3h", idempotency_key="k1", now=NOW, **kit)
    # The retry comes later; the relative time is the same request.
    again = R.remind(
        "Call back",
        in_="3h",
        idempotency_key="k1",
        now=NOW + timedelta(minutes=2),
        **kit,
    )
    assert again["id"] == first["id"] and again["replayed"] and "replayed" not in first
    assert len(kit["store"]) == 1 and len(kit["deliver"].calls) == 1


def test_the_same_key_with_another_request_is_refused_not_mapped():
    kit = _kit()
    R.remind("Call back", in_="3h", idempotency_key="k1", now=NOW, **kit)
    for other in (
        dict(title="Call someone else", in_="3h"),
        dict(title="Call back", in_="4h"),
        dict(title="Call back", in_="3h", place="someday"),
    ):
        with pytest.raises(ValueError, match="already used for a different reminder"):
            R.remind(idempotency_key="k1", now=NOW, **{**kit, **other})
    assert len(kit["store"]) == 1


def test_different_keys_and_no_key_make_separate_loops():
    kit = _kit()
    R.remind("A", in_="1h", idempotency_key="a", now=NOW, **kit)
    R.remind("A", in_="1h", idempotency_key="b", now=NOW, **kit)
    R.remind("A", in_="1h", now=NOW, **kit)
    R.remind("A", in_="1h", now=NOW, **kit)
    assert len(kit["store"]) == 4


def test_the_key_survives_the_stored_form():
    from openloops.loops import Loop

    kit = _kit()
    made = R.remind("A", in_="1h", idempotency_key="k", now=NOW, **kit)
    stored = Loop.from_dict(kit["store"][made["id"]].to_dict())
    assert stored.extra["idempotency_key"] == "k"


def test_a_retry_through_tools_with_a_duration_is_replayed(monkeypatch):
    """`ol remind --when 3h --idempotency-key k` goes through `tools.remind`, which turned
    the duration into a time before the fingerprint, so a retry was refused (#185)."""
    from openloops import tools

    monkeypatch.setenv("OPENLOOPS_REMIND_DELIVER", "")
    first = tools.remind("Call back", when="3h", idempotency_key="k1")
    again = tools.remind("Call back", when="3h", idempotency_key="k1")
    assert again["replayed"] is True and again["id"] == first["id"]
    with pytest.raises(ValueError, match="already used"):
        tools.remind("Call back", when="4h", idempotency_key="k1")


def test_a_channel_problem_is_reported_by_the_tick_that_finds_it_only():
    class Saying(FakeDelivery):
        def __init__(self):
            super().__init__()
            self.said = ["todo: no answer: a permission prompt is probably waiting on screen"]

        def problems(self):
            said, self.said = self.said, []
            return said

    kit = dict(store={}, deliver=Saying(), settings=SETTINGS)
    first = R.tick(now=NOW, **kit)
    later = R.tick(now=NOW + timedelta(hours=1), **kit)
    assert first["channel"] == ["todo: no answer: a permission prompt is probably waiting on screen"]
    assert "channel" not in later and "channel" not in R.tick(now=NOW, **_kit())


@pytest.mark.parametrize("hours", [0, 13, -5])
@pytest.mark.parametrize("due", ["9999-01-01", "9999-12-31", "0001-01-02"])
def test_what_remind_takes_it_reads_back_and_brings(tmp_path, due, hours):
    class Settings(R.RemindSettings):
        zone = timezone(timedelta(hours=hours))  # no tz database on Windows

    settings, deliver = Settings(tz="UTC"), FakeDelivery()
    kit = dict(store=R.loops_store(tmp_path), deliver=deliver, settings=settings)
    row = R.remind("Renew", in_="5d", due=due, now=NOW, **kit)
    report = R.tick(now=NOW + timedelta(days=4), **kit)
    assert not report["skipped"] and [c[0] for c in deliver.calls] == ["schedule"]
    assert [r["id"] for r in R.list_loops(store=kit["store"])] == [row["id"]]
    assert R.done(row["id"], now=NOW + timedelta(days=4), **kit)
