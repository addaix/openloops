"""A run plan as a readable page: ``ol runbook-issue --page`` (#254).

:func:`plan_page` turns the plan row ``ol runbook-issue`` prints (one issue, or a batch)
into one self-contained HTML page with the same facts: each step's command, its level,
the reviewer's changes, where and undo, its reasons, the check, what stays open, the
steps that need a named yes, the plan's hash. It is pure, like
:mod:`openloops.session_page`.

The page **can run nothing and fetch nothing**: every text an issue wrote is escaped, it
holds no script, form or control, and its Content-Security-Policy is ``default-src
'none'``, so the browser itself refuses a script or a request even if escaping failed.
Every text is also passed through :func:`openloops.runbook.visible`, so a bidi override
or a terminal escape in a command shows as ``⟨U+202E⟩`` instead of reordering what is
read; the terminal shows the same text. The yes is still typed in the terminal, whose
question names the plan and the same 12 characters of hash the page shows. (The page
with Approve and Decline is :mod:`openloops.plan_approval`'s; :func:`ended_page` is what
its file turns into once its question is over.)

:func:`write_plan_page` writes it where only its owner reads it (mode 0600, under
:data:`DFLT_PAGES_DIR`, one file per plan version; POSIX permissions: on Windows the
folder's own access rules apply): a plan is private data, the commands of private
issues, and the page never leaves the machine.
:func:`can_open_browser` says whether a browser can show it here (not over SSH, not on a
Linux box with no display, not in a tmux attached over SSH), and :func:`show_plan_page`
writes it and opens it or says where it is.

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
import subprocess
import sys
import webbrowser
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from openloops.leave_out import MAX_REASON, PROMPT_HEAD, task_prompt, tasks_of
from openloops.obligations import ONE_BY_ONE
from openloops.runbook import visible
from openloops.stake_cues import (
    cue_banner,
    cue_chips,
    cue_css,
    cue_mark,
    gesture_asks,
    gesture_phrase,
    phrase_pattern,
)
from openloops.stakes import read_plan, read_step

__all__ = [
    "plan_page",
    "ended_page",
    "write_plan_page",
    "can_open_browser",
    "show_plan_page",
]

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
--border:#e4e4e8;--brand:#5b5bd6;--radius:7px;--shadow:0 1px 2px rgb(0 0 0/.05);
--sans:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
--mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace}
@media (prefers-color-scheme:dark){:root{--bg:#0e0e10;--fg:#ededf0;--card:#151518;
--muted:#1e1e23;--muted-fg:#a3a3ae;--border:#27272d;--brand:#8c8cf2}}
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
.note{border-left:3px solid var(--muted-fg);padding:8px 12px;margin:12px 0;
background:var(--card);border-radius:0 var(--radius) var(--radius) 0}
.note.plain{border-left-color:var(--border)}
.step{background:var(--card);border:1px solid var(--border);border-radius:var(--radius);
box-shadow:var(--shadow);padding:12px 14px;margin:10px 0}
.step-head{display:flex;gap:2px 10px;align-items:center;flex-wrap:wrap}
.sid{font-family:var(--mono);font-weight:600}
.level{font-weight:600;font-size:.9rem}
.level{color:var(--muted-fg)}
.step.cue-careful{border-left:6px solid var(--cue-edge)}
.step.cue-grave{border:3px solid var(--cue-edge)}
.step .cue-look{color:var(--cue-ink);font-weight:700;display:inline-flex;gap:5px;align-items:center}
body.cue-grave,body.cue-grave form.answer{background:var(--cue-tint)}
:root{--cue-text:var(--fg)}
body.cue-grave h1{font-weight:800}
.plan-cue{margin:0 0 16px}.plan-cue:has(>.cue-calm){margin:-6px 0 12px}
form.answer .cue-banner{flex:1 1 100%}
form.answer .cue-banner>.cue-icon{width:28px;height:28px}
form.answer .cue-grave.cue-banner{padding:12px 14px;font-size:1rem}
form.answer .cue-grave.cue-banner .cue-word{font-size:1.15rem}
form.answer .gesture{flex:1 1 100%}
form.answer .gesture input{font:600 1rem var(--mono);min-height:44px;padding:0 12px;width:100%;
max-width:26ch;display:block;margin-top:6px;background:var(--card);color:var(--fg);
border:2px solid var(--fg);border-radius:var(--radius)}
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
form.answer{display:flex;gap:10px;align-items:center;
flex-wrap:wrap;background:var(--bg);border-top:1px solid var(--border);
padding:12px 0;margin-top:16px}
form.answer .ask{flex:1 1 220px;font-size:.95rem}
form.answer .buttons{display:flex;gap:10px;margin-left:auto}
form.answer button{font:600 1rem var(--sans);min-height:44px;padding:0 18px;
border-radius:var(--radius);border:1px solid var(--border);cursor:pointer}
form.answer button.approve{background:var(--brand);color:#fff;border-color:var(--brand)}
@media (prefers-color-scheme:dark){form.answer button.approve{color:#0e0e10}}
form.answer button.decline{background:var(--card);color:var(--fg)}
form.answer button[aria-busy]{opacity:.6}
[hidden]{display:none!important}
form.answer .cue-grave~.buttons button.approve{background:transparent;color:var(--fg);
border:2px solid var(--fg)}
form.answer .cue-grave~.buttons button.decline{background:var(--fg);color:var(--bg)}
.task-head{display:flex;gap:4px 14px;align-items:center;flex-wrap:wrap;margin:28px 0 8px}
.task-head h2{margin:0;flex:1 1 260px;overflow-wrap:anywhere}
label.pick{display:inline-flex;gap:10px;align-items:center;min-height:44px;padding:0 14px;
border:1px solid var(--border);border-radius:var(--radius);cursor:pointer;font-size:.95rem}
label.pick input{width:20px;height:20px;margin:0;accent-color:var(--fg)}
label.pick:has(input:checked){border-color:var(--fg);font-weight:600}
details.prompt{margin:8px 0;font-size:.95rem}
details.prompt summary{cursor:pointer;color:var(--muted-fg);text-decoration:underline;text-underline-offset:3px;min-height:44px;display:flex;align-items:center}
details.prompt pre{-webkit-user-select:all;user-select:all}
form.answer .some{flex:1 1 100%;display:flex;gap:10px;align-items:end;flex-wrap:wrap}
form.answer .some label{flex:1 1 240px;font-size:.95rem}
form.answer .some input{font:1rem var(--sans);min-height:44px;padding:0 12px;width:100%;display:block;
margin-top:6px;background:var(--card);color:var(--fg);border:1px solid var(--border);
border-radius:var(--radius);box-sizing:border-box}
form.answer .some button{background:var(--card);color:var(--fg)}
form.answer button.rest{border:2px solid var(--fg)}
form.answer button:disabled{opacity:.45;cursor:default}
button:focus-visible,input:focus-visible{outline:2px solid var(--brand);outline-offset:2px}
"""


