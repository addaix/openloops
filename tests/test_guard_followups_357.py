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


# ------------------------------------------------------------------- #366


def test_a_jwt_after_bearer_never_shows_its_signature():
    part = "eyJ" + "h" * 20  # built here: no key-shaped literal in the repo
    sig = "S" * 43
    token = f"{part}.{'eyJ' + 'p' * 30}.{sig}"
    for text in (f"Authorization: Bearer {token}", f"token={token} done"):
        shown = redact_credentials(text)
        assert sig not in shown and "[withheld: json_web_token]" in shown
        assert _evidence(text).count(sig) == 0


def test_a_pgp_private_key_block_is_found_and_withheld_whole():
    from openloops.egress import scrub

    body = "lQOYBF" + "Q" * 300
    head, foot = "PGP PRIVATE KEY BLOCK", "PGP PRIVATE KEY BLOCK"
    block = f"{DASHES}BEGIN {head}{DASHES}\n\n{body}\n{DASHES}END {foot}{DASHES}\nafter"
    shown = redact_credentials(block)
    assert body[:20] not in shown and shown.endswith(
        "[withheld: private_key_block]\nafter"
    )
    assert body[:20] not in redact_credentials(
        f"{DASHES}BEGIN {head}{DASHES}\n{body}"
    )  # no END
    with pytest.raises(ValueError):
        scrub(block)


# ------------------------------------------------------------------- #379


def _b64(n, c="x"):
    return (
        c * n
    )  # base64url-shaped filler, built here: no key-shaped literal in the repo


def test_the_jwt_pattern_stays_linear_on_a_crafted_run():
    import time

    from openloops.egress import CREDENTIAL_PATTERNS

    jwt = dict(CREDENTIAL_PATTERNS)["json_web_token"]
    # 200 KB each: with \b each "eyJ" of the first was a fresh start scanning to the end
    runs = (
        "-eyJ" * 50_000,
        "eyJ-" * 50_000,
        "--eyJ" * 40_000,
        "x--eyJ" * 33_000,
        "-eyJ" + "x" * 12 + "." * 50_000,
        "." * 200_000,
        "\\neyJ" * 40_000,  # #382: each start after an escape scans only its own run
        "\x1b[0meyJ" * 25_000,
        "\x1b[0meyJ" + "x" * 200_000,
        "\\n" + "eyJ" * 66_000,
        "eyJ" + "x" * 12 + "." + "y" * 12 + "." + "z." * 100_000,  # #409: the tail
        ("eyJ" + "x" * 12 + "." + "y" * 12 + ".") * 7_000,
        "\\n-eyJ" * 33_000,
        "\x1b[31m--eyJ" * 20_000,
        "\x1b[0m" + "-" * 200_000 + "eyJ",
    )
    for crafted in runs:
        start = time.perf_counter()
        jwt.search(crafted)
        assert time.perf_counter() - start < 1.0


@pytest.mark.parametrize(
    "token",
    [
        "eyJ"
        + _b64(20)
        + "."
        + _b64(30)
        + "."
        + _b64(40),  # a payload that is not JSON
        "eyJ"
        + _b64(20)
        + ".."
        + _b64(16)
        + "."
        + _b64(40)
        + "."
        + _b64(22),  # a JWE, alg dir
        "eyJ"
        + _b64(20)
        + "."
        + _b64(30)
        + "."
        + _b64(16)
        + "."
        + _b64(40)
        + "."
        + _b64(22),
        "ewog"
        + _b64(20)
        + "."
        + "eyJ"
        + _b64(30)
        + "."
        + _b64(40),  # a pretty-printed header
    ],
)
def test_more_token_shapes_are_withheld_whole(token):
    shown = redact_credentials(f"x {token} y")
    assert shown == "x [withheld: json_web_token] y"


def test_a_standard_base64_signature_is_withheld_whole():
    sig = _b64(20, "A") + "+" + _b64(10, "B") + "/" + _b64(12, "C") + "=="
    token = "eyJ" + _b64(20) + ".eyJ" + _b64(30) + "." + sig
    assert redact_credentials(f"{token} end") == "[withheld: json_web_token] end"


@pytest.mark.parametrize(
    "head, foot",
    [
        (
            f"{DASHES}BEGIN PGP SECRET KEY BLOCK{DASHES}",
            f"{DASHES}END PGP SECRET KEY BLOCK{DASHES}",
        ),
        (
            f"{DASHES[:4]} BEGIN SSH2 ENCRYPTED PRIVATE KEY {DASHES[:4]}",
            f"{DASHES[:4]} END SSH2 ENCRYPTED PRIVATE KEY {DASHES[:4]}",
        ),
    ],
)
def test_more_key_blocks_are_found_and_withheld_whole(head, foot):
    from openloops.egress import scrub

    body = "AAAAB3" + "Q" * 300
    block = f"{head}\nComment: x\n{body}\n{foot}\nafter"
    assert redact_credentials(block) == "[withheld: private_key_block]\nafter"
    with pytest.raises(ValueError):
        scrub(block)


