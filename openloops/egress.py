"""The egress choke point: nothing leaves openloops carrying a home path or a secret.

A digest is derived from a transcript, and transcripts are the highest-entropy secret
source on a developer's machine — pasted tokens, ``.env`` contents, tracebacks full of
absolute paths. A digest store can be a git-synced private repository, so **a written
digest is an export surface**, and the moment to apply that discipline is before the
first byte is written rather than before the first push.

Two rules, and they are deliberately asymmetric:

- **Paths are rewritten**, never raised on. A path is an identifier, not a secret, and
  the tail of it is the part a reader needs. This machine's home becomes ``~``; *any
  other* home — a server's root home, a colleague's, a CI runner's — becomes
  ``~other``, keeping the tail and dropping the identity.
- **Credentials raise.** :func:`scrub` never silently redacts a secret, because a silent
  redaction teaches nobody that a secret was there. It raises :class:`CredentialFound`,
  the caller skips that one session, and the run reports it — loudly, and without ever
  quoting the matched text.

Two shapes are easy to miss and both were, at first. Claude Code encodes a working
directory into a directory name by turning ``/``, ``_`` and ``.`` into ``-``, so a home
path appears throughout transcripts in a dashed form — trivially reversible and just
as identifying. And a transcript from an ssh session names *that* machine's home,
not this one's, so rewriting only ``$HOME`` leaves every foreign home intact. Both forms
are handled here, and :func:`scrub` asserts its own postcondition afterwards rather than
trusting that it did.

The same rules apply to openloops' own repository, which is why
``tests/test_egress_repo.py`` runs :func:`scan_files` over everything the build ships.
One implementation, two configurations.

>>> scrub("see /nowhere/at/all/x.py", aliases={"/nowhere/at/all": "~/code"})
'see ~/code/x.py'
>>> scrub("token=" + "ghp_" + "A" * 36)  # doctest: +IGNORE_EXCEPTION_DETAIL
Traceback (most recent call last):
    ...
openloops.egress.CredentialFound: credential-shaped text (github_token) at offset 6
"""

from __future__ import annotations

import bisect
import re
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path

#: One base64url character, the alphabet of a JWT's parts.
_B64 = r"[A-Za-z0-9_\-]"
#: Where a token may start: after zero to three dashes (a diff's removed line, a flag) with
#: no word character or dash before them (#379), tried only at an `e`, as every header
#: starts with one. Escape sequences before a token (`\n`, a colour code) are no obstacle:
#: the patterns run on :func:`_view`, where each is filler that is not a word character.
#: The start of a URL with a password, scheme first (url_inline_password's shape, #413).
_URL_SCHEME_START = r"[A-Za-z0-9+\-]{1,32}://[^/\s:@]+:[^/\s@]{6,}@"
#: Not the start of a URL with a password: a token's part stops short of one (#413).
_NOT_A_URL_SCHEME = rf"(?!{_URL_SCHEME_START})"
_TOKEN_START = r"(?=e)(?<![A-Za-z0-9_])(?<![A-Za-z0-9_]-)(?<![A-Za-z0-9_]--)(?<![A-Za-z0-9_]---)(?<!----)"

#: Sequences that format or encode text rather than carry it, so a credential glued to
#: one is still found (#382, #408): a CSI sequence of any length and final letter (colour
#: `ESC[1;38;5;208m`, `ESC[K`, `ESC[?25h`), raw or written out as text (`\u001b[`,
#: `\x1b[`, `\033[`, `\e[`); a JSON-escaped `\n`, `\t` or `\r`; a URL escape (`%2E`).
# (the final byte is any of `@`-`~` but a backslash, which starts the next escape: #412)
_CSI = re.compile(r"(?:\x1b|\\u001[bB]|\\x1[bB]|\\033|\\e)\[[0-?]*[ -/]*[@-\[\]-~]")
_ESCAPED_SPACE = re.compile(r"\\[ntr]")
_URL_ESCAPE = re.compile(r"%[0-9A-Fa-f]{2}")
#: The escapes a token could follow before #412, when the JWT start looked back past
#: them itself (#382): a JSON-escaped `\n`, `\t` or `\r`, or a raw colour code of up to
#: eight parameters. The first redaction pass matches the JWT on a view of these alone,
#: which is that start exactly, so that pass withholds what it withheld then (#413).
_FIRST_PASS_ESCAPES = re.compile(r"\x1b\[[0-9;]{0,8}m|\\[ntr]")


def _first_pass_view(text: str) -> str:
    r"""*text* with the escapes of `_FIRST_PASS_ESCAPES` as spaces of the same length.

    >>> _first_pass_view("a\\nb \x1b[1;31mc \\u001b[0md")
    'a  b        c \\u001b[0md'
    """
    if "\x1b" not in text and "\\" not in text:
        return text
    return _FIRST_PASS_ESCAPES.sub(lambda m: " " * len(m.group(0)), text)


def _view(text: str) -> str:
    r"""*text* with each escape sequence replaced by filler of the same length.

    The patterns run on this view and their spans are read back from *text*, so a hit is
    reported, and withheld, as the original characters. Formatting and escaped whitespace
    become spaces; a URL escape becomes NUL, a character that is neither a word nor
    whitespace, so a URL's password keeps its length and its place.

    >>> _view("\x1b[1;31mred\x1b[0m a\\nb %2E")
    '       red     a  b \x00\x00\x00'
    >>> _view("plain") == "plain"
    True
    """
    if "\x1b" in text or "\\" in text:
        text = _CSI.sub(lambda m: " " * len(m.group(0)), text)
        text = _ESCAPED_SPACE.sub("  ", text)
    if "%" in text:
        text = _URL_ESCAPE.sub("\x00\x00\x00", text)
    return text


