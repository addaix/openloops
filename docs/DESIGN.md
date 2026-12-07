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
- **What makes it this app's and not the template's:** the risk level is the one coloured element of each step (run, show, discuss, refuse), and the plan's hash is set large in monospace at the top, the same 12 characters the terminal prints.
- **Default mode:** follows the system (`prefers-color-scheme`): the page carries no script, so there is no class to toggle. Both modes ship.
- **Typeface (a deliberate deviation):** the system UI stack and the system monospace. The page must make no request at all (its Content-Security-Policy is `default-src 'none'`), and embedding Geist would put fonts in the wheel for one page.

```yaml
direction: quiet-pro
fonts: {heading: "system-ui", body: "system-ui", mono: "ui-monospace", heading_weight: 600}
colour: {background: "#fbfbfb", foreground: "#18181b", accent: "#5b5bd6", destructive: "#d93036"}
levels: {run: "#1f7a4d", show: "#5b5bd6", discuss: "#b45309", refuse: "#d93036"}
shape: {radius: "7px", border: "1px", shadow: "0 1px 2px rgb(0 0 0 / .05)"}
density: comfortable
motion: none
icons: none (text labels; the page has no controls)
```

## 3. Layout

- **Archetype:** Reader (`reader`): one centred column, capped at 80 characters of prose, commands in full-width code blocks that wrap, so every character of a command is on screen (a sideways scroll hid most of a long command on a phone).
- **Screens:** one page per plan (a single issue, or a batch grouped by issue).
- **Chrome budget:** none. The header is the plan itself (issue, title, hash); the first step starts in the top 30% of a phone screen.
- **Breakpoints:** one column at every width; at 1200 px and wider the column grows to 960 px so long commands fit.

## 4. Actions and icons

Served live (`--page` at a terminal where a browser shows pages): one bar at the end of the page, after the last step and the check (not sticky: Approve is reached by reading the plan, never before it), with the question (plan id, hash, steps by level) and two labelled buttons, **Decline** (secondary) then **Approve** (the one accent), 44 px tall, kept together on a phone. Written as a file (the fallback): no control at all; the yes is typed in the terminal, and the footer says so.

## 5. Information architecture

- **Order:** what is asked (issue and title, plan id and hash, reviewed or not), what needs a named yes (steps that reach beyond the machine or cannot be undone), the steps (a batch: grouped by issue, as the terminal shows them; the run order puts steps needing his hands last), a count of steps by level in the header, the check, what stays open, what was skipped.
- **A batch:** one section per issue with its steps and check, then the steps that belong to no issue, then the skipped issues.

## 6. Interaction rules

- No script and no request; the only form is the live page's Approve and Decline, posted to its own server. Everything from an issue is escaped text, and every control or format character (a bidi override, a terminal escape) is shown as `⟨U+XXXX⟩`, as in the terminal.
- A step's level is said in words as well as colour ("discuss: needs your named yes").

## 7. Components

- **Reused:** the structure of `session_page` (one script-free file, inline style). **New here:** `plan_page.py`, because no page renders a run plan.

## 8. Do and do not

- Do: colour only the level; set commands in monospace on a muted surface; keep the hash visible at the top.
- Do not: put a control on the written file (it cannot answer), or an Approve that does not name the plan and hash it approves.

## 9. Acceptance checks

Run the design-lead skill's `ui_probe.py` on the served page (and again with `--dark`) and have the `design-critic` agent review the screenshots against this file.

- [ ] First step within the top 30% of the phone screen; no horizontal overflow; every command is fully visible without scrolling sideways.
- [ ] Text at 4.5:1 or better in both modes, including the level labels.
- [ ] At 1440 px the column is 960 px wide.
- [ ] The page makes no request (CSP `default-src 'none'`) and contains no `<script`.

## 10. Decisions

| Date | Decision | Why |
|---|---|---|
| 2026-12-07 | Direction `quiet-pro`, layout `reader`, system fonts | A reading page beside a terminal; no request allowed, so no web font |
| 2026-12-07 | Approval stays in the terminal | A page that approves needs a local server: the owner's call (addaix/openloops#254) |
| 2026-12-07 | Approve and Decline on the served page | Decided on addaix/openloops#254; the written file stays control-free |
