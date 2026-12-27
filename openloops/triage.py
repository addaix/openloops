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
    "import_rows",
    "is_issue",
    "item_id",
    "judgement",
    "key_of",
    "latest",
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
#: A dimension that takes one value may also be ``unsure``: judged, and not settled.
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
_REF = re.compile(r"^([\w.-]+)/([\w.-]+)#(\d+)$")
#: An item of another source: a row's id in Needs me.
_ROW_ID = re.compile(r"^(?:loops|pile|asks):\S+$")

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
    """The one name of an item, from any way of naming it: an issue's reference or address,
    or a row's id in Needs me (a task's row is its issue).

    >>> item_id('tasks:acme/widget#7'), item_id('https://github.com/acme/widget/pull/7')
    ('acme/widget#7', 'acme/widget#7')
    >>> item_id('loops:loop-1')
    'loops:loop-1'
    """
    text = str(ident or "").strip()
    text = text.removeprefix("tasks:")
    if match := re.match(
        r"^https://github\.com/([\w.-]+/[\w.-]+)/(?:issues|pull)/(\d+)(?:[/?#].*)?$", text
    ):
        return f"{match[1]}#{match[2]}"
    return text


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
    except ValueError:
        return None
    return when.astimezone(timezone.utc) if when.tzinfo else None