__all__ = [
    "CredentialFound",
    "CREDENTIAL_PATTERNS",
    "EXAMPLE_KEYS",
    "redact_credentials",
    "apply_aliases",
    "default_aliases",
    "find_credentials",
    "find_absolute_paths",
    "rewrite_paths",
    "scan",
    "scan_files",
    "scrub",
]


class CredentialFound(ValueError):
    """Raised when text about to be written matches a credential pattern.

    The message names the pattern class and the offset. It never contains the matched
    text: an exception that quotes a secret has moved the secret into a log file.
    """

    def __init__(self, pattern_name: str, offset: int, *, where: str = "") -> None:
        """Keep the pattern class and ``offset`` of the match (never the match itself) and where it was found."""
        self.pattern_name = pattern_name
        self.offset = offset
        self.where = where
        location = f" in {where}" if where else ""
        super().__init__(
            f"credential-shaped text ({pattern_name}) at offset {offset}{location}"
        )


#: The words a secret's name ends in (one list: the assignment pattern and the search for
#: a key inside an earlier value, #429, both read it). ``secret`` and ``credential`` take
#: the rest of the name with them.
_KEY_WORDS = (
    r"secret[A-Za-z0-9_\-]*|credential[A-Za-z0-9_\-]*|"
    r"api[_-]?key|passwd|password|access[_-]?token|auth[_-]?token|token"
)


#: The characters of a name: a key starts only where none of them precedes it.
_KEY_CHARS = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-"
)


#: What may stand before a string literal: one quote or backtick, after a prefix of one
#: or two letters (`b'...'`, `rb"..."`, `f'...'`). The prefix counts only with its quote.
_LITERAL_PREFIX = "bruf"
_QUOTES = "'\"`"
_LITERAL_OPEN = rf"(?:[{_LITERAL_PREFIX}]{{1,2}}(?=[{_QUOTES}]))?[{_QUOTES}]"


def _secret_assignment(*, tail: bool = True) -> re.Pattern:
    """A ``KEY = <long opaque value>`` matcher, quoted or not.

    Quotes are optional because the shapes that actually appear are unquoted: a pasted
    ``.env`` line, an ``export`` in a shell transcript, a ``.pypirc``. A quoted name is
    read too, as in JSON or a Python dict: ``"api_key": "..."``, and so is a subscript:
    ``config["api_key"] = "..."``. The value may be a prefixed literal (``b'...'``) or
    stand between backticks (#433). It still has to look like a secret — sixteen
    characters or more, no whitespace, and a mix of letters and digits — so
    ``password: hunter2`` and ``token: the one we discussed`` do not match.
    """
    # A leading `GITHUB_` / `MY-` style prefix is part of the name, not a separator, so
    # `\btoken\b` alone never matches `GITHUB_TOKEN` — the commonest shape of all.
    # Linear on any input (#381): a name starts only where no name character precedes it,
    # so a run of `a_a_a...` is one start, not one per word; each prefix word is one run of
    # letters and digits and its separators, so the words split one way only; and a prefix
    # word never starts with `secret` or `credential`, so the open-ended keyword that takes
    # the rest of the name is tried once, at its first word, not at every word of
    # `secret_secret_...`.
    key = rf"[_-]*(?:(?!secret|credential)[A-Za-z0-9]+[_-]+)*(?:{_KEY_WORDS})"
    # a letter and a digit within the value itself, looked for in its first 256 characters:
    # unbounded, each start of `token=token=...` scanned to the end of the text (#381)
    chars = r"[A-Za-z0-9+/=_\-.]"
    # ... and not the name of an environment variable (`S3_SECRET_KEY_2`): a config map
    # from a setting to the variable that holds it names the secret, it does not hold it.
    # Only a name with a word that says what it holds, as a whole word between `_`s:
    # `CORRECT_HORSE_BATTERY_9` or `TURKEY_PASSPORT_STAPLE_4` may be the password.
    env_word = (
        r"(?=(?:[A-Z0-9_]{0,255}?_)?"
        r"(?:KEYS?|TOKENS?|SECRETS?|PASS(?:WORD|WD)?|PWD|CREDS?|CREDENTIALS?|O?AUTH)"
        r"(?![A-Z]))"
    )
    env_name = rf"(?-i:{env_word}[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)(?!{chars})"
    # A value cut by a character outside `chars` (`:`, `;`, a URL's `%3D`) goes on to the
    # end of its word: the tail may be the secret (#418). Not past a quote, a backtick or
    # a comma, which close a value in code and in JSON.
    # The tail is at least one character, so `token=<example>;` stays the example. Without
    # it (`tail=False`) the pattern is run too: a tail can take the next assignment's
    # name, as in `token=<v1>;password='<v2>'`, and its value would show (#428 review).
    tail = r"(?:[:;%][^\s'\"`,]+)?" if tail else ""
    value = (
        rf"(?!{env_name})"
        rf"(?={chars}{{0,255}}?[A-Za-z])(?={chars}{{0,255}}?\d){chars}{{16,}}{tail}"
    )
    # a quote may close the name before the separator: JSON's `"api_key": "..."` (#384);
    # the separator may be a run, as in `KEY:=`, `TOKEN==` or `password=:=` (#418), of
    # at most three: `=` is a value character too, so an open run is tried at every
    # split of `token=====...`, each with the value's 256-character look-ahead. A run
    # holds both a `:` and a `=` (`token::Name` is a path; `==` is a single `=` then a
    # value starting with `=`), and spaces after it only before a quote: `token == x`
    # and `token := f(x)` are code, `KEY := 'v'` is a setting. A run of `=` alone, or a
    # `!=`, is a separator before a quote too: `TOKEN=='v'`, `token != "v"` compare with a
    # literal, and the literal may be the secret (#429). The quote may be a backtick, or
    # follow a literal's prefix (#433). A closing backtick stays: it may close the code
    # span of the sentence around it.
    sep = (
        r"(?:\s*[:=]\s*"
        r"|\s*(?=[:=]{0,2}:)(?=[:=]{0,2}=)[:=]{2,3}"
        rf"(?:(?!\s)|\s*(?={_LITERAL_OPEN}))"
        rf"|\s*(?:={{2,3}}|!={{1,2}})\s*(?={_LITERAL_OPEN}))"
    )
    return re.compile(
        rf"(?i)(?<![A-Za-z0-9_\-]){key}\b(?:['\"]\]?)?{sep}"
        rf"(?:{_LITERAL_OPEN})?({value})['\"]?"
    )


