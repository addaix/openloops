"""Captures into the pile: from typed text, a session turn, voice, or a notes file (#268).

The pile (:mod:`openloops.pile`, GitHub issues in a private repo) is the capture inbox:
one place, the single source of truth once a capture is in it. This module adds the
ways in and the way out to a session, and nothing here writes to GitHub:

- :func:`capture_step`: the ``create_issue`` step that puts one capture on the pile, its
  body ending in a hidden marker with the capture's :func:`capture_key` (its words, with
  whitespace runs collapsed) and its source. The caller runs the step (ADR-014: openloops
  plans, the caller writes). A capture is the owner's own words, so like the capture
  Shortcut's it is not signed; a signature or an edit after the marker does not hide the
  key (:func:`keys_in` reads the last marker anywhere in the body).
- :func:`split_notes` / :func:`import_plan` / :func:`without`: a notes file's items,
  split on lines holding only dashes (``—``, ``–``, ``―``, ``⸺``) and whitespace; the
  steps for the items no **open** pile issue holds (words that match only a closed issue are
  captured again: a note written again is a new commitment); the file
  without the items an open pile issue holds. A leading YAML front matter block is never
  an item, nor, with ``keep_head``, the text above the first separator.
- :func:`import_notes`: the one I/O path for a notes source (``source=``, a
  :class:`FileNotes` for a path by default). By default it changes nothing and returns
  the plan. With ``remove_captured=True`` it removes from the source only the items whose
  key it **read back from an open pile issue**, never what a plan just sent, and only if
  the source still holds what was read; a file's old text is kept, 0600, under
  ``~/.local/share/openloops/notes-backups/``. Run it, run the steps, run it again with
  ``remove_captured``: an item leaves its source only once it is stored.
- :func:`dispatch_text`: a capture as paste-ready text for a session.

An item that looks like it holds a credential is never planned: it is reported as
``held`` (its line and the pattern's name, never the text) and stays in the file.

>>> [n.text for n in split_notes("a\\n—\\nb\\n  ——  \\nc")]
['a', 'b', 'c']
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

__all__ = [
    "SOURCES",
    "SEPARATOR",
    "MARKER",
    "MAX_TITLE",
    "DFLT_BACKUPS_DIR",
    "Note",
    "NotesSource",
    "FileNotes",
    "capture_key",
    "split_notes",
    "capture_marker",
    "parse_capture_marker",
    "strip_markers",
    "keys_in",
    "capture_title",
    "capture_step",
    "import_plan",
    "without",
    "captured_keys",
    "import_notes",
    "dispatch_text",
]

#: Where a capture came from (the marker's ``source``).
SOURCES = ("typed", "turn", "voice", "notes", "board")
_INVISIBLE = "​‌‍⁠﻿"
#: A line holding only dashes (em, en, horizontal bar, two- and three-em) and whitespace
#: (no-break spaces and invisible characters included) separates two items. Hyphens do
#: not: ``---`` is a Markdown rule or front matter, ``-`` a list item.
SEPARATOR = re.compile(rf"^[\s{_INVISIBLE}]*[—–―⸺⸻]+[\s{_INVISIBLE}]*$")
MARKER = "openloops-capture"
MARKER_VERSION = 1
#: A board event id (the phone board writes them; pile_events checks them with this).
EVENT_ID = re.compile(r"^[A-Za-z0-9_.:@~+-]{1,160}$")
#: Longest issue title made from a capture's first line.
MAX_TITLE = 80
DFLT_BACKUPS_DIR = Path("~/.local/share/openloops/notes-backups")
_KEY = re.compile(r"^[0-9a-f]{16}$")
_MARK = re.compile(r"^\s*<!--\s*" + MARKER + r"\s+(\{[^{}]*\})\s*-->\s*$")
#: YAML front matter at the very start: ``---`` ... ``---`` (the newline after it is not
#: part of the match).
_FRONT_MATTER = re.compile(r"\A﻿?---[ \t]*\r?\n.*?\n---[ \t]*\r?(?=\n|\Z)", re.S)
_PILE_LABEL = "pile"

#: The pile's open issues: the repository's own connection (no search-index lag, so an
#: item filed seconds ago is read back at once). Open only: the pile is emptied, so this
#: stays small, and a closed capture never stops the same words being captured again.
_OPEN_QUERY = """
query($owner: String!, $name: String!, $endCursor: String) {
  repository(owner: $owner, name: $name) {
    issues(first: 100, after: $endCursor, states: [OPEN]) {
      nodes { body url state }
      pageInfo { hasNextPage endCursor }
    }
  }
}
"""


@dataclass(frozen=True)
class Note:
    """One item of a notes file: its text (stripped), key and first line (1-based)."""

    text: str
    key: str
    line: int


@dataclass
class _Part:
    """A run of a file's lines: an item or a kept head, and the separator line after it
    (``None`` for the last part)."""

    lines: list[str]
    start: int
    after: str | None = None
    head: bool = False
    text: str = field(init=False, default="")

    def __post_init__(self) -> None:
        joined = "\n".join(x.rstrip("\r") for x in self.lines)
        self.text = joined.strip().strip(_INVISIBLE).strip()


def capture_key(text: str) -> str:
    """Sixteen hex characters naming a capture's words: whitespace runs count as one
    space, so re-wrapping a note does not make it new.

    >>> capture_key("a  b\\n c") == capture_key("a b c")
    True
    """
    words = " ".join(text.replace("﻿", "").split())
    return hashlib.sha256(words.encode("utf-8")).hexdigest()[:16]


def _parts(text: str, separator: re.Pattern, *, keep_head: bool) -> list[_Part]:
    """The file as parts, split on ``\\n`` alone (each line keeps any ``\\r``), so that
    joining every part's lines and separator lines with ``\\n`` gives the file back."""
    parts: list[_Part] = []
    front = _FRONT_MATTER.match(text)
    first_line = 1
    if front:
        parts.append(_Part(front.group(0).split("\n"), 1, head=True))
        first_line = front.group(0).count("\n") + 2
        text = text[front.end() + 1 :] if front.end() < len(text) else None
    if text is not None:
        current, start = [], first_line
        for number, line in enumerate(text.split("\n"), first_line):
            if separator.match(line):
                parts.append(_Part(current, start, after=line))
                current, start = [], number + 1
            else:
                current.append(line)
        parts.append(_Part(current, start))
    if keep_head:
        first = next((p for p in parts if not p.head), None)
        if first is not None and first.after is not None:
            first.head = True
    return parts


