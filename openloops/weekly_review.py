"""The weekly review, built on a schedule and delivered (#387): one page, one notice.

:func:`deliver_review` builds the packet (:func:`openloops.needs_me.review_packet`: what
needs you, ranked, and the method's review of your reminders), then:

1. keeps it: ``<data dir>/reviews/<date>.html`` and ``.json`` (owner-only);
2. puts it on the board: ``needs-me.json`` in the board's folder, so the board's Needs me
   view shows the same rows (the board's refresh publishes it to its host);
3. publishes the page through ``publish`` (a seam: by default the command named in the
   settings file's ``review.publish``, a template with ``{path}``, e.g. a document
   publisher that prints a link; none set, nothing is published beyond the board);
4. sends one notice through the reminder runner: a reminder loop due now, "Weekly
   review: N need you", with the page's link when there is one. Marking it done is the
   review done; left open, it comes back like any reminder (#389). One per ISO week.

Nothing imports this module but the CLI and ``tools``: it writes files and, through the
reminder runner, reaches the delivery channel. :func:`render_html` is pure.
"""

from __future__ import annotations

import html
import json
import os
import re
import shlex
import subprocess
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from openloops.links import is_address
from openloops import loops as _loops
from openloops import needs_me as _nm

__all__ = [
    "DFLT_LIMIT",
    "render_html",
    "review_settings",
    "reviews_dir",
    "command_publisher",
    "deliver_review",
    "last_review",
]

#: Rows the packet's page lists (the rest are counted).
DFLT_LIMIT = 40
_URL = re.compile(r"https://[^\s\"'<>]+")


def review_settings(*, path: Path | None = None) -> dict[str, Any]:
    """The ``review`` section of the openloops settings file (``{}`` when absent).

    Keys: ``publish`` (a command template with ``{path}``), ``link`` (a page to name in
    the notice when nothing is published, such as the board's address), ``limit``.
    An unreadable file is an error, never a silent default.
    """
    from openloops.store import config_path

    path = path or config_path()
    if not path.exists():
        return {}
    try:
        section = json.loads(path.read_text(encoding="utf-8")).get("review") or {}
    except (OSError, ValueError, AttributeError) as exc:
        raise ValueError(f"{path}: cannot read the review settings ({exc})") from exc
    if not isinstance(section, Mapping):
        raise ValueError(f"{path}: 'review' must be an object")
    return dict(section)


def reviews_dir() -> Path:
    """Where packets are kept: ``reviews/`` beside the digests and loops."""
    from openloops.store import data_dir

    return Path(data_dir()) / "reviews"


def command_publisher(
    template: str, *, timeout: float = 120
) -> Callable[[Path], str | None]:
    """A publisher that runs ``template`` (``{path}`` replaced, quoted) and returns the
    first ``https://`` link it prints, or ``None``. A non-zero exit raises."""
    if "{path}" not in template:
        raise ValueError("review.publish needs {path} where the page goes")

    def publish(path: Path) -> str | None:
        argv = [part.replace("{path}", str(path)) for part in shlex.split(template)]
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        if done.returncode != 0:
            tail = (done.stderr or done.stdout).strip().splitlines()[-1:] or [""]
            raise RuntimeError(f"{argv[0]} exited {done.returncode}: {tail[0][:200]}")
        found = _URL.search(done.stdout)
        return found.group(0).rstrip(".,)") if found else None

    return publish


# -- the page (pure) ------------------------------------------------------------------

_CSS = """
:root{color-scheme:light dark;--bg:#fbfbfb;--fg:#18181b;--muted:#5f5f6b;--line:#e4e4e7;--accent:#5b5bd6;--hi:#b42318;--card:#fff}
@media (prefers-color-scheme:dark){:root{--bg:#111113;--fg:#ececef;--muted:#a1a1aa;--line:#2e2e33;--accent:#9e9eff;--hi:#ff8a80;--card:#18181b}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.45 system-ui,-apple-system,sans-serif}
main{max-width:720px;margin:0 auto;padding:16px}
h1{font-size:22px;margin:4px 0 2px}h2{font-size:17px;margin:22px 0 6px;display:flex;gap:8px;align-items:baseline}
h2 .n{color:var(--muted);font-weight:400;font-size:15px}
.sub{color:var(--muted);font-size:14px;margin:0 0 10px}
.warn{border:1px solid var(--hi);color:var(--hi);border-radius:7px;padding:8px 10px;font-size:14px;margin:10px 0}
ol{list-style:none;margin:0;padding:0}
li{background:var(--card);border:1px solid var(--line);border-radius:7px;padding:10px 12px;margin:0 0 8px}
li .t{font-weight:600;overflow-wrap:anywhere}li .t a{color:inherit}
li .w{color:var(--muted);font-size:14px;margin-top:2px;overflow-wrap:anywhere}
li .r{font:13px ui-monospace,monospace;color:var(--muted);margin-top:4px;overflow-wrap:anywhere}
li.high{border-left:3px solid var(--hi)}
.more{color:var(--muted);font-size:14px;margin:4px 0 0}
footer{color:var(--muted);font-size:13px;margin:28px 0 8px}
"""