#: Named credential patterns, checked in order. Most are well-known vendor prefixes,
#: which give near-zero false positives; the assignment rule at the end is the only
#: heuristic among them, and the URL rule catches the shape a prefix list cannot.
CREDENTIAL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "aws_access_key_id",
        re.compile(r"(?<![A-Z0-9])(?:AKIA|ASIA)[0-9A-Z]{16}(?![A-Z0-9])"),
    ),
    (
        "aws_secret_access_key",
        re.compile(r"(?i)aws_secret_access_key\s*[:=]\s*\S{20,}"),
    ),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("github_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}\b")),
    ("gitlab_token", re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}\b")),
    ("anthropic_api_key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}\b")),
    ("openai_api_key", re.compile(r"\bsk-(?!ant-)[A-Za-z0-9_\-]{20,}\b")),
    ("stripe_key", re.compile(r"\b[srp]k_(?:live|test)_[A-Za-z0-9]{16,}\b")),
    ("npm_token", re.compile(r"\bnpm_[A-Za-z0-9]{30,}\b")),
    ("pypi_token", re.compile(r"\bpypi-[A-Za-z0-9_\-]{32,}")),
    ("huggingface_token", re.compile(r"\bhf_[A-Za-z0-9]{30,}\b")),
    ("sendgrid_key", re.compile(r"\bSG\.[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{20,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b")),
    # An incoming webhook is the whole credential: anyone holding the URL can post.
    (
        "slack_webhook_url",
        re.compile(
            r"\bhooks\.slack\.com/(?:services|workflows|triggers)/[A-Za-z0-9/_\-]{20,}"
        ),
    ),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("google_oauth_refresh_token", re.compile(r"\b1//0[A-Za-z0-9_\-]{20,}\b")),
    # A JWS (header.payload.signature) or a JWE (five parts), whole, so a redaction never leaves the signature
    # shown (#366). The header is base64url JSON: "eyJ" for '{"', "eyAi" for '{ "', "ewog"/"ewoJ" when
    # pretty-printed; the payload need not be JSON (#379). It starts only where no word character precedes it,
    # and after one to three dashes only when no word character precedes them (a removed line of a diff,
    # "-eyJ...", a "--" separator): a
    # token glued to a longer string cannot be told from it, and the restriction keeps the match linear on a
    # crafted run of "-eyJ-eyJ..." (with \b each "eyJ" was a fresh start scanning to the end: quadratic, #379).
    (
        "json_web_token",
        re.compile(
            # a JWS (or a JWE with an encrypted key): payload of 10 or more, then the signature;
            # a JWE with alg "dir": an empty second part, then two parts of 10 or more. Then every
            # further non-empty part after one or more dots (a JWE's tail, or a second token
            # glued on with a ".", a "dir" JWE's empty part included), so no part is left in
            # the clear (#409); each starts with a ".", so the match stays linear, and a
            # sentence's closing "." (or "...") after a token stays.
            # A header alone, cut with "..." or followed by ".json", is not a token.
            rf"{_TOKEN_START}"
            rf"(?:eyJ|ewog|ewoJ|eyAi){_B64}{{10,}}\."
            # A part that is the whole scheme of a URL with a password is not taken: it
            # is left to url_inline_password, which withholds it with the password (#413).
            rf"(?:{_B64}{{10,}}\.(?:{_NOT_A_URL_SCHEME}[A-Za-z0-9_\-+/=]+)?"
            rf"|{_B64}*\.{_B64}{{10,}}\.{_B64}{{10,}}\.(?:{_NOT_A_URL_SCHEME}{_B64}+)?)"
            rf"(?:\.+{_NOT_A_URL_SCHEME}[A-Za-z0-9_\-+/=]+)*"
            # The dots before a part left to url_inline_password go with the token: the
            # URL's scheme reads back at most 32 characters, so past that they showed (#426).
            rf"(?:\.+(?={_URL_SCHEME_START}))?"
        ),
    ),
    # PEM ("RSA PRIVATE KEY", "OPENSSH PRIVATE KEY"...), PGP ("PGP PRIVATE KEY BLOCK", #366; "PGP SECRET KEY
    # BLOCK" from tools other than GnuPG, #379) and ssh.com's SSH2 header (four dashes and a space around "BEGIN SSH2 ENCRYPTED PRIVATE KEY") (#379)
    (
        "private_key_block",
        re.compile(
            r"-{4,5} ?BEGIN [A-Z0-9 ]*(?:PRIVATE|SECRET) KEY(?: BLOCK)? ?-{4,5}"
        ),
    ),
    # A password inside a URL's authority: postgres://user:pw@host, https://x:tok@host.
    (
        "url_inline_password",
        # the scheme is read back from `://`, at most 32 of its characters: with \b and an
        # open-ended scheme, each word of `a-a-a...` was a fresh start scanning to the end
        # (#381). Bounded, any start costs at most 32 steps, and every URL main found is
        # still found: after a diff's `+`, `++` or `--`, after `_`, in `Git+https`. Any
        # case, as RFC 3986 reads a scheme: `HTTPS://` and `Postgres://` too (#424).
        re.compile(r"[A-Za-z0-9+.\-]{1,32}://[^/\s:@]+:[^/\s@]{6,}@"),
    ),
    ("secret_assignment", _secret_assignment()),
)

