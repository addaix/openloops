# openloops.word_close

Close one issue on the owner’s own word, relayed by an assistant (voice, a chat).

The owner says “close issue 207 in my private issues, not planned” to an assistant that
cannot be at his terminal. A close is reversible (reopen), but a wrong one is easy to miss:
an obligation drops out of `ol owed` and nobody notices. So every guard here is in code,
not in the assistant’s promise, and every close is visible afterwards.

For one issue per call, [`close_on_word()`](#openloops.word_close.close_on_word) refuses unless all of these hold:

1. the repository is PRIVATE, has no outside collaborators (unreadable counts as shared),
   and its owner is a trusted one (`closer.owners`, [`openloops.closer.close_settings()`](openloops.closer.html.md#openloops.closer.close_settings));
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

The close carries the owner’s comment (scrubbed of home paths and credentials, capped),
a fixed last line saying how it was closed, and the label `WORD_LABEL`, so
[`word_closes()`](#openloops.word_close.word_closes) (`ol voice-log`) lists every one for a brief, with how to reopen it.

Seams: `gh=` (`(args, *, input=None) -> (status, stdout)`, the `gh` CLI by
default), `settings=` ([`CloseSettings`](openloops.closer.html.md#openloops.closer.CloseSettings)), `ledger=` (a JSONL
file under `~/.local/share/openloops/`), `run_check=`, `now=`.

### Functions

| [`close_on_word`](#openloops.word_close.close_on_word)(repo, number, \*, reason, ...)   | Close issue *number* of *repo* if every guard in the module docstring holds.                                                                       |
|-------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------|
| [`split_ref`](#openloops.word_close.split_ref)(ref)                                 | `(repo, number)` from `OWNER/REPO#NUMBER` only: a URL is refused, since `gh issue close <url>` would ignore the repository it was checked against. |
| [`default_ledger`](#openloops.word_close.default_ledger)()                               | Where closes made this way are counted: `~/.local/share/openloops/word-closes.jsonl`.                                                              |
| [`title_matches`](#openloops.word_close.title_matches)(expect, title)                   | Whether the words read back are in the title (case, punctuation, spacing ignored).                                                                 |
| [`word_closes`](#openloops.word_close.word_closes)(\*[, owners, days, gh, now])       | Issues closed on the owner's word in the last *days*, newest first, from GitHub (the label is the record, so any machine can list them).           |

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

Each row: `{ref, title, closedAt, url, undo}` (`undo`: the command that reopens it).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]
