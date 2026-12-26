# Pile app: design brief

The page in this folder (`index.html`, `pile.js`, `pile.css`, built by `openloops.pile_page.render`, served by `openloops.board_server.mk_app` at `pile/`). A change of look or layout is a change here first.

## 1. What it is

- **Kind:** a personal capture list (an inbox in the GTD sense), one person, mostly on a phone.
- **The person:** the owner, who captures by voice ("Add to My Pile") and empties the pile later, often from a phone.
- **Top tasks, in the owner's words:** "add to my pile"; go through it, oldest first, and edit, drop or delete what is there ("when I edit a item of the pile, or delete an item of the pile"); know what still waits ("the users should know so they're not surprised"); "access the backend storage from the app (open a tab at the issue that stores the pile item)".

## 2. Look

- **Direction:** quiet, on openloops' dashboard tokens (`openloops.dashboard.CSS`: ground, surface, ink, rule, the state colours), the same palette as the phone board and the crow's nest, so moving between them reads as one place. Body in the system sans; the tokens' serif for the heading "Pile"; mono for meta (numbers, ages). The page fetches nothing, so no web font (the crow's nest made the same choice, 2026-11-28).
- **Colour means only where a tap stands:** waits (grey, `--waits`), done (green, `--free`), failed (`--unsure`). Links use `--accent`. Nothing else is coloured.
- **Icons:** inline SVG in one stroke style (chevron right for a card that opens, chevron left for the way back, clock, check, triangle, external link). Every icon-only control has a name (its `aria-label` and tooltip).

## 3. Layout

- One column, 52rem wide on a wide window (the probe's `wide-unused` is expected: the order of a short list matters more than the width).
- **Standalone:** no bar; the heading "Pile, N open, oldest X" with Select at its end, then the capture field and Add, then the search field and "Copy all (4)", then the cards. A pile of one has no search row.
- **Opened from another page** (`?back=<a path on this site>&from=<its name, 40 characters at most>`): one thin bar with the way back ("‹ Crow's nest", going back in history when the owner came from there) and Select at its end. With it there are three rows of controls above the first card on a phone: the bar, the capture field and the search.
- **The search** (two items or more): words and numbers in any order, case and accents folded, over each item's number and words and over captures not filed yet; the list narrows as one types, under "2 of 14 match" and Clear. The heading's count stays the whole pile. The field is one element for the life of the page and the list is drawn around it, so a repaint keeps the caret and the phone's keyboard.
- **The address names what is open or searched:** `#q=<words>` is a search, which it says before an open card; `#N` opens card N and brings it into view; opening or closing a card replaces the address (a refinement, not a new place), and the page tells the shell around it (`postMessage({type: "place", hash})`) so the address bar shows it.

## 4. Actions

| Action | Where | Form | Selection |
|---|---|---|---|
| Add (capture) | first, a field that grows and a solid button | label | one |
| Open a card | the card's first line, with the disclosure mark | the words | one |
| Edit | an opened card | label; while an edit waits it says why it cannot be used yet | one (the words are that item's) |
| Drop… | an opened card | label, then "Drop because:" and three reasons or one's own words | several (one reason for all) |
| Copy for a session | a closed card's end; an opened card | icon with a name; label | several (joined): "Copy all (4)" for what is shown |
| On GitHub | an opened card, before Delete | label and external-link icon, new tab | one (an issue per item) |
| Delete | an opened card, apart at the row's end | label | several |
| Undo | the toast at once, then "Removed today" for a day | label | one per tap or batch |
| A state mark | end of a card's first line; Removed today; a new capture | icon with a name; tapping it opens its explanation | n/a |

## 5. Where a tap stands

A tap is saved on the board at once, and reaches GitHub only when the Mac's receiver has run it, a few minutes later. Every change that is not on GitHub yet says so:

- **A mark** on the card (an edit), in Removed today (a drop or a delete) or on a new capture: clock "Edit requested: waiting for the Mac", check "Edited on GitHub" (kept for an hour after, then gone), triangle "… not done: <why>". The state is the kit's (`pileStatus`), from the event's receipt.
- **Tapping a mark** opens a short note under the line: when it was asked, what happens next, when the Mac last checked the board (the receiver's heartbeat, `board-store/meta`), and a link to the issue (or to the GitHub comment once it is done). A save opens the note at once.
- **One line under the field** while anything waits: "N changes wait for the Mac · last check X min ago", in the warning colour when the Mac has not checked for 15 minutes (`receiver_stale_minutes`).

## 6. Acceptance

`tests/test_pile_page.py` (a real browser at phone width against a made-up board): oldest first with age and words; a card opens to its five actions at 44 px, and the address says which; an address opens its item; a capture is one board event; an edit shows its mark and note, and turns to done with its receipt; a delete shows where it stands in Removed today; a drop takes a reason and Undo; a Mac that has not checked is said; several items go at once with one Undo; the way back is drawn as an icon and a name, never to another site, and moves Select into the bar; an edit that waits is said before another; signed out is said, never an empty pile. The server half: the page is the owner's only, with its own headers (framed by this site only), and a desk can leave it out.

## 7. Decisions

| Date | Decision | Why |
|---|---|---|
| 2026-12-20 | The Pile is an app of its own, here, served beside the board; the crow's nest links to it with a way back | The owner: "all these crowsnest tools be independent tools as well ... pile should be an app itself ... wiring ... to go back to the crowsnest if I went to it from the crowsnest". Built from the crow's nest's Pile place (design-reviewed twice), moved here, where the pile's other code lives. |
| 2026-12-20 | Each tap that is not on GitHub yet carries a mark that explains itself, and each item links to its issue | The owner: "it is not immediately reflected in the backend storage ... the users should know so they're not surprised ... a certain state ... 'edit-requested' or 'deletion-requested', with some subtle color icon". |
| 2026-12-20 | The list's time ("written at 11:44") is said once, at the end, not in the heading | The design review: freshness was said twice in two formats, and the heading had to wrap. |
| 2026-12-26 | Search and one-tap Copy came over from the board's Pile tab, which is gone (#463, #536) | They were the two things the tab had and this page had not. |
| 2026-12-26 | A selection names the picks the search hides ("Hidden by the search: #7, #12") and its actions carry the whole count ("Delete 3"); no second tap is asked | The tab asked for a second tap, since its Undo was a list further down. Here Undo is the toast at once, and names say more than a count. |
| 2026-12-26 | An address of an item that is not in the list says so under the heading, with when the list was written and a link to the issue (#536) | The plain list opened and said nothing, so a link from a message looked broken. It says "not in this list", never "gone": the list may be older than the item, or hold it back. |
