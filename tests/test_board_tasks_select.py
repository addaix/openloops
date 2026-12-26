"""The Tasks view's selection mode (#355): its pure logic under node, and its wiring in the page.

The gates are the card's own, the tier follows the selection rules (act then one Undo when every
target is shown and one Undo takes it all back; ask first, with the count, otherwise), and Undo
takes back only what the batch did where it still stands.
"""

import json
import re
import shutil
import subprocess

import pytest

from openloops import board

PAGE = (board.board_dir() / "index.html").read_text(encoding="utf-8")
START = "/* ---------- the Tasks selection mode (#355)"
END = "/* ---------- end Tasks selection mode"

STUBS = """
let TASKS = [], ST = {}, D = {}, events = [], toasts = [], renders = 0, offers = [], asked = [], writable = true;
const acted = new Set();
let evCache = null;
const stOf = t => ST[t.id] || "todo";
const derived = id => D[id] || {};
const newEvent = (t, action, extra) => { const e = { id: "e" + (events.length + 1), task_id: t.id, action, ...extra }; events.push(e); return e };
let guarded = false, lastRender = 0, BY = {}, copied = [];
const guard = () => guarded, canWrite = () => writable, rid = () => "abcdef";
const SNOOZE_LIMIT = 3, snoozeCount = evs => evs.filter(e => e.action === "snooze").length, eventsByTask = () => BY;
let CONFIG_OK = true;
const readOnly = org => !CONFIG_OK || org === "ro";
const toast = m => toasts.push(m), render = () => { renders++; lastRender = renders };
const UndoToast = { offerUndo: o => { offers.push(o); return 1 } };
const SNOOZES = [], SHOW_SHORT = {}, ico = () => null, tierChips = () => [], shortRef = x => x, WIDE = { matches: true };
const el = (tag, attrs, ...kids) => ({ tag, attrs: attrs || {}, kids, append(...k) { kids.push(...k) } });
const copy = (text, said) => copied.push([text, said]), refText = t => t.id;
const find = (node, key) => { if (!node || typeof node !== "object") return null; if (node.attrs?.["data-selfocus"] === key) return node;
  for (const k of node.kids || (Array.isArray(node) ? node : [])) { const f = find(k, key); if (f) return f } return null };
const document = { activeElement: null };
"""


def _run(body: str):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed: the behaviour check needs it")
    block = PAGE[PAGE.index(START) : PAGE.index(END)]
    # the confirmation dialog is the DOM; here it records what it was asked
    block = block.replace(
        "function selAsk(plan, extra) {",
        "function selAsk(plan, extra) { asked.push({ plan, said: selAskText(plan, extra) }); return;",
    )
    script = (
        STUBS
        + block
        + "\nconst out = {};\n"
        + body
        + "\nconsole.log(JSON.stringify(out));"
    )
    done = subprocess.run(
        [node, "-e", script], capture_output=True, text=True, check=True
    )
    return json.loads(done.stdout)


TASKS = """
TASKS = [
  { id: "o/r#1", title: "a" },
  { id: "o/r#2", title: "b", manual_task: true },
  { id: "o/r#3", title: "c" },
  { id: "o/r#4", title: "d", manual_task: true },
];
const ids = ts => ts.map(t => t.id);
"""


def test_each_action_applies_to_the_picks_its_card_allows():
    out = _run(
        TASKS
        + """
ST = { "o/r#3": "skipped", "o/r#4": "snoozed" }; D = { "o/r#2": { checkAsked: true } };
BY = { "o/r#2": [{ action: "snooze" }, { action: "snooze" }, { action: "snooze" }] };   // snoozed 3 times: do, drop or decide
const shown = new Set(TASKS.map(t => t.id));
for (const k of ["done", "skip", "snooze", "check"]) {
  const p = selPlan(k, TASKS, shown);
  out[k] = [ids(p.targets), ids(p.left)];
}
"""
    )
    assert out["done"] == [["o/r#1", "o/r#2", "o/r#3", "o/r#4"], []]
    assert out["skip"] == [["o/r#1", "o/r#2", "o/r#4"], ["o/r#3"]]
    assert out["snooze"] == [["o/r#1"], ["o/r#2", "o/r#3", "o/r#4"]]
    assert out["check"] == [[], ["o/r#1", "o/r#2", "o/r#3", "o/r#4"]]


