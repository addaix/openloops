"""The triage record, copied to another machine by the pass that already runs (ADR-033).

The settings file can name one command of the owner's, ``{"triage": {"copy": ["ssh", "other",
"ol", "triage-import", "-"]}}`` (none by default). :func:`copy` starts it, at most once a day
and only when the record changed since, with every line of :func:`openloops.triage.export_rows`
on its input. One machine writes and the other reads: nothing is ever fetched back.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, MutableMapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path

from openloops.owner_command import Heard, hear, words_of
from openloops.triage import export_rows

__all__ = ["DFLT_EVERY", "DFLT_TIMEOUT", "command", "copy", "copies_store"]

#: How often the record is copied, at most.
DFLT_EVERY = timedelta(days=1)
#: Seconds the command has: it reads a whole record over a network.
DFLT_TIMEOUT = 120.0
_KEY = "last.json"


def copies_store(rootdir: str | Path | None = None) -> MutableMapping[str, str]:
    """``<data dir>/triage-copies/``: when the record was last copied, and what it held."""
    from openloops.store import AtomicTextFiles, data_dir

    return AtomicTextFiles(Path(rootdir) if rootdir else data_dir() / "triage-copies")


def command(*, path: Path | None = None) -> list[str]:
    """The words of ``triage.copy`` in the settings file, ``[]`` when it names none. A
    setting that cannot be read is a ``ValueError`` that says why."""
    from openloops.store import config_path

    path = path or config_path()
    if not path.exists():
        return []
    try:
        section = json.loads(path.read_text(encoding="utf-8")).get("triage") or {}
        return words_of(section.get("copy"), name="triage.copy")
    except (OSError, ValueError, AttributeError) as exc:
        raise ValueError(f"{path}: cannot read triage.copy ({exc})") from exc


def _is_due(
    kept: Mapping[str, str], print_: str, *, now: datetime, every: timedelta
) -> bool:
    try:
        last = json.loads(kept[_KEY])
        return last["print"] != print_ and not (
            timedelta(0) <= now - datetime.fromisoformat(last["at"]) < every
        )
    except (KeyError, ValueError, TypeError):  # never, or nobody can say
        return True


def copy(
    store: Mapping[str, str],
    *,
    words: Sequence[str],
    kept: MutableMapping[str, str],
    now: datetime | None = None,
    every: timedelta = DFLT_EVERY,
    timeout: float = DFLT_TIMEOUT,
    run: Callable[..., Heard] = hear,
) -> str:
    """Give *words* the lines of *store* when a copy is due. Returns ``"copied"``, ``""``
    when none was due, or what went wrong: a copy that failed is due again at the next pass.

    >>> from datetime import datetime, timezone
    >>> kept, now = {}, datetime(2026, 12, 1, tzinfo=timezone.utc)
    >>> given = lambda words, text, timeout: Heard()
    >>> [copy({}, words=['x'], kept=kept, now=now, run=given) for _ in range(2)]
    ['copied', '']
    """
    now = now or datetime.now(timezone.utc)
    rows, problems = export_rows(store)
    text = "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows)
    print_ = hashlib.sha256(text.encode()).hexdigest()
    if not _is_due(kept, print_, now=now, every=every):
        return ""
    if problem := run(words, text=text, timeout=timeout).problem:
        return f"the triage record was not copied: {problem}"
    kept[_KEY] = json.dumps({"at": now.isoformat(timespec="seconds"), "print": print_})
    return "; ".join(["copied", *problems])
