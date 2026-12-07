"""A run plan as a readable page: ``ol runbook-issue --page`` (#254).

:func:`plan_page` turns the plan row ``ol runbook-issue`` prints (one issue, or a batch)
into one self-contained HTML page with the same facts: each step's command, its level,
the reviewer's changes, where and undo, its reasons, the check, what stays open, the
steps that need a named yes, the plan's hash. It is pure, like
:mod:`openloops.session_page`.

The page **can run nothing and fetch nothing**: every text an issue wrote is escaped, it
holds no script, form or control, and its Content-Security-Policy is ``default-src
'none'``, so the browser itself refuses a script or a request even if escaping failed.
The yes is still typed in the terminal, which asks for the same 12 characters of hash the
page shows. (Approving from the page needs a local server: addaix/openloops#254, option C,
waits for the owner's decision.)

:func:`write_plan_page` writes it where only its owner reads it (mode 0600, under
:data:`DFLT_PAGES_DIR`): a plan is private data, the commands of private issues.
:func:`can_open_browser` says whether a browser can show it here (not over SSH, not on a
Linux box with no display), and :func:`show_plan_page` writes it and opens it or says
where it is.

    >>> row = {'issue': 'o/r#1', 'title': 'Publish', 'plan': 'o-r-1', 'hash': 'ab' * 32,
    ...        'reviewed': True, 'closes': True, 'keep_open': '', 'discuss': [],
    ...        'steps': [{'id': 's1', 'level': 'show', 'interactive': False,
    ...                   'command': 'make <all>', 'check': 'test -f x',
    ...                   'floor_reasons': ['builds'], 'review': {}}]}
    >>> html = plan_page(row)
    >>> 'make &lt;all&gt;' in html and 'abababababab' in html and '<script' not in html
    True
"""

from __future__ import annotations

import html as _html
import os
import sys
import webbrowser
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

__all__ = ["plan_page", "write_plan_page", "can_open_browser", "show_plan_page"]

#: Where plan pages are written: openloops' own data folder, never a shared one.
DFLT_PAGES_DIR = Path("~/.local/share/openloops/plan-pages").expanduser()
#: How many characters of the plan's hash the page and the terminal show.
HASH_SHOWN = 12
#: What each level means, said in words beside its colour.
LEVEL_WORDS = {
    "run": "runs unattended",
    "show": "shown, then run",
    "discuss": "needs your named yes",
    "refuse": "refused: will not run",
}
#: The reviewer's fields shown for a step, in this order.
REVIEW_FIELDS = ("changes", "where", "undo")
#: How many of a step's reasons are shown (the terminal shows three too).
REASONS_SHOWN = 3

_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
)

