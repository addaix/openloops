"""#357: what the three reviews of #352 left open in the write guard and the checks."""

import pytest

from openloops.egress import redact_credentials
from openloops.obligations import _evidence
from openloops.predicate_safety import (
    _simple_commands,
    _simple_commands_lenient,
    write_effect,
)


@pytest.mark.parametrize(
    "command",
    [
        "cat <<EOF\n$(echo x #)\ntouch m1)\nEOF",  # a comment hides the close
        "cat <<EOF\n$(: <<'Y'\nY\ntouch n6)\nEOF",  # a nested here-document
        "cat <<EOF\n$(echo a\ntouch n7)\nEOF",  # a line break in the span
    ],
)
def test_a_body_span_a_paren_count_cannot_follow_is_refused(command):
    assert write_effect(command)


@pytest.mark.parametrize(
    "command",
    [
        "cat <<EOF\nhi $(date -u)\nEOF",
        "cat <<EOF\n${#x} and $(git rev-parse --short HEAD)\nEOF",
        "cat <<'EOF'\n$(echo x #)\ntouch m1)\nEOF",  # quoted: nothing expands
    ],
)
def test_an_ordinary_body_still_reads(command):
    assert not write_effect(command)


def test_a_check_output_never_keeps_a_credential():
    token = "ghp_" + "a" * 36
    shown = _evidence(f"GITHUB_TOKEN={token}", "ok")
    assert token not in shown and "[withheld: github_token]" in shown
    assert redact_credentials("AKIA" + "IOSFODNN7EXAMPLE") == "AKIAIOSFODNN7EXAMPLE"


def test_both_readings_say_an_arithmetic_they_cannot_read():
    tokens = ["echo", "x$", "((", "1", ")"]
    strict = _simple_commands(tokens)[1]
    assert strict and _simple_commands_lenient(tokens)[1] == strict
    assert _simple_commands_lenient(["echo", "x"])[1] == ""
