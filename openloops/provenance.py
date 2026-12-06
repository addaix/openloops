"""Which session made this pull request or branch? A reverse index, kept by ``ol sync``.

A digest keeps a dozen pull-request links per session, because a digest is meant to be
read. Tracing a pull request back to the session that opened it needs the opposite: every
link and every pushed branch, none dropped, and a lookup that reads no transcript. This
module is that index.

Three facts about real transcripts shape it.

- **Claude Code's own ``pr-link`` record is not written for every pull request.** A PR
  opened by ``gh pr create`` inside a script, a loop or a background shell reaches the
  transcript only as text in a tool result, sometimes minutes later, when the session
  reads the script's log. So every GitHub pull-request URL in a tool result or in the
  assistant's text is collected, not only the ``pr-link`` records.
- **Many sessions mention a PR; one made it.** Each reference carries a ``role``:
  ``created`` (the URL printed by the very command that ran ``gh pr create``, quoted text
  and heredocs ignored), ``linked`` (Claude Code's ``pr-link`` record, which it writes for
  any session that works on a PR, a merge included, so it is not evidence of making it),
  ``pushed`` / ``branched`` for branches, and ``seen`` for anything else.
  :func:`who_made` ranks ``created`` first and then the earliest sighting, whatever its
  role, which for a PR opened by a script is the session that ran the script.
- **The public-repo trailer is stripped.** ``Claude-Session:`` is removed from commits
  and PR bodies on public repositories, so the transcript is the only link left.

The store is a ``MutableMapping[str, str]`` of JSON documents keyed
``{source}/{session}.json`` (one per session, derived and rebuildable, like a digest), so
several machines write into one place without colliding and a lookup is a scan of small
files.

>>> recs = [
...     {"type": "assistant", "timestamp": "T1", "cwd": "/w/r", "message": {"content": [
...         {"type": "tool_use", "id": "u1", "name": "Bash", "input": {"command":
...          "git push -u origin fix-x && gh pr create --head fix-x --title t"}}]}},
...     {"type": "user", "timestamp": "T2", "message": {"content": [
...         {"type": "tool_result", "tool_use_id": "u1",
...          "content": "https://github.com/o/r/pull/7"}]}},
... ]
>>> [(r.kind, r.ref, r.role) for r in extract_refs(recs)]
[('branch', 'fix-x', 'pushed'), ('pr', 'o/r#7', 'created')]
>>> store = {}
>>> record_refs(store, 'mac', 's1', extract_refs(recs))
True
>>> [(h['session'], h['role']) for h in who_made('https://github.com/o/r/pull/7', store=store)]
[('s1', 'created')]
>>> [(h['session'], h['role']) for h in who_made('fix-x', store=store)]
[('s1', 'pushed')]

A command that only searches for the words does not make a PR:

>>> recs[0]["message"]["content"][0]["input"]["command"] = 'rg -l "gh pr create" .'
>>> [(r.kind, r.ref, r.role) for r in extract_refs(recs)]
[('pr', 'o/r#7', 'seen')]
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, MutableMapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

__all__ = [
    "Ref",
    "extract_refs",
    "normalize_pr",
    "provenance_key",
    "provenance_store",
    "record_refs",
    "who_made",
    "ROLE_RANK",
]

_PR_URL = re.compile(r"https://github\.com/([\w.-]+)/([\w.-]+)/pull/(\d+)")
_PR_SHORT = re.compile(r"^([\w.-]+)/([\w.-]+)#(\d+)$")
_PR_CREATE = re.compile(r"\bgh(?:\s+(?:-R|--repo)[=\s]+\S+)?\s+pr\s+create\b")
#: Heredoc bodies and quoted strings, removed before looking for a ``gh pr create``
#: call, so a command that only *searches for* the words is not read as making a PR.
_QUOTED = re.compile(
    r"<<-?\s*'?(\w+)'?.*?^\1$|\"(?:[^\"\\]|\\.)*\"|'[^']*'", re.S | re.M
)
_GIT_PUSH = re.compile(r"\bgit\s+(?:-C\s+\S+\s+)?push\b([^;&|)\n]*)")
_NEW_BRANCH = re.compile(
    r"\bgit\s+(?:-C\s+\S+\s+)?(?:switch\s+(?:-q\s+)?-[cC]|checkout\s+(?:-q\s+)?-[bB]"
    r"|worktree\s+add\b[^;&|\n]*?\s-[bB])\s+([\w./-]+)"
)
_HEAD_FLAG = re.compile(r"--head[=\s]+([\w./:-]+)")
_NOT_BRANCHES = {"origin", "upstream", "HEAD", "main", "master", "--", "-u", "-f"}

#: Lower ranks first. ``created`` is the strongest evidence a session made the thing.
ROLE_RANK = {"created": 0, "pushed": 1, "branched": 2, "linked": 3, "seen": 4, "on": 5}


@dataclass(frozen=True)
class Ref:
    """One thing a session referred to: a pull request or a branch, and how.

    ``ref`` is normalized: ``owner/repo#N`` (lower-cased) for a PR, the bare name for a
    branch. ``at`` is the first time the session referred to it, ``cwd`` where it was.
    """

    kind: str
    ref: str
    role: str
    at: str = ""
    cwd: str = ""
    #: Who recorded it, when not ``ol sync`` reading a transcript: a live hook writes
    #: e.g. ``hook:<account>@<host>`` here. Passed through by :func:`who_made`.
    origin: str = ""

    def as_dict(self) -> dict[str, str]:
        """JSON-ready form."""
        return asdict(self)


def normalize_pr(text: str) -> str:
    """``owner/repo#N`` from a PR URL or a short reference, lower-cased; else ``""``.

    >>> normalize_pr('https://github.com/Addaix/aix/pull/70/files')
    'addaix/aix#70'
    >>> normalize_pr('addaix/aix#70'), normalize_pr('fix-x')
    ('addaix/aix#70', '')
    """
    m = _PR_URL.search(text) or _PR_SHORT.match(text.strip())
    if not m:
        return ""
    return f"{m.group(1)}/{m.group(2)}#{m.group(3)}".lower()


def _texts(content: Any) -> Iterable[str]:
    if isinstance(content, str):
        yield content
    elif isinstance(content, list):
        for item in content:
            if isinstance(item, dict):
                if isinstance(item.get("text"), str):
                    yield item["text"]
                elif "content" in item:
                    yield from _texts(item["content"])
            elif isinstance(item, str):
                yield item


def _pushed_branches(command: str) -> Iterable[str]:
    for m in _GIT_PUSH.finditer(command):
        raw = m.group(1).split()
        if "--delete" in raw or "-d" in raw:
            continue
        args = [a for a in raw if not a.startswith("-")]
        if not args or args[0].startswith(("2>", ">")):
            continue
        for token in args[1:]:
            if token.startswith(("2>", ">", "&")):
                break
            if token.startswith(":"):  # `git push origin :x` deletes x
                continue
            name = token.split(":")[-1].lstrip("+")
            name = name.removeprefix("refs/heads/")
            if name and name not in _NOT_BRANCHES:
                yield name
    for m in _HEAD_FLAG.finditer(command):
        name = m.group(1).split(":")[-1]
        if name and name not in _NOT_BRANCHES:
            yield name


def extract_refs(records: Iterable[Mapping[str, Any]]) -> tuple[Ref, ...]:
    """Every PR and branch the transcript refers to, first sighting each, by strongest role.

    Pure: the same records give the same refs. Order is by first sighting.
    """
    commands: dict[str, str] = {}
    best: dict[tuple[str, str], Ref] = {}
    order: list[tuple[str, str]] = []

    def note(kind: str, ref: str, role: str, at: str, cwd: str) -> None:
        key = (kind, ref)
        prev = best.get(key)
        if prev is None:
            best[key] = Ref(kind, ref, role, at, cwd)
            order.append(key)
        elif ROLE_RANK[role] < ROLE_RANK[prev.role]:
            best[key] = Ref(kind, ref, role, prev.at or at, prev.cwd or cwd)

    for r in records:
        at = str(r.get("timestamp") or "")
        cwd = str(r.get("cwd") or "")
        if r.get("gitBranch") and r.get("gitBranch") not in _NOT_BRANCHES:
            note("branch", str(r["gitBranch"]), "on", at, cwd)
        if r.get("type") == "pr-link" and r.get("prUrl"):
            ref = normalize_pr(str(r["prUrl"]))
            if ref:
                note("pr", ref, "linked", at, cwd)
            continue
        content = (r.get("message") or {}).get("content")
        if not isinstance(content, list):
            for text in _texts(content):
                for m in _PR_URL.finditer(text):
                    note("pr", normalize_pr(m.group(0)), "seen", at, cwd)
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            kind = block.get("type")
            if kind == "tool_use":
                command = str((block.get("input") or {}).get("command") or "")
                if command:
                    commands[str(block.get("id"))] = command
                    for name in _NEW_BRANCH.findall(command):
                        note("branch", name, "branched", at, cwd)
                    for name in _pushed_branches(command):
                        note("branch", name, "pushed", at, cwd)
            elif kind == "tool_result":
                command = commands.get(str(block.get("tool_use_id")), "")
                role = (
                    "created"
                    if _PR_CREATE.search(_QUOTED.sub(" ", command))
                    else "seen"
                )
                for text in _texts(block.get("content")):
                    for m in _PR_URL.finditer(text):
                        note("pr", normalize_pr(m.group(0)), role, at, cwd)
            elif kind == "text":
                for m in _PR_URL.finditer(str(block.get("text") or "")):
                    note("pr", normalize_pr(m.group(0)), "seen", at, cwd)
    return tuple(best[k] for k in order)


def provenance_store(rootdir: str | Path | None = None) -> MutableMapping[str, str]:
    """The default store: ``{source}/{session}.json`` files under the data root.

    Any ``MutableMapping[str, str]`` works in its place (a ``dict`` in tests).
    """
    from openloops.store import _posix_keys, _DigestFiles, data_dir
    import os

    root = Path(rootdir).expanduser() if rootdir else data_dir() / "provenance"
    root.mkdir(parents=True, exist_ok=True)
    return _posix_keys(_DigestFiles(str(root), delete_func=os.remove))


def provenance_key(source: str, session: str) -> str:
    """The store key for one session's refs."""
    return f"{source}/{session}.json"


