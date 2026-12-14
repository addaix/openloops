"""A hidden reminder's push can still be acted on, without saying what it is about.

What it pins: the public part of a push names the loop's GTD list, a short id and a link
to the loop behind sign-in, and never its title, project or issue; a delivery that takes
``public=`` gets it, an older one does not; the settings refuse a link that is not https;
the board's Needs me data carries the reminders still to come (not counted), scrubbed like
the rows; and the page's ``#needs?loop=ID`` shows that loop first, or says it is not on
the board yet.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from openloops import board, needs_me as N, remind as R
from openloops import loops as L

UTC = timezone.utc
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
OPEN = "https://board.example/api/openloops/board/#needs?loop={id}"


def _loop(title="Call Dr Smith about the scan", **kw):
    kw.setdefault("id", "loop-20261214-c5f66d")
    return L.new_loop(title, now=NOW, **kw)


def test_the_public_part_says_what_to_do_and_nothing_about_the_loop():
    loop = _loop(project="Acme client", contexts=("@phone",))
    loop = L.Loop.from_dict(
        {**loop.to_dict(), "done_when": {"issue": "acme/secret#12"}}
    )
    p = R.public_push(loop, R.RemindSettings(open_url=OPEN), late_minutes=30)
    assert p["title"] == "Reminder: next action"
    assert p["text"].startswith("Tap to open it on your board (c5f66d).")
    assert "late by 30 min" in p["text"]
    assert p["url"] == OPEN.replace("{id}", "loop-20261214-c5f66d")
    short = R.public_push(
        loop, R.RemindSettings(open_url=OPEN.replace("{id}", "{short}"))
    )
    assert short["url"].endswith("loop=c5f66d")
    shown = p["title"] + p["text"] + p["url"]
    for secret in ("Smith", "scan", "Acme", "acme/secret", "phone"):
        assert secret not in shown


def test_without_a_link_the_text_names_the_command():
    p = R.public_push(_loop(), R.RemindSettings())
    assert p["url"] is None and p["text"].endswith("On the Mac: ol loop c5f66d")


def test_the_link_must_be_https_and_a_bad_one_never_stops_the_reminders(capsys):
    with pytest.raises(ValueError, match="https"):
        R.RemindSettings(open_url="http://board.example/{id}")
    env = {"OPENLOOPS_REMIND_OPEN_URL": OPEN}
    assert R.RemindSettings.from_env(env).open_url == OPEN
    bad = R.RemindSettings.from_env({"OPENLOOPS_REMIND_OPEN_URL": "http://x/{id}"})
    assert bad.open_url is None and "without a link" in capsys.readouterr().err


def test_an_unreadable_settings_file_drops_only_the_link(tmp_path, monkeypatch, capsys):
    cfg = tmp_path / "c.json"
    cfg.write_text("{not json")
    monkeypatch.setenv("OPENLOOPS_CONFIG", str(cfg))
    monkeypatch.delenv("OPENLOOPS_REMIND_OPEN_URL", raising=False)
    assert R.RemindSettings.from_env().open_url is None
    assert "without a link" in capsys.readouterr().err


def test_ol_loop_shows_one_loop_by_its_short_id():
    store = {}
    made = R.remind("Listen", in_="2h", store=store, deliver=_Takes(),
                    settings=R.RemindSettings(tz="UTC"), now=NOW)  # fmt: skip
    short = made["id"].rsplit("-", 1)[-1]
    row = R.show_loop(short, store=store)
    assert row["id"] == made["id"] and row["log"]


def test_a_deliver_that_cannot_carry_the_link_is_not_told_to_tap():
    class Plain:  # neither redacts nor takes public=
        def __init__(self):
            self.calls = []

        def schedule(self, loop, *, at, title, text, **kw):
            self.calls.append(text)

        def now(self, loop, *, title, text, **kw):
            self.calls.append(text)

    d = Plain()
    R.remind("Call Dr Smith", in_="2h", store={}, deliver=d,
             settings=R.RemindSettings(tz="UTC", open_url=OPEN), now=NOW)  # fmt: skip
    assert (
        "Tap" not in d.calls[-1]
        and "ol loop" in d.calls[-1]
        and "Smith" not in d.calls[-1]
    )


def test_the_settings_file_gives_the_link(tmp_path, monkeypatch):
    cfg = tmp_path / "c.json"
    cfg.write_text(json.dumps({"remind": {"deliver": "notices", "open_url": OPEN}}))
    monkeypatch.setenv("OPENLOOPS_CONFIG", str(cfg))
    monkeypatch.delenv("OPENLOOPS_REMIND_OPEN_URL", raising=False)
    assert R.RemindSettings.from_env().open_url == OPEN
    assert R.configured_deliver() == "notices"


class _Takes:
    """A redacting delivery that takes ``public=``, like notices'."""

    redacts = True

    def __init__(self):
        self.calls = []

    def schedule(self, loop, *, at, title, text, public=None):
        self.calls.append(("schedule", title, text, public))

    def now(self, loop, *, title, text, public=None):
        self.calls.append(("now", title, text, public))

    def cancel(self, loop):
        self.calls.append(("cancel",))