def _stamp(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _own_mark(comment: Mapping[str, Any], login: str) -> bool:
    """Whether *comment* is a tool's note that says nothing new: written by *login*, one of
    :data:`OWN_MARKS` on its last line, or a check that found the task still needed. Anyone
    can write a mark, so nobody else's comment is ever left out."""
    if not login or comment.get("login") != login:
        return False
    lines = str(comment.get("body") or "").rstrip().splitlines()
    last = lines[-1].strip() if lines else ""
    if (check := checks.parse_marker(last)) and check["verdict"] == "still-needed":
        return True
    return any(re.match(rf"<!--\s*{re.escape(m)}\b.*-->$", last) for m in OWN_MARKS)


#: A hidden line a tool writes, alone on its line.
_TOOL_LINE = re.compile(r"^\s*<!--\s*(?:needs-human|openloops-[a-z]+)\b[^<>]*-->\s*$")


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
    return _spaced("\n".join(ln for i, ln in enumerate(lines) if i not in drop))


def _spaced(text: Any) -> str:
    return " ".join(str(text or "").split())


def fingerprint(item: Item, *, at: datetime | None = None, login: str = "") -> str:
    """A short name for what *item* says: its title, body and comments.

    *item* is ``{id?, title, body?, comments?: [{login, body, created_at, edited_at?}],
    edited_at?}``. Left out: what tools add to a body (the ``Run it`` section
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
    if at and (edited := _time(item.get("edited_at"))) and edited > at:
        raise Changed(f"edited at {_stamp(edited)}")
    for comment in item.get("comments") or ():
        if _own_mark(comment, login):
            continue
        created = _time(comment.get("created_at"))
        if at and created and created > at:
            continue
        if at and (edited := _time(comment.get("edited_at"))) and edited > at:
            raise Changed(f"a comment was edited at {_stamp(edited)}")
        said.append(_spaced(comment.get("body")))
    parts = [
        _spaced(item.get("title")),
        _plain_body(str(item.get("body") or ""), str(item.get("id") or "")),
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


def _value(dim: str, value: Any, spec: Mapping[str, Any], *, ident: str) -> Any:
    allowed = list(spec["values"])
    if spec.get("several"):
        if not isinstance(value, (list, tuple)):
            raise ValueError(f"{dim} takes a list, not {value!r}")
        if bad := [v for v in value if v not in allowed]:
            raise ValueError(f"{dim}: {bad[0]!r} is not one of {', '.join(allowed)}")
        return sorted(set(value), key=allowed.index)
    if value in allowed or value == UNSURE:
        return value
    if spec.get("item") and isinstance(value, str):
        other = item_id(value)
        if other.lower() == ident.lower():
            raise ValueError(f"{dim}: an item is not a duplicate of itself")
        if _REF.match(other) or _ROW_ID.match(other):
            return other
    more = " or an item's id" if spec.get("item") else ""
    raise ValueError(
        f"{dim}: {value!r} is not one of {', '.join([*allowed, UNSURE])}{more}"
    )


def _kept_value(value: Any) -> Any:
    """A value judged by another version of the rule: history, kept as it is if it is small."""
    if isinstance(value, str) and len(value) <= 200:
        return value
    if isinstance(value, list) and len(value) <= 20:
        if all(isinstance(v, str) and len(v) <= 80 for v in value):
            return value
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
    if not (_REF.match(ident) or _ROW_ID.match(ident)):
        raise ValueError(f"no item is called {ident[:80]!r}")
    by = _line(row.get("by"), 80)
    if not by:
        raise ValueError("no by: which pass, or whose word, this is")
    at = _time(row.get("at"))
    if at is None:
        raise ValueError(f"at is an ISO time with its zone, not {row.get('at')!r}")
    rule = row.get("rule")
    if not isinstance(rule, int) or isinstance(rule, bool):
        raise ValueError(f"rule is a number, not {rule!r}")
    spec = rules["dimensions"].get(dim)
    if history and (spec is None or spec["rule"] != rule):
        if not re.fullmatch(r"\w{1,40}", dim):
            raise ValueError(f"no such dimension: {dim[:40]!r}")
        value = _kept_value(row.get("value"))
    elif spec is None:
        raise ValueError(f"no such dimension: {dim[:40]!r}")
    else:
        value = _value(dim, row.get("value"), spec, ident=ident)
    again = str(row.get("again") or "")
    if again:
        try:
            again = date.fromisoformat(again).isoformat()
        except ValueError:
            raise ValueError(f"again is a date (YYYY-MM-DD), not {again!r}") from None
    brief = row.get("brief") or 0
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
        "print": str(row.get("print") or "")[:40],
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
    try:
        record = json.loads(text)
        if not all(isinstance(r, dict) and r.get("dim") for r in record["rows"]):
            raise ValueError("not judgements")
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"the triage record {key} cannot be read: {exc}") from exc
    return record


def _order(row: Mapping[str, Any]) -> tuple[str, bool, str]:
    """A total order, so that two machines with the same lines agree on the newest one: the
    time, then a line whose item had not changed, then its text."""
    return (
        str(row.get("at") or ""),
        row.get("print") != CHANGED,
        json.dumps([row.get(k) for k in ROW_FIELDS], sort_keys=True),
    )


def _stands(owner: Mapping[str, Any], row: Mapping[str, Any]) -> bool:
    """Whether the person's own word holds against a pass's later *row*: they read the same
    item by the same rule, before the day the person asked to look at it again."""
    again = owner.get("again")
    return (
        owner.get("print") == row.get("print")
        and owner.get("rule") == row.get("rule")
        and not (again and again <= str(row.get("at"))[:10])
    )


def latest(store: Mapping[str, str], ident: str) -> dict[str, Row]:
    """The line that counts for each dimension of item *ident*: the newest, except that the
    person's own word stands against a pass that read the very same item.

    >>> r = {'id': 'a/b#1', 'dim': 'urgency', 'rule': 1, 'print': 'p'}
    >>> rows = [{**r, 'by': 'owner', 'value': 'now', 'at': '2026-12-01T00:00:00Z'},
    ...         {**r, 'by': 'pass', 'value': 'later', 'at': '2026-12-02T00:00:00Z'}]
    >>> latest({key_of('a/b#1'): json.dumps({'rows': rows})}, 'a/b#1')['urgency']['value']
    'now'
    """
    out: dict[str, Row] = {}
    for row in sorted(_record_at(store, key_of(ident)).get("rows", ()), key=_order):
        now = out.get(row["dim"])
        if now and now.get("by") == OWNER != row.get("by") and _stands(now, row):
            continue
        out[row["dim"]] = row
    return out


def export_rows(store: Mapping[str, str]) -> tuple[list[Row], list[str]]:
    """Every line kept, oldest first, and the files that could not be read: another
    machine's :func:`import_rows` takes them all."""
    rows, problems = [], []
    for key in sorted(store):
        try:
            rows += _record_at(store, key)["rows"]
        except ValueError as exc:
            problems.append(str(exc))
    return sorted(rows, key=lambda r: (_order(r)[0], str(r.get("id")), _order(r))), problems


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
    by_id = {item_id(i.get("id")).lower(): i for i in items}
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
                item = by_id.get(row["id"].lower())
                if item is None:
                    raise ValueError("the item could not be read, so it has no fingerprint")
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
        # A twin whose item had changed when it was read says less than one that names it.
        if twins and (row["print"] == CHANGED or any(t["print"] != CHANGED for t in twins)):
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
        "id": str(raw.get("id") or "")[:120],
        "dim": str(raw.get("dim") or "")[:40],
        "reason": reason,
    }


