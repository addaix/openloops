# openloops.drafts

Unsent drafts that need the person, for [`openloops.needs_me`](openloops.needs_me.html.md#module-openloops.needs_me) (#447).

correspond keeps one record per outgoing message, from draft to sent (`correspond
drafts`). A draft that merely exists is no news: it is listed there, always. It needs the
person on a **symptom** only: it was to go out by a time that has passed or is near, it
went stale (others wrote since, or its date passed), its send failed and may have gone
out, or it was made elsewhere and the rulebook would stop it.

The records are asked of the `correspond` command each time and never copied; a
message’s text is not part of them. They are private words to other people, so the source
is for this machine: the board and the delivered weekly page are made without it.

```pycon
>>> from datetime import datetime, timezone
>>> now = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
>>> made = {"id": "d1", "state": "ready", "subject": "The export"}
>>> late = {**made, "id": "d2", "send_by": "2026-12-18T09:00:00Z"}
>>> found = drafts_report([made, late], now)
>>> [(row["ref"], row["tier"], row["why"]) for row in found["rows"]]
[('d2', 'escalated', 'was to go out 2 days ago, and is not sent')]
```

### Module Attributes

| [`DFLT_HORIZON`](#openloops.drafts.DFLT_HORIZON)   | A draft whose time to go out is this near is shown.   |
|-----------------------------------------------------------------|-------------------------------------------------------|

### Functions

| [`drafts_report`](#openloops.drafts.drafts_report)(records, now, \*[, horizon])   | The drafts with a symptom as `rows`, one each, from correspond's records, and `partial`: how many records could not be read, or `None`.   |
|-----------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------|
| [`drafts_source`](#openloops.drafts.drafts_source)(now)                           | [`drafts_report()`](#openloops.drafts.drafts_report) of this machine's records.                                               |

### openloops.drafts.DFLT_HORIZON *= datetime.timedelta(days=1)*

A draft whose time to go out is this near is shown.

### openloops.drafts.drafts_report(records, now, `*`, horizon=datetime.timedelta(days=1))

The drafts with a symptom as `rows`, one each, from correspond’s records, and
`partial`: how many records could not be read, or `None`. Pure.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### openloops.drafts.drafts_source(now)

[`drafts_report()`](#openloops.drafts.drafts_report) of this machine’s records. Asks no mailbox.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]
