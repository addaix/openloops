# The organising method as a seam: GTD and its alternatives, and the interface they share

*2026-11-28 · standard depth · scope: Zettelkasten-style capture and the note apps that implement it; a uniform operations table for GTD, PARA/CODE, Zettelkasten, Bullet Journal, Personal Kanban, Eisenhower, Autofocus and Agile Results; the seam interface derived from it; prior art for pluggable methods in task software · requested for: making the organising method of a one-person commitment system (`openloops.loops.Loop`) a keyword seam, with only GTD implemented behind it.*

## Summary and recommendation

**What the methods share.** Every method studied does some of five things to an item: it is *captured* somewhere, *clarified* (a decision about what it is), *organised* (put in a bucket), *reviewed* (looked at again on a cadence) and *engaged* (chosen as the next thing to do). No method does all five with equal weight. GTD is the only one with a heavy clarify step [1]. Kanban and Autofocus have almost none [2][3]. PARA and Zettelkasten have no engage step for actions [4][5]. The Eisenhower matrix has no capture and no review: it is a way of ranking, not a system [6][7]. So an interface built from GTD's five steps fits the others only if every slot can be left empty and fall back to a neutral default.

**What the software converged on.** Tools that let users swap methods keep one neutral item record and make the method a *vocabulary of buckets mapped onto a small fixed set of types*, plus saved views and alerts. Org mode lets each file declare its own TODO keywords, split by a bar into open and done [8]. Obsidian Tasks lets users invent any status but makes each one declare one of six fixed types (TODO, IN_PROGRESS, ON_HOLD, DONE, CANCELLED, NON_TASK), and behaviour follows the type, not the name [9]. Amazing Marvin implements methods as bundles of individually toggled features ("strategies") loaded from a workflow library, including GTD, Eisenhower and 1-3-5 [10][11]. Its Eisenhower matrix is *computed* from due dates and priority stars, not stored [7]. Logseq ships two marker vocabularies (LATER/NOW and TODO/DOING) and the user picks one in settings [12].

**Recommendation (design opinion, grounded in the two findings above).** Make the method a frozen dataclass of plain data and pure functions, `Method`, passed as one keyword argument (`method=GTD`) wherever loops are created, moved, reviewed or chosen. Its slots are:

- `name`; `places`, a mapping from each bucket name to one of five neutral **roles** (`inbox`, `actionable`, `waiting`, `incubating`, `reference`), in the Obsidian Tasks pattern; `inbox`, the place capture lands in; `fields`, the optional `Loop` fields the method reads.
- `clarify(loop) -> Proposal | None`, `organise(loop, place, **changes) -> Loop`, `review(loops, now) -> list[ReviewItem]`, `engage(loops, now, *, context, minutes, energy, limit) -> list[Candidate]`.

Every function slot has a neutral default (no proposal, move with validation only, no exceptions, a due-then-age ranking), so a method declares only what it actually has. The lifecycle stays in `Loop.state` (A2A names) and the times stay in `remind_at` and `due`; neither belongs to the method, so the reminder runner never needs to know which method is active. `Loop.list` becomes a plain string, validated against the active method at the boundary where a loop is created or moved, not in `Loop.__post_init__`, so that changing method never makes a stored loop unreadable. Roles make a method switch a mechanical migration (map each place to the new method's place with the same role). Implement only `GTD`. Ideas (Zettelkasten) are better served by a second method composed with GTD than by more GTD lists, but that composition should not be built until it is needed.

**As built (ADR-017).** `openloops.method.Method` is a `typing.Protocol`, and `openloops.gtd.GTD` the one implementation. Two departures from the recommendation above: `clarify` takes the *answers* to the method's own `questions` rather than a loop (the reading of an item is the agent's or the owner's; the decision tree is the method's), and places carry no roles yet, because nothing outside the method needs them until a second method or a migration exists. Both are additions at the same seam when they are needed.

## What already exists (in-house)