def split_notes(
    text: str, *, separator: re.Pattern = SEPARATOR, keep_head: bool = False
) -> list[Note]:
    """The non-empty items of a notes file, in order (front matter and, with
    *keep_head*, the text above the first separator are not items)."""
    notes = []
    blank = _INVISIBLE + " \t\r "
    for part in _parts(text, separator, keep_head=keep_head):
        if part.text and not part.head:
            lead = next(i for i, x in enumerate(part.lines) if x.strip(blank))
            notes.append(Note(part.text, capture_key(part.text), part.start + lead))
    return notes


def capture_marker(key: str, *, source: str, event: str | None = None) -> str:
    """The hidden last line of a capture's pile body. *event* names the board event that
    filed it (a phone-board capture), so a run that lost its receipt finds its own item.
    """
    if source not in SOURCES:
        raise ValueError(f"source {source!r}: one of {', '.join(SOURCES)}")
    if not _KEY.match(key):
        raise ValueError(f"key {key!r}: sixteen hex characters")
    if event is not None and not EVENT_ID.match(event):
        raise ValueError(f"event {event!r}: not an event id")
    record = {"v": MARKER_VERSION, "key": key, "source": source}
    if event:
        record["event"] = event
    return f"<!-- {MARKER} {json.dumps(record)} -->"


def parse_capture_marker(line: str) -> dict[str, str] | None:
    """``{key, source}`` from a marker line, or ``None`` for anything else."""
    found = _MARK.match(line or "")
    if not found:
        return None
    try:
        record = json.loads(found.group(1))
    except ValueError:
        return None
    if (
        not isinstance(record, dict)
        or record.get("v") != MARKER_VERSION
        or not _KEY.match(str(record.get("key", "")))
        or record.get("source") not in SOURCES
    ):
        return None
    found = {"key": record["key"], "source": record["source"]}
    if isinstance(record.get("event"), str) and EVENT_ID.match(record["event"]):
        found["event"] = record["event"]
    return found