#: Keys the vendors print in their own documentation, so they appear in transcripts
#: wherever someone pastes a doc snippet. A credential check that stops a session for one
#: teaches nobody anything. Spelled in split literals: this module is scanned by the rule
#: it implements. An entry matches only as the whole token (or the whole value of an
#: assignment), never as a prefix, so a real key that merely starts like one is still found.
EXAMPLE_KEYS: frozenset[str] = frozenset(
    {
        "AKIA" + "IOSFODNN7EXAMPLE",
        "wJalrXUtnFEMI/K7MDENG/" + "bPxRfiCYEXAMPLEKEY",
        "sk_" + "test_4eC39HqLyjWDarjtT1zdp7dc",
    }
)

#: The three home roots, spelled in split literals so that this module — which is
#: scanned by the very rule it implements — carries none of them as a matchable string.
#: The root account's home has no name segment; the other two take exactly one, and that
#: segment is the part that identifies somebody. The anonymous root gets its own,
#: looser trailing guard, because it turns up at the end of a sentence — "`~` means
#: <root home>." — where a period is punctuation rather than part of the path.
_ROOTS = ("Users", "home", "root")
_NAMED, _ANON = _ROOTS[:2], _ROOTS[2]

_ABS_PATH_RE = re.compile(
    r"(?<![\w~])(?:"
    + "|".join(rf"/{r}/[\w.\-]+" for r in _NAMED)
    + rf"|/{_ANON}(?![\w\-]|\.\w))(?![\w\-])"
)

#: The same roots after Claude Code's directory-name encoding, which turns ``/``, ``_``
#: and ``.`` into ``-``. Reversible by eye, and every bit as identifying.
#:
#: One spelling is a command's long option and not a path: two dashes that start a word,
#: the anonymous root's name (or that name and ``-dir``), and the word's end (no letter,
#: digit, ``_``, ``-``, slash or ``.word`` after it). It is left alone, so that a filed
#: command still runs. Anything else after two dashes, or after more, is a path still.
#: So a removed line of a diff that is only the bare home reads as the option, and stays.
_OPTION_MAY_START = r"\s\"'`(\[{|,;="
_NOT_AN_OPTION = (
    rf"(?:(?<!-)|(?<=[^{_OPTION_MAY_START}]-)"
    rf"|(?!-{_ANON}(?:-dir)?(?![\w\-/\\]|\.\w)))"
)
_ENCODED_PATH_RE = re.compile(
    r"(?<![\w])(?:"
    + "|".join(rf"-{r}-[A-Za-z0-9]+" for r in _NAMED)
    + rf"|{_NOT_AN_OPTION}-{_ANON}(?![\w]))"
)

#: What a home that is not this machine's is rewritten to. Keeps the tail, drops the who.
FOREIGN_HOME = "~other"


#: Characters Claude Code turns into ``-`` when it encodes a working directory into a
#: directory name. The Windows separator and drive colon are included so that a home on
#: that platform is covered by the same rule rather than silently not matching.
_ENCODED_FROM = "/\\_.:"


def _encoded(path: str) -> str:
    """A path as Claude Code encodes it into a directory name.

    The Windows example compares rather than prints, because its output would itself be
    an encoded home path — and this module is scanned by the rule it implements.

    >>> _encoded("/a/b_c.d")
    '-a-b-c-d'
    >>> _encoded("C:" + chr(92) + "Us" + "ers" + chr(92) + "bob") == "C--Us" + "ers-bob"
    True
    """
    for ch in _ENCODED_FROM:
        path = path.replace(ch, "-")
    return path


def default_aliases() -> dict[str, str]:
    """The rewrites applied when a caller supplies none: this machine's home → ``~``.

    Both spellings of it, because the encoded form appears in transcripts as often as
    the literal one.

    >>> sorted(set(default_aliases().values()))
    ['~']
    """
    home = str(Path.home())
    return {home: "~", _encoded(home): "~"}


def _anchored(src: str) -> re.Pattern:
    """Match *src* only at a boundary, so a longer sibling name is left alone.

    Which characters count as a boundary depends on the spelling. In a path, ``-`` is an
    ordinary name character, so ``…/bob`` must not match inside ``…/bobby``. In the
    dash-encoded form ``-`` is the *separator*, so the same rule would stop the alias
    matching at all — an encoded home is always followed by more of the path.

    Where this machine's own home is the anonymous root, its encoded form also spells a
    command's long option, which is left alone here as in :data:`_ENCODED_PATH_RE`.

    >>> bool(_anchored("/a/bob").search("/a/bobby"))
    False
    >>> bool(_anchored("-a-bob").search("-a-bob-proj"))
    True
    >>> bool(_anchored("-a-bob").search("-a-bobby"))
    False
    """
    trailing = r"(?![\w.\-])" if ("/" in src or "\\" in src) else r"(?![\w.])"
    leading = _NOT_AN_OPTION if src == f"-{_ANON}" else ""
    return re.compile(leading + re.escape(src) + trailing)


def apply_aliases(text: str, aliases: Mapping[str, str] | None = None) -> str:
    """Replace each alias at a path boundary, longest key first. Nothing else.

    Longest-first matters: a home directory and a projects directory beneath it are both
    aliases, and the more specific one must win. Boundary-anchoring matters for the
    opposite reason: a bare ``str.replace`` turns a *longer* sibling name into a
    half-rewritten mess — a home of ``…/bob`` would mangle ``…/bobby`` into ``~by``,
    corrupting the path and leaving half the other name behind.

    Separate from :func:`rewrite_paths` because auditing and scrubbing want different
    things: an audit must still be able to *see* a foreign home path in order to report
    it, which it could not if every caller had already rewritten one away.

    >>> apply_aliases("/a/b/c and /a", {"/a": "~", "/a/b": "$B"})
    '$B/c and ~'
    >>> apply_aliases("/a2/x", {"/a": "~"})
    '/a2/x'
    """
    aliases = default_aliases() if aliases is None else aliases
    for src in sorted(aliases, key=len, reverse=True):
        text = _anchored(src).sub(aliases[src].replace("\\", "\\\\"), text)
    return text