def test_the_tier_asks_for_hidden_targets_a_done_that_speaks_on_github_and_checks():
    out = _run(
        TASKS
        + """
const all = new Set(TASKS.map(t => t.id)), some = new Set(["o/r#1", "o/r#2"]);
const ask = (k, picks, shown) => selPlan(k, picks, shown).ask;
out.skipShown = ask("skip", TASKS, all);
out.skipHidden = ask("skip", TASKS, some);
out.doneSpeaks = ask("done", [TASKS[0], TASKS[2]], all);       // a comment on each issue
out.doneReadOnly = ask("done", [{ id: "x/y#1", org: "ro", manual_task: true }], new Set(["x/y#1"]));
out.doneManual = ask("done", TASKS, all);
out.check = ask("check", [TASKS[1]], all);
out.snooze = ask("snooze", TASKS, all);
"""
    )
    assert out == {
        "skipShown": False,
        "skipHidden": True,
        "doneSpeaks": True,
        "doneReadOnly": False,
        "doneManual": True,
        "check": True,
        "snooze": False,
    }


def test_a_batch_writes_one_event_per_target_and_offers_one_undo():
    out = _run(
        TASKS
        + """
ST = { "o/r#3": "skipped" };
tsel.on = true; ["o/r#1", "o/r#3"].forEach(id => tsel.ids.add(id));
selShownIds = new Set(TASKS.map(t => t.id));
selRun("skip");
out.events = events.map(e => [e.task_id, e.action, !!e.batch]);
out.oneBatch = new Set(events.map(e => e.batch)).size;
out.offer = offers.map(o => [o.message, o.context]);
out.toasts = toasts; out.modeOff = !tsel.on && tsel.ids.size === 0; out.acted = [...acted];
"""
    )
    assert out["events"] == [["o/r#1", "skip", True]]
    assert out["oneBatch"] == 1
    assert out["offer"] == [
        [
            "Skipped 1 task; 1 left as it was (already skipped)",
            {"reversal": "compensating", "cost": "low", "count": 1, "hasTrash": True},
        ]
    ]
    assert out["toasts"] == [] and out["modeOff"] and out["acted"] == ["o/r#1"]


def test_an_asked_batch_runs_only_on_the_plan_it_counted():
    out = _run(
        TASKS
        + """
tsel.on = true; ["o/r#1", "o/r#2"].forEach(id => tsel.ids.add(id));
selShownIds = new Set(TASKS.map(t => t.id));
selRun("done");                       // it would speak on GitHub: it asks, and writes nothing
out.first = [events.length, asked.length, asked[0].said];
const key = asked[0].plan.key;
tsel.ids.add("o/r#3");                // the picks change before the yes
selRun("done", {}, key);
out.second = [events.length, asked.length, toasts.slice()];
selRun("done", {}, asked[1].plan.key); // the yes to what was counted
out.third = [events.map(e => e.task_id), offers.length, toasts.at(-1)];
"""
    )
    assert out["first"][:2] == [0, 1]
    assert out["first"][2] == {
        "title": "Mark 2 tasks done?",
        "lines": [
            "1 is a manual task: Claude checks each one and closes its issue on GitHub when the check passes.",
            '1 gets a comment on GitHub: "Done by the owner."',
            "Undo retracts what was said, with a second comment; it cannot unsend it.",
        ],
        "button": "Done 2",
    }
    assert out["second"] == [0, 2, ["Your picks changed: check the count again"]]
    assert out["third"][0] == ["o/r#1", "o/r#2", "o/r#3"]
    # asked first, so no undo toast as well: a plain toast acknowledges it
    assert out["third"][1] == 0 and out["third"][2].startswith("Marked done 3 tasks.")


