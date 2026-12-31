"""A triage that remembers: what was judged about each open item, by whom, and when (ADR-033).

A **judgement** is one line about one item and one **dimension** (urgency, importance, a
safe default, ...): its value, the reason in a few words, the pass that made it, the version
of the dimension's rule, when the item was read, and a **fingerprint** of the item as it
stood then. Lines are only ever added; the newest one of a dimension counts.

So a later pass knows what is left (:func:`due`): a dimension never judged on an item, judged
by an older rule, judged before the item changed, or whose ``again`` date has come. A new
dimension is due on every item, alone. Nothing else is judged again.

:func:`reach` says where an item goes from its judgements: to the person, to the closing
list, to agents, to the person's own steps (by hand, and it can wait), or ``unsorted`` when
something it needs is not judged. The dimensions, their
values, that rule and its error costs are data: ``openloops/data/triage.json``.

No model is called here: :func:`batches` writes what is left as files that a session hands
to readers, and :func:`import_rows` takes their answers. Pure: the items come from
:mod:`openloops.triage_items`, and the caller passes the store.

    >>> rules = load_rules()
    >>> item = {'id': 'acme/widget#7', 'title': 'Pick a colour', 'body': 'Red or blue?'}
    >>> store = {}
    >>> line = {'id': 'acme/widget#7', 'dim': 'urgency', 'value': 'later', 'why': 'no date',
    ...         'by': 'first pass', 'rule': 1, 'at': '2026-12-27T10:00:00Z'}
    >>> import_rows([line], store=store, items=[item], rules=rules)['added']
    1
    >>> [d['dim'] for d in due([item], store, rules=rules)[0]['due']][:2]
    ['importance', 'safe_default']
    >>> changed = {**item, 'body': 'Red, blue or green?'}
    >>> due([changed], store, rules=rules, dims=['urgency'])[0]['due']
    [{'dim': 'urgency', 'reason': 'changed'}]
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping, MutableMapping, Sequence
from datetime import date, datetime, timezone
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any

from openloops import checks, claims, icebox
from openloops.egress import find_credentials, redact_credentials, rewrite_paths

__all__ = [
    "MARKER",
    "OWNER",
    "OWN_MARKS",
    "ROW_FIELDS",
    "UNSURE",
    "Changed",
    "answers",
    "batches",
    "due",
    "export_rows",
    "fingerprint",
    "holding",
    "import_rows",
    "is_issue",
    "item_id",
    "judgement",
    "key_of",
    "load_dims",
    "load_rules",
    "parse_rows",
    "reach",
    "sort_out",
    "triage_store",
]

#: Every key of a judgement, in order. ``model`` and ``brief`` (its version): who judged and
#: from which instructions, ``""`` and ``0`` when a line was not made from a batch.
ROW_FIELDS = (
    "id", "dim", "value", "why", "detail", "by", "model", "brief", "rule", "at", "again",
    "print",
)  # fmt: skip
#: What any dimension may also be: judged, and not settled.
UNSURE = "unsure"
#: Who a judgement is by when the person made it.
OWNER = "owner"
#: The print of a judgement whose item changed after it was read: matches no item.
CHANGED = "changed"
#: The mark a triage's own comment on an issue ends with.
MARKER = "openloops-triage"
#: The marked comments that say nothing new of the item. A check is one only while it finds
#: the task still needed (:func:`_own_mark`). Every other marked comment is news: a recorded
#: decision, a run that failed, a capture that came back.
OWN_MARKS = (MARKER, icebox.MARKER, claims.MARKER)
#: The scheme of :func:`fingerprint`. Another number makes every judgement due again.
PRINT_SCHEME = 1
MAX_WHY = 300
MAX_DETAIL = 1000
#: How much of an item a reader is given; what is left out is said (``cut``).
MAX_BODY = 20_000
MAX_COMMENT = 4000
LAST_COMMENTS = 10
_PRINT = re.compile(r"^(?:\d+-[0-9a-f]{12}|changed)$")
_REF = re.compile(r"^([\w.-]+)/([\w.-]+)#(\d+)$")
#: A reminder or an ask: its row's id in Needs me. A capture is an issue, named as one.
_ROW_ID = re.compile(r"^(?:loops|asks):\S(?:[^\n]{0,200}\S)?$")

Rules = Mapping[str, Any]
Item = Mapping[str, Any]
Row = dict[str, Any]


class Changed(ValueError):
    """The item was edited after the time it is said to have been read."""


# -- the rules (data) ---------------------------------------------------------------------


@lru_cache(maxsize=1)
def _shipped() -> str:
    path = resources.files("openloops").joinpath("data/triage.json")
    return path.read_text(encoding="utf-8")


def load_rules() -> dict[str, Any]:
    """The dimensions, the readers' brief, the reach rule and its costs (``data/triage.json``)."""
    return json.loads(_shipped())