def rewrite_paths(text: str, aliases: Mapping[str, str] | None = None) -> str:
    """Apply the aliases, then rewrite every home path they did not cover.

    A transcript from an ssh session names *that* machine's home, and a CI traceback
    names a runner's; neither is covered by an alias derived from this process. They are
    rewritten to :data:`FOREIGN_HOME`, which keeps the tail of the path and drops the
    part that identifies somebody.

    >>> rewrite_paths("/ro" + "ot/py/x", aliases={})
    '~other/py/x'
    >>> rewrite_paths("-Us" + "ers-someone-proj", aliases={})
    '~other-proj'
    """
    text = apply_aliases(text, aliases)
    text = _ABS_PATH_RE.sub(FOREIGN_HOME, text)
    return _ENCODED_PATH_RE.sub(FOREIGN_HOME, text)


#: The patterns whose match is ``name = value``: an example key is their whole value.
_ASSIGNMENTS = frozenset({"secret_assignment", "aws_secret_access_key"})


def _is_example(matched: str, examples: Iterable[str], name: str = "") -> bool:
    """Whether a credential match is a documented example key: the whole match, or, for
    an assignment (`secret_assignment`, `aws_secret_access_key`), its whole value.

    The value is everything after the assignment's first `:` or `=` (a `:=` or `==`
    counts as one), so a secret that merely ends in `=<example>` is not an example
    (#416). Every other pattern, a JSON Web Token or a bearer token included, is an
    example only as a whole: a `=` there is padding or a glued part, never an
    assignment (#414).

    >>> ex = {"abc123"}
    >>> _is_example("abc123", ex), _is_example("key = 'abc123'", ex, "secret_assignment")
    (True, True)
    >>> _is_example("abc1234", ex), _is_example("key = abc123456", ex, "secret_assignment")
    (False, False)
    >>> _is_example("pass" "word=s3cretvalue1=abc123", ex, "secret_assignment")
    False
    >>> _is_example("Bearer s3cretvalue1=abc123", ex, "bearer_token")
    False

    An assignment's value that goes on past a `:`, `;` or `%` (#418) is still the example
    when its head is one and what follows holds nothing that looks like a secret: a
    port, a query, a `;x`. Only `secret_assignment`'s value has such a tail; elsewhere
    the whole value must be the example.

    >>> _is_example("token=abc123:8080", ex, "secret_assignment")
    True
    >>> _is_example("token=abc123;s3cretvalue1234567", ex, "secret_assignment")
    False
    """
    if matched in examples:
        return True
    if name not in _ASSIGNMENTS:
        return False
    parts = re.split(r"\s*[:=]+\s*", matched, maxsplit=1)  # `:=`, `==` are one
    if len(parts) != 2:
        return False
    value = re.sub(rf"^(?i:{_LITERAL_OPEN})", "", parts[1]).strip(_QUOTES)
    if value in examples:
        return True
    if name != "secret_assignment":  # the one pattern whose value has a tail
        return False
    head, *rest = re.split(r"[:;%]", value, maxsplit=1)
    return bool(rest) and head in examples and not _has_secret_run(rest[0])


def _has_secret_run(text: str) -> bool:
    """Whether *text* holds a run an assignment's value could be: 16 or more of its
    characters, with a letter and a digit.

    >>> _has_secret_run("8080/path"), _has_secret_run("x;s3cretvalue1234567")
    (False, True)
    """
    return any(
        re.search(r"[A-Za-z]", run) and re.search(r"\d", run)
        for run in re.findall(r"[A-Za-z0-9+/=_\-.]{16,}", text)
    )


def find_credentials(
    text: str, *, examples: Iterable[str] = EXAMPLE_KEYS
) -> list[tuple[str, int]]:
    """Every credential-pattern hit, as ``(pattern_name, offset)`` pairs.

    The matched text is never returned — only where it is and what it looked like. A hit
    that is one of the *examples* (vendor documentation keys) is not a credential; pass
    ``examples=()`` to count them.

    >>> find_credentials("nothing to see here")
    []
    >>> find_credentials("AKIA" + "B" * 16)
    [('aws_access_key_id', 0)]
    >>> find_credentials("AKIA" + "IOSFODNN7EXAMPLE")
    []
    >>> find_credentials("AKIA" + "IOSFODNN7EXAMPLE", examples=())
    [('aws_access_key_id', 0)]
    """
    examples = frozenset(examples)
    # the text as it is, then its view (#408): a hit on either counts, so the view only
    # adds what an escape sequence hid, and never loses what the text shows
    hits: dict[tuple[str, int], None] = {}  # ordered as found, as before: by pattern
    for source in dict.fromkeys((text, _view(text))):
        for name, pattern in (*CREDENTIAL_PATTERNS, *_FOUND_ALSO):
            for m in _matches(name, pattern, source):
                if not _is_example(text[m.start() : m.end()], examples, name):
                    hits[(name, m.start())] = None
    return sorted(hits, key=lambda t: t[1])


