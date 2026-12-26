"""Egress rules. Every credential fixture is built by concatenation at runtime.

That is not stylistic: ``tests/test_egress_repo.py`` scans every tracked file in this
repository with the same patterns, so a literal credential in a test would be a
violation of the rule the test exists to prove.
"""

import pytest

from openloops.egress import (
    FOREIGN_HOME,
    CredentialFound,
    apply_aliases,
    default_aliases,
    find_absolute_paths,
    find_credentials,
    rewrite_paths,
    scan,
    scrub,
)

HOME = "/Us" + "ers/someone"


def make(kind: str) -> str:
    """A credential-shaped string, assembled so no literal exists in this file."""
    return {
        "aws": "AK" + "IA" + "B" * 16,
        "github": "gh" + "p_" + "A" * 36,
        "github_pat": "github" + "_pat_" + "B" * 30,
        "anthropic": "sk-" + "ant-" + "C" * 30,
        "openai": "sk-" + "D" * 30,
        "slack": "xo" + "xb-" + "1" * 20,
        "slack_webhook": "https://hooks."
        + "slack.com/services/T0"
        + "A" * 8
        + "/B0"
        + "B" * 8
        + "/"
        + "c" * 24,
        "slack_trigger": "https://hooks."
        + "slack.com/triggers/T0"
        + "A" * 8
        + "/"
        + "1" * 13
        + "/"
        + "d" * 32,
        "google": "AI" + "za" + "E" * 35,
        "pem": "-----BEG" + "IN RSA PRIVATE KEY-----",
        "assignment": 'api_key = "' + "aB3" * 8 + '"',
        "unquoted": "GITHUB_TOKEN=" + "z9Q" * 8,
        "jwt": "eyJ" + "a" * 20 + ".eyJ" + "b" * 20 + ".sig",
        "npm": "npm_" + "a" * 36,
        "gitlab": "glpat-" + "a" * 24,
        "huggingface": "hf_" + "a" * 34,
        "stripe": "sk_live_" + "a" * 24,
        "sendgrid": "SG." + "a" * 22 + "." + "b" * 22,
        "url_password": "postg" + "res://user:" + "s3cretpw99" + "@host/db",
    }[kind]


@pytest.mark.parametrize(
    "kind",
    [
        "aws",
        "github",
        "github_pat",
        "anthropic",
        "openai",
        "slack",
        "slack_webhook",
        "slack_trigger",
        "google",
        "pem",
        "assignment",
        "unquoted",
        "jwt",
        "npm",
        "gitlab",
        "huggingface",
        "stripe",
        "sendgrid",
        "url_password",
    ],
)
def test_every_credential_shape_raises(kind):
    with pytest.raises(CredentialFound) as exc:
        scrub("some text " + make(kind))
    assert exc.value.pattern_name
    # The exception must never carry the secret itself.
    assert make(kind) not in str(exc.value)


def test_the_exception_names_where_without_quoting_what():
    with pytest.raises(CredentialFound) as exc:
        scrub(make("github"), where="session abc")
    assert "session abc" in str(exc.value)
    assert exc.value.offset == 0


@pytest.mark.parametrize(
    "text",
    [
        "the password is on the sticky note",
        "token: the one we talked about",
        "set SECRET_NAME in the environment",
        "sha256: " + "a" * 64,
        "look at commit " + "f" * 40,
        "AKIA is a prefix people mention",
        "https://user@github.com/x.git",
        "see https://example.com/a/b/c",
        "my_token: see the design doc",
    ],
)
def test_ordinary_prose_does_not_raise(text):
    assert scrub(text) == text


def test_paths_are_rewritten_not_raised():
    assert scrub(HOME + "/proj/x.py", aliases={HOME: "~"}) == "~/proj/x.py"


def test_longest_alias_wins():
    aliases = {HOME: "~", HOME + "/proj": "$PP"}
    assert apply_aliases(HOME + "/proj/x", aliases) == "$PP/x"


def test_an_alias_only_matches_at_a_path_boundary():
    """A sibling whose name merely starts with the alias must not be half-rewritten."""
    out = apply_aliases(HOME + "2/proj/x", {HOME: "~"})
    assert out == HOME + "2/proj/x"


@pytest.mark.parametrize(
    "path",
    ["/ro" + "ot/py/x", "/Us" + "ers/nobody/x", "/ho" + "me/runner/work/x"],
)
def test_a_home_that_is_not_this_one_is_rewritten_not_left(path):
    """A transcript from an ssh session names that machine's home, not this one's.

    ``aliases={}`` rather than the default set, because on a CI runner the "foreign"
    home in the parameters may well *be* this process's — which would rewrite it to
    ``~`` and prove nothing about the catch-all.
    """
    out = scrub(path, aliases={})
    assert out.startswith(FOREIGN_HOME)
    assert "/Us" + "ers/" not in out and "/ro" + "ot" not in out


@pytest.mark.parametrize(
    "encoded",
    ["-Us" + "ers-someone-Dropbox-x", "-ho" + "me-nobody-work", "-ro" + "ot-py-proj"],
)
def test_the_dash_encoded_form_of_a_home_path_is_rewritten_too(encoded):
    """Claude Code encodes a cwd into a directory name; the result is still a home path."""
    out = scrub(encoded, aliases={})
    assert out.startswith(FOREIGN_HOME)
    assert find_absolute_paths(out, aliases={}) == []


