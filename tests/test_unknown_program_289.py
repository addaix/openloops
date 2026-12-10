"""The write guard's default for a program no rule names (#289): ``unknown_program``.

``"read"`` (the open world) stays the default; ``"allowlist"`` refuses a program unless a
rule of the guard judges it or :mod:`openloops.read_allowlist` knows it, the list the run
plans' floor (:func:`openloops.command_risk.risk_floor`) reads too. The cases stand in for
a private replay of one day of agent commands (``tests/data/unknown_program_replay.json``).
"""

import json
from pathlib import Path

import pytest

import openloops.command_risk as command_risk
import openloops.predicate_safety as predicate_safety
from openloops import read_allowlist
from openloops.predicate_safety import write_effect

REPLAY = json.loads(
    (Path(__file__).parent / "data" / "unknown_program_replay.json").read_text()
)
CASES = REPLAY["cases"]


def _verdict(command, mode):
    return "refused" if write_effect(command, unknown_program=mode) else "read"


@pytest.mark.parametrize("case", CASES, ids=[c["command"][:50] for c in CASES])
def test_replay_case_in_both_modes(case):
    assert _verdict(case["command"], "read") == case["default"], case["kind"]
    assert _verdict(case["command"], "allowlist") == case["allowlist"], case["kind"]


def test_the_default_is_the_allowlist():
    """The allowlist is on (#289): a program no rule names is refused unless the
    allowlist knows it; ``unknown_program="read"`` is the open world."""
    assert predicate_safety.UNKNOWN_PROGRAM == "allowlist"
    assert write_effect("ffmpeg -i a.mp4 b.mp3") != ""
    assert write_effect("ffmpeg -i a.mp4 b.mp3", unknown_program="read") == ""


def test_the_module_default_is_the_one_switch(monkeypatch):
    monkeypatch.setattr(predicate_safety, "UNKNOWN_PROGRAM", "allowlist")
    assert write_effect("ffmpeg -i a.mp4 b.mp3") == (
        "ffmpeg is not known to only read (#289)"
    )
    assert write_effect("ffmpeg -i a.mp4 b.mp3", unknown_program="read") == ""


def test_an_unknown_mode_is_an_error():
    with pytest.raises(ValueError, match="unknown_program"):
        write_effect("ls", unknown_program="ask")


def test_the_allowlist_never_reads_what_the_default_refuses():
    """The allowlist mode only adds refusals: every case refused by default is refused
    in it too."""
    for case in CASES:
        if case["default"] == "refused":
            assert case["allowlist"] == "refused", case["command"]
    assert REPLAY["replay"]["refused_by_default_read_in_allowlist"] == 0


def test_the_floor_reads_the_same_list():
    """One allowlist: the floor's ``READ_PROGRAMS``/``READ_FORMS`` are the shared ones."""
    assert command_risk.READ_PROGRAMS is read_allowlist.READ_PROGRAMS
    assert command_risk.READ_FORMS is read_allowlist.READ_FORMS
    assert command_risk.risk_floor("seq 3") == ("run", [])
    assert command_risk.risk_floor("crowsnest ledger x")[0] == "run"
    assert command_risk.risk_floor("crowsnest ledger --push")[0] == "show"
    # writers the review found among the first seed stay `show` (#298)
    for writer in (
        "sysctl -w a=1",
        "hostname x",
        "plutil -convert xml1 f",
        "annals ls",
    ):
        assert command_risk.risk_floor(writer)[0] == "show", writer


@pytest.mark.parametrize(
    "command",
    [
        "timeout 60 ffmpeg -i a b",  # the wrapped program, after a duration
        "env -u KEY ffmpeg -i a b",  # after an option's value
        "sudo -u someone ffmpeg -i a b",
        "xargs ffmpeg -i",
        "FFMPEG -i a b",  # a capitalised name runs the same file on a Mac
        "ls | ffmpeg -i - b.mp3",
        "echo $(ffmpeg -i a b)",
        "bash -c 'ffmpeg -i a b'",
        "timeout 5 bash -c 'ffmpeg -i a b'",
        "ruff check -qo out.txt",  # a refused short option inside a group
        "xattr -cr app",
        "crowsnest usage --probe",
        "crowsnest claims --recover 3",
    ],
)
def test_allowlist_refuses(command):
    assert write_effect(command, unknown_program="allowlist"), command
