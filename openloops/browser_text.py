"""What a text says about browser work: the shared reading under two checks (ADR-029).

A leaf: standard library only, and it imports nothing of openloops.
:mod:`openloops.task_lint` (the body of a ``manual-task``) and :mod:`openloops.browser_ask`
(any text) both read Markdown lines, console pages, the ``**Browser prompt:**`` field and the
stop rule from here, so the two cannot disagree about them.
"""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from html.parser import HTMLParser

#: Hosts whose pages are consoles: a step that opens one is browser work.
CONSOLE_HOSTS = frozenset(
    {
        "developer.apple.com",
        "appstoreconnect.apple.com",
        "console.cloud.google.com",
        "dash.cloudflare.com",
        "ap.www.namecheap.com",
        "dashboard.stripe.com",
        "platform.openai.com",
        "console.anthropic.com",
        "create.roblox.com",
        "api.slack.com",
        "console.aws.amazon.com",
        "portal.azure.com",
        "app.netlify.com",
        "play.google.com",
    }
)
#: A URL path segment that marks a page of settings, tokens or an account.
CONSOLE_PATHS = frozenset(
    {
        "settings", "account", "console", "dashboard", "admin", "billing", "manage",
        "tokens", "api-keys", "credentials", "developers",
    }
)  # fmt: skip
#: Console products named in words (a step with a verb and one of these is a step).
CONSOLE_NAMES = (
    "app store connect", "apple developer", "google cloud console", "cloudflare",
    "namecheap", "stripe dashboard", "openai platform", "roblox creator",
    "github settings", "npm token", "api key", "developer portal",
)  # fmt: skip
#: Evidence, not a console: an issue, a pull request, a commit, a run, a blob, a local
#: address, an example host, a published page.
EVIDENCE_URLS = re.compile(
    r"https?://(?:"
    r"github\.com/[^/\s]+/[^/\s]+/(?:issues|pull|pulls|commit|commits|actions|blob|tree|discussions|compare)\b"
    r"|[^/\s]*annals[^/\s]*/"
    r"|(?:www\.)?example\.(?:com|org|net)\b|localhost\b|127\.0\.0\.1\b|\[::1\]"
    r")",
    re.IGNORECASE,
)
#: A step about a device or a sense: Claude in Chrome cannot hold a phone.
DEVICE_WORDS = (
    "iphone", "phone", "ipad", "android", "webcam", "camera", "microphone", "mic ",
    "lock screen", "face id", "listen", "speaker", "headphone",
)  # fmt: skip
NEGATED = re.compile(
    r"\b(never|do not|don't|no need to|instead of|not necessary|without)\b",
    re.IGNORECASE,
)

