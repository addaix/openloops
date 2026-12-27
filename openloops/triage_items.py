"""The items a triage judges, with their whole text (:mod:`openloops.triage`, ADR-033).

:func:`collect` takes the rows of Needs me source by source, **before** they are merged: a
session's ask about an issue and that issue are two things to judge, and judging one must
never settle the other. An issue's text comes from GitHub as it stands now
(:func:`openloops.issue_now.read_nodes`), and a capture is an issue of the pile; a reminder
and an ask bring theirs from the records on this machine, whole, with when they last changed.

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
#: Opened again and renamed are edits that GitHub does not date as one.
_FIELDS = (
    "title body url state lastEditedAt "
    "timelineItems(last: 1, itemTypes: [RENAMED_TITLE_EVENT]) "
    "{ nodes { ... on RenamedTitleEvent { createdAt } } } "
    "reopened: timelineItems(last: 1, itemTypes: [REOPENED_EVENT]) "
    "{ nodes { ... on ReopenedEvent { createdAt } } } "
    f"comments(last: {COMMENTS}) "
    "{ totalCount nodes { author { login } body createdAt lastEditedAt } }"
)
#: What else a pull request says: its last commit and its reviews (not their line comments).
_PULL_FIELDS = (
    "commits(last: 1) { nodes { commit { oid } } } "
    f"reviews(last: {COMMENTS}) "
    "{ nodes { author { login } state body submittedAt lastEditedAt } } "
    "updatedAt"
)
#: What a reminder says: not how often it pushed or when it comes back, which change alone.
_LOOP_SAYS = ("list", "due", "waiting", "done_when", "available_when", "project", "area",
              "proposed_by", "links", "repeat")  # fmt: skip
#: Of a ``repeat``, what the person set; the rest counts pushes.
_REPEAT_SAYS = ("at", "every_days", "after_days", "then_every_days")
#: What an ask says besides its words: an answer to it is news.
_ASK_SAYS = ("asked_by", "kind", "state", "answer")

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
    said += [
        {"login": (v.get("author") or {}).get("login") or "",
         "body": f"{v.get('state')}: {v.get('body') or ''}",
         "created_at": v.get("submittedAt"), "edited_at": v.get("lastEditedAt")}
        for v in (node.get("reviews") or {}).get("nodes") or ()
        if v.get("submittedAt")
    ]  # fmt: skip
    said.sort(key=lambda c: str(c["created_at"]))
    reopened = [
        n["createdAt"] for n in (node.get("reopened") or {}).get("nodes") or () if n
    ]
    renames = (node.get("timelineItems") or {}).get("nodes") or ()
    edits = [node.get("lastEditedAt"), *reopened,
             *((n or {}).get("createdAt") for n in renames)]  # fmt: skip
    # GitHub does not say when a commit was pushed or a review dismissed: a pull request is
    # taken to have changed at its last activity, which costs a line written by hand only.
    edits.append(node.get("updatedAt"))
    commits = (node.get("commits") or {}).get("nodes") or ()
    facts = [f"opened again {t}" for t in reopened]
    facts += [f"last commit {c['commit']['oid']}" for c in commits]
    return {
        "id": ref,
        "url": node.get("url"),
        "title": node.get("title") or "",
        "body": node.get("body") or "",
        "state": node.get("state") or "",
        "edited_at": max(
            filter(None, edits), default=None
        ),  # all GitHub's own UTC form
        "comments": said,
        "facts": facts,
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
    read, failed = read_nodes(
        refs, fields=_FIELDS, pull_fields=_PULL_FIELDS, at_once=AT_ONCE, gh=run
    )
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


Text = tuple[str, Any]


def _json(says: Mapping[str, Any]) -> str:
    return json.dumps(says, sort_keys=True, ensure_ascii=False, indent=1)


def _loop_texts() -> dict[str, Text]:
    from openloops import remind

    loops, _ = remind._load(remind.loops_store())
    texts = {}
    for loop in loops:
        record = loop.to_dict()
        says = {k: record[k] for k in _LOOP_SAYS if record.get(k)}
        if says.get("repeat"):
            says["repeat"] = {
                k: v for k, v in says["repeat"].items() if k in _REPEAT_SAYS
            }
        if quote := (record.get("source") or {}).get("quote"):
            says["quote"] = quote
        times = [e.get("at") for e in record.get("log") or ()] + [record["created"]]
        texts[loop.id] = _json(says), max(map(str, filter(None, times)))
    return texts


def _ask_texts() -> dict[str, Text]:
    from openloops import tools

    texts = {}
    for ask in tools.asks()["asks"]:
        says = {k: ask[k] for k in _ASK_SAYS if ask.get(k)}
        when = ask.get("first_seen")
        if (
            ask.get("answer") or ask.get("state") != "open"
        ):  # the latest it can have changed
            when = ask.get("answered_at") or ask.get("last_seen")
        texts[ask["id"]] = f"{ask.get('text') or ''}\n\n{_json(says)}", when
    return texts


#: The text of each record of a source kept on this machine, and when it last changed.
_TEXTS: dict[str, Callable[[], Mapping[str, Text]]] = {
    "loops": _loop_texts,
    "asks": _ask_texts,
}


def _pile_repo(work_dir: str | None = None) -> str:
    """The pile the rows were made from: the board's ``pile.json`` names it, else the setting."""
    from openloops.needs_me import _read_json, board_work
    from openloops.pile import pile_repo

    path = board_work(work_dir) / "board" / "pile.json"
    return (_read_json(path).get("repo") if path.exists() else "") or pile_repo()


