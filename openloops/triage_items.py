"""The items a triage judges, with their whole text (:mod:`openloops.triage`, ADR-033).

:func:`collect` takes the rows of Needs me source by source, **before** they are merged: a
session's ask about an issue and that issue are two things to judge, and judging one must
never settle the other. An issue's text comes from GitHub as it stands now
(:func:`openloops.issue_now.read_nodes`); a reminder, a capture and an ask bring theirs from
the records on this machine, whole, so that a change in any of it shows.

Left out on purpose: drafts, replies, and what other people owe. They hold other people's
words, and a triage hands its items to readers.

Reads only. What could not be read is in ``problems``, never taken for unchanged.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from openloops.triage import is_issue, item_id

__all__ = ["SOURCES", "collect", "from_github"]

#: The sources of Needs me that a triage covers.
SOURCES = ("loops", "tasks", "pile", "asks")
#: GitHub calls made at the same time: few, as it limits bursts.
AT_ONCE = 4
#: The comments one call gives of an issue; one with more is read again, whole.
COMMENTS = 100
_FIELDS = (
    "title body url state lastEditedAt "
    "timelineItems(last: 1, itemTypes: [RENAMED_TITLE_EVENT]) "
    "{ nodes { ... on RenamedTitleEvent { createdAt } } } "
    f"comments(last: {COMMENTS}) "
    "{ totalCount nodes { author { login } body createdAt lastEditedAt } }"
)
#: What a reminder says: not how often it pushed or when it comes back, which change alone.
_LOOP_SAYS = ("list", "due", "waiting", "done_when", "available_when", "project", "area",
              "proposed_by", "links")  # fmt: skip

Gh = Callable[..., tuple[int, str]]


# -- issues and pull requests -------------------------------------------------------------


def _all_comments(ref: str, gh: Gh) -> list[dict[str, Any]] | None:
    """Every comment of *ref*, oldest first; ``None`` when they cannot be read."""
    repo, _, number = ref.partition("#")
    status, out = gh(
        ["api", f"repos/{repo}/issues/{number}/comments?per_page=100", "--paginate",
         "--jq", ".[] | {login: .user.login, body, created_at, edited_at: .updated_at}"]
    )  # fmt: skip
    if status != 0:
        return None
    try:
        found = [json.loads(line) for line in out.split("\n") if line.strip()]
    except ValueError:
        return None
    for c in found:
        if c["edited_at"] == c["created_at"]:
            c["edited_at"] = None
    return found


def _item(ref: str, node: Mapping[str, Any], gh: Gh) -> dict[str, Any] | None:
    comments = node["comments"]
    if (comments.get("totalCount") or 0) > COMMENTS:
        said = _all_comments(ref, gh)
        if said is None:
            return None
    else:
        said = [
            {"login": (c.get("author") or {}).get("login") or "", "body": c.get("body") or "",
             "created_at": c.get("createdAt"), "edited_at": c.get("lastEditedAt")}
            for c in comments["nodes"]
        ]  # fmt: skip
    renames = (node.get("timelineItems") or {}).get("nodes") or ()
    edits = [node.get("lastEditedAt"), *((n or {}).get("createdAt") for n in renames)]
    return {
        "id": ref,
        "url": node.get("url"),
        "title": node.get("title") or "",
        "body": node.get("body") or "",
        "state": node.get("state") or "",
        "edited_at": max(filter(None, edits), default=None),  # all GitHub's own UTC form
        "comments": said,
    }


def from_github(
    refs: Iterable[str], *, gh: Gh | None = None
) -> tuple[list[dict[str, Any]], list[str]]:
    """The open issues and pull requests among *refs* as items, in order, and what is not
    there to judge: closed, or not read."""
    from openloops.closer import _gh_cli
    from openloops.issue_now import read_nodes

    run = gh or _gh_cli
    refs = list(dict.fromkeys(refs))
    read, failed = read_nodes(refs, fields=_FIELDS, pulls=True, at_once=AT_ONCE, gh=run)
    items, problems = [], []
    for ref in refs:
        if ref in failed:
            problems.append(f"{ref}: {failed[ref]}")
        elif read[ref].get("state") != "OPEN":
            problems.append(f"{ref}: closed")
        elif item := _item(ref, read[ref], run):
            items.append(item)
        else:
            problems.append(f"{ref}: its comments could not be read")
    return items, problems


# -- the records on this machine ----------------------------------------------------------


def _loop_texts() -> dict[str, str]:
    from openloops import remind

    loops, _ = remind._load(remind.loops_store())
    texts = {}
    for loop in loops:
        record = loop.to_dict()
        says = {k: record[k] for k in _LOOP_SAYS if record.get(k)}
        texts[loop.id] = json.dumps(says, sort_keys=True, ensure_ascii=False)
    return texts


def _pile_texts() -> dict[str, str]:
    from openloops import pile
    from openloops.needs_me import _read_json, board_work

    path = board_work() / "board" / "pile.json"
    found = (_read_json(path).get("items") or []) if path.exists() else []
    if not found:
        found = [i.as_dict() for i in pile.items(repo=pile.pile_repo())]
    return {f"pile#{i['number']}": i.get("words") or i.get("said") or "" for i in found}


def _ask_texts() -> dict[str, str]:
    from openloops import tools

    return {a["id"]: a.get("text") or "" for a in tools.asks()["asks"]}


_TEXTS: dict[str, Callable[[], Mapping[str, str]]] = {
    "loops": _loop_texts,
    "pile": _pile_texts,
    "asks": _ask_texts,
}


def _rows(problems: list[str]) -> list[dict[str, Any]]:
    """Each covered source's own rows, not merged with another's."""
    from openloops.needs_me import SourceMissing, default_sources

    now = datetime.now(timezone.utc)
    sources, rows = default_sources(), []
    for name in SOURCES:
        if name not in sources:
            continue
        try:
            got = sources[name](now)
            if isinstance(got, Mapping):
                if got.get("partial"):
                    problems.append(f"{name}: {got['partial']}")
                got = got.get("rows") or []
            rows += [dict(r) for r in got]
        except SourceMissing:
            continue
        except Exception as exc:  # said, as `needs_me` does: the other sources still show
            problems.append(f"{name}: {type(exc).__name__}: {exc}")
    return rows


def _local_items(
    rows: Iterable[Mapping[str, Any]], problems: list[str]
) -> list[dict[str, Any]]:
    """*rows* of the sources kept on this machine as items with their text. One whose text
    is not found is left out and said: judged by its title, a change in it would not show."""
    texts: dict[str, Mapping[str, str]] = {}
    items = []
    for row in rows:
        source = row["source"]
        if source not in texts:
            try:
                texts[source] = _TEXTS[source]()
            except Exception as exc:
                problems.append(f"{source}: {type(exc).__name__}: {exc}")
                texts[source] = {}
        text = texts[source].get(row["ref"])
        if text is None:
            problems.append(f"{row['id']}: its text could not be read")
            continue
        items.append({"id": row["id"], "title": row["title"], "url": row.get("url"), "body": text})  # fmt: skip
    return items


# -- all of it ----------------------------------------------------------------------------


def collect(refs: Sequence[str] = (), *, gh: Gh | None = None) -> dict[str, Any]:
    """The items to triage: *refs* (any way of naming one), or every row of Needs me's
    :data:`SOURCES`. Returns ``{items, login, problems}``.

    Raises ``ValueError`` without a GitHub login: every comment a tool left would then read
    as news, and everything would be due again."""
    from openloops.closer import _gh_cli, _login

    login = _login(gh or _gh_cli)
    if not login:
        raise ValueError("no GitHub login: run `gh auth login`")
    problems: list[str] = []
    wanted = [item_id(r) for r in refs]
    issues = [r for r in wanted if is_issue(r)]
    others = {r for r in wanted if not is_issue(r)}
    rows = _rows(problems) if others or not refs else []
    local = []
    for row in rows:
        ident = item_id(row["id"])
        if is_issue(ident):
            if not refs:
                issues.append(ident)
        elif row["source"] in _TEXTS and (not refs or ident in others):
            local.append(row)
    found = {row["id"] for row in local}
    problems += [f"{r}: not in Needs me" for r in sorted(others - found)]
    items, unread = from_github(issues, gh=gh)
    return {
        "items": items + _local_items(local, problems),
        "login": login,
        "problems": problems + unread,
    }
