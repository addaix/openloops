"""The board's Tasks view (#336): search, filters, sort and the address, run under node.

The page's pure block (between its two markers) is executed as it ships, with the page's
own constants; only ``stOf`` (the status derived from the store's events) and the facet
families are given here.
"""

import json
import re
import shutil
import subprocess

import pytest

from openloops import board
from openloops.facets import families_payload

PAGE = (board.board_dir() / "index.html").read_text(encoding="utf-8")
START = "/* ---------- the Tasks view: find, narrow, order (#336)"
END = "/* ---------- end of the Tasks view's pure part ---------- */"


def _line(prefix: str) -> str:
    """The page's one-line definition starting with *prefix*."""
    m = re.search("^" + re.escape(prefix) + ".*$", PAGE, re.M)
    assert m, prefix
    return m.group(0)


def _run(tasks, body: str):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed: the behaviour check needs it")
    consts = "\n".join(
        _line(p)
        for p in (
            "const SHOWS =",
            "const TIERS =",
            "const TIER_LABEL =",
            "const openedDay =",
            "const NEVER_BULK =",
            "const bulkAcceptable =",
            "function score(t)",
        )
    )
    script = (
        consts
        + f"\nconst FAMILIES = {json.dumps(families_payload())};"
        + "\nconst facetVals = (t, k) => t.facets?.[k] || [];"
        + "\nconst stOf = t => t._st || 'todo';"
        + f"\nconst TASKS = {json.dumps(tasks)};"
        + "\n"
        + PAGE[PAGE.index(START) : PAGE.index(END)]
        + "\nconst ids = v => v.shown.map(t => t.id);"
        + "\nconst out = {};\n"
        + body
        + "\nconsole.log(JSON.stringify(out));"
    )
    res = subprocess.run([node, "-e", script], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


def _t(n, **kw):
    base = {
        "id": f"o/r{n % 3}#{n}",
        "org": "o",
        "repo": f"r{n % 3}",
        "title": f"Task {n}",
        "ask": f"Do thing {n}",
        "tier": "tap",
        "minutes": n,
        "created": "2026-11-01",
        "facets": {"org": ["o"], "time": ["short"]},
    }
    return {**base, **kw}


TASKS = [
    _t(1, title="Rotate the deploy key", tier="mac-only", minutes=30),
    _t(
        2,
        decision={
            "question": "Publish?",
            "options": ["Yes", "No"],
            "recommendation": "Yes",
        },
        unblocks=["o/r0#9", "o/r1#8"],
    ),
    _t(3, prompt="Do it in Chrome", created="2026-12-07"),
    _t(4, run="cd ~ && ol runbook-issue o/r1#4", command="make x", _st="done"),
    _t(
        275,
        id="thorwhalen/_private-issues#275",
        repo="_private-issues",
        org="thorwhalen",
        title="Enrol in the Apple developer programme",
        _st="snoozed",
        facets={"org": ["thorwhalen"], "time": ["long"]},
    ),
]


def test_the_default_view_hides_nothing_still_to_do():
    """The old default left the mac-only tier out and said nothing: every to-do task shows."""
    out = _run(
        TASKS,
        "const v = tasksView(TASKS, TASKS_DEFAULT); out.ids = ids(v); out.n = v.inStatus;"
        " out.hash = tasksToHash(TASKS_DEFAULT);",
    )
    assert out["ids"] == ["o/r1#1", "o/r2#2", "o/r0#3"] or set(out["ids"]) == {
        "o/r1#1",
        "o/r2#2",
        "o/r0#3",
    }
    assert out["n"] == 3 and out["hash"] == "#tasks"


def test_search_matches_words_refs_and_pasted_links_whatever_the_status():
    out = _run(
        TASKS,
        """
        const q = s => tasksView(TASKS, { ...TASKS_DEFAULT, q: s });
        out.word = ids(q("deploy"));
        out.both = ids(q("deploy rotate"));
        out.none = ids(q("deploy publish"));
        const r = q("_private-issues#275"); out.ref = [ids(r), r.pinned && r.pinned.id];
        out.hash = q("#275").pinned?.id;
        out.url = q("https://github.com/thorwhalen/_private-issues/issues/275#issuecomment-1").pinned?.id;
        const e = q("make"); out.elsewhere = [ids(e), e.otherStatus];
        out.ranked = ids(q("r1"));
        """,
    )
    assert out["word"] == ["o/r1#1"]
    assert out["both"] == ["o/r1#1"] and out["none"] == []
    # A ref names one task: it is shown although it is snoozed and the view is To do.
    assert out["ref"] == [
        ["thorwhalen/_private-issues#275"],
        "thorwhalen/_private-issues#275",
    ]
    assert out["hash"] == out["url"] == "thorwhalen/_private-issues#275"
    # A word match in another status is counted, not shown.
    assert out["elsewhere"] == [[], {"done": 1}]
    # An id or repo hit ranks above a title hit.
    assert out["ranked"][0] == "o/r1#1"


def test_filters_are_or_within_a_family_and_and_across_with_conjunctive_counts():
    out = _run(
        TASKS,
        """
        const v = f => ids(tasksView(TASKS, { ...TASKS_DEFAULT, f }));
        out.or = v({ kind: ["decision", "prompt"] });
        out.and = v({ kind: ["decision", "prompt"], tier: ["mac-only"] });
        out.counts = familyCounts(TASKS, { ...TASKS_DEFAULT, f: { kind: ["prompt"] } }, "kind");
        out.status = familyCounts(TASKS, TASKS_DEFAULT, "status");
        out.kinds = KINDS.map(k => k.value);
        """,
    )
    assert sorted(out["or"]) == ["o/r0#3", "o/r2#2"]
    assert out["and"] == []
    # The kind family's own counts ignore its own selection (what ticking another value would add).
    assert out["counts"]["decision"] == 1 and out["counts"]["prompt"] == 1
    assert out["status"] == {"todo": 3, "done": 1, "snoozed": 1}
    assert {"decision", "manual", "prompt", "command", "pr"} <= set(out["kinds"])


def test_each_order_sorts_as_named():
    out = _run(
        TASKS,
        """
        const by = s => ids(tasksView(TASKS, { ...TASKS_DEFAULT, s }));
        for (const s of ["quickest", "newest", "oldest", "impact", "repo"]) out[s] = by(s);
        """,
    )
    assert out["quickest"] == ["o/r2#2", "o/r0#3", "o/r1#1"]
    assert out["newest"][0] == "o/r0#3"
    assert out["impact"][0] == "o/r2#2"
    assert out["repo"] == ["o/r0#3", "o/r1#1", "o/r2#2"]


def test_the_view_round_trips_through_the_address_and_old_links_still_work():
    out = _run(
        TASKS,
        """
        const v = { q: "deploy key", st: "done", s: "quickest", f: { kind: ["decision", "prompt"], tier: [] } };
        const h = tasksToHash(v); out.h = h; out.back = tasksFromHash(h);
        out.junk = tasksFromHash("#tasks?f=nosuch:x|kind:pr&st=bogus&s=bogus");
        out.legacy = legacyTasksHash("?opened=week&show=snoozed");
        out.legacy7 = tasksFromHash(legacyTasksHash("?opened=7d"));
        out.none = legacyTasksHash("?x=1");
        """,
    )
    assert out["back"] == {
        "q": "deploy key",
        "st": "done",
        "s": "quickest",
        "f": {"kind": ["decision", "prompt"]},
    }
    assert out["junk"] == {
        "q": "",
        "st": "todo",
        "s": "suggested",
        "f": {"kind": ["pr"]},
    }
    assert tuple(out["legacy"].split("?")) == (
        "#tasks",
        "st=snoozed&s=newest&f=opened%3Aweek",
    )
    assert out["legacy7"]["f"] == {"opened": ["7d"]} and out["legacy7"]["st"] == "todo"
    assert out["none"] is None


def test_opened_windows_start_on_a_local_monday_and_count_back():
    out = _run(
        [],
        """
        const now = new Date(2026, 11, 9, 15, 0);   // a Wednesday afternoon
        out.week = openedSince("week", now).toString();
        out.d7 = openedSince("7d", now).getDate();
        out.inn = openedIn({ created: "2026-12-07" }, now);
        out.old = openedIn({ created: "2026-10-01" }, now);
        """,
    )
    assert out["week"].startswith("Mon Dec 07 2026 00:00")
    assert out["d7"] == 2
    assert out["inn"] == ["week", "7d", "30d"] and out["old"] == []


def test_each_card_type_gets_one_primary_action():
    out = _run(
        [],
        """
        out.k = [
          { decision: { options: ["a", "b"], recommendation: "a" } },
          { decision: { recommendation: "free text" } },
          { run: "ol runbook-issue x", prompt: "p" },
          { prompt: "p" },
          {},
        ].map(primaryAction);
        """,
    )
    assert out["k"] == ["answer", "accept", "run", "prompt", "open"]


def test_the_card_keeps_its_secondary_actions_in_more_and_the_note_on_demand():
    """Static checks of the card: one footer row, the rest in the More dialog, no
    always-open note field (a draft keeps it open, so it is never sent unseen)."""
    card = PAGE[PAGE.index("function card(t) {") : PAGE.index("function cardDetails(")]
    assert 'el("div", { class: "foot" }' in card
    assert "noteOpen.has(key) || draftOf(key).trim()" in card
    assert "Copy reference" not in card and "Snooze" not in card
    more = PAGE[
        PAGE.index("function drawMore() {") : PAGE.index("function tasksSheet(")
    ]
    for label in (
        "Skip",
        "Snooze…",
        "Add note",
        "Ask the session about it",
        "Copy reference",
    ):
        assert f'"{label}"' in more
    assert '<dialog id="more"' in PAGE
    # Every icon the page draws exists in the sprite.
    used = set(re.findall(r'ico\("([a-z0-9-]+)"\)', PAGE))
    defined = set(re.findall(r'<symbol id="i-([a-z0-9-]+)"', PAGE))
    assert used <= defined, used - defined


def test_a_recommendation_written_a_little_differently_still_fills_its_option():
    """The recommended option is filled and captioned when the recommendation names it with a
    ref or brackets added; a free-text one that names no option gets its own button."""
    out = _run(
        [],
        """
        const o = ["Publish under MIT once the hold lifts", "Keep private"];
        out.r = [
          recOption("Publish under MIT once the hold (_equerry#13) lifts", o),
          recOption("Keep private", o),
          recOption("keep private.", o),
          recOption("Ask the client first", o),
          recOption("Keep", ["Keep it", "Keep the old one"]),
          recOption("", o),
        ];
        """,
    )
    assert out["r"] == [
        "Publish under MIT once the hold lifts",
        "Keep private",
        "Keep private",
        None,
        None,
        None,
    ]


def test_the_pile_search_matches_words_and_numbers_folded():
    """The Pile tab's search (#339): every token in an item's number or words."""
    out = _run(
        TASKS,
        """
        const items = [{ number: 12, words: "Réviser le café\\nsecond line" }, { number: 7, first: "Call the bank" }];
        const hit = q => items.filter(r => pileMatch(r, queryTokens(q))).map(r => r.number);
        out.accent = hit("cafe"); out.second = hit("second"); out.num = hit("#12");
        out.both = hit("call bank"); out.none = hit("call cafe"); out.all = hit("");
        """,
    )
    assert out["accent"] == [12] and out["second"] == [12] and out["num"] == [12]
    assert out["both"] == [7] and out["none"] == [] and out["all"] == [12, 7]


def test_the_page_uses_one_type_scale_of_four_sizes():
    """#339: every font size on the page is one of the four steps."""
    sizes = set(re.findall(r"--fs-\d:\s*(\d+)px", PAGE))
    assert sizes == {"13", "15", "17", "20"}
    css = PAGE[: PAGE.index("</style>")]
    loose = re.findall(r"font(?:-size)?:[^;}]*?\b\d*\.?\d+(?:rem|px)\b(?!/)", css)
    loose = [x for x in loose if "/20px" not in x]  # a line height, not a size
    assert loose == [], loose
    inline = re.findall(
        r"font-size:\s*[\d.]+(?:rem|px|em)", PAGE[PAGE.index("</style>") :]
    )
    assert inline == []


def test_a_pile_batch_names_and_confirms_picks_hidden_by_the_search():
    """Drop and Delete act on every pick, the hidden ones too: the step says how many
    are hidden and asks once before writing (#339 review)."""
    sel = PAGE[
        PAGE.index("if (pileSelecting) {") : PAGE.index("} else if (rows.length > 1)")
    ]
    assert "Why drop ${k}${hiddenNote}?" in sel
    assert (
        'sure("Drop") && pileWriteMany' in sel
        and 'sure("Delete") && pileWriteMany' in sel
    )
    # a second tap, never confirm(): the claude.ai frame the board runs in ignores dialogs
    assert "confirm(" not in PAGE and "Tap again" in sel
    # the arm answers one toast: same action, same picks, same search
    assert "armKey" in sel and "pileArmed.key === armKey" in sel
    assert 'if (drop(reason)) setDraft("pile-drop-batch"' in sel


# ---------------------------------------------------- #359: the wide-window review's follow-ups


def _pile_selection():
    return PAGE[
        PAGE.index("if (pileSelecting) {") : PAGE.index("} else if (rows.length > 1)")
    ]


def test_back_from_a_batch_drop_disarms_it():
    """#359 item 1: an arm made on the reasons does not survive Back."""
    assert (
        'onclick: () => { pileSelDrop = false; pileArmed = null; render() } }, "Back"'
        in _pile_selection()
    )


def test_an_expired_arm_redraws_so_its_label_goes():
    """#359 item 2: the arm and the redraw that clears its label use the one window."""
    sel = _pile_selection()
    assert "Date.now() - pileArmed.at < PILE_ARM_MS" in sel
    assert "setTimeout(render, PILE_ARM_MS + 100)" in sel
    assert "60000" not in sel and "const PILE_ARM_MS = 60000;" in PAGE


def test_no_render_lands_inside_a_tap():
    """#359 item 3: a render between mousedown and mouseup replaces the button under the
    pointer and loses the click; render() waits for the press to end, and a press that
    never ends (the window lost focus, a context menu) is let go of. #372: the press is
    the mouse events', so a pen through the mouse path is held too, and a tap is not."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed: the behaviour check needs it")
    block = PAGE[
        PAGE.index("let pointerDown = false") : PAGE.index("function noteBox(")
    ]
    head = PAGE[PAGE.index("function render() {") :].splitlines()[1].strip()
    assert head.startswith("if (pointerDown) { renderOnUp = true; return }")
    assert PAGE.count("if (needsRender) renderAfterTap()") == 2
    script = (
        "const on = {}, timers = [], window = {}; let renders = 0;\n"
        "const addEventListener = (type, fn) => { on[type] = fn };\n"
        "const setTimeout = fn => { timers.push(fn) };\n"
        "const render = () => { if (pointerDown) { renderOnUp = true; return } renders++ };\n"
        + block
        + """
const out = {}, run = () => timers.splice(0).forEach(f => f());
on.mousedown(); renderAfterTap(); run(); out.whileDown = renders;  // its timer fires mid-press: it waits
on.mouseup(); run(); out.afterUp = renders;
on.pointerup(); run(); out.noSecond = renders;
renderAfterTap(); run(); out.noPointer = renders;
for (const end of ["pointercancel", "contextmenu"]) { on.mousedown(); render(); on[end](); run() }
on.mousedown(); render(); on.blur({ target: window }); run();
out.ends = renders;
on.mousedown(); on.blur({ target: {} }); renderAfterTap(); run(); out.textareaBlur = renders;  // mid-press: still waits
on.mouseup(); run();
on.mousedown(); on.blur({ target: window }); renderAfterTap(); run(); out.letGo = renders;  // a press that never ended
on.pointerdown?.({ pointerType: "touch" }); render(); out.touch = renders;  // a tap's click comes later: never wait
// #372: a pen through the mouse path sends mousedown at the press: held like a mouse until its mouseup
on.pointerdown?.({ pointerType: "pen" }); on.mousedown(); render(); out.penDown = renders;
on.pointerup({ pointerType: "pen" }); on.mouseup(); run(); out.penUp = renders;
// a tap: pointerdown, then (a later task) mousedown, mouseup, click together; a render before them is not held
on.pointerdown?.({ pointerType: "touch" }); on.pointerup({ pointerType: "touch" }); render(); out.tapBlur = renders;
on.mousedown(); on.mouseup(); run(); out.tapClick = renders;
// #446: a drag of a link or of text ends with dragend alone
on.mousedown(); render(); out.dragging = renders; on.dragend(); run(); out.dragEnd = renders;
console.log(JSON.stringify(out));
"""
    )
    out = json.loads(
        subprocess.run(
            [node, "-e", script], capture_output=True, text=True, check=True
        ).stdout
    )
    assert out == {
        "whileDown": 0,
        "afterUp": 1,
        "noSecond": 1,
        "noPointer": 2,
        "ends": 5,
        "textareaBlur": 5,
        "letGo": 7,
        "touch": 8,
        "penDown": 8,
        "penUp": 9,
        "tapBlur": 10,
        "tapClick": 10,
        "dragging": 10,
        "dragEnd": 11,
    }


def test_one_hidden_pick_is_worded_as_one():
    """#359 item 4: never "all 1"."""
    sel = _pile_selection()
    assert (
        "k === 1 ? `It is hidden by the search: tap ${verb} again to ${verb.toLowerCase()} it`"
        in sel
    )


def test_a_redraw_of_the_more_dialog_keeps_the_focus_in_it():
    """#359 item 5: drawMore puts the focus back on the row it replaced, never on the body."""
    draw = PAGE[
        PAGE.index("function drawMore() {") : PAGE.index("/* --- Filter and sort")
    ]
    assert (
        "(dl.contains(document.activeElement) ? document.activeElement.textContent : null)"
        in draw
    )
    assert "focus({ preventScroll: true })" in draw
    assert 'moreRefocus = "Snooze…"' in draw and "moreRefocus ??" in draw
    assert (
        "controls.find(c => c.textContent === had)" in draw
        and "if (had !== null && dl.open)" in draw
    )


def test_a_press_is_held_from_mousedown_only_and_a_drag_ends_it():
    """#372 review: the stub's `pointerdown` rows mean something only while the page does
    not listen to it; a drag of a link or text in WebKit ends with `dragend`, not mouseup."""
    block = PAGE[
        PAGE.index("let pointerDown = false") : PAGE.index("function noteBox(")
    ]
    assert "pointerdown" not in block.replace("pointerDown", "")
    assert '"dragend"]) addEventListener(type, pressEnded, true)' in PAGE
