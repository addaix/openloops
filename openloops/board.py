"""The phone task board: task records in, a static page and its data files out.

:func:`build_board` writes five files into a directory the caller names:

=============  ==================================================================
``tasks.json`` every record, sorted cheapest-first (tier, then minutes per thing
               it unblocks), with ``created`` joined from the gathered candidates
``runs.json``  repeated chores grouped into runs, one per pattern, from the run
               specs (data, not code: :func:`run_specs`)
``board.json`` the deployment settings the page reads: title, the session that
               receives the board's events, organisations it must never comment
               in, the default machine for a run's prompt
``index.html`` the page, shipped as package data (``openloops/data/board/``)
``kit.html``   the page's "Phone kit" tab
=============  ==================================================================

The page is meant to be published as a claude.ai Artifact with a ``db`` capability.
Its persistence model (immutable ``outbox/<eventId>`` events written by the page,
``receipts/<eventId>`` written only by the receiving session) is documented at the
top of its ``<script>``.

**What openloops does not do** (ADR-008): post the comments, close the issues or
dispatch the workers that the board's events ask for. That write side is a
procedure a Claude session follows, shipped as the ``openloops-phone-board`` skill.
This module writes files into ``out_dir`` and nothing else, and it never puts the
data anywhere near the repository: where the board lives is the caller's choice.

    >>> tasks = [
    ...     {'id': 'a/x#1', 'tier': 'browser', 'pattern': 'api-key', 'minutes': 3},
    ...     {'id': 'a/y#2', 'tier': 'browser', 'pattern': 'api-key', 'minutes': 5},
    ...     {'id': 'a/z#3', 'tier': 'tap', 'pattern': 'other', 'status': 'likely-done'},
    ... ]
    >>> [(r['key'], r['ids']) for r in group_runs(tasks)]
    [('cleanup', ['a/z#3']), ('api-key', ['a/x#1', 'a/y#2'])]
"""

from __future__ import annotations

import html as _html
import json
import shutil
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from openloops.facets import families_payload, task_facets
from openloops.tasks import TIERS, Task

__all__ = [
    "BOARD_FILES",
    "PILE_FILE",
    "NEEDS_ME_FILE",
    "OPTIONAL_FILES",
    "pile_records",
    "write_pile",
    "pile_kit",
    "PILE_KIT_NAMES",
    "DFLT_TITLE",
    "as_document",
    "board_dir",
    "build_board",
    "group_runs",
    "join_created",
    "run_extras",
    "run_specs",
    "sort_tasks",
]

DFLT_TITLE = "Phone Task Board"

#: The element of the page's header that a ``links`` row is placed before.
_LINKS_ANCHOR = '<div id="banner" class="banner" hidden></div>'
_LINKS_CSS = (
    "<style>nav.links{margin-top:6px;font:400 .85rem var(--f-body)}"
    "nav.links .row{display:flex;flex-wrap:wrap;gap:0 14px}"
    "nav.links a,nav.links summary{display:inline-flex;align-items:center;"
    "min-height:44px;color:var(--muted);text-underline-offset:2px}"
    "nav.links a[aria-current]{color:inherit;font-weight:600;text-decoration:none}"
    "nav.links summary{cursor:pointer}"
    "@media (min-width:601px){nav.links summary{display:none}}</style>"
)
#: Wide screens show the row; a phone keeps it behind the one "Pages" button (a closed
#: ``<details>``). Either way the link to the page itself is marked.
_LINKS_SCRIPT = (
    "<script>(function(){var n=document.querySelector('nav.links');if(!n)return;"
    "var d=n.querySelector('details');"
    "if(d){var m=matchMedia('(min-width:601px)');"
    "if(m.matches)d.open=true;"
    "var f=function(e){if(e.matches)d.open=true};"
    "if(m.addEventListener)m.addEventListener('change',f);else if(m.addListener)m.addListener(f)}"
    "n.querySelectorAll('a').forEach(function(a){"
    "if(a.origin===location.origin&&a.pathname===location.pathname)"
    "a.setAttribute('aria-current','page')})})()</script>"
)