_BARE = "-ro" + "ot"  # the anonymous home, encoded
#: As on another machine, and as on one whose own home it is.
_HOMES = pytest.mark.parametrize(
    ("aliases", "home"),
    [({}, "~other"), ({"/" + _BARE[1:]: "~", _BARE: "~"}, "~")],
    ids=["another's", "ours"],
)


@pytest.mark.parametrize(
    "tail", [" x", "=x", "-dir x", "-dir=x", "", ".", ", then", ")"]
)
@pytest.mark.parametrize(
    "before",
    ["tool ", "", "`", "'", "[", "{", ",", ";", "=", '["', "(", "a line\n", "[--x|"],
)
@_HOMES
def test_a_long_option_that_spells_an_encoded_home_is_left_alone(
    before, tail, aliases, home
):
    """A filed command keeps its options: rewriting one makes the command fail."""
    command = before + "-" + _BARE + tail
    assert scrub(command, aliases=aliases) == command


@pytest.mark.parametrize("path", [_BARE + "-orchard-pears", _BARE + "-dir-pears"])
@pytest.mark.parametrize(
    "before",
    ["", "a line\n", "see ", '"', "'", "`", "(", "=", ":", "projects/", ".", "~"]
    + ["-", "a line\n-", "see -", '"-', "projects/-", "--", "C-", "x--"]
    + [f"tool -{_BARE}{gap}" for gap in (" ", "=", ' "', "='", "=projects/")]
    + [f"tool -{_BARE}-dir{gap}" for gap in (" ", "=")],
)
@_HOMES
def test_an_encoded_home_is_rewritten_wherever_it_stands(before, path, aliases, home):
    """Also after a second dash, as in a diff's removed line, and as an option's value."""
    out = scrub(before + path, aliases=aliases)
    assert out == before + home + path.removeprefix(_BARE)


@pytest.mark.parametrize("tail", ["/pears", "\\pears", ".pears", "-dir/pears"])
@pytest.mark.parametrize("before", ["-", "tool -", '"-'])
def test_two_dashes_before_a_home_with_more_after_it_are_no_option(before, tail):
    out = scrub(before + _BARE + tail, aliases={})
    assert out == before + "~other" + tail


@pytest.mark.parametrize("before", ["x-", "/-", "--", ":-"])
@_HOMES
def test_two_dashes_inside_a_longer_word_are_no_option(before, aliases, home):
    assert scrub(before + _BARE + " x", aliases=aliases) == before + home + " x"


def test_this_machines_encoded_home_becomes_a_tilde():
    """Whatever this platform spells home as, its encoded form is covered too."""
    from openloops.egress import _encoded
    from pathlib import Path

    encoded = _encoded(str(Path.home()))
    out = scrub(encoded + "-proj-x")
    # `~`, not `~other`: this is *this* machine's home, and the assertion has to be able
    # to tell the difference — `~other` starts with `~` too.
    assert out.startswith("~") and not out.startswith(FOREIGN_HOME)


def test_an_alias_cannot_synthesise_a_home_path_that_survives():
    """`scrub` rewrites, then checks its own output — so a bad alias cannot slip one in."""
    out = scrub("built $PP/x", aliases={"$PP": "/Us" + "ers/nobody/proj"})
    assert find_absolute_paths(out, aliases={}) == []
    assert out.startswith("built " + FOREIGN_HOME)


def test_default_aliases_rewrite_the_real_home():
    from pathlib import Path

    home = str(Path.home())
    assert scrub(home + "/somewhere") == "~/somewhere"
    assert not scrub(str(Path.home() / "somewhere")).startswith(home)
    assert set(default_aliases().values()) == {"~"}
    assert len(default_aliases()) == 2, "the literal home and its dash-encoded form"


def test_find_helpers_report_rather_than_raise():
    """Detection must still SEE a home path — that is what the repo audit needs."""
    assert find_credentials("clean") == []
    assert find_credentials(make("aws"))[0][0] == "aws_access_key_id"
    assert find_absolute_paths(HOME + "/x", aliases={}) == [(HOME, 0)]
    assert find_absolute_paths(HOME + "/x", aliases={HOME: "~"}) == []


def test_scan_accumulates_every_problem_instead_of_stopping_at_the_first():
    problems = scan(HOME + "/x " + make("github"), aliases={}, where="f.md")
    assert len(problems) == 2
    assert all(p.startswith("f.md:") for p in problems)
    assert make("github") not in " ".join(problems)


@pytest.mark.parametrize(
    "example",
    [
        "AK" + "IAIOSFODNN7EXAMPLE",
        "aws_secret_" + "access_key = wJalrXUtnFEMI/K7MDENG/" + "bPxRfiCYEXAMPLEKEY",
        "sk_" + "test_4eC39HqLyjWDarjtT1zdp7dc",
    ],
)
def test_a_documented_example_key_is_not_a_credential(example):
    assert scrub("the docs show " + example) == "the docs show " + example


def test_an_example_allowlist_never_covers_a_real_key_that_starts_like_one():
    with pytest.raises(CredentialFound):
        scrub(
            "aws_secret_"
            + "access_key = wJalrXUtnFEMI/K7MDENG/"
            + "bPxRfiCYEXAMPLEKEY"
            + "x" * 8
        )


def test_the_example_allowlist_can_be_turned_off():
    from openloops.egress import find_credentials

    assert find_credentials("AK" + "IAIOSFODNN7EXAMPLE", examples=())


# ------------------------------------------------------------------- #381: linear time


