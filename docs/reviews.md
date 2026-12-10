# Two reviews: `ol review` and crowsnest's review band

Two tools prepare a review, and they look at different things. **Do `ol review` weekly.** The crowsnest band is a short pass you make whenever you look at the report page; it does not replace the weekly review.

| | `ol review` (openloops) | the review band (crowsnest) |
|---|---|---|
| What it reviews | your **loops**: commitments you or an agent captured (`ol capture`, `ol remind`) | the **report's rows**: live Claude Code sessions and what each one asks of you |
| What it lists | Get clear: the loops' In list (loops captured but not clarified), an agent's proposals. Get current: overdue, reminders that fired and are still open, what comes up soon, Waiting For items to chase, projects with no next action. Get creative: a sample of Someday/Maybe | rows put off too often (`snoozed`), `needs_you` rows seen and left untouched (`stale`), `working` sessions stuck in one status (`stuck`), rows you marked done whose session never moved (`unmoved`), rows whose session has not said where it stands (`unclassified`) |
| How often | weekly: GTD's Weekly Review, as exceptions ([the research](research/gtd-and-organisation-systems.md), §1.4 and §5.2) | whenever you look at the page: it is computed each time the page is published (on its schedule), shown collapsed once you have marked anything, about two minutes, one tap per row ([crowsnest's research](https://github.com/addaix/crowsnest/blob/main/crowsnest/data/skills/crowsnest-report/references/triage-ux.md), §2.7) |
| Where the code is | `GTD.review` in `openloops/gtd.py`, `ol review` | `review_of` and `review` in `crowsnest/attention.py`, the report page |

Neither one covers the capture pile (`ol pile`, the In list of issues in your pile repository) or the manual tasks you owe (`ol owed`): go through those separately, ideally in the same weekly sitting.

The two reviews do not overlap: a loop is not a session row, and the band never lists a loop. When a session asks for something that outlives the session (a follow-up next week, a decision to come back to), capture it as a loop, and from then on `ol review` carries it. The weekly review packet ([openloops#63](https://github.com/addaix/openloops/issues/63)) builds on `ol review`; the band stays crowsnest's.
