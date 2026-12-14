# openloops.claims

Who holds an issue: the claim comments sessions leave, read, and the issues in flight.

A session that takes an issue says so on GitHub (crowsnest’s `crowsnest claim`, ADR 0002
there): the native status `In progress` and one comment whose *last line* is a machine
marker, `<!-- crowsnest-claim {"session": ..., "state": "claimed", "until": ...} -->`.
This module only **reads** them. [`parse_body()`](#openloops.claims.parse_body), [`claims_in()`](#openloops.claims.claims_in) and
[`holders()`](#openloops.claims.holders) are the reader, taken from crowsnest’s `ghclaims` (they import nothing
from it, and crowsnest depends on openloops, not the reverse); [`in_flight()`](#openloops.claims.in_flight) is the
GitHub-side half of “in flight”: the issues claimed `In progress` across the owners,
each with who holds it, and the stale ones named as such. Nothing is written.

Only a comment by the authenticated login counts as a claim: anyone can write the marker
into a public issue, and a thread that discusses the format quotes it.

```pycon
>>> body = 'Taking this.\n\n<!-- crowsnest-claim {"session": "s-1", "state": "claimed", "until": "2026-12-08T00:00:00Z"} -->'
>>> [c.session for c in claims_in([{"id": 1, "user": {"login": "me"}, "body": body}], author="me")]
['s-1']
>>> claims_in([{"id": 1, "user": {"login": "stranger"}, "body": body}], author="me")
[]
```

### Functions

| [`claims_in`](#openloops.claims.claims_in)(comments, \*[, author])             | Each session's latest claim among `comments` (GitHub's issue-comment dicts), oldest comment first.                                                                                                                                                                    |
|------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`holders`](#openloops.claims.holders)(claims, \*[, status, category, ...])  | Who holds the issue, first-come first: each live claim; else, when the status says someone has it (`category` `started`, or by name), no claim still marked claimed explains it, and the issue changed within `stale_after` hours, one `{'session': '', 'why': ...}`. |
| [`in_flight`](#openloops.claims.in_flight)(\*[, owners, stale_days, now, ...]) | The open issues whose native status is `In progress`, across `owners`, each with who holds it, and the stale ones named.                                                                                                                                              |
| [`parse_body`](#openloops.claims.parse_body)(body)                              | The claim a comment's body carries, or `None`: the marker must be its last line, so a comment that quotes or discusses one is not a claim.                                                                                                                            |

### Classes

| [`Claim`](#openloops.claims.Claim)(session, state, at, until[, ...])   | One session's claim, as its comment says it.   |
|--------------------------------------------------------------------------------------------|------------------------------------------------|

### *class* openloops.claims.Claim(session, state, at, until, comment_id=0, comment_url='')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One session’s claim, as its comment says it.

#### as_dict()

The claim as a plain dict.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### live(now)

Whether the claim is still held at `now`: claimed, and its `until` has not passed.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### openloops.claims.claims_in(comments, `*`, author=None)

Each session’s latest claim among `comments` (GitHub’s issue-comment dicts),
oldest comment first. With `author`, only that login’s comments count.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Claim`](#openloops.claims.Claim)]

### openloops.claims.holders(claims, `*`, status=None, category=None, state='open', updated_at='', stale_after=24.0, now=None)

Who holds the issue, first-come first: each live claim; else, when the status
says someone has it (`category` `started`, or by name), no claim still marked
claimed explains it, and the issue changed within `stale_after` hours, one
`{'session': '', 'why': ...}`. A closed issue is held by nobody.

```pycon
>>> t = datetime(2026, 12, 4, tzinfo=timezone.utc)
>>> c = Claim('a', 'claimed', '2026-12-04T00:00:00Z', '2026-12-05T00:00:00Z', 1)
>>> [h['session'] for h in holders([c], now=t)]
['a']
>>> holders([], status='In progress', now=t)[0]['why']
'status In progress, no claim says who'
>>> holders([c], state='closed', now=t)
[]
>>> holders([], status='In progress', updated_at='2026-11-01T00:00:00Z', now=t)
[]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### openloops.claims.in_flight(`*`, owners=None, stale_days=14, now=None, run_gh=None, login=None)

The open issues whose native status is `In progress`, across `owners`, each with
who holds it, and the stale ones named. Reads only.

One GraphQL search per owner returns the issues and their newest comments together,
so an issue in flight costs no second read. A claim is a comment by the authenticated
login whose last line is the marker. Each row is `{ref, title, url, updated, age_days,
holders: [{session, why, until}], state}`, where `state` is `claimed` (a live
claim), `unexplained` (the status says someone has it and no claim says who, and the
issue changed lately) or `stale` (no live claim and no activity for `stale_days`).

Returns `{listed, owners, rows, counts, errors}`; `listed` is `False` when no
owner could be read at all, so “nothing in flight” is never read off a failure.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.claims.parse_body(body)

The claim a comment’s body carries, or `None`: the marker must be its last line,
so a comment that quotes or discusses one is not a claim.

```pycon
>>> parse_body('nothing here') is None
True
>>> parse_body('<!-- crowsnest-claim {"v": 1, "session": "x", "state": "claimed"} -->')['state']
'claimed'
>>> parse_body('```\n<!-- crowsnest-claim {"session": "x"} -->\n```') is None
True
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)