# Each crafted run once made some pattern start afresh at every word and scan to the end.
_CRAFTED = ("a_", "_a", "-eyJ", "a.", "a-", "a+", "a:", "a@", "x://", "secret_", "secret-",
            "credential_", "token=", "token_", "Bearer ", "eyJ.", "-----BEGIN ", "a ", "0", "=",
            '"token": "', 'token":', '"', "password=A_", "password=A_KEY_",
            "password=" + "A_" * 126 + "KEYS9-", "token=a1+=", "=password=A1", "token=='", "token!='", "token != '", "token!=='",
            "token=A1+=token+=", "+=my_token_", "token=A1_password=",
            "token=b'", "token=='b'", "token']='", "token['token'] != '", "token=`", "token == rb`", "token=A1+=password=b'",
            "me", "ne", "-e", "\\ne", "\x1b[0me", "%2E", "\x1b[", "\x1b[0", "\\u001b[", "%",
            "\\", "\x1b[38;2;1;2;3m")  # fmt: skip


def _seconds(fn, text, *, tries=1):
    """The best of *tries* runs: load on a shared machine only ever adds time."""
    import time

    best = float("inf")
    for _ in range(tries):
        start = time.perf_counter()
        fn(text)
        best = min(best, time.perf_counter() - start)
    return best