def _merge(old: Iterable[Mapping], new: Iterable[Ref]) -> list[dict]:
    """Union by ``(kind, ref)``: the strongest role, the earliest sighting, any origin."""
    merged: dict[tuple[str, str], dict] = {}
    for d in [*old, *(r.as_dict() for r in new)]:
        k = (d.get("kind", ""), d.get("ref", ""))
        prev = merged.get(k)
        if prev is None:
            merged[k] = dict(d)
            continue
        if ROLE_RANK.get(d.get("role"), 9) < ROLE_RANK.get(prev.get("role"), 9):
            prev["role"] = d.get("role")
        if d.get("at") and (not prev.get("at") or d["at"] < prev["at"]):
            prev["at"] = d["at"]
        for f in ("cwd", "origin"):
            prev[f] = prev.get(f) or d.get(f, "")
    return sorted(
        merged.values(), key=lambda d: (d.get("at") or "~", d["kind"], d["ref"])
    )


def record_refs(
    store: MutableMapping[str, str], source: str, session: str, refs: Iterable[Ref]
) -> bool:
    """Add one session's refs to the index; returns whether the stored document changed.

    Merges with what is stored rather than replacing it, so a ref recorded by another
    writer (a live hook) or read from an earlier, longer copy of the transcript is never
    lost, and an empty read never erases a good one.

    >>> store = {}
    >>> record_refs(store, 'm', 's', [Ref('pr', 'o/r#1', 'created', 'T2', origin='hook')])
    True
    >>> record_refs(store, 'm', 's', [Ref('pr', 'o/r#1', 'seen', 'T1')])
    True
    >>> record_refs(store, 'm', 's', [])
    False
    >>> json.loads(store['m/s.json'])['refs'][0]['role'], json.loads(store['m/s.json'])['refs'][0]['at']
    ('created', 'T1')
    """
    key = provenance_key(source, session)
    try:
        old = json.loads(store[key]).get("refs", []) if key in store else []
    except (ValueError, OSError):
        old = []
    text = json.dumps(
        {"session": session, "source": source, "refs": _merge(old, refs)},
        sort_keys=True,
    )
    if store.get(key) == text:
        return False
    store[key] = text
    return True


