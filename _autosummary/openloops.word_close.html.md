# openloops.word_close

Close one issue on the owner’s own word, relayed by an assistant (voice, a chat).

The owner says “close issue 207 in my private issues, not planned” to an assistant that
cannot be at his terminal. A close is reversible (reopen), but a wrong one is easy to miss:
an obligation drops out of `ol owed` and nobody notices. So every guard here is in code,
not in the assistant’s promise, and every close is visible afterwards.

For one issue per call, [`close_on_word()`](#openloops.word_close.close_on_word) refuses unless all of these hold:

1. the repository is PRIVATE, nobody but the person has access to it (an organisation’s
   members count; unreadable counts as shared) unless it is listed in
   `closer.voice_shared_repos`, and its owner is a trusted one (`closer.owners`,
   [`openloops.closer.close_settings()`](openloops.closer.html.md#openloops.closer.close_settings));
2. the number is an open issue, not a pull request, filed under the person’s own login;
3. `expect_title` (a few words of the title the assistant read back) is in the title,
   compared without case, punctuation or extra spaces: a misheard number fails here;
4. fewer than `cap` closes were made this way today (UTC), counted in a local ledger;
5. a `manual-task` with a `**Verify:**` field is closed as `completed` only when the
   check in it was run and passed (`not planned` needs none). A field no command can be
   read from (prose, a list item, a heading: whatever
   `verify_like_lines()` recognises), a second field, a check
   > that is not known to only read and one that cannot fail, or reads comments, count as
   > not passed; only a
   > field that says no check is possible, or no such line at all, leaves the owner’s word
   > as the evidence.

The closing comment starts with a fixed line that says how the issue was closed and that
what follows is the assistant’s text. That text comes after it, quoted (scrubbed of home
paths and credentials, capped, no live mention, no HTML: nothing in it can hide the line
above), then a hidden marker as the last line. An assistant writes the
comment, so it is never the owner’s answer to anything: on an issue that asks for one
([`asks_for_an_answer()`](#openloops.word_close.asks_for_an_answer)) the fixed line says that its question was not answered, and
code that looks for the owner’s answers knows the comment by [`is_word_close()`](#openloops.word_close.is_word_close).

The label `WORD_LABEL` goes on before the close, and without it nothing is closed:
[`word_closes()`](#openloops.word_close.word_closes) (`ol voice-log`) finds the closes by it, for a brief that shows each
one with how to reopen it.

Seams: `gh=` (`(args, *, input=None) -> (status, stdout)`, the `gh` CLI by
default), `settings=` ([`CloseSettings`](openloops.closer.html.md#openloops.closer.CloseSettings)), `ledger=` (a JSONL
file under `~/.local/share/openloops/`), `run_check=`, `now=`.

### Functions

| [`asks_for_an_answer`](#openloops.word_close.asks_for_an_answer)(labels, body[, title])    | Whether an issue waits for the owner to answer or decide something: by a label (`ASK_LABELS`, or `agent-decided`, which waits for Keep or Veto), the marker of a filed question, a title or an ask that puts a question, or a body that offers options, a recommendation or a default.   |
|-----------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`close_on_word`](#openloops.word_close.close_on_word)(repo, number, \*, reason, ...) | Close issue *number* of *repo* if every guard in the module docstring holds.                                                                                                                                                                                                             |
| [`is_word_close`](#openloops.word_close.is_word_close)(body)                          | Whether a comment was written by a close on the owner's word: its text is the assistant's, so a reader of the owner's answers skips it.                                                                                                                                                  |
| [`split_ref`](#openloops.word_close.split_ref)(ref)                               | `(repo, number)` from `OWNER/REPO#NUMBER` only: a URL is refused, since `gh issue close <url>` would ignore the repository it was checked against.                                                                                                                                       |
| [`default_ledger`](#openloops.word_close.default_ledger)()                             | Where closes made this way are counted: `~/.local/share/openloops/word-closes.jsonl`.                                                                                                                                                                                                    |
| [`title_matches`](#openloops.word_close.title_matches)(expect, title)                 | Whether the words read back are in the title (case, punctuation, spacing ignored).                                                                                                                                                                                                       |
| [`word_closes`](#openloops.word_close.word_closes)(\*[, owners, days, gh, now])     | Issues closed on the owner's word in the last *days*, newest first, from GitHub (the label is the record, so any machine can list them).                                                                                                                                                 |

### openloops.word_close.asks_for_an_answer(labels, body, title='')

Whether an issue waits for the owner to answer or decide something: by a label
(`ASK_LABELS`, or `agent-decided`, which waits for Keep or
Veto), the marker of a filed question, a title or an ask that puts a question, or a
body that offers options, a recommendation or a default.

Wide on purpose, so only for what is said about a close: a wrong yes adds a sentence,
a wrong no lets an assistant’s words pass for the owner’s decision. What holds work
back is `closed_unanswered()`.

```pycon
>>> asks_for_an_answer(["Needs-Decision"], ""), asks_for_an_answer(["bug"], "It crashes.")
(True, False)
>>> asks_for_an_answer(["manual-task"], "**Ask:** pick one\n\n**Recommendation:** the first")
True
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### openloops.word_close.close_on_word(repo, number, \*, reason, comment, expect_title, by='bosun', cap=5, gh=<function \_gh_cli>, settings=None, ledger=None, run_check=<function default_run_check>, now=None, dry_run=False)

Close issue *number* of *repo* if every guard in the module docstring holds.

Returns `{ref, action, reason, title, say}`: `action` is `closed`, `would-close`
(`dry_run`) or `refused`; `say` is one line to read back to the owner.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.word_close.default_ledger()

Where closes made this way are counted: `~/.local/share/openloops/word-closes.jsonl`.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### openloops.word_close.is_word_close(body)

Whether a comment was written by a close on the owner’s word: its text is the
assistant’s, so a reader of the owner’s answers skips it.

```pycon
>>> is_word_close(f"Yes, option B.\n\n{WORD_MARKER}\n"), is_word_close("Yes, option B.")
(True, False)
>>> is_word_close(f"> {WORD_MARKER}\n\nI meant option A."), is_word_close(None)
(False, False)
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### openloops.word_close.split_ref(ref)

`(repo, number)` from `OWNER/REPO#NUMBER` only: a URL is refused, since
`gh issue close <url>` would ignore the repository it was checked against.

```pycon
>>> split_ref('me/_private#207')
('me/_private', 207)
>>> split_ref('https://github.com/me/x/issues/1')
Traceback (most recent call last):
...
ValueError: not OWNER/REPO#NUMBER: 'https://github.com/me/x/issues/1'
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`int`](https://docs.python.org/3/builtins/functions.html#int)]

### openloops.word_close.title_matches(expect, title)

Whether the words read back are in the title (case, punctuation, spacing ignored).

```pycon
>>> title_matches('Bosun: close #207', '[tp] Bosun -- close #207 now')
True
>>> title_matches('wrong issue', 'Bosun close 207')
False
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### openloops.word_close.word_closes(\*, owners=(), days=1, gh=<function \_gh_cli>, now=None)

Issues closed on the owner’s word in the last *days*, newest first, from GitHub
(the label is the record, so any machine can list them).

Each row: `{ref, title, closedAt, url, undo, unanswered}` (`undo`: the command that
reopens it; `unanswered`: it asked for an answer and got none).

Raises `LookupError` rather than give a list that may lack one: when GitHub refuses,
when there are no *owners* (the search would cover everybody’s issues), and when there
are more than one search returns.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]