#: A whole private key, header to footer (or to the end of the text).
_KEY_BLOCK = re.compile(
    r"-{4,5} ?BEGIN [A-Z0-9 ]*(?:PRIVATE|SECRET) KEY(?: BLOCK)? ?-{4,5}.*?"
    r"(?:-{4,5} ?END [A-Z0-9 ]*(?:PRIVATE|SECRET) KEY(?: BLOCK)? ?-{4,5}|\Z)",
    re.DOTALL,
)
#: Patterns run beside CREDENTIAL_PATTERNS when finding and in the union, never alone:
#: an assignment's value without its tail, which the tail may have run over (#428).
_FOUND_ALSO: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("secret_assignment", _secret_assignment(tail=False)),
)

#: The assignments whose value can hide another (#429).
_NESTED = frozenset({"secret_assignment"})
#: The letters of a literal's prefix, in either case.
_PREFIX_LETTERS = frozenset(_LITERAL_PREFIX + _LITERAL_PREFIX.upper())
#: What may close a value just after a hidden key's name: its own separator or quote.
_KEY_CLOSERS = frozenset("=:!'\"")


def _matches(name: str, pattern: re.Pattern[str], source: str) -> Iterator[re.Match]:
    """*pattern*'s matches on *source*; for an assignment (:data:`_NESTED`), also that of
    a key that ends an earlier match's value (#429): in `token=<A>+=password = <S>` the
    first value takes `+=password` with it and stops at the space, so `password = <S>`
    is never a match of :meth:`re.finditer`.

    Only the key at the very end of a value can reach past it: a key in the middle has
    the rest of the value after it, so its own value ends where the outer one does. So
    one match is tried per value, at the name that ends it, and kept only when it goes
    further: linear. The first, sequential pass of :func:`redact_credentials` does not
    use this; the union pass, through :func:`_independent_hits`, withholds these.

    >>> text = "token=" + "Ab1" * 6 + "+=password = " + "Zx9" * 6
    >>> [m.group(1)[:3] for m in _matches("secret_assignment", _secret_assignment(), text)]
    ['Ab1', 'Zx9']
    """

    def back_over(chars: frozenset[str], source: str, start: int, floor: int) -> int:
        while start > floor and source[start - 1] in chars:
            start -= 1
        return start

    for m in pattern.finditer(source):
        yield m
        if name not in _NESTED:
            continue
        floor, start = m.start(1), m.end()
        start = back_over(_KEY_CLOSERS, source, start, floor)
        if start < len(source) and source[start] in _QUOTES:
            # the letters of a prefixed literal, `password=b'`, are not the key's (#433);
            # a backtick stands right after the match, never in it
            prefix = back_over(_PREFIX_LETTERS, source, start, max(floor, start - 2))
            start = back_over(_KEY_CLOSERS, source, prefix, floor)
        start = back_over(_KEY_CHARS, source, start, floor)
        if (inner := pattern.match(source, start)) and inner.end() > m.end():
            yield inner


#: Shapes redacted from shown output but not refused by :func:`scrub` (which raises): an
#: HTTP bearer token printed by a check.
_REDACT_ALSO: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("bearer_token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=\-]{16,}")),
)


def redact_credentials(text: str, *, examples: Iterable[str] = EXAMPLE_KEYS) -> str:
    """*text* with every credential-pattern hit replaced by ``[withheld: <pattern>]``:
    for text that is shown or kept but never meant to carry one, such as a check's
    output (#357). A documented example key is left as it is.

    >>> redact_credentials("token ghp_" + "a" * 36 + " ok")
    'token [withheld: github_token] ok'
    >>> redact_credentials("nothing here")
    'nothing here'
    """
    examples = frozenset(examples)
    original = text
    # Each placeholder in the text being redacted, as [start, end, original start,
    # original end, name]: the sequential passes below are the redaction as it was
    # (#412, #414), and these marks say which characters of the original each withheld.
    Mark = list  # noqa: N806 (a local alias, for the annotations)

    def withhold(
        text: str,
        view: str,
        marks: list[Mark],
        pattern: re.Pattern,
        name: str,
        *,
        whole_block: bool = False,
    ) -> tuple[str, str, list[Mark]]:
        # matched on the view, replaced in both: the spans are the same, and the view of
        # "[withheld: ...]" is itself, so the view is built once, not once per pattern
        parts, view_parts, new_marks = [], [], []
        last = i = 0
        off = 0  # original position minus current one, past the marks seen
        grow = 0  # new position minus current one, past the matches replaced
        for m in pattern.finditer(view):
            a, b = m.span()
            hit = text[a:b]
            if not whole_block and _is_example(hit, examples, name):
                continue
            while i < len(marks) and marks[i][1] <= a:
                cs, ce, os_, oe, nm = marks[i]
                new_marks.append([cs + grow, ce + grow, os_, oe, nm])
                off += (oe - os_) - (ce - cs)
                i += 1
            placeholder = f"[withheld: {name}]"
            start = a + grow
            orig_a, orig_b = a + off, None
            if i < len(marks) and marks[i][0] < a:  # begins inside a placeholder
                cs, ce, os_, oe, nm = marks[i]
                new_marks.append([cs + grow, start, os_, os_, nm])
                orig_a = os_
            while i < len(marks) and marks[i][0] < b:
                cs, ce, os_, oe, nm = marks[i]
                i += 1
                if ce > b:  # ends inside a placeholder: its rest stays, as text
                    off += (oe - os_) - (b - cs)  # the rest counts when passed
                    orig_b = oe
                    marks.insert(i, [b, ce, oe, oe, nm])
                else:
                    off += (oe - os_) - (ce - cs)
            if orig_b is None:
                orig_b = b + off
            new_marks.append([start, start + len(placeholder), orig_a, orig_b, name])
            parts += [text[last:a], placeholder]
            view_parts += [view[last:a], placeholder]
            grow += len(placeholder) - (b - a)
            last = b
        if not parts:
            return text, view, marks
        for cs, ce, os_, oe, nm in marks[i:]:
            new_marks.append([cs + grow, ce + grow, os_, oe, nm])
        return (
            "".join(parts) + text[last:],
            "".join(view_parts) + view[last:],
            new_marks,
        )

    def every_pattern(
        text: str, view: str, marks: list[Mark], *, first_pass: bool = False
    ) -> tuple[str, list[Mark]]:
        # a key's body, not only its header line; to the end when no END line follows
        text, view, marks = withhold(
            text, view, marks, _KEY_BLOCK, "private_key_block", whole_block=True
        )
        for name, pattern in (*CREDENTIAL_PATTERNS, *_REDACT_ALSO):
            if first_pass and name == "json_web_token":
                # before #412 a token after a `\n` or a colour code was taken here, ahead
                # of any later pattern that could take part of it (#413)
                jwt_view = _first_pass_view(text)
                text, _, marks = withhold(text, jwt_view, marks, pattern, name)
                view = text
            else:
                text, view, marks = withhold(text, view, marks, pattern, name)
        return text, marks

    # the text as it is first, as before #412, then the view of what is left: the view
    # only withholds more, what an escape sequence hid
    text, marks = every_pattern(text, text, [], first_pass=True)
    view = _view(text)
    if view != text:
        text, marks = every_pattern(text, view, marks)
    spans = [(os_, oe, nm) for _, _, os_, oe, nm in marks if oe > os_]
    # Then every pattern on its own, on the original and its views: where two hits
    # overlap, the one taken first above left the other's characters in the clear, so
    # the union of the overlapping spans is withheld, as one placeholder (#415).
    extra = list(_independent_hits(original, examples))
    placed = _union_spans(spans, extra) if extra else spans
    # A placeholder's edge is a boundary a key's own `\b` or lookahead can now pass: a
    # key glued to a URL's scheme was no hit, then the URL's placeholder cut it off
    # and it showed (#420). So the visible text beside each new placeholder is matched
    # again, as many rounds as new hits keep appearing, up to a bound.
    edges = set(placed)
    for _ in range(_BOUNDARY_ROUNDS):
        found = list(_boundary_hits(original, placed, edges, examples))
        if not found:
            break
        before = set(placed)
        placed = _union_spans(placed, found)
        edges = set(placed) - before
    if placed is spans:
        return text
    return _render(original, placed)


