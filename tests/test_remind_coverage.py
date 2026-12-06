"""Coverage for the reminder tick (`remind`): settings, the ntfy channel's failures, the
store's bad entries and the replies that go wrong.

The tick runs unattended on a timer, so what it does when a channel is down, a loop file
is bad or a reply cannot be applied is the behaviour that matters: log it, change nothing
it cannot change, and let the next tick try again.
"""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from openloops import remind as R
from openloops.loops import Loop

NOW = datetime(2026, 12, 5, 15, 0, tzinfo=timezone.utc)
SETTINGS = R.RemindSettings(tz="UTC", morning="09:00")


def _loop(lid="loop-a", **kw):
    return Loop(id=lid, title="t", state="submitted", created=NOW.isoformat(), **kw)


# ----------------------------------------------------------------------- settings


def test_settings_are_read_from_the_environment():
    s = R.RemindSettings.from_env(
        {
            "OPENLOOPS_REMIND_CHANNEL": "ntfy:topic",
            "OPENLOOPS_REMIND_HORIZON_HOURS": "12",
            "OPENLOOPS_TZ": "Europe/Paris",
            "OPENLOOPS_REMIND_MORNING": "07:30",
            "OPENLOOPS_REMIND_DELIVER": "pkg.mod:make",
        }
    )
    assert (s.channel, s.horizon_hours, s.tz) == ("ntfy:topic", 12.0, "Europe/Paris")
    assert (s.morning, s.deliver) == ("07:30", "pkg.mod:make")
    assert R.RemindSettings.from_env({}) == R.RemindSettings()


def test_an_unknown_time_zone_is_a_clear_error():
    with pytest.raises(ValueError, match="unknown time zone 'Mars/Base'"):
        R.RemindSettings(tz="Mars/Base").zone


# ------------------------------------------------------------------ the ntfy channel


class _Result:
    def __init__(self, ok=True, error=""):
        self.ok, self.error = ok, error


def _channel(send):
    return R.NtfyDelivery("ntfy:t", send=send, get_channel=lambda name: None)


def test_a_send_that_raises_or_is_refused_is_a_delivery_error():
    def boom(*a, **k):
        raise ConnectionError("offline")

    with pytest.raises(R.DeliveryError, match="ConnectionError: offline"):
        _channel(boom).now(_loop(), title="t", text="x")
    with pytest.raises(R.DeliveryError, match="the channel refused"):
        _channel(lambda *a, **k: _Result(False)).now(_loop(), title="t", text="x")
    with pytest.raises(R.DeliveryError, match="rate limited"):
        _channel(lambda *a, **k: _Result(False, "rate limited")).now(
            _loop(), title="t", text="x"
        )


def test_cancel_goes_through_the_channel_and_its_failure_is_a_delivery_error():
    cancelled = []
    channel = SimpleNamespace(
        parse_ref=lambda topic: topic,
        cancel=lambda ref, lid: cancelled.append((ref, lid)),
    )
    ok = R.NtfyDelivery(
        "ntfy:t", send=lambda *a, **k: None, get_channel=lambda n: channel
    )
    ok.cancel(_loop())
    assert cancelled == [("t", "loop-a")]

    def no_channel(name):
        raise LookupError("no such channel")

    bad = R.NtfyDelivery("ntfy:t", send=lambda *a, **k: None, get_channel=no_channel)
    with pytest.raises(R.DeliveryError, match="no such channel"):
        bad.cancel(_loop())


# ------------------------------------------------------------------------ the store


def test_the_loops_store_refuses_a_key_that_is_not_the_loops_id_and_deletes():
    store = R.LoopsStore({})
    loop = _loop()
    with pytest.raises(KeyError, match="is not the loop's id"):
        store["other"] = loop
    store[loop.id] = loop
    del store[loop.id]
    assert list(store) == []


