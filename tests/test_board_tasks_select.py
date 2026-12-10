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
const guard = () => false, canWrite = () => writable, rid = () => "abcdef";
const toast = m => toasts.push(m), render = () => { renders++ };
const UndoToast = { offerUndo: o => { offers.push(o); return 1 } };
const SNOOZES = [], SHOW_SHORT = {}, ico = () => null, el = () => ({}), tierChips = () => [], shortRef = x => x;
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
const shown = new Set(TASKS.map(t => t.id));
for (const k of ["done", "skip", "snooze", "check"]) {
  const p = selPlan(k, TASKS, shown);
  out[k] = [ids(p.targets), ids(p.left)];
}
"""
    )
    assert out["done"] == [["o/r#1", "o/r#2", "o/r#3", "o/r#4"], []]
    assert out["skip"] == [["o/r#1", "o/r#2", "o/r#4"], ["o/r#3"]]
    assert out["snooze"] == [["o/r#1", "o/r#2"], ["o/r#3", "o/r#4"]]
    assert out["check"] == [[], ["o/r#1", "o/r#2", "o/r#3", "o/r#4"]]


def test_the_tier_asks_only_for_hidden_targets_manual_done_and_checks():
    out = _run(
        TASKS
        + """
const all = new Set(TASKS.map(t => t.id)), some = new Set(["o/r#1", "o/r#2"]);
const ask = (k, picks, shown) => selPlan(k, picks, shown).ask;
out.skipShown = ask("skip", TASKS, all);
out.skipHidden = ask("skip", TASKS, some);
out.doneNoManual = ask("done", [TASKS[0], TASKS[2]], all);
out.doneManual = ask("done", TASKS, all);
out.check = ask("check", [TASKS[1]], all);
out.snooze = ask("snooze", TASKS, all);
"""
    )
    assert out == {
        "skipShown": False,
        "skipHidden": True,
        "doneNoManual": False,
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
selRun("done");                       // a manual task: it asks, and writes nothing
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
            "1 is a manual task: the Mac checks each one and closes its issue on GitHub, which Undo cannot reopen."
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


def test_undo_takes_back_only_what_still_stands():
    out = _run(
        TASKS
        + """
tsel.on = true; ["o/r#1", "o/r#3"].forEach(id => tsel.ids.add(id));
selShownIds = new Set(TASKS.map(t => t.id));
selRun("skip");
const [a, b] = events.slice();
D = { "o/r#1": { ev: a }, "o/r#3": { ev: { id: "later" } } };   // #3 was acted on since
out.result = offers[0].undo();
out.undos = events.slice(2).map(e => [e.task_id, e.action, e.undoes, e.batch === a.batch]);
writable = false;
out.offline = offers[0].undo();
"""
    )
    assert out["result"] == {"ok": True}
    assert out["undos"] == [["o/r#1", "undo", "e1", True]]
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


# ------------------------------------------------------------------- the page's wiring


def test_the_undo_bar_is_the_vendored_undo_toast_with_its_licence():
    head = PAGE[PAGE.index("<script>") : PAGE.index("</script>")]
    assert "undo-toast 0.4.1 (npm undo-toast, dist/undo-toast.global.js)" in head
    assert "MIT License" in head and "Copyright (c) 2026 Thor Whalen" in head
    assert "var UndoToast=" in head and "mountUndoToast" in head
    assert "undo-toast 0.4.1 (npm undo-toast, MIT" in PAGE[: PAGE.index("</style>")]
    assert 'UndoToast.mountUndoToast({ regionLabel: "Undo" })' in PAGE
    # one undo bar: the selection's toast is the package's, not a second hand-made one
    sel = PAGE[PAGE.index(START) : PAGE.index(END)]
    assert "UndoToast.offerUndo(" in sel and "undo-toast-" not in sel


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


def test_the_mode_ends_with_escape_and_on_leaving_the_tasks_view():
    assert 'if (e.key === "Escape" && tsel.on' in PAGE
    assert "else if (tsel.on) selEnd();" in PAGE[PAGE.index("function render() {") :]
