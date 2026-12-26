"""Keep the phone board within a day of GitHub, without a session remembering to.

The board (:mod:`openloops.board`) is built by hand once: gather, classify, build. Left
alone it goes stale (a board built 2026-10-27 was still that build on 2026-11-09, with
210 of its 420 cards closed and 222 new items missing). :func:`refresh_board` is the
rebuild as one deterministic, model-free step meant to run from a timer (``ol
install-refresh-job``) or by hand (``ol board-refresh WORK``):

1. gather the open items (:func:`openloops.tasks.gather`) over the scope saved in
   ``WORK/refresh.json`` (flags given on the command line are saved there first, and
   what ``OPENLOOPS_OWNERS``/``OPENLOOPS_EXCLUDE_REPOS`` or the default owners resolve
   to is saved as explicit lists, so a timer without that environment sweeps the same
   scope: :func:`pin_env_scope`);
2. merge them with the live ``WORK/board/tasks.json`` (:func:`merge_refresh`, pure):
   the earlier record of every id still open is kept, with its title and url
   refreshed from GitHub and nothing re-classified; each new id gets the free
   heuristic record;
3. if nothing opened, closed or was retitled, and the live cards built again with the
   current code, run specs and settings give the last build (:func:`_outdated`), stop
   (``rebuilt: False``);
4. otherwise rebuild into a temporary directory and move each file into place
   (``os.replace``: the receiver job reads ``tasks.json`` at any moment); the new ids
   accumulate in ``WORK/new-items.json`` for a session's classifier brief;
5. publish (a directory, or ``host:dir`` through ``scp``) whenever the local board's
   files differ from the last ones published, and only then record it.

Guards, because a wrong rebuild is worse than a stale one:

* an incomplete sweep (``listed: false``) never rebuilds;
* a saturated sweep (some search hit its cap) adds but never closes;
* closing more than ``max_close_fraction`` of a board of at least
  :data:`GUARD_MIN_LIVE` cards is refused unless ``force``: those closes are withheld
  (and named in ``refresh.json``), while additions and retitles still go through, so
  a refusal never freezes the board;
* a ``tasks.json``, ``board.json`` or ``refresh.json`` that exists but does not parse
  (or, for ``refresh.json``, holds a value of the wrong shape) raises rather than being
  read as empty, and a first run with no ``board.json`` raises rather than publishing
  default settings;
* an owner-edited ``kit.html`` (one that differs from the packaged template) is kept.

A board whose page keeps its state in a claude.ai Artifact cannot be republished from
here: the result says ``needs_republish: True`` and a session republishes it.

What it touches: GitHub through ``gather`` (read-only); files under ``WORK``; and, when
publishing, the destination directory or the remote host (``scp`` with the user's own
keys). It never calls a model.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from openloops import blockers as _blockers
from openloops import board as _board
from openloops import obligations as _obligations
from openloops import tasks as _tasks

__all__ = [
    "DFLT_MAX_CLOSE_FRACTION",
    "GUARD_MIN_LIVE",
    "NEW_ITEMS_FILE",
    "PublishError",
    "STATE_FILE",
    "RefreshPlan",
    "dir_publisher",
    "is_remote_destination",
    "load_state",
    "merge_refresh",
    "pin_env_scope",
    "plan_refresh",
    "refresh_board",
    "refresh_status",
    "remember_scope",
]

#: Where the items that got only the heuristic record are listed, for a classifier brief.
NEW_ITEMS_FILE = "new-items.json"
#: The gathered envelope of the last rebuild, which `board-build -c` reads for dates.
CANDIDATES_FILE = "candidates.json"
#: The refresh's own state: the gather scope, run specs/extras, where to publish, and
#: the hash of the ``tasks.json`` last published.
STATE_FILE = "refresh.json"
#: A rebuild may close at most this fraction of the live cards without ``force``...
DFLT_MAX_CLOSE_FRACTION = 0.5
#: ...once the board has at least this many cards (a small board may empty legitimately).
GUARD_MIN_LIVE = 10
#: What a kept record takes from the fresh sweep. Everything else is the earlier record.
#: A check (ADR-021) is read afresh each refresh, so a new one reaches a card already
#: on the board (#273).
REFRESHED_FIELDS = ("title", "url", "checked_at", "verdict")
#: What ``refresh.json`` remembers between runs, and the default of each.
DFLT_SCOPE: dict[str, Any] = {
    "owners": None,
    "exclude_owners": [],
    "exclude_repos": None,
    "searches": list(_tasks.DFLT_SEARCHES),
    "review_prs": True,
    "run_specs": None,
    "run_extras": None,
    "publish_to": None,
    "pile": False,
    "checks": False,
}
#: Scope values that are local paths, saved absolute so the timer (another cwd) finds them.
_PATH_KEYS = ("run_specs", "run_extras")
#: The JSON shape each scope value in ``refresh.json`` must have (``None`` = may be null).
_STR_LIST_KEYS = ("owners", "exclude_owners", "exclude_repos")
_STR_KEYS = ("publish_to", "run_specs", "run_extras")


class PublishError(RuntimeError):
    """Publishing the rebuilt board failed. The local board is in place; the next run
    retries, because the published marker is recorded only after a success."""


@dataclass(frozen=True)
class RefreshPlan:
    """What a fresh sweep changes relative to the live board.

    ``withheld`` are ids missing from a saturated sweep, kept rather than closed;
    ``updated`` are kept ids whose title or url changed on GitHub; ``stale`` are kept ids
    changed on GitHub since the last build (their ``updated`` date moved), whose record
    may need another look: listed for re-enrichment, never re-classified.
    """

    kept: tuple[str, ...]
    added: tuple[str, ...]
    closed: tuple[str, ...]
    withheld: tuple[str, ...] = ()
    updated: tuple[str, ...] = ()
    stale: tuple[str, ...] = ()

    @property
    def changed(self) -> bool:
        """Whether anything on the board has to change."""
        return bool(self.added or self.closed or self.updated or self.stale)


def plan_refresh(current: Iterable[str], previous: Iterable[str]) -> RefreshPlan:
    """Diff the ids now open against the ids on the live board.

    >>> plan = plan_refresh(['a#1', 'a#2', 'a#4'], ['a#1', 'a#3'])
    >>> plan.kept, plan.added, plan.closed, plan.changed
    (('a#1',), ('a#2', 'a#4'), ('a#3',), True)
    >>> plan_refresh(['a#1'], ['a#1']).changed
    False
    """
    now, before = list(dict.fromkeys(current)), list(dict.fromkeys(previous))
    now_set, before_set = set(now), set(before)
    return RefreshPlan(
        kept=tuple(i for i in now if i in before_set),
        added=tuple(i for i in now if i not in before_set),
        closed=tuple(i for i in before if i not in now_set),
    )


#: Fields read from the labels or body a sweep returns, so a kept card takes them afresh
#: each run. A text one the fresh heuristic leaves empty keeps the earlier (classifier's) value.
_KEEP_IF_EMPTY = ("confidence", "impact", "task_labels")


#: The card's fields that follow the issue's body (:func:`openloops.tasks.body_facts`).
_FROM_BODY = (
    "run_line_missing",
    "not_runnable",
    "run_refused",
    "confidence",
    "impact",
    "task_labels",
)


def _derived_fields(candidate: Mapping[str, Any], earlier: Mapping[str, Any]) -> dict:
    """What the candidate's labels and body say, for a kept card. No I/O.

    ``manual_task`` and ``need`` follow the labels, the rest the body (a line lost or put
    back, #299); a value the fresh read lacks never erases one the earlier record has.

    >>> c = {'id': 'a/b#1', 'labels': ['manual-task', 'question'], 'body': 'x'}
    >>> got = _derived_fields(c, {'confidence': 'high'})
    >>> got['manual_task'], got['need'], got['confidence']
    (True, 'question', 'high')
    >>> _derived_fields({'id': 'a/b#1'}, {})
    {}
    """
    out: dict[str, Any] = {}
    if "labels" in candidate or "body" in candidate:
        fresh = _tasks.heuristic_classify({"url": "", "repo": "", **candidate})
        if "labels" in candidate:
            out["manual_task"] = fresh["manual_task"]
            out["need"] = fresh["need"]
        if "body" in candidate:
            out.update({k: fresh[k] for k in _FROM_BODY})
        for key in _KEEP_IF_EMPTY:
            if key in out and not out[key] and earlier.get(key):
                out[key] = earlier[key]
    return out


def merge_refresh(
    live: Sequence[Mapping[str, Any]],
    candidates: Sequence[Mapping[str, Any]],
    *,
    saturated: Sequence[str] = (),
    withhold_closes: bool = False,
    seen_updated: Mapping[str, str | None] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], RefreshPlan]:
    """The rebuild's records, the new candidates, and the plan. No I/O.

    Every id still open keeps its earlier record (never re-classified), with
    :data:`REFRESHED_FIELDS` taken from the sweep; new ids get the heuristic record. A
    ``saturated`` sweep did not list everything, so an id it did not see is kept
    (``withheld``), never closed; ``withhold_closes`` does the same for a sweep whose
    closes were refused. ``seen_updated`` (id to the ``updated`` date at the last build)
    makes a kept id whose date has moved ``stale`` in the plan: the record is left as it
    is (an id never seen before is not stale).

    >>> live = [{'id': 'a/b#1', 'title': 'Old', 'ask': 'ENRICHED'}, {'id': 'a/b#2'}]
    >>> seen = [{'id': 'a/b#1', 'title': 'New', 'url': 'https://github.com/a/b/issues/1'}]
    >>> records, fresh, plan = merge_refresh(live, seen)
    >>> [(r['id'], r['title'], r['ask']) for r in records], plan.closed, plan.updated
    ([('a/b#1', 'New', 'ENRICHED')], ('a/b#2',), ('a/b#1',))
    >>> records, _, plan = merge_refresh(live, seen, saturated=['label:manual-task'])
    >>> [r['id'] for r in records], plan.closed, plan.withheld
    (['a/b#1', 'a/b#2'], (), ('a/b#2',))
    >>> c = [{'id': 'a/b#1', 'title': 'Old', 'updated': '2026-12-05'}]
    >>> merge_refresh(live[:1], c, seen_updated={'a/b#1': '2026-12-01'})[2].stale
    ('a/b#1',)
    >>> merge_refresh(live[:1], c, seen_updated={})[2].stale
    ()
    """
    raw = plan_refresh((c["id"] for c in candidates), (t["id"] for t in live))
    earlier = {t["id"]: t for t in live}
    by_id = {c["id"]: c for c in candidates}

    kept, updated = [], []
    for i in raw.kept:
        fresh_fields = {k: by_id[i][k] for k in REFRESHED_FIELDS if by_id[i].get(k)}
        fresh_fields.update(_derived_fields(by_id[i], earlier[i]))
        record = {**earlier[i], **fresh_fields}
        if record != earlier[i]:
            updated.append(i)
        kept.append(record)
    withhold = bool(saturated) or withhold_closes
    withheld = raw.closed if withhold else ()
    fresh = [dict(by_id[i]) for i in raw.added]
    records = kept + [dict(earlier[i]) for i in withheld] + _tasks.classify(fresh)
    seen = seen_updated or {}
    stale = tuple(
        i
        for i in raw.kept
        if i in seen and by_id[i].get("updated") and by_id[i]["updated"] != seen[i]
    )
    plan = RefreshPlan(
        kept=raw.kept,
        added=raw.added,
        closed=() if withhold else raw.closed,
        withheld=tuple(withheld),
        updated=tuple(updated),
        stale=stale,
    )
    return records, fresh, plan


def _refusal(
    plan: RefreshPlan, n_live: int, max_close_fraction: float, *, remedy: str
) -> str | None:
    """Why closing this much of the board should not go ahead, if it should not."""
    if n_live >= GUARD_MIN_LIVE and len(plan.closed) > max_close_fraction * n_live:
        return (
            f"the sweep would close {len(plan.closed)} of {n_live} cards (more than "
            f"{max_close_fraction:.0%}); those closes were withheld (additions and "
            f"retitles still apply). If they are real, run `{remedy}`"
        )
    return None


# --------------------------------------------------------------------------------
# Files: missing is empty, corrupt is an error, writes are atomic.


def _read_json(path: Path, *, default: Any, kind: type) -> Any:
    """``default`` when ``path`` is missing; its content when it parses as ``kind``; else raise.

    A file that exists but cannot be read is never treated as empty: that would rebuild
    the board from nothing and drop every enrichment, silently.
    """
    if not path.exists():
        return default
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(
            f"{path} exists but is not valid JSON ({exc}); fix or remove it, the "
            "refresh will not treat it as empty"
        ) from exc
    if not isinstance(data, kind):
        raise ValueError(
            f"{path} should hold a JSON {'object' if kind is dict else 'list'}, "
            f"found {type(data).__name__}"
        )
    return data


def _write_json(path: Path, data: Any) -> None:
    """Write ``data`` to ``path`` atomically (a temp file beside it, then ``os.replace``)."""
    _replace_text(path, json.dumps(data, ensure_ascii=False, indent=1))


def _replace_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _live_tasks(path: Path) -> list[dict[str, Any]]:
    tasks = _read_json(path, default=[], kind=list)
    bad = [
        t for t in tasks if not (isinstance(t, dict) and isinstance(t.get("id"), str))
    ]
    if bad:
        raise ValueError(
            f"{path} has {len(bad)} entries that are not task records with an 'id' "
            f"(first: {str(bad[0])[:80]})"
        )
    return tasks


def _board_settings(path: Path, settings: Mapping[str, Any] | None) -> dict[str, Any]:
    if not path.exists() and settings is None:
        raise ValueError(
            f"{path} not found: build the board once by hand (`ol board-gather`, "
            "`ol board-classify`, `ol board-build WORK/board ...`) so its settings are "
            "known; the refresh never builds or publishes a board with default settings"
        )
    config = {**_read_json(path, default={}, kind=dict), **(settings or {})}
    if not isinstance(config.get("store") or {}, Mapping):
        raise ValueError(
            f"{path}: 'store' should be an object, not {config['store']!r}"
        )
    return config


def _sha256(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def _board_digest(board_dir: Path, *, leave_out: str | None = None) -> str | None:
    """One hash over every published board file (``None`` before the first build), but
    the one named *leave_out*.

    Every file counts, not only ``tasks.json``: a ``board.json`` or ``runs.json`` edit,
    an edited ``kit.html`` or a forced rebuild must reach the destination too.
    """
    if not (board_dir / "tasks.json").exists():
        return None
    h = hashlib.sha256()
    for name in sorted(set(_published(board_dir)) - {leave_out}):
        h.update(f"{name}\0{_sha256(board_dir / name) or ''}\n".encode())
    return h.hexdigest()


def _published(board_dir: Path) -> tuple[str, ...]:
    """The files a publish sends: the board's, and each optional one (``pile.json``,
    ``needs-me.json``) that exists."""
    extra = tuple(n for n in _board.OPTIONAL_FILES if (board_dir / n).exists())
    return (*_board.BOARD_FILES, *extra)


def _is_str_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _check_state(path: Path, state: Mapping[str, Any]) -> None:
    """Raise a ``ValueError`` naming the first scope value of the wrong shape."""

    def wrong(key: str, expected: str) -> ValueError:
        return ValueError(
            f"{path}: {key!r} should be {expected}, found {state[key]!r}; fix it or "
            "remove the key (a flag given on the next run sets it again)"
        )

    for key in _STR_LIST_KEYS:
        if state.get(key) is not None and not _is_str_list(state[key]):
            raise wrong(key, "a list of strings (or null)")
    if "searches" in state and not _is_str_list(state["searches"]):
        raise wrong("searches", "a list of strings (or absent, for every search)")
    for key in _STR_KEYS:
        if state.get(key) is not None and not isinstance(state[key], str):
            raise wrong(key, "a string (or null)")
    for key in ("review_prs", "pile", "checks"):
        if key in state and not isinstance(state[key], bool):
            raise wrong(key, "true or false")


def load_state(work_dir: str | Path) -> dict[str, Any]:
    """``WORK/refresh.json``: ``{}`` when missing, an error when it exists but is
    unreadable or holds a scope value of the wrong shape."""
    path = Path(work_dir).expanduser() / STATE_FILE
    state = _read_json(path, default={}, kind=dict)
    _check_state(path, state)
    return state


def _save_state(work: Path, state: Mapping[str, Any]) -> None:
    _write_json(work / STATE_FILE, dict(state))


def _normalise(key: str, value: Any) -> Any:
    if key in _PATH_KEYS:
        return str(Path(value).expanduser().resolve())
    if key == "publish_to" and not is_remote_destination(value):
        return str(Path(value).expanduser().resolve())
    if isinstance(value, (tuple, list)):
        return list(value)
    return value


def remember_scope(work_dir: str | Path, **given: Any) -> dict[str, Any]:
    """Save the ``given`` scope values (``None`` = not given) into ``WORK/refresh.json``.

    Returns the full scope: what was saved, then defaults. Both ``ol board-refresh``
    and ``ol install-refresh-job`` go through here, so the timer needs only ``WORK``.

    >>> import tempfile
    >>> with tempfile.TemporaryDirectory() as tmp:
    ...     _ = remember_scope(tmp, owners=['me'])
    ...     scope = remember_scope(tmp, exclude_repos=None)
    >>> scope['owners'], scope['review_prs']
    (['me'], True)
    """
    unknown = set(given) - set(DFLT_SCOPE)
    if unknown:
        raise TypeError(f"not a refresh scope setting: {sorted(unknown)}")
    work = Path(work_dir).expanduser()
    state = load_state(work)
    updates = {k: _normalise(k, v) for k, v in given.items() if v is not None}
    if any(state.get(k) != v for k, v in updates.items()):
        state = {**state, **updates}
        _save_state(work, state)
    return {k: state.get(k, default) for k, default in DFLT_SCOPE.items()}


def _words(raw: str | None) -> list[str]:
    return [p for p in re.split(r"[,\s]+", raw or "") if p]


def pin_env_scope(
    work_dir: str | Path,
    *,
    environ: Mapping[str, str] | None = None,
    resolve_owners: Callable[[], Sequence[str]] | None = None,
) -> dict[str, list[str]]:
    """Save what the environment makes the sweep's scope into ``WORK/refresh.json``.

    A launchd timer does not get the shell's ``OPENLOOPS_OWNERS`` or
    ``OPENLOOPS_EXCLUDE_REPOS``, so a scope that lives only there would make the timer
    sweep a different set of repositories than a run by hand (and could put an excluded
    client repo on the board). Each is written as an explicit list, but only where
    ``refresh.json`` has no value yet (a flag given earlier, or an earlier pin, wins).
    With no ``OPENLOOPS_OWNERS``, ``resolve_owners`` (e.g.
    :func:`openloops.obligations.configured_owners`) supplies the default owners; when
    it is not given they stay unset here and the first sweep's resolved owners are
    pinned instead. Returns what was saved.

    >>> import tempfile
    >>> with tempfile.TemporaryDirectory() as tmp:
    ...     env = {'OPENLOOPS_OWNERS': 'me, org', 'OPENLOOPS_EXCLUDE_REPOS': 'org/x-*'}
    ...     first = pin_env_scope(tmp, environ=env)
    ...     second = pin_env_scope(tmp, environ={'OPENLOOPS_OWNERS': 'other'})
    >>> first, second
    ({'owners': ['me', 'org'], 'exclude_repos': ['org/x-*']}, {})
    """
    environ = os.environ if environ is None else environ
    work = Path(work_dir).expanduser()
    state = load_state(work)
    pins: dict[str, list[str]] = {}
    if state.get("owners") is None:
        owners = _words(environ.get(_obligations.OWNERS_ENV_VAR))
        if not owners and resolve_owners is not None:
            owners = list(resolve_owners())
        if owners:
            pins["owners"] = owners
    if state.get("exclude_repos") is None:
        globs = _words(environ.get(_tasks.EXCLUDE_ENV_VAR))
        if globs:
            pins["exclude_repos"] = globs
    if pins:
        _save_state(work, {**state, **pins})
    return pins


# --------------------------------------------------------------------------------
# Publishing.


def is_remote_destination(destination: str) -> bool:
    """Whether ``destination`` names ``host:dir`` (for ``scp``) rather than a local path.

    Remote only when the text before the first colon is a plausible host (non-empty, no
    ``/`` or ``\\``, not a one-letter Windows drive such as ``C:``) and the whole thing
    is not an existing local path.

    >>> [is_remote_destination(d) for d in ('tw:/srv/board', 'me@host:board')]
    [True, True]
    >>> [is_remote_destination(d) for d in (r'C:\\Users\\x\\dest', '/tmp/a:b', 'board')]
    [False, False, False]
    """
    head, colon, _ = destination.partition(":")
    if not colon or not head or "/" in head or "\\" in head:
        return False
    if len(head) == 1 and head.isalpha():
        return False
    return not Path(destination).expanduser().exists()


#: The folder, inside a remote target, where a publish stages the board before moving it.
REMOTE_STAGING = ".board-incoming"


def dir_publisher(
    destination: str, *, names: Sequence[str] | None = None, timeout: float = 300
) -> Callable[[Path], None]:
    """A publisher that copies the board's files to ``destination``: every published one,
    or those ``names`` lists.

    ``destination`` is a directory, or ``host:dir`` (see
    :func:`is_remote_destination`), which goes through ``scp -o BatchMode=yes`` (never a
    password prompt that would hang a timer) with ``timeout`` seconds per call. A local copy
    replaces each file atomically. A remote copy is sent into a staging folder next to the
    target and moved into place with one ``ssh`` call (``tasks.json`` last), so a reader
    never sees a partly written file and an interrupted send leaves the previous complete
    board (if the moves themselves are cut off, the new files so far sit beside the old
    ``tasks.json``, which goes last, until the next run). A failure raises, so a timer's log says the board did not move.
    """

    def run(command: list[str]) -> None:
        # what it says goes into the error (:func:`_why`), not loose into a timer's log
        subprocess.run(
            command,
            check=True,
            timeout=timeout,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",  # a host greets in the encoding it likes
        )

    def publish(board_dir: Path) -> None:
        files = [board_dir / name for name in names or _published(board_dir)]
        if is_remote_destination(destination):
            host, _, folder = destination.partition(":")
            # `~/dir` and `dir` are both relative to the remote home for ssh and scp alike;
            # a quoted `~` would not be expanded by the remote shell.
            folder = folder.removeprefix("~/") if folder != "~" else "."
            folder = (folder.rstrip("/") or "/") if folder != "." else "."
            staging = f"{folder.rstrip('/')}/{REMOTE_STAGING}-{uuid.uuid4().hex[:12]}"
            ssh = ["ssh", "-o", "BatchMode=yes", "--", host]
            order = [f.name for f in files if f.name != "tasks.json"]
            order += [f.name for f in files if f.name == "tasks.json"]
            quoted = shlex.quote
            # Staging dirs a crashed run left behind are removed once an hour old.
            stale = (
                f"find {quoted(folder)} -maxdepth 1 -name '{REMOTE_STAGING}-*' "
                "-mmin +60 -exec rm -rf {} + 2>/dev/null; "
            )
            run([*ssh, f"{stale}mkdir -p {quoted(staging)}"])
            run(
                ["scp", "-q", "-o", "BatchMode=yes", *map(str, files)]
                + [f"{host}:{staging}/"]
            )
            moves = " && ".join(
                f"mv -f {quoted(staging + '/' + n)} {quoted(folder.rstrip('/') + '/' + n)}"
                for n in order
            )
            run([*ssh, f"{moves} && rm -rf {quoted(staging)}"])
            return
        target = Path(destination).expanduser()
        target.mkdir(parents=True, exist_ok=True)
        for file in files:
            fd, tmp = tempfile.mkstemp(dir=target, prefix=f".{file.name}.")
            os.close(fd)
            shutil.copyfile(file, tmp)
            os.replace(tmp, target / file.name)

    return publish


# --------------------------------------------------------------------------------
# The I/O shell.


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


#: The packaged files a board is built from, beside its items (#398).
PAGE_FILES = (*_board.TEMPLATE_FILES, "runs.json")


def packaged_page_hash() -> str:
    """One hash over the packaged :data:`PAGE_FILES`, recorded as ``page_hash`` in
    ``refresh.json`` when a board is built from them. It only says why a board was built
    again; whether it must be is :func:`_outdated`'s answer (#445)."""
    h = hashlib.sha256()
    for name in PAGE_FILES:
        path = _board.board_dir() / name
        h.update(name.encode() + b"\0")
        h.update(path.read_bytes() if path.exists() else b"")
    return h.hexdigest()