class Answer(tuple):
    """``(approved, surface)``, the answer to a plan, and what it leaves out of a batch:
    ``leave`` (the tasks, as they were named) and ``reason``. Approved with something left
    out is a yes to the rest alone.

    >>> approved, surface = Answer(True, "page", leave=["i2"])
    >>> approved, surface, Answer(True, "page") == (True, "page")
    (True, 'page', True)
    """

    leave: tuple[str, ...]
    reason: str

    def __new__(cls, approved: bool, surface: str, *, leave=(), reason: str = ""):
        made = super().__new__(cls, (approved, surface))
        made.leave, made.reason = tuple(leave), reason
        return made


def _e(text: Any) -> str:
    return _html.escape(visible(str(text or "")), quote=True)


def _look(read: Mapping[str, Any]) -> str:
    """The look's icon and words in a step's heading; nothing for an everyday step."""
    return "" if read["look"] == "calm" else cue_mark(read["look"])


def _step(step: Mapping[str, Any]) -> str:
    read = read_step(step)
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
        f'<section class="step cue-{read["look"]}"><div class="step-head">'
        f'<span class="sid">{_e(step.get("id"))}</span>{_look(read)}'
        f'<span class="level {_e(level)}">{_e(level)}: {_e(LEVEL_WORDS.get(level, ""))}</span>'
        f"{hands}</div>{cue_chips(read)}"
        + "".join(
            f'<p class="note plain">{_e(step[key])}</p>'
            for key in ("ran_before", "goes_on")
            if step.get(key)
        )
        + f"<pre>{_e(step.get('command'))}</pre>"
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
    kind = "note" if len(row["steps"]) > 1 else "meta"  # one step says it itself
    return f'<p class="{kind}">Your yes here is the named yes for {_e(names)}.</p>'


