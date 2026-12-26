# openloops pages: design brief

*Written 2026-12-07 with the design-lead skill. This file is the design contract for the pages openloops generates on the owner's machine (today the run-plan page; `session_page` and `dashboard` predate it and follow it when next touched). The builder follows it, the design critic reviews against it, and a change of look is a change here first.*

## 1. What it is, and for whom

- **Kind:** devtool (developer tool, log or config viewer).
- **Who uses it, where:** the owner at his Mac, in a desktop browser tab opened by `ol runbook-issue --page`, while the terminal waits for his yes. The page never leaves the machine (it holds private commands, unfiltered so that he approves exactly what runs).
- **Top three tasks:** 1. See what each step will run and how risky it is. 2. See what the reviewer says changes, where, and how to undo it. 3. Confirm which plan (its hash) the terminal is asking about, then go back and answer.
- **Mode:** productive. **Personality in one word:** competent.

## 2. Look and feel

- **Direction:** Quiet pro (`quiet-pro`). Near-neutral surfaces, hairline borders, one restrained accent. Competent and out of the way.
- **Chosen by:** the lead, as the default for a devtool's reading screen. `terminal` (the first pick for the kind) was set aside on purpose: the page exists because the terminal rendering is hard to read.
- **What makes it this app's and not the template's:** what is at stake sets the look of the whole page, in three looks spaced far apart (below), and the plan's hash is set large in monospace at the top, the same 12 characters the terminal prints.
- **Default mode:** follows the system (`prefers-color-scheme`): no script sets it, so there is no class to toggle. Both modes ship.
- **Typeface (a deliberate deviation):** the system UI stack and the system monospace. The page must make no request at all (its Content-Security-Policy is `default-src 'none'`), and embedding Geist would put fonts in the wheel for one page.

```yaml
direction: quiet-pro
fonts: {heading: "system-ui", body: "system-ui", mono: "ui-monospace", heading_weight: 600}
colour: {background: "#fbfbfb", foreground: "#18181b", accent: "#5b5bd6", destructive: "#d93036"}
looks: openloops/data/stakes.json (calm: no colour; careful: amber; grave: red; light and dark, contrast tested)
shape: {radius: "7px", border: "1px", shadow: "0 1px 2px rgb(0 0 0 / .05)"}
density: comfortable
motion: none
icons: Lucide (ISC), inline svg, always beside a word
```

**The three looks (ADR-030).** The everyday page is neutral on purpose, so that a strong look still means something:

| Look | When | What is seen at a glance | Beside the buttons |
|---|---|---|---|
| calm, "Routine" | the usual plan | one muted line, or "Routine, but" and the facts that still matter in the text colour; no colour, no icon, no green, never the word "safe" | nothing more |
| careful, "Look first" | a fact worth checking, or one that is not known | an amber band with a triangle under the header, an amber edge on the step | the band again, with what the plan changes |
| grave, "Stop and read" | rare: lasting harm that cannot be fully undone, a refused step, harm to others that cannot be taken back | a filled red block with an octagon before the title, a tinted page, a thick red frame on the step: another silhouette, also in greyscale | the block again, with what the plan changes; Decline is the solid button; Approve needs a few words typed (`no undo, data`) |

At a second look, each step has a line of facts with an icon and words: undo, reach, what it could hurt, how bad at worst, and how sure the reading is when it is not sure. The facts that gave the look are bold in its colour, the others worth knowing are in the text's colour, the mild ones muted.

## 3. Layout

- **Archetype:** Reader (`reader`): one centred column, capped at 80 characters of prose, commands in full-width code blocks that wrap, so every character of a command is on screen (a sideways scroll hid most of a long command on a phone).
- **Screens:** one page per plan (a single issue, or a batch grouped by issue).
- **Chrome budget:** none. The header is the plan itself (issue, title, hash) and its look; in the top 30% of a phone screen starts the first step on a calm page, and what is at stake on the others.
- **Breakpoints:** one column at every width; at 1200 px and wider the column grows to 960 px so long commands fit.