def _install_board(
    built: Path, board_dir: Path, *, kit_hash: str | None = None
) -> dict[str, str]:
    """Move a freshly built board into place, file by file, ``tasks.json`` last.

    ``kit_hash`` is the hash of the ``kit.html`` the board was last built with (from
    ``refresh.json``). The live ``kit.html`` follows the packaged template while it still
    matches that hash (the owner has not edited it); an edited one is kept (``kit_hash`` then stays as it was), and so is one
    with no recorded hash and a different content (it cannot be told from an edit). The
    result says what happened: ``{"kit": "replaced" | "same" | "kept", "kit_hash": ...}``.
    """
    board_dir.mkdir(parents=True, exist_ok=True)
    kit = board_dir / "kit.html"
    packaged_kit = (_board.board_dir() / "kit.html").read_bytes()
    packaged = _sha(packaged_kit)
    live = _sha(kit.read_bytes()) if kit.exists() else None
    if live is None or live == packaged:
        kit_state, keep_kit = ("same" if live else "replaced"), False
    elif kit_hash is not None and live == kit_hash:
        kit_state, keep_kit = "replaced", False  # unedited, from an older release
    else:
        kit_state, keep_kit = "kept", True
    order = [n for n in _board.BOARD_FILES if n != "tasks.json"] + ["tasks.json"]
    for name in order:
        if name == "kit.html" and keep_kit:
            continue
        os.replace(built / name, board_dir / name)
    return {"kit": kit_state, "kit_hash": kit_hash if keep_kit else packaged}