def who_made(
    target: str,
    *,
    store: Mapping[str, str] | None = None,
    source: str | None = None,
    limit: int = 10,
) -> list[dict[str, str]]:
    """The sessions that referred to a PR (URL or ``owner/repo#N``) or a branch name.

    Ranked: ``created`` rows first, then every other row by its first sighting, earliest
    first. The first row is the likeliest maker; a row other than ``created`` at the top
    means no session recorded making it, and the earliest sighting is the best guess (a
    PR opened by a script is first seen when its log is read; later sessions that merge
    or fix it come after).
    """
    store = provenance_store() if store is None else store
    pr = normalize_pr(target)
    kind, ref = ("pr", pr) if pr else ("branch", target.strip())
    hits: list[dict[str, str]] = []
    for key in store:
        if source is not None and not key.startswith(f"{source}/"):
            continue
        try:
            doc = json.loads(store[key])
        except (ValueError, KeyError, OSError):
            continue
        for r in doc.get("refs", ()):
            if r.get("kind") == kind and r.get("ref") == ref:
                hits.append(
                    {
                        **{k: v for k, v in r.items() if k not in ("kind", "ref")},
                        "session": doc.get("session", ""),
                        "source": doc.get("source", ""),
                        "role": r.get("role", ""),
                        "at": r.get("at", ""),
                        "cwd": r.get("cwd", ""),
                    }
                )
    hits.sort(
        key=lambda h: (
            h["role"] != "created",
            h["at"] or "~",
            ROLE_RANK.get(h["role"], 9),
        )
    )
    return hits[:limit] if limit and limit > 0 else hits