def strip_markers(body: str) -> str:
    """*body* without its capture marker lines (what a person reads)."""
    kept = [x for x in body.splitlines() if not parse_capture_marker(x)]
    return "\n".join(kept).rstrip()


def keys_in(issues: Iterable[tuple[str, str, str]]) -> dict[str, str]:
    """``{key: url}`` from ``(body, url, state)`` of pile issues: each body's last valid
    marker line counts, wherever it is (a signature or an edit after it does not hide
    it)."""
    return {key: mark["url"] for key, mark in marks_in(issues).items()}


def marks_in(issues: Iterable[tuple[str, str, str]]) -> dict[str, dict[str, str]]:
    """``{key: {url, source, event?}}``: :func:`keys_in` with each marker's record."""
    found: dict[str, dict[str, str]] = {}
    for body, url, _state in issues:
        marks = [m for m in map(parse_capture_marker, (body or "").splitlines()) if m]
        if marks:
            found.setdefault(marks[-1]["key"], {**marks[-1], "url": url})
    return found


def events_in(issues: Iterable[tuple[str, str, str]]) -> dict[str, dict[str, str]]:
    """``{event: {url, state}}``: every capture marker of every issue that names a board
    event, so another item with the same words never hides the one an event filed (#321).
    """
    found: dict[str, dict[str, str]] = {}
    for body, url, state in issues:
        for mark in filter(None, map(parse_capture_marker, (body or "").splitlines())):
            event, here = mark.get("event"), {"url": url, "state": str(state or "")}
            # an open item wins over a closed duplicate (#307's double filings)
            if event and (event not in found or here["state"] == "OPEN"):
                if found.get(event, {}).get("state") != "OPEN":
                    found[event] = here
    return found


def open_issues(
    *, repo: str | None = None, run_gh: Callable[..., str] | None = None
) -> list[tuple[str, str, str]]:
    """``(body, url, state)`` of the pile's open issues (read once, for
    :func:`marks_in` and :func:`events_in`). Raises on any read failure."""
    return _issues(_OPEN_QUERY, repo=repo, run_gh=run_gh)


#: Issues open or closed and updated since a time: where a capture an event filed is,
#: whatever happened to it since (#321).
_SINCE_QUERY = """
query($owner: String!, $name: String!, $since: DateTime!, $endCursor: String) {
  repository(owner: $owner, name: $name) {
    issues(first: 100, after: $endCursor, states: [OPEN, CLOSED],
           filterBy: {since: $since}) {
      nodes { body url state }
      pageInfo { hasNextPage endCursor }
    }
  }
}
"""


def capture_events(
    *, repo: str | None = None, run_gh: Callable[..., str] | None = None, since: str
) -> dict[str, dict[str, str]]:
    """``{event: {url, state}}`` over the pile's issues, open or closed, updated since
    *since* (an event's ``createdAt``: what it filed was updated after it). Raises on any
    read failure."""
    return events_in(_issues(_SINCE_QUERY, repo=repo, run_gh=run_gh, since=since))


def capture_title(text: str) -> str:
    """The issue title made from a capture: its first line, cut at :data:`MAX_TITLE`."""
    first = text.strip().splitlines()[0].strip() if text.strip() else ""
    if len(first) <= MAX_TITLE:
        return first
    return first[: MAX_TITLE - 1].rstrip() + "…"


def capture_step(
    text: str,
    *,
    repo: str,
    source: str,
    key: str | None = None,
    event: str | None = None,
) -> dict[str, Any]:
    """The step that puts *text* on the pile *repo* as one issue labelled ``pile``.
    Changes nothing: the caller runs it as the skill's ``create_issue`` op, with the label."""
    text = text.strip()
    if not text:
        raise ValueError("a capture needs words")
    key = key or capture_key(text)
    body = f"{text}\n\n{capture_marker(key, source=source, event=event)}\n"
    return {
        "op": "create_issue",
        "repo": repo,
        "title": capture_title(text),
        "body": body,
        "labels": [_PILE_LABEL],
        "key": key,
    }


def _credentials(text: str) -> list[str]:
    from openloops.egress import find_credentials

    return sorted({name for name, _ in find_credentials(text)})


