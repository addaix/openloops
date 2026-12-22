# openloops.draft

A draft on its way to a public tracker: cleaned, or refused with the reason.

What an agent writes about a blocker is composed from a failing command and the machine it
ran on, which is where home paths and credentials are. [`clean_draft()`](#openloops.draft.clean_draft) is the last look
before it is published (`ol task-scrub`; the `openloops-needs-human` skill runs it on
every title, body and comment): home paths are rewritten, and a credential, another
absolute path or a template placeholder nobody filled in refuses the whole draft.

```pycon
>>> clean_draft({"title": "Set the token", "body": "**Ask:** set it"})["title"]
'Set the token'
```

### Functions

| [`clean_draft`](#openloops.draft.clean_draft)(texts, \*[, folders, paths_reviewed])   | `texts` (`{name: text}`) safe to publish, or [`DraftRefused`](#openloops.draft.DraftRefused).                      |
|------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------|
| [`clean_files`](#openloops.draft.clean_files)(files, \*\*how)                         | [`clean_draft()`](#openloops.draft.clean_draft) on the files, in place; a refused or unwritable one changes none. |
| [`folder_names`](#openloops.draft.folder_names)(names, \*[, env])                      | `{folder: "$WORK"}` for the environment variables `names`; one not set is left out.                                              |

### Exceptions

| [`DraftRefused`](#openloops.draft.DraftRefused)   | The draft must not be published as it is; the message says why and what to do.   |
|-----------------------------------------------------------------|----------------------------------------------------------------------------------|

### *exception* openloops.draft.DraftRefused

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

The draft must not be published as it is; the message says why and what to do.

### openloops.draft.clean_draft(texts, `*`, folders=None, paths_reviewed=False)

`texts` (`{name: text}`) safe to publish, or [`DraftRefused`](#openloops.draft.DraftRefused).

`folders` are folders to write another way, as [`folder_names()`](#openloops.draft.folder_names) gives them. They
play no part in the checks, so they never change what is refused.
`paths_reviewed` says that someone looked at the absolute paths left and that they
are not local ones: a URL’s path, an API route, a quoted line of configuration.

```pycon
>>> clean_draft({"body": "see /etc/" + "app/app.conf"})
Traceback (most recent call last):
...
openloops.draft.DraftRefused: absolute paths that are not rewritten for you:
  body:1  /etc/app/app.conf
Write a repo-relative path, or the role instead of the place.
>>> clean_draft({"title": "<the ask, imperative>"})
Traceback (most recent call last):
...
openloops.draft.DraftRefused: template placeholders nobody filled in:
  title:1  <the ask, imperative>
Write the real text (or, for a redirection or a comparison, a space after the `<`).
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### openloops.draft.clean_files(files, \*\*how)

[`clean_draft()`](#openloops.draft.clean_draft) on the files, in place; a refused or unwritable one changes none.

(Only a disk that fails between two renames can leave the first files cleaned and the
rest not. Running it again is harmless.)

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### openloops.draft.folder_names(names, `*`, env=None)

`{folder: "$WORK"}` for the environment variables `names`; one not set is left out.

The value must be a folder below the home folder. A refusal never shows it: a name
given by mistake may hold a secret.

```pycon
>>> work = str(Path.home() / "work")
>>> folder_names(["WORK", "NOT_SET"], env={"WORK": work + "/"}) == {work: "$WORK"}
True
>>> folder_names(["WORK"], env={"WORK": "/"})
Traceback (most recent call last):
...
openloops.draft.DraftRefused: $WORK does not name a folder below your home folder
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
