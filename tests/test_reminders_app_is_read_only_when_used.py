"""A tick reads the Reminders app only while there is a live receipt for a reminder in it.

The whole path runs for real (openloops' tick, the notices delivery, its Apple Reminders
channel); only the last step, starting ``osascript``, is a stand-in that counts its calls."""

import re
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("notices")

from notices import Notifier  # noqa: E402
from notices.channels.apple_reminders import AppleRemindersChannel  # noqa: E402
from notices.channels.recording import RecordingChannel  # noqa: E402
from notices.openloops import OpenloopsDelivery  # noqa: E402

from openloops import remind as R  # noqa: E402

START = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
MINUTE, HOUR = timedelta(minutes=1), timedelta(hours=1)


class RemindersApp:
    """The app behind ``osascript``: ``items`` is its list, ``{id: ticked}``. A script it
    does not know is kept in ``unknown`` (notices would catch an error raised here)."""

    def __init__(self):
        self.items, self.opened, self.unknown = {}, 0, []

    def __call__(self, cmd, *, input=None, timeout=None):
        assert cmd[0] == "osascript"
        self.opened += 1
        if "make new reminder" in input:
            self.items[f"r{len(self.items) + 1}"] = False
            return list(self.items)[-1]
        if change := re.search(r"set completed of r to (true|false)", input):
            item = re.search(r'reminder id "(\w+)"', input)[1]
            self.items[item] = change[1] == "true"
            return item
        if "completed of reminders" in input:
            return "\n".join(f"{i}\t{str(t).lower()}" for i, t in self.items.items())
        self.unknown.append(input)
        raise ValueError("a script this stand-in does not know")


@pytest.fixture
def world(monkeypatch):
    """``world(channel)`` is ``(app, tick, kit)``, reminders going to ``rec`` or to the app
    (``todo``); both are set up either way."""
    # a real channel is left alone in a test run unless this is set; the app is a stand-in
    monkeypatch.setenv("NOTICES_ALLOW_UNDER_TEST", "1")
    apps = []

    def world(channel):
        app, clock = RemindersApp(), [START]
        apps.append(app)
        channels = [RecordingChannel("rec"), AppleRemindersChannel("todo", run=app)]
        notifier = Notifier(
            {"default": [channel]},
            ledger={},
            channels={c.name: c for c in channels},
            clock=lambda: clock[0],
        )
        kit = dict(
            store={},
            deliver=OpenloopsDelivery(notifier),
            settings=R.RemindSettings(tz="UTC", morning="09:00"),
        )

        def tick(after):
            clock[0] += after
            return R.tick(now=clock[0], is_closed=lambda issue: False, **kit)

        return app, tick, kit

    yield world
    assert not [script for app in apps for script in app.unknown]


def test_the_app_is_never_opened_when_no_reminder_was_put_there(world):
    app, tick, kit = world("rec")
    tick(MINUTE)  # nothing at all yet
    lid = R.remind("Call the bank", in_="30m", now=START, **kit)["id"]
    for _ in range(48):  # waiting, then pushed, then unanswered for a day
        tick(HOUR / 2)
    assert "woke" in [entry["event"] for entry in kit["store"][lid].log]
    R.done(lid, now=START + 25 * HOUR, **kit)
    tick(HOUR)
    assert app.opened == 0


def test_a_reminder_put_there_is_read_and_its_tick_marks_the_loop_done(world):
    app, tick, kit = world("todo")
    lid = R.remind("Water the plants", in_="30m", now=START, **kit)["id"]
    assert app.opened == 1  # it was put there
    tick(HOUR)
    assert app.opened == 2 and kit["store"][lid].open  # read, not ticked yet
    app.items["r1"] = True
    assert tick(HOUR)["replies"]["counts"] == {"done": 1}
    assert kit["store"][lid].state == "completed"


def test_the_app_is_left_alone_again_once_its_last_reminder_is_answered(world):
    # Answered before its push. Closed right after a re-arm, the receipt stays live: #576.
    app, tick, kit = world("todo")
    R.remind("Water the plants", in_="30m", now=START, **kit)
    app.items["r1"] = True
    tick(HOUR)
    opened = app.opened
    for _ in range(24):
        tick(HOUR)
    assert app.opened == opened