def import_plan(
    notes: Sequence[Note],
    *,
    captured: Mapping[str, str],
    repo: str,
    source: str = "notes",
) -> dict[str, Any]:
    """``{steps, captured, held}``: a step for each note whose key no open pile issue
    holds (once per key), the notes an open issue already holds (``captured``: ``{key,
    url, line}``), and the notes never planned because they look like they hold a
    credential (``held``: line and pattern names, never the text)."""
    steps, on_pile, held, seen = [], [], [], set()
    for note in notes:
        if note.key in captured:
            on_pile.append(
                {"key": note.key, "url": captured[note.key], "line": note.line}
            )
        elif note.key in seen:
            pass
        elif found := _credentials(note.text):
            held.append({"line": note.line, "looks_like": found})
        else:
            steps.append(
                capture_step(note.text, repo=repo, source=source, key=note.key)
            )
        seen.add(note.key)
    return {"steps": steps, "captured": on_pile, "held": held}


def without(
    text: str,
    keys: Iterable[str],
    *,
    separator: re.Pattern = SEPARATOR,
    keep_head: bool = False,
) -> tuple[str, int]:
    """*text* without the items whose key is in *keys*, and how many went. Everything
    else (kept items, separator lines, line endings, front matter) is left as it was;
    each removed item takes its own separator line with it (the last one, the line
    before it)."""
    keys = set(keys)
    parts = _parts(text, separator, keep_head=keep_head)
    out: list[tuple[str, str]] = []  # (kind, text): kind "part" or "sep"
    removed = 0
    for part in parts:
        if not part.head and part.text and capture_key(part.text) in keys:
            removed += 1
            if part.after is None and out and out[-1][0] == "sep":
                out.pop()
            continue
        out.append(("part", "\n".join(part.lines)))
        if part.after is not None:
            out.append(("sep", part.after))
    kept = "\n".join(x for _, x in out)
    if kept and not kept.endswith("\n"):  # the last item went with the file's end
        kept += "\r\n" if text.endswith("\r\n") else "\n" if text.endswith("\n") else ""
    return kept, removed


# ------------------------------------------------------------------------ I/O


class NotesSource(Protocol):
    """Where notes come from: read its text, and replace it only if it still holds what
    was read (the seam an Apple Notes source fills in)."""

    name: str

    def read(self) -> str: ...

    def replace(self, expected: str, text: str) -> bool: ...