_SECTION_NAMES = {
    "in": "In: clarify each",
    "proposals": "Proposals: accept, change or drop",
    "overdue": "Overdue",
    "fired": "Came back, still open",
    "coming_up": "Coming up this week",
    "waiting_to_chase": "Waiting For: chase",
    "stalled_projects": "Projects with no next action",
    "someday": "Someday/Maybe: keep or drop",
    "looks": "The approval page raises its voice too often",
}


def _e(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def _item(row: Mapping[str, Any]) -> str:
    title = _e(row.get("title"))
    url = row.get("url")
    if url and str(url).startswith("https://"):
        title = f'<a href="{_e(url)}">{title}</a>'
    ref = _e(row.get("ref") or row.get("id"))
    act = f" · {_e(row['act'])}" if row.get("act") else ""
    cls = ' class="high"' if row.get("severity") == "high" else ""
    return (
        f"<li{cls}><div class=t>{title}</div><div class=w>{_e(row.get('why'))}</div>"
        f"<div class=r>{ref}{act}</div></li>"
    )


def render_html(packet: Mapping[str, Any], *, limit: int = DFLT_LIMIT) -> str:
    """One script-free page for a packet (or a bare :func:`openloops.needs_me.needs_me`
    result): the ranked rows by tier, then the reminders' review sections. Every value
    is escaped; the page loads nothing (CSP ``default-src 'none'``)."""
    needs = packet.get("needs_me", packet)
    at = needs.get("at") or packet.get("at") or ""
    day = at[:10]
    parts = [
        "<!doctype html><html lang=en><meta charset=utf-8>",
        "<meta name=viewport content='width=device-width,initial-scale=1'>",
        "<meta http-equiv=Content-Security-Policy content=\"default-src 'none'; style-src 'unsafe-inline'\">",
        f"<title>Weekly review {_e(day)}</title><style>{_CSS}</style><main>",
        f"<h1>Weekly review</h1><p class=sub>{_e(day)} · {needs.get('total', 0)} need you"
        f" · the {min(limit, needs.get('total', 0))} most pressing are listed</p>",
    ]
    failed = [
        f"{_e(name)}: {_e(src.get('error'))}"
        for name, src in (needs.get("sources") or {}).items()
        if not src.get("ok") and not src.get("missing")
    ]
    if failed:
        parts.append(
            "<p class=warn>Some sources could not be read, so this list is short of them: "
            + "; ".join(failed)
            + "</p>"
        )
    rows = list(needs.get("rows") or [])[:limit]
    counts = needs.get("counts") or {}
    labels = needs.get("labels") or _nm.TIER_LABELS
    tier = None
    for row in rows:
        if row.get("tier") != tier:
            if tier is not None:
                parts.append("</ol>")
            tier = row.get("tier")
            parts.append(
                f"<h2>{_e(labels.get(tier, tier))} <span class=n>{counts.get(tier, 0)}</span></h2><ol>"
            )
        parts.append(_item(row))
    if tier is not None:
        parts.append("</ol>")
    rest = needs.get("total", 0) - len(rows)
    if rest > 0:
        parts.append(
            f"<p class=more>… and {rest} more on the board's Needs me view.</p>"
        )
    for said in (_nm.settled_text(needs), needs.get("settled_note")):
        if said:
            parts.append(f"<p class=more>{_e(said)}.</p>")
    review = packet.get("review") or {}
    shown = [s for s in review.get("sections") or [] if s.get("rows")]
    if shown:
        parts.append("<h2>Your reminders, reviewed</h2>")
        for section in shown:
            name = _SECTION_NAMES.get(section["name"], section["name"])
            parts.append(
                f"<h2>{_e(name)} <span class=n>{len(section['rows'])}</span></h2><ol>"
            )
            parts.extend(_item({**r, "ref": r.get("id")}) for r in section["rows"])
            parts.append("</ol>")
    parts.append(
        "<footer>Built by openloops. Mark the review's reminder done when you have been"
        " through it.</footer></main></html>"
    )
    return "".join(parts)


# -- delivery (I/O) -------------------------------------------------------------------


def _write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.chmod(0o600)
    os.replace(tmp, path)


def _week_key(now: datetime) -> str:
    year, week, _ = _loops.to_utc(now).isocalendar()
    return f"openloops-weekly-review-{year}-W{week:02d}"


def deliver_review(
    *,
    packet: Mapping[str, Any] | None = None,
    board_dir: str | Path | None = None,
    out_dir: str | Path | None = None,
    publish: Callable[[Path], str | None] | None = None,
    notify: Callable[..., Mapping[str, Any]] | None = None,
    settings: Mapping[str, Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build, keep, put on the board, publish and announce the weekly review.

    Each seam has a working default: ``packet`` (:func:`openloops.needs_me.review_packet`),
    ``board_dir`` (the board's folder, when it exists), ``out_dir`` (:func:`reviews_dir`),
    ``publish`` (the settings' ``review.publish`` command, else none), ``notify``
    (:func:`openloops.remind.remind`, a reminder due now, keyed by the ISO week so a
    second run in the same week sends nothing new), ``settings``
    (:func:`review_settings`). A failed publish is reported and the notice still goes,
    naming the board instead. Returns what was done, for a scheduler's log.
    """
    now = _loops.to_utc(now or datetime.now(timezone.utc))
    settings = review_settings() if settings is None else dict(settings)
    limit = int(settings.get("limit") or DFLT_LIMIT)
    packet = dict(packet) if packet is not None else _nm.review_packet(now=now)
    if "needs_me" not in packet:  # a bare needs_me() result
        packet = _nm.review_packet(needs=packet, review={"sections": []}, now=now)
    # Everything below leaves the machine (the page is published, the board is served):
    # scrubbed once, a row holding a credential held back.
    packet = _nm.scrubbed(packet)
    page = render_html(packet, limit=limit)
    day = _loops.iso(now)[:10]
    out = Path(out_dir).expanduser() if out_dir else reviews_dir()
    page_path = out / f"{day}.html"
    _write_private(page_path, page)
    _write_private(
        out / f"{day}.json", json.dumps(packet, indent=1, default=str) + "\n"
    )
    result: dict[str, Any] = {
        "at": _loops.iso(now),
        "total": packet["needs_me"].get("total", 0),
        "page": str(page_path),
        "board": None,
        "link": None,
        "published": False,
        "notice": None,
        "errors": [],
    }
    board = Path(board_dir).expanduser() if board_dir else _nm.board_work() / "board"
    if board_dir or board.is_dir():  # the default board only when there is one
        _nm.write_board(board, packet)
        result["board"] = str(board / _nm.NEEDS_ME_FILE)
    if notify is None:
        from openloops import remind as _remind

        notify = _remind.remind
        sent = _remind._by_key(_remind.loops_store(), _week_key(now))
    else:
        sent = None
    if publish is None and settings.get("publish"):
        publish = command_publisher(str(settings["publish"]))
    if (
        sent is not None
    ):  # this week's review went out: kept and on the board, not re-sent
        result["notice"] = {"replayed": True, "id": sent.id, "key": _week_key(now)}
        return result
    if publish is not None:
        try:
            result["link"] = publish(page_path)
            result["published"] = True
        except Exception as exc:  # reported; the notice still goes
            result["errors"].append(f"publish: {exc}")
    link = result["link"] or settings.get("link")
    urgent = (packet["needs_me"].get("counts") or {}).get("escalated", 0)
    title = (
        "Weekly review: "
        + (f"{urgent} urgent, " if urgent else "")
        + f"{result['total']} need you"
    )  # the link rides as the notice's url, never in a title a public relay shows
    try:
        made = notify(
            title,
            in_="1m",
            reveal=True,
            by="openloops-weekly-review",
            source={
                "kind": "weekly-review",
                "ref": _week_key(now),
                **({"url": link} if link else {}),
            },
            idempotency_key=_week_key(now),
            now=now,
            # one page, replaced each week: its address keeps the day of the first one
            **({"links": [f"The newest review={link}"]} if is_address(link) else {}),
        )
        result["notice"] = {
            k: made.get(k) for k in ("id", "replayed", "echo") if k in made
        }
    except ValueError as exc:
        if "already used" in str(exc):  # this week's notice went out already
            result["notice"] = {"replayed": True, "key": _week_key(now)}
        else:
            result["errors"].append(f"notice: {exc}")
    except Exception as exc:
        result["errors"].append(f"notice: {exc}")
    return result


def last_review(*, out_dir: str | Path | None = None) -> str | None:
    """The date of the last packet kept (``YYYY-MM-DD``), or ``None``."""
    out = Path(out_dir).expanduser() if out_dir else reviews_dir()
    days = sorted(p.stem for p in out.glob("????-??-??.html")) if out.is_dir() else []
    return days[-1] if days else None