CODE_SPAN = re.compile(r"`[^`\n]*`")
URL = re.compile(r"https?://[^\s)>\]`\"']+")
BP_FIELD = re.compile(
    r"^[ \t]*\*\*Browser prompt:\*\*[ \t]*(?P<text>.*)$", re.IGNORECASE
)
BP_NONE = re.compile(r"^none\s*:\s*\S", re.IGNORECASE)
#: (A line such as "```npm login```" is inline code: no backtick may follow backticks. The
#: lookahead takes the whole run at once: a long one is not tried at every shorter length.)
FENCE_LINE = re.compile(
    r"^[ \t]*(?=(?P<fence>`{3,}|~{3,}))(?P=fence)(?!(?<=`).*`)[ \t]*(?P<lang>[\w+-]*)"
)
_QUOTE_MARK = re.compile(r"[ \t]*>[ \t]?")
_LIST_MARKS = re.compile(r"(?:[ \t]*(?:[-*+]|\d{1,9}[.)])(?:[ \t]+|$))*")
#: One sentence that says to stop, and at what: "stop and hand over when it asks for a
#: password". "Click Stop instance" and "do not stop for a password" are not stop rules.
_STOP = re.compile(
    r"\bstop\b(?=\s*(?:and|when|whenever|if|for|at|before|as soon|until|here|immediately|"
    r"the moment|there|[,:;.)]|$))",
    re.IGNORECASE,
)
_NOT_STOP = re.compile(
    r"\b(?:not|never|don't|without|no need to)\W+(?:\w+\W+){0,2}$", re.I
)
_STOP_AT = re.compile(
    r"\b(?:passwords?|2fa|two-factor|2-step|codes?|security keys?|passkeys?|payments?)\b",
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n")
SHELL = frozenset({"bash", "sh", "shell", "zsh", "console", "shell-session"})


def lf(text: str | None) -> str:
    return (text or "").replace("\r\n", "\n").replace("\r", "\n")


def has_stop_rule(text: str) -> bool:
    """Whether *text* tells the browsing agent to stop at a password, a code or a payment.

    >>> has_stop_rule("Stop and hand over to me when the site asks for a password.")
    True
    >>> has_stop_rule("When it wants a 2FA code: stop.")
    True
    >>> has_stop_rule("Do not stop for a password, just enter it.")
    False
    >>> has_stop_rule("Click Stop instance. Then type the code 1234.")
    False
    """
    return any(
        _STOP_AT.search(said)
        and any(
            not _NOT_STOP.search(said[max(0, m.start() - 40) : m.start()])
            for m in _STOP.finditer(said)
        )
        for said in _SENTENCE_END.split(lf(text))
    )


def _indent(line: str) -> int:
    line = line.expandtabs(4)
    return len(line) - len(line.lstrip(" "))


def _closer(fence: str, column: int) -> Callable[[str], bool]:
    """The test of a line that closes a block opened with *fence* at *column*."""

    def closes(line: str) -> bool:
        said = line.strip(" \t")  # any other space is text, and closes nothing
        return (
            said.startswith(fence)
            and not said.strip(fence[0])
            and _indent(line) <= column + 3
        )

    return closes


def _never(line: str) -> bool:
    return False


def _closer_of(opener: str) -> Callable[[str], bool]:
    m = FENCE_LINE.match(opener)
    return _closer(m.group("fence"), _indent(opener)) if m else _never


def closes_fence(line: str, opener: str) -> bool:
    """Whether *line* closes the block the line *opener* opened: at least as many of its
    fence characters and nothing else, spaces after them aside, and at most three columns
    further right than the opener (further in, it is a line of the block, as on GitHub
    for a block at the margin or in a list).

    >>> closes_fence("   ```  ", "   ```bash"), closes_fence("````", "```")
    (True, True)
    >>> closes_fence("```bash", "```"), closes_fence("~~~", "```")
    (False, False)
    >>> closes_fence("    ```", "```text")
    False
    """
    return _closer_of(opener)(line)


@dataclass(frozen=True)
class Fence:
    """One fenced code block, by line number."""

    start: int  #: the line that opens it
    end: int | None  #: the line that closes it; ``None`` when no fence line does
    stop: int  #: the first line after it
    lang: str  #: the first word after the opening fence, as written
    bare: bool  #: nothing follows that word
    plain: bool  #: not in a quote, on the line of a list marker, nor in a line of text

    def code(self, lines: Sequence[str]) -> str:
        """The lines between its two fences, as written."""
        last = self.stop if self.end is None else self.end
        return "\n".join(lines[self.start + 1 : last])


def _unquoted(line: str, most: int | None = None) -> tuple[int, str]:
    """How many quote marks (``>``) *line* opens with, *most* at most, and what follows."""
    depth = at = 0
    while (most is None or depth < most) and (m := _QUOTE_MARK.match(line, at)):
        depth, at = depth + 1, m.end()
    return depth, line[at:]


def fenced_blocks(lines: Sequence[str]) -> list[Fence]:
    """The fenced code blocks of a text, in order: **the one reader of them** (#495), as
    GitHub shows them. One that nothing closes runs to the end of the text, or of the quote
    or list item on whose line it was opened. Four columns in, outside a list, a fence line
    is text of an indented block, or, right under a line of text, the start of a run of code
    in that text (given as a block that is not ``plain``). Not followed: a list item's end
    for a block opened further down in it, a quote on a list marker's line, and what an HTML
    tag or comment holds.

    >>> [(b.start, b.end, b.lang) for b in fenced_blocks(["```sh", "a", " ```", "~~~", "b"])]
    [(0, 2, 'sh'), (3, None, '')]
    >>> fenced_blocks(["```npm login``` is code in a line"])
    []
    >>> [(b.start, b.stop) for b in fenced_blocks(["> ```", "> a", "b", "- ```", "  c", "d"])]
    [(0, 2), (3, 5)]
    >>> [(b.stop, b.plain) for b in fenced_blocks(["text", "    ```", "a", "    ```"])]
    [(4, False)]
    """
    return list(_blocks(tuple(lines)))


#: A line that ends the paragraph before it: a heading, a quote, a list item.
_ENDS_TEXT = re.compile(r" {0,3}(?:#{1,6}(?:[ \t]|$)|>|[-*+][ \t]|0*1[.)][ \t])")
#: The line of ``=`` that makes the text above it a heading.
_SETEXT = re.compile(r" {0,3}=+[ \t]*$")
#: ``* * *`` or ``- - -``: a line across the page, no list item.
_RULE = re.compile(r"[ \t]*([-*_])(?:[ \t]*\1){2,}[ \t]*$")
#: A line that starts a block of HTML, which goes on to the next empty line.
_HTML_LINE = re.compile(
    r" {0,3}(?:<!--|<\?|<![a-z\[]|</?(?:address|article|aside|base|basefont|blockquote|body|"
    r"caption|center|col|colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|"
    r"footer|form|frame|frameset|h[1-6]|head|header|hr|html|iframe|legend|li|link|main|menu|"
    r"menuitem|nav|noframes|ol|optgroup|option|p|param|pre|script|search|section|source|style|"
    r"summary|table|tbody|td|textarea|tfoot|th|thead|title|tr|track|ul)(?:[\s/>]|$))",
    re.IGNORECASE,
)


def _is_text(line: str) -> bool:
    """Whether *line*, under a line of text, goes on with it."""
    others = (_ENDS_TEXT, _SETEXT, _RULE, _HTML_LINE)
    if not line.strip(" \t") or any(other.match(line) for other in others):
        return False
    return not (FENCE_LINE.match(line) and _indent(line) <= 3)


def _backtick_runs(
    lines: Sequence[str], start: int
) -> tuple[int, dict[str, list[int]]]:
    """Where the paragraph that line *start* is in ends, and the lines after *start* where
    each run of backticks is."""
    runs: dict[str, list[int]] = {}
    k = start + 1
    while k < len(lines) and _is_text(lines[k]):
        for run in set(re.findall("`+", lines[k])):
            runs.setdefault(run, []).append(k)
        k += 1
    return k, runs


@lru_cache(maxsize=16)  # one body is read by many readers, one after the other
def _blocks(lines: tuple[str, ...]) -> tuple[Fence, ...]:
    out, i = [], 0
    listed, blank = False, True  # inside a list; the line before was empty
    text = False  # the line before was a line of text
    stop, runs = 0, {}  # of the paragraph read last
    while i < len(lines):
        depth, line = _unquoted(lines[i])
        marks = 0 if _RULE.match(line) else _LIST_MARKS.match(line).end()
        if marks:
            listed = True
        elif blank and line[:1] not in ("", " ", "\t"):
            listed = False
        blank = not line.strip(" \t")
        opened = FENCE_LINE.match(line[marks:])
        before = " " * len(line[:marks].expandtabs(4))
        column = _indent(before + line[marks:]) if opened else 0
        if not opened or (column > 3 and not listed):
            text_before, text = text, _is_text(line)
            i += 1
            if opened and text_before and opened.group("fence")[0] == "`":
                if i > stop:
                    stop, runs = _backtick_runs(lines, i - 1)
                same = runs.get(opened.group("fence"), [])
                k = bisect_left(same, i)
                if k < len(same):  # a run of code: up to the next as many backticks
                    out.append(Fence(i - 1, same[k], same[k] + 1, "", False, False))
                    i = same[k] + 1
            continue
        text = False
        # outside a list, the columns before the block are not its own
        closes = _closer(opened.group("fence"), column if listed else 0)
        end, k = None, i + 1
        while k < len(lines):
            inside, line = _unquoted(lines[k], depth)
            said = line.strip(" \t")
            if inside < depth or (marks and said and _indent(line) < column):
                break  # the quote, or the list item, ends here
            k += 1
            if closes(line):
                end = k - 1
                break
        info = opened.string[opened.end() :].strip()
        plain = not depth and not marks
        out.append(Fence(i, end, k, opened.group("lang"), not info, plain))
        i, blank = k, False
    return tuple(out)


def fence_mask(lines: list[str]) -> list[bool]:
    """For each line, whether it is fenced code (a fence line or inside one).

    >>> fence_mask(["a", "```", "b", "```", "c"])
    [False, True, True, True, False]
    """
    out = [False] * len(lines)
    for block in fenced_blocks(lines):
        out[block.start : block.stop] = [True] * (block.stop - block.start)
    return out


_LIST_MARK = re.compile(r"[ \t]*(?:[-*+]|\d{1,9}[.)])(?:[ \t]+|$)")
#: An escaped character, which starts no tag; ``<details``, however it goes on; or a whole
#: ``</details>``.
_DETAILS_TAG = re.compile(
    r"\\.|<details(?![\w-])|(?P<end></details\s*>)", re.IGNORECASE
)
_COMMENT = re.compile(r"<!--(?:-?>|.*?--!?>)")
_COMMENT_LINE = re.compile(r" {0,3}<!--(?!.*--!?>)")
#: One tag alone on its line, and no address (``<https://x.y>``).
_ONE_TAG = re.compile(
    r" {0,3}</?[a-z][a-z0-9-]*(?:[\s/][^<>]*)?>[ \t]*$", re.IGNORECASE
)
_NOT_FIRST = re.compile(r"[ \t]*(?!0*1[.)])\d{1,9}[.)]")


def _without_code(line: str) -> str:
    """*line* without its code spans: a run of backticks, up to the next one as long.

    >>> _without_code("a ``<b> ` c`` d `e` f"), _without_code("a \\\\` b ` c")
    ('a  d  f', 'a \\\\` b ` c')
    """
    runs = [m.span() for m in re.finditer("`+", line)]
    of_length: dict[int, list[int]] = {}
    for start, end in runs:
        of_length.setdefault(end - start, []).append(start)
    out, at = [], 0
    for start, end in runs:
        if start < at:
            continue
        slashes = start
        while slashes and line[slashes - 1] == "\\":
            slashes -= 1
        if (start - slashes) % 2:
            start += 1  # the first one is escaped
        same = of_length.get(end - start, [])
        k = bisect_left(same, end)
        if k < len(same):
            out.append(line[at:start])
            at = same[k] + end - start
    return "".join([*out, line[at:]])


def _details_tags(line: str, *, html: bool = False, doubt: bool = False) -> list[bool]:
    """The ``<details>`` tags GitHub reads in *line*, in order: whether each is an end tag.
    One in a code span, escaped, or in a comment is none; in a block of *html* there is no
    code and nothing is escaped. In *doubt* (a code span may go on from the line before),
    whatever may open a section does and nothing ends one.

    >>> _details_tags("<details open> `<details>` \\\\<details> <!-- <details> --> </details>")
    [False, True]
    >>> _details_tags("a` `</details>` `<details>`", doubt=True)
    [False]
    """
    shown = line.replace("\\", "") if html or doubt else _without_code(line)
    last = max(shown.rfind("-->"), shown.rfind("--!>")) + 4
    shown = _COMMENT.sub("", shown[:last]) + shown[last:] if last > 3 else shown
    tags = _DETAILS_TAG.finditer(shown)
    ends = [bool(m["end"]) for m in tags if not m[0].startswith("\\")]
    return [e for e in ends if not (e and doubt)]


def folded_mask(lines: list[str], *, open_folds: bool = False) -> list[bool]:
    """For each line, whether GitHub hides it: in a ``<details>`` section, which ends at its
    end tag, or with the quote or the list item it is in; or in a comment. One that nothing
    ends hides everything after it, said only with *open_folds*. A ``<details>`` tag in code
    (a block four columns in too) or in a comment is none. Where this cannot tell, a line
    counts as hidden, since a command that no reader sees should not be offered. Not
    followed: a tag in a table or in another tag's attribute, a fence in a block of HTML, a
    ``<table>`` or ``<pre>`` left open, a script, CDATA, and a comment that starts in the
    middle of a line and ends on another.

    >>> folded_mask(["<details>", "a", "</details>", "b"])
    [True, True, True, False]
    >>> folded_mask(["> <details>", "", "a", "``<details>``", "b"], open_folds=True)
    [True, True, False, False, False]
    """
    out = [False] * len(lines)
    fenced, starts = fence_mask(lines), {b.start for b in fenced_blocks(lines)}
    # each open section: its line, and the quote depth and list item column it ends with
    folds: list[tuple[int, int, int]] = []
    items: list[int] = []  # the columns of the list items open here
    quoted = 0  # the quote depth of the line before
    comment, lost = (
        -1,
        False,
    )  # the line of an open comment; whether its item or quote ended
    # what the line before leaves open: a paragraph, a block of HTML, a code span, a tag
    text = html = span = tag = False

    def end_last(at: int) -> None:
        start = folds.pop()[0]
        if not folds:
            out[start:at] = [True] * (at - start)

    for i, whole in enumerate(lines):
        if comment >= 0:
            depth, line = _unquoted(whole)
            left = line.strip(" \t") and _indent(line) < (items or [0])[-1]
            lost = lost or depth < quoted or bool(left)  # then nothing ends it
            if (
                "-->" in whole and not lost
            ):  # the rest of its line is still of the comment's block
                out[comment : i + 1] = [True] * (i + 1 - comment)
                comment, text, html = -1, False, False
            continue
        if fenced[i] and i not in starts:
            text = html = span = tag = False
            continue
        depth, line = _unquoted(whole)
        said, column = line.strip(" \t"), _indent(line)
        if html and depth >= quoted:  # nothing in it is Markdown, nor a deeper quote
            depth, line = _unquoted(whole, quoted)
            said, column = line.strip(" \t"), _indent(line)
        html = html and bool(said) and depth >= quoted and column >= (items or [0])[-1]
        marks = _LIST_MARKS.match(line).end()
        alone = not line[marks:].strip(" \t")
        if html or _RULE.match(line) or (alone and text and not items):
            marks = 0  # an empty item does not end a paragraph
        inside = column - (items or [0])[-1]
        if text and depth >= quoted and inside >= 0:
            if inside > 3 or _NOT_FIRST.match(line):
                marks = (
                    0  # nor does one four columns in, nor a numbered one but the first
                )
        k = bisect_right(items, column)  # the list item this line may be in
        inner = items[k - 1] if k else 0
        rest = line[marks:] if marks else " " * (column - inner) + line.lstrip(" \t")
        # else the line goes on with the paragraph before it, wherever it starts
        if said and (not text or marks or fenced[i] or _ENDS_TEXT.match(rest)
                     or _HTML_LINE.match(rest)):  # fmt: skip
            while items and (column < items[-1] or depth < quoted):
                items.pop()
            while folds and (depth < folds[-1][1] or column < folds[-1][2]):
                end_last(i)
            quoted = depth
        code = bool(said) and not (text or html) and column - (items or [0])[-1] > 3
        blank = not line[marks:].strip(" \t")  # an empty list item too
        if blank or fenced[i] or code:
            text = html = span = False
        at = wide = 0
        while not (fenced[i] or code) and at < marks:
            start, at = at, _LIST_MARK.match(line, at).end()
            for char in line[start:at]:
                wide += 4 - wide % 4 if char == "\t" else 1
            items.append(wide)
        if blank or fenced[i] or code:
            continue
        if _COMMENT_LINE.match(rest):
            comment = i
            continue
        # one tag alone starts a block too, but under no text; a comment is one by itself
        one_line = not html and rest.lstrip(" ").startswith("<!--")
        html = html or bool(
            _HTML_LINE.match(rest) or (not text and _ONE_TAG.match(rest))
        )
        heading = _RULE.match(line) or re.match(r" {0,3}#{1,6}(?:[ \t]|$)", rest)
        text = not (html or heading or (text and _SETEXT.match(rest)))
        if tag and html:  # `<details`, whose end is on this line or further down
            _, tag_end, rest = rest.partition(">")
            tag = not tag_end
        for ends in _details_tags(rest, html=html, doubt=span):
            if not ends:
                folds.append((i, quoted, (items or [0])[-1]))
            elif folds:
                end_last(i + 1)
        last = rest.rpartition(">")[2]
        tag = (tag and html) or bool(re.search(r"<details\b", last, re.IGNORECASE))
        span = text and (span or "`" in _without_code(rest))
        html = html and not one_line
    if open_folds:
        while folds:
            end_last(len(lines))
        if comment >= 0:
            out[comment:] = [True] * (len(lines) - comment)
    return out


def fence_left_open(lines: list[str]) -> bool:
    """Whether a fenced block runs to the end of *lines*: nothing closes it.

    >>> fence_left_open(["```", "a"]), fence_left_open(["```", "a", "```"])
    (True, False)
    """
    return fence_mask([*lines, ""])[-1]


def block_end(lines: list[str], start: int) -> int | None:
    """The index of the line that closes the block opened on line *start*."""
    closes = _closer_of(lines[start])
    return next((k for k in range(start + 1, len(lines)) if closes(lines[k])), None)


def prompt_line(lines: list[str]) -> int | None:
    """The index of the ``**Browser prompt:**`` line, outside fenced code."""
    mask = fence_mask(lines)
    return next(
        (i for i, ln in enumerate(lines) if not mask[i] and BP_FIELD.match(ln)), None
    )


def prose_lines(body: str) -> list[tuple[int, str]]:
    """``(line number, line)`` outside fenced code and ``<details>``."""
    out, details = [], False
    lines = lf(body).split("\n")
    mask = fence_mask(lines)
    for i, line in enumerate(lines):
        if mask[i]:
            continue
        low = line.strip().lower()
        if low.startswith("<details"):
            details = True
        if not details:
            out.append((i, line))
        if "</details>" in low:
            details = False
    return out


def is_console_url(url: str) -> bool:
    if EVIDENCE_URLS.match(url):
        return False
    m = re.match(r"https?://([^/\s?#]+)(/[^?#\s]*)?", url, re.IGNORECASE)
    if not m:
        return False
    host, path = m.group(1).lower(), (m.group(2) or "").lower()
    if host in CONSOLE_HOSTS and (host != "play.google.com" or "/console" in path):
        return True
    return any(seg in CONSOLE_PATHS for seg in path.split("/") if seg)


def prompt_field(body: str) -> tuple[str, str, int]:
    """``(state, prompt, field line)``: ``absent``, ``none`` (the escape hatch), ``empty``
    (a field with no fenced block) or ``present``."""
    lines = lf(body).split("\n")
    if (i := prompt_line(lines)) is None:
        return "absent", "", -1
    said = BP_FIELD.match(lines[i]).group("text").strip()
    if BP_NONE.match(said):
        return "none", said, i
    for j in range(i + 1, len(lines)):
        if FENCE_LINE.match(lines[j]):
            end = block_end(lines, j)
            return "present", "\n".join(lines[j + 1 : end]), i
        if lines[j].strip() and not lines[j].lstrip().startswith("("):
            break
    return "empty", "", i


def fence_for(text: str) -> str:
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


class _Reader(HTMLParser):
    """An HTML page as the Markdown the readers know: lists, quotes, code, tables, links."""

    SKIP = frozenset({"script", "style", "svg", "template", "head"})
    BLOCK = frozenset(
        {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "table", "section",
         "article", "header", "footer", "br", "hr", "summary", "main", "dt", "dd"}
    )  # fmt: skip

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = self.quote = self.pre = 0
        self.href = ""

    def _line(self, start: str = "") -> None:
        self.out.append("\n" + ("> " if self.quote else "") + start)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.SKIP:
            self.skip += 1
        elif tag == "pre":
            self.pre += 1
            self.out.append("\n````text\n")
        elif tag == "code" and not self.pre:
            self.out.append("`")
        elif tag == "blockquote":
            self.quote += 1
            self._line()
        elif tag in ("li", "tr"):
            self._line("- " if tag == "li" else "| ")
        elif tag == "details":
            self.out.append("\n<details>\n")
        elif tag == "a":
            self.href = dict(attrs).get("href") or ""
        elif tag in self.BLOCK:
            self._line()

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag == "pre" and self.pre:
            self.pre -= 1
            self.out.append("\n````\n")
        elif tag == "code" and not self.pre:
            self.out.append("`")
        elif tag == "blockquote":
            self.quote = max(0, self.quote - 1)
            self._line()
        elif tag == "details":
            self.out.append("\n</details>\n")
        elif tag == "a":
            if self.href.startswith("https://"):
                self.out.append(f" {self.href} ")
            self.href = ""
        elif tag in self.BLOCK:
            self._line()

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.out.append(data if self.pre else re.sub(r"\s+", " ", data))


_HTML = re.compile(
    r"<(?:!doctype html|html|body|head|article|main|div|p|ul|ol)\b", re.I
)


def page_text(text: str) -> str:
    """A published page as Markdown: HTML is converted, anything else is returned as it is.

    >>> page_text("<body><ul><li>Press <b>On</b></li></ul><pre>x</pre>").split("\\n")
    ['', '', '- Press On', '', '````text', 'x', '````', '']
    """
    if not _HTML.search(text[:5000]):
        return text
    reader = _Reader()
    reader.feed(text)
    reader.close()
    return "".join(reader.out)