class FileNotes:
    """A local notes file. ``replace`` keeps the old text (0600) in *backups_dir*, writes
    a fresh temp file beside it with the file's own mode, and swaps it in only if the
    file still holds *expected*. A link is refused."""

    def __init__(self, path: Path | str, *, backups_dir: Path | str | None = None):
        self.path = Path(path).expanduser()
        self.name = self.path.name
        self.backups_dir = Path(backups_dir or DFLT_BACKUPS_DIR).expanduser()

    def read(self) -> str:
        if self.path.is_symlink():
            raise ValueError(f"{self.name} is a link: give the file itself")
        with open(self.path, encoding="utf-8", newline="") as f:
            return f.read()

    def replace(self, expected: str, text: str) -> bool:
        from openloops.plan_page import write_private

        if self.read() != expected:
            return False
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        write_private(
            self.backups_dir,
            f"{self.path.stem}-{stamp}{self.path.suffix}",
            expected,
            newline="",  # the old text byte for byte, CRLF included
        )
        mode = self.path.stat().st_mode & 0o777
        fd, temp = tempfile.mkstemp(
            dir=self.path.parent, prefix=f".{self.name}.", suffix=".openloops-tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as out:
                out.write(text)
            os.chmod(temp, mode)
            if self.read() != expected:  # typed into meanwhile: keep his text
                return False
            os.replace(temp, self.path)
            return True
        finally:
            if os.path.exists(temp):
                os.unlink(temp)


def captured_keys(
    *, repo: str | None = None, run_gh: Callable[..., str] | None = None
) -> dict[str, str]:
    """``{key: url}`` of every capture on an open pile issue. Raises on any read failure
    (an empty answer is never assumed)."""
    return {
        key: mark["url"] for key, mark in captured(repo=repo, run_gh=run_gh).items()
    }


def captured(
    *, repo: str | None = None, run_gh: Callable[..., str] | None = None
) -> dict[str, dict[str, str]]:
    """``{key: {url, source, event?}}`` of every capture on an open pile issue (see
    :func:`marks_in`). Raises on any read failure."""
    return marks_in(_issues(_OPEN_QUERY, repo=repo, run_gh=run_gh))


def _issues(
    query: str, *, repo: str | None, run_gh: Callable[..., str] | None, **variables: str
) -> list[tuple[str, str, str]]:
    """``(body, url, state)`` of the pile's issues one GraphQL *query* lists."""
    from openloops.pile import _run, pile_repo

    repo = pile_repo(repo, run_gh=run_gh)
    owner, name = repo.split("/", 1)
    extra = [x for k, v in variables.items() for x in ("-F", f"{k}={v}")]
    out = _run(
        run_gh,
        ["api", "graphql", "--paginate", "-f", f"query={query}",
         "-F", f"owner={owner}", "-F", f"name={name}", *extra],
    )  # fmt: skip
    issues = []
    for page in _pages(out):
        nodes = page["data"]["repository"]["issues"]["nodes"]
        issues += [
            (n.get("body") or "", n.get("url") or "", n.get("state")) for n in nodes
        ]
    return issues


def _pages(out: str) -> list[dict[str, Any]]:
    """``gh api --paginate`` prints one JSON document per page, back to back."""
    decoder, pages, at = json.JSONDecoder(), [], 0
    out = out.strip()
    while at < len(out):
        page, end = decoder.raw_decode(out, at)
        pages.append(page)
        at = end
        while at < len(out) and out[at].isspace():
            at += 1
    return pages


def import_notes(
    path: Path | str | None = None,
    *,
    source: NotesSource | None = None,
    repo: str | None = None,
    run_gh: Callable[..., str] | None = None,
    remove_captured: bool = False,
    keep_head: bool = False,
    backups_dir: Path | str | None = None,
    separator: re.Pattern = SEPARATOR,
) -> dict[str, Any]:
    """Plan the capture of a notes source's items into the pile; with *remove_captured*,
    remove from it the items read back from an open pile issue. See the module docstring.

    *source* defaults to ``FileNotes(path)``. Returns ``{file, repo, steps, captured,
    held, removed, reason}`` (``file`` is the name alone)."""
    from openloops.pile import _private_pile, pile_repo

    if source is None:
        if path is None:
            raise ValueError("give a notes file path or a source")
        source = FileNotes(path, backups_dir=backups_dir)
    text = source.read()
    repo = pile_repo(repo, run_gh=run_gh)
    _private_pile(repo, run_gh=run_gh)
    captured = captured_keys(repo=repo, run_gh=run_gh)
    notes = split_notes(text, separator=separator, keep_head=keep_head)
    plan = import_plan(notes, captured=captured, repo=repo)
    row = {"file": source.name, "repo": repo, **plan, "removed": 0, "reason": ""}
    if not remove_captured:
        row["reason"] = "nothing changed (remove_captured not set)"
        return row
    keys = {c["key"] for c in plan["captured"]}
    kept, removed = without(text, keys, separator=separator, keep_head=keep_head)
    if not removed:
        row["reason"] = "no item of the file is on the pile yet"
        return row
    if not source.replace(text, kept):
        row["reason"] = (
            f"{source.name} changed since it was read: nothing removed, run again"
        )
        return row
    row.update(removed=removed, reason=f"removed {removed} item(s) stored on the pile")
    return row


def dispatch_text(item: Any, *, repo: str) -> str:
    """One capture as text to paste into a session: its words, then the pile item to
    report back on. *item* is a :class:`openloops.pile.PileItem` or its ``as_dict()``."""
    get = item.get if isinstance(item, Mapping) else lambda k: getattr(item, k, None)
    words = strip_markers(get("said") or get("title") or "")
    return (
        f"{words}\n\n"
        f"(From my capture pile: {repo}#{get('number')}, a private repository: never cite "
        "it, its link or these words in a public one. When it is handled, comment there "
        "saying where it went: `ol pile-sign --text-file NOTE.md` prints the signed "
        "text.)\n"
    )