def _default_pile_items() -> Mapping[str, Any]:
    from openloops import pile as _pile

    repo = _pile.pile_repo()
    return {"repo": repo, "items": [i.as_dict() for i in _pile.items(repo=repo)]}


def _refresh_pile(
    board_dir: Path, *, on: bool, read: Callable[[], Mapping[str, Any]] | None
) -> tuple[int | str, int]:
    """Write ``pile.json`` (``on``) or empty it (off): ``(count, held)``, or
    ``("error: ...", 0)``. Never raises: the board's own publish must still go out."""
    try:
        if not on:
            _board.write_pile(board_dir, {"repo": None, "items": [], "held": 0})
            return 0, 0
        got = (read or _default_pile_items)()
        data = _board.pile_records(got["items"], repo=got["repo"])
        _board.write_pile(board_dir, data)
    except Exception as exc:  # any read or write failure: keep the last file, say why
        return f"error: {exc} (the last pile.json is kept)", 0
    return len(data["items"]), data["held"]


def _pile_step(
    work: Path,
    board_dir: Path,
    scope: Mapping[str, Any],
    read: Callable[[], Mapping[str, Any]] | None,
    outcome: dict[str, Any],
) -> bool:
    """Write the pile as *scope* asks, say so in *outcome* (``pile``, ``pile_held``), and
    return whether ``pile.json`` changed."""
    before = _sha256(board_dir / _board.PILE_FILE)
    outcome["pile"], outcome["pile_held"] = _refresh_pile(
        board_dir, on=scope["pile"], read=read
    )
    if scope["pile"] and isinstance(outcome["pile"], int):
        state = load_state(work)
        if state.get("pile_written") is not True:
            _save_state(work, {**state, "pile_written": True})
    return _sha256(board_dir / _board.PILE_FILE) != before