def _header(row: Mapping[str, Any], *, title: str, ref: str) -> str:
    reviewed = (
        "reviewed by the independent reviewer"
        if row.get("reviewed")
        else "NOT reviewed: the deterministic floor alone"
    )
    counts = _counts(row)
    return (
        f'<header><div class="ref">{_e(ref)}</div><h1>{_e(title)}</h1>'
        f'<div class="meta">plan {_e(row.get("plan"))}, {_e(reviewed)}; '
        f"{_e(counts)}</div>"
        f'<div class="hash" title="the hash the terminal names in its question">'
        f"{_e(str(row.get('hash') or '')[:HASH_SHOWN])}</div></header>"
    )


def _counts(row: Mapping[str, Any]) -> str:
    """``2 step(s): 1 show, 1 discuss``: how many steps, by level."""
    steps = list(row.get("steps") or ())
    counts = ", ".join(
        f"{n} {lv}"
        for lv in LEVEL_WORDS
        if (n := sum(1 for s in steps if s.get("level") == lv))
    )
    return f"{len(steps)} step(s)" + (f": {counts}" if counts else "")


def _note(row: Mapping[str, Any]) -> str:
    return f'<p class="note plain">{_e(row["note"])}</p>' if row.get("note") else ""


def _single(row: Mapping[str, Any]) -> str:
    steps = list(row.get("steps") or ())
    done = (
        '<p class="note plain">Its check already passes: the issue is closed and '
        "nothing runs.</p>"
        if row.get("already_done")
        else ""
    )
    keep_open = (
        f'<p class="note plain">{_e(row.get("keep_open"))}</p>'
        if not row.get("closes") and row.get("keep_open")
        else ""
    )
    return (
        _top(row, title=row.get("title") or "", ref=row.get("issue") or "")
        + (f'<p class="ref">{_e(row["count"])}</p>' if row.get("count") else "")
        + done
        + _note(row)
        + _discuss(row)
        + "".join(_step(s) for s in steps)
        + _check(steps[-1].get("check", "") if steps else "")
        + keep_open
    )


def _pick(key: str) -> str:
    # dead until the page's script is there: in some browsers Return on a box sends the form
    return (
        f'<label class="pick"><input type="checkbox" name="out" value="{_e(key)}" '
        'form="answer" autocomplete="off" disabled>Leave out</label>'
    )


def _prompt(task: Mapping[str, Any]) -> str:
    """The prompt to hand an agent about *task*, to copy by hand; a tap selects it all."""
    return (
        '<details class="prompt"><summary>Not sure? A prompt to ask an agent about it'
        f'</summary><pre><span class="head">{_e(PROMPT_HEAD)}</span>\n\n'
        f'<span class="task">{_e(task_prompt(task))}</span></pre></details>'
    )


def _can_leave_out(row: Mapping[str, Any]) -> bool:
    return "issues" in row and len(tasks_of(row)) > 1