_CSS = """
:root{--bg:#fbfbfb;--fg:#18181b;--card:#fff;--muted:#f1f1f3;--muted-fg:#5f5f69;
--border:#e4e4e8;--brand:#5b5bd6;--run:#1f7a4d;--show:#4b4bc4;--discuss:#a14a07;
--refuse:#c4282e;--radius:7px;--shadow:0 1px 2px rgb(0 0 0/.05);
--sans:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
--mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace}
@media (prefers-color-scheme:dark){:root{--bg:#0e0e10;--fg:#ededf0;--card:#151518;
--muted:#1e1e23;--muted-fg:#a3a3ae;--border:#27272d;--brand:#8c8cf2;--run:#4cc38a;
--show:#9d9df5;--discuss:#f0a050;--refuse:#ff7a80}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 var(--sans)}
main{max-width:80ch;margin:0 auto;padding:20px 16px 48px}
@media (min-width:1200px){main{max-width:960px}}
header{margin-bottom:16px}
h1{font-size:1.35rem;font-weight:600;letter-spacing:-.011em;margin:0 0 4px}
h2{font-size:1.05rem;font-weight:600;margin:24px 0 8px}
.ref{color:var(--muted-fg);font-family:var(--mono);font-size:.9rem}
.hash{font-family:var(--mono);font-size:1.5rem;font-weight:600;letter-spacing:.04em}
.meta{color:var(--muted-fg);font-size:.9rem}
.note{border-left:3px solid var(--discuss);padding:8px 12px;margin:12px 0;
background:var(--card);border-radius:0 var(--radius) var(--radius) 0}
.note.plain{border-left-color:var(--border)}
.step{background:var(--card);border:1px solid var(--border);border-radius:var(--radius);
box-shadow:var(--shadow);padding:12px 14px;margin:10px 0}
.step-head{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}
.sid{font-family:var(--mono);font-weight:600}
.level{font-weight:600;font-size:.9rem}
.level.run{color:var(--run)}.level.show{color:var(--show)}
.level.discuss{color:var(--discuss)}.level.refuse{color:var(--refuse)}
.hands{color:var(--muted-fg);font-size:.9rem}
pre{background:var(--muted);border-radius:var(--radius);padding:10px 12px;margin:8px 0;
font:14px/1.45 var(--mono);white-space:pre-wrap;overflow-wrap:anywhere}
dl{display:grid;grid-template-columns:max-content 1fr;gap:2px 12px;margin:6px 0;
font-size:.95rem}
dt{color:var(--muted-fg)}dd{margin:0}
ul{margin:6px 0;padding-left:20px;font-size:.95rem}
.check code{font-family:var(--mono);font-size:.9rem}
footer{margin-top:32px;color:var(--muted-fg);font-size:.9rem;
border-top:1px solid var(--border);padding-top:12px}
"""


def _e(text: Any) -> str:
    return _html.escape(str(text or ""), quote=True)


def _step(step: Mapping[str, Any]) -> str:
    level = str(step.get("level") or "")
    hands = (
        '<span class="hands">at your terminal</span>' if step.get("interactive") else ""
    )
    review = step.get("review") or {}
    fields = "".join(
        f"<dt>{key}</dt><dd>{_e(review[key])}</dd>"
        for key in REVIEW_FIELDS
        if review.get(key)
    )
    reasons = (review.get("reasons") or step.get("floor_reasons") or [])[:REASONS_SHOWN]
    return (
        '<section class="step"><div class="step-head">'
        f'<span class="sid">{_e(step.get("id"))}</span>'
        f'<span class="level {_e(level)}">{_e(level)}: {_e(LEVEL_WORDS.get(level, ""))}</span>'
        f"{hands}</div>"
        f"<pre>{_e(step.get('command'))}</pre>"
        + (f"<dl>{fields}</dl>" if fields else "")
        + (
            "<ul>" + "".join(f"<li>{_e(r)}</li>" for r in reasons) + "</ul>"
            if reasons
            else ""
        )
        + "</section>"
    )


def _check(check: str) -> str:
    if not check:
        return '<p class="check meta">No check: nothing proves the task done.</p>'
    return f'<p class="check">Check, run first and after: <code>{_e(check)}</code></p>'


def _discuss(row: Mapping[str, Any]) -> str:
    names = ", ".join(row.get("discuss") or ())
    if not names:
        return ""
    return (
        f'<p class="note">{_e(names)} cannot be undone or reach beyond your own machine: '
        "your yes in the terminal covers them by name (a named yes).</p>"
    )


def _header(row: Mapping[str, Any], *, title: str, ref: str) -> str:
    reviewed = (
        "reviewed by the independent reviewer"
        if row.get("reviewed")
        else "NOT reviewed: the deterministic floor alone"
    )
    return (
        f'<header><div class="ref">{_e(ref)}</div><h1>{_e(title)}</h1>'
        f'<div class="meta">plan {_e(row.get("plan"))}, {_e(reviewed)}</div>'
        f'<div class="hash" title="the hash the terminal asks about">'
        f"{_e(str(row.get('hash') or '')[:HASH_SHOWN])}</div></header>"
    )


def _single(row: Mapping[str, Any]) -> str:
    steps = list(row.get("steps") or ())
    keep_open = (
        f'<p class="note plain">{_e(row.get("keep_open"))}</p>'
        if not row.get("closes") and row.get("keep_open")
        else ""
    )
    return (
        _header(row, title=row.get("title") or "", ref=row.get("issue") or "")
        + _discuss(row)
        + "".join(_step(s) for s in steps)
        + _check(steps[-1].get("check", "") if steps else "")
        + keep_open
    )


