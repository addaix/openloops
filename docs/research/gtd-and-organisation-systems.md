# Getting Things Done and other personal organisation systems, for an agent-run task system

Research report, deep tier, 2026-11-19. Design question: how a reminders and task system in which AI agents (coding agents and a secretary agent) capture, clarify and organise for one person should implement GTD, and which mechanisms to borrow from other systems. No private material was used. Companion to the in-house reminders report [1], whose sections on prospective memory, implementation intentions, offloading, timing rules and escalation are not repeated here.

**See also:** crowsnest's research on triage for a many-session report, which applies GTD and inbox UX to the live-session page ([triage-ux.md](https://github.com/addaix/crowsnest/blob/main/crowsnest/data/skills/crowsnest-report/references/triage-ux.md)), and [the note on the two reviews](../reviews.md): `ol review` here, the review band there.

## Summary and recommendation

**Main finding.** GTD is a set of *lists plus one review ritual*, and the ritual is what fails: practitioners report the Weekly Review is the step they drop, after which the lists go stale and trust collapses [2][3][4] (anecdotal: no empirical study of GTD adherence was found, and the one scholarly treatment is theoretical [5]). An agent-run system can fix exactly that failure, because the clerical half of every GTD step (capture, sorting, staleness checks, preparing the review) is work agents do well, while the half that makes the system trusted (deciding what you are committed to) must stay with the person.

**Default GTD core (recommendation).** One `Item` record with a state (`in`, `next`, `waiting`, `scheduled`, `someday`, `reference`, `done`, `dropped`), and a separate `Project` record (an outcome needing more than one action [6], with sequential or parallel ordering, an `on_hold` status and a per-project review interval, as in OmniFocus [7][8]). Every list in GTD is a saved view over these, not a separate store. Keep **defer date** (when it becomes available) and **due date** (hard deadline) as separate fields: every mature tool converged on the split (OmniFocus defer/due, Things When/Deadline, Todoist date/deadline in 2025, org SCHEDULED/DEADLINE, Taskwarrior wait/scheduled/due) [7][9][10][11][12]. Add the one thing GTD lacks and openloops already has: a **defer-until-condition** (`available_when`, an event or predicate) and a **`done_when` evidence predicate** [13][1].

**Best-of additions.** (1) Bullet Journal's *migration*: an item carried forward N times must be re-decided, not silently carried [14]; (2) a WIP limit on started projects (Personal Kanban) [15]; (3) a closed daily list of at most three outcomes (Forster's closed lists, Agile Results' Rule of 3, Ivy Lee) [16][17][18]; (4) Newport's honest time check: today's chosen list must fit the calendar's free time [19][20]; (5) PARA's *areas* as standing responsibilities that a review checks for missing projects [21]; (6) an explicit importance-versus-urgency check in the review, because people pick urgent over important even when the urgency is spurious [22].

**Agent/person split.** Agents capture (always with source and quote), propose a clarification (outcome, next action, context, energy, minutes, list), file it, do two-minute work within their own authority, track Waiting For, and prepare the Weekly Review packet. The person accepts or rejects proposals, decides every commitment (start, defer, drop a project, someday to active), and chooses what to do now from a short suggested list. Nothing is ever deleted by an agent: `dropped` needs a reason and shows up in the next review. These rules follow the trust literature: calibrated trust [23], false alarms produce disuse [24], and people keep using an imperfect algorithm if they can modify its output [25].

## 1. GTD, precisely

### 1.1 The five steps

Since the 2015 revised edition [26] the five steps are **Capture, Clarify, Organize, Reflect, Engage** [27]. The first edition (2001) called them collect, process, organize, review and do; the forum account of the change says the new names came into GTD courses in 2014 and were partly chosen because the old ones translated badly [27] (a forum claim, not a statement by Allen).

| Step | What it does | Output |
|---|---|---|
| Capture | Collect everything that has your attention ("stuff") into a few trusted in-baskets, outside your head | A full In list |
| Clarify | For each item, decide what it is and whether it is actionable, and if so the next action (decision tree, 1.2) | Each item has a decision |
| Organize | Put the result where it belongs (lists, 1.3) | Items on the right list |
| Reflect | Review the lists often enough to trust them: daily calendar and actions, weekly everything (1.4) | A current, trusted system |
| Engage | Choose what to do now from the lists, by four criteria (1.7) | Action |

Allen's term for the state the system is meant to produce is "mind like water" [26]. The cognitive rationale (offloading, plan making relieves the intrusions of unfinished goals) is in the in-house report's section A3 [1] and is not repeated here.

### 1.2 The clarify decision tree

From the official workflow map [28] and the book [26]:

| Question | Answer | Goes to |
|---|---|---|
| What is it? Is it actionable? | No, and it has no value | Trash |
| | No, but maybe later | Incubate: Someday/Maybe list, or a date-specific trigger (tickler/calendar) [28] |
| | No, but useful information | Reference (retrievable when needed) |
| | Yes | Next question |
| What is the desired outcome? | Needs more than one action | Projects list, plus project support material [28][6] |
| What is the next action? | Takes under 2 minutes | Do it now (the 2-minute rule: tracking it would cost more than doing it [26]) |
| | Someone else should do it | Delegate, then track on Waiting For ("in communication system and being tracked on Waiting For list") [28] |
| | I will do it, at a specific day or time | Defer to the calendar or tickler ("for me to do, specific to a day or time") [28] |
| | I will do it, as soon as I can | Defer to Next Actions, sorted by context ("for me to do, as soon as I can") [28][6] |

Two details matter for an implementation. A next action is "your physical, visible next step" [6]: a verb plus an object, not a topic. And the project is only a *placeholder* that reminds you an outcome is still open; its existence is checked in the review, not acted on directly [6][29].

### 1.3 The lists