def normalise_links(links: Any) -> list[dict[str, str]]:
    """The board's ``links`` setting as ``[{"name", "url"}, ...]``, checked.

    Accepts a list of ``{"name", "url"}`` mappings or a mapping of name to address.
    An address is ``https://...`` or a path on the same host (``/...``); anything else
    (``javascript:``, ``http:``, a bare word) is refused, because the page follows it.
    Empty or ``None`` gives ``[]``, which leaves the board as it was without links.

    >>> normalise_links({"Questions": "/questions/"})
    [{'name': 'Questions', 'url': '/questions/'}]
    >>> normalise_links(None)
    []
    """
    if not links:
        return []
    pairs = (
        list(links.items())
        if isinstance(links, Mapping)
        else [(row.get("name"), row.get("url")) for row in links]
    )
    out = []
    for name, url in pairs:
        name, url = str(name or "").strip(), str(url or "").strip()
        if not name:
            raise ValueError(f"a link needs a name: {url!r}")
        if not (
            url.startswith("https://")
            or (url.startswith("/") and not url.startswith("//"))
        ):
            raise ValueError(
                f"link {name!r}: the address must be https://... or a /path, not {url!r}"
            )
        out.append({"name": name, "url": url})
    return out


def load_links(path: str | Path) -> list[dict[str, str]]:
    """The links setting from a JSON file (see :func:`normalise_links` for its shape)."""
    return normalise_links(json.loads(Path(path).read_text(encoding="utf-8")))


def with_links(page: str, links: Sequence[Mapping[str, str]]) -> str:
    """The page with a row of links in its header; the page itself when there are none.

    >>> with_links('x', []) == 'x'
    True
    """
    if not links:
        return page
    if _LINKS_ANCHOR not in page:
        raise ValueError(
            "the board page has no header banner to place the links before"
        )
    row = "".join(
        f'<a href="{_html.escape(link["url"], quote=True)}">{_html.escape(link["name"])}</a>'
        for link in links
    )
    nav = (
        f'{_LINKS_CSS}<nav class="links" aria-label="Other pages"><details>'
        f'<summary>Pages</summary><div class="row">{row}</div></details></nav>'
        f"{_LINKS_SCRIPT}"
    )
    return page.replace(_LINKS_ANCHOR, nav + _LINKS_ANCHOR, 1)


#: Where the page keeps its state: the claude.ai Artifact store, or a self-hosted API.
STORES = ("artifact", "http")
#: Statuses that put an item in the clean-up run rather than in its pattern's run.
CLEANUP_STATUSES = ("likely-done", "stale")
CLEANUP_KEY = "cleanup"
#: A run of one is not a run. A spec's ``min_items`` overrides this.
DFLT_MIN_ITEMS = 2
#: Assumed minutes for a record with none, when averaging a run.
DFLT_MINUTES = 5
#: The page's own files, copied from the package as they are.
TEMPLATE_FILES = ("index.html", "kit.html")
BOARD_FILES = ("tasks.json", "runs.json", "board.json", *TEMPLATE_FILES)
#: The open captures (#268), written beside the board only when the refresh scope asks
#: for them (:func:`write_pile`); the page links to the Pile page only while the pile is on or has items.
PILE_FILE = "pile.json"
#: What needs you, ranked (#387): written beside the board by `ol needs-me
#: --write-board` and the weekly review; the page's Needs me view reads it.
NEEDS_ME_FILE = "needs-me.json"
#: Files published with the board when they exist (the refresh and the server read this).
OPTIONAL_FILES = (PILE_FILE, NEEDS_ME_FILE)

_TIER_RANK = {tier: rank for rank, tier in enumerate(TIERS)}


def board_dir() -> Path:
    """Where the page template and the default run specs ship, inside the package."""
    return Path(__file__).parent / "data" / "board"


def run_specs(path: str | Path | None = None) -> list[dict[str, Any]]:
    """The run specs: one per pattern, in display order. Packaged ones by default.

    Each spec is ``{key, title, why, steps, tier?, min_items?, prompt?, machine?}``;
    ``key`` is a pattern from :data:`openloops.tasks.PATTERNS`, or ``cleanup``.

    >>> run_specs()[0]['key']
    'cleanup'
    """
    source = Path(path) if path else board_dir() / "runs.json"
    return json.loads(source.read_text(encoding="utf-8"))


def run_extras(path: str | Path | None = None) -> dict[str, Any] | None:
    """The deployment's run extras (a JSON object keyed by run), or ``None`` without a path.

    >>> run_extras() is None
    True
    """
    if not path:
        return None
    extras = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    if not isinstance(extras, dict):
        raise ValueError(f"{path}: run extras should be a JSON object keyed by run")
    return extras