def _batch(row: Mapping[str, Any], *, live: bool = False) -> str:
    by_id = {s["id"]: s for s in row.get("steps") or ()}
    tasks = {t["task"]: t for t in tasks_of(row)}
    pick = (lambda t: _pick(t["key"])) if live and _can_leave_out(row) else lambda t: ""
    issues: Sequence[Mapping[str, Any]] = row.get("issues") or ()
    parts = [
        _top(row, title=f"{len(issues)} issue(s) in one plan", ref="batch"),
        _note(row),
        _discuss(row),
    ]
    for item in issues:
        state = (
            " (already done: its check passes)"
            if item.get("already_done")
            else ("" if item.get("closes") else f" ({item.get('keep_open', '')})")
        )
        task = tasks[item["issue"]]
        parts.append(
            f'<div class="task-head"><h2>{_e(item.get("issue"))}: '
            f"{_e(item.get('title'))}{_e(state)}</h2>{pick(task)}</div>"
        )
        if item.get("left_before"):
            parts.append(f'<p class="note plain">{_e(item["left_before"])}</p>')
        parts += [
            _step(by_id[sid]) for sid in item.get("steps") or ()
        ]  # never hide one
        parts.append(_check(item.get("check") or ""))
        parts.append(_prompt(task))
    loose = [s for s in row.get("steps") or () if not s.get("issue")]
    if loose:
        parts.append("<h2>No issue (runs, reports, closes nothing)</h2>")
        for step in loose:
            task = tasks[step["command"]]
            parts += [_step(step), pick(task), _prompt(task)]
    skipped = row.get("skipped") or ()
    if skipped:
        parts.append("<h2>Skipped</h2><ul>")
        parts += [f"<li>{_e(i.get('issue'))}: {_e(i.get('why'))}</li>" for i in skipped]
        parts.append("</ul>")
        if row.get("alone_line"):
            parts.append(
                f'<p class="note plain">{_e(ONE_BY_ONE)}</p>'
                f"<pre>{_e(row['alone_line'])}</pre>"
            )
    if row.get("truncated"):
        parts.append(
            '<p class="note plain">The list of manual tasks was cut short: run it again for the rest.</p>'
        )
    return "".join(parts)


def _top(row: Mapping[str, Any], *, title: str, ref: str) -> str:
    """The header and what is at stake in the whole plan. The gravest look comes before
    the title: that page must not start like every other one."""
    plan = read_plan(row.get("steps") or ())
    cue = f'<div class="plan-cue">{cue_banner(plan)}</div>'
    header = _header(row, title=title, ref=ref)
    return cue + header if plan["look"] == "grave" else header + cue


def _changes(row: Mapping[str, Any]) -> dict[str, str]:
    """What the reviewer says each step changes, in its own words, by step id."""
    return {
        str(step.get("id") or ""): visible(str(step["review"]["changes"]))
        for step in row.get("steps") or ()
        if (step.get("review") or {}).get("changes")
    }


def approve_phrase(row: Mapping[str, Any]) -> str:
    """What must be typed on *row*'s page before Approve, or ``""`` (ADR-030). It is a
    step more than before, only for the gravest look; Decline never asks for it."""
    return gesture_phrase(read_plan(row.get("steps") or ()))


def _gesture(phrase: str) -> str:
    if not phrase:
        return ""
    # Return in the field presses the form's first submit button: a dead one, so that it
    # neither approves nor declines.
    return (
        '<button type="submit" disabled hidden></button>'
        f'<label class="gesture">{_e(gesture_asks())} <b>{_e(phrase)}</b>'
        f'<input name="typed" required pattern="{_e(phrase_pattern(phrase))}" '
        f'maxlength="{2 * len(phrase) + 60}" '
        'autocomplete="off" autocapitalize="none" autocorrect="off" spellcheck="false" '
        f'title="Type: {_e(phrase)}"></label>'
    )


def _some(row: Mapping[str, Any]) -> str:
    """The answer for a part of a batch: the ticked tasks are left out, the rest approved.
    Its controls are dead until the page's script has taken hold of them."""
    if not _can_leave_out(row):
        return ""
    return (
        # Return in the reason must press no answer: the first submit button is a dead one
        '<button type="submit" disabled hidden></button>'
        '<div class="some"><label>Why leave out the ticked tasks (optional)'
        f'<input name="reason" maxlength="{MAX_REASON}" autocomplete="off" disabled></label>'
        '<button class="copy" type="button" hidden>Copy a prompt</button>'
        '<button class="rest" type="submit" name="decision" value="rest" disabled>'
        "Leave out the ticked, approve the rest</button>"
        '<p class="noscript">These controls need the page\'s script, which did not run: '
        "to leave tasks out, type leave out 12 34 (issue numbers) in the terminal.</p></div>"
    )


