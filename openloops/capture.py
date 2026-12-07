"""Captures into the pile: from typed text, a session turn, voice, or a notes file (#268).

The pile (:mod:`openloops.pile`, GitHub issues in a private repo) is the capture inbox:
one place, the single source of truth once a capture is in it. This module adds the
ways in and the way out to a session, and nothing else writes:

- :func:`capture_step`: the ``create_issue`` step that puts one capture on the pile, its
  body ending in a hidden marker with the capture's :func:`capture_key` (its normalised
  text) and its source. The caller runs the step (ADR-014: openloops plans, the caller
  writes).
- :func:`split_notes` / :func:`import_plan` / :func:`without`: a notes file's items, split
  on lines holding only dashes (``—``, ``–``) and whitespace; the steps for the items the
  pile does not have yet; the file without the items it does have.
- :func:`import_notes`: the one I/O path for a notes file. By default it changes nothing
  and returns the plan. With ``remove_captured=True`` it removes from the file only the
  items whose key it **read back from the pile** (open or closed), never what a plan just
  sent, and only if the file is unchanged since it was read; the old file is kept, 0600,
  under ``~/.local/share/openloops/notes-backups/``. Run it, run the steps, run it again
  with ``remove_captured``: an item leaves its source only once it is stored.
- :func:`dispatch_text`: a capture as paste-ready text for a session (its words and the
  pile item to sign back on).

>>> [n.text for n in split_notes("a\\n—\\nb\\n  ——  \\nc")]
['a', 'b', 'c']
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

__all__ = [
    "SOURCES",
    "SEPARATOR",
    "MARKER",
    "MAX_TITLE",
    "DFLT_BACKUPS_DIR",
    "Note",
    "capture_key",
    "split_notes",
    "capture_marker",
    "parse_capture_marker",
    "strip_markers",
    "keys_in",
    "capture_step",
    "import_plan",
    "without",
    "captured_keys",
    "import_notes",
    "dispatch_text",
]

#: Where a capture came from (the marker's ``source``).
SOURCES = ("typed", "turn", "voice", "notes")
#: A line holding only em or en dashes and whitespace separates two items. Hyphens do
#: not: ``---`` is a Markdown rule or front matter, ``-`` a list item.
SEPARATOR = re.compile(r"^[ \t]*[—–]+[ \t]*$")
MARKER = "openloops-capture"
MARKER_VERSION = 1
#: Longest issue title made from a capture's first line.
MAX_TITLE = 80
DFLT_BACKUPS_DIR = Path("~/.local/share/openloops/notes-backups")
_KEY = re.compile(r"^[0-9a-f]{16}$")
_MARK = re.compile(r"^\s*<!--\s*" + MARKER + r"\s+(\{[^{}]*\})\s*-->\s*$")
_PILE_LABEL = "pile"

#: Every issue of the pile, any state: the repository's own connection (no search-index
#: lag, so an item filed seconds ago is read back at once).
_ALL_QUERY = """
query($owner: String!, $name: String!, $endCursor: String) {
  repository(owner: $owner, name: $name) {
    issues(first: 100, after: $endCursor, states: [OPEN, CLOSED]) {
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


def capture_key(text: str) -> str:
    """Sixteen hex characters naming a capture's words: whitespace runs count as one
    space, so re-wrapping a note does not make it new.

    >>> capture_key("a  b\\n c") == capture_key("a b c")
    True
    """
    words = " ".join(text.split())
    return hashlib.sha256(words.encode("utf-8")).hexdigest()[:16]


def _segments(text: str, separator: re.Pattern) -> list[tuple[int, list[str]]]:
    """The file as items: (first line, lines), separator lines dropped."""
    found: list[tuple[int, list[str]]] = []
    current: list[str] = []
    start = 1
    for number, line in enumerate(text.splitlines(), 1):
        if separator.match(line):
            found.append((start, current))
            current, start = [], number + 1
        else:
            current.append(line)
    found.append((start, current))
    return found


def split_notes(text: str, *, separator: re.Pattern = SEPARATOR) -> list[Note]:
    """The non-empty items of a notes file, in order."""
    notes = []
    for start, lines in _segments(text, separator):
        body = "\n".join(lines).strip()
        if body:
            lead = next(i for i, x in enumerate(lines) if x.strip())
            notes.append(Note(body, capture_key(body), start + lead))
    return notes


def capture_marker(key: str, *, source: str) -> str:
    """The hidden last line of a capture's pile body."""
    if source not in SOURCES:
        raise ValueError(f"source {source!r}: one of {', '.join(SOURCES)}")
    if not _KEY.match(key):
        raise ValueError(f"key {key!r}: sixteen hex characters")
    record = {"v": MARKER_VERSION, "key": key, "source": source}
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
    return {"key": record["key"], "source": record["source"]}


def strip_markers(body: str) -> str:
    """*body* without its capture marker lines (what a person reads)."""
    kept = [x for x in body.splitlines() if not parse_capture_marker(x)]
    return "\n".join(kept).rstrip()


def keys_in(issues: Iterable[tuple[str, str, str]]) -> dict[str, str]:
    """``{key: url}`` from ``(body, url, state)`` of pile issues: the marker on a body's
    last line counts, nowhere else (a capture quoting another one is not that one)."""
    found: dict[str, str] = {}
    for body, url, _state in issues:
        lines = (body or "").rstrip("\n").splitlines()
        marked = parse_capture_marker(lines[-1]) if lines else None
        if marked:
            found.setdefault(marked["key"], url)
    return found


def _title(text: str) -> str:
    first = text.strip().splitlines()[0].strip() if text.strip() else ""
    if len(first) <= MAX_TITLE:
        return first
    return first[: MAX_TITLE - 1].rstrip() + "…"


def capture_step(
    text: str, *, repo: str, source: str, key: str | None = None
) -> dict[str, Any]:
    """The step that puts *text* on the pile *repo* as one issue labelled ``pile``.
    Changes nothing: the caller runs it as the skill's ``create_issue`` op, with the label."""
    text = text.strip()
    if not text:
        raise ValueError("a capture needs words")
    key = key or capture_key(text)
    body = f"{text}\n\n{capture_marker(key, source=source)}\n"
    return {
        "op": "create_issue",
        "repo": repo,
        "title": _title(text),
        "body": body,
        "labels": [_PILE_LABEL],
        "key": key,
    }


def import_plan(
    notes: Sequence[Note],
    *,
    captured: Mapping[str, str],
    repo: str,
    source: str = "notes",
) -> dict[str, Any]:
    """``{capture: [steps], captured: [{key, url, line}]}``: a step for each note whose
    key the pile lacks (once per key), and the notes the pile already holds."""
    steps, held, seen = [], [], set()
    for note in notes:
        if note.key in captured:
            held.append({"key": note.key, "url": captured[note.key], "line": note.line})
        elif note.key not in seen:
            steps.append(
                capture_step(note.text, repo=repo, source=source, key=note.key)
            )
        seen.add(note.key)
    return {"capture": steps, "captured": held}


def without(
    text: str, keys: Iterable[str], *, separator: re.Pattern = SEPARATOR
) -> tuple[str, int]:
    """*text* without the items whose key is in *keys*, and how many went. The other
    items keep their exact lines; one ``—`` line separates what is left."""
    keys = set(keys)
    kept, removed = [], 0
    for _start, lines in _segments(text, separator):
        body = "\n".join(lines).strip()
        if body and capture_key(body) in keys:
            removed += 1
        elif body:
            kept.append("\n".join(lines).strip("\n"))
    return ("\n\n—\n\n".join(kept) + "\n" if kept else ""), removed


# ------------------------------------------------------------------------ I/O


def captured_keys(
    *, repo: str | None = None, run_gh: Callable[..., str] | None = None
) -> dict[str, str]:
    """``{key: url}`` of every capture on the pile, open or closed. Raises on any read
    failure (an empty answer is never assumed)."""
    from openloops.pile import _run, pile_repo

    repo = pile_repo(repo, run_gh=run_gh)
    owner, name = repo.split("/", 1)
    out = _run(
        run_gh,
        ["api", "graphql", "--paginate", "-f", f"query={_ALL_QUERY}",
         "-F", f"owner={owner}", "-F", f"name={name}"],
    )  # fmt: skip
    issues = []
    for page in _pages(out):
        nodes = page["data"]["repository"]["issues"]["nodes"]
        issues += [
            (n.get("body") or "", n.get("url") or "", n.get("state")) for n in nodes
        ]
    return keys_in(issues)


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


def _read(path: Path) -> str:
    if path.is_symlink():
        raise ValueError(f"{path.name} is a link: give the file itself")
    return path.read_text(encoding="utf-8")


def _replace(path: Path, text: str, *, expected: str, backups_dir: Path) -> bool:
    """Write *text* to *path* only if it still holds *expected*, keeping the old text in
    *backups_dir* (0600) first. Returns False, writing nothing, if it changed."""
    from openloops.plan_page import write_private

    if _read(path) != expected:
        return False
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    write_private(backups_dir, f"{path.stem}-{stamp}{path.suffix}", expected)
    temp = path.with_name(f".{path.name}.openloops-tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    mode = path.stat().st_mode & 0o777
    fd = os.open(temp, flags, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write(text)
    if _read(path) != expected:  # typed into between our two reads: keep his text
        os.unlink(temp)
        return False
    os.replace(temp, path)
    return True


def import_notes(
    path: Path | str,
    *,
    repo: str | None = None,
    run_gh: Callable[..., str] | None = None,
    remove_captured: bool = False,
    backups_dir: Path | str | None = None,
    separator: re.Pattern = SEPARATOR,
) -> dict[str, Any]:
    """Plan the capture of a notes file's items into the pile; with *remove_captured*,
    remove from the file the items read back from the pile. See the module docstring.

    Returns ``{file, repo, capture, captured, removed, reason}`` (``file`` is the name
    alone; ``capture`` the steps to run; ``captured`` the items already on the pile)."""
    from openloops.pile import _private_pile, pile_repo

    path = Path(path).expanduser()
    text = _read(path)
    repo = pile_repo(repo, run_gh=run_gh)
    _private_pile(repo, run_gh=run_gh)
    captured = captured_keys(repo=repo, run_gh=run_gh)
    plan = import_plan(
        split_notes(text, separator=separator), captured=captured, repo=repo
    )
    row = {"file": path.name, "repo": repo, **plan, "removed": 0, "reason": ""}
    if not remove_captured:
        row["reason"] = "nothing changed (remove_captured not set)"
        return row
    keys = {c["key"] for c in plan["captured"]}
    kept, removed = without(text, keys, separator=separator)
    if not removed:
        row["reason"] = "no item of the file is on the pile yet"
        return row
    folder = Path(backups_dir or DFLT_BACKUPS_DIR).expanduser()
    if not _replace(path, kept, expected=text, backups_dir=folder):
        row["reason"] = (
            f"{path.name} changed since it was read: nothing removed, run again"
        )
        return row
    row.update(removed=removed, reason=f"removed {removed} item(s) stored on the pile")
    return row


def dispatch_text(item: Any, *, repo: str) -> str:
    """One capture as text to paste into a session: its words, then the pile item to
    report back on. *item* is a :class:`openloops.pile.PileItem`."""
    words = strip_markers(item.said or item.title)
    return (
        f"{words}\n\n"
        f"(From my capture pile: {repo}#{item.number}. When it is handled, comment there "
        f'saying where it went: `ol pile-sign "..."` prints the signed text.)\n'
    )
