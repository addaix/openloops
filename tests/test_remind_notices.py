"""#135: a reminder reaches a ``notices`` channel as it reached ntfy (the notices contract
kit's RecordingChannel; skipped where notices is not installed)."""

from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("notices")

from notices import Notifier  # noqa: E402
from notices.channels.recording import RecordingChannel  # noqa: E402
from notices.openloops import OpenloopsDelivery  # noqa: E402

from openloops import remind as R  # noqa: E402

NOW = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
SETTINGS = R.RemindSettings(tz="UTC", morning="09:00")


def _kit():
    rec = RecordingChannel("rec")
    nf = Notifier({"default": ["rec"]}, ledger={}, channels={"rec": rec})
    return rec, dict(store={}, deliver=OpenloopsDelivery(nf), settings=SETTINGS)


def test_a_reminder_reaches_the_channel_with_its_id_title_and_time():
    rec, kit = _kit()
    lid = R.remind("Call the bank", in_="2h", now=NOW, **kit)["id"]
    sent = rec.outbox[-1]
    assert sent["op"] == "send"
    notice = sent["notice"]
    assert (notice.id, notice.title, notice.reveal) == (lid, "Call the bank", False)
    assert notice.at == NOW + timedelta(hours=2)


def test_done_retracts_it_on_the_channel():
    rec, kit = _kit()
    lid = R.remind("Water the plants", in_="1h", now=NOW, **kit)["id"]
    handle = rec.outbox[-1]["handle"]
    R.done(lid, now=NOW + timedelta(minutes=5), **kit)
    assert rec.outbox[-1] == {"op": "retract", "handle": handle, "reason": "done"}


def test_the_notices_shorthand_names_its_delivery():
    assert isinstance(R.load_deliver("notices"), OpenloopsDelivery)