def _answer_form(row: Mapping[str, Any], action: str) -> str:
    """Approve and Decline, posted to *action* with the plan's full hash (#254). What is
    at stake is said again here, beside the buttons, where the answer is given."""
    plan = read_plan(row.get("steps") or ())
    cue = cue_banner(plan, says=_changes(row))
    short = _e(str(row.get("hash") or "")[:HASH_SHOWN])
    return (
        f'<form class="answer" id="answer" method="post" action="{_e(action)}">'
        f'<input type="hidden" name="hash" value="{_e(row.get("hash"))}">'
        f"{cue if plan['look'] != 'calm' else ''}"
        f'<span class="ask">Run plan <b>{_e(row.get("plan"))}</b> at hash <b>{short}</b>: '
        f"{_e(_counts(row))}?</span>"
        f"{_gesture(gesture_phrase(plan))}{_some(row)}"
        '<span class="buttons">'
        '<button class="decline" type="submit" name="decision" value="decline" '
        "formnovalidate>"
        "Decline</button>"
        '<button class="approve" type="submit" name="decision" value="approve">'
        f"{'Approve all' if _can_leave_out(row) else 'Approve'}</button></span></form>"
    )


def _ended_note(row: Mapping[str, Any]) -> str:
    """What a page says once its question is over, and the command for a new one (the
    row's ``page_line``, which ``ol runbook-issue --page`` puts there)."""
    again = str(row.get("page_line") or "")
    how = (
        f"To get a new page, run this in a terminal:</p><pre>{_e(again)}</pre>"
        if again
        else "To get a new page, run the command that opened it again.</p>"
    )
    return (
        "<h2>This page has expired</h2><p>It can no longer approve or decline anything: "
        "its question was answered, ran out of time, or the command was stopped. "
        f"{how}<p>It first checks whether the task is already done.</p>"
    )


def ended_page(row: Mapping[str, Any]) -> str:
    """The page that takes the place of *row*'s live one when its question is over: it
    says so and gives the command for a new one. No script, no form, no token. Pure."""
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        f'<meta http-equiv="Content-Security-Policy" content="{_CSP}">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="referrer" content="no-referrer">'
        f"<title>Expired: plan {_e(row.get('plan'))}</title><style>{_CSS}</style></head>"
        f'<body><main><p class="ref">Plan {_e(row.get("plan"))}</p>{_ended_note(row)}'
        "</main></body></html>"
    )


