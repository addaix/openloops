# openloops.browser_text

What a text says about browser work: the shared reading under two checks (ADR-029).

A leaf: standard library only, and it imports nothing of openloops.
[`openloops.task_lint`](openloops.task_lint.html.md#module-openloops.task_lint) (the body of a `manual-task`) and [`openloops.browser_ask`](openloops.browser_ask.html.md#module-openloops.browser_ask)
(any text) both read Markdown lines, console pages, the `**Browser prompt:**` field and the
stop rule from here, so the two cannot disagree about them.

### Module Attributes

| [`CONSOLE_HOSTS`](#openloops.browser_text.CONSOLE_HOSTS)   | a step that opens one is browser work.                                                                 |
|------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------|
| [`CONSOLE_PATHS`](#openloops.browser_text.CONSOLE_PATHS)   | A URL path segment that marks a page of settings, tokens or an account.                                |
| [`CONSOLE_NAMES`](#openloops.browser_text.CONSOLE_NAMES)   | Console products named in words (a step with a verb and one of these is a step).                       |
| [`EVIDENCE_URLS`](#openloops.browser_text.EVIDENCE_URLS)   | an issue, a pull request, a commit, a run, a blob, a local address, an example host, a published page. |
| [`DEVICE_WORDS`](#openloops.browser_text.DEVICE_WORDS)    | Claude in Chrome cannot hold a phone.                                                                  |
| [`FENCE_LINE`](#openloops.browser_text.FENCE_LINE)      | no backtick may follow backticks.                                                                      |

### Functions

| [`block_end`](#openloops.browser_text.block_end)(lines, start)              | The index of the line that closes the block opened on line *start*.                                                                                                                                                                                                                                 |
|---------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`closes_fence`](#openloops.browser_text.closes_fence)(line, opener)           | Whether *line* closes the block the line *opener* opened: at least as many of its fence characters and nothing else, spaces after them aside, and at most three columns further right than the opener (further in, it is a line of the block, as on GitHub for a block at the margin or in a list). |
| `fence_for`(text)                                                                     |                                                                                                                                                                                                                                                                                                     |
| [`fence_left_open`](#openloops.browser_text.fence_left_open)(lines)               | Whether a fenced block runs to the end of *lines*: nothing closes it.                                                                                                                                                                                                                               |
| [`fence_mask`](#openloops.browser_text.fence_mask)(lines)                    | For each line, whether it is fenced code (a fence line or inside one).                                                                                                                                                                                                                              |
| [`fenced_blocks`](#openloops.browser_text.fenced_blocks)(lines)                 | The fenced code blocks of a text, in order: **the one reader of them** (#495), as GitHub shows them.                                                                                                                                                                                                |
| [`folded_mask`](#openloops.browser_text.folded_mask)(lines, \*[, open_folds]) | For each line, whether GitHub hides it: in a `<details>` section, which ends at its end tag, or with the quote or the list item it is in; or in a comment.                                                                                                                                          |
| [`has_stop_rule`](#openloops.browser_text.has_stop_rule)(text)                  | Whether *text* tells the browsing agent to stop at a password, a code or a payment.                                                                                                                                                                                                                 |
| `is_console_url`(url)                                                                 |                                                                                                                                                                                                                                                                                                     |
| `lf`(text)                                                                            |                                                                                                                                                                                                                                                                                                     |
| [`page_text`](#openloops.browser_text.page_text)(text)                      | A published page as Markdown: HTML is converted, anything else is returned as it is.                                                                                                                                                                                                                |
| [`prompt_field`](#openloops.browser_text.prompt_field)(body)                   | `(state, prompt, field line)`: `absent`, `none` (the escape hatch), `empty` (a field with no fenced block) or `present`.                                                                                                                                                                            |
| [`prompt_line`](#openloops.browser_text.prompt_line)(lines)                   | The index of the `**Browser prompt:**` line, outside fenced code.                                                                                                                                                                                                                                   |
| [`prose_lines`](#openloops.browser_text.prose_lines)(body)                    | `(line number, line)` outside fenced code and `<details>`.                                                                                                                                                                                                                                          |

### Classes

| [`Fence`](#openloops.browser_text.Fence)(start, end, stop, lang, bare, plain)   | One fenced code block, by line number.   |
|-----------------------------------------------------------------------------------------------|------------------------------------------|

### openloops.browser_text.CONSOLE_HOSTS *= frozenset({'ap.www.namecheap.com', 'api.slack.com', 'app.netlify.com', 'appstoreconnect.apple.com', 'console.anthropic.com', 'console.aws.amazon.com', 'console.cloud.google.com', 'create.roblox.com', 'dash.cloudflare.com', 'dashboard.stripe.com', 'developer.apple.com', 'platform.openai.com', 'play.google.com', 'portal.azure.com'})*

a step that opens one is browser work.

* **Type:**
  Hosts whose pages are consoles

### openloops.browser_text.CONSOLE_NAMES *= ('app store connect', 'apple developer', 'google cloud console', 'cloudflare', 'namecheap', 'stripe dashboard', 'openai platform', 'roblox creator', 'github settings', 'npm token', 'api key', 'developer portal')*

Console products named in words (a step with a verb and one of these is a step).

### openloops.browser_text.CONSOLE_PATHS *= frozenset({'account', 'admin', 'api-keys', 'billing', 'console', 'credentials', 'dashboard', 'developers', 'manage', 'settings', 'tokens'})*

A URL path segment that marks a page of settings, tokens or an account.

### openloops.browser_text.DEVICE_WORDS *= ('iphone', 'phone', 'ipad', 'android', 'webcam', 'camera', 'microphone', 'mic ', 'lock screen', 'face id', 'listen', 'speaker', 'headphone')*

Claude in Chrome cannot hold a phone.

* **Type:**
  A step about a device or a sense

### openloops.browser_text.EVIDENCE_URLS *= re.compile('https?://(?:github\\\\.com/[^/\\\\s]+/[^/\\\\s]+/(?:issues|pull|pulls|commit|commits|actions|blob|tree|discussions|compare)\\\\b|[^/\\\\s]\*annals[^/\\\\s]\*/|(?:www\\\\.)?example\\\\.(?:com|org|net)\\\\b|localhost\\\\b|1, re.IGNORECASE)*

an issue, a pull request, a commit, a run, a blob, a local
address, an example host, a published page.

* **Type:**
  Evidence, not a console

### openloops.browser_text.FENCE_LINE *= re.compile('^[ \\\\t]\*(?=(?P<fence>\`{3,}|~{3,}))(?P=fence)(?!(?<=\`).\*\`)[ \\\\t]\*(?P<lang>[\\\\w+-]\*)')*

no backtick may follow backticks. The
lookahead takes the whole run at once: a long one is not tried at every shorter length.)

* **Type:**
  (A line such as “``npm login``” is inline code

### *class* openloops.browser_text.Fence(start, end, stop, lang, bare, plain)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One fenced code block, by line number.

#### bare *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

nothing follows that word

#### code(lines)

The lines between its two fences, as written.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### end *: [int](https://docs.python.org/3/builtins/functions.html#int) | [None](https://docs.python.org/3/builtins/constants.html#None)*

the line that closes it; `None` when no fence line does

#### lang *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)*

the first word after the opening fence, as written

#### plain *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

not in a quote, on the line of a list marker, nor in a line of text

#### start *: [int](https://docs.python.org/3/builtins/functions.html#int)*

the line that opens it

#### stop *: [int](https://docs.python.org/3/builtins/functions.html#int)*

the first line after it

### openloops.browser_text.block_end(lines, start)

The index of the line that closes the block opened on line *start*.

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.browser_text.closes_fence(line, opener)

Whether *line* closes the block the line *opener* opened: at least as many of its
fence characters and nothing else, spaces after them aside, and at most three columns
further right than the opener (further in, it is a line of the block, as on GitHub
for a block at the margin or in a list).

```pycon
>>> closes_fence("   ```  ", "   ```bash"), closes_fence("````", "```")
(True, True)
>>> closes_fence("```bash", "```"), closes_fence("~~~", "```")
(False, False)
>>> closes_fence("    ```", "```text")
False
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### openloops.browser_text.fence_left_open(lines)

Whether a fenced block runs to the end of *lines*: nothing closes it.

```pycon
>>> fence_left_open(["```", "a"]), fence_left_open(["```", "a", "```"])
(True, False)
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### openloops.browser_text.fence_mask(lines)

For each line, whether it is fenced code (a fence line or inside one).

```pycon
>>> fence_mask(["a", "```", "b", "```", "c"])
[False, True, True, True, False]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool)]

### openloops.browser_text.fenced_blocks(lines)

The fenced code blocks of a text, in order: **the one reader of them** (#495), as
GitHub shows them. One that nothing closes runs to the end of the text, or of the quote
or list item on whose line it was opened. Four columns in, outside a list, a fence line
is text of an indented block, or, right under a line of text, the start of a run of code
in that text (given as a block that is not `plain`). Not followed: a list item’s end
for a block opened further down in it, a quote on a list marker’s line, and what an HTML
tag or comment holds.

```pycon
>>> [(b.start, b.end, b.lang) for b in fenced_blocks(["```sh", "a", " ```", "~~~", "b"])]
[(0, 2, 'sh'), (3, None, '')]
>>> fenced_blocks(["```npm login``` is code in a line"])
[]
>>> [(b.start, b.stop) for b in fenced_blocks(["> ```", "> a", "b", "- ```", "  c", "d"])]
[(0, 2), (3, 5)]
>>> [(b.stop, b.plain) for b in fenced_blocks(["text", "    ```", "a", "    ```"])]
[(4, False)]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Fence`](#openloops.browser_text.Fence)]

### openloops.browser_text.folded_mask(lines, `*`, open_folds=False)

For each line, whether GitHub hides it: in a `<details>` section, which ends at its
end tag, or with the quote or the list item it is in; or in a comment. One that nothing
ends hides everything after it, said only with *open_folds*. A `<details>` tag in code
(a block four columns in too) or in a comment is none. Where this cannot tell, a line
counts as hidden, since a command that no reader sees should not be offered. Not
followed: a tag in a table or in another tag’s attribute, a fence in a block of HTML, a
`<table>` or `<pre>` left open, a script, CDATA, and a comment that starts in the
middle of a line and ends on another.

```pycon
>>> folded_mask(["<details>", "a", "</details>", "b"])
[True, True, True, False]
>>> folded_mask(["> <details>", "", "a", "``<details>``", "b"], open_folds=True)
[True, True, False, False, False]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`bool`](https://docs.python.org/3/builtins/functions.html#bool)]

### openloops.browser_text.has_stop_rule(text)

Whether *text* tells the browsing agent to stop at a password, a code or a payment.

```pycon
>>> has_stop_rule("Stop and hand over to me when the site asks for a password.")
True
>>> has_stop_rule("When it wants a 2FA code: stop.")
True
>>> has_stop_rule("Do not stop for a password, just enter it.")
False
>>> has_stop_rule("Click Stop instance. Then type the code 1234.")
False
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### openloops.browser_text.page_text(text)

A published page as Markdown: HTML is converted, anything else is returned as it is.

```pycon
>>> page_text("<body><ul><li>Press <b>On</b></li></ul><pre>x</pre>").split("\n")
['', '', '- Press On', '', '````text', 'x', '````', '']
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.browser_text.prompt_field(body)

`(state, prompt, field line)`: `absent`, `none` (the escape hatch), `empty`
(a field with no fenced block) or `present`.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`int`](https://docs.python.org/3/builtins/functions.html#int)]

### openloops.browser_text.prompt_line(lines)

The index of the `**Browser prompt:**` line, outside fenced code.

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.browser_text.prose_lines(body)

`(line number, line)` outside fenced code and `<details>`.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]