def _record_refusal(work: Path, refused: Sequence[str]) -> None:
    """Name the withheld closes in ``refresh.json``, or clear them once none are refused."""
    state = load_state(work)
    if refused:
        update = {"refused_closes": len(refused), "refused_close_ids": list(refused)}
        if any(state.get(k) != v for k, v in update.items()):
            _save_state(work, {**state, **update})
    elif "refused_closes" in state or "refused_close_ids" in state:
        _save_state(
            work,
            {
                k: v
                for k, v in state.items()
                if k not in ("refused_closes", "refused_close_ids")
            },
        )


def _accumulated_new_items(
    previous: list[Any], fresh: list[dict[str, Any]], open_ids: set[str]
) -> list[dict[str, Any]]:
    """The previous list's items still open, then the fresh ones, once each by id."""
    merged: dict[str, dict[str, Any]] = {}
    for item in [*previous, *fresh]:
        if isinstance(item, dict) and item.get("id") in open_ids:
            merged[item["id"]] = {**merged.get(item["id"], {}), **item}
    return list(merged.values())


def _with_edges(
    records: list[dict[str, Any]],
    read: Callable[..., Mapping[str, Any] | None],
    owners: Sequence[str] | None,
) -> None:
    """Fill each record's ``blocked_by``: its open blockers, ``[]`` for none, ``None``
    when the edges could not be read (the board then says "not read", never "ready")."""
    try:
        found = read(owners=owners)
    except Exception:  # noqa: BLE001 - an unreadable graph is "unknown", not a crash
        found = None
    for record in records:
        record["blocked_by"] = None if found is None else found.get(record["id"], [])