def test_a_public_key_block_is_not_withheld():
    block = f"{DASHES}BEGIN PGP PUBLIC KEY BLOCK{DASHES}\nmQEN{'Q' * 50}\n{DASHES}END PGP PUBLIC KEY BLOCK{DASHES}"
    assert redact_credentials(block) == block


@pytest.mark.parametrize(
    "text",
    [
        "eyJ" + _b64(20) + "...",  # a header alone, cut with an ellipsis
        "eyJ" + _b64(20) + ".json.bak",  # a file named after a header
        "id-eyJ"
        + _b64(20)
        + ".eyJ"
        + _b64(30)
        + "."
        + _b64(40),  # glued to a longer string
    ],
)
def test_what_is_not_a_token_is_left_alone(text):
    assert redact_credentials(text) == text


@pytest.mark.parametrize(
    "dashes", ["-", "--", "---"]
)  # a removed diff line, a "--" separator
def test_a_token_after_dashes_is_withheld(dashes):
    token = "eyJ" + _b64(20) + ".eyJ" + _b64(30) + "." + _b64(40)
    shown = redact_credentials(f"@@\n{dashes}{token}\n+x")
    assert shown == f"@@\n{dashes}[withheld: json_web_token]\n+x"


@pytest.mark.parametrize(
    "head", ["eyAi", "ewoJ"]
)  # '{ "' and a tab-indented pretty print
def test_more_header_shapes_are_withheld(head):
    token = head + _b64(20) + ".eyJ" + _b64(30) + "." + _b64(40)
    assert redact_credentials(token) == "[withheld: json_web_token]"


# ------------------------------------- #382: a JWT after a JSON escape or a colour code

_JWT_382 = "eyJ" + _b64(20) + "." + _b64(30, "y") + "." + _b64(40, "z")


@pytest.mark.parametrize(
    "before",
    ["\\n", "\\t", "\\r", '"text": "a\\n', "\x1b[32m", "\x1b[1;31m", "\x1b[0m",
     "\x1b[38;5;208m", "\x1b[m", "\\n-", "\\n--", "\\n---", "\x1b[31m-", "\x1b[31m--",
     "\x1b[31m---", "\x1b[32m+", "-", "--", "---", "a -", "\n-"],
)  # fmt: skip
def test_a_token_after_a_json_escape_or_a_colour_code_is_withheld(before):
    from openloops.egress import find_credentials, redact_credentials

    assert find_credentials(before + _JWT_382), repr(before)
    assert _JWT_382 not in redact_credentials(before + _JWT_382)


@pytest.mark.parametrize(
    "before",
    ["n", "xm", "0m", "[0m", "\x1b[0", "ab", "id-", "x--", "----", "\\n----", "n-"],
)
def test_a_token_glued_to_a_word_is_still_left_alone(before):
    from openloops.egress import find_credentials

    assert not find_credentials(before + _JWT_382), repr(before)


# ------------------------------------------- #409: tokens joined by a "." are all withheld


def _jwt_409(c, kind="jws"):
    """A JWS, a five-part JWE, or a JWE with alg "dir" (an empty second part)."""
    head, low, up = "eyJ" + _b64(12, c), _b64(12, c), _b64(12, c.upper())
    if kind == "jwe":
        return f"{head}.{low}.{up}.{low}.{up}"
    if kind == "dir":
        return f"{head}..{low}.{up}.{low}"
    return f"{head}.{up}.{low}+/+"


@pytest.mark.parametrize("join", [".", "+.", "..", ".-", "=."])
@pytest.mark.parametrize(
    "kinds", [("jws",) * 3, ("jwe", "dir", "jws"), ("dir", "dir", "jwe")]
)
def test_tokens_joined_by_a_dot_are_all_withheld(join, kinds):
    from openloops.egress import redact_credentials

    tokens = [_jwt_409(c, kind) for c, kind in zip("adg", kinds)]
    out = redact_credentials(join.join(tokens))
    for part in ("aaaa", "AAAA", "dddd", "DDDD", "gggg", "GGGG", "+/+"):
        assert part not in out, (join, kinds, part, out)


def test_a_token_then_a_sentence_keeps_the_sentence():
    from openloops.egress import redact_credentials

    for end in (". Then we left.", "... Then we left.", ".\nThen we left."):
        out = redact_credentials("the token " + _jwt_409("a") + end)
        assert out.endswith(end), out
