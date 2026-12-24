"""#490: a misheard name is looked up with a command the owner sets, and only then.

The list and the command here are invented: a small script that knows two mistakes. What is
pinned: the capture's words reach the command on standard input and never a command line;
its answer is shown as data, control characters spelled out and long ones cut; a command
that is missing, fails or hangs is said once and ends the run; no setting, no run.
"""

from __future__ import annotations

import json
import sys

import pytest

from openloops import pile_names, tools
from openloops.__main__ import pile_names as command
from openloops.store import config_path

SCRIPT = """
import json, pathlib, sys
words = sys.stdin.buffer.read().decode("utf-8")
with open(sys.argv[1], "a", encoding="utf-8") as log:
    log.write(json.dumps([sys.argv[2:], words]) + "\\n")
if "stop here" in words:
    sys.exit("first line\\nthe list is gone")
for heard, meant in {"blue kettle": "bluettle (or: the kettle)", "caf\\u00e9": "kafe"}.items():
    if heard in words:
        sys.stdout.buffer.write(f"{heard} -> {meant}\\n".encode())
"""


@pytest.fixture
def owner(tmp_path, monkeypatch):
    """An invented names command and a pile of two items."""
    monkeypatch.setenv("OPENLOOPS_PILE_REPO", "me/_pile")
    script, log = tmp_path / "my names.py", tmp_path / "log"
    script.write_text(SCRIPT, encoding="utf-8")
    log.write_text("")

    class Owner:
        pile = [_raw(1, "open the blue kettle"), _raw(2, 'call "$(whoami)"; `id` café')]

        def set(self, value):
            path = config_path()  # a temporary one (conftest)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"pile": {"names": value}}), encoding="utf-8")

        def runs(self):
            return [json.loads(line) for line in log.read_text().splitlines()]

    owner = Owner()
    owner.argv = [sys.executable, str(script), str(log), "--mine"]

    def items(**kw):
        from openloops.pile import parse_item

        assert kw["repo"] == "me/_pile"
        return [parse_item(raw) for raw in owner.pile]

    monkeypatch.setattr("openloops.pile.items", items)
    monkeypatch.setattr("openloops.pile.show", lambda n, **kw: items(**kw)[n - 1])
    return owner


def _raw(n, words):
    from openloops import capture

    marker = capture.capture_marker(capture.capture_key(words), source="voice")
    return {
        "number": n,
        "title": words,
        "body": f"{words}\n\n{marker}",
        "labels": [{"name": "pile"}],
        "createdAt": "2026-12-06T10:00:00Z",
        "url": f"https://github.com/me/_pile/issues/{n}",
    }


def test_no_setting_runs_nothing_and_reads_nothing(owner, monkeypatch, capsys):
    monkeypatch.setattr("openloops.pile.items", lambda **kw: 1 / 0)
    assert tools.pile_names() == {"configured": False, "answers": [], "problem": ""}
    assert "no names command is set" in command()


def test_each_items_words_reach_the_command_on_its_input_only(owner, capsys):
    owner.set(owner.argv)
    out = tools.pile_names()
    assert out["problem"] == "" and out["answers"] == [
        {"number": 1, "answer": "blue kettle -> bluettle (or: the kettle)"},
        {"number": 2, "answer": "café -> kafe"},
    ]
    assert owner.runs() == [
        [["--mine"], "open the blue kettle"],
        [["--mine"], 'call "$(whoami)"; `id` café'],
    ]
    assert command(1) == ""
    assert "#1\n    blue kettle -> bluettle" in capsys.readouterr().out
    assert len(owner.runs()) == 3


def test_a_command_that_fails_is_said_once_and_not_tried_again(owner, capsys):
    owner.set(owner.argv)
    owner.pile = [_raw(1, "blue kettle"), _raw(2, "stop here"), _raw(3, "stop here")]
    with pytest.raises(SystemExit) as stop:
        command()
    assert str(stop.value).endswith("exit 1: the list is gone")
    assert "bluettle" in capsys.readouterr().out  # what it did answer is kept
    assert len(owner.runs()) == 2


@pytest.mark.parametrize(
    "value, said",
    [
        ("no-such-names-command --x", "no-such-names-command: not found"),
        ({"a": 1}, "pile.names is one command"),
        ([["a", "b"]], "pile.names is one command"),
        ("'unclosed", "cannot read pile.names"),
    ],
)
def test_a_command_that_cannot_be_started_is_a_problem_not_a_crash(owner, value, said):
    owner.set(value)
    out = tools.pile_names()
    assert out["answers"] == [] and said in out["problem"]


def test_the_setting_can_be_one_string(owner):
    import shlex

    owner.set(shlex.join(owner.argv))
    assert pile_names.names_command() == owner.argv


def test_a_command_that_hangs_ends_and_a_long_or_hostile_answer_is_tamed():
    def python(code):
        return [sys.executable, "-c", code]

    slow = pile_names.look_up(
        "x", command=python("import time; time.sleep(30)"), timeout=0.5
    )
    assert slow["problem"].endswith("no answer in 0.5 s")
    long = pile_names.look_up("x", command=python("print('a' * 9000)"))["answer"]
    assert long == "a" * pile_names.MAX_ANSWER + "\n(cut here)"
    code = "import sys; sys.stdout.buffer.write(b'\\x1b[2Jq \\xe2\\x80\\xae \\xff')"
    answer = pile_names.look_up("x", command=python(code))["answer"]
    assert answer.startswith("⟨U+001B⟩[2Jq ⟨U+202E⟩")