class _Older(_Takes):
    """A delivery from before ``public=``: it must still be called the old way."""

    def schedule(self, loop, *, at, title, text):
        self.calls.append(("schedule", title, text, None))

    def now(self, loop, *, title, text):
        self.calls.append(("now", title, text, None))


@pytest.mark.parametrize("cls", [_Takes, _Older])
def test_a_delivery_gets_public_only_when_it_takes_it(cls):
    deliver = cls()
    settings = R.RemindSettings(tz="UTC", open_url=OPEN)
    R.remind(
        "Call Dr Smith", in_="2h", store={}, deliver=deliver, settings=settings, now=NOW
    )
    op, title, text, public = deliver.calls[-1]
    assert (
        op == "schedule" and title == "Call Dr Smith"
    )  # a redacting channel: the real title
    if cls is _Takes:
        assert public["title"] == "Reminder: next action" and public["url"].startswith(
            "https://"
        )
    else:
        assert public is None


def test_a_revealed_loop_hands_over_no_public_part():
    deliver = _Takes()
    settings = R.RemindSettings(tz="UTC", open_url=OPEN)
    R.remind(
        "Stretch",
        in_="2h",
        reveal=True,
        store={},
        deliver=deliver,
        settings=settings,
        now=NOW,
    )
    assert deliver.calls[-1][3] is None


def test_the_board_carries_reminders_to_come_uncounted_and_scrubbed():
    soon = _loop(id="l-soon", remind_at="2026-12-14T18:00:00Z")
    far = _loop("Far", id="l-far", remind_at="2026-12-30T09:00:00Z")
    key = _loop("token ghp_" + "a" * 36, id="l-key", remind_at="2026-12-14T19:00:00Z")
    store = {lp.id: lp for lp in (soon, far, key)}
    data = N.needs_me(
        sources={"loops": N._loops_source(store, R.RemindSettings(tz="UTC"))}, now=NOW
    )
    assert [r["ref"] for r in data["coming"]] == ["l-soon", "l-key"]
    assert data["total"] == 0  # not counted as needing you
    out = N.scrubbed(data)
    assert [r["ref"] for r in out["coming"]] == ["l-soon"] and out["held"] == 1


def _needs_block():
    page = (board.board_dir() / "index.html").read_text(encoding="utf-8")
    return page[
        page.index("/* ---------- Needs me (#387)") : page.index("const defaultView")
    ]


@pytest.mark.parametrize(
    "hash_, expect",
    [
        ("#needs?loop=l-soon", ["This reminder", "Listen: digest"]),
        ("#needs?loop=l-gone", ["This reminder", "ol loop l-gone"]),
        ("#needs?loop=soon", ["This reminder", "Listen: digest"]),  # the short id
        ("#needs?loop=x%3B%20curl%20evil%7Csh", []),  # not a loop id: nothing offered
        ("#needs", []),
    ],
)
def test_the_page_opens_the_tapped_reminder_first(hash_, expect):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed: the behaviour check needs it")
    data = {
        "at": "2026-12-14T12:00:00Z", "rows": [], "counts": {}, "labels": {}, "sources": {},
        "coming": [N._row("loops", "l-soon", kind="loop", tier="coming", title="Listen: digest",
                          why="reminds you at 2026-12-14T18:00:00Z", act="ol done l-soon")],
    }  # fmt: skip
    script = (
        "const texts = [];\n"
        "const el = (tag, attrs, ...kids) => ({tag, attrs, kids: kids.flat().filter(k => k != null)});\n"
        "const flat = n => typeof n === 'string' ? [n] : (n && n.kids ? n.kids.flatMap(flat) : []);\n"
        "const copy = () => null, ago = () => 'now', render = () => null;\n"
        f"const location = {{hash: {json.dumps(hash_)}}};\n"
        + _needs_block()
        + f"\nNEEDS = needsData({json.dumps(data)});\n"
        "const m = {replaceChildren: n => texts.push(...flat(n))};\n"
        "viewNeeds(m);\nconsole.log(JSON.stringify(texts));\n"
    )
    out = subprocess.run(
        [node, "-e", script], capture_output=True, text=True, timeout=30
    )
    assert out.returncode == 0, out.stderr
    shown = " ".join(json.loads(out.stdout))
    for words in expect:
        assert words in shown, shown
    if not expect:
        assert "This reminder" not in shown
