"""The icebox (ADR-027): an issue put off on purpose, kept open, out of every list until
its revisit date.

An iceboxed issue is neither closed (nothing of it is lost: its body, comments and links
stay) nor an open loop: ``ol owed``, the board and Needs me leave it out (``ol blocked``
still shows it, and the sweep does not close it). Pull requests are not iceboxed. Two
facts make it, both on GitHub, so every reader of labels can honour it without openloops:

- the ``icebox`` label, the filter (``-label:icebox`` in any search);
- the revisit date, in a hidden marker on the last line of the person's own comment
  (``<!-- openloops-icebox {"v": 1, "until": "2027-03-01", "at": ...} -->``), the newest
  one winning. A thaw posts a marker with ``"thawed": true`` and removes the label.

The weekly review lists the iceboxed issues whose date has come (:func:`iceboxed` with
``due_only``): each is thawed (back in the lists) or closed. The writer is
:func:`openloops.closer.icebox_issue`; this module only reads and formats. Pure apart
from :func:`read_marks` and :func:`iceboxed`, which reach ``gh`` through a ``gh=`` seam.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date, datetime, timedelta, timezone  # noqa: F401 (doctests)
from typing import Any

from openloops.base import record_lines

__all__ = [
    "ICEBOX_LABEL",
    "MARKER",
    "DFLT_FOR",
    "is_iceboxed",
    "parse_until",
    "marker",
    "parse_marker",
    "newest",
    "read_marks",
    "iceboxed",
    "local_today",
]

#: The label that keeps an open issue out of every list.
ICEBOX_LABEL = "icebox"
#: Its colour and description when a repository does not have it yet.
LABEL_COLOR = "c5def5"
LABEL_DESCRIPTION = (
    "Put off on purpose: kept open, out of the lists until its revisit date"
)
MARKER = "openloops-icebox"
MARKER_VERSION = 1
#: How long an issue stays iceboxed when no date is given.
DFLT_FOR = timedelta(days=90)
#: The most iceboxed issues read per owner in one search.
DFLT_LIMIT = 300
_MARK = re.compile(r"^\s*<!--\s*" + MARKER + r"\s+(\{[^{}]*\})\s*-->\s*$")
_SPAN = re.compile(r"^(\d{1,3})\s*([dwmy])$")
_LOGIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*(\[bot\])?$")

Gh = Callable[[Sequence[str]], tuple[int, str]]


def is_iceboxed(labels: Iterable[Any]) -> bool:
    """Whether a label list (names, or ``{name: ...}`` as ``gh`` returns them) has ``icebox``.

    >>> is_iceboxed([{'name': 'Icebox'}]), is_iceboxed(['manual-task'])
    (True, False)
    """
    for lab in labels or ():
        name = lab.get("name") if isinstance(lab, Mapping) else lab
        if str(name or "").strip().lower() == ICEBOX_LABEL:
            return True
    return False


def parse_until(text: str | date | None, *, today: date) -> date:
    """A revisit date from ``2027-03-01``, ``90d``, ``6w``, ``3m`` or ``1y`` (none: in 90
    days). It must be after ``today``.

    >>> t = date(2026, 12, 16)
    >>> parse_until('2027-03-01', today=t), parse_until('3m', today=t), parse_until(None, today=t)
    (datetime.date(2027, 3, 1), datetime.date(2027, 3, 16), datetime.date(2027, 3, 16))
    >>> parse_until('2026-12-01', today=t)
    Traceback (most recent call last):
      ...
    ValueError: a revisit date must be after today (2026-12-16), not 2026-12-01
    """
    if isinstance(text, date):
        until = text
    elif not text or not str(text).strip():
        until = today + DFLT_FOR
    else:
        raw = str(text).strip().lower()
        if m := _SPAN.match(raw):
            n, unit = int(m.group(1)), m.group(2)
            if unit == "m":
                month = today.month - 1 + n
                until = _same_day(today.year + month // 12, month % 12 + 1, today.day)
            else:
                until = today + timedelta(days=n * {"d": 1, "w": 7, "y": 365}[unit])
        else:
            try:
                until = date.fromisoformat(raw)
            except ValueError:
                raise ValueError(
                    f"a revisit date is YYYY-MM-DD or a span like 90d, 6w, 3m, 1y; not {text!r}"
                ) from None
    if until <= today:
        raise ValueError(f"a revisit date must be after today ({today}), not {until}")
    return until


def _same_day(year: int, month: int, day: int) -> date:
    """``day`` of that month, or its last day when the month is shorter."""
    while True:
        try:
            return date(year, month, day)
        except ValueError:
            day -= 1


def marker(*, until: date | None, at: datetime, thawed: bool = False) -> str:
    """The hidden last line of an icebox (or thaw) comment.

    >>> marker(until=date(2027, 3, 1), at=datetime(2026, 12, 16, tzinfo=timezone.utc))
    '<!-- openloops-icebox {"v": 1, "until": "2027-03-01", "at": "2026-12-16T00:00:00+00:00", "thawed": false} -->'
    """
    record = {
        "v": MARKER_VERSION,
        "until": until.isoformat() if until else None,
        "at": at.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "thawed": bool(thawed),
    }
    return f"<!-- {MARKER} {json.dumps(record)} -->"


def parse_marker(line: str) -> dict[str, Any] | None:
    """``{until, at, thawed}`` from a marker line, or ``None`` for anything else.

    >>> parse_marker(marker(until=date(2027, 3, 1), at=datetime(2026, 12, 16, tzinfo=timezone.utc)))['until']
    datetime.date(2027, 3, 1)
    >>> parse_marker('<!-- openloops-icebox {"v": 2} -->') is None
    True
    """
    match = _MARK.match(line or "")
    if not match:
        return None
    try:
        record = json.loads(match.group(1))
        at = datetime.fromisoformat(str(record["at"]))
        until = date.fromisoformat(record["until"]) if record.get("until") else None
    except (ValueError, KeyError, TypeError):
        return None
    if record.get("v") != MARKER_VERSION or at.tzinfo is None:
        return None
    return {
        "until": until,
        "at": at.astimezone(timezone.utc),
        "thawed": bool(record.get("thawed")),
    }


def newest(marks: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """The newest of ``marks``: the last in GitHub's comment order (as :func:`read_marks`
    returns them), never by the time a marker claims, which another machine's clock wrote."""
    return marks[-1] if marks else None