def _independent_hits(
    text: str, examples: frozenset[str]
) -> Iterator[tuple[int, int, str]]:
    """Every pattern's own hits on *text* and on its views, as ``(start, end, name)``."""
    views = dict.fromkeys((text, _view(text)))
    for source in views:
        for m in _KEY_BLOCK.finditer(source):
            yield m.start(), m.end(), "private_key_block"
        for name, pattern in (*CREDENTIAL_PATTERNS, *_REDACT_ALSO, *_FOUND_ALSO):
            floor = 0
            for m in _matches(name, pattern, source):
                start = m.start()
                if name == "url_inline_password":
                    start, floor = _glued_start(source, start, floor), m.end()
                if not _is_example(text[m.start() : m.end()], examples, name):
                    yield start, m.end(), name
    first = _first_pass_view(text)
    if first not in views:
        for m in dict(CREDENTIAL_PATTERNS)["json_web_token"].finditer(first):
            if not _is_example(text[m.start() : m.end()], examples, "json_web_token"):
                yield m.start(), m.end(), "json_web_token"


#: The characters of a key a URL's scheme can be glued to (#422). Not ``=``, ``/``, ``:``
#: or quotes: ``DATABASE_URL=postgres://...`` keeps its name, a path its folders.
_GLUED_KEY_CHARS = _KEY_CHARS | {"+"}


def _glued_start(source: str, start: int, floor: int) -> int:
    """Where a URL hit at *start* begins once the run of key characters it cuts is added.

    The scheme is read back from ``://``, so a key glued to it loses its last characters
    to the scheme, and what is left is too short for its own pattern (#422). When a key
    character comes right before the hit, the whole run of them is withheld with the
    URL, back to *floor* (the end of the previous URL hit, so the scan stays linear).

    >>> _glued_start("see AbC1x://u", 7, 0)
    4
    >>> _glued_start("see x://u", 4, 0)
    4
    """
    i = start
    while i > floor and source[i - 1] in _GLUED_KEY_CHARS:
        i -= 1
    return i


def _union_spans(
    spans: list[tuple[int, int, str]], extra: list[tuple[int, int, str]]
) -> list[tuple[int, int, str]]:
    """*spans* and the pieces of *extra* they leave uncovered, sorted and disjoint.

    *spans* are placeholders already decided (disjoint, sorted; they keep their names),
    *extra* other hits. A hit's characters that no span covers become a piece under its
    own name, beside the spans; pieces that overlap merge into one. Spans that only
    touch stay apart.

    >>> _union_spans([(0, 2, "x")], [(1, 4, "y"), (6, 8, "z"), (0, 1, "w")])
    [(0, 2, 'x'), (2, 4, 'y'), (6, 8, 'z')]
    >>> _render("ab-cd-ef", _)
    '[withheld: x][withheld: y]d-[withheld: z]'
    """
    starts = [s for s, _, _ in spans]
    pieces = []
    for s, e, n in sorted(extra):
        # walk the spans from the last one starting at or before s, keeping the gaps
        k = max(bisect.bisect_right(starts, s) - 1, 0)
        pos = s
        while pos < e:
            while k < len(spans) and spans[k][1] <= pos:
                k += 1
            if k < len(spans) and spans[k][0] <= pos:
                pos = spans[k][1]
                continue
            gap_end = min(e, spans[k][0]) if k < len(spans) else e
            pieces.append((pos, gap_end, n))
            pos = gap_end
    merged: list[list] = []
    for s, e, n in sorted(pieces):
        if merged and s < merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e, n])
    return sorted([*spans, *map(tuple, merged)])