def _captures_as_issues(
    idents: Iterable[str], problems: list[str], *, work_dir: str | None = None
) -> dict[str, str]:
    """Each capture's row id (``pile:pile#7``) among *idents* and the issue it is; none, and
    said, when the pile's repository is not known."""
    wanted = [i for i in idents if i.startswith("pile:")]
    if not wanted:
        return {}
    try:
        repo = _pile_repo(work_dir)
        if not is_issue(f"{repo}#1"):
            raise ValueError(f"{repo!r} is not a repository (owner/name)")
    except Exception as exc:
        problems.append(f"pile: {type(exc).__name__}: {exc}")
        return {}
    return {i: f"{repo}#{i.rpartition('#')[2]}" for i in wanted}


def _rows(problems: list[str], *, work_dir: str | None = None) -> list[dict[str, Any]]:
    """Each covered source's own rows, not merged with another's."""
    from openloops.needs_me import SourceMissing, default_sources

    now = datetime.now(timezone.utc)
    sources, rows = default_sources(work_dir=work_dir), []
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
        except (
            Exception
        ) as exc:  # said, as `needs_me` does: the other sources still show
            problems.append(f"{name}: {type(exc).__name__}: {exc}")
    return rows


def _local_items(
    rows: Iterable[Mapping[str, Any]], problems: list[str]
) -> list[dict[str, Any]]:
    """*rows* of the sources kept on this machine as items with their text. One whose text
    is not found is left out and said: judged by its title, a change in it would not show."""
    texts: dict[str, Mapping[str, Text]] = {}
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
        body, edited = text
        item = {"id": row["id"], "title": row["title"], "url": row.get("url"),
                "body": body, "edited_at": edited}  # fmt: skip
        if (
            source == "asks" and '…"' in body
        ):  # openloops.asks keeps the start of an answer
            item["cut"] = ["the end of the answer"]
        items.append(item)
    return items


# -- all of it ----------------------------------------------------------------------------


def collect(
    refs: Sequence[str] = (), *, gh: Gh | None = None, work_dir: str | None = None
) -> dict[str, Any]:
    """The items to triage: *refs* (any way of naming one), or every row of Needs me's
    :data:`SOURCES`. Returns ``{items, about, login, problems}``: ``about`` gives, by
    its id, each of those rows and the ``item`` it is about. *work_dir*: another board's
    work folder.

    Raises ``ValueError`` without a GitHub login: every comment a tool left would then read
    as news, and everything would be due again."""
    from openloops.closer import _gh_cli, _login

    login = _login(gh or _gh_cli)
    if not login:
        raise ValueError("no GitHub login: run `gh auth login`")
    problems: list[str] = []
    refs = [str(r) for r in refs]
    captures = _captures_as_issues(refs, problems, work_dir=work_dir)
    wanted = [item_id(captures.get(r, r)) for r in refs]
    issues = [r for r in wanted if is_issue(r)]
    others = {r for r in wanted if not is_issue(r)}
    rows = _rows(problems, work_dir=work_dir) if others or not refs else []
    captures = (
        {}
        if refs
        else _captures_as_issues([r["id"] for r in rows], problems, work_dir=work_dir)
    )
    local, about = [], {}
    for row in rows:
        ident = item_id(captures.get(row["id"], row["id"]))
        about[row["id"]] = {"item": ident, "row": row}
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
        "about": about,
        "login": login,
        "problems": problems + unread,
    }