def local_today() -> date:
    """Today on this machine's clock: the day a person means by "today"."""
    return datetime.now().astimezone().date()


def _marks_in(
    comments: Iterable[Mapping[str, Any]], login: str
) -> list[dict[str, Any]]:
    """The markers in ``login``'s own comments (``{login, body}``): anyone else's are ignored."""
    found = []
    for comment in comments:
        if comment.get("login") != login:
            continue
        lines = (
            str(comment.get("body") or "")
            .replace("\r\n", "\n")
            .rstrip("\n")
            .split("\n")
        )
        if lines and (mark := parse_marker(lines[-1])):
            found.append(mark)
    return found


def _gh_read(args: Sequence[str]) -> tuple[int, str]:
    from openloops.obligations import GhUnavailable, _gh

    try:
        return 0, _gh(args, timeout=60.0)
    except GhUnavailable as error:
        return 1, str(error)


def read_marks(ref: str, *, login: str, gh: Gh | None = None) -> list[dict[str, Any]]:
    """The icebox markers in ``login``'s own comments on ``ref``, in comment order.

    Raises ``LookupError`` without a login (anyone can post a marker) or when ``gh``
    cannot read the comments."""
    from openloops.runbook import parse_ref

    if not login or not _LOGIN.match(login):
        raise LookupError(
            f"no GitHub login ({login!r}): markers are read only from your own comments"
        )
    owner, repo, number = parse_ref(ref)
    status, out = (gh or _gh_read)(
        ["api", f"repos/{owner}/{repo}/issues/{number}/comments", "--paginate",
         "--jq", ".[] | {login: .user.login, body}"]
    )  # fmt: skip
    if status != 0:
        raise LookupError(f"{ref}: could not read its comments ({out.strip()[:120]})")
    comments = []
    for line in record_lines(out):
        try:
            comments.append(json.loads(line))
        except ValueError:
            continue
    return _marks_in(comments, login)


def iceboxed(
    owners: Iterable[str],
    *,
    login: str,
    gh: Gh | None = None,
    today: date | None = None,
    due_only: bool = False,
    exclude_repos: Sequence[str] = (),
    limit: int = DFLT_LIMIT,
) -> dict[str, Any]:
    """The open issues with the ``icebox`` label across ``owners``, each with its revisit
    date and whether it is due (``until`` reached, or no dated marker of the person's
    own), soonest first. ``exclude_repos``: owner/name globs left out, as the board
    leaves them out. An owner with ``limit`` or more is reported in ``errors``: the list
    is then partial, never shown as whole.

    Returns ``{rows, errors}``; a row is ``{ref, url, title, until, due, marked}``
    (``marked``: a dated comment of the person's own exists; without one, someone may
    have put the label on by hand)."""
    import fnmatch

    today = today or local_today()
    run = gh or _gh_read
    globs = tuple(g.lower() for g in exclude_repos)
    rows, errors = [], []
    for owner in dict.fromkeys(owners):
        status, out = run(
            ["search", "issues", "--owner", owner, "--label", ICEBOX_LABEL, "--state", "open",
             "--archived=false", "--limit", str(limit), "--json", "number,title,url,repository"]
        )  # fmt: skip
        if status != 0:
            errors.append(f"{owner}: {out.strip()[:120]}")
            continue
        try:
            found = json.loads(out or "[]")
        except ValueError:
            errors.append(f"{owner}: no usable JSON")
            continue
        if len(found) >= limit:
            errors.append(
                f"{owner}: {limit} or more iceboxed issues, the list is cut short"
            )
        for issue in found:
            repo = (issue.get("repository") or {}).get("nameWithOwner") or ""
            if any(fnmatch.fnmatchcase(repo.lower(), g) for g in globs):
                continue
            ref = f"{repo}#{issue.get('number')}"
            try:
                mark = newest(read_marks(ref, login=login, gh=gh))
            except LookupError as exc:
                errors.append(str(exc))
                mark = None
            until = mark["until"] if mark and not mark["thawed"] else None
            due = until is None or until <= today
            if due_only and not due:
                continue
            rows.append({"ref": ref, "url": issue.get("url"), "title": issue.get("title") or "",
                         "until": until.isoformat() if until else None, "due": due,
                         "marked": bool(mark)})  # fmt: skip
    rows.sort(key=lambda r: (r["until"] or "0000", r["ref"]))
    return {"rows": rows, "errors": errors}
