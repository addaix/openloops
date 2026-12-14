"""Another reminder channel, named without code, and the replies it brings back.

A channel named ``module:factory`` (env or the settings file) replaces ntfy; one that
``redacts`` gets the real title; one with ``replies``/``ack`` has the person's taps on a
push (Done, Snooze, Drop) applied by the tick, each exactly once.
"""

import json
from datetime import datetime, timedelta, timezone

import pytest

from openloops import remind as R

from test_remind import FakeDelivery

NOW = datetime(2026, 12, 5, 15, 0, tzinfo=timezone.utc)
SETTINGS = R.RemindSettings(tz="UTC", morning="09:00")


class Replying(FakeDelivery):
    """A channel that redacts on its own and reports what the person tapped."""

    redacts = True

    def __init__(self, replies=(), *, fail_ack=False):
        super().__init__()
        self.pending = list(replies)
        self.acked = []
        self.fail_ack = fail_ack

    def replies(self):
        return [r for r in self.pending if r["key"] not in self.acked]

    def ack(self, keys):
        if self.fail_ack:
            raise RuntimeError("inbox down")
        self.acked.extend(keys)


def _made(deliver, title="Buy milk", *, store=None, **kw):
    store = {} if store is None else store
    made = R.remind(
        title, in_="2h", store=store, deliver=deliver, settings=SETTINGS, now=NOW, **kw
    )
    return store, made["id"]


def test_a_channel_that_redacts_gets_the_real_title_even_without_reveal():
    plain, redacting = FakeDelivery(), Replying()
    _made(plain)
    _made(redacting)
    assert plain.calls[-1][3].startswith(SETTINGS.generic_title)
    assert "milk" not in plain.calls[-1][3] + plain.calls[-1][4]
    assert redacting.calls[-1][3] == "Buy milk"


def test_done_on_a_push_closes_the_loop_once_and_withdraws_the_push():
    deliver = Replying()
    store, lid = _made(deliver)
    deliver.pending = [{"key": "inbox:1", "type": "done", "loop": lid}]
    out = R.tick(store=store, deliver=deliver, settings=SETTINGS, now=NOW)
    loop = store[lid]
    assert out["replies"]["counts"] == {"done": 1}
    assert loop.state == "completed" and loop.log[-2]["reply"] == "inbox:1"
    assert ("cancel", lid) in deliver.calls and deliver.acked == ["inbox:1"]

    # The same tap read again (an ack that never reached the inbox): nothing more happens.
    deliver.acked.clear()
    again = R.tick(store=store, deliver=deliver, settings=SETTINGS, now=NOW)
    assert again["replies"]["counts"] == {"repeated": 1} and store[lid] == loop


def test_snooze_tomorrow_brings_it_back_next_morning_and_reschedules():
    deliver = Replying()
    store, lid = _made(deliver)
    deliver.pending = [{"key": "k", "type": "snooze", "loop": lid, "value": "tomorrow"}]
    R.tick(store=store, deliver=deliver, settings=SETTINGS, now=NOW)
    loop = store[lid]
    assert loop.remind_at == "2026-12-06T09:00:00Z" and loop.snoozes == 1
    assert deliver.calls[-1][0] == "schedule"


def test_snooze_for_an_hour_and_drop():
    deliver = Replying()
    store, a = _made(deliver, "A")
    _, b = _made(deliver, "B", store=store)
    deliver.pending = [
        {"key": "1", "type": "snooze", "loop": a, "value": "1h"},
        {"key": "2", "type": "cancel", "loop": b},
    ]
    R.tick(store=store, deliver=deliver, settings=SETTINGS, now=NOW)
    assert store[a].remind_at == R._loops.iso(NOW + timedelta(hours=1))
    assert store[b].state == "canceled"


def test_replies_for_unknown_or_closed_loops_are_acknowledged_and_counted():
    deliver = Replying()
    store, lid = _made(deliver)
    R.done(lid, store=store, deliver=deliver, settings=SETTINGS, now=NOW)
    deliver.pending = [
        {"key": "a", "type": "done", "loop": lid},
        {"key": "b", "type": "done", "loop": "loop-gone"},
        {"key": "c", "type": "explode", "loop": lid},
    ]
    out = R.apply_replies(deliver, store=store, settings=SETTINGS, now=NOW)
    assert out["counts"] == {"already-closed": 1, "unknown": 2}
    assert deliver.acked == ["a", "b", "c"]


def test_a_reply_inbox_that_fails_never_stops_the_tick():
    class Down(Replying):
        def replies(self):
            raise RuntimeError("offline")

    deliver = Down()
    store, lid = _made(deliver)
    out = R.tick(store=store, deliver=deliver, settings=SETTINGS, now=NOW)
    assert out["replies"]["errors"] == ["replies: RuntimeError: offline"]
    assert "actions" in out


def test_a_channel_without_replies_leaves_the_tick_as_it_was():
    out = R.tick(store={}, deliver=FakeDelivery(), settings=SETTINGS, now=NOW)
    assert "replies" not in out


def test_the_channel_is_named_by_env_or_by_the_settings_file(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "configured_deliver", lambda: None)
    settings = R.RemindSettings.from_env(
        {"OPENLOOPS_REMIND_DELIVER": "test_remind_replies:Replying"}
    )
    _, deliver, _ = R._resolve({}, None, settings)
    assert isinstance(deliver, Replying)
    monkeypatch.undo()

    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"remind": {"deliver": "test_remind_replies:Replying"}}))
    assert R.configured_deliver(path=cfg) == "test_remind_replies:Replying"
    assert R.configured_deliver(path=tmp_path / "none.json") is None
    cfg.write_text("{not json")
    with pytest.raises(ValueError, match="cannot read the remind settings"):
        R.configured_deliver(path=cfg)


def test_a_channel_that_cannot_load_says_where_it_was_named():
    with pytest.raises(ValueError, match="OPENLOOPS_REMIND_DELIVER"):
        R.load_deliver("no_such_module_here:make")
