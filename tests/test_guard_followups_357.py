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
        "cat <<EOF\n$( (true)#) ignored\ntouch m\n)\nEOF",  # a # right after )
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


DASHES = "-" * 5  # no key-shaped literal in the repo


def test_a_private_key_and_a_bearer_token_are_withheld_whole():
    body = "MIIEow" + "A" * 300
    shown = _evidence(
        f"{DASHES}BEGIN RSA PRIVATE KEY{DASHES}\n{body}\n{DASHES}END RSA PRIVATE KEY{DASHES}"
    )
    assert body[:20] not in shown and "[withheld: private_key_block]" in shown
    assert body[:20] not in _evidence(
        f"{DASHES}BEGIN OPENSSH PRIVATE KEY{DASHES}\n{body}"
    )  # no END
    assert "abcdef" not in _evidence("Authorization: Bearer abcdef0123456789xyz")


def test_an_injected_checks_raw_output_is_redacted_too():
    from openloops import obligations

    token = "ghp_" + "b" * 36
    state, evidence = obligations._verdict(
        command="true", verify_text="`true`", owner="acme", trusted_owners=frozenset({"acme"}),
        verify=True, run_predicate=lambda c: (None, f"no status; {token}"),
        write_guard=lambda c: "",
    )  # fmt: skip
    assert token not in evidence