def load_dims(rules: Rules, dims: Iterable[str] | None = None) -> list[str]:
    """The names in *dims* (all when none), each one of the rules'; else ``ValueError``."""
    known = list(rules["dimensions"])
    wanted = known if not dims else list(dict.fromkeys(dims))
    if unknown := [d for d in wanted if d not in known]:
        raise ValueError(
            f"no such dimension: {', '.join(unknown)} (one of {', '.join(known)})"
        )
    return wanted


def is_issue(ident: str) -> bool:
    """Whether *ident* is an issue or pull request (``owner/repo#N``)."""
    return bool(_REF.match(str(ident or "")))


def item_id(ident: str) -> str:
    """The one name of an item, from any way of naming it: an issue by reference or address
    (a task's row is its issue), a reminder or an ask by its row's id in Needs me.

    >>> item_id('tasks:acme/widget#07'), item_id('https://github.com/acme/widget/pull/7')
    ('acme/widget#7', 'acme/widget#7')
    >>> item_id('acme/widget/7'), item_id('loops:loop-1')
    ('acme/widget#7', 'loops:loop-1')
    """
    text = str(ident or "").strip().removeprefix("tasks:")
    if match := (_ADDRESS.match(text) or _NUMBERED.match(text)):
        return f"{match[1]}#{int(match[2])}"
    return text


_ADDRESS = re.compile(
    r"^https://github\.com/([\w.-]+/[\w.-]+)/(?:issues|pull)/(\d{1,12})(?:[/?#].*)?$"
)
_NUMBERED = re.compile(r"^([\w.-]+/[\w.-]+)[#/](\d{1,12})$")


def _name(ident: str) -> str:
    """What two names of one item share: GitHub does not tell case apart, other ids do."""
    ident = item_id(ident)
    return ident.lower() if is_issue(ident) else ident