def test_the_question_names_hidden_picks_agents_and_the_rest():
    out = _run(
        TASKS
        + """
D = { "o/r#4": { checkAsked: true } };
const p = selPlan("check", TASKS, new Set(["o/r#1"]));
out.check = selAskText(p, {});
out.snooze = selAskText(selPlan("snooze", [TASKS[0]], new Set()), { label: "Tomorrow morning" }).title;
"""
    )
    assert out["check"] == {
        "title": "Ask for a check of 1 task?",
        "lines": [
            "1 of them is hidden by your search, filters or status.",
            "Each check starts an agent on the Mac: 1 agent.",
            "3 picks are left as they are: not a manual task to do, or a check already asked.",
        ],
        "button": "Check 1",
    }
    assert out["snooze"] == "Snooze 1 task until tomorrow morning?"


def test_a_done_in_a_read_only_org_is_not_said_to_speak():
    out = _run(
        TASKS
        + """
const picks = [{ id: "x/y#1", org: "ro", manual_task: true }, TASKS[0]];
out.said = selAskText(selPlan("done", picks, new Set(picks.map(t => t.id))), {}).lines;
"""
    )
    assert out["said"] == [
        '1 gets a comment on GitHub: "Done by the owner."',
        "Undo retracts what was said, with a second comment; it cannot unsend it.",
    ]


def test_with_no_settings_loaded_every_done_asks():
    out = _run(
        TASKS
        + """
CONFIG_OK = false;   // board.json did not load: every org reads as read-only here, not for the receiver
out.ask = selPlan("done", [TASKS[1], TASKS[3]], new Set(TASKS.map(t => t.id))).ask;
"""
    )
    assert out["ask"] is True


def test_with_no_settings_loaded_the_question_says_may():
    out = _run(
        TASKS
        + """
CONFIG_OK = false;
out.said = selAskText(selPlan("done", [TASKS[0], TASKS[1]], new Set(TASKS.map(t => t.id))), {}).lines;
"""
    )
    assert out["said"] == [
        "Board settings did not load, so this page cannot tell where Claude acts: what follows may not happen for some or all of them.",
        "1 is a manual task: Claude may check each one and close its issue on GitHub when the check passes.",
        '1 may get a comment on GitHub: "Done by the owner."',
        "Undo retracts what was said, with a second comment; it cannot unsend it.",
    ]


def test_undo_takes_back_only_what_still_stands():
    out = _run(
        TASKS
        + """
tsel.on = true; ["o/r#1", "o/r#3"].forEach(id => tsel.ids.add(id));
selShownIds = new Set(TASKS.map(t => t.id));
selRun("skip");
const [a, b] = events.slice();
// #1: the store does not list it yet (confirmed before the next poll), so it still stands; #3 was acted on since
D = { "o/r#3": { ev: { id: "later" } } };
out.result = offers[0].undo();
out.undos = events.slice(2).map(e => [e.task_id, e.action, e.undoes, e.batch === a.batch]);
out.again = offers[0].undo();            // a second press takes nothing back twice
out.count = events.length;
out.untouched = events.slice(0, 2).every(e => Object.keys(e).sort().join() === "action,batch,id,task_id");  // outbox events are immutable
writable = false;
out.offline = offers[0].undo();
"""
    )
    assert out["result"] == {"ok": True}
    assert out["undos"] == [["o/r#1", "undo", "e1", True]]
    assert out["again"] == {"ok": False} and out["count"] == 3
    assert out["untouched"]
    assert out["offline"] == {"ok": False}


def test_nothing_is_written_when_no_pick_can_take_the_action():
    out = _run(
        TASKS
        + """
tsel.on = true; tsel.ids.add("o/r#1");
selShownIds = new Set(TASKS.map(t => t.id));
selRun("check");
out.events = events.length; out.toasts = toasts; out.asked = asked.length;
"""
    )
    assert out == {
        "events": 0,
        "toasts": [
            "None of the 1 pick can take it: not a manual task to do, or a check already asked."
        ],
        "asked": 0,
    }


