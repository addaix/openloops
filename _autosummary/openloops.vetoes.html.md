# openloops.vetoes

How the owner answered the decisions agents made on their own (ADR-010, #358).

ADR-010 lets an agent decide a reversible, clearly recommended choice and record it in an
`agent-decided` issue that the owner can keep or veto from the board. The vetoes are the
evidence for tightening or loosening that eligibility test, but a veto is only a comment
on the issue, so nothing showed the rate. [`veto_counts()`](#openloops.vetoes.veto_counts) reads it: over a window,
each `agent-decided` issue the owner’s login opened is

- `kept` or `vetoed`: the board’s receiver recorded that answer;
- `hand`: no board answer, but the owner’s login commented by hand (a veto may be
  written by hand, `openloops-needs-human`), or an assistant closed it by voice under
  that login (ADR-020: what the owner said is not known): read it, it is not counted as
  either;
- `closed`: closed with neither (closed by hand: the decision stands);
- `unanswered`: open with neither.

A board answer is a comment by the authenticated login whose last line is the receiver’s
`<!-- ptb:<event> -->` marker (`receiver.md`’s comment template): its header
`**Owner, via the phone task board (...):** Keep` (or `Veto`), or a line saying “Kept
by the owner.” (or “Vetoed by the owner.”), outside the quoted note (`> `` lines, which
are store text). The newest answer wins, and a newer "Retracted by the owner" (an undo)
whose line names an answer first (Keep, Veto, or "answer", after at most a few words
such as "the" or "my") cancels the answers before it; one that takes back anything else
leaves them standing, even when its line mentions an answer later. A comment saying both is ``hand`. A hand comment
never overrides a board answer. An issue someone else opened carries the label without
being a record (an issue template can apply it), so it is left out and counted as
`not_owner`. Reads only.

Limits, all on GitHub’s side: a search returns at most 1000 issues per owner, only the
newest `DFLT_COMMENTS` comments of an issue are read, and the window is on the day
an issue was opened, not the day it was answered.

```pycon
>>> veto = "**Owner, via the phone task board (2026-12-01 10:00):** Veto\n\n> Keep it\n\nA worker reverts it.\n<!-- ptb:7 -->"
>>> classify({"state": "OPEN", "comments": [{"author": "me", "body": veto}]}, me="me")
'vetoed'
>>> classify({"state": "OPEN", "comments": []}, me="me")
'unanswered'
```

### Module Attributes

| [`ANSWERS`](#openloops.vetoes.ANSWERS)   | the header's answer, or the receiver's sentence (`receiver.md`, ADR-010).   |
|------------------------------------------------------------|-----------------------------------------------------------------------------|
| [`STATES`](#openloops.vetoes.STATES)    | Every state a row can have, in the order they are reported.                 |

### Functions

| [`classify`](#openloops.vetoes.classify)(issue, \*, me)                           | The state of one issue (one of [`STATES`](#openloops.vetoes.STATES)), from its `state` and its `comments` (`{author, body}`, oldest first): the newest board answer by `me` wins, unless a newer retraction cancels it.   |
|----------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`veto_counts`](#openloops.vetoes.veto_counts)(\*[, days, owners, now, run_gh, ...]) | How the `agent-decided` issues opened in the last `days` were answered.                                                                                                                                                                      |

### openloops.vetoes.ANSWERS *: [Mapping](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [Pattern](https://docs.python.org/3/library/re.html#re.Pattern)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]]* *= {'kept': re.compile('(?im)(?:^\\\\\*\\\\\*Owner, via the phone task board \\\\([^)\\\\n]\*\\\\):\\\\\*\\\\\*[ \\\\t]\*Keep\\\\b|\\\\bKept by the owner\\\\b)', re.IGNORECASE|re.MULTILINE), 'vetoed': re.compile('(?im)(?:^\\\\\*\\\\\*Owner, via the phone task board \\\\([^)\\\\n]\*\\\\):\\\\\*\\\\\*[ \\\\t]\*Veto\\\\b|\\\\bVetoed by the owner\\\\b)', re.IGNORECASE|re.MULTILINE)}*

the header’s
answer, or the receiver’s sentence (`receiver.md`, ADR-010).

* **Type:**
  How a board comment’s own text (not its quoted note) says each answer

### openloops.vetoes.STATES *= ('kept', 'vetoed', 'hand', 'closed', 'unanswered')*

Every state a row can have, in the order they are reported.

### openloops.vetoes.classify(issue, `*`, me)

The state of one issue (one of [`STATES`](#openloops.vetoes.STATES)), from its `state` and its
`comments` (`{author, body}`, oldest first): the newest board answer by `me`
wins, unless a newer retraction cancels it.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.vetoes.veto_counts(`*`, days=30, owners=None, now=None, run_gh=None, login=None)

How the `agent-decided` issues opened in the last `days` were answered.

One GraphQL search per owner (open and closed issues, newest comments included).
Returns `{listed, days, since, owners, rows, counts, veto_rate, errors}`: each row
is `{ref, title, url, created, state}`; `counts` has one entry per state plus
`total` and `not_owner`; `veto_rate` is vetoed over answered (kept + vetoed),
`None` when nothing was answered. `listed` is `False` when no owner could be
read, so “no vetoes” is never read off a failure.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]
