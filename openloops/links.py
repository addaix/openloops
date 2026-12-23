"""Addresses for a reminder: what a loop's words mention, as links a phone can open.

"Check the paint order (acme/desk#8)" is no use on a phone: nothing there can be tapped.
This module turns the words into addresses when the loop is made (:func:`gather`):

- an ``https://`` address in the text is kept as it is;
- ``owner/repo#N`` becomes the issue's, pull request's or discussion's own address;
- ``repo#N`` does too when exactly one of the owner's accounts has a repository of that
  name;
- anything else that points somewhere ("#12", "allotment #12") is **reported**, never
  guessed: the caller names the repository, or gives the address.

Finding the text's references is pure (:func:`references`). Looking them up is one seam,
``lookup(reference) -> (address or None, why not)``; the default (:func:`github_lookup`)
asks GitHub through ``gh`` in one call. When GitHub cannot be asked, a full
``owner/repo#N`` still gets its address (it needs no lookup) and a short one is reported.

A link is ``{"url": ..., "label": ...}``, ``label`` (optional) saying what is there. These
are private addresses: which channel may carry one is the delivery's rule
(:mod:`openloops.remind`, "Privacy"), never decided here.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

__all__ = [
    "Lookup",
    "gather",
    "is_address",
    "github_lookup",
    "issue_url",
    "merged",
    "parse_link",
    "references",
]

#: ``(address, None)``, or ``(None, why there is none)``.
Lookup = Callable[[str], "tuple[str | None, str | None]"]

_URL = re.compile(r"https://[^\s<>\"'`\x00-\x1f\x7f-\x9f]+")
#: ``owner/repo#N`` or ``repo#N``, not inside a longer path or word.
_REF = re.compile(
    r"(?<![\w/.#&-])(?:(?P<owner>[A-Za-z0-9][A-Za-z0-9-]*)/)?"
    r"(?P<repo>[A-Za-z0-9_.][\w.-]*)#(?P<number>\d+)\b"
)
#: A number with no repository: "#12", "allotment #12".
_BARE = re.compile(r"(?<![\w/#&.-])#(?P<number>\d+)\b")
#: An address of one GitHub item, whichever word GitHub uses for it.
_ITEM = re.compile(
    r"https://github\.com/([^/\s]+/[^/\s]+)/(?:issues|pull|discussions)/(\d+)/?$"
)
_TIMEOUT = 20


def issue_url(ref: str) -> str:
    """``owner/repo#N`` as an address; GitHub itself sends a pull request on to its page.

    >>> issue_url("acme/desk#8")
    'https://github.com/acme/desk/issues/8'
    """
    from openloops.runbook import parse_ref

    owner, repo, number = parse_ref(ref)
    return f"https://github.com/{owner}/{repo}/issues/{number}"


def is_address(url: Any) -> bool:
    """Whether ``url`` is an address every channel can carry: https, no blank, quote or
    control character in it.

    >>> is_address("https://x.example/a#b"), is_address("https://x.example/a" + chr(27))
    (True, False)
    """
    return isinstance(url, str) and _URL.fullmatch(url) is not None


def _trimmed(url: str) -> str:
    """An address without the punctuation of the sentence around it.

    >>> _trimmed("https://x.example/a_(b))."), _trimmed("https://x.example/a),")
    ('https://x.example/a_(b)', 'https://x.example/a')
    """
    while url:
        if url[-1] in ".,;:!?*_":
            url = url[:-1]
        elif url[-1] in ")]" and url.count(url[-1]) > url.count(
            {")": "(", "]": "["}[url[-1]]
        ):
            url = url[:-1]
        else:
            break
    return url


def references(text: str) -> list[tuple[str, str]]:
    """What ``text`` points at, in its order: ``("url" | "ref" | "bare", the words)``. Pure.

    >>> references("Plan (acme/desk#5), see _notes#33 and https://x.example/a#7; from allotment #12")
    [('ref', 'acme/desk#5'), ('ref', '_notes#33'), ('url', 'https://x.example/a#7'), ('bare', '#12')]
    """
    text = text or ""
    found = []
    for match in _URL.finditer(text):
        found.append((match.start(), "url", _trimmed(match.group())))
    rest = _URL.sub(lambda m: " " * len(m.group()), text)
    found += [(m.start(), "ref", m.group()) for m in _REF.finditer(rest)]
    found += [(m.start(), "bare", m.group()) for m in _BARE.finditer(rest)]
    return list(dict.fromkeys((kind, words) for _, kind, words in sorted(found)))


def parse_link(given: str | Mapping[str, Any]) -> dict[str, str]:
    """One link as a caller gives it: an address, ``LABEL=address``, a reference
    (``owner/repo#N``, ``repo#N``) or a mapping. A reference comes back as ``{"ref"}``.

    >>> parse_link("https://x.example/a?b=c")
    {'url': 'https://x.example/a?b=c'}
    >>> parse_link("The recording=https://x.example/a")
    {'url': 'https://x.example/a', 'label': 'The recording'}
    >>> parse_link("The plan=acme/desk#5")
    {'ref': 'acme/desk#5', 'label': 'The plan'}
    >>> parse_link("http://x.example")
    Traceback (most recent call last):
      ...
    ValueError: not a link: 'http://x.example' (an https:// address, owner/repo#N, or LABEL=one of these)
    """
    if isinstance(given, Mapping):
        label, target = str(given.get("label") or ""), str(given.get("url") or "")
    else:
        label, target = "", str(given).strip()
        if not target.startswith("https://") and "=" in target:
            label, _, target = target.partition("=")
    label, target = " ".join(label.split()), target.strip()
    if _URL.fullmatch(target):
        out = {"url": target}
    elif _REF.fullmatch(target):
        out = {"ref": target}
    else:
        raise ValueError(
            f"not a link: {given!r} (an https:// address, owner/repo#N, or LABEL=one of these)"
        )
    return {**out, "label": label} if label else out


def _key(url: str) -> str:
    """Two addresses of one thing: ``/issues/5`` and ``/pull/5`` are the same item."""
    item = _ITEM.match(url)
    return f"{item[1]}#{item[2]}".lower() if item else url


def merged(*groups: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]:
    """The links of every group in order, each address once; a label given later is kept.

    >>> merged([{"url": "https://github.com/a/b/issues/1"}],
    ...        [{"url": "https://github.com/a/b/pull/1", "label": "The fix"}])
    [{'url': 'https://github.com/a/b/issues/1', 'label': 'The fix'}]
    """
    out: dict[str, dict[str, str]] = {}
    for link in (link for group in groups for link in group or ()):
        url, label = str(link.get("url") or ""), str(link.get("label") or "")
        if not url:
            continue
        kept = out.setdefault(_key(url), {"url": url})
        if label and not kept.get("label"):
            kept["label"] = label
    return list(out.values())


def gather(
    text: str,
    given: Iterable[str | Mapping[str, Any]] = (),
    *,
    lookup: Lookup | None = None,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """``(links, missing)`` for a loop: those ``given`` first, then those ``text`` mentions.

    ``missing`` is ``[{"words", "why"}]``: what points somewhere no address was found for.
    A malformed ``given`` link is refused (``ValueError``) before anything is looked up. A
    number with no repository is not missing when a ``given`` link has that number: the
    caller has said what it is.

    >>> find = lambda ref: ("https://github.com/acme/" + ref.replace("#", "/issues/"), None)
    >>> gather("Read desk#5 (and #6)", ["The memo=https://x.example/m"], lookup=find)[0]
    [{'url': 'https://x.example/m', 'label': 'The memo'}, {'url': 'https://github.com/acme/desk/issues/5'}]
    >>> gather("Read desk#5 (and #6)", lookup=find)[1]
    [{'words': '#6', 'why': 'no repository named: write owner/repo#6'}]
    """
    lookup = lookup or github_lookup
    wanted = [parse_link(g) for g in given or ()]
    said, numbers = len(wanted), set()
    found: list[dict[str, str]] = []
    missing: list[dict[str, str]] = []
    bare = []
    for kind, words in references(text):
        if kind == "bare":
            bare.append(words)
        else:
            wanted.append({kind: words})
    for i, link in enumerate(wanted):
        url = link.get("url")
        if url is None:
            url, why = lookup(link["ref"])
            if url is None:
                missing.append({"words": link["ref"], "why": why or "not found"})
                continue
        found.append(
            {"url": url, **({"label": link["label"]} if "label" in link else {})}
        )
        if i < said and (item := _ITEM.match(url)):
            numbers.add(item[2])
    found = merged(found)
    missing += [
        {"words": w, "why": f"no repository named: write owner/repo{w}"}
        for w in bare
        if w[1:] not in numbers
    ]
    return found, missing


# -- the default lookup: GitHub, through gh ----------------------------------------------


class _Unreachable(RuntimeError):
    """GitHub could not be asked (no ``gh``, no network, a rate limit, a test run)."""


def _graphql(query: str) -> dict[str, Any]:
    """The ``data`` of a query, a name that does not exist being ``null`` in it."""
    from openloops.remind import under_test

    if under_test():
        raise _Unreachable("a test run asks nothing of GitHub")
    gh = shutil.which("gh")
    if gh is None:
        raise _Unreachable("the `gh` command is not installed")
    try:
        done = subprocess.run(
            [gh, "api", "graphql", "-f", f"query={query}"],
            capture_output=True, text=True, timeout=_TIMEOUT, encoding="utf-8", errors="replace",
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise _Unreachable(f"GitHub did not answer ({type(exc).__name__})") from None
    try:  # gh exits 1 when any name is unknown, with the rest of the answer on stdout
        answer = json.loads(done.stdout)
        data = answer["data"]
    except (ValueError, KeyError, TypeError):
        data = None
    if not isinstance(data, dict):
        raise _Unreachable("GitHub gave no answer (`gh auth status` says why)")
    if any(e.get("type") != "NOT_FOUND" for e in answer.get("errors") or ()):
        raise _Unreachable("GitHub refused part of the question")
    return data


def github_lookup(
    ref: str,
    *,
    owners: Sequence[str] | None = None,
    query: Callable[[str], Mapping[str, Any]] = _graphql,
) -> tuple[str | None, str | None]:
    """The address of ``owner/repo#N`` or ``repo#N``, asked of GitHub in one call.

    A short reference is looked for under each of ``owners`` (default: the owner's own,
    :func:`openloops.obligations.configured_owners`) and answered only when exactly one of
    them has that repository. Private repositories count: ``gh`` is signed in as the owner.
    """
    match = _REF.fullmatch(ref)
    if match is None:
        return None, "not owner/repo#N"
    repo, number = match["repo"], int(match["number"])
    if match["owner"]:
        owners = [match["owner"]]
    elif owners is None:
        from openloops.obligations import configured_owners

        owners = configured_owners()
    fields = (
        f"nameWithOwner issueOrPullRequest(number:{number})"
        "{...on Issue{url} ...on PullRequest{url}}"
        f" discussion(number:{number}){{url}}"
    )
    asked = " ".join(
        f"r{i}:repository(owner:{json.dumps(o)},name:{json.dumps(repo)}){{{fields}}}"
        for i, o in enumerate(owners)
    )
    try:
        data = query(f"query{{{asked}}}")
    except _Unreachable as exc:
        if match["owner"]:
            return issue_url(ref), None  # its address needs no lookup
        return None, f"{exc}: write owner/{ref}"
    repos = {r["nameWithOwner"]: r for r in data.values() if r}
    if not repos:
        where = match["owner"] or ", ".join(owners)
        return None, f"no repository {repo} under {where}"
    if len(repos) > 1:
        return None, f"{' and '.join(sorted(repos))} share that name: write the owner"
    [(name, found)] = repos.items()
    item = found.get("issueOrPullRequest") or found.get("discussion") or {}
    if not item.get("url"):
        return None, f"{name} has no item {number}"
    return item["url"], None