def test_quick_picks_are_not_held_back_by_their_own_redraws():
    out = _run(
        TASKS
        + """
tsel.on = true; guarded = true; tsel.flipRender = lastRender;   // the last redraw was a pick's
selRow(TASKS[0]).attrs.onclick();
selRow(TASKS[1]).attrs.onclick();       // 200 ms later: the redraw was its own, so it counts
render();                               // a snapshot moved the list
selRow(TASKS[2]).attrs.onclick();       // held back: the row may have moved under the finger
out.picked = [...tsel.ids];
"""
    )
    assert out["picked"] == ["o/r#1", "o/r#2"]


def test_copy_gives_every_picks_reference_in_one_text():
    out = _run(
        TASKS
        + """
tsel.on = true; ["o/r#3", "o/r#1"].forEach(id => tsel.ids.add(id));
selShownIds = new Set(TASKS.map(t => t.id));
find(selPanel(TASKS), "copy").attrs.onclick();
out.copied = copied; out.events = events.length; out.on = tsel.on;
"""
    )
    assert out["copied"] == [
        ["o/r#1\n\no/r#3", "2 references copied: paste them into a session"]
    ]
    assert out["events"] == 0 and out["on"]


# ------------------------------------------------------------------- the page's wiring


def test_the_undo_bar_is_the_vendored_undo_toast_with_its_licence():
    head = PAGE[PAGE.index("<script>") : PAGE.index("</script>") + 30]
    assert "undo-toast 0.4.1 (npm undo-toast, dist/undo-toast.global.js)" in head
    assert "MIT License" in head and "Copyright (c) 2026 Thor Whalen" in head
    assert "var UndoToast=" in head and "mountUndoToast" in head
    style = PAGE[: PAGE.index("</style>")]
    assert "undo-toast 0.4.1 (npm undo-toast, MIT" in style
    # REUSE snippet tags mark the MIT parts of an Apache-2.0 page, in the style and in the script
    for part in (style, head + "</script>"):
        assert "SPDX-SnippetBegin" in part and "SPDX-License-Identifier: MIT" in part
    assert PAGE.count("SPDX-SnippetEnd") == 2
    assert 'UndoToast.mountUndoToast({ regionLabel: "Undo" })' in PAGE
    # one undo bar: the selection's toast is the package's, not a second hand-made one
    sel = PAGE[PAGE.index(START) : PAGE.index(END)]
    # (its one documented seam, --undo-toast-dock, lifts it above the docked actions)
    assert "UndoToast.offerUndo(" in sel
    assert "undo-toast-" not in sel.replace("--undo-toast-dock", "")


def test_the_page_asks_in_a_dialog_of_its_own_with_cancel_focused():
    assert '<dialog id="selask" class="moredlg"></dialog>' in PAGE
    sel = PAGE[PAGE.index("function selAsk(") : PAGE.index("function selRun(")]
    assert "cancel.focus()" in sel and "dl.showModal()" in sel
    assert "confirm(" not in PAGE


def test_select_sits_beside_the_count_outside_its_live_region():
    summary = PAGE[
        PAGE.index("function tasksSummary(") : PAGE.index("function tasksEmpty(")
    ]
    assert (
        'el("div", { class: "countrow" }, el("p", { class: "count", role: "status"'
        in summary
    )
    assert re.search(r"\.\.\.elsewhere\), select\)", summary)


def test_a_redraw_keeps_the_focus_on_the_control_that_held_it():
    view = PAGE[PAGE.index("function viewTasks(m) {") :]
    assert view.index("tsel.focus = tsel.focus || selHeld();") < view.index(
        "m.replaceChildren("
    )
    held = PAGE[PAGE.index("function selHeld() {") :]
    held = held[: held.index("\n}")]
    assert "a.dataset?.selfocus" in held and '".summary .count") ? "count"' in held