#: What the page's server answers while the question is open. Anything else that answers
#: on the same port later is not it.
STATE_OPEN = "open"
#: The live page's one script (it runs only with the response's nonce). It asks the
#: page's own server whether its question is still open, every few seconds, when the tab
#: is looked at again and before an answer is sent, and shows the buttons or the "expired"
#: note accordingly: a post to a server that has stopped is only a browser error. It
#: sends no answer by itself. Nothing is put into it: it reads the page's own address.
_LIVE_SCRIPT = """(() => {
const form = document.querySelector('form.answer');
const live = document.getElementById('live'), ended = document.getElementById('ended');
let sure = false, busy = false, over = false, missed = 0, pressed = null;
const open = async () => {
  if (over) return false;
  try {
    const signal = AbortSignal.timeout(5000);
    const url = location.pathname + '/state';
    const answer = await fetch(url, {cache: 'no-store', signal});
    missed = 0;
    over = answer.status !== 200 || (await answer.text()) !== '@OPEN@';
    return !over;
  } catch { missed += 1; return false; }
};
const show = (yes) => {
  form.hidden = live.hidden = !yes;
  if (ended.hidden !== yes) ended.hidden = yes;
};
const look = async () => { if (!busy) show(await open()); };
form.addEventListener('submit', async (event) => {
  if (sure) return;
  event.preventDefault();
  const button = event.submitter;
  if (pressed) {  // still asking: a Decline replaces an Approve, never the reverse
    if (button.value === 'decline') pressed = button;
    return;
  }
  if (busy) return;
  busy = true;
  pressed = button;
  button.setAttribute('aria-busy', 'true');
  const yes = await open();
  button.removeAttribute('aria-busy');
  const chosen = pressed;
  pressed = null;
  busy = false;
  show(yes);
  if (!yes) return;
  busy = sure = true;
  form.requestSubmit(chosen);  // comes back here at once, and goes through
  sure = false;
  setTimeout(() => { busy = false; look(); }, 5000);  // still here: it did not arrive
});
let turn = 0;  // every 3 s; after 20 refused in a row, every 30 s
setInterval(() => { turn += 1; if (!over && (missed < 20 || turn % 10 === 0)) look(); }, 3000);
document.addEventListener('visibilitychange', look);
window.addEventListener('pageshow', (event) => {
  if (event.persisted) { busy = false; look(); }
});
const boxes = [...document.querySelectorAll('input[name=out]')];
if (boxes.length) {  // a batch: the ticked tasks are left out, or asked about
  const rest = form.querySelector('.rest'), all = form.querySelector('.approve');
  const copy = form.querySelector('.copy'), says = rest.textContent;
  const why = form.querySelector('input[name=reason]');
  const ticked = () => boxes.filter((box) => box.checked);
  const count = () => {
    const n = ticked().length, left = boxes.length - n;
    const reason = why.value.trim() !== '';
    rest.disabled = !n || !left;
    all.disabled = n > 0 || reason;
    copy.disabled = !n;
    copy.textContent = n > 1 ? `Copy a prompt about ${n}` : 'Copy a prompt';
    rest.textContent = n && left ? `Leave out ${n}, approve the other ${left}`
      : reason && !n ? 'Tick the tasks to leave out' : says;
  };
  copy.hidden = false;
  copy.addEventListener('click', async () => {
    const prompts = ticked().map((box) => {
      let at = box.closest('.task-head') || box.closest('.pick');
      while (!at.matches('details.prompt')) at = at.nextElementSibling;
      return at;
    });
    const parts = prompts.map((at) => at.querySelector('.task').textContent);
    const text = [prompts[0].querySelector('.head').textContent, ...parts].join('\\n\\n');
    try {
      await navigator.clipboard.writeText(text);
      copy.textContent = 'Copied';
      setTimeout(count, 2000);
    } catch {  // no clipboard here: the text itself, to select
      for (const at of prompts) at.open = true;
      prompts[0].scrollIntoView();
    }
  });
  for (const box of boxes) {
    box.addEventListener('change', count);
    // what is sent is what was ticked when the button was pressed
    box.addEventListener('click', (event) => { if (pressed) event.preventDefault(); });
  }
  why.addEventListener('beforeinput', (event) => { if (pressed) event.preventDefault(); });
  for (const input of [why, ...boxes]) {  // Return answers nothing: a button does
    input.addEventListener('keydown', (event) => {
      if (event.key === 'Enter') event.preventDefault();
    });
    input.disabled = false;
  }
  form.querySelector('.noscript').hidden = true;
  why.addEventListener('input', count);
  window.addEventListener('pageshow', count);
  count();
}
})();""".replace("@OPEN@", STATE_OPEN)


def plan_page(
    row: Mapping[str, Any], *, answer_action: str | None = None, nonce: str = ""
) -> str:
    """The plan *row* of ``ol runbook-issue`` (one issue, or a batch with ``issues``) as
    one HTML page. Pure. It has no script, but for the live page's own (below).

    With *answer_action* (the one-time path of :mod:`openloops.plan_approval`'s server)
    the page also carries Approve and Decline, a form posted there with the plan's full
    hash; without it, the page has no form and no control at all. With a *nonce* too (the
    one in that response's own policy) it carries :data:`_LIVE_SCRIPT`, which shows that
    the page has expired when its server is gone (as long as the tab stays loaded)."""
    title = f"Plan {row.get('plan', '')}"
    look = read_plan(row.get("steps") or ())["look"]
    batch = "issues" in row
    body = _batch(row, live=bool(answer_action)) if batch else _single(row)
    csp = (
        _CSP.replace("form-action 'none'", "form-action 'self'")
        if answer_action
        else _CSP
    )
    if answer_action and nonce:
        csp += f"; script-src 'nonce-{nonce}'; connect-src 'self'"
    short = _e(str(row.get("hash") or "")[:HASH_SHOWN])
    # no-referrer would make a browser send ``Origin: null`` on the form's post, which the
    # server refuses; same-origin sends the page's own origin and nothing elsewhere.
    referrer = "same-origin" if answer_action else "no-referrer"
    if answer_action:
        body += _answer_form(row, answer_action)
        body += f'<section id="ended" role="alert" hidden>{_ended_note(row)}</section>'
        footer = (
            "Approve or Decline here, or answer in the terminal that opened this page: "
            f"the first answer counts, for plan <b>{_e(row.get('plan'))}</b> at hash "
            f"<b>{short}</b> only. No answer in time declines."
        )
    else:
        footer = (
            "Nothing on this page can run anything. A yes is given only in a "
            f"terminal, to plan <b>{_e(row.get('plan'))}</b> at hash <b>{short}</b>: "
            "check that its question names this hash. A page of an older version of "
            "the plan has another hash."
        )
    script = (
        f'<script nonce="{_e(nonce)}">{_LIVE_SCRIPT}</script>'
        if answer_action and nonce
        else ""
    )
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        f'<meta http-equiv="Content-Security-Policy" content="{csp}">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<meta name="referrer" content="{referrer}">'
        f"<title>{_e(title)}</title><style>{_CSS}{cue_css()}</style></head>"
        f'<body class="cue-{look}"><main>'
        f'{body}<footer id="live">{footer}</footer></main>{script}</body></html>'
    )