- **The GTD report** [13] (2026-11-19) covers GTD precisely (five steps, clarify tree, lists, weekly review, horizons, the four criteria for engaging), Bullet Journal migration, PARA, Personal Kanban, Eisenhower and Covey, Forster's closed lists, time blocking, Zen To Done, Agile Results, Ivy Lee, Pomodoro, Inbox Zero, Sunsama and Motion, OKRs, and how OmniFocus, Things, Todoist, NirvanaHQ, Taskwarrior, org mode and Apple Reminders model GTD. Its central design claims, reused here without re-deriving them: one record type with every list as a view; defer and due as separate fields; proposals are not commitments; the review packet lists exceptions only [13].
- **The record** [14]: `openloops/loops.py` defines `Loop` with `state` (A2A lifecycle), `list` validated against `LISTS = ("in", "next", "waiting", "someday", "reference")`, and the optional fields `project`, `area`, `contexts`, `energy`, `minutes`, `remind_at`, `due`, `waiting`, `available_when`, `done_when`, `carried`, `source`, `proposed_by`. ADR-013 records the state/list split.
- **Not found in-house**: no earlier research on Zettelkasten, note-app capture flows, or pluggable methods in task software (searched the fleet's indexed reports and the openloops, equerry and crowsnest docs).

## 1. Zettelkasten-style capture and the note apps

### 1.1 Luhmann and Ahrens

Ahrens' *How to Take Smart Notes* (2017) describes three kinds of note [5][15]. **Fleeting notes** are "there for capturing ideas quickly while you are busy doing something else"; they are rewritten and then discarded, ideally within a day or two [5]. **Literature notes** are brief notes, in your own words, on what you read, kept with the reference in a reference manager [5]. **Permanent notes** (the Zettels) are self-contained, written as if for print, one idea per note, linked to the notes they relate to, and "never thrown away" [5]. **Project notes** sit outside the slip-box and serve one writing project [5]. The workflow: write fleeting notes, turn them into literature notes or Zettels, file the Zettels with links, and when writing, draw a linear path through the network [5][15].

Luhmann himself described the slip-box as a "communication partner" whose value comes from links activated when writing or querying, and from surprise: a note found by following links that the writer did not expect [16].

What this means for the five operations:

- **Capture**: fleeting notes, anywhere, fast.
- **Clarify**: the most demanding of any method: rewrite in your own words, decide whether it is one idea, decide what it connects to. The decision is not "is it actionable?" but "is it worth a permanent note, and where does it link?".
- **Organise**: no buckets in the GTD sense. Place comes from links and (in Luhmann's box) a branching numbering, not from folders [16].
- **Review**: no scheduled review of the whole box. The one cadence is the fleeting-note deadline (process within a day or two) [5].
- **Engage**: absent for actions. The writing project chooses which notes are used [5].

### 1.2 Ideas are a separate pipeline, with a different inbox logic

The clearest statement found is from the Zettelkasten community: a task or communication inbox aims at *completeness* ("we want to handle everything so we can trust that the system has not missed anything"), whereas for an information inbox "the goal is to filter as much as possible" [17]. Practitioners keep the slip-box and the task system in separate containers, using the Zettelkasten as reference and a task tool (often org mode) for actions [17][18]. The same site distinguishes Forte's Building a Second Brain, "a system for resource management", from the Zettelkasten, "a method for working with ideas themselves" [18].

GTD agrees on the split from the other side: its clarify tree sends non-actionable items to Someday/Maybe or Reference and stops caring about them [13]. Design consequence (opinion): a system that captures the owner's *ideas* as well as todos should not force ideas through a completeness review. An idea left unprocessed is acceptable; an unprocessed commitment is not. This is the strongest argument for the seam supporting more than one method at once, eventually.

### 1.3 How the note apps implement capture and processing

| App | Capture | Processing / clarify | Organise | Review | Engage (choosing what to do) |
|---|---|---|---|---|---|
| Tana | Quick Add saves a thought to today's daily note "for later processing" [19] | Apply a supertag, which gives the node a typed template of fields; a `#task` Status field can default to Inbox [20] | Supertags (types) and fields, not folders; supertags can extend each other [20] | User-built search nodes, e.g. "tasks created in the last 24 hours", gone through at the end of each day [21] | A day's Agenda field picks tasks from a search of open `#task` nodes [21] |
| Logseq | The journal page for today | Mark a block with a task marker | Markers: LATER → NOW → DONE by default, or TODO → DOING → DONE, chosen in settings [12] | User-written queries over markers and dates [12] | A NOW query, often hiding future-scheduled tasks [12] |
| Roam | The Daily Notes page, the first screen on opening [22] | Cmd-Enter turns a block into a TODO [22] | Links and tags; a dated task appears on that day's page through linked references [22] | None built in | Built-in TODO page, or the day's linked references [22] |
| Obsidian (Tasks plugin) | Usually a heading in the daily note, or an inbox note, by user setup | Write a checkbox; custom statuses with typed behaviour [9][23] | Notes and folders; status types | `tasks` query blocks embedded in notes | Query blocks (e.g. not done, due today) |
| Notion | Pages and databases | Template-defined properties | Databases; the official Second Brain template implements PARA [24] | None built in | Database views |

The pattern across all five (design opinion): capture lands in a *dated* place (the daily note) rather than a named inbox, processing is *typing* the item (a supertag, a marker, a status), and review and engagement are *saved queries* the user writes. None ships a review ritual. That is the step GTD treats as critical and the one practitioners drop [13].

## 2. The operations, per method

One row per method. "—" marks an operation the method does not define.

| Method | (a) Capture | (b) Clarify: the decision | (c) Organise: buckets, and their kind | (d) Review: cadence, what it surfaces | (e) Engage: how the next thing is chosen |
|---|---|---|---|---|---|
| **GTD** [13] | Everything into a few trusted in-baskets | What is it, is it actionable, what outcome, what next action; 2-minute rule; delegate or defer | Lists: In, Next (by context), Waiting For, Projects, Someday/Maybe, Reference, Agendas; calendar and tickler for dated items. Lists are a state of the item | Daily (calendar, actions); Weekly Review: get clear, get current, get creative. Surfaces stalled projects, stale waiting-fors, the someday list | Four criteria in order: context, time available, energy, then priority |
| **PARA / CODE** [4][25][26] | Capture into notes (CODE's C), from many sources | Light: which project or area does this serve? Progressive summarisation (distil) happens later, on reuse [26] | Folders: Projects, Areas, Resources, Archives, "organised by actionability" [4] | Placing a note in a project folder schedules it for review on that project's horizon; areas less often; resources only when used; archives never [26]. Practitioner accounts of weekly and monthly reviews exist but are secondary [27] | — (PARA is for notes; actions live in a task manager) |
| **Zettelkasten** [5][16] | Fleeting notes | Rewrite in own words; one idea; what does it link to | Links and numbering, not buckets; three note kinds (fleeting, literature, permanent) act as stages | Only the fleeting-note deadline (a day or two) | — (the writing project chooses notes) |
| **Bullet Journal** [28][29] | Rapid logging into the daily log | Bullet type: task, event or note; signifiers (priority `*`, inspiration `!`) [29] | Logs: daily, monthly, future, plus collections. Task marks are states: done `X`, migrated `>`, scheduled `<` [29] | Monthly migration: every open task is rewritten by hand or dropped; "if an entry isn't worth the effort to rewrite, then it's probably not that important" [28] | Today's daily log, priority signifier first |
| **Personal Kanban** [2][30] | Into the backlog | Barely: is it ready (clear enough to start)? | Columns: Backlog, Ready, Doing, Done. Columns are a state of flow; order within a column is priority | Continuous: the board is the review. WIP limit on Doing (often three) [30]; stuck items are visible | Pull the top of Ready when Doing is under its limit [30] |
| **Eisenhower** [6][7] | — | Urgent? Important? | Four quadrants (do, schedule, delegate, drop). In software usually *derived*: Marvin computes urgency from due and end dates and importance from priority ratings [7] | — (Covey's Quadrant II question can be added as a review check [6][13]) | Quadrant 1, then Quadrant 2 |
| **Autofocus** (Forster) [3] | Append to the end of one long list | — | One list, in pages; dismissed items set apart | Automatic: a page with no action on a pass is dismissed; dismissed items are reviewed later [3] | Scan a page and do what "stands out"; intuition, not a rule |
| **Agile Results** (Meier) [31] | — (works over whatever list exists) | — | Outcomes, not items: three wins for the week, three for the day | Monday Vision, Friday Reflection (three going well, three to improve) [31] | Today's three outcomes |

**Reading the table.**

1. **Capture** is near universal; only Eisenhower and Agile Results assume a list already exists.
2. **Clarify** varies the most: heavy in GTD and Zettelkasten (but asking different questions), a single classification in Bullet Journal and Eisenhower, absent in Autofocus and close to absent in Kanban.
3. **Organise** splits into two kinds. GTD, Bullet Journal and Kanban put an item in *one* bucket that describes its state. PARA and Zettelkasten organise by *what the item belongs to* (a project, an area, linked notes). Eisenhower's buckets are a function of two attributes. So "place" cannot mean the same thing for all of them, which is why the recommendation maps places onto roles and lets a method's places be derived.
4. **Review** is where the methods differ most in cadence: weekly (GTD), monthly (Bullet Journal), continuous (Kanban), automatic aging (Autofocus), project-horizon (PARA), none (Eisenhower). What they share is the *output*: a short list of items that need a decision. That is the "packet of exceptions" shape [13].
5. **Engage** is either a filter-then-rank (GTD's four criteria, Eisenhower's quadrant order), a pull (Kanban), a fixed short list (Bullet Journal's day, Agile Results' three), or a human intuition (Autofocus). PARA and Zettelkasten have none for actions.

## 3. The seam interface

### 3.1 What is shared, and what is method-specific

| Concern | Shared by all methods (stays in the core) | Method-specific (goes behind the seam) |
|---|---|---|
| Lifecycle | `Loop.state` in A2A names: done, cancelled, rejected are terminal everywhere. Org mode's done bar [8] and Obsidian's DONE/CANCELLED types [9] show every method needs this split and none needs to own it | — |
| Times | `remind_at` (comes back), `due` (deadline), `created`; the reminder runner `evaluate` | Whether due counts as urgency (Eisenhower), or a scheduled date moves an item (Bullet Journal's future log) |
| Provenance and trust | `source`, `proposed_by`, `log`; a proposal never commits [13] | — |
| Buckets | That a loop sits in exactly one named place (`Loop.list`), and that every place has a neutral role | The names of the places and which ones exist |
| Item attributes | The fields exist on `Loop` | Which fields a method reads (GTD: contexts, energy, minutes, project; Kanban: an order; Eisenhower: an importance) |
| The five operations | Purity: no clock read, no I/O, `now` passed in, results are data the caller acts on (as `evaluate` and ADR-014 already require [14]) | The bodies of clarify, organise, review and engage |

### 3.2 Proposed interface (design opinion)

```python
Role = Literal["inbox", "actionable", "waiting", "incubating", "reference"]

@dataclass(frozen=True)
class Proposal:              # what clarify returns; an agent shows it, the owner accepts
    loop_id: str
    place: str
    changes: Mapping[str, Any]          # e.g. {"title": "Email X the draft", "contexts": ("@mac",)}
    why: str
    questions: tuple[str, ...] = ()     # what only the owner can answer

@dataclass(frozen=True)
class ReviewItem:            # one line of a review packet: something that needs a decision
    kind: str                # "inbox-not-empty", "stalled-project", "stale-waiting", "carried-too-often"...
    loop_ids: tuple[str, ...]
    say: str                 # one sentence for the owner
    options: tuple[str, ...] = ()

@dataclass(frozen=True)
class Candidate:             # one line of an engage answer
    loop_id: str
    why: str

@dataclass(frozen=True)
class Method:
    name: str
    places: Mapping[str, Role]                 # bucket name -> neutral role
    inbox: str                                 # where capture lands; must be in places
    fields: frozenset[str] = frozenset()       # optional Loop fields this method reads
    clarify: Callable[[Loop], Proposal | None] = no_clarify
    organise: Callable[..., Loop] = move_checked          # (loop, place, **changes) -> Loop; raises on a bad move
    review: Callable[[Iterable[Loop], datetime], list[ReviewItem]] = no_review
    engage: Callable[..., list[Candidate]] = due_then_age  # (loops, now, *, context, minutes, energy, limit)

GTD = Method(
    name="gtd",
    places={"in": "inbox", "next": "actionable", "waiting": "waiting",
            "someday": "incubating", "reference": "reference"},
    inbox="in",
    fields=frozenset({"project", "area", "contexts", "energy", "minutes", "waiting", "carried"}),
    clarify=gtd_clarify, organise=gtd_organise, review=gtd_weekly_review, engage=gtd_four_criteria,
)
```

Why these choices:

- **A frozen dataclass of functions, not a class hierarchy.** A method is data plus four pure functions. Defaults on each slot mean a method that lacks an operation simply does not set it, which is what section 2 shows most methods need. A `typing.Protocol` with the same attributes can be published for anyone who prefers to write a class.
- **Places map to roles.** Code that must work under any method (the phone board's grouping, "never push a proposal", the migration when the method changes, "what counts as waiting on someone") asks the role, not the name. This is the Obsidian Tasks design [9], and org mode's done bar is its two-role version [8]. Five roles are enough for every method in section 2; done and cancelled are not roles because they are states.
- **`fields` is declared, not inferred.** It lets a front end show only the attributes the active method uses, as Marvin does when strategies are toggled [10], and lets `clarify` say which fields it filled.
- **Validation moves out of `Loop`.** `Loop.__post_init__` keeps checking `state` (method-neutral) but no longer checks `list`. `new_loop(..., method=GTD)` and `method.organise` check the place. A loop read from storage with a place the active method does not know is not an error: the default review reports it as an exception ("3 loops are in places this method does not have"), and `adopt(loop, method)` maps it by role.
- **The owner's attention is the budget.** `review` returns exceptions only, and `engage` returns at most `limit` candidates, because the owner's attention is the costliest resource in the system and agents can do the sweep that produces the short list [13]. Neither function changes a loop.

### 3.3 What each method would put in each slot

| Method | `places` (name → role) | `inbox` | `clarify` | `organise` | `review` | `engage` | Stretch? |
|---|---|---|---|---|---|---|---|
| **GTD** (implemented) | in→inbox, next→actionable, waiting→waiting, someday→incubating, reference→reference | in | The clarify tree: actionable? outcome? next action (verb first), context, minutes, energy; project if more than one step | Validates: `next` needs a context or is flagged; `waiting` needs `waiting.on` | Weekly: In not empty; active project with no next or waiting loop; stale waiting-for; carried ≥ N; someday sample | Filter by context, then minutes ≤ available, then energy, then rank by due and age | No |
| **Personal Kanban** | backlog→incubating, ready→actionable, doing→actionable (sets `state="working"`) | backlog | Default (none), or "is it ready?" | Refuses a move into `doing` above the WIP limit | Doing over limit; items in doing longer than N days; empty ready column | The top of `ready`, only if doing is under the limit | Needs an order within a column: `Loop` has no rank field |
| **Bullet Journal** | today→actionable, month→actionable, future→incubating, collection:*→reference | today | Bullet type: task (stays), note (→ a collection), event (→ calendar, out of scope) | Migrating increments `carried`; scheduling sets `remind_at` and moves to `future` | Monthly migration: every open loop in `month` must be re-decided (keep, schedule, drop) | Today's loops, priority first | No: `carried` already exists for this [13] |
| **Eisenhower** | do→actionable, schedule→incubating, delegate→waiting, drop→(proposes `canceled`) | — (uses the default inbox from another method) | Asks urgent? important? | Places are *derived*: urgency from `due`, importance from a field `Loop` lacks [7] | Default (none); optionally "Quadrant II item not touched in N weeks" [6][13] | Quadrant 1, then 2 | **Yes**: it is a ranking over attributes, so storing a quadrant duplicates `due` and goes stale as the deadline nears. Better as an `engage` strategy usable inside another method |
| **PARA** | project→actionable, area→actionable, resource→reference, archive→reference | inbox (Forte's notes inbox) | "Which project or area does this serve?" | Sets `project` or `area`; place follows from which is set | Projects with no activity in N days; areas with no active project [13] | — falls back to `due_then_age` | **Partly**: PARA organises notes; a loop's PARA place is mostly derived from `project`/`area` |
| **Zettelkasten** | fleeting→inbox, literature→reference, permanent→reference | fleeting | "One idea? In your own words? Links to what?" (an agent can draft the rewrite; only the owner can judge it) | Needs links between loops: `Loop` has no `links` field | Fleeting notes older than two days [5]; *filter* logic, never a completeness demand [17] | — | **Yes** for a commitment system: it is a second pipeline for ideas, not a way to organise todos |
| **Autofocus** | list→actionable, dismissed→incubating | list | Default (none) | Append only | Pages with no action on a pass → propose dismissal | Show one page; the owner picks what stands out | Engage is intuition by design; the function can only present the page |
| **Agile Results** | (reuses GTD's places) | — | — | — | Friday Reflection prompt | Today's three outcomes | **Yes**: it is a layer over another method, closer to a review and engage policy than a method |

**The test the interface passes.** Kanban, Bullet Journal and Autofocus fill the slots with their own content, and with different ones left empty, so the interface is not GTD with renamed lists. **Where it strains.** Eisenhower and Agile Results are better expressed as `engage` or `review` strategies plugged into another method than as methods. Zettelkasten is a different pipeline. PARA describes where items belong more than what state they are in. Three missing `Loop` fields show up (an order within a place, an importance, links between loops). None is needed for GTD, so none should be added now (design opinion: add each when the method that needs it is built).

### 3.4 Composition, later (design opinion)

Two observations suggest that the eventual shape is several methods at once rather than one switch. Marvin's workflow snippets are applied on top of an existing setup, while a "complete workflow" replaces it [11]. And the evidence in 1.2 says ideas want a filtering inbox while commitments want a complete one [17]. A combinator `compose(gtd, zettelkasten, route=...)` would give a method whose places are the union (names must not collide), whose `clarify` routes by GTD's first question (actionable or not), and whose `review` concatenates both packets. The same combinator would let Eisenhower's ranking stand in for GTD's priority step (`replace(GTD, engage=eisenhower_rank)`). Building it now would be speculative. The interface above allows it without change, because a method is a value.

## 4. Prior art: pluggable methods in task software

| Tool | How the method is modelled | What it changes at runtime | Lesson for the seam |
|---|---|---|---|
| **Amazing Marvin** | Most features are optional and switched on and off as "strategies", each with its own settings [10][32]. A *workflow* is "the process you use to prioritize, plan and work off your to-dos"; the workflow library holds methodology workflows (GTD, Eisenhower, 1-3-5) that turn on a set of strategies for you [11]. A workflow can be saved as a *snippet* (added to the current setup) or *complete* (starts from a clean slate) [11]. With no strategies on, the default is basic day planning [11] | Views, alerts, fields shown. The "Ultimate GTD workflow", based on David Allen's drawings for an ideal GTD app, fills Next Actions, Waiting For and Someday/Maybe and adds two alerts: Inbox items need processing, and projects have no next action [33] | A method is a bundle over one neutral item model. GTD's review is expressed as alerts (exceptions). The neutral default exists and is useful on its own. Eisenhower is computed from dates and priority [7] |
| **Marvin funnel** | Seven narrowing stages: Backburner, Master List, Planning Ahead, Orbit, Today, Spotlight, Focus; named workflows are sequences of stages (Day Planner: Master → Orbit → Today → Focus) [34] | Which stages are in use | Engage as a pipeline of narrowing filters, which is GTD's four criteria generalised |
| **Todoist** | Editorial guides to methods and a quiz that recommends one [35]; templates (GTD, Eisenhower, Kanban) that create projects, filters and labels in the account [36] | Nothing: the template is one-time scaffolding over a neutral model | The method lives in the user's head and in saved filters; the app does not know it. That is the zero-seam baseline |
| **Org mode** | Per-file keyword sequences: `#+TODO: TODO FEEDBACK VERIFY \| DONE CANCELED`; keywords after the bar always mean done [8]; several sets can run in parallel | The keywords cycle and their colours | Method-specific names over a two-valued neutral lifecycle; parallel sets are composition |
| **Obsidian Tasks** | Any custom status, but each declares one of six types (TODO, IN_PROGRESS, ON_HOLD, DONE, CANCELLED, NON_TASK); search, done dates and recurrence follow the type [9][23] | Behaviour follows the type | The direct model for `places → role` |
| **Logseq** | Two built-in marker workflows, LATER/NOW/DONE or TODO/DOING/DONE, chosen in settings [12] | The marker cycle | A literal method switch, at the vocabulary level only |
| **Taskwarrior** | Reports are configuration (`report.<name>.filter`, `.columns`, `.sort`); built-in reports such as `next` can be redefined [37]; `next` sorts by an urgency score whose coefficients, including per tag, are configurable [38] | Which items a report shows and in what order | `engage` as a configurable scoring function over neutral fields |
| **Tana** | Supertags turn a node into a typed object with a template of fields; supertags can extend others; a `#task` Status can default to Inbox [20] | The schema of each item type | A method can be expressed as a schema (`fields`) plus a default place (`inbox`) |
| **Notion** | Templates, including the official PARA ("Second Brain") template from Forte Labs [24] | Nothing after setup | Same as Todoist |

**What the prior art agrees on.** (1) The item record stays neutral, and the method supplies names and views. (2) Where behaviour must not depend on the user's chosen names, tools map names onto a fixed small set of types [8][9]. (3) Review, where it exists at all, is expressed as alerts or saved queries that surface exceptions [33]. (4) Only Marvin treats a method as something to switch at runtime, and it does so by toggling features rather than by swapping one monolithic "method" object [10][11]. No tool found exposes the clarify step as a pluggable function, because none of them has an agent doing the clarifying. That slot is the novel part of this design (unverified absence: a search miss is not proof).

## 5. Implementing GTD behind the seam

These are design opinions for the implementation that follows this report.

1. **Keep `LISTS` as `tuple(GTD.places)`** for backward compatibility, and default every `method=` argument to `GTD`, so existing callers and stored loops behave as before.
2. **`gtd_clarify`** returns a `Proposal` built from the clarify tree in [13] §1.2, using only what the loop already carries; it never calls a model. A model-backed clarifier is a later strategy passed in the same slot.
3. **`gtd_weekly_review`** returns the exception kinds listed in [13] §5.2 and §5.5 (In not empty, stalled project, waiting-for past its chase date, `carried` at or above a threshold, loops in unknown places), each with a one-sentence `say`. Thresholds are keyword arguments with defaults (the open-closed rule), bound with `functools.partial` when building `GTD`.
4. **`gtd_four_criteria`** filters by context, minutes and energy before ranking, in that order [13] §1.7, and returns at most `limit` candidates with a `why`.
5. **Tests**: one per method slot for GTD, plus a deliberately tiny second method in the test suite (a two-place Kanban) to prove the core never assumes GTD names. That test is cheap and is the only evidence that the seam is real (design opinion).

## Open questions

- **Exact wording of Ahrens' and Allen's books** was checked only through secondary sources and company material; the book texts were not available to this review [5][13][15].
- **Marvin's full strategy list** is not published in one place; the help-centre navigation names the methodology workflows and snippets, but which strategies each one turns on was seen only for GTD and Eisenhower [7][33].
- **PARA's review cadence**: Forte's own posts tie review to the folder type [26]; the weekly and monthly checklists found are reader notes on the book, not primary [27].
- **Whether ideas belong in `Loop` at all**, or in a separate record linked to loops, depends on how the owner's capture pile is used in practice. That is a product decision, not something this research can settle.

## REFERENCES

1. David Allen Company. GTD Workflow: Clarifying and Organizing (workflow map). 2008. [PDF](https://gettingthingsdone.com/wp-content/uploads/2024/05/GTD_workflow_map.pdf)
2. Benson J, DeMaria Barry T. Personal Kanban (interview, University of Washington Leading Edge, 2012). [washington.edu](https://washington.edu/admin/hr/publications/email/pod/convio/leadingedge/su12/leadingedge-Kanban.html)
3. Forster M. Autofocus 2 Time Management System (AF2), 2009; Revisiting Autofocus, 2021; Autofocus: a closer look at dismissal, 2009. [AF2](https://markforster.squarespace.com/blog/2009/6/27/autofocus-2-time-management-system-af2.html); [Revisiting](https://markforster.squarespace.com/blog/2021/5/10/revisiting-autofocus.html); [Dismissal](https://markforster.squarespace.com/blog/2009/6/13/autofocus-a-closer-look-at-dismissal.html)
4. Forte T. The PARA Method. Forte Labs. [fortelabs.com](https://fortelabs.com/blog/para/)
5. Fast S. Concepts of Sönke Ahrens explained. Zettelkasten.de. [zettelkasten.de](https://zettelkasten.de/posts/concepts-sohnke-ahrens-explained/)
6. FranklinCovey. Habit 3: Put First Things First. 2021. [franklincovey.co.uk](https://www.franklincovey.co.uk/blog/2021/09/08/habit-3-put-first-things-first/)
7. Amazing Marvin Help. Eisenhower Matrix (workflow snippet: urgency from due and end dates, importance from priority ratings); Eisenhower Day Matrix. [Eisenhower Matrix](https://help.amazingmarvin.com/en/articles/3750593-eisenhower-matrix); [Day Matrix](https://help.amazingmarvin.com/en/articles/3750588-eisenhower-day-matrix)
8. Org Mode manual. Per-file keywords. [orgmode.org](https://orgmode.org/manual/Per_002dfile-keywords.html)
9. Obsidian Tasks documentation. Status Types. [publish.obsidian.md](https://publish.obsidian.md/tasks/Getting+Started/Statuses/Status+Types)
10. Amazing Marvin Help. How to turn features on and off with Strategies; How do I get to the strategy settings. [On and off](https://help.amazingmarvin.com/en/articles/1951470-how-to-turn-features-on-and-off-with-strategies); [Settings](https://help.amazingmarvin.com/en/articles/2066580-how-do-i-get-to-the-strategy-settings)
11. Amazing Marvin Help. What is a workflow?; Workflow Library (methodology workflows; snippet versus complete workflow). [What is a workflow](https://help.amazingmarvin.com/en/articles/2567757-what-is-a-workflow); [Workflow Library](https://intercom.help/amazing-marvin/en/articles/3376043-workflow-library)
12. Chapman D. Task Management in Logseq, part 2 (NOW list, scheduled tasks); Logseq community: task markers and workflows. [d3chapma.github.io](https://d3chapma.github.io/2024/06/12/task-management-in-logseq-part-2); [scrapbox.io/logseq-ja (task markers, Japanese)](https://scrapbox.io/logseq-ja/%E3%82%BF%E3%82%B9%E3%82%AF%E3%81%A8TODO) (community sources)
13. In-house. Getting Things Done and other personal organisation systems, for an agent-run task system (research report, 2026-11-19). [docs/research/gtd-and-organisation-systems.md](gtd-and-organisation-systems.md) (its own references give the primary sources for every GTD claim used here)
14. openloops. `openloops/loops.py` (the `Loop` record, `LISTS`, `evaluate`); `docs/adr/013-loops-and-reminders.md`; `docs/adr/014-the-pile-reads-and-plans-the-caller-writes.md`. [github.com/thorwhalen/openloops](https://github.com/thorwhalen/openloops)
15. Ahrens S. How to Take Smart Notes. 2017 (2nd ed. 2022). [takesmartnotes.com](https://takesmartnotes.com/); reader notes: [Matuschak A, notes on the book](https://notes.andymatuschak.org/How_to_Take_Smart_Notes_-_Ahrens)
16. Luhmann N. Communications with Zettelkastens (improved translation). Zettelkasten.de. [zettelkasten.de](https://zettelkasten.de/communications-with-zettelkastens/)
17. Zettelkasten.de. Stop caring about your inbox. [zettelkasten.de](https://zettelkasten.de/posts/stop-caring-about-your-inbox/); forum: How to Zen Things Done? [forum.zettelkasten.de](https://forum.zettelkasten.de/discussion/comment/2134/)
18. Zettelkasten.de. Building a Second Brain and the Zettelkasten. [zettelkasten.de](https://zettelkasten.de/posts/building-a-second-brain-and-zettelkasten/)
19. Tana. Daily notes. [outliner.tana.inc](https://outliner.tana.inc/daily-notes)
20. Tana. Supertags (documentation). [outliner.tana.inc](https://outliner.tana.inc/docs/supertags)
21. Ness Labs. Tutorial: How to manage your tasks with Tana. [nesslabs.com](https://nesslabs.com/tana-task-management)
22. The Sweet Setup. Using Roam Research for GTD-style task management. [thesweetsetup.com](https://thesweetsetup.com/using-roam-research-for-gtd-style-task-management/)
23. Obsidian Tasks documentation. Custom Statuses. [publish.obsidian.md](https://publish.obsidian.md/tasks/Getting+Started/Statuses/Custom+Statuses)
24. Forte Labs. The official Second Brain Notion template. [buildingasecondbrain.com](https://www.buildingasecondbrain.com/notion-template)
25. Forte T. Building a Second Brain: overview (CODE). Forte Labs. [fortelabs.com](https://fortelabs.com/blog/basboverview/)
26. Forte T. Progressive Summarization: a practical technique for designing discoverable notes (review horizon by PARA category). Forte Labs. [fortelabs.com](https://fortelabs.com/blog/progressive-summarization-a-practical-technique-for-designing-discoverable-notes-3459b257d3eb/)
27. Reader highlights of *Building a Second Brain* (weekly and monthly review). Goodreads. [goodreads.com](https://www.goodreads.com/notes/59989919-building-a-second-brain/48392670-paul-mclaughlin?page=4) (secondary)
28. Carroll R. Migration (Bullet Journal FAQ). [bulletjournal.com](https://bulletjournal.com/blogs/faq/migration)
29. Carroll R. What is rapid logging? (bullets and signifiers). [bulletjournal.com](https://bulletjournal.com/blogs/faq/what-is-rapid-logging-understand-rapid-logging-bullets-and-signifiers)
30. Kanban Tool. What is Personal Kanban? (columns, pull, WIP limit). [kanbantool.com](https://kanbantool.com/kanban-guide/personal-kanban) (secondary)
31. Meier JD. Monday Vision, Daily Outcomes, Friday Reflection. [learn.microsoft.com](https://learn.microsoft.com/en-us/archive/blogs/jmeier/monday-vision-daily-outcomes-friday-reflection)
32. Amazing Marvin. All features ("Strategy Settings: turn features on and off"). [amazingmarvin.com](https://amazingmarvin.com/features/all)
33. Amazing Marvin Help. Ultimate GTD workflow. [help.amazingmarvin.com](https://help.amazingmarvin.com/en/articles/5385040-ultimate-gtd-workflow)
34. Amazing Marvin. The Marvin Method (the funnel). [amazingmarvin.com](https://amazingmarvin.com/features/funnel/)
35. Doist. Productivity methods (guides and quiz). [todoist.com](https://todoist.com/productivity-methods)
36. Doist. Todoist templates: productivity methods (GTD, Eisenhower Matrix, Kanban). [todoist.com](https://www.todoist.com/templates/category/productivity-methods)
37. Taskwarrior. Reports. [taskwarrior.org](https://taskwarrior.org/docs/report/)
38. Taskwarrior. Urgency. [taskwarrior.org](https://taskwarrior.org/docs/urgency/)