def test_the_mode_ends_with_escape_and_on_leaving_the_tasks_view():
    # one Escape handler, one thing per press: a sheet closes first, and a press inside the undo toast is the toast's
    keys = PAGE[
        PAGE.index(
            'addEventListener("keydown", e => { if (e.key === "Escape" && (run.sheet'
        ) :
    ]
    keys = keys[: keys.index("});")]
    assert 'else if (e.key === "Escape" && tq.sheet) closeTasksSheet();' in keys
    assert (
        'else if (e.key === "Escape" && tsel.on' in keys
        and '.closest?.(".undo-toast-region")' in keys
    )
    assert PAGE.count('e.key === "Escape" && tsel.on') == 1
    assert "else if (tsel.on) selEnd();" in PAGE[PAGE.index("function render() {") :]


def test_the_count_line_keeps_its_tabindex_when_the_app_is_left():
    """#377: leaving the app blurs the count line; its tabindex goes on a real focus move only."""
    assert 'c.addEventListener("blur", () => c.removeAttribute("tabindex")' not in PAGE
    assert re.search(r'addEventListener\("focusout", drop\)', PAGE)
    assert "const drop = () => setTimeout(() => { if (document.activeElement !== c)" in PAGE


def test_a_card_without_settings_says_done_may_still_close():
    """#377: with no settings the card still offers Done, which the receiver may run as `ol done`."""
    assert "so closing is off" not in PAGE
    assert "close it if it is a manual task" in PAGE
    assert 'if ($("#selask").open) return;' in PAGE


def test_closing_the_question_or_the_sheet_never_leaves_the_focus_on_the_body():
    """#377: a redraw under the open question or sheet replaces its opener; closing refocuses."""
    ask = PAGE[PAGE.index("function selAsk(") : PAGE.index("function selRun(")]
    assert "selAskFrom = plan." in ask and "selHeld()" not in ask
    close = PAGE[PAGE.index('$("#selask").addEventListener("close"') :]
    close = close[: close.index("});")]
    assert "focusLost()" in close and 'selRefocus($("#main"))' in close
    assert "sheetFocusBack(had)" in PAGE and "render(); sheetFocusBack(true);" in PAGE
    assert "tq.sheetClosing = true; history.back()" in PAGE


FOCUS = """
// the page's focus, as a browser keeps it: a control taken out of the page loses it to the body
const body = { isConnected: true }, dockStyle = { setProperty() {}, removeProperty() {} };
let dock = {}, closed = 0;
Object.assign(document, { body, activeElement: body, documentElement: { style: dockStyle } });
const redraw = (off = []) => {
  if (Object.values(dock).includes(document.activeElement)) document.activeElement = body;
  const keys = tsel.on ? ["allnone", "done", "skip", "snooze", "check", "snooze-first"] : ["select"];
  Object.values(dock).forEach(n => { n.isConnected = false });
  dock = Object.fromEntries(keys.map(k => [k, { isConnected: true, disabled: off.includes(k), dataset: { selfocus: k },
    focus() { if (!this.disabled) document.activeElement = this } }]));
};
onRender = () => { redraw(); selRefocus(main) };
const main = { contains: n => Object.values(dock).includes(n), querySelector: q => dock[/data-selfocus="(.+)"/.exec(q)?.[1]] || null };
const dialog = { open: false, showModal() { this.open = true }, setAttribute() {}, addEventListener: (_, fn) => { onClose = fn },
  close() { if (this.open) { this.open = false; document.activeElement = body; closed++ } } };
let onClose;
const $ = q => q === "#main" ? main : dialog, fillPanel = (_, ...kids) => { said = kids }, holdPanel = () => {}, shutDialog = dl => dl.close();
let said;
let later = 0; const clock = performance.now.bind(performance); performance.now = () => clock() + later;
// a press comes once the question was read
const press = word => { later += 1000; const walk = n => n?.tag === "button" && String(n.kids[0]).startsWith(word) ? n : (n?.kids || n || []).map?.(walk).find(Boolean);
  walk(said).attrs.onclick() };
const heard = () => { while (closed) { closed--; onClose() } };  // a dialog's close event comes a task later
const holder = () => document.activeElement.dataset?.selfocus || "nothing";
const pick = (...ids) => { tsel.on = true; tsel.ids = new Set(ids); selShownIds = new Set(TASKS.map(t => t.id)); redraw() };
"""


