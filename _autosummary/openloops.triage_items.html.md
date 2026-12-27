# openloops.triage_items

The items a triage judges, with their whole text ([`openloops.triage`](openloops.triage.html.md#module-openloops.triage), ADR-033).

[`collect()`](#openloops.triage_items.collect) takes the rows of Needs me source by source, **before** they are merged: a
session’s ask about an issue and that issue are two things to judge, and judging one must
never settle the other. An issue’s text comes from GitHub as it stands now
([`openloops.issue_now.read_nodes()`](openloops.issue_now.html.md#openloops.issue_now.read_nodes)), and a capture is an issue of the pile; a reminder
and an ask bring theirs from the records on this machine, whole, with when they last changed.

Left out on purpose: drafts, replies, and what other people owe. They hold other people’s
words, and a triage hands its items to readers.

Reads only. What could not be read is in `problems`, never taken for unchanged.

### Module Attributes

| [`SOURCES`](#openloops.triage_items.SOURCES)   | The sources of Needs me that a triage covers.   |
|------------------------------------------------------------|-------------------------------------------------|

### Functions

| [`collect`](#openloops.triage_items.collect)([refs, gh, work_dir])   | The items to triage: *refs* (any way of naming one), or every row of Needs me's [`SOURCES`](#openloops.triage_items.SOURCES).   |
|----------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------|
| [`from_github`](#openloops.triage_items.from_github)(refs, \*[, gh])     | The open issues and pull requests among *refs* as items, in order, and what is not there to judge: closed, or not read.                     |

### openloops.triage_items.SOURCES *= ('loops', 'tasks', 'pile', 'asks')*

The sources of Needs me that a triage covers.

### openloops.triage_items.collect(refs=(), `*`, gh=None, work_dir=None)

The items to triage: *refs* (any way of naming one), or every row of Needs me’s
[`SOURCES`](#openloops.triage_items.SOURCES). Returns `{items, about, login, problems}`: `about` gives, by
its id, each of those rows and the `item` it is about. *work_dir*: another board’s
work folder.

Raises `ValueError` without a GitHub login: every comment a tool left would then read
as news, and everything would be due again.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.triage_items.from_github(refs, `*`, gh=None)

The open issues and pull requests among *refs* as items, in order, and what is not
there to judge: closed, or not read.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]], [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]