## 4. Actions and icons

Served live (`--page` at a terminal where a browser shows pages): one bar at the end of the page, after the last step and the check (not sticky: Approve is reached by reading the plan, never before it), with the question (plan id, hash, steps by level) and two labelled buttons, **Decline** (secondary) then **Approve** (the one accent), 44 px tall, kept together on a phone. A careful or grave plan repeats its look and what it changes right above the buttons, where the answer is given. Written as a file (the fallback): no control at all; the yes is typed in the terminal, and the footer says so.

## 5. Information architecture

- **Order:** what is asked (issue and title, plan id and hash, reviewed or not) and what is at stake (a grave plan: what is at stake first), what needs a named yes (steps that reach beyond the machine or cannot be undone), the steps (a batch: grouped by issue, as the terminal shows them; the run order puts steps needing his hands last), a count of steps by level in the header, the check, what stays open, what was skipped.
- **A batch:** one section per issue with its steps and check, then the steps that belong to no issue, then the skipped issues.

## 6. Interaction rules

- The written file has no script and makes no request. The live page has one form, Approve and Decline, posted to its own server, and one script, which asks that server whether the question is still open and, when it is not, puts "This page has expired" and the command for a new page where the buttons were (as long as the tab stays loaded; reloaded after the command has ended, it gets the browser's own connection error). Everything from an issue is escaped text, and every control or format character (a bidi override, a terminal escape) is shown as `⟨U+XXXX⟩`, as in the terminal.
- A step's level (what the rules allow) is said in words, without colour ("discuss: needs your named yes"); its look (what is at stake) has the colour, always with a word and a shape.
- The typed words of a grave plan are a step more, checked by the page's server too; Decline never asks for them, and the terminal's typed yes is unchanged.

## 7. Components

- **Reused:** the structure of `session_page` (one script-free file, inline style). **New here:** `plan_page.py`, because no page renders a run plan; `stakes.py` (what is at stake, from the rules and the reviewer) and `stake_cues.py` (its band, chips, line of text and css, for any approval surface), both over `data/stakes.json`.

## 8. Do and do not

- Do: keep colour for what is at stake; set commands in monospace on a muted surface; keep the hash visible at the top.
- Do not: put a control on the written file (it cannot answer), or an Approve that does not name the plan and hash it approves.
- Do not: colour the calm look, call anything safe, add a fourth look, or hold a step's look down because strong ones have become common (review the rules instead: `ol runbook-looks`).

## 9. Acceptance checks

Run the design-lead skill's `ui_probe.py` on the served page (and again with `--dark`) and have the `design-critic` agent review the screenshots against this file.

- [ ] Within the top 30% of the phone screen: the first step on a calm page, the band that says what is at stake on the others. No horizontal overflow; every command is fully visible without scrolling sideways.
- [ ] Text at 4.5:1 or better in both modes, including every look's words (tested from the data); each look can be told from the others in greyscale.
- [ ] At 1440 px the column is 960 px wide.
- [ ] The written file and the expired page make no request (CSP `default-src 'none'`) and contain no `<script`; the live page has only its own nonced script, which talks only to its own server.

## 10. Decisions

| Date | Decision | Why |
|---|---|---|
| 2026-12-07 | Direction `quiet-pro`, layout `reader`, system fonts | A reading page beside a terminal; no request allowed, so no web font |
| 2026-12-07 | Approval stays in the terminal | A page that approves needs a local server: the owner's call (addaix/openloops#254) |
| 2026-12-07 | Approve and Decline on the served page | Decided on addaix/openloops#254; the written file stays control-free |
| 2026-12-24 | Three looks from what is at stake replace the level's four colours; a grave plan is approved by typing a few words | ADR-030: the same orange covered a grant one command takes back and data gone for good, so it said nothing |

---

# The phone board (`openloops/data/board/index.html`): design brief

*Written 2026-12-08 with the design-lead skill (#336), after a visual-designer and a ux-expert read of the measured page. It covers the Tasks view; the Run, Decide, Runs, Pile and Phone kit views follow it when next touched.*

## B1. What it is, and for whom

- **Kind:** a personal work queue (list of items to act on). **Who, where:** the owner, mostly on an iPhone away from a terminal, sometimes at a desktop. About 500 tasks are on the board.
- **Top three tasks:** 1. Find one task he knows exists (title words, repo, a ref like `_private-issues#275`, a pasted issue link). 2. Narrow to what he can do now. 3. Act on one card with one tap.
- **The trust rule:** no default hides a task still to do, and the page always says how many tasks are shown of how many, and how many the board holds by status (including the ones it leaves out as not for him).

## B2. Look and feel

Unchanged from the board's existing identity: Atkinson Hyperlegible Next for text, Familjen Grotesk for headings, JetBrains Mono for refs and commands, the existing light and dark palettes. Icons: a small inline Lucide sprite (ISC), one set, every icon-only control named (`aria-label`). Tier badges are a coloured dot and a sentence-case word on a neutral pill, so filled accent means only "the primary action".

## B3. Layout (Tasks view)

- **The bar (sticky):** the view switcher, the search field ("Search N tasks"; where that does not fit, the same without its count, or "Search", #541; 17 px so iOS does not zoom), the Filter-and-sort button with a count badge (hidden from 1200 px, where the filters are a panel that keeps its scroll and the focus after a tick, #541). `/` or Cmd/Ctrl-K focuses the search.
- **Above the list (scrolls away):** the status segment (To do, Maybe, Snoozed, Done, Skipped, each with its count under the current search and filters); then "N of M to do", the applied filters as removable pills joined by "and", and Clear all.
- **The list:** 60 cards, then "Show 60 more (k not shown yet)"; the board total line closes the list.
- **From 840 px (#339):** list and detail. On the left, one row per task (its title on two lines at most, then its tier chip, the ref and minutes in mono); on the right, the selected task's card in full, its title at the largest size, sticky as the list scrolls. The first task is selected until another is picked; up and down arrows move along the rows.
- **The selection mode (#355):** Select, beside the count, turns the list into rows whose whole surface is a checkbox. On a phone the mode replaces the status and count rows: one row pinned under the bar (✕ to cancel, "3 selected · 1 not shown", All or None) and one row of actions docked at the bottom (Done, Skip, Snooze…, Copy, More, icon over label); from 840 px both sit in the detail pane. Each action is the card's own over the picks it applies to, and says "Check 2 of 5" when it applies to fewer. Skip and Snooze act at once and offer one Undo for the whole batch (the `undo-toast` package, vendored, in the board's inverse surface). Done asks first when it would speak on GitHub (a comment on each issue outside the read-only orgs, a manual task's issue closed), Check it and Have an agent do it always ask (they start agents), Done & close issues always asks and from ten issues up wants the count typed, and any action that would reach a pick hidden by the search, filters or status asks: a dialog of the page that states the count, focuses Cancel, and hears no yes in its first 0.7 s (its yes opens under the finger that asked). Copy gives every pick's reference in one text. More (#373) holds Check it, Have an agent do it and, last, Done & close issues; with exactly one task picked it also offers what means something for one task: Add note, Copy prompt or run line, Open on GitHub, Ask the session. Escape, ✕ or leaving the view ends the mode.
- **From 1200 px:** the filters and the order are a panel that stays open on the left of the list, in a 1440 px wrap: the same controls as the sheet, without its Show button.
- **Sheets (#466):** the filter sheets, the plan, More and the selection's question come up from the bottom on a phone. While one is open the page behind it does not move. A swipe down closes it, from the grabber or from its content when that is at its top; so do its ✕ (Cancel, in the question) and a press beside it. The filter sheets and the plan are also a step of the history, so Back closes them and stays in the view, and their title and ✕ stay in sight while they scroll (#535). The grabber is drawn by the code that answers the swipe (`sheetgrab`, vendored), never in the page's css, and only while the panel is at the bottom edge. A redraw changes a sheet's content, never the panel, so it keeps its scroll and the finger on it. The page behind takes no key either; the undo toast above a sheet stays in use.
- **Type (#339):** four sizes, `--fs-1` to `--fs-4` (13, 15, 17, 20 px); inputs use 17 px.

## B4. The card

- **Always visible:** one meta line (tier, minutes, the ref as the link to GitHub, age, unblocks, flags), the title (two lines at most), one line of the ask, the type's content (a decision's options as answer buttons, the recommended one filled and captioned; a run line on one line; a prompt's first three lines), and one footer row.
- **The footer:** the one primary action for the card's type (Copy run line, Copy prompt, Do what's recommended, Open), Done, and `⋯`. A decision's options are its primary action, so its footer holds only `⋯`.
- **`⋯` More:** a dialog (a bottom sheet on a phone) titled with the ref: Done (for decisions), Skip, Snooze… (whose times replace the list, with Back), Add note, Have an agent do it, Copy prompt or run line, Open on GitHub, Ask the session, Check it, Copy reference, and last, apart and in the warning colour, Close anyway / Done & close issue.
- **The note:** hidden until "Add note"; a saved draft keeps it open (a hidden draft would ride along with the next tap unseen). Post note or Discard note.
- **Details:** tapping the title opens everything else the card knows (the full ask, the decision in full, the run line and command, review, unblocks, stale-body warnings, last check, labels, links).

## B5. Filters, search and order

- **Filter and sort** opens a sheet: the order (Suggested, Quickest first, Newest, Oldest, Unblocks most, Repo), then Kind, How it is done, Opened, Time, Org, and under "More groups" the board's other facet families. Within a group a task may match any ticked value, across groups it must match every group: said in words in the sheet, and the pills say "or" and "and". Counts are conjunctive and recomputed on every change.
- **Search** covers every status: words must all match (id and repo hits rank above title, title above body); a ref or pasted link that names one task shows it first whatever the status and filters ("Found by its ref: it is in Snoozed"); other matches in other statuses are offered as "2 in Done".
- **The address holds the view** (`#tasks?q=&st=&s=&f=family:v~v|…`): typing and ticking replace the entry, a committed change pushes one, so Back undoes a filter. Old `?opened=week` links still open that view.

## B6. Acceptance checks

- [ ] Phone: controls end and the first card starts within the top 30%; no control under 44 px except the inline ref link; no sideways scroll.
- [ ] A non-decision card shows at most three controls; no always-open note field.
- [ ] The default view's count equals the number of tasks to do on the board.
- [ ] Back after closing the sheet returns to the unfiltered view.
- [ ] A drag over an open sheet, or beside it, leaves the page behind where it was (`tests/test_board_sheets.py`, a touch screen in a real browser).
- [ ] Both modes at 4.5:1 or better for enabled text.

## B7. Decisions

| Date | Decision | Why |
|---|---|---|
| 2026-12-08 | Status is a segment, not a filter in the sheet | The stage he is in is the one choice he makes every visit (ux-expert); one row is within the phone budget |
| 2026-12-08 | Default: To do, every tier | The old default left out `mac-only` (61 tasks) and said no filter was on |
| 2026-12-08 | "Runnable by command" becomes Kind = Command; picking for a run plan stays in the Run view | Two surfaces for one list (SF-31) |
| 2026-12-08 | Impact sort is named "Unblocks most" | `impact` on a task means reversibility; the sort counts what closing it frees |
| 2026-12-08 | Desktop list-and-detail and a selection mode are follow-ups | They change the view's structure; this change keeps it |
| 2026-12-10 | List and detail from 840 px, the filter panel from 1200 px, four type sizes; the selection mode stays a follow-up (#355) | #339; a list row carries the tier chip, so what he can do now shows without opening a card |
| 2026-12-10 | The Tasks view selects (#355): Done, Skip, Snooze and Check it over the picks; Undo for what one Undo takes back, a question with the count for the rest | The tier follows tw-frontend-ux's selection rules: a batch Done speaks on GitHub (a comment per issue, a manual task closed), which Undo retracts but cannot unsend, and Check it starts an agent, a cost Undo cannot refund; so both ask. On a phone the mode replaces the status and count rows so the first pick starts within the top quarter. Have an agent do it and Close anyway have no batch form yet (each is costly; #373) |
| 2026-12-10 | The Pile stays one 720 px column on a wide window; the status segment stays above the three columns | Deferred from #339's design review: the pile is short and read top to bottom; moving the segment over the list is a layout change of its own |
| 2026-12-23 | One reminder's page (`#needs?loop=ID`) has its links, then Done (primary) and Snooze…, whose times replace the row; before the tap is applied it says so and offers Undo | A reminder on the phone links here: "copy the done command" is no use without a terminal. No confirmation: Undo takes it back |
| 2026-12-10 | A Needs me view, first in the switcher and the default when the board has `needs-me.json` (#387) | One ranked list across reminders, decisions, tasks, asks and captures is the view he opens; Tasks stays the full list. A section per tier with five rows each (Show all), jump chips for the tiers, a task row opening its card, so acting stays on the card he knows |
| 2026-12-26 | Every sheet takes its behaviour from `sheetgrab` (#466): the page held still, the swipe down, the grabber | One small library, tried with a finger in Chromium, WebKit and Firefox, instead of a lock written here; the look is unchanged but for the grabber |
| 2026-12-26 | The selection's row is four actions and More; Check it moved into More with the two new batch actions (#373) | Four and More is the most a phone row holds. The new ones are rare and costly, so a menu and a question with the count stand before them. Closing asks for the count typed from ten issues up: Undo reopens them, but it cannot unsend ten comments |
| 2026-12-26 | A tick box is drawn by the page, as the selection's rows draw theirs: an outline, filled only when ticked (#535) | The browser's own box is a grey fill in the dark theme, close to a ticked one at a glance; drawn with borders, so it shows in forced colours too |
| 2026-12-26 | The switcher's Pile entry is a link to the Pile page, "Pile · 3", with a way back (#463) | One page shows the pile and writes its events, so two do not drift. A board published as an Artifact has no Pile page beside it, so it shows no link |
| 2026-12-26 | The Run view's summary follows the Tasks view's (#544): "Filters (N)", the count and "Select all" on one line, the filters on a row of their own that wraps, the order in the sheet with a removable "Sort: …" pill | The line scrolled sideways on a phone, so "Select all" was cut and the two filters that are on from the start were out of sight. Their pills leave the family's name out ("Ready or Not read") so both share one row at 390 px; the full words are in the sheet and in what a screen reader says |
| 2026-12-26 | A close that needs the person's word asks on the card, with a line at its left and one filled button, in place of Done (#546) | A red internal sentence said why nothing happened and offered nothing to do. The question stands where the finger just was, and is asked once |
| 2026-12-26 | A note that was sent leaves one line on its card: where it went, that no agent acts on it, and an unfilled "Have an agent do it" (#546) | A note that holds an instruction read as if somebody would follow it. The line goes once an agent is asked, the task is in a run plan or it is settled; while a question is open the button stays away, so that the answer starts the work |
| 2026-12-26 | Work that came back sits on its card with a line at its left, who declined and why, and two buttons (#546) | The card read "answered" while nobody did it. The answer buttons, the note box and the receipt line stay away until the answer is taken back, on Tasks, Decide and Runs, so one card asks one thing and has one filled button. Work that came back comes first in the suggested order, and its row on a wide screen says "Not done" |