def _same(row: Mapping[str, Any]) -> str:
    """What makes two lines the same one: all but the print, which a second import of the
    same line may compute after the item changed."""
    return json.dumps([row.get(k) or "" for k in ROW_FIELDS if k != "print"])


# -- what is left -------------------------------------------------------------------------


def _why_due(
    row: Row | None, *, spec: Mapping[str, Any], print_: str, today: date
) -> str:
    if row is None:
        return "never"
    if row.get("print") != print_:
        return "changed"
    if row.get("rule") != spec["rule"]:
        return "rule"
    if row.get("again") and row["again"] <= today.isoformat():
        return "date"
    return ""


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

    Returns ``{item, print, due: [{dim, reason}], latest, problem}`` for every item given,
    in order; ``due`` is empty when nothing is left. ``problem``: its record cannot be read
    (nothing is asked for it, since no answer could be kept)."""
    rules = rules or load_rules()
    wanted = load_dims(rules, dims)
    today = today or icebox.local_today()
    out = []
    for item in items:
        print_, problem = fingerprint(item, login=login), ""
        try:
            have = latest(store, str(item["id"]))
        except ValueError as exc:  # said, and the item shows as not sorted
            have, problem = {}, str(exc)
        left = []
        for dim in wanted:
            why = _why_due(
                have.get(dim), spec=rules["dimensions"][dim], print_=print_, today=today
            )
            if why and not problem:
                left.append({"dim": dim, "reason": why})
        out.append({"item": item, "print": print_, "due": left, "latest": have,
                    "problem": problem})  # fmt: skip
    return out


# -- where an item goes -------------------------------------------------------------------


def reach(
    judged: Mapping[str, Mapping[str, Any]],
    *,
    rules: Rules | None = None,
    kept: str | None = None,
) -> dict[str, str]:
    """Where an item goes: ``{to, why}`` with ``to`` one of ``owner``, ``close``, ``agent``,
    ``own-steps`` (only the person can do it, by hand, and it can wait) or ``unsorted``, when
    a dimension the rule needs is missing from *judged* (pass only the ones that still hold).
    The first step of the rules' ``reach`` that fits decides, and a doubt about any dimension
    it needs goes to the person.

    *kept*: for a duplicate, where the item it repeats goes (``None``: not on the list). A
    duplicate is closed only when that one stays; one with a guard, only when the person
    sees that one.

    >>> v = lambda **k: {d: {'value': x} for d, x in k.items()}
    >>> calm = dict(duplicate_of='none', guards=[], stale='no', safe_default='yes',
    ...             without_owner='yes')
    >>> reach(v(**calm))['to'], reach(v(**{**calm, 'guards': ['money']}))
    ('agent', {'to': 'owner', 'why': 'about money'})
    >>> reach(v(**{**calm, 'stale': 'unsure'})), reach(v(guards=[]))['to']
    ({'to': 'owner', 'why': 'not sure: stale'}, 'unsorted')
    >>> twin = v(**{**calm, 'duplicate_of': 'a/b#2'})
    >>> reach(twin, kept='agent')['to'], reach(twin)['to'], reach(twin, kept='close')['to']
    ('close', 'owner', 'owner')
    """
    rule = (rules or load_rules())["reach"]
    if missing := [d for d in rule["needs"] if d not in judged]:
        return {"to": "unsorted", "why": f"not judged: {', '.join(missing)}"}
    for step in rule["steps"]:
        dim, value = step["dim"], judged[step["dim"]].get("value")
        if (source := step.get("source")) and not str(
            judged[dim].get("id") or ""
        ).startswith(f"{source}:"):
            continue
        if isinstance(value, (list, tuple)):
            if hit := [v for v in value if v not in step.get("unless", ())]:
                return {"to": step["to"], "why": f"{step['why']} {', '.join(hit)}"}
        elif value in step["in"] if "in" in step else value not in step["unless"]:
            if dim != "duplicate_of":
                return {"to": step["to"], "why": step["why"]}
            guarded = bool(judged["guards"].get("value"))
            stays = kept == "owner" if guarded else kept in _STAYS
            if stays:
                return {"to": step["to"], "why": f"{step['why']} {value}"}
            return dict(rule["duplicate"])
    if doubts := [d for d in rule["needs"] if judged[d].get("value") == UNSURE]:
        doubt = rule["unsure"]
        return {"to": doubt["to"], "why": f"{doubt['why']}: {', '.join(doubts)}"}
    return dict(rule["otherwise"])


#: Where an item goes and is still open, on a list somebody reads.
_STAYS = frozenset({"owner", "agent", "own-steps", "unsorted"})


def sort_out(
    entries: Iterable[Mapping[str, Any]], *, rules: Rules | None = None
) -> list[dict[str, Any]]:
    """Each of :func:`due`'s entries (made with every dimension) with ``held``, the lines that
    still hold, and ``to`` and ``why`` (:func:`reach`) from those alone. Give it the whole
    list: a duplicate is judged with the item it repeats."""
    rules = rules or load_rules()
    entries = list(entries)
    held = []
    for entry in entries:
        left = {d["dim"] for d in entry["due"]}
        held.append({d: row for d, row in entry["latest"].items() if d not in left})
    goes = {
        item_id(e["item"]["id"]).lower(): reach(h, rules=rules)["to"]
        for e, h in zip(entries, held)
        if (h.get("duplicate_of") or {}).get("value") in (None, "none", UNSURE)
    }  # what repeats another item is not one to keep
    out = []
    for entry, lines in zip(entries, held):
        twin = str((lines.get("duplicate_of") or {}).get("value") or "").lower()
        place = reach(lines, rules=rules, kept=goes.get(twin))
        if entry.get("problem"):
            place = {"to": "unsorted", "why": entry["problem"]}
        out.append({**entry, "held": lines, **place})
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
    body, comments = str(item.get("body") or ""), list(item.get("comments") or ())
    shown, cut = comments[-LAST_COMMENTS:], []
    if len(body) > MAX_BODY:
        cut.append(f"the body after {MAX_BODY} characters")
    if len(comments) > len(shown):
        cut.append(f"the first {len(comments) - len(shown)} comments")
    if any(len(str(c.get("body") or "")) > MAX_COMMENT for c in shown):
        cut.append(f"comments after {MAX_COMMENT} characters")
    out = {
        "id": item["id"],
        "url": item.get("url"),
        "title": redact_credentials(str(item.get("title") or "")),
        "body": redact_credentials(body)[:MAX_BODY],
        "comments": [
            {"login": c.get("login"),
             "body": redact_credentials(str(c.get("body") or ""))[:MAX_COMMENT]}
            for c in shown
        ],
        "judge": [d["dim"] for d in entry["due"]],
        "print": entry["print"],
    }  # fmt: skip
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
    asked = {item_id(i["id"]).lower(): i for i in batch["items"]}
    good, refused = [], []
    for number, raw in enumerate(rows, start=1):
        row = raw if isinstance(raw, Mapping) else {}
        item = asked.get(item_id(row.get("id")).lower())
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
                         "brief": batch["brief"]["version"],
                         "rule": batch["dimensions"][dim]["rule"],
                         "at": batch["read_at"], "print": item["print"]})  # fmt: skip
    return good, refused