def sort_tasks(tasks: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Cheapest first: by tier, then by minutes per thing the item unblocks.

    >>> [t['id'] for t in sort_tasks([{'id': 'b', 'tier': 'session'}, {'id': 'a', 'tier': 'tap'}])]
    ['a', 'b']
    """

    def cost(task):
        minutes = task.get("minutes") or 10
        return (
            _TIER_RANK.get(task.get("tier"), len(TIERS)),
            minutes / (1 + len(task.get("unblocks") or [])),
        )

    return sorted((dict(t) for t in tasks), key=cost)


def join_created(
    tasks: Iterable[Mapping[str, Any]], candidates: Iterable[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Fill each record's missing ``created`` from the gathered candidate with its URL.

    >>> join_created([{'url': 'u', 'created': None}], [{'url': 'u', 'created': '2026-01-02'}])
    [{'url': 'u', 'created': '2026-01-02'}]
    """
    created = {c.get("url"): c.get("created") for c in candidates}
    return [
        {**t, "created": t.get("created") or created.get(t.get("url")) or None}
        for t in tasks
    ]


def group_runs(
    tasks: Iterable[Mapping[str, Any]],
    *,
    specs: Sequence[Mapping[str, Any]] | None = None,
    extras: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Repeated chores grouped into runs, ordered as the specs are.

    Open items go to their pattern's run (a ``mac-only`` tier goes to ``mac-only``);
    ``likely-done`` and ``stale`` items go to ``cleanup``. A pattern with no spec, or
    with fewer items than its ``min_items``, has no run.

    ``extras`` overlays a run by key, for what only this deployment knows (a prompt, a
    package table, a better title). Its ``absorb`` names other runs whose items move
    into this one, and those runs disappear: two chores done in one session run.
    """
    specs = run_specs() if specs is None else specs
    extras = extras or {}
    by_key: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for task in tasks:
        status = task.get("status") or "open"
        if status in CLEANUP_STATUSES:
            by_key[CLEANUP_KEY].append(task)
        elif status == "open":
            by_key[
                "mac-only"
                if task.get("tier") == "mac-only"
                else task.get("pattern") or "other"
            ].append(task)

    # Absorb before the min_items filter, so a donor too small for a run of its own
    # still lands in the run that absorbs it rather than nowhere.
    for key, extra in extras.items():
        for other in (extra or {}).get("absorb", ()):
            if other != key:
                by_key[key] += by_key.pop(other, [])

    runs = []
    for spec in specs:
        unique = {t["id"]: t for t in by_key.get(spec["key"], [])}
        items = sorted(
            unique.values(), key=lambda t: (t.get("pattern_key") or "", t["id"])
        )
        if len(items) < spec.get("min_items", DFLT_MIN_ITEMS):
            continue
        tiers = [t.get("tier") for t in items]
        runs.append(
            {
                "key": spec["key"],
                "title": spec["title"],
                "why": spec.get("why"),
                "steps": list(spec.get("steps") or []),
                "tier": spec.get("tier") or max(dict.fromkeys(tiers), key=tiers.count),
                "minutes_each": round(
                    sum(t.get("minutes") or DFLT_MINUTES for t in items) / len(items)
                ),
                "ids": [t["id"] for t in items],
                **({"prompt": spec["prompt"]} if spec.get("prompt") else {}),
                **({"machine": spec["machine"]} if spec.get("machine") else {}),
            }
        )

    for run in runs:
        extra = {
            k: v for k, v in (extras.get(run["key"]) or {}).items() if k != "absorb"
        }
        run.update(extra)
    return runs


#: What the claude.ai Artifact host wraps around a published page, which a self-hosted
#: page must carry itself: without the viewport meta a phone lays the page out 980px
#: wide and shrinks it unreadable; without the doctype it renders in quirks mode.
DOCUMENT_HEAD = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="robots" content="noindex, nofollow">
<style>
:root { color-scheme: light }
body { margin: 0 }
img, video { max-width: 100%; height: auto }
[hidden] { display: none !important }
</style>
"""


def as_document(fragment: str) -> str:
    """The page as a full HTML document, for hosting outside a claude.ai Artifact.

    The page template is a fragment, because the Artifact host supplies the document
    skeleton; anywhere else the skeleton has to be in the file. The page's own styles
    come after this reset, so its dark theme still wins.

    >>> doc = as_document('<title>t</title><p>hi</p>')
    >>> doc.startswith('<!doctype html>') and 'name="viewport"' in doc
    True
    >>> as_document(doc) == doc
    True
    """
    if fragment.lstrip().lower().startswith("<!doctype"):
        return fragment
    return DOCUMENT_HEAD + fragment


def build_board(
    records: Iterable[Mapping[str, Any]],
    out_dir: str | Path,
    *,
    candidates: Iterable[Mapping[str, Any]] = (),
    specs: Sequence[Mapping[str, Any]] | None = None,
    extras: Mapping[str, Mapping[str, Any]] | None = None,
    title: str = DFLT_TITLE,
    session: str | None = None,
    read_only_orgs: Sequence[str] = (),
    close_owners: Sequence[str] = (),
    machine: str | None = None,
    store: str = "artifact",
    api: str | None = None,
    moved_to: str | None = None,
    links: Any = None,
) -> dict[str, Any]:
    """Write the board's five files into ``out_dir`` and say what went in.

    ``links`` (see :func:`normalise_links`) puts a row of name-and-address links in the
    page's header and keeps them in ``board.json``. Links only: no card, no fetched
    count. Without links the page and ``board.json`` are exactly what they were.

    ``session`` is the name of the Claude session that receives the board's events (the
    page names it in the prompts it copies); ``read_only_orgs`` are organisations whose
    items the page never offers to close or comment on; ``close_owners`` are the owners
    whose tasks a "Done" closes on its check (:func:`openloops.closer.close_settings`):
    for a task of any other one the page asks for a second tap first; ``machine`` is the default
    machine named by a run's "have an agent start this run".

    ``store`` picks where the page keeps its state: ``artifact`` (the claude.ai
    Artifact ``db`` capability) or ``http`` (a self-hosted board store API at ``api``,
    same origin as the page, served by anything wrapping :mod:`openloops.board_store`).
    ``moved_to`` (an ``https://`` URL) builds the page as a forwarding notice: it
    flushes what a phone already queued and takes no new taps.
    """
    if store not in STORES:
        raise ValueError(f"store must be one of {STORES}, not {store!r}")
    if store == "http" and not api:
        raise ValueError("store 'http' needs the board store API's address (api=)")
    if moved_to and not str(moved_to).startswith("https://"):
        raise ValueError(f"moved_to must be an https:// URL, not {moved_to!r}")
    link_row = normalise_links(links)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    tasks = sort_tasks(
        join_created([Task.from_mapping(r).as_dict() for r in records], candidates)
    )
    for task in tasks:
        task["facets"] = task_facets(task)
    runs = group_runs(tasks, specs=specs, extras=extras)
    config = {
        "title": title,
        "session": session,
        "read_only_orgs": list(read_only_orgs),
        **({"close_owners": list(close_owners)} if close_owners else {}),
        "machine": machine,
        "store": {"kind": store, **({"api": api} if store == "http" else {})},
        "facets": families_payload(),
        **({"moved_to": moved_to} if moved_to else {}),
        **({"links": link_row} if link_row else {}),
    }

    def dump(name, data):
        (out / name).write_text(
            json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8"
        )

    dump("tasks.json", tasks)
    dump("runs.json", runs)
    dump("board.json", config)
    for name in TEMPLATE_FILES:
        shutil.copyfile(board_dir() / name, out / name)
    if store == "http" or link_row:
        page = out / "index.html"
        text = with_links(page.read_text(encoding="utf-8"), link_row)
        page.write_text(
            as_document(text) if store == "http" else text, encoding="utf-8"
        )

    counts: dict[str, dict[str, int]] = {"tier": {}, "status": {}}
    for task in tasks:
        for axis in counts:
            counts[axis][task[axis]] = counts[axis].get(task[axis], 0) + 1
    return {
        "out_dir": str(out),
        "files": [str(out / name) for name in BOARD_FILES],
        "tasks": len(tasks),
        "runs": [{"key": r["key"], "items": len(r["ids"])} for r in runs],
        "counts": counts,
    }


def pile_records(items: Iterable[Mapping[str, Any]], *, repo: str) -> dict[str, Any]:
    """``{repo, items, held}`` for ``pile.json``: per open capture (``pile.items(...)``
    as dicts) its number, title, words (without the hidden key), hint, source, created
    and ``copy`` (:func:`openloops.capture.dispatch_text`), plus ``key``
    (:func:`openloops.pile_events.shown_key` of the scrubbed words, which an edit made on
    the board sends back as its ``base_key``), every text through
    :func:`openloops.egress.scrub`. An item that looks like it holds a credential, or
    that cannot be read or scrubbed, is left out and counted in ``held``. No link: the
    copy text names the item."""
    from openloops.capture import SOURCES, dispatch_text, strip_markers
    from openloops.egress import scrub
    from openloops.pile_events import shown_key

    records, held = [], 0
    for item in items:
        try:
            words = scrub(strip_markers(item.get("said") or item.get("title") or ""))
            record = {
                "number": item["number"],
                "title": scrub(item.get("title") or ""),
                "words": words,
                "hint": scrub(item["hint"]) if item.get("hint") else None,
                "source": item.get("source") if item.get("source") in SOURCES else None,
                "created": item.get("created"),
                "copy": scrub(dispatch_text(item, repo=repo)),
                # names the words shown, for an edit's base_key (#302)
                "key": shown_key(
                    strip_markers(item.get("said") or item.get("title") or "")
                ),
            }
        except Exception:  # a credential, a missing field, egress's own postcondition
            held += 1
            continue
        records.append(record)
    return {"repo": repo, "items": records, "held": held}


#: What :func:`pile_kit`'s script defines, for a page that embeds it.
PILE_KIT_NAMES = (
    "PILE_DROPS",
    "PILE_REMOVED_H",
    "PILE_SAID",
    "pileData",
    "pileAge",
    "pileStatus",
    "pileRows",
    "pileGroups",
    "pileEvent",
    "eventIdOf",
    "fold",
)
_KIT_START = "/* ---------- pile state"
_KIT_END = "/* ---------- end pile state ---------- */"


def pile_kit() -> dict[str, Any]:
    """The phone board's pile state, for another page that shows the pile and writes its
    Pile-tab events (ADR-023): ``{"script", "names", "schema", "actions"}``.

    ``script`` is the block of the packaged board page that turns ``pile.json``, this
    board's outbox events and their receipts into rows, captures and removed items
    (``pileRows``, with ``{oldestFirst: true}`` for the order ``ol pile`` uses), and
    builds an event exactly as the board does (``pileEvent``, ``eventIdOf``). It is
    pure: no DOM, no store, nothing defined outside it, so a host can wrap it in a
    function and take the ``names``. ``fold`` is how the board's search compares words
    (lower case, accents dropped), for a host with a search of its own. ``schema`` is the board's event schema, which every
    event carries. It is the board's own code, cut from the page that runs it, so two
    pages never disagree about an item's state; the rules the receiver checks stay in
    :mod:`openloops.pile_events`.

    >>> kit = pile_kit()
    >>> kit["script"].startswith("/* ---------- pile state"), kit["schema"] >= 3
    (True, True)
    >>> all(("function " + n) in kit["script"] or ("const " + n) in kit["script"] for n in kit["names"])
    True
    """
    import re

    from openloops.pile_events import PILE_ACTIONS

    page = (board_dir() / "index.html").read_text(encoding="utf-8")
    start, end = page.index(_KIT_START), page.index(_KIT_END) + len(_KIT_END)
    schema = re.search(r"^const SCHEMA = (\d+);", page, re.M)
    if schema is None:  # the page lost its schema line: an embedder must not guess one
        raise ValueError("the board page declares no `const SCHEMA = N;`")
    fold = re.search(r"^function fold\(x\) \{.*\}$", page, re.M)
    if fold is None:
        raise ValueError("the board page declares no one-line `function fold(x)`")
    return {
        "script": page[start:end] + "\n" + fold.group(0),
        "names": PILE_KIT_NAMES,
        "schema": int(schema.group(1)),
        "actions": [*PILE_ACTIONS, "undo"],
    }


def write_pile(board_dir: str | Path, data: Mapping[str, Any]) -> bool:
    """Write ``pile.json`` into *board_dir* (atomically) if it differs; True if it did."""
    import os
    import tempfile

    folder = Path(board_dir)
    path = folder / PILE_FILE
    text = json.dumps(data, ensure_ascii=False, indent=1)
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    fd, temp = tempfile.mkstemp(dir=folder, prefix=".pile-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(text)
        os.chmod(temp, 0o644)  # as the board's other files: the publisher keeps modes
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return True