def _run_focus(body: str):
    """The question with its real dialog code, over a stand-in for the page's focus."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed: the behaviour check needs it")
    stubs = STUBS.replace(
        "({ tag, attrs:",
        "({ isConnected: true, focus() { document.activeElement = this }, tag, attrs:",
    ).replace("lastRender = renders }", "lastRender = renders; onRender() }")
    assert stubs.count("onRender()") == 1 and "focus() {" in stubs
    close = PAGE[PAGE.index("const focusLost = ") : PAGE.index("const sheetFocusBack")]
    block = PAGE[PAGE.index(START) : PAGE.index(END)]
    script = "\n".join(
        ["let onRender = () => {};", stubs, block, FOCUS, close, TASKS]
        + ["const out = {};", body, "console.log(JSON.stringify(out));"]
    )
    done = subprocess.run(
        [node, "-e", script], capture_output=True, text=True, check=True
    )
    return json.loads(done.stdout)


def test_the_focus_after_the_question_is_on_its_opener_or_what_replaced_it():
    """#446: also where a click gives a button no focus (Safari), after a poll's redraw,
    for a question asked again at the Yes, and when the opener can take no focus."""
    out = _run_focus("""
    pick("o/r#1", "o/r#2"); selRun("done"); out.asked = dialog.open;     // no focus() before it: as in Safari
    press("Cancel"); heard(); out.cancel = holder();
    selShownIds = new Set(); selRun("skip"); redraw(); press("Cancel"); heard(); out.redrawn = holder();
    tsel.step = "snooze"; selRun("snooze", { until: "x", label: "Tomorrow" });
    press("Cancel"); heard(); out.snooze = holder(); selShownIds = new Set(TASKS.map(t => t.id)); tsel.step = null;

    selRun("done"); tsel.ids.add("o/r#3"); redraw(); press("Done");      // a pick more since: the Yes asks again
    out.again = [dialog.open, events.length]; heard(); out.stillAsking = dialog.open;
    press("Cancel"); heard(); out.afterAgain = holder();

    selRun("done"); TASKS = []; redraw(["done"]); press("Cancel"); heard(); out.off = holder();
    """)
    assert out == {
        "asked": True,
        "cancel": "done",
        "redrawn": "skip",
        "snooze": "snooze-first",
        "again": [True, 0],
        "stillAsking": True,
        "afterAgain": "done",
        "off": "allnone",
    }


def test_the_focus_after_a_yes_is_on_select():
    out = _run_focus("""
    pick("o/r#1"); selRun("done"); press("Done"); heard(); out.end = [events.length, dialog.open, holder()];
    """)
    assert out == {"end": [1, False, "select"]}


def test_a_step_back_nobody_hears_does_not_hold_the_filter_sheet():
    """#446: with no popstate, the closing is finished here, and no later one moves the focus."""
    opened = PAGE[PAGE.index("function openTasksSheet() {") :]
    assert "tq.sheetClosing = false" in opened[: opened.index("\n}")]
    close = PAGE[PAGE.index("function closeTasksSheet() {") :]
    close = close[: close.index("\n}")]
    assert "if (!tq.sheetClosing) return; tq.sheetClosing = false; render()" in close


def test_the_card_without_settings_names_a_note_as_well_as_done():
    assert "Done, or a note, may still comment on the issue" in PAGE


