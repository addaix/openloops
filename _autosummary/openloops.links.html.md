# openloops.links

Addresses for a reminder: what a loop’s words mention, as links a phone can open.

“Check the paint order (acme/desk#8)” is no use on a phone: nothing there can be tapped.
This module turns the words into addresses when the loop is made ([`gather()`](#openloops.links.gather)):

- an `https://` address in the text is kept as it is;
- `owner/repo#N` becomes the issue’s, pull request’s or discussion’s own address;
- `repo#N` does too when exactly one of the owner’s accounts has a repository of that
  name;
- anything else that points somewhere (“#12”, “allotment #12”) is **reported**, never
  guessed: the caller names the repository, or gives the address.

Finding the text’s references is pure ([`references()`](#openloops.links.references)). Looking them up is one seam,
`lookup(reference) -> (address or None, why not)`; the default ([`github_lookup()`](#openloops.links.github_lookup))
asks GitHub through `gh` in one call. When GitHub cannot be asked, a full
`owner/repo#N` still gets its address (it needs no lookup) and a short one is reported.

A link is `{"url": ..., "label": ...}`, `label` (optional) saying what is there. These
are private addresses: which channel may carry one is the delivery’s rule
([`openloops.remind`](openloops.remind.html.md#module-openloops.remind), “Privacy”), never decided here.

### Module Attributes

| [`Lookup`](#openloops.links.Lookup)   | `(address, None)`, or `(None, why there is none)`.   |
|-----------------------------------------------------------|------------------------------------------------------|

### Functions

| [`gather`](#openloops.links.gather)(text[, given, lookup])           | `(links, missing)` for a loop: those `given` first, then those `text` mentions.                                  |
|------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------|
| [`is_address`](#openloops.links.is_address)(url)                         | Whether `url` is an address every channel can carry: https, no blank, quote or control character in it.          |
| [`github_lookup`](#openloops.links.github_lookup)(ref, \*[, owners, query]) | The address of `owner/repo#N` or `repo#N`, asked of GitHub in one call.                                          |
| [`issue_url`](#openloops.links.issue_url)(ref)                          | `owner/repo#N` as an address; GitHub itself sends a pull request on to its page.                                 |
| [`merged`](#openloops.links.merged)(\*groups)                        | The links of every group in order, each address once; a label given later is kept.                               |
| [`parse_link`](#openloops.links.parse_link)(given)                       | One link as a caller gives it: an address, `LABEL=address`, a reference (`owner/repo#N`, `repo#N`) or a mapping. |
| [`references`](#openloops.links.references)(text)                        | What `text` points at, in its order: `("url" | "ref" | "bare", the words)`.                                      |

### openloops.links.Lookup

`(address, None)`, or `(None, why there is none)`.

alias of [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], tuple[str | None, str | None]]

### openloops.links.gather(text, given=(), `*`, lookup=None)

`(links, missing)` for a loop: those `given` first, then those `text` mentions.

`missing` is `[{"words", "why"}]`: what points somewhere no address was found for.
A malformed `given` link is refused (`ValueError`) before anything is looked up. A
number with no repository is not missing when a `given` link has that number: the
caller has said what it is.

```pycon
>>> find = lambda ref: ("https://github.com/acme/" + ref.replace("#", "/issues/"), None)
>>> gather("Read desk#5 (and #6)", ["The memo=https://x.example/m"], lookup=find)[0]
[{'url': 'https://x.example/m', 'label': 'The memo'}, {'url': 'https://github.com/acme/desk/issues/5'}]
>>> gather("Read desk#5 (and #6)", lookup=find)[1]
[{'words': '#6', 'why': 'no repository named: write owner/repo#6'}]
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]], [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]]

### openloops.links.github_lookup(ref, \*, owners=None, query=<function \_graphql>)

The address of `owner/repo#N` or `repo#N`, asked of GitHub in one call.

A short reference is looked for under each of `owners` (default: the owner’s own,
[`openloops.obligations.configured_owners()`](openloops.obligations.html.md#openloops.obligations.configured_owners)) and answered only when exactly one of
them has that repository. Private repositories count: `gh` is signed in as the owner.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)]

### openloops.links.is_address(url)

Whether `url` is an address every channel can carry: https, no blank, quote or
control character in it.

```pycon
>>> is_address("https://x.example/a#b"), is_address("https://x.example/a" + chr(27))
(True, False)
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### openloops.links.issue_url(ref)

`owner/repo#N` as an address; GitHub itself sends a pull request on to its page.

```pycon
>>> issue_url("acme/desk#8")
'https://github.com/acme/desk/issues/8'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### openloops.links.merged(\*groups)

The links of every group in order, each address once; a label given later is kept.

```pycon
>>> merged([{"url": "https://github.com/a/b/issues/1"}],
...        [{"url": "https://github.com/a/b/pull/1", "label": "The fix"}])
[{'url': 'https://github.com/a/b/issues/1', 'label': 'The fix'}]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### openloops.links.parse_link(given)

One link as a caller gives it: an address, `LABEL=address`, a reference
(`owner/repo#N`, `repo#N`) or a mapping. A reference comes back as `{"ref"}`.

```pycon
>>> parse_link("https://x.example/a?b=c")
{'url': 'https://x.example/a?b=c'}
>>> parse_link("The recording=https://x.example/a")
{'url': 'https://x.example/a', 'label': 'The recording'}
>>> parse_link("The plan=acme/desk#5")
{'ref': 'acme/desk#5', 'label': 'The plan'}
>>> parse_link("http://x.example")
Traceback (most recent call last):
  ...
ValueError: not a link: 'http://x.example' (an https:// address, owner/repo#N, or LABEL=one of these)
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.links.references(text)

What `text` points at, in its order: `("url" | "ref" | "bare", the words)`. Pure.

```pycon
>>> references("Plan (acme/desk#5), see _notes#33 and https://x.example/a#7; from allotment #12")
[('ref', 'acme/desk#5'), ('ref', '_notes#33'), ('url', 'https://x.example/a#7'), ('bare', '#12')]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]
