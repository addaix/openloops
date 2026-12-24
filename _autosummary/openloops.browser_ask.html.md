# openloops.browser_ask

Does a text hand a person steps in a browser, and does it carry a prompt to paste? (ADR-029)

The rule: **steps in a browser come with a Browser prompt**, a block the person pastes into a
browsing agent (Claude in Chrome), wherever the steps are written: an issue, a comment, a chat
reply, a published page, a note. [`openloops.task_lint`](openloops.task_lint.html.md#module-openloops.task_lint) checks it on a `manual-task` body;
this module is the detector for any text, and [`openloops.browser_prompt`](openloops.browser_prompt.html.md#module-openloops.browser_prompt) the template.

Pure: no I/O, no model, no network, and linear in the text (lines and texts are capped). [`browser_ask()`](#openloops.browser_ask.browser_ask) reads one text and returns a
[`BrowserAsk`](#openloops.browser_ask.BrowserAsk):

- `verdict`: `sure` (a step names a console page or a click path in a named console, or
  several steps do), `maybe` (one weaker sign) or `none`;
- `prompt`: `absent`, `none` (`**Browser prompt:** none: <reason>`, the way to say that
  no prompt is due), `unsafe` (a prompt with no stop rule) or `present`;
- `decision`: what a caller should do, `ask` (stop once and say so), `note` (say so, stop
  nothing) or `pass`. The costs behind it are data: `openloops/data/costs/browser-ask.toml`.

What is *not* a step for the reader, on purpose: quoted text (a blockquote, a code span or
block, `<details>`), a table row, a link to a page, what somebody else did or will do, a
negated step, a step on a device, the writer’s own interface, and a flow that is only “open
this link and sign in”, where a browsing agent would have to stop at every step. A pull request
speaks to reviewers, so there a step must also be addressed to its reader (`place="pr"`).

```pycon
>>> a = browser_ask("In the Netlify dashboard: Forms → Spam filter → Turn on.")
>>> a.verdict, a.prompt, a.decision
('sure', 'absent', 'ask')
>>> browser_ask("The report is at https://example.com/report, see section 2.").decision
'pass'
```

### Module Attributes

| [`PLACES`](#openloops.browser_ask.PLACES)   | Where a text is published.   |
|-----------------------------------------------------------|------------------------------|

### Functions

| [`browser_ask`](#openloops.browser_ask.browser_ask)(text, \*[, place, own_hosts])   | Read *text* (see the module docstring).   |
|----------------------------------------------------------------------------------------------|-------------------------------------------|

### Classes

| [`BrowserAsk`](#openloops.browser_ask.BrowserAsk)(verdict, prompt, decision[, steps])   | What [`browser_ask()`](#openloops.browser_ask.browser_ask) read in one text.                                                                                                 |
|---------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`Step`](#openloops.browser_ask.Step)(text, url, why, line, strong)               | One line that hands over browser work: its `text`, the page it names (`""` for none), and `why` it counts (`console-page`, `click-path`, `in-browser`, `in-console`, `click`, `act`). |

### *class* openloops.browser_ask.BrowserAsk(verdict, prompt, decision, steps=())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What [`browser_ask()`](#openloops.browser_ask.browser_ask) read in one text.

#### as_dict()

The reading as a flat JSON-ready dict.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`object`](https://docs.python.org/3/builtins/functions.html#object)]

#### *property* start *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)*

The first console page a step names, or `""`.

### openloops.browser_ask.PLACES *= ('reply', 'issue', 'comment', 'page', 'note', 'pr')*

Where a text is published. Only `pr` changes the reading (its readers are reviewers).

### *class* openloops.browser_ask.Step(text, url, why, line, strong)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One line that hands over browser work: its `text`, the page it names (`""` for
none), and `why` it counts (`console-page`, `click-path`,
`in-browser`, `in-console`, `click`, `act`).

### openloops.browser_ask.browser_ask(text, `*`, place='reply', own_hosts=())

Read *text* (see the module docstring). `place`: one of [`PLACES`](#openloops.browser_ask.PLACES).
`own_hosts`: hosts whose pages are the writer’s own apps, never a console.

```pycon
>>> steps = "In the Netlify dashboard:\n1. Domains → Aliases → Add alias: shop.example.com."
>>> browser_ask(steps).decision
'ask'
>>> browser_ask(steps + "\n\n**Browser prompt:** none: one tap, and it cannot be undone").decision
'pass'
>>> browser_ask("> 1. Go to https://dash.cloudflare.com/x and click Save").verdict  # quoted
'none'
```

* **Return type:**
  [`BrowserAsk`](#openloops.browser_ask.BrowserAsk)