def parse_rows(text: str) -> list[Any]:
    """JSON lines, or one JSON array, as a list; ``ValueError`` names the line that is neither.

    >>> parse_rows('{"id": "a"}\\n\\n{"id": "b"}\\n') == parse_rows('[{"id": "a"}, {"id": "b"}]')
    True
    """
    if text.lstrip().startswith("["):
        return json.loads(text)
    rows = []
    for number, line in enumerate(text.split("\n"), start=1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except ValueError as exc:
                raise ValueError(f"line {number} is not JSON: {exc}") from None
    return rows


# -- one item -----------------------------------------------------------------------------


def _time(value: Any) -> datetime | None:
    """An ISO time with its zone, in UTC; ``None`` for anything else."""
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return when.astimezone(timezone.utc) if when.tzinfo else None
    except (ValueError, OverflowError):
        return None


def _local_day(value: Any) -> str:
    """The day of an ISO time on this machine's clock, as ``again`` means one."""
    when = _time(value)
    return when.astimezone().date().isoformat() if when else ""


def _stamp(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _own_mark(comment: Mapping[str, Any], login: str) -> bool:
    """Whether *comment* is a tool's note that says nothing new: written by *login*, one of
    :data:`OWN_MARKS` on its last line, or a check that found the task still needed. Anyone
    can write a mark, so nobody else's comment is ever left out."""
    if not login or comment.get("login") != login:
        return False
    from openloops.obligations import fence_mask

    lines = str(comment.get("body") or "").rstrip().splitlines()
    if not lines or fence_mask(lines)[-1] or not _HIDDEN.match(lines[-1]):
        return False
    last = lines[-1].strip()
    if (check := checks.parse_marker(last)) and check["verdict"] == "still-needed":
        return True
    if (mark := icebox.parse_marker(last)) and mark["thawed"]:
        return False  # the person wants it back in the lists: judge it again
    return any(re.match(rf"<!--\s*{re.escape(m)}\b", last) for m in OWN_MARKS)


#: One hidden comment alone on its line: not text after it, not the four spaces of a code block.
_HIDDEN = re.compile(r"^ {0,3}<!--(?:(?!-->).)*-->\s*$")
#: A hidden line a tool writes, alone on its line.
_TOOL_LINE = re.compile(
    r"^ {0,3}<!--\s*(?:needs-human|openloops-[a-z]+)\b[^<>]*-->\s*$"
)


def _plain_body(body: str, ref: str) -> str:
    """*body* without what tools add to it: spacing, a tool's hidden line, and the ``Run it``
    section when it is, word for word, the one written for *ref*. Anything else counts,
    hidden or not: text taken for a tool's would hide a real change."""
    from openloops.obligations import fence_mask, run_line_text, run_sections

    text = str(body or "").replace("\r\n", "\n")
    lines = text.split("\n")
    drop = {
        i
        for i, fenced in enumerate(fence_mask(lines))
        if not fenced and _TOOL_LINE.match(lines[i])
    }
    if _REF.match(ref):
        written = {
            _spaced(run_line_text(ref, by_hand=by_hand)) for by_hand in (True, False)
        }
        for section in run_sections(text):
            span = range(section["start"], section["end"])
            if _spaced("\n".join(lines[i] for i in span)) in written:
                drop.update(span)
    return _lines("\n".join(ln for i, ln in enumerate(lines) if i not in drop))


def _spaced(text: Any) -> str:
    return " ".join(str(text or "").split())


def _lines(text: Any) -> str:
    """*text* without blank lines or extra spaces. Where a line ends still counts: in a
    command it changes what runs."""
    return "\n".join(filter(None, map(_spaced, str(text or "").splitlines())))


def fingerprint(item: Item, *, at: datetime | None = None, login: str = "") -> str:
    """A short name for what *item* says: its title, body and comments.

    *item* is ``{id?, title, body?, comments?: [{login, body, created_at, edited_at?}],
    edited_at?, facts?: [text]}``. Left out: what tools add to a body (the ``Run it`` section
    they write, their hidden lines, spacing) and *login*'s own comments that say nothing new
    (:data:`OWN_MARKS`).

    With *at*, the item as it stood then: later comments are left out, and
    :class:`Changed` is raised when its title, its body or a comment it had was edited since.

    >>> a = {'title': 'T', 'body': 'x', 'comments': []}
    >>> note = {'login': 'me', 'created_at': '2026-12-27T10:00:00Z',
    ...         'body': 'Sorted.\\n\\n<!-- openloops-triage {} -->'}
    >>> fingerprint(a) == fingerprint({**a, 'comments': [note]}, login='me')
    True
    >>> fingerprint(a) == fingerprint({**a, 'comments': [note]}, login='someone-else')
    False
    """
    said = []
    if at and item.get("edited_at"):
        edited = _time(item["edited_at"])
        if edited is None or edited > at:  # a time that cannot be read may be any time
            raise Changed(f"edited at {item['edited_at']}")
    for comment in item.get("comments") or ():
        if _own_mark(comment, login):
            continue
        created = _time(comment.get("created_at"))
        if at and created and created > at:
            continue
        if at and (edited := _time(comment.get("edited_at"))) and edited > at:
            raise Changed(f"a comment was edited at {_stamp(edited)}")
        said.append(_lines(comment.get("body")))
    parts = [
        _spaced(item.get("title")),
        _plain_body(str(item.get("body") or ""), str(item.get("id") or "")),
        *(item.get("facts") or ()),
        *said,
    ]
    digest = hashlib.sha256("\x00".join(parts).encode("utf-8")).hexdigest()
    return f"{PRINT_SCHEME}-{digest[:12]}"


# -- one judgement ------------------------------------------------------------------------


def _line(text: Any, limit: int) -> str:
    """One line for the record: no home path, and no credential, which is refused without
    being quoted (the line would be kept for good and copied to other machines)."""
    out = rewrite_paths(_spaced(text))
    if find_credentials(out):
        raise ValueError("a text in this line looks like it holds a credential")
    return out if len(out) <= limit else out[: limit - 1] + "…"


def _quoted(value: Any) -> str:
    """The start of a refused text, for an error: never a credential."""
    text = redact_credentials(str(value))
    return repr(text if len(text) <= 40 else text[:39] + "…")


def _value(dim: str, value: Any, spec: Mapping[str, Any], *, ident: str) -> Any:
    allowed = list(spec["values"])
    if spec.get("several"):
        if value in (UNSURE, [UNSURE]):
            return UNSURE
        if not isinstance(value, (list, tuple)):
            raise ValueError(f"{dim} takes a list, not {_quoted(value)}")
        if bad := [v for v in value if not isinstance(v, str) or v not in allowed]:
            raise ValueError(
                f"{dim}: {_quoted(bad[0])} is not one of {', '.join(allowed)}"
            )
        return sorted(set(value), key=allowed.index)
    if isinstance(value, str) and (value in allowed or value == UNSURE):
        return value
    if spec.get("item") and isinstance(value, str):
        other = item_id(value)
        if _name(other) == _name(ident):
            raise ValueError(f"{dim}: an item is not a duplicate of itself")
        if _is_item(other):
            return _line(other, 260)
    more = " or an item's id" if spec.get("item") else ""
    raise ValueError(
        f"{dim}: {_quoted(value)} is not one of {', '.join([*allowed, UNSURE])}{more}"
    )


def _is_item(ident: str) -> bool:
    return bool(_REF.match(ident) or _ROW_ID.match(ident))


def _kept_value(value: Any) -> Any:
    """A value judged by another version of the rule: history, kept as it is if it is small."""
    if isinstance(value, str) and len(value) <= 260:
        return _line(value, 260)
    if isinstance(value, list) and len(value) <= 20:
        if all(isinstance(v, str) and len(v) <= 80 for v in value):
            return [_line(v, 80) for v in value]
    raise ValueError("a value is a short text, or a short list of them")


def judgement(row: Any, *, rules: Rules, history: bool = False) -> Row:
    """*row* checked and in its stored shape; ``ValueError`` says what is wrong with it.
    With *history* (a line that brings its own print), a dimension or a rule version these
    rules do not have is taken as it is: another machine's record merges whole.

    >>> ok = {'id': 'a/b#1', 'dim': 'guards', 'value': ['security', 'money'], 'by': 'p',
    ...       'rule': 1, 'at': '2026-12-27T10:00:00Z'}
    >>> judgement(ok, rules=load_rules())['value']
    ['money', 'security']
    >>> judgement({**ok, 'value': ['luck']}, rules=load_rules())
    Traceback (most recent call last):
      ...
    ValueError: guards: 'luck' is not one of money, privacy, security, deletion, messages
    """
    if not isinstance(row, Mapping):
        raise ValueError("not a judgement: each line is one JSON object")
    ident, dim = item_id(row.get("id")), str(row.get("dim") or "")
    if ident.startswith("pile:"):
        raise ValueError("name a capture by its issue (owner/repo#number)")
    if not _is_item(ident):
        raise ValueError(f"no item is called {_quoted(ident)}")
    _line(ident, 260)  # refused with a credential in it
    by = _line(row.get("by"), 80)
    by = OWNER if by.casefold() == OWNER else by
    if not by:
        raise ValueError("no by: which pass, or whose word, this is")
    at = _time(row.get("at"))
    if at is None:
        raise ValueError(
            f"at is an ISO time with its zone, not {_quoted(row.get('at'))}"
        )
    rule = row.get("rule")
    if not isinstance(rule, int) or isinstance(rule, bool):
        raise ValueError(f"rule is a number, not {_quoted(rule)}")
    spec = rules["dimensions"].get(dim)
    if history and (spec is None or spec["rule"] != rule):
        if not re.fullmatch(r"\w{1,40}", dim):
            raise ValueError(f"no such dimension: {_quoted(dim)}")
        value = _kept_value(row.get("value"))
    elif spec is None:
        raise ValueError(f"no such dimension: {_quoted(dim)}")
    else:
        value = _value(dim, row.get("value"), spec, ident=ident)
    again = str(row.get("again") or "")
    if again:
        try:
            again = date.fromisoformat(again).isoformat()
        except ValueError:
            raise ValueError(
                f"again is a date (YYYY-MM-DD), not {_quoted(again)}"
            ) from None
        if again <= _stamp(at)[:10]:
            raise ValueError(f"again is a day after the reading, not {again}")
    brief = row.get("brief") or 0
    print_ = str(row.get("print") or "")
    if print_ and not _PRINT.match(print_):
        raise ValueError("print is not a fingerprint: leave it out, and it is computed")
    return {
        "id": ident,
        "dim": dim,
        "value": value,
        "why": _line(row.get("why"), MAX_WHY),
        "detail": _line(row.get("detail"), MAX_DETAIL),
        "by": by,
        "model": _line(row.get("model"), 80),
        "brief": brief if isinstance(brief, int) else 0,
        "rule": rule,
        "at": _stamp(at),
        "again": again,
        "print": print_,
    }


# -- the store: one file per item ---------------------------------------------------------


def triage_store(rootdir: str | Path | None = None) -> MutableMapping[str, str]:
    """Where judgements live: ``<data dir>/triage/``, one JSON file per item."""
    from openloops.store import AtomicTextFiles, data_dir

    return AtomicTextFiles(Path(rootdir) if rootdir else data_dir() / "triage")


def key_of(ident: str) -> str:
    """The store key of an item: readable for an issue, a hash for anything else.

    >>> key_of('Acme/Widget#7')
    'github/acme/widget/7.json'
    >>> key_of('loops:loop-1').startswith('other/')
    True
    """
    if match := _REF.match(ident):
        owner, repo, number = match.groups()
        if repo not in (".", "..") and owner not in (".", ".."):
            return f"github/{owner}/{repo}/{number}.json".lower()
    return f"other/{hashlib.sha256(ident.encode('utf-8')).hexdigest()[:24]}.json"


def _record_at(store: Mapping[str, str], key: str) -> dict[str, Any]:
    """The record kept at *key* (empty when there is none). A file that cannot be read
    raises: taken for an empty one, it would be written over and its history lost."""
    try:
        text = store[key]
    except KeyError:
        return {}
    except (OSError, ValueError) as exc:
        raise ValueError(f"the triage record {key} cannot be read: {exc}") from exc
    try:
        record = json.loads(text)
        if not isinstance(record["rows"], list) or not all(
            map(_is_row, record["rows"])
        ):
            raise ValueError("a line of it is not a judgement")
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"the triage record {key} cannot be read: {exc}") from exc
    return record


def _is_row(row: Any) -> bool:
    return (
        isinstance(row, Mapping)
        and all(isinstance(row.get(k), str) for k in ("id", "dim", "by", "at", "again", "print"))
        and isinstance(row.get("rule"), int)
        and isinstance(row.get("value"), (str, list))
        and _time(row["at"]) is not None
    )  # fmt: skip


def _caution(row: Mapping[str, Any], spec: Mapping[str, Any]) -> tuple[int, str]:
    """The lower, the more likely the person sees the item: more guards, or an earlier value
    in the dimension's ``cautious``."""
    value, order = row["value"], spec.get("cautious") or ()
    if isinstance(value, list):
        return -len(value) or 1, json.dumps(value)
    return order.index(value) if value in order else len(order), value


def _allowed(row: Mapping[str, Any], spec: Mapping[str, Any]) -> bool:
    """Whether *row*, if by today's rule, has a value that rule knows. A line merged as
    history before its rule was here may not."""
    try:
        if row["rule"] == spec["rule"]:
            _value(row["dim"], row["value"], spec, ident=row["id"])
    except ValueError:
        return False
    return True


def holding(
    rows: Iterable[Mapping[str, Any]],
    *,
    print_: str,
    spec: Mapping[str, Any],
    today: date,
) -> Mapping[str, Any] | None:
    """The line that counts among *rows*, all of one item and dimension: read when the item
    said what it says now (*print_*), by today's rule. The person's own word comes before any
    pass's; then the newest; and of two read at the same time, the more cautious.

    When that line's ``again`` day has come, only what was read since that day still counts.
    It depends on the lines alone, not on their order, so every machine with the same lines
    picks the same one. (That day is the machine's own: for a line read within hours of its
    start, two time zones can differ, and one of them asks once more.)

    >>> spec = {'rule': 1, 'cautious': ['now', 'later']}
    >>> r = {'rule': 1, 'print': 'p', 'again': ''}
    >>> rows = [{**r, 'by': 'owner', 'value': 'now', 'at': '2026-12-01T09:00:00Z'},
    ...         {**r, 'by': 'pass', 'value': 'later', 'at': '2026-12-02T09:00:00Z'}]
    >>> holding(rows, print_='p', spec=spec, today=date(2026, 12, 3))['value']
    'now'
    >>> holding(rows, print_='q', spec=spec, today=date(2026, 12, 3))
    """
    left = [r for r in rows if r["print"] == print_ and r["rule"] == spec["rule"]]
    while left:
        said = [r for r in left if r["by"] == OWNER] or left
        newest = max(r["at"] for r in said)
        best = min(
            (r for r in said if r["at"] == newest),
            key=lambda r: (*_caution(r, spec), r["again"] or "9", json.dumps(r, sort_keys=True)),
        )  # fmt: skip
        if not best["again"] or best["again"] > today.isoformat():
            return best
        # Only a later reading, on that day or after, answers "look at it again".
        left = [
            r
            for r in left
            if r["at"] > best["at"] and _local_day(r["at"]) >= best["again"]
        ]
    return None


def export_rows(store: Mapping[str, str]) -> tuple[list[Row], list[str]]:
    """Every line kept, oldest first, and the files that could not be read: another
    machine's :func:`import_rows` takes them all."""
    rows, problems = [], []
    for key in sorted(store):
        try:
            rows += _record_at(store, key)["rows"]
        except ValueError as exc:
            problems.append(str(exc))
    return sorted(
        rows, key=lambda r: (r["at"], json.dumps(r, sort_keys=True))
    ), problems


def import_rows(
    rows: Iterable[Any],
    *,
    store: MutableMapping[str, str],
    items: Iterable[Item] = (),
    login: str = "",
    rules: Rules | None = None,
    now: datetime | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Add judgements to *store*: a line it already has is left alone, none is ever replaced.

    A line with no ``print`` gets the one its item (among *items*) had at the line's ``at``;
    an item changed since then gives a line that is due again at once (counted in
    ``changed``). Refused: a line whose item is not given, since nothing could tell later
    whether it still holds; one read in the future; one whose record cannot be read.

    Returns ``{added, already, changed, refused: [{line, id, dim, reason}]}``.
    """
    rules = rules or load_rules()
    now = now or datetime.now(timezone.utc)
    by_id = {_name(i.get("id")): i for i in items}
    out: dict[str, Any] = {"added": 0, "already": 0, "changed": 0, "refused": []}
    records: dict[str, dict[str, Any]] = {}
    touched: dict[str, str] = {}
    for number, raw in enumerate(rows, start=1):
        try:
            own_print = isinstance(raw, Mapping) and bool(raw.get("print"))
            row = judgement(raw, rules=rules, history=own_print)
            at = _time(row["at"])
            if at > now:
                raise ValueError(f"read in the future ({row['at']})")
            if not own_print:
                item = by_id.get(_name(row["id"]))
                if item is None:
                    raise ValueError(
                        "the item could not be read, so it has no fingerprint"
                    )
                try:
                    row["print"] = fingerprint(item, at=at, login=login)
                except Changed:
                    row["print"] = CHANGED
            key = key_of(row["id"])
            if key not in records:
                records[key] = _record_at(store, key)
        except ValueError as exc:
            out["refused"].append(_refused(number, raw, str(exc)))
            continue
        kept = records[key].setdefault("rows", [])
        twins = [r for r in kept if _same(r) == _same(row)]
        # `changed` says less than a twin that names what was read; two that name different
        # texts are both kept, as on the machine they came from.
        if twins and (
            row["print"] == CHANGED or any(t["print"] == row["print"] for t in twins)
        ):
            out["already"] += 1
            continue
        kept.append(row)
        touched.setdefault(key, row["id"])
        out["added"] += 1
        out["changed"] += row["print"] == CHANGED
    if not dry_run:
        for key, ident in touched.items():
            record = {"v": 1, "id": ident, **records[key]}
            store[key] = json.dumps(record, indent=1, ensure_ascii=False)
    return out


def _refused(number: int, raw: Any, reason: str) -> dict[str, Any]:
    raw = raw if isinstance(raw, Mapping) else {}
    return {
        "line": number,
        "id": redact_credentials(str(raw.get("id") or ""))[:120],
        "dim": redact_credentials(str(raw.get("dim") or ""))[:40],
        "reason": reason,
    }


def _same(row: Mapping[str, Any]) -> str:
    """What makes two lines the same one: all but the print, which a second import of the
    same line may compute after the item changed."""
    return json.dumps([row.get(k) or "" for k in ROW_FIELDS if k != "print"])


# -- what is left -------------------------------------------------------------------------


def _why_due(
    rows: Sequence[Mapping[str, Any]], *, print_: str, spec: Mapping[str, Any]
) -> str:
    """Why none of *rows* holds."""
    if not rows:
        return "never"
    same = [r for r in rows if r["print"] == print_]
    if not same:
        return "changed"
    return "date" if any(r["rule"] == spec["rule"] for r in same) else "rule"


def due(
    items: Iterable[Item],
    store: Mapping[str, str],
    *,
    dims: Iterable[str] | None = None,
    rules: Rules | None = None,
    login: str = "",
    today: date | None = None,
) -> list[dict[str, Any]]:
    """What is left to judge: for each item, the dimensions (of *dims*, by default all) that
    were ``never`` judged, were judged before the item ``changed``, by another version of the
    ``rule``, or whose ``again`` ``date`` has come.

    Returns ``{item, print, due: [{dim, reason}], held: {dim: line}, problem}`` for every
    item given, in order; ``held`` has the lines that count (:func:`holding`), and ``due``
    is empty when nothing is left. ``problem``: its record cannot be read
    (nothing is asked for it, since no answer could be kept)."""
    rules = rules or load_rules()
    wanted = load_dims(rules, dims)
    today = today or icebox.local_today()
    out = []
    for item in items:
        print_, problem = fingerprint(item, login=login), ""
        try:
            rows = _record_at(store, key_of(str(item["id"]))).get("rows", ())
        except ValueError as exc:  # said, and the item shows as not sorted
            rows, problem = (), str(exc)
        left, held = [], {}
        for dim in wanted:
            spec = rules["dimensions"][dim]
            own = [r for r in rows if r["dim"] == dim]
            # Nobody can say what such a line meant: only what was read after it counts.
            odd = max((r["at"] for r in own if not _allowed(r, spec)), default="")
            read = [r for r in own if r["at"] > odd]
            if line := holding(read, print_=print_, spec=spec, today=today):
                held[dim] = line
            elif not problem:
                reason = _why_due(read, print_=print_, spec=spec)
                reason = "rule" if odd and not read else reason
                left.append({"dim": dim, "reason": reason})
        out.append({"item": item, "print": print_, "due": left, "held": held,
                    "problem": problem})  # fmt: skip
    return out


# -- where an item goes -------------------------------------------------------------------


def reach(
    judged: Mapping[str, Mapping[str, Any]],
    *,
    rules: Rules | None = None,
    kept: str | None = None,
) -> dict[str, str]:
    """Where an item goes: ``{to, why}`` (and ``repeats``, the item it is a duplicate of,
    when that is why) with ``to`` one of ``owner``, ``close``, ``agent``,
    ``own-steps`` (only the person can do it, by hand, and it can wait) or ``unsorted``, when
    a dimension the rule needs is missing from *judged* (pass only the lines that count).
    The first step of the rules' ``reach`` that fits decides.

    A duplicate is first sorted as if it were none. One the person would see (or do by
    hand) is closed only when they see the item it repeats; any other, only when that item
    stays on a list.
    *kept* says where that item goes (``None``: not on the list, or a duplicate itself).

    >>> v = lambda **k: {d: {'value': x} for d, x in k.items()}
    >>> calm = dict(duplicate_of='none', guards=[], stale='no', safe_default='yes',
    ...             without_owner='yes')
    >>> reach(v(**calm))['to'], reach(v(**{**calm, 'guards': ['money']}))
    ('agent', {'to': 'owner', 'why': 'about money'})
    >>> reach(v(**{**calm, 'stale': 'unsure', 'without_owner': 'no'}))
    {'to': 'owner', 'why': 'not sure: stale'}
    >>> reach(v(guards=[]))['to']
    'unsorted'
    >>> twin = v(**{**calm, 'duplicate_of': 'a/b#2'})
    >>> reach(twin, kept='agent')['to'], reach(twin)['to'], reach(twin, kept='close')['to']
    ('close', 'owner', 'owner')
    >>> reach({**twin, 'safe_default': {'value': 'no'}}, kept='agent')['to']
    'owner'
    """
    rule = (rules or load_rules())["reach"]
    if missing := [d for d in rule["needs"] if d not in judged]:
        return {"to": "unsorted", "why": f"not judged: {', '.join(missing)}"}
    alone = _alone(judged, rule)
    other = judged[rule["duplicate"]["dim"]]["value"]
    if other in (*rule["duplicate"]["unless"], UNSURE) or alone["to"] == "close":
        return alone
    if alone["to"] in _SEEN and kept not in _SEEN[alone["to"]]:
        return alone
    if kept in _STAYS:
        why = f"{rule['duplicate']['why']} {other}"
        return {"to": "close", "why": why, "repeats": other}
    return dict(rule["duplicate"]["else"])


def _alone(judged: Mapping[str, Mapping[str, Any]], rule: Rules) -> dict[str, str]:
    for step in rule["steps"]:
        if "unsure" in step:
            hit = [d for d in rule["needs"] if judged[d]["value"] == UNSURE]
        else:
            value = judged[step["dim"]]["value"]
            if isinstance(value, list):
                hit = value
            elif value == UNSURE and "in" not in step and "unless" not in step:
                hit = [
                    "something, not sure what"
                ]  # a guard, perhaps: as one that applies
            else:
                fits = (
                    value in step["in"] if "in" in step else value not in step["unless"]
                )
                if fits:
                    return {"to": step["to"], "why": step["why"]}
                continue
        if hit:
            return {"to": step["to"], "why": f"{step['why']} {', '.join(hit)}"}
    return dict(rule["otherwise"])


#: What the person would see, and where the item it repeats must be for them to see that one.
_SEEN = {OWNER: (OWNER,), "own-steps": (OWNER, "own-steps")}
#: Where an item goes and is still open, on a list somebody reads.
_STAYS = frozenset({OWNER, "agent", "own-steps", "unsorted"})


def told(entry: Mapping[str, Any], store: Mapping[str, str]) -> list[dict[str, Any]]:
    """What was judged of one of :func:`due`'s entries, for a person or an agent to read:
    per dimension the line that counts, else with ``left`` why none does, and the newest
    line that is the reason for (the person's own word first). A dimension nobody judged is not in it.

    Each is ``{dim, value, why, detail, by, at, rule, left}``."""
    try:
        rows = _record_at(store, key_of(str(entry["item"]["id"]))).get("rows", ())
    except ValueError:  # `due` says it, in the entry's problem
        return []
    left = {d["dim"]: d["reason"] for d in entry["due"]}
    dims = list(dict.fromkeys([*entry["held"], *left]))
    out = []
    for dim in dims:
        line = entry["held"].get(dim)
        if not line:  # the newest, of those that gave the reason
            own = [r for r in rows if r["dim"] == dim]
            same = [r for r in own if r["print"] == entry["print"]]
            some = {"date": [r for r in same if r["again"]], "rule": same}
            line = max(some.get(left.get(dim)) or own,
                       key=lambda r: (r["by"] == OWNER, r["at"]), default=None)  # fmt: skip
        if line:
            says = {
                k: line.get(k) or ""
                for k in ("dim", "value", "why", "detail", "by", "at", "rule")
            }
            out.append({**says, "value": line["value"], "left": left.get(dim, "")})
    return out


def said(value: Any) -> str:
    """A judged value as words.

    >>> said(["money", "privacy"]), said([]), said("later")
    ('money, privacy', 'none', 'later')
    """
    return (
        ", ".join(map(str, value)) or "none" if isinstance(value, list) else str(value)
    )


def sort_out(
    entries: Iterable[Mapping[str, Any]], *, rules: Rules | None = None
) -> list[dict[str, Any]]:
    """Each of :func:`due`'s entries (made with every dimension) with ``to`` and ``why``
    (:func:`reach`). Give it the whole list: a duplicate is judged with the item it repeats."""
    rules = rules or load_rules()
    entries = list(entries)
    dim = rules["reach"]["duplicate"]["dim"]

    def twin(entry: Mapping[str, Any]) -> str:
        value = str((entry["held"].get(dim) or {}).get("value") or "")
        return (
            "" if value in (*rules["reach"]["duplicate"]["unless"], UNSURE) else value
        )

    goes = {
        _name(e["item"]["id"]): reach(e["held"], rules=rules)["to"]
        for e in entries
        if not twin(e)
    }  # what repeats another item is not one to keep
    out = []
    for entry in entries:
        place = reach(entry["held"], rules=rules, kept=goes.get(_name(twin(entry))))
        if entry.get("problem"):
            place = {"to": "unsorted", "why": entry["problem"]}
        out.append({**entry, **place})
    return out


# -- handing it out -----------------------------------------------------------------------


def batches(
    left: Sequence[Mapping[str, Any]],
    *,
    size: int = 25,
    rules: Rules | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """What is left as batches for readers: each ``{brief, dimensions, read_at, items}``,
    an item carrying its text and only the dimensions due on it (``judge``)."""
    if size < 1:
        raise ValueError("a batch holds at least one item")
    rules = rules or load_rules()
    read_at = _stamp(now or datetime.now(timezone.utc))
    todo = [entry for entry in left if entry["due"]]
    out = []
    for start in range(0, len(todo), size):
        part = todo[start : start + size]
        asked = {d["dim"] for entry in part for d in entry["due"]}
        out.append(
            {
                "brief": rules["brief"],
                "dimensions": {
                    d: spec for d, spec in rules["dimensions"].items() if d in asked
                },
                "read_at": read_at,
                "items": [_for_reader(entry) for entry in part],
            }
        )
    return out


def _for_reader(entry: Mapping[str, Any]) -> dict[str, Any]:
    item = entry["item"]
    # Redacted before it is measured: redacting can make a text longer.
    body = redact_credentials(str(item.get("body") or ""))
    comments = [
        {"login": c.get("login"), "body": redact_credentials(str(c.get("body") or ""))}
        for c in item.get("comments") or ()
    ]
    shown, cut = comments[-LAST_COMMENTS:], list(item.get("cut") or ())
    if len(body) > MAX_BODY:
        cut.append(f"the body after {MAX_BODY} characters")
    if len(comments) > len(shown):
        cut.append(f"the first {len(comments) - len(shown)} comments")
    if any(len(c["body"]) > MAX_COMMENT for c in shown):
        cut.append(f"comments after {MAX_COMMENT} characters")
    out = {
        "id": item["id"],
        "url": redact_credentials(str(item.get("url") or "")),
        "title": redact_credentials(str(item.get("title") or "")),
        "body": body[:MAX_BODY],
        "facts": list(item.get("facts") or ()),
        "comments": [{**c, "body": c["body"][:MAX_COMMENT]} for c in shown],
        "judge": [d["dim"] for d in entry["due"]],
        "print": entry["print"],
    }
    return {**out, "cut": cut} if cut else out


#: What must not be said of an item that was not read whole: each would hide it.
_WHOLE_ONLY = {"guards": [], "safe_default": "yes"}


def answers(
    rows: Iterable[Any], batch: Mapping[str, Any], *, by: str, model: str = ""
) -> tuple[list[Row], list[dict[str, Any]]]:
    """A reader's answers to *batch* as judgements by the pass *by* (and its *model*), with
    the batch's own time, rule and brief versions and fingerprints: ``(rows, refused)``.

    Refused: an answer to what the batch did not ask; and "no guard" or "a safe default" for
    an item that was cut, unless the reader says it read the whole. A pass never speaks as
    the person: *by* cannot be :data:`OWNER`."""
    if not by or by.strip().lower() == OWNER:
        raise ValueError(
            f"name the pass that judged this, not {by!r}: only the person's own word is "
            f"{OWNER!r}, written as a line of its own"
        )
    try:
        asked = {_name(i["id"]): i for i in batch["items"] if i["judge"] and i["print"]}
        read_at, brief = batch["read_at"], batch["brief"]["version"]
        versions = {d: spec["rule"] for d, spec in batch["dimensions"].items()}
    except (KeyError, TypeError, AttributeError):
        raise ValueError("that is not a batch written by `ol triage-batches`") from None
    good, refused = [], []
    for number, raw in enumerate(rows, start=1):
        row = raw if isinstance(raw, Mapping) else {}
        item = asked.get(_name(row.get("id")))
        dim = row.get("dim")
        if item is None or dim not in item["judge"]:
            refused.append(_refused(number, raw, "not asked for"))
        elif (
            item.get("cut")
            and row.get("read_whole") is not True
            and dim in _WHOLE_ONLY
            and row.get("value") == _WHOLE_ONLY[dim]
        ):
            reason = "the item was cut: read the rest at its url, and say read_whole"
            refused.append(_refused(number, raw, reason))
        else:
            good.append({**row, "id": item["id"], "by": by, "model": model,
                         "brief": brief,
                         "rule": versions[dim],
                         "at": read_at, "print": item["print"]})  # fmt: skip
    return good, refused