def _render(text: str, placed: list[tuple[int, int, str]]) -> str:
    """*text* with each of the sorted, disjoint *placed* spans as its placeholder."""
    out, last = [], 0
    for s, e, n in placed:
        out += [text[last:s], f"[withheld: {n}]"]
        last = e
    return "".join(out) + text[last:]


#: How many times the visible text beside new placeholders is matched again (#420): a
#: chain of keys glued end to end takes one round each, and the bound keeps it linear.
_BOUNDARY_ROUNDS = 4
#: The spaces put where a placeholder touches a stretch of visible text: longer than any
#: pattern's look-behind; no look-ahead reads across a space, and a hit that runs into
#: the pad is dropped.
_EDGE_PAD = " " * 8


def _boundary_hits(
    text: str,
    placed: list[tuple[int, int, str]],
    edges: set[tuple[int, int, str]],
    examples: frozenset[str],
) -> Iterator[tuple[int, int, str]]:
    """Hits wholly inside the visible text beside the *edges* among *placed*.

    Each stretch of text between two placeholders, next to one in *edges*, is matched
    as if each placeholder beside it were spaces, so a pattern's boundary passes there;
    a hit that would reach into a placeholder is not one.

    >>> key = "AIza" + "Sy" + "Q7w2E9r4T6y8U3i5O1p0A2s4D6f8G0h2K"
    >>> text = "a " + key + "x:" + "//u:pw123456@h"  # the URL's placeholder cut the key
    >>> list(_boundary_hits(text, [(41, 56, "u")], {(41, 56, "u")}, frozenset()))
    [(2, 41, 'google_api_key')]
    >>> text = "Bearer " + "x" * 32 + " abcdefghijklmnopqrstuvwx"  # a token-like word
    >>> list(_boundary_hits(text, [(7, 39, "t")], {(7, 39, "t")}, frozenset()))
    []
    """
    neighbours = [None, *placed, None]
    for k in range(len(placed) + 1):
        left, right = neighbours[k], neighbours[k + 1]
        gap_start = left[1] if left else 0
        gap_end = right[0] if right else len(text)
        if gap_end <= gap_start or not ({left, right} & edges):
            continue
        lpad = _EDGE_PAD if left else ""
        rpad = _EDGE_PAD if right else ""
        seg = text[gap_start:gap_end]
        for s, e, n in _independent_hits(lpad + seg + rpad, examples):
            s, e = s - len(lpad), e - len(lpad)
            if 0 <= s < e <= len(seg):
                yield gap_start + s, gap_start + e, n


def find_absolute_paths(
    text: str, aliases: Mapping[str, str] | None = None
) -> list[tuple[str, int]]:
    """Home paths — literal or encoded — still present after rewriting, with offsets.

    The example builds its path by concatenation and compares rather than printing,
    because this module's own source is scanned by the rule it implements: a literal
    home-rooted path in a docstring would violate the thing being documented.

    >>> home = "/Us" + "ers/someone"
    >>> [p for p, _ in find_absolute_paths(home + "/x", aliases={})] == [home]
    True
    >>> find_absolute_paths(home + "/x", aliases={home: "~"})
    []
    """
    aliased = apply_aliases(text, aliases)
    found = [(m.group(0), m.start()) for m in _ABS_PATH_RE.finditer(aliased)]
    found += [(m.group(0), m.start()) for m in _ENCODED_PATH_RE.finditer(aliased)]
    return sorted(found, key=lambda t: t[1])


def scrub(
    text: str, *, aliases: Mapping[str, str] | None = None, where: str = ""
) -> str:
    """Rewrite paths and raise on credentials. The only way text leaves openloops.

    ``where`` is a caller-supplied label (a session id, a file name) carried into the
    exception so a failed run can say *which* input tripped, without quoting it.

    The path check runs on the **output**, not the input, because ``aliases`` is
    caller-supplied: a rewrite can in principle produce a home path as easily as remove
    one, and a postcondition that is only true of benign inputs is not a postcondition.

    >>> scrub("built /nowhere/proj/x", aliases={"/nowhere/proj": "$PROJ"})
    'built $PROJ/x'
    """
    text = rewrite_paths(text, aliases)
    hits = find_credentials(text)
    if hits:
        name, offset = hits[0]
        raise CredentialFound(name, offset, where=where)
    leftover = [(m.group(0), m.start()) for m in _ABS_PATH_RE.finditer(text)]
    if leftover:
        raise AssertionError(
            f"egress postcondition failed: a home path survived rewriting at offset "
            f"{leftover[0][1]}{f' in {where}' if where else ''}. This is a bug in "
            "openloops.egress, or an alias whose replacement contains one."
        )
    return text


def scan(
    text: str, *, aliases: Mapping[str, str] | None = None, where: str = ""
) -> list[str]:
    """Report egress violations instead of raising — for auditing many files at once.

    Returns a list of human-readable problem descriptions, empty when the text is clean.
    :func:`scrub` is what production code calls; this is what the repository's own egress
    test calls, because a test that stopped at the first violation would take one run per
    problem to converge.

    >>> scan("all clear")
    []
    """
    problems = []
    for name, offset in find_credentials(apply_aliases(text, aliases)):
        problems.append(f"{where or '<text>'}: credential-shaped ({name}) at {offset}")
    for path, offset in find_absolute_paths(text, aliases):
        problems.append(f"{where or '<text>'}: absolute home path {path!r} at {offset}")
    return problems


def scan_files(
    paths: Iterable[Path], *, aliases: Mapping[str, str] | None = None
) -> list[str]:
    """Run :func:`scan` over each readable text file, accumulating every problem."""
    problems: list[str] = []
    for path in paths:
        try:
            text = Path(path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        problems.extend(scan(text, aliases=aliases, where=str(path)))
    return problems
