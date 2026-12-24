# openloops.plan_page

A run plan as a readable page: `ol runbook-issue --page` (#254).

[`plan_page()`](#openloops.plan_page.plan_page) turns the plan row `ol runbook-issue` prints (one issue, or a batch)
into one self-contained HTML page with the same facts: each step’s command, its level,
the reviewer’s changes, where and undo, its reasons, the check, what stays open, the
steps that need a named yes, the plan’s hash. It is pure, like
[`openloops.session_page`](openloops.session_page.html.md#module-openloops.session_page).

The page **can run nothing and fetch nothing**: every text an issue wrote is escaped, it
holds no script, form or control, and its Content-Security-Policy is `default-src
'none'`, so the browser itself refuses a script or a request even if escaping failed.
Every text is also passed through [`openloops.runbook.visible()`](openloops.runbook.html.md#openloops.runbook.visible), so a bidi override
or a terminal escape in a command shows as `⟨U+202E⟩` instead of reordering what is
read; the terminal shows the same text. The yes is still typed in the terminal, whose
question names the plan and the same 12 characters of hash the page shows. (The page
with Approve and Decline is [`openloops.plan_approval`](openloops.plan_approval.html.md#module-openloops.plan_approval)’s; [`ended_page()`](#openloops.plan_page.ended_page) is what
its file turns into once its question is over.)

[`write_plan_page()`](#openloops.plan_page.write_plan_page) writes it where only its owner reads it (mode 0600, under
`DFLT_PAGES_DIR`, one file per plan version; POSIX permissions: on Windows the
folder’s own access rules apply): a plan is private data, the commands of private
issues, and the page never leaves the machine.
[`can_open_browser()`](#openloops.plan_page.can_open_browser) says whether a browser can show it here (not over SSH, not on a
Linux box with no display, not in a tmux attached over SSH), and [`show_plan_page()`](#openloops.plan_page.show_plan_page)
writes it and opens it or says where it is.

```pycon
>>> row = {'issue': 'o/r#1', 'title': 'Publish', 'plan': 'o-r-1', 'hash': 'ab' * 32,
...        'reviewed': True, 'closes': True, 'keep_open': '', 'discuss': [],
...        'steps': [{'id': 's1', 'level': 'show', 'interactive': False,
...                   'command': 'make <all>', 'check': 'test -f x',
...                   'floor_reasons': ['builds'], 'review': {}}]}
>>> html = plan_page(row)
>>> 'make &lt;all&gt;' in html and 'abababababab' in html and '<script' not in html
True
```

### Functions

| [`plan_page`](#openloops.plan_page.plan_page)(row, \*[, answer_action, nonce])     | The plan *row* of `ol runbook-issue` (one issue, or a batch with `issues`) as one HTML page.                                                                                                                                                                                    |
|-------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`ended_page`](#openloops.plan_page.ended_page)(row)                                | The page that takes the place of *row*'s live one when its question is over: it says so and gives the command for a new one.                                                                                                                                                    |
| [`write_plan_page`](#openloops.plan_page.write_plan_page)(row, \*[, directory])          | Write [`plan_page()`](#openloops.plan_page.plan_page) of *row* to `DIRECTORY/<plan>-<hash12>.html`, readable by its owner alone (0600), never through a symlink.                                                                                                   |
| [`can_open_browser`](#openloops.plan_page.can_open_browser)(\*[, environ, platform, ...]) | Can a browser here show a page to the person at this terminal? Not over SSH (the browser would open on the far machine, for whoever is in front of it), not in a tmux pane attached over SSH (the pane keeps the environment it was made with), not on Linux without a display. |
| [`show_plan_page`](#openloops.plan_page.show_plan_page)(row, \*[, directory, ...])      | Write the plan's page and, when *open_browser* and a browser can show it here, open it.                                                                                                                                                                                         |

### openloops.plan_page.can_open_browser(\*, environ=None, platform=None, tmux_over_ssh=<function \_tmux_over_ssh>)

Can a browser here show a page to the person at this terminal? Not over SSH (the
browser would open on the far machine, for whoever is in front of it), not in a tmux
pane attached over SSH (the pane keeps the environment it was made with), not on Linux
without a display. Unknown counts as no: the path is printed instead.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### openloops.plan_page.ended_page(row)

The page that takes the place of *row*’s live one when its question is over: it
says so and gives the command for a new one. No script, no form, no token. Pure.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.plan_page.plan_page(row, `*`, answer_action=None, nonce='')

The plan *row* of `ol runbook-issue` (one issue, or a batch with `issues`) as
one HTML page. Pure. It has no script, but for the live page’s own (below).

With *answer_action* (the one-time path of [`openloops.plan_approval`](openloops.plan_approval.html.md#module-openloops.plan_approval)’s server)
the page also carries Approve and Decline, a form posted there with the plan’s full
hash; without it, the page has no form and no control at all. With a *nonce* too (the
one in that response’s own policy) it carries `_LIVE_SCRIPT`, which shows that
the page has expired when its server is gone (as long as the tab stays loaded).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.plan_page.show_plan_page(row, `*`, directory=None, open_browser=True, can_open=None, opener=None)

Write the plan’s page and, when *open_browser* and a browser can show it here,
open it. Returns the path and whether a browser was asked to open it.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path), [`bool`](https://docs.python.org/3/builtins/functions.html#bool)]

### openloops.plan_page.write_plan_page(row, `*`, directory=None)

Write [`plan_page()`](#openloops.plan_page.plan_page) of *row* to `DIRECTORY/<plan>-<hash12>.html`, readable by
its owner alone (0600), never through a symlink. Each version of a plan gets its own
file, so a tab left open on an older version is never silently a different plan.
Returns its path.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)