def test_a_loop_file_that_holds_another_id_or_is_unreadable_is_skipped():
    files = {}
    store = R.LoopsStore(files)
    store["loop-a"] = _loop("loop-a")
    files["loop-b.json"] = json.dumps(_loop("loop-c").to_dict())
    files["loop-d.json"] = "{not json"
    loops, skipped = R._load(store)
    assert [lp.id for lp in loops] == ["loop-a"]
    assert any("holds loop-c" in s for s in skipped) and any(
        "loop-d" in s for s in skipped
    )


# ---------------------------------------------------------------------- issue_closed


@pytest.mark.parametrize(
    "code, out, expected",
    [
        (0, "CLOSED\n", True),
        (0, "open\n", False),
        (0, "weird", None),
        (1, "CLOSED", None),
    ],
)
def test_issue_closed_reads_the_state_gh_gives(monkeypatch, code, out, expected):
    import subprocess

    monkeypatch.setattr(
        subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=code, stdout=out)
    )
    assert R.issue_closed("me/r#1") is expected


def test_issue_closed_is_unknown_when_gh_is_missing_or_slow(monkeypatch):
    import subprocess

    for exc in (OSError("no gh"), subprocess.TimeoutExpired("gh", 30)):

        def run(*a, _exc=exc, **k):
            raise _exc

        monkeypatch.setattr(subprocess, "run", run)
        assert R.issue_closed("me/r#1") is None


# ------------------------------------------------------------------------ replies


class _Channel:
    def __init__(self, replies=(), *, replies_raise=False, ack_raise=False):
        self.pending, self.acked = list(replies), []
        self.replies_raise, self.ack_raise = replies_raise, ack_raise

    def replies(self):
        if self.replies_raise:
            raise RuntimeError("inbox down")
        return self.pending

    def ack(self, keys):
        if self.ack_raise:
            raise RuntimeError("ack down")
        self.acked.extend(keys)


def _apply(channel, store):
    return R.apply_replies(channel, store=store, settings=SETTINGS, now=NOW)


def test_a_channel_that_cannot_list_its_replies_stops_only_that_step():
    out = _apply(_Channel(replies_raise=True), {})
    assert (
        out["counts"] == {} and "replies: RuntimeError: inbox down" in out["errors"][0]
    )


def test_a_reply_with_no_key_is_ignored_and_one_for_a_missing_loop_is_acknowledged():
    channel = _Channel(
        [
            {"type": "done", "loop": "loop-a"},
            {"key": "k1", "type": "done", "loop": "gone"},
        ]
    )
    out = _apply(channel, {})
    assert out["counts"] == {"unknown": 1} and channel.acked == ["k1"]


def test_a_reply_that_cannot_be_applied_is_not_acknowledged(monkeypatch):
    store = {"loop-a": _loop()}
    channel = _Channel(
        [{"key": "k1", "type": "snooze", "loop": "loop-a", "value": "1h"}]
    )

    def broken(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(R, "_settle", broken)
    out = _apply(channel, store)
    assert channel.acked == []
    assert "loop-a: snooze: RuntimeError: disk full" in out["errors"][0]


def test_a_failing_ack_is_reported_not_raised():
    channel = _Channel([{"key": "k1", "type": "done", "loop": "gone"}], ack_raise=True)
    out = _apply(channel, {})
    assert (
        out["counts"] == {"unknown": 1}
        and "ack: RuntimeError: ack down" in out["errors"][0]
    )


def test_a_snooze_reply_with_a_bad_length_falls_back_to_an_hour():
    assert R._snooze_until("never", NOW, SETTINGS) == NOW + timedelta(hours=1)
    assert R._snooze_until("tomorrow", NOW, SETTINGS) > NOW


def test_the_loop_lookup_names_what_it_matched_when_it_is_ambiguous_or_absent():
    store = {"loop-ab1": _loop("loop-ab1"), "loop-ab2": _loop("loop-ab2")}
    with pytest.raises(KeyError, match="matches 2 loops"):
        R.find(store, "ab")
    with pytest.raises(KeyError, match="no loop 'zz'"):
        R.find(store, "zz")