def test_agents_and_closing_apply_to_what_the_card_offers_them_for():
    """#373: the same gates as the card's own rows, and both always ask."""
    out = _run("""
    TASKS = [
      { id: "o/r#1", kind: "issue", prompt: "p1", machine: "tw" },
      { id: "o/r#2", kind: "issue", prompt: "p2" },
      { id: "o/r#3", kind: "issue", manual_task: true },
      { id: "o/r#4", kind: "issue", manual_task: true },
      { id: "o/r#5", kind: "pr" },
      { id: "ro/r#6", kind: "issue", org: "ro", prompt: "p6" },
    ];
    ST = { "o/r#2": "done" }; D = { "o/r#2": { ran: true }, "o/r#4": { verdict: { task: "attempted" } } };
    const all = new Set(TASKS.map(t => t.id));
    for (const k of ["run", "done_close"]) { const p = selPlan(k, TASKS, all); out[k] = [p.targets.map(t => t.id), p.ask, p.posts, p.typed] }
    out.said = ["run", "done_close"].map(k => selAskText(selPlan(k, TASKS, all), {}));
    tsel.on = true; selShownIds = all; tsel.ids = new Set(["o/r#1"]); selRun("run"); out.first = events.length;
    selRun("run", {}, asked[0].plan.key); const { prompt, machine } = events[0]; out.wrote = { prompt, machine };
    """)
    # closing #1 (open), #4 (its check was tried); not #2 (done), #3 (its check was not), a PR, a read-only org
    # nor an agent for a task of a read-only org, where the receiver starts none
    assert out["run"] == [["o/r#1"], True, 1, False]
    assert out["done_close"] == [["o/r#1", "o/r#4"], True, 2, False]
    run, close = out["said"]
    assert (run["title"], run["button"]) == ("Have an agent do 1 task?", "Start 1 task")
    assert "before the work is finished" in run["lines"][0]
    assert run["lines"][1] == "1 gets a comment on GitHub that an agent was asked."
    assert run["lines"][-1].startswith("5 picks are left as they are: no prompt")
    assert close["title"] == "Close 2 issues on GitHub?"
    assert close["button"] == "Close 2 issues"
    assert close["lines"][:2] == [
        "1 is a manual task: it closes without a check that passed.",
        '2 issues get a comment on GitHub, "Done by the owner.", and are closed.',
    ]
    assert out["first"] == 0 and out["wrote"] == {"prompt": "p1", "machine": "tw"}


def test_the_agents_question_says_may_with_no_settings_loaded():
    out = _run("""
    TASKS = [{ id: "o/r#1", prompt: "p" }]; CONFIG_OK = false;
    out.lines = selAskText(selPlan("run", TASKS, new Set(["o/r#1"])), {}).lines;
    """)
    assert out["lines"][0].startswith("Board settings did not load")
    assert "1 may get a comment on GitHub that an agent was asked." in out["lines"]


def test_a_double_tap_never_answers_the_question():
    """The yes opens where the finger just tapped: it is deaf until the question was up a while."""
    out = _run_focus("""
    TASKS.forEach(t => { t.kind = "issue"; t.manual_task = false }); ST = {};
    pick("o/r#1", "o/r#3"); selRun("done_close"); later -= 1000; press("Close 2"); out.double = [events.length, dialog.open];
    press("Close 2"); out.read = [events.length, dialog.open];

    events.length = 0; pick("o/r#1", "o/r#3"); selRun("done_close"); tsel.ids.add("o/r#2"); press("Close 2");  // asked again: 3 now
    later -= 1000; press("Close 3"); out.again = [events.length, dialog.open];
    """)
    assert out == {"double": [0, True], "read": [2, False], "again": [0, True]}


def test_closing_ten_issues_or_more_asks_for_the_count_typed():
    out = _run("""
    TASKS = Array.from({ length: 10 }, (_, i) => ({ id: "o/r#" + i, kind: "issue", prompt: "p" }));
    const all = new Set(TASKS.map(t => t.id)), typed = (k, n) => selPlan(k, TASKS.slice(0, n), all).typed;
    Object.assign(out, { nine: typed("done_close", 9), ten: typed("done_close", 10), agents: typed("run", 10), done: typed("done", 10) });
    """)
    assert out == {"nine": False, "ten": True, "agents": False, "done": False}


def test_the_row_keeps_four_actions_and_the_card_shares_its_gates():
    out = _run("out.row = SEL_ACTIONS.filter(a => !a.more).map(a => a.k);")
    assert out["row"] == ["done", "skip", "snooze"]  # and Copy, then More
    draw = PAGE[PAGE.index("function drawMore() {") : PAGE.index("function fillMore(")]
    assert "canAskAgent(t, st, d)" in draw and "canClose(t, st, d)" in draw