def _batch(row: Mapping[str, Any]) -> str:
    by_id = {s["id"]: s for s in row.get("steps") or ()}
    issues: Sequence[Mapping[str, Any]] = row.get("issues") or ()
    parts = [
        _header(row, title=f"{len(issues)} issue(s) in one plan", ref="batch"),
        _discuss(row),
    ]
    for item in issues:
        state = (
            " (already done: its check passes)"
            if item.get("already_done")
            else ("" if item.get("closes") else f" ({item.get('keep_open', '')})")
        )
        parts.append(
            f"<h2>{_e(item.get('issue'))}: {_e(item.get('title'))}{_e(state)}</h2>"
        )
        parts += [_step(by_id[sid]) for sid in item.get("steps") or () if sid in by_id]
        parts.append(_check(item.get("check") or ""))
    loose = [s for s in row.get("steps") or () if not s.get("issue")]
    if loose:
        parts.append("<h2>No issue (runs, reports, closes nothing)</h2>")
        parts += [_step(s) for s in loose]
    skipped = row.get("skipped") or ()
    if skipped:
        parts.append("<h2>Skipped</h2><ul>")
        parts += [f"<li>{_e(i.get('issue'))}: {_e(i.get('why'))}</li>" for i in skipped]
        parts.append("</ul>")
    if row.get("truncated"):
        parts.append(
            '<p class="note plain">The list of manual tasks was cut short: run it again for the rest.</p>'
        )
    return "".join(parts)


def plan_page(row: Mapping[str, Any]) -> str:
    """The plan *row* of ``ol runbook-issue`` (one issue, or a batch with ``issues``) as
    one script-free HTML page. Pure."""
    title = f"Plan {row.get('plan', '')}"
    body = _batch(row) if "issues" in row else _single(row)
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        f'<meta http-equiv="Content-Security-Policy" content="{_CSP}">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="referrer" content="no-referrer">'
        f"<title>{_e(title)}</title><style>{_CSS}</style></head><body><main>"
        f"{body}<footer>Nothing on this page can run anything. To run this plan, type "
        "<b>yes</b> in the terminal that opened it, which asks about the hash above."
        "</footer></main></body></html>"
    )


def write_plan_page(
    row: Mapping[str, Any], *, directory: Path | str | None = None
) -> Path:
    """Write :func:`plan_page` of *row* to ``DIRECTORY/<plan>.html``, readable by its owner
    alone (0600), replacing an earlier page of the same plan. Returns its path."""
    folder = Path(directory or DFLT_PAGES_DIR).expanduser()
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    name = "".join(c if c.isalnum() or c in "-_." else "-" for c in str(row["plan"]))
    path = folder / f"{name}.html"
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)  # never through a link planted in its place
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write(plan_page(row))
    os.chmod(path, 0o600)  # an older page may have been made with other bits
    return path


def can_open_browser(
    *, environ: Mapping[str, str] | None = None, platform: str | None = None
) -> bool:
    """Can a browser here show a page to the person at this terminal? Not over SSH (the
    browser would open on the far machine), not on Linux without a display."""
    env = os.environ if environ is None else environ
    if env.get("SSH_CONNECTION") or env.get("SSH_TTY"):
        return False
    if (platform or sys.platform).startswith("linux"):
        return bool(env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"))
    return True


def _open(uri: str) -> bool:
    try:
        return bool(webbrowser.open(uri))
    except webbrowser.Error:
        return False


def show_plan_page(
    row: Mapping[str, Any], *, directory: Path | str | None = None
) -> tuple[Path, bool]:
    """Write the plan's page and open it in the browser where one can show it. Returns
    the path and whether a browser was asked to open it."""
    path = write_plan_page(row, directory=directory or DFLT_PAGES_DIR)
    opened = can_open_browser() and _open(path.as_uri())
    return path, opened