| List | Holds | Looked at |
|---|---|---|
| In | Unclarified captures | Emptied to zero regularly, at the latest in the Weekly Review [30] |
| Next Actions, by context | Single physical next steps, sorted by where or with what they can be done (@calls, @computer, @errands, @home) [6] | Whenever choosing what to do |
| Agendas | Items to raise with a specific person or meeting; "a trusted parking lot for things to bring up the next time you have the opportunity to have a discussion" [31] | When that person or meeting comes up |
| Projects | Every outcome that takes more than one action step [6] | Weekly |
| Project support | Plans and material for a project | As needed |
| Waiting For | "Items that you are waiting on from someone or something else" [6] | Weekly, and when chasing |
| Calendar ("hard landscape") | Only time-specific actions, day-specific actions and day-specific information; Allen discourages daily to-do lists written onto the calendar [26] | Daily |
| Tickler (43 folders) | Things to resurface on a date: 12 monthly and 31 daily folders [26]; Merlin Mann named his blog 43 Folders after it [32] | Daily (today's folder) |
| Someday/Maybe | "Not currently committed to complete it, but committed to track it as an item to periodically review" [6] | Weekly |
| Reference | Non-actionable information, filed for retrieval | On demand |
| Trash | | |

GTD's own wording on the calendar is strict: it is "sacred territory", and what is there must happen that day or not at all; this comes via secondary quotes of the book and could not be checked against the text [26].

### 1.4 The Weekly Review, and why trust depends on it

The official checklist has three phases [33][30]:

- **Get Clear**: collect loose papers and materials; get In to zero; empty your head.
- **Get Current**: review action lists; review past calendar data; review upcoming calendar; review Waiting For; review project (and larger outcome) lists; review any relevant checklists.
- **Get Creative**: review Someday/Maybe; be creative and courageous.

Cadence: the company's own material says every 7 to 10 days [34] and quotes Allen: "Any time, any frequency, is better than not at all" [30]. The book is widely quoted as calling the Weekly Review the critical factor for success; the exact wording could only be found in secondary sources [35].

Why trust depends on it: the method's premise is that the mind stops holding a commitment only when it trusts it will be seen again at the right time [26][5]. A list that is not reviewed is a list that cannot be trusted to be complete, so the mind takes the job back. The reports from practitioners describe exactly this decay: the review is "the hardest to achieve", and without it people go "from day to day reacting to what came up" [2]; a full review is said to take one to three hours, and skipping it once leads to skipping it for good [3] (practitioner blogs, anecdotal).

### 1.5 Horizons of Focus

Six levels, reviewed at different cadences; "your priorities are determined from the top down" [36]:

| Horizon | Altitude name | Content | Typical review |
|---|---|---|---|
| Ground | Runway | Calendar and next actions | Daily |
| Horizon 1 | 10,000 ft | Projects | Weekly |
| Horizon 2 | 20,000 ft | Areas of focus and accountability (roles, standards to maintain) | Monthly to quarterly |
| Horizon 3 | 30,000 ft | Goals and objectives, 1 to 2 years | Quarterly |
| Horizon 4 | 40,000 ft | Vision, 3 to 5 years | Yearly |
| Horizon 5 | 50,000 ft | Purpose and principles | Yearly or rarer |

Names are from the company's 2018 material [36]; the altitude labels are the older ones [37]; the review cadences are the common practitioner reading, not an official rule (unverified). The 2008 workflow map shows the top four as "defining work" that feeds into projects [28].

### 1.6 The Natural Planning Model

Five steps for planning a project, in the order the mind does it naturally [38][26]: (1) purpose and principles (why, and the standards it must meet); (2) outcome visioning (what done looks like); (3) brainstorming; (4) organising (components, sequence, priorities); (5) next actions. The book's advice is to go only as far down this list as needed to get the project off your mind; for most projects an outcome and a next action are enough [26].

### 1.7 The four-criteria model for choosing actions

In order: **context** ("the location and setting you're in"), **time available**, **energy available**, then **priority** ("what's the best thing for me to be doing?") [39]. The order is the point: the first three filter what is possible now, and only then does priority choose. The book pairs this with a threefold model of daily work (doing predefined work, doing work as it shows up, defining work) and the six-level model (1.5) for priority [26].

### 1.8 What the 2015 edition changed

The method did not change; the edition was rewritten for a broader audience, with "subtle changes in the vocabulary and descriptions of the components" and added research from cognitive science [40]. Concretely: the step renames in 1.1 [27]; two new chapters, "GTD and Cognitive Science" and "The Path of GTD Mastery" [41]; and examples updated for current tools and technologies [40][41]. The horizons are now numbered (Ground, Horizon 1 to 5) in company material, alongside the older altitude names [36][37].

## 2. Evidence and critiques

| Claim | Evidence | Verdict |
|---|---|---|
| Externalising commitments into a trusted system reduces load | Heylighen and Vidal (2008) argue from situated, embodied and distributed cognition that GTD's practices are well founded, and propose a stigmergic extension for teams; they note GTD is hard to test empirically and found almost no prior academic work on it [5] | Theoretical support only |
| A specific plan removes the intrusions of an unfulfilled goal | Masicampo and Baumeister (2011), several experiments; already covered in-house [42][1] | Supported; this is the mechanism behind "clarify to a next action" |
| Unfinished tasks are remembered better (Zeigarnik) | 2025 meta-analysis: no general memory advantage for unfinished tasks; the tendency to *resume* them (Ovsiankina effect) does hold [43] | The "open loops nag you" story should be told as a resumption urge, not a memory effect |
| GTD users stay with it | No adherence or abandonment study of GTD was found; evidence is practitioner accounts [5][4][3] | Unknown; do not cite a number |
| People abandon GTD because the Weekly Review lapses | Repeated in practitioner writing and on the company's own blog comments [2][3]; also cited: too many lists and contexts [4], and growing open lists that overwhelm [44] | Plausible, anecdotal; consistent across sources |
| Self-imposed deadlines help (commitment devices) | The classic Ariely and Wertenbroch (2002) study is now under a fabrication finding for Study 2, a failed replication and a retraction request by its authors [45]; the review by Bryan, Karlan and Nelson stands, and a field trial (smoking commitment contracts) found a small, lasting effect with low take-up [46][47] | Do not cite the 2002 study; cite the field evidence |

**Critiques.**

- **Newport, "task universalism" (2012).** GTD treats all work as reducible to next actions, but deep work "cannot be reduced to clear next actions"; GTD suits shallow work [29]. *Design consequence*: some projects need a time block, not a next action.
- **Newport, "The Rise and Fall of Getting Things Done" (2020).** Personal systems "don't directly address the fundamental problem: the insidiously haphazard way that work unfolds at the organizational level"; productivity "can never be entirely personal" [32][48]. GTD helps an individual cope with volume but cannot reduce it. *Design consequence*: for one person with agents, the agents *are* the organisation, so the system should also limit what agents push at the person (a WIP and proposal budget), not only organise it.
- **Lists ignore time.** A to-do list never confronts "how much time each item will actually take", so people overcommit [19]; the remedy is to give every minute a job when planning the day [20].
- **Productivity as an end in itself.** Merlin Mann, whose 43 Folders popularised GTD online, described system-tweaking as becoming an addiction and list-making a "cargo cult", and in 2008 turned the site away from productivity [32][49].
- **Too complex.** A long-time practitioner left GTD because of the number of separate lists, especially contexts and horizons [4]. Babauta's critique is similar: GTD is "a series of habit changes", "doesn't focus enough on doing" and "doesn't focus enough on your goals" [50].
- **Open lists only grow.** Forster's closed-list argument: an open list never shows a day as done [16][44].

## 3. Other systems: the mechanism worth borrowing

| System | Core mechanism | Failure it addresses that GTD does not | Borrow? (verdict) |
|---|---|---|---|
| Bullet Journal (Carroll) | Rapid logging (tasks, events, notes with bullets and signifiers) [51]; monthly **migration**: open tasks are rewritten by hand, and "if an entry isn't worth the effort to rewrite, then it's probably not that important" [14] | Carrying an item forward costs nothing in GTD, so stale items accumulate | **Yes**: a carry-forward counter; at N carries, the item must be re-decided (keep with a date, someday, drop). Agents make carrying free, so the cost must be put back as a forced decision |
| PARA / Building a Second Brain (Forte) | Projects (with an end), Areas (ongoing responsibilities), Resources, Archives; "organize by actionability"; CODE = capture, organise, distil, express [21][52] | GTD files reference A to Z by subject; areas sit at Horizon 2 with no list of their own | **Yes, partly**: link reference material to the project it serves; use areas as a review checklist ("which area has no active project?"). Skip the note-taking half |
| Personal Kanban (Benson, DeMaria Barry) | Two rules: visualise your work; limit work in progress [15] | GTD puts no limit on how many projects are active at once | **Yes**: a WIP limit on active projects and on items "in progress"; the board view already exists in openloops |
| Eisenhower / Covey Quadrant II | Urgent versus important; Quadrant II (important, not urgent) is "the heart of effective personal management" [53] | GTD's priority comes last in the four criteria and has no guard against urgency; people pick urgent over important even when urgency is spurious [22] | **Yes, as a review question**, not a field: "what important, non-urgent item has not moved in N weeks?" |
| Forster: Do It Tomorrow, Autofocus, FVP | Closed lists ("a way of applying limits to our work"); new work waits until tomorrow [16]; FVP: chain items by asking "what do I want to do more than X?" [54] | Open lists grow without end; choosing from a long list is paralysing | **Yes**: a closed daily list; FVP's pairwise question is a good engage-step UI for choosing among a few suggestions |
| Time blocking (Newport) | Plan every minute of the day in blocks, honest about durations [20]; put obligations on the calendar, not on lists [19] | Lists never confront the time available; deep work is not a next action [29] | **Yes, as a check**: today's chosen list must fit free time (sum of `minutes` ≤ free calendar time); allow a project to carry a time block instead of a next action |
| Zen To Done (Babauta) | Adopt habits one at a time; 1 to 3 Most Important Tasks (MITs) daily, done early; one task at a time [50] | GTD is adopted all at once and is weak on doing | **Yes, for rollout**: introduce one GTD habit at a time (see section 7) |
| Getting Results the Agile Way (Meier) | Monday Vision (three wins for the week), Daily Outcomes (three per day), Friday Reflection (three going well, three to improve) [17] | GTD tracks actions, not outcomes, and has no cap | **Yes**: three weekly outcomes chosen in the review; three daily outcomes in the morning brief |
| Ivy Lee method | Each evening, list the six most important tasks for tomorrow, in order, and work them in sequence [18] | Too many options in the morning | Folded into the closed daily list |
| Pomodoro (Cirillo) | 25 minutes uninterrupted, 5 minute break [55] | Starting and sustaining focus | **No** for the core; fixed breaks have some study support but this is a personal technique, not a data model [55] |
| Inbox Zero (Mann) | Each message: delete, delegate, respond, defer, do; "zero" is about attention, not count [56] | GTD's clarify applied to a high-volume channel | Already covered by clarify; useful vocabulary for email-derived captures |
| Sunsama / Motion daily planning | Sunsama: a guided daily planning and shutdown ritual, now with an agent-drafted plan the person reviews [57]; Motion: AI places tasks into calendar slots and re-plans when things change [58] | No daily ritual in GTD beyond "check calendar and lists" | **The ritual, yes; the auto-scheduling, no**: users report plans that "moved everything around constantly" and needing to supervise the scheduler [59] (competitor-compiled complaints) |
| Personal OKRs | An objective plus measurable key results ("home for dinner at 6 pm, 20 nights a month") [60] | Higher horizons are reviewed but never measured | **Optional**: an area or goal may carry one measurable key result checked in the monthly review |
| Commitment devices | An arrangement that makes it easier to keep one's own future plan; hard (penalty) or soft [46] | GTD has no cost for breaking a commitment | **Only soft**: the visible carry count and "dropped, with reason" are soft devices. Hard devices have low take-up [47] |

## 4. How software models GTD

| Tool | Contexts | Defer vs due | Projects | Waiting For | Someday | Review | Saved views | Recurrence | Verdict for us |
|---|---|---|---|---|---|---|---|---|---|
| OmniFocus 4 | Many nested tags, since v3 replaced single contexts; mutually exclusive tag groups from 4.7 [7][61] | Defer ("becomes Available"), due ("must be completed"), and from 4.7 a planned date that does not affect availability [7][61] | Sequential, parallel, single-action list; status active, on hold, done, dropped [7][8] | On-hold tag | On-hold project or tag [7] | Per-project review interval, next and last review dates, Review perspective, "Mark Reviewed" [8][62] | Custom perspectives | Regularly or from completion, anchored on defer, due or planned date; RRULE strings [8] | **Closest model to copy**: three dates, project types, per-project review |
| Things 3 | Several tags; areas; headings inside projects [63] | "When" (start) and "Deadline"; a deadline does not hide an item [9] | Flat projects with headings; no sequential type found | "Pending" tag by convention | Someday list ("no plan for it yet") [9] | None built in found | Built-in lists, tag filters | Regularly or after completion [64] | Shows the defer/due split can be simple for the user |
| Todoist | Several labels [65] | "Date" (when you plan to work) and, since Jan 2025, "Deadline" ("the hard cutoff", cannot recur) [10] | Projects, sections, sub-tasks | Label convention | None native | None native | A filter query language [65] | `every` (from date) vs `every!` (from completion) [65] | A late convergence on defer/due is the lesson |
| NirvanaHQ | Areas, labels, contacts, **time and energy** attributes [66] | Scheduled (moves to Next on the day) and due [66] | Parallel or sequential [66] | Waiting list with a contact [66] | Someday (plus a non-GTD "Later") | None found | Lists filtered by tags | Pro feature | Closest to the GTD vocabulary; energy and time as first-class fields |
| Taskwarrior | Many tags; virtual tags (READY, WAITING, BLOCKED, OVERDUE) [12] | `wait` (hidden until), `scheduled` (earliest start), `due`, `until` (expires) [12] | Project names plus explicit `depends` | `wait` | Convention | None | Reports as filters | Template and instances [12] | Explicit dependencies and a computed urgency score are worth noting |
| Org mode | Inherited headline tags | SCHEDULED ("you plan to start working on", not an appointment) and DEADLINE with a warning period [11] | ORDERED property and dependency enforcement [67] | A WAIT keyword that prompts for a logged note [67] | Keyword or tag | Agenda views (built by the user) | Agenda custom commands [68] | Fixed, catch-up, or from completion (`+`, `++`, `.+`) [67] | **State-change log with notes** (`:LOGBOOK:`) is the provenance model to copy; capture templates [68] |
| Apple Reminders | Tags, lists | Date and time (date-only fires at 9:00) | Subtasks only | None | None | None | Smart Lists (any or all filters) [69] | Repeat | **"When Messaging" a contact and arrive/leave location triggers** are shipped condition triggers [69] |
| iCalendar VTODO / JSCalendar | CATEGORIES / keywords | DTSTART (begins) and DUE [70]; `start` and `due` [71] | RELATED-TO parent, child, sibling | None (only IN-PROCESS) | None | None | n/a | RRULE | Export target only; it lacks waiting, someday and review |

**What the tools agree on.**

1. **Defer and due are different fields**, and due is reserved for real deadlines. Things states it outright: a deadline does not hold a task back [9]; Todoist added a separate deadline in 2025 after years of one date field [10]; OmniFocus added a third, planned, date in 2025 [61]. Inference (design opinion): a single date field forces users to fake deadlines to make things appear, which is the "list bloat with false urgency" failure.
2. **Contexts became tags.** OmniFocus moved from one context per item to many tags [7]. Nirvana adds energy and time as separate attributes [66], which is the four-criteria model (1.7) in fields.
3. **Waiting For and Someday are usually a status, not a list.** OmniFocus models both as "on hold" [7]; Nirvana as lists [66]; Todoist and Things only by convention. Inference: when it is only a convention, tools cannot check it, so an agent-run system should make them states.
4. **Only OmniFocus has per-project review dates** [8][62]. This is the mechanism that makes a weekly review tractable: review what is due for review, not everything.
5. **Condition triggers exist only for people and places** (Apple's When Messaging and location) [69]. None of these tools has "available when X happens" in general; openloops' `done_when` predicate and blocked-by edges are ahead here [13].

## 5. Agents in the loop

### 5.1 What has been tried, and what failed

| Product or study | What the agent does | What stays with the person | What went wrong, or the lesson |
|---|---|---|---|
| Motion | Auto-schedules tasks into the calendar, re-plans on change [58] | Priorities, deadlines | Users report constant reshuffling and having to supervise the scheduler [59] (competitor-compiled). Lesson: do not move the person's commitments without asking |
| Sunsama Autoplan (beta) | Drafts the day's plan | Reviews, adjusts or undoes it [57] | Too new to judge; the design is proposal-first |
| Superhuman Auto Reminders | Brings back sent mail with no reply; drafts a follow-up | Edits and sends [72] | Proposal, never auto-send |
| Gmail Nudges | "Sent 5 days ago. Follow up?" by default | Ignore or act | Widely written up as a feature to switch off [73]: irritation, not a measured rate |
| Cortana commitments / Viva Briefing | Detected promises in sent mail ("I'll send it by Friday") and listed commitments and requests [74][75] | "Not a task" removes an item and teaches the model [75] | Briefing was paused "to make some improvements" from January 2023; no precision figures were ever published [75] |
| Todoist Ramble | Voice brain-dump to structured tasks, with spoken corrections [76] | Confirms | No independent accuracy data |
| Notion AI Meeting Notes | Summaries and action items, each linked back to the transcript [77] | Turns them into tasks | Traceability to source is the trust feature |
| x.ai, Clara | Scheduling by email "AI" | | Much of the work was done by human trainers (39 of 93 staff at x.ai in 2016) [78]; x.ai was folded into another company in 2021 |
| Clockwise | Calendar optimisation | | Shut down in March 2026 after an acquisition [79] (competitor-reported) |
| Lindy | Email triage, executive-assistant agents | | Reported silent stops of triage and opaque credit use [80] (competitor and review-site sources) |
| Calendar.help (CHI 2017) | Workflow of automated and human microtasks | | Only 39% of requests finished without expert help; automatic time extraction was right 39% of the time for meeting times; a follow-up drew "That Cal sure is pushy!" [81] |
| CALO / PExA (SRI) | Proactive task-management assistant [82] | | Nine principles for proactive behaviour: valuable, pertinent, competent, unobtrusive, transparent, controllable, deferent, anticipatory, safe [83] |
| Proactive coding assistants (CHI 2025) | Unprompted suggestions | | Proactivity raised completion, but high-frequency suggestions halved preference [84] |

**Extraction accuracy is the weak point.** Detecting request emails reached about 84% accuracy in 2010 [85]; commitment detectors lose accuracy on a new domain [86]; generated to-do text is evaluated only with overlap metrics [87]; and humans themselves agree poorly on what counts as a meeting action item [88]. Inference: any agent-captured item has a meaningful chance of being wrong, so capture must land as a proposal with its source quote, never as a commitment.

**Trust.** Calibrated trust (reliance that matches actual reliability) is the goal; trust rests on performance, process and purpose [23]. False alarms cause *disuse*; over-reliance causes *misuse* [24]; complacency affects experts too and is not trained away [89]. People abandon an algorithm faster than a human after seeing the same error [90], but keep using an imperfect one if they can modify its output, even slightly [25]. Horvitz's mixed-initiative principles add: weigh the cost of acting against the cost of asking, and resolve key uncertainties by dialogue [91].

**GTD's own position.** The David Allen Company has discussed AI in GTD practice in its podcast [92]; a third-party report of a 2026 session has Allen using a chatbot daily for information but treating choices as his own [93] (no transcript). Practitioner MCP servers for GTD exist, one built explicitly on "AI suggests, human approves" [94]. No academic paper combining GTD with agents was found.

### 5.2 The split, step by step (recommendation)

| GTD step | Agent does | Person does | Trust mechanism |
|---|---|---|---|
| Capture | Captures from sessions (openloops digests), issues, messages, meetings, voice; one item per commitment, with source link, verbatim quote and who said it | Says "capture X" when they want; nothing else | Every item has `source`; the echo line from the in-house report [1] |
| Clarify | Proposes: actionable or not, outcome, next action (verb first), project, context, energy, minutes, list; flags confidence | Accepts, edits or rejects. Accept-by-default only for classes the person has whitelisted | Proposal state; one-tap modify [25]; "not a task" feedback [75] |
| Two-minute rule | **Agent's version**: if the agent can finish it inside its own authority in a few minutes, it does it and logs "done, evidence: …" | Sees it in the done log | `done_when` evidence [13] |
| Delegate | Hands work to another agent or files an issue; puts it on Waiting For with whom, since when, and a check | Approves delegation of anything that commits the person | Waiting For is checked by predicate, not by memory |
| Defer | Sets defer date or condition, and due date only if a real deadline exists | Confirms due dates (they are promises) | Defer and due kept apart (section 4) |
| Organize | Files into views; links reference to projects; detects duplicates and merges with both sources kept | Overrides | Nothing deleted; merges reversible |
| Reflect (daily) | Morning brief: calendar, today's closed list proposal, newly available items, overdue waiting-fors | Picks the closed list (at most three outcomes) | Time check against free calendar |
| Reflect (weekly) | Prepares the packet: Get Clear done in advance (In proposals clarified), Get Current as exceptions only (stalled projects with no next action, stale waiting-fors, items carried N times, projects due for review, areas with no project), Get Creative as a short someday sample | Decides each exception; reviews someday; chooses three weekly outcomes | Review receipt: when last done, what was decided; "projects not reviewed in N days" counter |
| Engage | Suggests three to five candidates filtered by context, time, energy, then priority [39] | Chooses | Suggestions, never auto-start of person work |
| Commitments | Never decides | Starts, pauses, drops projects; moves someday to active; accepts new obligations to others | Only the person can change a project's status |

Design opinion: the agent's biggest contribution is to turn the Weekly Review from a one-to-three-hour sweep [3] into a 15 to 30 minute pass over *exceptions*, by doing Get Clear beforehand and listing only what needs a decision. That attacks the documented failure point of GTD directly.

### 5.3 Trust rules (design opinion, grounded above)

1. **Never silently drop.** Agents may propose `dropped`; only the person confirms it, and every drop has a reason and appears in the next review.
2. **Every agent-made item is traceable** to a source (URL, session, message id) and a verbatim quote, as Notion's meeting notes do [77].
3. **Proposals are not commitments.** An unconfirmed item never appears in Next Actions, never fires a push, and never counts toward WIP.
4. **A reviewable In.** The person can see, at any time, everything agents captured and not yet clarified, with counts.
5. **"Done" needs evidence**: a passing predicate, a link, or the person's tap; inferred completion is shown as "done (inferred)" for confirmation [1].
6. **Budget the proactivity**: a daily cap on new proposals shown and on pushes, because frequent suggestions lose preference [84] and false alarms cause disuse [24].
7. **Agents never reschedule a person's commitment** without asking (the Motion lesson [59]).

### 5.4 Mapping onto openloops

| GTD concept | openloops today [13] | Gap |
|---|---|---|
| In | Session digests ("what each session left open"); equerry desk items | Digests are per session, not per item; need item extraction as proposals |
| Next Actions | `manual-task` issues the person owes (with `minutes`, `tier`, `machine`) | `machine` and `tier` are contexts in all but name; energy missing |
| Waiting For (person waits on agent or other repo) | `blocked_by` edges, with "newly unblocked" detection | Waiting on a *person* or an external party is not modelled |
| Waiting For (agent waits on person) | The same manual-task issue, seen from the agent | Good: one record, two views |
| Done evidence | `done_when` shell predicate re-checked by `ol owed` | GTD has no equivalent; keep |
| Calendar | none | Out of scope: read the real calendar, do not copy it |
| Tickler | Reminders with a time (in-house design [1]) | Implement as `defer_until`; resurfacing to In or Next |
| Reminders with a condition | crowsnest's `later … change`; blocked-by unblock | GTD's nearest is the **Agendas** list (a person-shaped condition [31]) and Apple's When Messaging [69]. Generalise as `available_when` |
| Projects | Issues and epics in repos; sessions per corpus | No outcome statement, no project status, no review date |
| Someday/Maybe | none | Add as a state; review sample weekly |
| Reference | Ledgers, research reports | Link, do not copy |
| Weekly Review | none (morning brief exists in equerry) | Add the review packet (5.2) |
| Engage | Phone board | Add context/energy/time filtering and the closed daily list |

### 5.5 A minimal GTD-complete data model (recommendation)

```yaml
Item:                           # one record type; every GTD list is a view
  id: stable id
  title: "Email the lawyer the signed draft"   # verb-first next action, or the raw capture while state=in
  state: in | next | waiting | scheduled | someday | reference | done | dropped
  proposal: {by: agent-name, at, confidence, accepted_by: person|null, accepted_at}
  source: {kind: session|issue|message|meeting|voice|person, ref: url-or-id, quote: "...", said_by, at}
  project: project id | null          # null = standalone action
  area: area id | null                # Horizon 2
  contexts: ["@mac", "@phone", "agenda:<person>"]   # tags, many allowed
  energy: low | medium | high | null
  minutes: int | null                 # time estimate (openloops Task.minutes)
  defer_until: datetime | null        # not available before (tickler)
  available_when: {event | predicate} | null       # condition defer (the in-house trigger kinds)
  due: date | datetime | null         # only real deadlines, a promise to someone
  waiting: {on: person|agent|repo-issue|event, since, chase_at, check: predicate} | null
  done_when: predicate | null         # evidence check (openloops)
  carried: int                        # times it reappeared in a daily list without action (migration counter)
  log: append-only [{at, by, event: created|proposed|accepted|edited|state_changed|carried|done|dropped, note}]

Project:
  id; outcome: "Contract signed and filed"   # what done looks like
  purpose: str | null                        # natural planning step 1, optional
  status: active | on_hold | someday | done | dropped
  ordering: sequential | parallel | single_actions
  area: area id | null
  review_every: P7D; last_reviewed; next_review
  due: date | null
  log: append-only

Area: {id, name, standard: "what keeping this up looks like", review_every}
```

**Invariants the system checks (and the review lists as exceptions):** an active project has at least one `next` or `waiting` item ("stalled" otherwise); a `waiting` item has a `chase_at`; an item in `next` has at least one context; nothing moves from `in` to any committed state without `accepted_by` (or a whitelisted rule); `dropped` needs a note; `carried` ≥ 3 forces a decision; at most N projects are `active` (WIP, default a design estimate the person sets).

**Reasoning.** One record type with a state machine (rather than separate lists) is what OmniFocus and Taskwarrior do, and it makes every GTD list, every agent's view and the phone board a saved query [7][12]. Three time fields (defer, condition, due) separate "when can I", "when should it come back" and "by when must I", the distinction every mature tool converged on (section 4). Provenance and the append-only log follow org mode's state logging [67] and the trust rules (5.3). `waiting.check` and `done_when` reuse openloops' predicate mechanism [13], so a Waiting For item resolves itself and a done item proves itself. Projects carry their own review date because that is what makes a weekly review proportional to what changed [62]. Export to VTODO or JSCalendar is possible for the dated subset but lossy, since the standards have no waiting, someday or review [70][71].

## 6. Standard terminology

| GTD term | Meaning | Equivalents elsewhere |
|---|---|---|
| Capture (formerly collect) | Getting it out of your head into an in-basket | org-capture [68]; BuJo rapid logging [51]; Forte's Capture [52]; Inbox |
| In / inbox | Unclarified items | Inbox (all tools) |
| Clarify (formerly process) | Deciding what it is and the next action | Inbox Zero's delete/delegate/respond/defer/do [56] |
| Next action | Physical, visible next step [6] | MIT (ZTD) [50]; Daily Outcome (Agile Results) [17]; NEXT keyword (org) |
| Context | Where or with what the action can be done | Tag (OmniFocus 3+), label (Todoist), tag (Things, Taskwarrior) |
| Project | Any outcome needing more than one action [6] | Project (PARA: with an end date [21]) |
| Area of focus (Horizon 2) | Ongoing responsibility | Area (PARA, Things) |
| Waiting For | Delegated or awaited | On-hold tag (OmniFocus), Waiting list (Nirvana), WAIT (org), `wait` (Taskwarrior, which means *hidden until*, a different thing) |
| Someday/Maybe | Tracked, not committed [6] | On hold (OmniFocus), Someday (Things, Nirvana), Backlog (Kanban) |
| Tickler | Resurfaces on a date | Defer date (OmniFocus), When/start (Things), scheduled (Nirvana), `wait` (Taskwarrior), SCHEDULED (org) |
| Calendar / hard landscape | Time- or day-specific commitments | Due or deadline is *not* this; calendar event, time block (Newport) |
| Defer date vs due date | Available-from vs must-finish-by | Start vs Deadline (Things), Date vs Deadline (Todoist), SCHEDULED vs DEADLINE (org), DTSTART vs DUE (iCalendar) |
| Agenda | Items for the next talk with a person or meeting [31] | "When Messaging" reminder (Apple) [69] |
| Weekly Review | Get clear, get current, get creative [33] | Migration (BuJo) [14]; Friday Reflection (Agile Results); Review perspective (OmniFocus) |
| Reflect / daily review | Check calendar and lists | Daily planning ritual (Sunsama) [57]; morning brief |
| Engage | Choose by context, time, energy, priority [39] | Perspectives / filters; FVP selection [54] |
| Horizons of Focus | Six levels of commitment [36] | OKRs for goals [60]; Covey roles and goals [53] |
| Natural Planning Model | Purpose, vision, brainstorm, organise, next actions [38] | |
| Open loop | Any unfinished commitment held in the mind [26] | Zeigarnik / Ovsiankina effects (psychology) [43] |
| Sequential vs parallel project | Actions in order vs any order | ORDERED (org) [67]; `depends` (Taskwarrior) [12] |
| WIP limit | Cap on work in progress | Personal Kanban [15]; closed list (Forster) [16] |
| Proposal vs commitment | (Not a GTD term) agent-made, not yet accepted | Suggested task (Briefing) [75]; draft (Superhuman) [72] |

## 7. Things worth knowing that were not asked

1. **Adopt GTD one habit at a time.** Practitioners leave because of complexity [4], and Zen To Done's whole premise is one habit per month [50]. Design opinion for rollout: start with In plus Waiting For plus `done_when` (openloops already has most of it), then Next Actions with contexts, then the weekly review packet, then projects with review dates, then horizons. Horizons 3 to 5 can wait indefinitely.
2. **Agents create volume, which is Newport's problem in miniature.** With several coding agents filing manual tasks, the person's In grows faster than any human team would make it grow [32]. The WIP limit and proposal budget are the "organisational rules" Newport argues for, applied to the agents.
3. **Waiting For has two directions in an agent fleet.** An item the person owes an agent is, for that agent, a Waiting For. Keeping one record with two views (5.4) avoids two lists drifting apart.
4. **The Zeigarnik story is weaker than the productivity literature says** [43]. The defensible claim is that unfinished goals intrude and that a concrete plan stops the intrusion [42]: that is clarify, not capture alone.
5. **Do not rely on the 2002 deadlines study** for commitment devices [45].
6. **Deep work is not a next action** [29]. Allow a project's "next step" to be a time block on the calendar, and let the morning brief protect it.
7. **Someday/Maybe is where agent captures should default when confidence is low.** It is tracked and reviewed but carries no commitment [6], which is the right place for "the session said it might look at X later". Design opinion.
8. **Review the reviewer.** The system should show, on the board, the date of the last weekly review and the number of projects past their review date; that single number is the honest measure of whether the system is still trusted (design opinion, following the review-dates mechanism in OmniFocus [62]).
9. **Interop.** VTODO and JSCalendar can carry dates, recurrence and parent links but not waiting, someday, context or review [70][71]; export the dated subset to a calendar only.

## REFERENCES

1. In-house. Reminders with inferred timing and channel (research report, 2026-11-09). equerry repository, docs/research/intelligent-reminders.md. [github.com/thorwhalen/equerry](https://github.com/thorwhalen/equerry/blob/main/docs/research/intelligent-reminders.md)
2. David Allen Company. Weekly Review Encouragement (community post and comments). GTD Times, 2010. [gettingthingsdone.com](https://gettingthingsdone.com/2010/06/weekly-review-encouragement/)
3. Asian Efficiency. Why your weekly review keeps failing and 10 ways to fix it. [asianefficiency.com](https://www.asianefficiency.com/habits/why-your-weekly-review-keeps-failing-and-10-ways-to-fix-it/) (practitioner blog, anecdotal)
4. Vardy M. Why I Stopped Doing GTD: Part 1. 2016. [goodreads.com (author blog)](https://www.goodreads.com/author_blog_posts/9891277-why-i-stopped-doing-gtd-part-1)
5. Heylighen F, Vidal C. Getting Things Done: the science behind stress-free productivity. Long Range Planning. 2008;41(6):585-605. [doi:10.1016/j.lrp.2008.09.004](https://doi.org/10.1016/j.lrp.2008.09.004); [preprint record](https://web-archive.southampton.ac.uk/cogprints.org/6289/)
6. David Allen Company. Some key GTD definitions. GTD Times, 2010. [gettingthingsdone.com](https://gettingthingsdone.com/2010/10/some-key-gtd-definitions/)
7. The Omni Group. OmniFocus 4.7 glossary (defer, due, project types, on hold, perspectives). [support.omnigroup.com](https://support.omnigroup.com/documentation/omnifocus/universal/4.7.1/en/glossary/)
8. The Omni Group. Omni Automation: Task, Project and repetition objects. [Task](https://omni-automation.com/omnifocus/task.html); [Project](https://omni-automation.com/omnifocus/project.html); [Repeat](https://omni-automation.com/omnifocus/task-repeat.html)
9. Cultured Code. Scheduling to-dos: When vs Deadline, Upcoming, Anytime, Someday. [culturedcode.com](https://culturedcode.com/things/support/articles/4001304/)
10. Doist. Introduction to deadlines; changelog 7 Jan 2025. [todoist.com](https://todoist.com/help/articles/introduction-to-deadlines-uMqbSLM6U); [changelog](https://www.todoist.com/help/articles/add-deadlines-to-tasks-jan-7-WFbv37eEw)
11. Org Mode manual. Deadlines and Scheduling. [orgmode.org](https://orgmode.org/manual/Deadlines-and-Scheduling.html)
12. Taskwarrior. Using dates; urgency; tags; recurrence. [dates](https://taskwarrior.org/docs/using_dates/); [urgency](https://taskwarrior.org/docs/urgency/); [tags](https://taskwarrior.org/docs/tags/); [recurrence](https://taskwarrior.org/docs/recurrence/)
13. openloops: session digests, manual-task obligations with done_when predicates, blocked-by edges, phone board. [github.com/thorwhalen/openloops](https://github.com/thorwhalen/openloops)
14. Carroll R. Migration (Bullet Journal FAQ). [bulletjournal.com](https://bulletjournal.com/blogs/faq/migration)
15. Benson J, DeMaria Barry T. Personal Kanban (interview, University of Washington Leading Edge, 2012). [washington.edu](https://washington.edu/admin/hr/publications/email/pod/convio/leadingedge/su12/leadingedge-Kanban.html); [personalkanban.com](https://personalkanban.com/pk/tag/limits)
16. Forster M. Do It Tomorrow and Other Secrets of Time Management (closed lists). 2006. [quote via Goodreads](https://www.goodreads.com/quotes/7267875-a-closed-list-is-a-way-of-applying-limits-to); [overview](https://en.wikipedia.org/wiki/Mark_Forster_(author))
17. Meier JD. Monday Vision, Daily Outcomes, Friday Reflection. MSDN blog archive. [learn.microsoft.com](https://learn.microsoft.com/en-us/archive/blogs/jmeier/monday-vision-daily-outcomes-friday-reflection)
18. Clear J. The Ivy Lee Method. [jamesclear.com](https://jamesclear.com/ivy-lee) (the 1918 origin story has no contemporary primary record)
19. Newport C. Beyond To-Do Lists. 2020. [calnewport.com](https://calnewport.com/beyond-to-do-lists/)
20. Newport C. Deep Habits: the importance of planning every minute of your work day. 2013. [calnewport.com](https://calnewport.com/deep-habits-the-importance-of-planning-every-minute-of-your-work-day/)
21. Forte T. The PARA Method. Forte Labs. [fortelabs.com](https://fortelabs.com/blog/para/)
22. Zhu M, Yang Y, Hsee CK. The Mere Urgency Effect. Journal of Consumer Research. 2018;45(3):673-690. [doi:10.1093/jcr/ucy008](https://doi.org/10.1093/jcr/ucy008); [JHU summary](https://hub.jhu.edu/2018/05/31/meeting-deadlines-time-management-behaviors)
23. Lee JD, See KA. Trust in automation: designing for appropriate reliance. Human Factors. 2004;46(1):50-80. [PubMed](https://pubmed.ncbi.nlm.nih.gov/15151155/)
24. Parasuraman R, Riley V. Humans and automation: use, misuse, disuse, abuse. Human Factors. 1997;39(2):230-253. [doi:10.1518/001872097778543886](https://doi.org/10.1518/001872097778543886)
25. Dietvorst BJ, Simmons JP, Massey C. Overcoming algorithm aversion: people will use imperfect algorithms if they can (even slightly) modify them. Management Science. 2018;64(3):1155-1170. [PDF](https://marketing.wharton.upenn.edu/wp-content/uploads/2020/07/Dietvorst-Overcoming-Algorithm-Aversion.pdf)
26. Allen D. Getting Things Done: The Art of Stress-Free Productivity. Revised and updated edition. New York: Penguin; 2015. ISBN 978-0-14-312656-0. [Publisher page (Hachette UK edition)](https://www.hachette.co.uk/titles/david-allen/getting-things-done/9780349408958) (the book text itself was not available to this review; claims attributed to it are checked against David Allen Company material where marked)
27. GTD Forum. Making the Capture Step Easier (thread on the 2014-2015 terminology change). [forum.gettingthingsdone.com](https://forum.gettingthingsdone.com/threads/making-the-capture-step-easier.18516) (forum, not a primary statement)
28. David Allen Company. GTD Workflow: Clarifying and Organizing (workflow map, by XPLANE). 2008. [PDF](https://gettingthingsdone.com/wp-content/uploads/2024/05/GTD_workflow_map.pdf)
29. Newport C. Getting Unremarkable Things Done: the problem with David Allen's universalism. 2012. [calnewport.com](https://calnewport.com/getting-unremarkable-things-done-the-problem-with-david-allens-universalism/)
30. David Allen Company. The GTD Weekly Review. GTD Times, 2009. [gettingthingsdone.com](https://gettingthingsdone.com/2009/05/the-gtd-weekly-review/)
31. David Allen Company. The Agenda Effect. GTD Times, 2011. [gettingthingsdone.com](https://gettingthingsdone.com/2011/01/the-agenda-effect/)
32. Newport C. The Rise and Fall of Getting Things Done. The New Yorker. 17 Nov 2020. [newyorker.com](https://www.newyorker.com/tech/annals-of-technology/the-rise-and-fall-of-getting-things-done) (paywalled; quotes checked via a reader's [highlight export](https://publish.obsidian.md/eriktuck/lit/readwise/articles/The+Rise+and+Fall+of+Getting+Things+Done))
33. David Allen Company. Weekly Review Checklist (PDF). [gettingthingsdone.com](https://gettingthingsdone.com/wp-content/uploads/2014/10/Weekly_Review_Checklist.pdf)
34. David Allen Company. GTD best practices review, part 4 of 5. GTD Times, 2011. [gettingthingsdone.com](https://gettingthingsdone.com/2011/11/gtd-best-practices-review-part-4-of-5/) (cadence "every 7-10 days" seen in a search snippet only)
35. Toodledo. How to build a weekly review habit that actually sticks. [blog.toodledo.com](https://blog.toodledo.com/weekly-review-habit) (secondary; attributes "critical factor for success" to Allen without a page reference)
36. David Allen Company. The GTD Horizons of Focus for determining your priorities. 2018. [gettingthingsdone.com](https://gettingthingsdone.com/2018/12/the-gtd-horizons-of-focus-for-determining-your-priorities/)
37. David Allen Company. Getting your arms around your priorities. GTD Times, 2010. [gettingthingsdone.com](https://gettingthingsdone.com/2010/01/getting-your-arms-around-your-priorities/) (altitude labels seen via search snippet)
38. David Allen Company. Episode #285: The Natural Planning Model. 2024. [gettingthingsdone.com](https://gettingthingsdone.com/2024/11/the-natural-planning-model/)
39. David Allen Company. You are in control when you can see it all. GTD Times, 2010. [gettingthingsdone.com](https://gettingthingsdone.com/2010/06/you-are-in-control-when-you-can-see-it-all/)
40. David Allen Company. Getting Things Done updated for 2015 (with a 2018 staff comment quoting Allen). [gettingthingsdone.com](https://gettingthingsdone.com/2015/03/getting-things-done-updated-for-2015/)
41. Porchlight Books. Staff Picks: Getting Things Done (2015 edition: two new chapters). [porchlightbooks.com](https://www.porchlightbooks.com/blog/staff-picks/getting-things-done-the-art-of-stress-free-productivity)
42. Masicampo EJ, Baumeister RF. Consider it done! Plan making can eliminate the cognitive effects of unfulfilled goals. J Pers Soc Psychol. 2011;101(4):667-683. [doi:10.1037/a0024192](https://doi.org/10.1037/a0024192); [PubMed](https://pubmed.ncbi.nlm.nih.gov/21688924/)
43. Ghibellini R, Meier B. Interruption, recall and resumption: a meta-analysis of the Zeigarnik and Ovsiankina effects. Humanities and Social Sciences Communications. 2025;12:962. [doi:10.1057/s41599-025-05000-w](https://doi.org/10.1057/s41599-025-05000-w); [IDEAS abstract](https://ideas.repec.org/a/pal/palcom/v12y2025i1d10.1057_s41599-025-05000-w.html) (effect sizes from secondary summaries)
44. GTD Forum. Do It Tomorrow and GTD: comments on the two systems. [forum.gettingthingsdone.com](https://forum.gettingthingsdone.com/threads/do-it-tomorrow-and-gtd-comments-on-the-two-systems.5618/)
45. Simonsohn U, Simmons J, Nelson L. Data Colada [138] on Ariely and Wertenbroch (2002), Study 2. 31 Aug 2026. [datacolada.org](https://datacolada.org/138)
46. Bryan G, Karlan D, Nelson S. Commitment Devices. Annual Review of Economics. 2010;2:671-698. [doi:10.1146/annurev.economics.102308.124324](https://doi.org/10.1146/annurev.economics.102308.124324)
47. Giné X, Karlan D, Zinman J. Put your money where your butt is: a commitment contract for smoking cessation. AEJ: Applied Economics. 2010;2(4):213-235. [PDF](https://es.poverty-action.org/sites/default/files/publications/put_your_money_where_your_butt_is.pdf)
48. Newport C. When did productivity become personal? 2020. [calnewport.com](https://calnewport.com/when-did-productivity-become-personal/)
49. Newport C. Welcome to the post-productivity world (on Merlin Mann's 2008 change of 43 Folders). [calnewport.com](https://calnewport.com/welcome-to-the-post-productivity-world/)
50. Babauta L. Zen To Done: the ultimate simple productivity system. [zenhabits.net](https://zenhabits.net/zen-to-done-ztd-the-ultimate-simple-productivity-system/)
51. Carroll R. What is rapid logging? (Bullet Journal FAQ). [bulletjournal.com](https://bulletjournal.com/blogs/faq/what-is-rapid-logging-understand-rapid-logging-bullets-and-signifiers)
52. Forte T. Building a Second Brain: overview (CODE). Forte Labs. [fortelabs.com](https://fortelabs.com/blog/basboverview/)
53. FranklinCovey. Habit 3: Put First Things First. 2021. [franklincovey.co.uk](https://www.franklincovey.co.uk/blog/2021/09/08/habit-3-put-first-things-first/)
54. Forster M. The Final Version Perfected (FVP) instructions, reposted. 2021. [markforster.squarespace.com](http://markforster.squarespace.com/blog/2021/11/16/the-final-version-perfected-fvp-instructions-reposted.html); Revisiting Autofocus. 2021. [markforster.squarespace.com](https://markforster.squarespace.com/blog/2021/5/10/revisiting-autofocus.html) (author's site could not be fetched directly; content via secondary summaries)
55. Pomodoro Technique (overview). [wikipedia.org](https://en.wikipedia.org/wiki/Pomodoro_Technique); Biwer F, et al. Taking breaks: fixed versus self-regulated. Br J Educ Psychol. 2023. [ERIC EJ1386535](https://eric.ed.gov/?id=EJ1386535)
56. Merlin Mann's Inbox Zero (secondary accounts; 43folders.com originals no longer reachable). [MIT Sloan Management Review](https://sloanreview.mit.edu/?p=17874); [Spokesman-Review, 2007](https://www.spokesman.com/stories/2007/sep/10/inbox-zero-quick-tips-for-email-management/)
57. Sunsama. Daily planning and shutdown; Daily planning (Autoplan beta). [sunsama.com](https://www.sunsama.com/features/daily-planning-and-shutdown); [help.sunsama.com](https://help.sunsama.com/docs/usage-guides/daily-planning)
58. Motion. Auto-scheduling concept (help center); AI Employees. [usemotion.com](https://www.usemotion.com/help/time-management/auto-scheduling/concept-auto-scheduling); [AI Employees](https://www.usemotion.com/ai-employees)
59. Carly. Motion AI review (collects App Store and Reddit complaints; competitor source). [usecarly.com](https://www.usecarly.com/blog/motion-ai-review/)
60. Doerr J. OKRs for every day. What Matters. [whatmatters.com](https://www.whatmatters.com/stories/okrs-for-every-day)
61. 9to5Mac. OmniFocus update brings planned dates, mutually exclusive tags. 26 Aug 2025. [9to5mac.com](https://9to5mac.com/2025/08/26/omnifocus-update-brings-planned-dates-mutually-exclusive-tags-more/)
62. The Omni Group. OmniFocus 2.7 manual: Review. [support.omnigroup.com](https://support.omnigroup.com/documentation/omnifocus/mac/2.7/en/review)
63. Cultured Code. Things URL scheme. [culturedcode.com](https://culturedcode.com/things/support/articles/2803573/)
64. Cultured Code. Repeating to-dos. [culturedcode.com](https://culturedcode.com/things/support/articles/2803564/)
65. Doist. Introduction to filters; recurring dates; API v1. [filters](https://todoist.com/help/articles/introduction-to-filters-V98wIH); [recurring](https://todoist.com/help/articles/introduction-to-recurring-dates-YUYVJJAV); [API v1](https://developer.todoist.com/api/v1/)
66. NirvanaHQ. Glossary and quick guide. [glossary](https://www.nirvanahq.com/help/glossary); [quick guide](https://nirvanahq.com/help/quick-guide)
67. Org Mode manual. Workflow states; Tracking TODO state changes; TODO dependencies; Repeated tasks. [states](https://orgmode.org/manual/Workflow-states.html); [logging](https://orgmode.org/manual/Tracking-TODO-state-changes.html); [dependencies](https://orgmode.org/manual/TODO-dependencies.html); [repeaters](https://orgmode.org/manual/Repeated-tasks.html)
68. Org Mode manual. Storing searches (agenda custom commands); Capture templates. [searches](https://orgmode.org/manual/Storing-searches.html); [capture](https://orgmode.org/manual/Capture-templates.html)
69. Apple. Use Reminders on iPhone (date, location and When Messaging triggers); Organise reminders with tags and Smart Lists. [support.apple.com/102484](https://support.apple.com/102484); [support.apple.com/119953](https://support.apple.com/en-au/119953)
70. Desruisseaux B, ed. RFC 5545: Internet Calendaring and Scheduling Core Object Specification (iCalendar), VTODO. 2009. [rfc-editor.org](https://www.rfc-editor.org/rfc/rfc5545.txt)
71. Jenkins N, Stepanek R. RFC 8984: JSCalendar, Task object. 2021. [rfc-editor.org](https://www.rfc-editor.org/rfc/rfc8984.txt)
72. Superhuman. Auto Reminders (help center). [help.superhuman.com](https://help.superhuman.com/hc/en-us/articles/40144492186515)
73. 9to5Google. New Gmail web: Nudge AI reminders. 2018. [9to5google.com](https://9to5google.com/2018/05/14/new-gmail-web-nudge-ai-reminders/); Laptop Mag. How to turn off Gmail Nudge. [laptopmag.com](https://www.laptopmag.com/articles/how-to-turn-off-gmail-nudge)
74. VentureBeat. Microsoft's Cortana can now remind you to keep your emailed promises. 9 Feb 2017. [venturebeat.com](https://venturebeat.com/2017/02/09/microsofts-cortana-can-now-remind-you-to-keep-your-emailed-promises)
75. Microsoft. Tasks in the Briefing email ("Not a task"); Briefing overview (pause notice). [be-tasks](https://learn.microsoft.com/en-ca/viva/insights/personal/briefing/be-tasks); [be-overview](https://learn.microsoft.com/en-us/Briefing/be-overview)
76. TechCrunch. Todoist's app now lets you add tasks by speaking to its AI (Ramble). 21 Jan 2026. [techcrunch.com](https://techcrunch.com/2026/01/21/todoists-app-now-lets-you-add-tasks-to-your-to-do-list-by-speaking-to-its-ai/)
77. Notion. Notion AI for work (AI Meeting Notes). 2025. [notion.com](https://www.notion.com/en-gb/blog/notion-ai-for-work)
78. Business Insider. This AI personal assistant took 3 years and millions to build (x.ai's AI trainers). 2016. [businessinsider.in](https://www.businessinsider.in/This-AI-personal-assistant-took-3-years-and-millions-to-build-it-completely-fooled-me/articleshow/55702472.cms); Bloomberg. The humans hiding behind the chatbots. 18 Apr 2016. [bloomberg.com](https://www.bloomberg.com/news/articles/2016-04-18/the-humans-hiding-behind-the-chatbots)
79. Reclaim. Clockwise shutdown news (competitor source); Cal.com. Clockwise alternative. [reclaim.ai](https://reclaim.ai/blog/clockwise-shutdown-news); [cal.com](https://cal.com/blog/clockwise-alternative)
80. Saner.ai. Lindy AI reviews (competitor source); Trustpilot reviews. [blog.saner.ai](https://blog.saner.ai/lindy-ai-reviews/); [trustpilot.com](https://www.trustpilot.com/review/lindy.ai?page=1)
81. Cranshaw J, Elwany E, Newman T, et al. Calendar.help: designing a workflow-based scheduling agent with humans in the loop. CHI 2017. [arXiv:1703.08428](https://arxiv.org/abs/1703.08428)
82. Myers K, Berry P, Blythe J, et al. An intelligent personal assistant for task and time management. AI Magazine. 2007;28(2). [aaai.org](https://ojs.aaai.org/aimagazine/index.php/aimagazine/article/view/2039/1932)
83. Yorke-Smith N, Saadati S, Myers KL, Morley DN. Like an intuitive and courteous butler: a proactive personal agent for task management. AAMAS 2009. [PDF](https://aamas.csc.liv.ac.uk/Proceedings/aamas2009/pdf/01_Full%20Papers/05a_11_59_FP_0285.pdf)
84. Chen VC, et al. Need help? Designing proactive AI assistants for programming. CHI 2025. [arXiv:2410.04596](https://arxiv.org/html/2410.04596v1)
85. Lampert A, Dale R, Paris C. Detecting emails containing requests for action. NAACL-HLT 2010. [aclanthology.org](https://aclanthology.org/N10-1142/)
86. Microsoft Research Blog. Email overload: using machine learning to manage messages and commitments (Azarbonyad et al., WSDM 2019). [microsoft.com](https://www.microsoft.com/en-us/research/blog/email-overload-using-machine-learning-to-manage-messages-commitments/)
87. Mukherjee S, et al. Smart To-Do: automatic generation of to-do items from emails. ACL 2020. [aclanthology.org](https://aclanthology.org/2020.acl-main.767)
88. Gruenstein A, Niekrasz J, Purver M. Meeting structure annotation: data and tools. SIGdial 2005 (action-item annotation agreement). [PDF](https://sls.csail.mit.edu/archives/root/publications/2005/sigdial05_gruenstein.pdf); Purver M, et al. Detecting and summarizing action items in multi-party dialogue. [sri.com](https://www.sri.com/publication/speech-natural-language-pubs/detecting-and-summarizing-action-items-in-multi-party-dialogue/)
89. Parasuraman R, Manzey DH. Complacency and bias in human use of automation: an attentional integration. Human Factors. 2010;52(3):381-410. [PubMed](https://pubmed.ncbi.nlm.nih.gov/21077562/)
90. Dietvorst BJ, Simmons JP, Massey C. Algorithm aversion: people erroneously avoid algorithms after seeing them err. J Exp Psychol Gen. 2015;144(1):114-126. [PDF](https://faculty.wharton.upenn.edu/wp-content/uploads/2016/11/20-Dietvorst-Simmons-Massey-2015.pdf)
91. Horvitz E. Principles of mixed-initiative user interfaces. CHI 1999. [microsoft.com](https://www.microsoft.com/en-us/research/publication/principles-mixed-initiative-user-interfaces/)
92. David Allen Company. Episode #318: AI in your GTD practice. 2025. [gettingthingsdone.com](https://gettingthingsdone.com/2025/07/ai-in-your-gtd-practice/)
93. Leadership in Change. GTD in the age of AI with David Allen (third-party report of a 2026 live session). [leadershipinchange.com](https://leadershipinchange.com/p/gtd-in-the-age-of-ai-with-david-allen) (no transcript found)
94. Practitioner GTD servers for AI assistants: gtd-mcp; talos-gtd ("AI suggests, human approves"); Xebia, What does it take to let ChatGPT manage my Todoist tasks. [docs.rs/gtd-mcp](https://docs.rs/crate/gtd-mcp/latest); [lobehub talos-gtd](https://lobehub.com/zh/mcp/pentaxis93-talos-gtd); [xebia.com](https://xebia.com/blog/what-does-it-take-to-let-chatgpt-manage-my-todoist-tasks/)