def refresh_status(
    work_dir: str | Path,
    *,
    job_status: Callable[..., Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Is the board's rebuild job alive, and is the board where it should be? Read-only.

    ``installed``/``loaded`` come from the job (``job_status``, default
    :func:`openloops.job.job_status` for the refresh label); ``last_run`` and
    ``last_status`` are what the last tick wrote into ``WORK/refresh.json``;
    ``last_rebuild`` is when ``tasks.json`` last changed; ``published`` says whether the
    files at ``publish_to`` are the local ones (``None`` when nothing is published
    anywhere); ``pending_enrichment`` counts the items in ``new-items.json``. ADR-012's
    removal rule (take the job away only once it has done nothing useful) reads this.

    >>> import tempfile
    >>> with tempfile.TemporaryDirectory() as tmp:
    ...     row = refresh_status(tmp, job_status=lambda **kw: {'installed': False})
    >>> row['installed'], row['last_run'], row['tasks'], row['published']
    (False, None, None, None)
    """
    from openloops import job as _job

    job_status = job_status or _job.job_status
    work = Path(work_dir).expanduser()
    state = load_state(work)
    job = job_status(label=_job.REFRESH_LABEL)
    tasks_path = work / "board" / "tasks.json"
    destination = state.get("last_published_to")
    digest = _board_digest(work / "board")
    stamp = (
        datetime.fromtimestamp(tasks_path.stat().st_mtime, timezone.utc).isoformat(
            timespec="seconds"
        )
        if tasks_path.exists()
        else None
    )
    items = _read_json(work / NEW_ITEMS_FILE, default=[], kind=list)
    return {
        "work_dir": str(work),
        "installed": bool(job.get("installed")),
        "loaded": job.get("loaded"),
        "scheduled_by": job.get("scheduled_by"),
        "last_run": state.get("last_run"),
        "last_status": state.get("last_status"),
        "last_rebuild": stamp,
        "tasks": len(_live_tasks(tasks_path)) if tasks_path.exists() else None,
        "publish_to": state.get("publish_to"),
        "published": (
            None
            if not (state.get("publish_to") or destination)
            else digest is not None
            and state.get("last_published") == digest
            and destination == state.get("publish_to")
        ),
        "pending_enrichment": len(items),
        "refused_closes": state.get("refused_closes", 0),
    }


@contextlib.contextmanager
def _work_lock(work: Path, *, wait: bool = True):
    """Hold ``WORK/board.lock`` while the board is rewritten, so a timed refresh and an
    ``enrich_board`` never interleave (one would write back the other's stale list).
    Advisory; it waits its turn, or raises ``BlockingIOError`` with ``wait=False``. Where
    ``fcntl`` is missing (Windows) it does nothing."""
    try:
        import fcntl
    except ImportError:  # pragma: no cover - POSIX only
        yield
        return
    work.mkdir(parents=True, exist_ok=True)
    with open(work / "board.lock", "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _locked(func):
    """Run *func* (whose first argument is the work folder) under :func:`_work_lock`."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        work_dir = args[0] if args else kwargs["work_dir"]
        with _work_lock(Path(work_dir).expanduser()):
            return func(*args, **kwargs)

    return wrapper


def _close_owners() -> tuple[str, ...]:
    """The owners in the closer's settings on this machine; ``()`` when none are set or
    they cannot be read (the page then asks after a "Done", not before)."""
    from openloops.closer import close_settings

    try:
        return close_settings().owners
    except ValueError:
        return ()


def _build(
    records: Sequence[Mapping[str, Any]],
    out: str | Path,
    *,
    candidates: Sequence[Mapping[str, Any]] = (),
    scope: Mapping[str, Any],
    config: Mapping[str, Any],
) -> dict[str, Any]:
    """:func:`openloops.board.build_board` with a scope's run specs and extras and a
    board's own settings."""
    store = config.get("store") or {}
    return _board.build_board(
        records,
        out,
        candidates=candidates,
        specs=_board.run_specs(scope["run_specs"]) if scope["run_specs"] else None,
        extras=_board.run_extras(scope["run_extras"]),
        title=config.get("title") or _board.DFLT_TITLE,
        session=config.get("session"),
        read_only_orgs=config.get("read_only_orgs") or (),
        close_owners=_close_owners(),
        machine=config.get("machine"),
        store=store.get("kind", "artifact"),
        api=store.get("api"),
        moved_to=config.get("moved_to"),
        links=config.get("links"),
    )


def _outdated(
    work: Path,
    live: Sequence[Mapping[str, Any]],
    *,
    scope: Mapping[str, Any],
    config: Mapping[str, Any],
) -> tuple[bool, str]:
    """Would the *live* cards, built now, give another board than the last build did (its
    ``built_digest`` in ``refresh.json``)? ``(answer, problem)``.

    A release can change the packaged page (#398) or the code that builds the board (a
    card's facets, how runs are grouped), the owner can edit their run specs, their extras
    or the board's settings, and a card's last check grows old (#445). When the board
    cannot be built (a specs file half saved or moved away) the answer is no and *problem*
    says why: nothing opened or closed, so the run goes on to the pile and the publish
    retry.
    """
    with tempfile.TemporaryDirectory(dir=work, prefix=".board-") as tmp:
        try:
            _build(live, tmp, scope=scope, config=config)
        except Exception as exc:  # whatever a specs file or a release breaks: said
            return False, (
                "the board was not compared with a new build, which failed "
                f"(run specs: {scope['run_specs'] or 'the packaged ones'}, extras: "
                f"{scope['run_extras'] or 'none'}): {type(exc).__name__}: {exc}"
            )
        digest = _board_digest(Path(tmp))
    return digest != load_state(work).get("built_digest"), ""


def _rebuild_board(
    work: Path,
    records: Sequence[Mapping[str, Any]],
    candidates: Sequence[Mapping[str, Any]],
    *,
    scope: Mapping[str, Any],
    config: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build *records* into a temporary folder and install it over ``WORK/board``, keeping
    an edited ``kit.html``. Returns what the build and the install report."""
    board_dir = work / "board"
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work, prefix=".board-") as tmp:
        built = _build(records, tmp, candidates=candidates, scope=scope, config=config)
        digest = _board_digest(Path(tmp))
        installed = _install_board(
            Path(tmp), board_dir, kit_hash=load_state(work).get("kit_hash")
        )
        installed["built_digest"] = digest
    return built, installed


def _publish_board(
    work: Path,
    board_dir: Path,
    publish: Callable[[Path], None] | None,
    destination: str | None,
    state: Mapping[str, Any],
    digest: str | None,
    outcome: dict[str, Any],
) -> None:
    """Publish *board_dir* when it differs from what was last published; a failure raises
    :class:`PublishError` and the next run retries."""
    unpublished = (
        state.get("last_published") != digest
        or state.get("last_published_to") != destination
    )
    if publish is not None and digest and unpublished:
        parts = _published_parts(
            board_dir
        )  # what goes out: a file may change meanwhile
        _forget_published(work, "last_published_rest")
        try:
            publish(board_dir)
        except Exception as exc:  # any publisher's failure, named as one
            raise PublishError(
                f"publishing {board_dir} to {destination or 'the publisher'} failed "
                f"(the local board is up to date; the next run retries): {_why(exc)}"
            ) from exc
        _save_state(
            work,
            {
                **load_state(work),  # read again: a setting may be saved meanwhile
                "last_published": digest,
                "last_published_to": destination,
                **parts,
            },
        )
        outcome["published"] = True


def _forget_published(work: Path, *more: str) -> None:
    """Before a send: one that arrives and is still reported as failed (a timeout) leaves
    what is there unknown, so the next run sends again."""
    unknown = dict.fromkeys(("last_published", "last_published_pile", *more))
    _save_state(work, {**load_state(work), **unknown})


def _published_parts(board_dir: Path) -> dict[str, str | None]:
    """The two halves of what a publish sent, for :func:`refresh_pile`, which sends one."""
    return {
        "last_published_pile": _sha256(board_dir / _board.PILE_FILE),
        "last_published_rest": _board_digest(board_dir, leave_out=_board.PILE_FILE),
    }


def _why(exc: Exception) -> str:
    """A publisher's failure in one short line, the same for the same failure: a failed
    command by its name, its exit and the last lines it said, not the whole command, nor
    the staging folder's name, which is new each time."""
    if isinstance(exc, subprocess.CalledProcessError):
        said = " / ".join((exc.stderr or "").strip().splitlines()[-3:])
        said = re.sub(re.escape(REMOTE_STAGING) + r"-[0-9a-f]+", REMOTE_STAGING, said)
        return f"{exc.cmd[0]} exited {exc.returncode}" + (
            f": {said[:300]}" if said else ""
        )
    if isinstance(exc, subprocess.TimeoutExpired):
        return f"{exc.cmd[0]} took over {exc.timeout:g} s"
    return str(exc)


@_locked
def enrich_board(
    work_dir: str | Path,
    enriched: Sequence[str],
    *,
    publish_to: str | None = None,
    publish: Callable[[Path], None] | None = None,
    settings: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Fold classifier-brief records into the live board, in one step (#388).

    ``enriched`` are record files written by the classifier brief (globs allowed). Only
    a record whose id is still in the live ``tasks.json`` is folded (a card that closed
    while the classifier ran is not brought back); it replaces the heuristic record
    (:func:`openloops.tasks.merge_records`, brief rules), the folded ids leave
    ``new-items.json``, the board is rebuilt with the saved settings (an edited
    ``kit.html`` is kept) and published like a refresh. No sweep, no model. Returns
    ``folded``, ``skipped`` (ids no longer on the board), ``remaining`` (items still
    waiting in ``new-items.json``) and ``published``.

    >>> import json, tempfile, pathlib
    >>> from openloops import board_refresh as br
    >>> tmp = pathlib.Path(tempfile.mkdtemp())
    >>> (tmp / 'board').mkdir()
    >>> live = [{'id': 'a/b#1', 'url': 'u1', 'title': 'T', 'tier': 'browser'}]
    >>> _ = (tmp / 'board' / 'tasks.json').write_text(json.dumps(live))
    >>> _ = (tmp / 'new-items.json').write_text(json.dumps([{'id': 'a/b#1'}]))
    >>> _ = (tmp / 'out_1.json').write_text(json.dumps([
    ...     {'id': 'a/b#1', 'url': 'u1', 'tier': 'tap', 'ask': 'Say yes'},
    ...     {'id': 'a/b#9', 'url': 'u9', 'tier': 'tap'}]))
    >>> r = enrich_board(tmp, [str(tmp / 'out_*.json')], settings={'title': 'Mine'})
    >>> r['folded'], r['skipped'], r['remaining']
    (['a/b#1'], ['a/b#9'], 0)
    >>> [(t['tier'], t['ask']) for t in json.loads((tmp / 'board' / 'tasks.json').read_text())]
    [('tap', 'Say yes')]
    """
    work = Path(work_dir).expanduser()
    board_dir = work / "board"
    tasks_path = board_dir / "tasks.json"
    live = _live_tasks(tasks_path)
    if not live:
        raise ValueError(
            f"no live board to fold into: {tasks_path} is missing or empty"
        )
    scope = remember_scope(work, publish_to=publish_to)
    config = _board_settings(board_dir / "board.json", settings)
    store = config.get("store") or {}
    if publish is None and scope["publish_to"]:
        publish = dir_publisher(scope["publish_to"])
    destination = scope["publish_to"] if publish is not None else None

    on_board = {t["id"] for t in live}
    # The id a record is keyed by is the one merge_records derives (from its url).
    given = [
        _tasks.Task.from_mapping(r).as_dict()
        for r in _tasks.load_records(list(enriched))
    ]
    given = [r for r in given if r.get("id")]
    folded = [r for r in given if r["id"] in on_board]
    skipped = [r["id"] for r in given if r["id"] not in on_board]
    new_by_id = {r["id"]: r for r in folded}
    records = [
        _tasks.merge_records([t], [new_by_id[t["id"]]], briefs=(1,))[0]
        if t["id"] in new_by_id
        else t
        for t in live
    ]
    candidates = _read_json(work / CANDIDATES_FILE, default={}, kind=dict).get(
        "candidates", []
    )
    built, installed = _rebuild_board(
        work, records, candidates, scope=scope, config=config
    )
    waiting = [
        item
        for item in _read_json(work / NEW_ITEMS_FILE, default=[], kind=list)
        if not (isinstance(item, dict) and item.get("id") in new_by_id)
    ]
    _write_json(work / NEW_ITEMS_FILE, waiting)
    state = {
        **load_state(work),
        "kit_hash": installed["kit_hash"],
        "page_hash": packaged_page_hash(),  # it installed the packaged page too (#398)
        "built_digest": installed["built_digest"],
    }  # last_run / last_status stay the timer's: an enrich is not a tick
    _save_state(work, state)
    outcome: dict[str, Any] = {
        "folded": sorted(new_by_id),
        "skipped": sorted(skipped),
        "remaining": len(waiting),
        "tasks": built["tasks"],
        "published": False,
        "needs_republish": store.get("kind", "artifact") == "artifact",
    }
    _publish_board(
        work, board_dir, publish, destination, state, _board_digest(board_dir), outcome
    )
    return outcome


@_locked
def refresh_board(
    work_dir: str | Path,
    *,
    owners: Sequence[str] | None = None,
    exclude_owners: Sequence[str] | None = None,
    exclude_repos: Sequence[str] | None = None,
    searches: Sequence[str] | None = None,
    review_prs: bool | None = None,
    run_specs: str | None = None,
    run_extras: str | None = None,
    publish_to: str | None = None,
    force: bool = False,
    max_close_fraction: float = DFLT_MAX_CLOSE_FRACTION,
    publish: Callable[[Path], None] | None = None,
    gather: Callable[..., Mapping[str, Any]] = _tasks.gather,
    settings: Mapping[str, Any] | None = None,
    edges: Callable[..., Mapping[str, Any] | None] | None = None,
    read_checks: Callable[..., Mapping[str, Any]] | None = None,
    read_stale: Callable[..., Mapping[str, Any]] | None = None,
    read_stale_verify: Callable[..., Mapping[str, Any]] | None = None,
    pile: bool | None = None,
    pile_items: Callable[[], Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Rebuild ``WORK/board`` when the set of open items changed, or when the same items
    would now be built otherwise (#445). Returns what happened; ``not_compared`` in it says
    why that second question could not be answered.

    ``pile`` (a scope setting, saved like the others, off by default) also writes the
    open captures into ``WORK/board/pile.json`` on every run (#268), for the board's
    count and the Pile page beside it; a changed pile alone republishes. Turned off, an existing
    ``pile.json`` is emptied, never left with old captures. ``pile_items`` replaces the
    read (default: the pile's open items); when it fails the last file stays and
    ``pile`` in the result says why.

    The scope keywords (``owners`` to ``publish_to``) are saved into
    ``WORK/refresh.json`` when given and read from it when not (:func:`remember_scope`);
    their defaults are every kind of item and PRs awaiting review, like
    ``board-gather --all-kinds``. ``run_specs``/``run_extras`` are passed to every
    rebuild, as ``board-build`` takes them. ``force`` rebuilds even when nothing
    changed and overrides the close guard (never the incomplete-sweep one). What the
    environment sets (``OPENLOOPS_OWNERS``, ``OPENLOOPS_EXCLUDE_REPOS``) and, failing
    that, the owners the sweep resolved, are pinned into ``refresh.json`` where it has no
    value yet (:func:`pin_env_scope`).
    ``publish`` replaces the publisher built from ``publish_to`` (see
    :func:`dir_publisher`); ``gather`` replaces the sweep; ``edges`` replaces the read
    of the dependency edges (default :func:`openloops.blockers.blocked_edges`, one search
    plus one call per blocked issue), which fills each record's ``blocked_by``; ``settings`` override the
    existing ``board.json`` (and are required when there is none).

    ``status`` is ``rebuilt``, ``unchanged``, ``incomplete``, ``partial`` (rebuilt with
    additions/retitles while a mass close was refused) or ``refused`` (a mass close was
    refused and nothing else changed). Refused closes are withheld, never dropped:
    ``refused_closes`` (a count) and ``refused_close_ids`` are returned and kept in
    ``refresh.json`` until a run no longer refuses, and ``remedy`` is the command that
    applies them. A publish failure raises :class:`PublishError` after the local rebuild
    is in place.

    >>> import tempfile
    >>> item = {'id': 'a/b#1', 'url': 'https://github.com/a/b/issues/1',
    ...         'repo': 'a/b', 'title': 'Add a key', 'src': 'label:manual-task'}
    >>> sweep = lambda **kw: {'listed': True, 'candidates': [item], 'error': None}
    >>> with tempfile.TemporaryDirectory() as tmp:
    ...     first = refresh_board(tmp, gather=sweep, settings={'title': 'Mine'})
    ...     again = refresh_board(tmp, gather=sweep)
    >>> first['rebuilt'], first['added'], again['status']
    (True, 1, 'unchanged')
    """
    work = Path(work_dir).expanduser()
    board_dir = work / "board"
    tasks_path = board_dir / "tasks.json"
    scope = remember_scope(
        work,
        owners=owners,
        exclude_owners=exclude_owners,
        exclude_repos=exclude_repos,
        searches=searches,
        review_prs=review_prs,
        run_specs=run_specs,
        run_extras=run_extras,
        publish_to=publish_to,
        pile=pile,
    )
    pinned = pin_env_scope(work)
    scope = {**scope, **pinned}
    live = _live_tasks(tasks_path)
    config = _board_settings(board_dir / "board.json", settings)
    store = config.get("store") or {}
    if publish is None and scope["publish_to"]:
        publish = dir_publisher(scope["publish_to"])
    destination = scope["publish_to"] if publish is not None else None

    report = gather(
        owners=scope["owners"],
        exclude_owners=scope["exclude_owners"] or (),
        exclude_repos=scope["exclude_repos"],
        searches=list(scope["searches"]),
        review_prs=scope["review_prs"],
    )
    saturated = list(report.get("saturated") or [])
    outcome: dict[str, Any] = {
        "rebuilt": False,
        "needs_republish": False,
        "saturated": saturated,
        "refused_closes": 0,
        "refused_close_ids": [],
    }
    if not report.get("listed"):
        outcome.update(
            status="incomplete",
            reason=f"the sweep was incomplete, board left as it was: {report.get('error')}",
        )
    else:
        if scope["owners"] is None and report.get("owners"):
            # The default owners (gh alias or login), resolved by the sweep: pinned so
            # the timer, which lacks the shell's environment, sweeps the same owners.
            _save_state(work, {**load_state(work), "owners": list(report["owners"])})
        candidates = list(report["candidates"])
        if read_stale is not None:
            # #276: the current command when a comment by the person corrected the body's.
            candidates = _tasks.with_stale_commands(
                candidates,
                owners=report.get("owners") or scope["owners"] or (),
                read=read_stale,
            )
        if read_stale_verify is not None:
            candidates = _tasks.with_stale_commands(
                candidates,
                owners=report.get("owners") or scope["owners"] or (),
                read=read_stale_verify,
                field="newer_verify",
            )
        if read_checks is not None:
            # ADR-021: each manual task's last check, from the person's own comments.
            candidates = _tasks.with_checks(
                candidates,
                owners=report.get("owners") or scope["owners"] or (),
                read=read_checks,
            )
        seen_updated = load_state(work).get("seen_updated")
        records, fresh, plan = merge_refresh(
            live, candidates, saturated=saturated, seen_updated=seen_updated
        )
        remedy = f"ol board-refresh {work} --force"
        refusal = (
            None
            if force
            else _refusal(plan, len(live), max_close_fraction, remedy=remedy)
        )
        refused: tuple[str, ...] = ()
        if refusal:
            refused = plan.closed
            records, fresh, plan = merge_refresh(
                live,
                candidates,
                saturated=saturated,
                withhold_closes=True,
                seen_updated=seen_updated,
            )
        outcome.update(
            added=len(plan.added),
            closed=len(plan.closed),
            kept=len(plan.kept),
            withheld=0 if refused else len(plan.withheld),
            updated=len(plan.updated),
            reenrich=len(plan.stale),
            refused_closes=len(refused),
            refused_close_ids=list(refused),
        )
        if refused:
            outcome.update(remedy=remedy)
        _record_refusal(work, refused)
        # A moved ``updated`` alone changes no card: it asks for re-enrichment, not a rebuild.
        # The same items do when they would now be built otherwise (#398, #445).
        rebuild = bool(plan.added or plan.closed or plan.updated)
        outdated = False
        if not rebuild and not force and tasks_path.exists():
            outdated, problem = _outdated(work, live, scope=scope, config=config)
            if problem:
                outcome["not_compared"] = problem
        page_hash = packaged_page_hash()
        page_changed = load_state(work).get("page_hash") != page_hash
        rebuild = rebuild or outdated
        if not rebuild and not force and tasks_path.exists():
            seen_now = {c["id"]: c.get("updated") for c in candidates}
            if plan.stale:
                by_id = {c["id"]: c for c in candidates}
                again = [{**by_id[i], "reenrich": True} for i in plan.stale]
                new_items = _accumulated_new_items(
                    _read_json(work / NEW_ITEMS_FILE, default=[], kind=list),
                    again,
                    {r["id"] for r in records},
                )
                _write_json(work / NEW_ITEMS_FILE, new_items)
                outcome.update(
                    status="reenrich",
                    reason="no card changed; items updated on GitHub are listed for re-enrichment",
                    needs_enrichment=len(new_items),
                    new_items=str(work / NEW_ITEMS_FILE),
                )
            else:
                outcome.update(
                    status="refused" if refused else "unchanged",
                    reason=refusal or "no item opened, closed or retitled",
                )
            # Recorded on every run that does not rebuild, so a board upgraded to this
            # version starts noticing changes without waiting for a rebuild.
            state = {**load_state(work), "seen_updated": seen_now}
            if (
                "not_compared" not in outcome
            ):  # these packaged files change no card here
                state["page_hash"] = page_hash
            _save_state(work, state)
        else:
            open_ids = {r["id"] for r in records}
            by_id = {c["id"]: c for c in candidates}
            again = [{**by_id[i], "reenrich": True} for i in plan.stale]
            new_items = _accumulated_new_items(
                _read_json(work / NEW_ITEMS_FILE, default=[], kind=list),
                [*fresh, *again],
                open_ids,
            )
            _with_edges(records, edges or _blockers.blocked_edges, scope["owners"])
            work.mkdir(parents=True, exist_ok=True)
            built, installed = _rebuild_board(
                work, records, candidates, scope=scope, config=config
            )
            _save_state(
                work,
                {
                    **load_state(work),
                    "seen_updated": {c["id"]: c.get("updated") for c in candidates},
                    "kit_hash": installed["kit_hash"],
                    "page_hash": page_hash,
                    "built_digest": installed["built_digest"],
                },
            )
            _write_json(work / CANDIDATES_FILE, dict(report))
            _write_json(work / NEW_ITEMS_FILE, new_items)
            outcome.update(
                status="partial" if refused else "rebuilt",
                rebuilt=True,
                tasks=built["tasks"],
                needs_enrichment=len(new_items),
                new_items=str(work / NEW_ITEMS_FILE),
                kit=installed["kit"],
                needs_republish=store.get("kind", "artifact") == "artifact",
            )
            if outdated:
                outcome["reason"] = (
                    "the packaged page changed: rebuilt with the same items"
                    if page_changed
                    else "the same items would now be built otherwise (the run specs, "
                    "the settings, the code, or a check that is no longer recent)"
                )
            if refusal:
                outcome["reason"] = refusal

    if (board_dir / "tasks.json").exists() and (
        scope["pile"]
        or (board_dir / _board.PILE_FILE).exists()
        or load_state(work).get("pile_written")  # deleted by hand: publish it empty
    ):
        changed = _pile_step(work, board_dir, scope, pile_items, outcome)
        if changed and store.get("kind", "artifact") == "artifact":
            outcome["needs_republish"] = (
                True  # an Artifact board gets pile.json only so
            )
            if scope["pile"]:
                outcome["pile_note"] = (
                    "the pile is on, and an Artifact board has no Pile page to show it: "
                    "`ol board-refresh WORK --pile off` ends these republishes"
                )
    outcome["published"] = False
    digest = _board_digest(board_dir)
    state = {
        **load_state(work),
        "last_run": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "last_status": outcome.get("status"),
    }
    _save_state(work, state)
    _publish_board(work, board_dir, publish, destination, state, digest, outcome)
    return outcome


def refresh_pile(
    work_dir: str | Path,
    *,
    publish: Callable[[Path], None] | None = None,
    pile_items: Callable[[], Mapping[str, Any]] | None = None,
    wait: bool = True,
    timeout: float = 300,
) -> dict[str, Any]:
    """Write only ``WORK/board/pile.json`` afresh and publish that one file (#461).

    For a run every few minutes, so a capture is on the board soon after it was said: the
    open pile is read, with no sweep of the other items, no rebuild and no model. The rest
    of the published board is never touched (nor its dates: ``tasks.json``'s says when the
    board was gathered). The scope is the one :func:`refresh_board` saved, read and never
    changed here.

    ``status`` is ``changed``, ``unchanged``, ``error`` (the pile could not be read; the last
    file stays and ``pile`` says why) or ``skipped``, with a ``reason``: the pile is not on
    this board, the board was not built or not published there yet, a refresh is at work
    (``wait=False``; not known on Windows, which has no such lock), or it is an Artifact
    board, which only a session can publish: its next :func:`refresh_board` writes the pile
    and says ``needs_republish``. ``publish`` replaces the publisher of the saved
    ``publish_to``, whose every call has ``timeout`` seconds; a failed publish raises
    :class:`PublishError` and the next run retries.

    >>> import tempfile
    >>> with tempfile.TemporaryDirectory() as tmp:
    ...     refresh_pile(tmp)['reason']
    'the pile is not on this board (`ol board-refresh WORK --pile on` puts it there)'
    """
    work = Path(work_dir).expanduser()
    board_dir = work / "board"
    names = (_board.PILE_FILE,)

    def why_not(state: Mapping[str, Any]) -> str:
        if not state.get("pile"):
            return (
                "the pile is not on this board (`ol board-refresh WORK --pile on` puts "
                "it there)"
            )
        if not (board_dir / "tasks.json").exists():
            return "there is no board yet: run `ol board-refresh WORK` first"
        store = _board_settings(board_dir / "board.json", None).get("store") or {}
        if store.get("kind", "artifact") == "artifact":
            return "an Artifact board gets its pile with a full `ol board-refresh`"
        destination = state.get("publish_to")
        if destination and state.get("last_published_to") != destination:
            return (
                "the board itself is not published there yet: `ol board-refresh WORK`"
            )
        return ""

    def skipped(reason: str) -> dict[str, Any]:
        return {"status": "skipped", "reason": reason, "published": False}

    if reason := why_not(load_state(work)):  # before the lock, which makes the folder
        return skipped(reason)
    try:
        with _work_lock(work, wait=wait):
            state = load_state(work)
            if reason := why_not(state):  # it may have changed while this waited
                return skipped(reason)
            outcome: dict[str, Any] = {"published": False}
            changed = _pile_step(work, board_dir, state, pile_items, outcome)
            if publish is None and state.get("publish_to"):
                publish = dir_publisher(
                    state["publish_to"], names=names, timeout=timeout
                )
            whole = _board_digest(board_dir)  # first: a file written since is not in it
            parts = _published_parts(board_dir)
            pile = parts["last_published_pile"]
            if publish and pile and pile != state.get("last_published_pile"):
                _forget_published(work)
                try:
                    publish(board_dir)
                except Exception as exc:  # any publisher's failure, named as one
                    raise PublishError(
                        f"publishing the pile failed (the next run retries): {_why(exc)}"
                    ) from exc
                sent = {"last_published_pile": pile}
                if parts["last_published_rest"] == state.get("last_published_rest"):
                    # the whole board is there now: a full refresh sends nothing again
                    sent["last_published"] = whole
                _save_state(work, {**load_state(work), **sent})
                outcome["published"] = True
    except BlockingIOError:
        return skipped("a board refresh is at work")
    failed = str(outcome["pile"]).startswith("error")
    status = "error" if failed else "changed" if changed else "unchanged"
    return {"status": status, **outcome}