def page_file_name(row: Mapping[str, Any], *, suffix: str = "") -> str:
    """``<plan>-<hash12><suffix>.html``, safe as a file name: one file per plan version."""
    name = "".join(c if c.isalnum() or c in "-_." else "-" for c in str(row["plan"]))
    return f"{name}-{str(row['hash'])[:HASH_SHOWN]}{suffix}.html"


def write_private(
    directory: Path | str, name: str, text: str, *, newline: str | None = None
) -> Path:
    """Write *text* to ``DIRECTORY/NAME`` readable by its owner alone (0600), never
    through a symlink planted in its place (POSIX; on Windows the folder's own access
    rules apply). *newline* is ``open``'s (``""`` writes the text's own line endings
    byte for byte). Returns its path."""
    folder = Path(directory).expanduser()
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = folder / name
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline=newline) as out:
        out.write(text)
    os.chmod(path, 0o600)  # an older file may have been made with other bits
    return path


def write_plan_page(
    row: Mapping[str, Any], *, directory: Path | str | None = None
) -> Path:
    """Write :func:`plan_page` of *row* to ``DIRECTORY/<plan>-<hash12>.html``, readable by
    its owner alone (0600), never through a symlink. Each version of a plan gets its own
    file, so a tab left open on an older version is never silently a different plan.
    Returns its path."""
    return write_private(
        directory or DFLT_PAGES_DIR, page_file_name(row), plan_page(row)
    )


def _tmux_over_ssh() -> bool | None:
    """Is the tmux client this pane is attached to an SSH one? None when unknown."""
    try:
        out = subprocess.run(
            ["tmux", "show-environment", "SSH_CONNECTION"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0 and "unknown variable" not in out.stderr:
        return None
    return out.stdout.startswith("SSH_CONNECTION=")


def can_open_browser(
    *,
    environ: Mapping[str, str] | None = None,
    platform: str | None = None,
    tmux_over_ssh: Callable[[], bool | None] = _tmux_over_ssh,
) -> bool:
    """Can a browser here show a page to the person at this terminal? Not over SSH (the
    browser would open on the far machine, for whoever is in front of it), not in a tmux
    pane attached over SSH (the pane keeps the environment it was made with), not on Linux
    without a display. Unknown counts as no: the path is printed instead."""
    env = os.environ if environ is None else environ
    if env.get("SSH_CONNECTION") or env.get("SSH_TTY"):
        return False
    if env.get("TMUX") and tmux_over_ssh() is not False:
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
    row: Mapping[str, Any],
    *,
    directory: Path | str | None = None,
    open_browser: bool = True,
    can_open: Callable[[], bool] | None = None,
    opener: Callable[[str], bool] | None = None,
) -> tuple[Path, bool]:
    """Write the plan's page and, when *open_browser* and a browser can show it here,
    open it. Returns the path and whether a browser was asked to open it."""
    path = write_plan_page(row, directory=directory or DFLT_PAGES_DIR).resolve()
    able = can_open_browser if can_open is None else can_open
    opened = open_browser and able() and (opener or _open)(path.as_uri())
    return path, bool(opened)