def _grows_linearly(fn, unit):
    """Four times the input takes well under sixteen times as long (quadratic would), with
    a quarter second of slack for timer noise, and never more than five seconds. The large
    run is measured again only when it misses, so a noisy machine costs time, not a fail."""
    small, large = ((unit * (n // len(unit) + 1))[:n] for n in (25_000, 100_000))
    bound = min(10 * _seconds(fn, small, tries=3) + 0.25, 5.0)
    return any(_seconds(fn, large) < bound for _ in range(3))


@pytest.mark.parametrize("unit", _CRAFTED)
def test_every_pattern_stays_linear_on_crafted_runs(unit):
    from openloops.egress import _KEY_BLOCK, _REDACT_ALSO, CREDENTIAL_PATTERNS

    for name, pattern in (
        *CREDENTIAL_PATTERNS,
        *_REDACT_ALSO,
        ("key block", _KEY_BLOCK),
    ):
        assert _grows_linearly(pattern.search, unit), (name, unit)


@pytest.mark.parametrize("unit", _CRAFTED)
def test_redaction_and_scrub_stay_linear_on_crafted_runs(unit):
    from openloops.egress import redact_credentials, scrub

    def scrub_quietly(text):
        try:
            scrub(text)
        except ValueError:
            pass

    assert _grows_linearly(redact_credentials, unit)
    assert _grows_linearly(scrub_quietly, unit)


_VALUE = "Ab1" + "x" * 20


@pytest.mark.parametrize(
    "line, found",
    [
        (f"GITHUB_TOKEN={_VALUE}", True),
        (f"MY_SECRET_KEY={_VALUE}", True),
        (f"SECRETS-MANAGER-TOKEN={_VALUE}", True),
        (f"__TOKEN={_VALUE}", True),
        (f"api_key: '{_VALUE}'", True),
        (f"x-auth-token: {_VALUE}", True),
        (f"credentials_file={_VALUE}", True),
        (f"TOKEN_COUNT={_VALUE}", False),  # the keyword must end the name
        (f"TOKENIZER={_VALUE}", False),
        (f"mysecret={_VALUE}", False),  # the keyword starts a word of the name
        (
            f"password={'x' * 300}1",
            False,
        ),  # no digit in the value's first 256 characters
    ],
)
def test_the_assignment_names_found_are_kept(line, found):
    from openloops.egress import find_credentials

    assert bool(find_credentials(line)) is found


@pytest.mark.parametrize(
    "prefix",
    ["+", "-", ".", "(", '"', "=", "<", "\n+", "++", "--", "+-", "..", "_", "G", "9-"],
)
def test_a_url_with_a_password_after_a_diff_marker_or_punctuation_is_found(prefix):
    from openloops.egress import find_credentials

    url = "git+https://user:" + "Ab1" + "x" * 10 + "@example.org/o/r.git"
    assert find_credentials(prefix + url), prefix
    assert find_credentials(prefix + url.replace("git+https", "postgres")), prefix


@pytest.mark.parametrize("scheme", ["Https", "a" * 40, "x_ftp"])
def test_a_long_or_capitalised_scheme_is_still_found(scheme):
    """The scheme is read back from `://`, at most 32 characters: longer ones still match."""
    from openloops.egress import find_credentials

    assert find_credentials(scheme + "://user:" + "Ab1" + "x" * 10 + "@example.org")


# --------------------------------------------- #384: a quoted name, as in JSON or a dict

_JSON_VALUE = "Ab1" + "x" * 20


@pytest.mark.parametrize(
    "text",
    [
        f'"api_key": "{_JSON_VALUE}"',
        f"'password': '{_JSON_VALUE}'",
        f'{{"GITHUB_TOKEN":"{_JSON_VALUE}"}}',
        f'  "client_secret" : "{_JSON_VALUE}",',
    ],
)
def test_a_quoted_name_is_found(text):
    from openloops.egress import find_credentials, redact_credentials

    assert find_credentials(text)
    assert _JSON_VALUE not in redact_credentials(text)


@pytest.mark.parametrize(
    "text",
    [
        f'"token_count": "{_JSON_VALUE}"',  # the keyword must still end the name
        '"password": "hunter2"',  # too short, no digit mix
        f'"tokenizer": "{_JSON_VALUE}"',
    ],
)
def test_a_quoted_name_that_is_not_a_secret_is_left_alone(text):
    from openloops.egress import find_credentials

    assert not find_credentials(text)


@pytest.mark.parametrize(
    "text",
    [
        '"s3_secret_key": "COSMO_S3_SECRET_KEY_2",',  # a config map to an env variable
        "SECRET_KEY=MY_APP_SECRET_KEY_V2",
        "'password': 'DB_PASSWORD_FROM_ENV_1'",
    ],
)
def test_the_name_of_an_environment_variable_is_not_a_secret(text):
    from openloops.egress import find_credentials

    assert not find_credentials(text)


def test_an_upper_case_value_that_is_not_a_name_is_still_found():
    from openloops.egress import find_credentials

    assert find_credentials('"api_key": "' + "AB1CD" * 4 + '"')  # no underscore
    assert find_credentials('"api_key": "' + "AB1_CD" * 3 + 'x"')  # a lower-case letter


def test_an_upper_case_password_that_names_no_secret_is_still_found():
    """Only a name holding a secret word reads as an environment variable (#384 review)."""
    from openloops.egress import find_credentials

    for words in (
        ["CORRECT", "HORSE", "BATTERY", "9"],
        ["CORRECT", "HORSE", "MONKEY", "9"],  # KEY inside a word is not the word
        ["TURKEY", "PASSPORT", "STAPLE", "4"],
        ["AUTHOR", "COMPASS", "BYPASS", "77"],
    ):
        value = "_".join(words)
        assert find_credentials("password=" + value), value
        assert find_credentials('"password": "' + value + '"'), value


@pytest.mark.parametrize(
    "words",
    [["AWS", "SECRET", "ACCESS", "KEY"], ["OAUTH", "CLIENT", "SECRET"],
     ["GCP", "CREDENTIALS", "JSON"], ["DB", "PASSWORD", "1"], ["API", "KEYS", "V2"]],
)  # fmt: skip
def test_a_variable_name_with_a_whole_secret_word_is_left_alone(words):
    from openloops.egress import find_credentials

    assert not find_credentials('"secret_ref": "' + "_".join(words) + '"')


# ----------------------------------- #408: a credential after any escape sequence is found


def _jwt_408():
    return "eyJ" + "a" * 20 + "." + "b" * 20 + "." + "c" * 20


@pytest.mark.parametrize(
    "before",
    ["\x1b[38;2;255;100;0m", "\x1b[1;38;5;208m", "\x1b[01;31m\x1b[K", "\x1b[?25h",
     "\x1b[2K", "\\u001b[31m", "\\u001B[0m", "\\x1b[32m", "\\033[1m", "\\e[0m",
     "%2E", "%3D", "\x1b[31m-", "\\u001b[31m--", "\\u001b[\\n", "\x1b[\\t", "\\033[-\\n"],
)  # fmt: skip
def test_a_token_after_any_escape_sequence_is_found_and_withheld(before):
    from openloops.egress import find_credentials, redact_credentials

    text = "x " + before + _jwt_408() + " y"
    assert find_credentials(text), repr(before)
    out = redact_credentials(text)
    assert out == "x " + before + "[withheld: json_web_token] y", out


def test_the_escape_stays_as_it_was_around_a_withheld_hit():
    from openloops.egress import redact_credentials

    gh = "ghp_" + "A1b2" * 9
    text = "\x1b[32mtoken " + gh + "\x1b[0m done\\n"
    assert (
        redact_credentials(text)
        == "\x1b[32mtoken [withheld: github_token]\x1b[0m done\\n"
    )


def test_a_url_password_with_a_url_escape_is_withheld_whole():
    from openloops.egress import find_credentials, redact_credentials

    text = "https://user:" + "pa%40ss" + "Word9x@example.org/x"
    assert find_credentials(text)
    assert "%40" not in redact_credentials(text)


@pytest.mark.parametrize(
    "text",
    ["plain text with a 100% claim", "C:\\new\\table", "\x1b[1mbold\x1b[0m words",
     "eyJ" + "a" * 20 + "...", "id-" + "eyJ" + "a" * 20 + "." + "b" * 20 + "." + "c" * 20],
)  # fmt: skip
def test_escapes_alone_create_no_hit(text):
    from openloops.egress import find_credentials

    assert not find_credentials(text)


@pytest.mark.parametrize(
    "text",
    ["postgres:" + "//user:pa\x1b[01;31m\x1b[Kssword\x1b[m\x1b[K123x@host",
     "https:" + "//u:pa\\tssword1@h", "https:" + "//u:pa\x1b[1mssword1@h",
     "C:\\new\\token=" + "abcdefgh12345678xyz"],
)  # fmt: skip
def test_what_the_text_shows_is_still_found_beside_the_view(text):
    """The view adds hits; a hit on the text as it is stays (#408 review)."""
    from openloops.egress import find_credentials, redact_credentials

    assert find_credentials(text), repr(text)
    assert redact_credentials(text) != text


@pytest.mark.parametrize("before", ["\\n", "\x1b[31m", "\\t-", "\x1b[0m--"])
def test_a_token_after_an_escape_is_not_split_by_a_later_pattern(before):
    """The first pass takes the token as it did before #408, ahead of the URL (#413)."""
    from openloops.egress import redact_credentials

    text = "x " + before + _jwt_408() + ".sig.https:" + "//u:pw123456@host y"
    out = redact_credentials(text)
    assert out.startswith("x " + before + "[withheld: json_web_token]"), out
    assert "eyJ" not in out and "aaaa" not in out and "bbbb" not in out
    assert "pw123456" not in out, out


@pytest.mark.parametrize("before", ["", "\\n", "\x1b[31m"])
@pytest.mark.parametrize("join", [".", "..", ".sig.", ".sig..", ".sig.git+"])
def test_the_url_after_a_token_keeps_its_password_withheld(before, join):
    """A token's tail stops before a URL's scheme, so both are withheld (#413)."""
    from openloops.egress import redact_credentials

    text = "x " + before + _jwt_408() + join + "https:" + "//u:pw123456@host/p y"
    out = redact_credentials(text)
    assert "[withheld: json_web_token]" in out and "pw123456" not in out, out
    assert "aaaa" not in out and "cccc" not in out, out
    assert out.endswith("host/p y"), out


@pytest.mark.parametrize("scheme", ["https", "git+https", "postgres"])
def test_a_url_where_a_token_signature_would_be_keeps_its_password_withheld(scheme):
    """The scheme right after the payload's dot is the URL's, not a signature (#413)."""
    from openloops.egress import redact_credentials

    head_payload = _jwt_408().rsplit(".", 1)[0]
    text = "x \\n" + head_payload + "." + scheme + ":" + "//u:pw123456@host y"
    out = redact_credentials(text)
    assert "[withheld: json_web_token]" in out and "pw123456" not in out, out
    assert "aaaa" not in out and "bbbb" not in out, out


def test_a_token_ending_in_an_example_value_is_still_withheld():
    """A token's last `=` is not an assignment of an example key (#414 review)."""
    from openloops.egress import EXAMPLE_KEYS, find_credentials, redact_credentials

    example = sorted(EXAMPLE_KEYS)[0]
    text = _jwt_408() + ".x=" + example + ".https:" + "//u:pw123456@host y"
    assert ("json_web_token", 0) in find_credentials(text)
    out = redact_credentials(text)
    assert out.startswith("[withheld: json_web_token]"), out
    assert "pw123456" not in out and "aaaa" not in out, out


@pytest.mark.parametrize(
    "shape",
    ["password={s}={ex}", "aws_secret_access_key = {s}={ex}", "Bearer {s}={ex}",
     "api_key: '{s}={ex}'", "token={s}:{ex}", "API_KEY:={s}={ex}",
     "aws_secret_access_key={s},id={ex}", "aws_secret_access_key={s};X={ex}"],
)  # fmt: skip
def test_a_secret_ending_in_an_example_key_is_still_withheld(shape):
    """Only an assignment's whole value can be an example, never its tail (#416)."""
    from openloops.egress import EXAMPLE_KEYS, find_credentials, redact_credentials

    # the aws shapes take a letters-only secret: secret_assignment needs a digit
    secret = "Qwe" + "rty" * 7 if "aws" in shape else "Q7w" + "e9r" * 6 + "T2y"
    for ex in sorted(EXAMPLE_KEYS):
        text = "x " + shape.format(s=secret, ex=ex) + " y"
        if not shape.startswith("Bearer"):
            assert find_credentials(text), shape
        assert secret not in redact_credentials(text), shape


@pytest.mark.parametrize(
    "shape",
    ["password={ex}", "api_key = '{ex}'", 'token: "{ex}"', "{ex}", "API_KEY:={ex}",
     "TOKEN=={ex}"],
)  # fmt: skip
def test_an_example_key_alone_or_as_a_whole_value_is_still_kept(shape):
    from openloops.egress import EXAMPLE_KEYS, find_credentials, redact_credentials

    for ex in sorted(EXAMPLE_KEYS):
        text = "x " + shape.format(ex=ex) + " y"
        assert find_credentials(text) == [], (shape, find_credentials(text))
        assert redact_credentials(text) == text


def _glued_415():
    """Shapes where two credentials touch with no separator, each part from filler."""
    jwt = _jwt_408()
    aws_id = "AKIA" + "Q7W2E9R4T6Y8U3I5"
    return {
        "token then scheme": (jwt + "p--x:" + "//u:pw123456@host y", ["pw123456"]),
        "token then git scheme": (
            jwt + "git+https:" + "//u:pw123456@h y",
            ["pw123456"],
        ),
        "token then key name": (
            jwt + "_api_key='" + "Qw7e" * 5 + "' y",
            ["Qw7eQw7e"],
        ),
        "escape, token, scheme": (
            "\\n" + jwt + "p--x:" + "//u:pw123456@h y",
            ["pw123456"],
        ),
        "vendor key in a URL password": (
            "https:" + "//u:pre" + aws_id + "post99@h y",
            ["pre", "post99", aws_id],
        ),
    }


@pytest.mark.parametrize("case", sorted(_glued_415()))
def test_glued_credentials_are_all_withheld(case):
    """Where two hits overlap, the characters either leaves are withheld too (#415)."""
    from openloops.egress import find_credentials, redact_credentials

    text, secrets = _glued_415()[case]
    text = "x " + text
    assert find_credentials(text), case
    out = redact_credentials(text)
    for secret in [*secrets, "aaaa", "bbbb", "cccc"]:
        assert secret not in out, (case, out)
    assert out.startswith("x ") and out.rstrip().endswith("y"), out


def test_a_text_with_no_overlap_is_redacted_as_before():
    """Disjoint hits keep one placeholder each, exactly as the passes made them."""
    from openloops.egress import redact_credentials

    gh = "ghp_" + "A1b2" * 9
    text = "a " + gh + " b " + _jwt_408() + " c"
    assert (
        redact_credentials(text)
        == "a [withheld: github_token] b [withheld: json_web_token] c"
    )


def _glued_420():
    # ends in an uppercase letter, which a URL scheme does not take
    google = "AIza" + "Sy" + "Q7w2E9r4T6y8U3i5O1p0A2s4D6f8G0h2K"
    assert len(google) == 39
    return {
        "google key then scheme": (google + "x:" + "//u:pw123456@h y", google[:20]),
        "google key then git scheme": (
            google + "git+https:" + "//u:pw123456@h y",
            google[:20],
        ),
    }


@pytest.mark.parametrize("case", sorted(_glued_420()))
def test_a_key_cut_by_a_placeholder_is_withheld_too(case):
    """A placeholder's edge is a boundary the key's own pattern then passes (#420)."""
    from openloops.egress import find_credentials, redact_credentials

    text, fragment = _glued_420()[case]
    out = redact_credentials("x " + text)
    assert fragment not in out and "pw123456" not in out, out
    assert find_credentials(out) == [], out


def test_a_placeholder_edge_does_not_let_a_pattern_reach_across_it():
    """A hit must lie wholly in visible text: `Bearer` does not jump a placeholder."""
    from openloops.egress import redact_credentials

    gh = "ghp_" + "A1b2" * 9
    text = "Bearer " + gh + " and then some ordinary words follow here"
    assert redact_credentials(text).endswith(
        " and then some ordinary words follow here"
    )


def _glued_422():
    # a Google key's last characters are ones a URL scheme takes
    google = "AIza" + "Sy" + "Q7w2E9r4T6y8U3i5O1p0A2s4D6f8G0hk9"
    assert len(google) == 39
    url = "x:" + "//u:pw123456@h"
    return {
        "lowercase end": ("x " + google + url + " y", google[:20]),
        "digit end": ("x " + google[:-1] + "7" + url + " y", google[:20]),
        "dash end": ("x " + google[:-1] + "-" + url + " y", google[:20]),
        "git scheme": ("x " + google + "git+https:" + "//u:pw123456@h y", google[:20]),
        "two in a row": ("x " + google + url + google + url, google[:20]),
    }


@pytest.mark.parametrize("case", sorted(_glued_422()))
def test_a_key_whose_end_a_url_scheme_took_is_withheld(case):
    """The scheme reads back from `://` into the key; the rest goes with the URL (#422)."""
    from openloops.egress import redact_credentials

    text, fragment = _glued_422()[case]
    out = redact_credentials(text)
    assert fragment not in out and "pw123456" not in out, out
    assert out.startswith("x ") and (out.endswith(" y") or case == "two in a row"), out


@pytest.mark.parametrize(
    "before",
    ["DATABASE_URL=", "see ", "path/to/", '"', "(", "key: "],
)
def test_a_url_after_a_separator_keeps_what_precedes_it(before):
    """Only a run of key characters glued to the scheme goes with the URL (#422)."""
    from openloops.egress import redact_credentials

    out = redact_credentials("a " + before + "postgres:" + "//u:pw123456@h b")
    assert out.startswith("a " + before + "[withheld: url_inline_password]"), out


@pytest.mark.parametrize("scheme", ["HTTPS", "Postgres", "X", "Git+HTTPS", "REDIS"])
def test_a_url_with_an_uppercase_scheme_keeps_its_password_withheld(scheme):
    """A scheme is case-insensitive (RFC 3986), and so is the pattern (#424)."""
    from openloops.egress import find_credentials, redact_credentials

    text = "a " + scheme + ":" + "//u:pw123456@h b"
    out = redact_credentials(text)
    assert "pw123456" not in out and out.startswith("a ") and out.endswith("h b"), out
    assert [name for name, _ in find_credentials(text)] == ["url_inline_password"]


def test_a_key_glued_to_an_uppercase_scheme_is_withheld_whole():
    """An uppercase scheme now reads back into a glued key too; the rest goes with it."""
    from openloops.egress import redact_credentials

    google = "AIza" + "Sy" + "Q7w2E9r4T6y8U3i5O1p0A2s4D6f8G0hk9"
    out = redact_credentials("x " + google + "HTTPS:" + "//u:pw123456@h y")
    assert google[:20] not in out and "pw123456" not in out, out
    assert out.startswith("x ") and out.endswith(" y"), out


@pytest.mark.parametrize("dots", [".", "..", "..."])
@pytest.mark.parametrize("part", ["X", "A" * 31, "b" * 40, "Git+https"])
def test_the_dots_between_a_token_and_a_glued_url_are_withheld(dots, part):
    """The dots a token stops before go with it, not shown between two placeholders (#426)."""
    from openloops.egress import redact_credentials

    out = redact_credentials("a " + _jwt_408() + dots + part + ":" + "//u:pw123456@h b")
    assert out.startswith("a [withheld: ") and out.endswith("]h b"), out
    assert "." not in out.replace("[withheld: json_web_token]", ""), out
    assert "pw123456" not in out and part[:8] not in out, out


def test_a_sentence_dot_after_a_token_stays():
    """Only dots followed by a URL with a password go with the token (#426)."""
    from openloops.egress import redact_credentials

    for tail in [". Next", "... and", ". https:" + "//example.org/x", ". x:" + "//u@h"]:
        out = redact_credentials("a " + _jwt_408() + tail)
        assert out == "a [withheld: json_web_token]" + tail, out


def _secret_418():
    return "Qw7" + "eR9tY2uI4oP6aS8d"  # 19 characters, letters and digits


@pytest.mark.parametrize(
    "shape",
    [
        "token={h}:{s}",
        "token={h};{s}",
        "token={h}%3D{s}",
        "API_KEY:='{s}'",
        'API_KEY:="{s}"',
        "TOKEN=={s}",
        "password=:{s}",
        "password=:={s}",
        "export API_KEY:={s}",
        "TOKEN=='{s}'",  # #429: a run of `=` before a quote
        'TOKEN=="{s}"',
        "TOKEN == '{s}'",
        "if token != '{s}':",
        'if (token !== "{s}")',
    ],
)
def test_an_assigned_value_is_withheld_past_a_cut_and_after_a_separator_run(shape):
    """A value cut at `:` `;` `%` goes to the end of its word; `:=` `==` `=:` separate (#418)."""
    from openloops.egress import find_credentials, redact_credentials

    head = "Zx5" + "cV7bN9mL1kJ3hG5f"
    text = "a " + shape.format(h=head, s=_secret_418()) + " b"
    out = redact_credentials(text)
    assert _secret_418()[:8] not in out and head[:8] not in out, out
    assert out.startswith("a ") and out.endswith(" b"), out
    assert find_credentials(text), text


@pytest.mark.parametrize(
    "shape",
    [
        "token=:{a}+=password = {s}",
        "token={a}+=password = {s}",
        "token={a}+=password='{s}'",
        "api_key={a},secret_key={s}",  # a comma closes the first value: was matched
        "TOKEN={a}+=x+=y+=password={s}",
        # keys that start no match do not use up the bound (#429 review)
        "token={a}+=token+=token+=token+=token+=password = {s}",
        "token={a}+=my_token_password = {s}",
        # second review: middle keys that add nothing, a name at the value's start
        "token={a}+=api_key={a}+=auth_token={a}+=access_token={a}+=passwd={a}+=password = {s}",
        "token=v2_long_"
        + "database_password = {s}",  # split: the repo scan reads this file
        "TOKEN=v2_long_" + "database_password='{s}'",
        "token={a}_password = {s}",
    ],
)
def test_a_key_inside_an_earlier_value_is_matched_too(shape):
    """`password = <S>` inside the first assignment's value is an assignment (#429)."""
    from openloops.egress import find_credentials, redact_credentials

    a = "Ab1" * 6
    text = "a " + shape.format(a=a, s=_secret_418()) + " b"
    out = redact_credentials(text)
    assert _secret_418()[:8] not in out and a[:8] not in out, out
    assert out.startswith("a ") and out.endswith(" b"), out
    assert find_credentials(text), text  # scrub refuses it


def test_code_comparisons_without_a_quote_stay():
    """The `=`-only run is a separator only before a quote (#428, #429)."""
    from openloops.egress import redact_credentials

    for line in [
        "if token == other_name2_long_enough:",
        "token::Name",
        "a == b",
        "if token == '':",
        "if token == 'short1':",  # under the 16-character floor
    ]:
        assert redact_credentials(line) == line


@pytest.mark.parametrize(
    "line",
    [
        'config = {"api_key": "{s}", "region": "eu-west-1"}',
        "TOKEN={s}, then the next words",
        "token={s}` in the docs",
        "use password=:short here",
        "token: the one we discussed: see notes",
    ],
)
def test_a_value_stops_at_a_quote_comma_or_backtick_and_short_values_stay(line):
    """The tail of a cut value stops where a value closes; prose stays as it was (#418)."""
    from openloops.egress import redact_credentials

    text = line.replace("{s}", _secret_418())
    out = redact_credentials(text)
    assert _secret_418()[:8] not in out, out
    for kept in ['"region": "eu-west-1"}', ", then the next words", "` in the docs"]:
        if kept in text:
            assert out.endswith(kept), out
    if "{s}" not in line:
        assert out == text, out


@pytest.mark.parametrize(
    "shape",
    [
        "token={v1};password='{v2}'",
        'token={v1};password="{v2}"',
        "token={v1};password= {v2}",
        "token={v1};x;password={v2}",
        "token={v1}:secret: {v2}",
    ],
)
def test_a_tail_never_takes_the_next_assignment_and_its_value(shape):
    """The next assignment is still found when a cut value's tail runs over its name."""
    from openloops.egress import find_credentials, redact_credentials

    v1, v2 = "Zx5" + "cV7bN9mL1kJ3hG5f", _secret_418()
    text = "a " + shape.format(v1=v1, v2=v2) + " b"
    out = redact_credentials(text)
    assert v1[:8] not in out and v2[:8] not in out, out
    assert len(find_credentials(text)) >= 2, text


@pytest.mark.parametrize(
    "line",
    [
        "if token == someLongVariable2Name:",
        "token === prevTokenValue2Name",
        "x = (token := get_auth_token_v2())",
        "token=EXAMPLE;",
    ],
)
def test_comparisons_and_an_example_before_a_semicolon_stay(line):
    """A run before spaces is a comparison; an empty tail adds nothing (#428 review)."""
    from openloops.egress import redact_credentials

    ex = "Ab1" + "cd2ef3gh4ij5kl6"
    text = line.replace("EXAMPLE", ex)
    assert redact_credentials(text, examples=frozenset({ex})) == text


@pytest.mark.parametrize(
    "shape",
    ["token={ex};x", "token={ex}%20and", "token={ex}:8080", "?api_key={ex}%26next=1"],
)
def test_an_example_with_a_harmless_tail_stays_an_example(shape):
    """A tail with nothing secret-shaped in it keeps the example an example (#428 review)."""
    from openloops.egress import find_credentials, redact_credentials

    ex = "Ab1" + "cd2ef3gh4ij5kl6"
    text = "a " + shape.format(ex=ex) + " b"
    assert redact_credentials(text, examples=frozenset({ex})) == text
    assert find_credentials(text, examples=frozenset({ex})) == []


@pytest.mark.parametrize(
    "line",
    [
        "use secret::SecretManager2Client;",
        "token::TokenStream2Builder",
        "if token == other_token_name2:",
    ],
)
def test_a_path_or_a_comparison_is_not_an_assignment(line):
    """A run without both `:` and `=`, or with spaces before a value, is code (#428
    review). A comparison with a quoted literal is not: the literal may be the secret,
    so `token == "<16+ letters and digits>"` is withheld since #429."""
    from openloops.egress import redact_credentials

    assert redact_credentials(line) == line


def test_an_aws_secret_ending_past_an_example_is_still_withheld():
    """Only `secret_assignment`'s value has a tail; an AWS one is an example only whole."""
    from openloops.egress import redact_credentials

    ex = "Ab1" + "cd2ef3gh4ij5kl6mn7op8"
    for rest in [";;lu&next=/a", "%https:" + "//u:pw@h"]:
        text = "x aws_secret_access_key=" + ex + rest
        assert ex[:8] not in redact_credentials(text, examples=frozenset({ex})), text


@pytest.mark.parametrize("op", ["=", " = ", "==", " == ", " != ", "!==", ": ", " := "])
@pytest.mark.parametrize(
    "literal",
    ["'{s}'", "b'{s}'", 'r"{s}"', "f'{s}'", "U'{s}'", 'Rb"{s}"', "`{s}`"],
)
@pytest.mark.parametrize(
    "name",
    ["token", "os.environ['TOKEN']", 'os.environ["TOKEN"]', 'config["api_key"]'],
)
def test_a_literal_is_withheld_whatever_its_prefix_quote_or_name(name, literal, op):
    """A prefixed literal, a backtick literal and a subscripted name (#433)."""
    from openloops.egress import find_credentials, redact_credentials

    text = "a " + name + op + literal.format(s=_secret_418()) + " b"
    out = redact_credentials(text)
    assert _secret_418()[:8] not in out, out
    assert out.startswith("a ") and out.endswith(" b"), out
    assert find_credentials(text), text


@pytest.mark.parametrize(
    "line",
    [
        "if token == b'short1':",
        "token = `short1`",
        "os.environ['TOKEN'] == 'short1'",
        "os.environ['TOKEN'] = load(name)",
        "config['api_key'] == other_name2_long_enough",
        "config['api_key'] == `the name of the key`",
        "config['region'] = 'eu-west-1-of-many-2'",
        "token == before_name2_long_enough",  # letters that open no literal
        "token = `S3_SECRET_" + "KEY_2`",  # the name of a variable
        "rows[token] for row2 in rows_of_many",
    ],
)
def test_short_literals_and_unquoted_code_stay_beside_the_new_shapes(line):
    """What #433 adds needs a literal that looks like a secret."""
    from openloops.egress import find_credentials, redact_credentials

    assert redact_credentials(line) == line
    assert find_credentials(line) == []


@pytest.mark.parametrize(
    "shape",
    [
        "token={a};password!='{s}'",
        "token={a}+=password=b'{s}'",
        "token={a}+=password=Rb'{s}'",
        "token={a}+=password!=b'{s}'",
        "token={a}+=password=`{s}`",
        "token={a}+=password = b'{s}'",
        "token={a}+=env['password'] = '{s}'",
        "token={a}+=password=b`{s}`",
        "token={a}+=password==rb`{s}`",
    ],
)
def test_a_nested_key_before_a_new_shape_is_matched_too(shape):
    """The step back to a key at the end of a value knows `!`, a prefix and a backtick."""
    from openloops.egress import (
        CREDENTIAL_PATTERNS,
        _matches,
        find_credentials,
        redact_credentials,
    )

    a = "Ab1" * 6
    text = "a " + shape.format(a=a, s=_secret_418()) + " b"
    out = redact_credentials(text)
    assert _secret_418()[:8] not in out and a[:8] not in out, out
    assert out.startswith("a ") and out.endswith(" b"), out
    assert find_credentials(text), text
    # by the step back itself, not only by the pattern without a tail
    pattern = dict(CREDENTIAL_PATTERNS)["secret_assignment"]
    values = [m.group(1) for m in _matches("secret_assignment", pattern, text)]
    assert _secret_418() in values, values


@pytest.mark.parametrize(
    "shape",
    ["token = b'{ex}'", "token == `{ex}`", "env['token'] = Rb\"{ex}\""],
)
def test_an_example_key_in_a_new_shape_stays_an_example(shape):
    """The quote and the prefix are not part of the value (#433)."""
    from openloops.egress import find_credentials, redact_credentials

    ex = "Ab1" + "cd2ef3gh4ij5kl6"
    text = "a " + shape.format(ex=ex) + " b"
    assert redact_credentials(text, examples=frozenset({ex})) == text
    assert find_credentials(text, examples=frozenset({ex})) == []
