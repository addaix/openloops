# openloops.browser_prompt

The one template of a Browser prompt: what a person pastes into a browsing agent (ADR-029).

Pure text, no dependency. [`browser_prompt()`](#openloops.browser_prompt.browser_prompt) is the template; the drafts of
[`openloops.task_lint`](openloops.task_lint.html.md#module-openloops.task_lint), `ol browser-prompt`, the advice a check gives and the
`openloops-needs-human` skill all use it, so its order is decided here once: the **goal** as an end state, the **deepest URL**
(with the click path in case it fails), **who should be signed in**, the **steps with exact
values**, **how to confirm**, and the [`STOP_RULES`](#openloops.browser_prompt.STOP_RULES) (passwords, codes, final consent).

### Module Attributes

| [`STOP_RULES`](#openloops.browser_prompt.STOP_RULES)   | Appended to a Browser prompt that lacks them (and part of every one made here).   |
|---------------------------------------------------------------|-----------------------------------------------------------------------------------|

### Functions

| [`advice`](#openloops.browser_prompt.advice)([place])                               | What to tell the writer of a text that owes a prompt: the one wording every surface prints.                                                                                                                  |
|------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`browser_prompt`](#openloops.browser_prompt.browser_prompt)(goal, start, steps, \*[, ...]) | The prompt's text, without its fence.                                                                                                                                                                        |
| [`render_prompt`](#openloops.browser_prompt.render_prompt)(goal, start, steps, \*[, ...])  | [`browser_prompt()`](#openloops.browser_prompt.browser_prompt) with nothing refused: for a draft made from a text as it stands (no steps found, an `http://` page), which a person reads before using it. |
| [`template`](#openloops.browser_prompt.template)()                                    | The template with its blanks named, for a writer who cannot run `ol`.                                                                                                                                        |

### openloops.browser_prompt.STOP_RULES *= 'Rules:\\n- Stop and hand over to me when the site asks for a password, a 2FA code, a security key, a payment, a CAPTCHA, or to accept terms. Wait until I say continue.\\n- Before a button that cannot be undone or that gives access (publish, delete, send, pay, authorize), read me what the page says and wait for my OK.\\n- Never type, paste, read out, copy or download a token, a key or a password. When a page shows one, stop: I copy it myself.\\n- Do only these steps. Do not create an account, buy anything, or change any other setting.\\n- When you finish or get stuck, say which step you reached and what the page shows.'*

Appended to a Browser prompt that lacks them (and part of every one made here).

### openloops.browser_prompt.advice(place='reply')

What to tell the writer of a text that owes a prompt: the one wording every surface
prints. A note is pasted as it is, so there the body itself is the prompt.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.browser_prompt.browser_prompt(goal, start, steps, `*`, if_lost='', signed_in='', done_when='')

The prompt’s text, without its fence. `goal`: the end state, not the clicks.
`start`: the deepest `https://` page. `steps`: one action each, with the exact
values. `if_lost`: the click path to `start`. `signed_in`: the account the page must
show. `done_when`: what the page shows once the goal is reached.

```pycon
>>> print(browser_prompt(
...     "the project example-app lists ada@example.org as a member",
...     "https://console.example.com/projects/example-app/members",
...     ['Click "Add member".', "Enter ada@example.org, role: Viewer.", 'Click "Save".'],
...     if_lost="Projects → example-app → Members",
...     signed_in="owner@example.org",
...     done_when="ada@example.org is in the list of members after a reload",
... ).split("Rules:")[0].rstrip())
Help me with one task in my own browser.
Goal: the project example-app lists ada@example.org as a member.
Start at: https://console.example.com/projects/example-app/members
(If that page fails: Projects → example-app → Members.)
First check that I am signed in as owner@example.org. If not, stop and tell me.
Do these steps in order, with exactly the values given:
1. Click "Add member".
2. Enter ada@example.org, role: Viewer.
3. Click "Save".
Done when: ada@example.org is in the list of members after a reload. Read me what the page shows.
>>> browser_prompt("x", "console.example.com", ["Click Save"])
Traceback (most recent call last):
...
ValueError: start is the deepest https:// page of the task; got 'console.example.com'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.browser_prompt.render_prompt(goal, start, steps, `*`, if_lost='', signed_in='', done_when='')

[`browser_prompt()`](#openloops.browser_prompt.browser_prompt) with nothing refused: for a draft made from a text as it stands
(no steps found, an `http://` page), which a person reads before using it.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.browser_prompt.template()

The template with its blanks named, for a writer who cannot run `ol`.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
