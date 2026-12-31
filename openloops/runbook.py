"""Run plans: the owner's command-line manual tasks, planned by an agent, run without one.

A ``manual-task`` issue often ends in a shell command the owner is asked to paste. With
dozens of them, pasting becomes mindless, and the safety of running a command yourself
is lost. A **run plan** puts the judgement back (ADR-018):

- an agent (the ``openloops-runbook`` skill) re-checks each issue, orders the commands,
  has an independent reviewer rate each one, rewrites them to lower the risk, and
  writes a :class:`Plan`;
- the owner approves the plan **once**, by its :func:`plan_hash`;
- :mod:`openloops.runbook_run` runs exactly the approved commands, with no model in the
  loop, and closes each issue only on its passing check (ADR-015).

This module is the pure part: the plan record, its hash, the one grammar of an issue
reference (:func:`parse_ref`), and the checks a plan must pass before it can be approved
(:func:`validate`). The risk reading of a command is :mod:`openloops.command_risk`. No I/O,
no network, no model.

>>> p = Plan('p', '2026-11-30', steps=[Step('s1', 'o/r/1', 'gh issue view 1 -R o/r')])
>>> validate(p), p.steps[0].issue
([], 'o/r#1')
"""

from __future__ import annotations

import hashlib
import json
import re
from bisect import bisect_left
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, fields
from typing import Any

from openloops.command_risk import LEVELS, combine, interactive_reasons, risk_floor
from openloops.obligations import command_blocks, is_runnable
from openloops.predicate_safety import write_effect
from openloops.visible_text import visible


__all__ = [
    "visible",
    "Step",
    "Plan",
    "held_steps",
    "parse_ref",
    "plan_hash",
    "validate",
    "placeholder_hits",
    "placeholders",
    "counts",
    "split",
]

#: Plan schema version; a reader refuses a newer one rather than guess.
SCHEMA = 1

#: A step's default time limit, in seconds. Deploys and installs take minutes.
DFLT_STEP_TIMEOUT = 900

# --------------------------------------------------------------------------------
# The plan record.


@dataclass
class Step:
    """One command of a plan, for one issue.

    ``command`` runs as written, in ``cwd`` (``~`` expanded), with ``bash``. ``check`` is
    the read-only command whose exit 0 means the issue's ask is done (the issue's
    ``**Verify:**`` field, or one the planner wrote, which the owner approves with the
    plan); it is run before the command (already done: skip it) and after. ``expect`` is
    a regular expression the command's output must contain. ``after`` names the steps
    that must have succeeded first. ``close`` says this is the issue's last step, so a
    passing check closes the issue. ``rewrites`` records each risk-lowering change as
    ``{before, after, why}``. ``review`` is the independent reviewer's
    ``{level, reasons}``; ``level`` and ``reasons`` are the combined verdict.
    """

    id: str
    issue: str
    command: str
    cwd: str | None = None
    check: str | None = None
    expect: str | None = None
    after: list[str] = field(default_factory=list)
    close: bool = True
    timeout: int = DFLT_STEP_TIMEOUT
    interactive: bool = False
    level: str = "show"
    reasons: list[str] = field(default_factory=list)
    review: dict[str, Any] | None = None
    rewrites: list[dict[str, str]] = field(default_factory=list)
    note: str = ""

    def __post_init__(self) -> None:
        """Normalise the step's issue to one stored form, leaving what cannot be parsed for ``validate`` to report."""
        # One stored form for the issue, whichever of the three a planner wrote.
        try:
            self.issue = normal_ref(self.issue)
        except ValueError:
            pass  # left as written: validate() says what is wrong with it

    @classmethod
    def from_mapping(cls, record: Mapping[str, Any]) -> Step:
        """A step from a record, ignoring keys this version does not know."""
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in record.items() if k in known})


@dataclass
class Plan:
    """A run plan: the steps that will run, and everything kept out of them.

    ``discuss`` holds what is not in ``steps`` because it needs the owner's word
    (``{issue, why, recommendation, command}``); ``skipped`` holds what needs nothing
    (``{issue, why}``: already done, closed, no command). ``page`` is where the owner reads
    it (a link). ``split_from`` is, in a half :func:`split` made, the version of the plan
    it was made from (:func:`version_of`). ``taken`` is what the plan read
    in each issue (``{issue: digest}``, :mod:`openloops.issue_now`), so that a run can tell
    when one was changed since. Only ``steps`` is hashed: the approval binds to what runs.
    """

    id: str
    created: str
    steps: list[Step] = field(default_factory=list)
    discuss: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    made_by: str = ""
    title: str = ""
    page: str = ""
    split_from: str = ""
    taken: dict[str, str] = field(default_factory=dict)
    schema: int = SCHEMA

    @classmethod
    def from_mapping(cls, record: Mapping[str, Any]) -> Plan:
        """A plan from a record; a plan written by a newer schema is refused."""
        schema = int(record.get("schema", SCHEMA))
        if schema > SCHEMA:
            raise ValueError(
                f"plan schema {schema} is newer than this openloops ({SCHEMA}); upgrade it"
            )
        known = {f.name for f in fields(cls)}
        values = {k: v for k, v in record.items() if k in known}
        values["steps"] = [Step.from_mapping(s) for s in values.get("steps") or ()]
        if not isinstance(values.get("split_from", ""), str):
            values["split_from"] = ""
        taken = values.get("taken")
        values["taken"] = {}
        for ref, digest in taken.items() if isinstance(taken, Mapping) else ():
            try:
                values["taken"][normal_ref(ref)] = str(digest)
            except (ValueError, TypeError, AttributeError):
                continue  # no issue of a step: such a plan cannot tell, and says so
        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        """The plan as a JSON-ready dict."""
        return asdict(self)


#: The step fields an approval binds to. A note or a review text can change without
#: changing what runs; these cannot.
HASHED_FIELDS = (
    "id",
    "issue",
    "command",
    "cwd",
    "check",
    "expect",
    "after",
    "close",
    "timeout",
    "interactive",
)


def plan_hash(plan: Plan | Mapping[str, Any]) -> str:
    """sha256 over what runs: each step's :data:`HASHED_FIELDS`, in order.

    >>> p = Plan('p', '2026-11-30', steps=[Step('s1', 'o/r#1', 'true')])
    >>> h = plan_hash(p); len(h)
    64
    >>> p.steps[0].note = 'reworded'; plan_hash(p) == h
    True
    >>> p.steps[0].command = 'true && false'; plan_hash(p) == h
    False
    """
    if not isinstance(plan, Plan):
        plan = Plan.from_mapping(plan)
    canon = [{k: getattr(s, k) for k in HASHED_FIELDS} for s in plan.steps]
    raw = json.dumps(canon, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


_REF = re.compile(
    r"^(?:https://github\.com/)?(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+)(?:#|/issues/|/)(?P<number>\d+)$"
)


def parse_ref(ref: str) -> tuple[str, str, int]:
    """``(owner, repo, number)`` from ``o/r#3``, ``o/r/3`` or an issue URL. One grammar.

    >>> parse_ref('acme/widget#12'), parse_ref('acme/widget/12')
    (('acme', 'widget', 12), ('acme', 'widget', 12))
    >>> parse_ref('https://github.com/acme/widget/issues/12')
    ('acme', 'widget', 12)
    """
    match = _REF.match((ref or "").strip())
    if not match:
        raise ValueError(f"not an issue reference: {ref!r} (want owner/repo#number)")
    return match["owner"], match["repo"], int(match["number"])


def normal_ref(ref: str) -> str:
    """The stored form, ``owner/repo#number``."""
    owner, repo, number = parse_ref(ref)
    return f"{owner}/{repo}#{number}"


_STEP_ID = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,63}")


def held_steps(
    plan: Plan, *, check: Callable[[str], tuple[str, list[str]]] = risk_floor
) -> list[dict[str, str]]:
    """The steps that need the owner's yes by name, as ``{id, issue, why}`` (no command text).

    The floor is recomputed from the text, as :func:`validate` does, so a card can say in
    plain words what it asks for before the owner copies a command that says yes to it.

    >>> p = Plan('p', 'd', steps=[Step('s1', 'o/r#1', 'ls'), Step('s2', 'o/r#2', 'rm -rf ~/x')])
    >>> held_steps(p)
    [{'id': 's2', 'issue': 'o/r#2', 'why': 'irreversible: deletes files'}]
    """
    held = []
    for step in plan.steps:
        level, reasons = check(step.command)
        level = combine(level, step.level, (step.review or {}).get("level", "run"))
        if level == "discuss":
            held.append(
                {
                    "id": step.id,
                    "issue": step.issue or "",
                    "why": ", ".join(reasons) or "the reviewer's level",
                }
            )
    return held


def validate(
    plan: Plan,
    *,
    discussed: Iterable[str] = (),
    check: Callable[[str], tuple[str, list[str]]] = risk_floor,
) -> list[str]:
    """What is wrong with *plan*, as messages; ``[]`` when it may be approved and run.

    The floor is recomputed here, from the text, by ``check`` (ADR-015 §3's seam; the
    default reads the text, :func:`openloops.command_risk.risk_floor`), so a plan that
    claims ``run`` for a deploy is caught. A ``discuss`` step is allowed only if its id is in *discussed*
    (the owner said yes to that step by name); ``refuse`` never is.

    >>> ok = Plan('p', 'd', steps=[Step('s1', 'o/r#1', 'gh issue view 1 -R o/r', check='true')])
    >>> validate(ok)
    []
    >>> bad = Plan('p', 'd', steps=[Step('s1', 'o/r#1', 'rm -rf ~/x', after=['s9'])])
    >>> for m in validate(bad): print(m)
    s1: needs the owner's yes by name (irreversible: deletes files): add --discussed s1 to say yes to it
    s1: runs after s9, which is not an earlier step
    """
    problems: list[str] = []
    allowed = set(discussed)
    seen: set[str] = set()
    for step in plan.steps:
        if step.id in seen:
            problems.append(f"{step.id}: duplicate step id")
        if not isinstance(step.id, str) or not _STEP_ID.fullmatch(step.id):
            problems.append(f"{step.id!r}: a step id is letters, digits, '.', '_', '-'")
        for name in ("close", "interactive"):
            if not isinstance(getattr(step, name), bool):
                problems.append(f"{step.id}: {name} must be true or false")
        if (
            isinstance(step.timeout, bool)
            or not isinstance(step.timeout, int)
            or step.timeout <= 0
        ):
            problems.append(f"{step.id}: timeout must be a whole number of seconds")
        if not isinstance(step.after, list) or not all(
            isinstance(d, str) for d in step.after
        ):
            problems.append(f"{step.id}: after must be a list of step ids")
        if step.issue:
            try:
                parse_ref(step.issue)
            except ValueError:
                problems.append(
                    f"{step.id}: issue {step.issue!r} is not owner/repo#number"
                )
        elif step.close:
            problems.append(f"{step.id}: a step with no issue has nothing to close")
        if not (step.command or "").strip():
            problems.append(f"{step.id}: empty command")
        level, reasons = check(step.command)
        level = combine(level, step.level, (step.review or {}).get("level", "run"))
        why = ", ".join(reasons) or "the reviewer's level"
        if level == "refuse":
            problems.append(f"{step.id}: refused ({why})")
        elif level == "discuss" and step.id not in allowed:
            problems.append(
                f"{step.id}: needs the owner's yes by name ({why}): "
                f"add --discussed {step.id} to say yes to it"
            )
        if step.close and (step.review or {}).get("weak_check"):
            problems.append(
                f"{step.id}: the reviewer calls its check weak; it may not close the issue"
            )
        if step.check and (effect := write_effect(step.check)):
            problems.append(
                f"{step.id}: its check writes ({effect}); a check must only read"
            )
        if step.expect:
            try:
                re.compile(step.expect)
            except re.error as exc:
                problems.append(
                    f"{step.id}: expect is not a regular expression ({exc})"
                )
        for dep in step.after if isinstance(step.after, list) else ():
            if dep not in seen:
                problems.append(
                    f"{step.id}: runs after {dep}, which is not an earlier step"
                )
        if interactive_reasons(step.command) and not step.interactive:
            problems.append(
                f"{step.id}: needs the owner's hands ({', '.join(interactive_reasons(step.command))})"
                " but is not marked interactive"
            )
        seen.add(step.id)
    return problems


_PLACEHOLDER = re.compile(
    r"(?<![<\w])<([A-Za-z][\w./:-]*(?:['’\ue000]\w+)*(?: [\w./:-]+(?:['’\ue000]\w+)*){0,3})>"
    r"|\b(YOUR_[A-Z0-9_]+|REPLACE_ME)\b"
)
#: A ``<...>`` span on one line: when it reads as a placeholder (``<the account's
#: address>``), an apostrophe in it is a word's, not a quote's.
_ANGLED = re.compile(r"<[^<>\n]*>")
#: Stands in for that apostrophe while quotes are stripped (a private-use character).
_APOSTROPHE_KEPT = "\ue000"


#: A heredoc's marker: ``<<EOF``, ``<<-EOF``, ``<< 'EOF'``, ``<<E"OF"`` (not ``<<<``). Its
#: word may be quoted, whole or in part.
_HEREDOC = re.compile(r"<<-?[ \t]*(?P<word>(?:\\?[\w.-]|'[\w.-]*'|\"[\w.-]*\")+)")
#: What :func:`_arithmetic` reads: a parenthesis, a heredoc's marker, a line's end, or a
#: stretch where none of them counts (an escaped character, a closed quote, a comment).
_PARENS = re.compile(
    r"""\\.|"(?:[^"\\]|\\.)*"|'[^']*'|(?:(?<=[\s;&|(])|^)\#[^\n]*|<<<"""
    rf"""|{_HEREDOC.pattern}|(?P<newline>\n)|(?P<paren>[()])""",
    re.DOTALL,
)


def _heredoc_word(marker: re.Match) -> str:
    """The delimiter line of a :data:`_HEREDOC` *marker*, its quotes taken off."""
    return re.sub(r"[\\'\"]", "", marker.group("word"))


def _arithmetic(text: str) -> dict[int, int]:
    """Where each ``((`` of *text* that opens arithmetic stands, and where it ends. As
    bash reads it: the inner parenthesis closes right before the outer one does;
    otherwise the two are subshells, as in ``((cd a; ls); cat <<EOF)`` (#364). A heredoc's
    body is stepped over; a ``<<`` whose word stands on no later line is a shift.

    >>> _arithmetic("x=$((1<<2 +\\n 3)); ((cd a); ls)")
    {3: 15}
    """
    opened: list[int] = []
    closes: dict[int, int] = {}
    line_ends: dict[str, list[int]] = {}  # each line's text, and where such lines end
    at = 0
    for line in text.split("\n"):
        at += len(line)
        line_ends.setdefault(line.strip(), []).append(at)
        at += 1
    pending: list[str] = []
    doubled = 0  # open ``((``: a ``<<`` inside one is a shift
    at = 0
    while m := _PARENS.search(text, at):
        at = m.end()
        if m.group("word") and not doubled:
            pending.append(_heredoc_word(m))
        elif m.group("newline"):
            for word in pending:
                ends = line_ends.get(word, [])
                if (k := bisect_left(ends, at)) < len(ends):
                    at = ends[k]
            pending = []
        elif m.group("paren") == "(":
            doubled += bool(opened) and opened[-1] == m.start() - 1
            opened.append(m.start())
        elif m.group("paren") and opened:
            last = opened.pop()
            doubled -= bool(opened) and opened[-1] == last - 1
            closes[last] = m.start()
    return {
        at: end for at, end in sorted(closes.items()) if closes.get(at + 1) == end - 1
    }


def _outside_single_quotes(text: str) -> str:
    """*text* without its literal single-quoted text, read as the shell reads quotes: a
    ``'`` inside ``"..."``, after a backslash, in a ``#`` comment or in a heredoc's body
    opens nothing (the comment and the body are kept as they are), and an unclosed one is
    kept. In a single-quoted span, a placeholder with a space or an apostrophe in it
    (``'Bearer <the token>'``) is kept: literal text is not shaped like that."""
    out: list[str] = []
    pending: list[str] = []  # heredoc delimiters whose bodies start at the next newline
    arithmetic = _arithmetic(text) if "((" in text else {}
    shift_until = 0  # inside ``((...))``, where ``<<`` is a shift
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "\n" and pending:
            out.append(c)
            i += 1
            while pending and i < n:  # each body, verbatim, up to its delimiter line
                end = text.find("\n", i)
                line = text[i:] if end == -1 else text[i : end + 1]
                out.append(line)
                i += len(line)
                if line.strip() == pending[0]:
                    pending.pop(0)
            continue
        if c == "\\":
            out.append(text[i : i + 2])
            i += 2
        elif c == "#" and (i == 0 or text[i - 1] in " \t\n;&|("):
            end = text.find("\n", i)
            end = n if end == -1 else end
            out.append(text[i:end])
            i = end
        elif text.startswith("<<<", i):  # a here-string: no body follows
            out.append("<<<")
            i += 3
        elif i in arithmetic:
            shift_until = max(shift_until, arithmetic[i])
            out.append("((")
            i += 2
        elif c == "<" and i >= shift_until and (m := _HEREDOC.match(text, i)):
            pending.append(_heredoc_word(m))
            out.append(m.group(0))
            i = m.end()
        elif c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            out.append(text[i : j + 1])
            i = j + 1
        elif c == "'" and (j := text.find("'", i + 1)) != -1:
            out.extend(
                f" {m.group(0)} "
                for m in _PLACEHOLDER.finditer(text[i + 1 : j])
                if re.search(r"[ '\u2019\ue000]", m.group(0))
            )
            i = j + 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


#: What starts a word that can only stand for somebody's value (``HER_USERNAME``).
_SOMEBODYS = ("HER_", "HIS_", "THEIR_")
#: A run of X this long stands for a value (``AuthKey_XXXXXXXXXX``)...
_X_RUN = "X" * 8
#: ...but in a command with one of these it may be a template, or what is looked for.
_TAKES_X = frozenset("mktemp grep egrep fgrep rg sed awk perl".split())


def _words_to_fill_in(command: str) -> set[str]:
    """The words of *command* that can only stand for a value nobody gave. A bare noun
    (``ACCOUNT_ID``) is not among them: it is as often the name of a variable or a secret.

    >>> sorted(_words_to_fill_in("cp ~/AuthKey_XXXXXXXXXX.p8 k; gh api users/HER_USERNAME"))
    ['AuthKey_XXXXXXXXXX', 'HER_USERNAME']
    >>> _words_to_fill_in("d=$(mktemp /tmp/a.XXXXXXXXXX); HER_NAME=x; echo $HER_NAME HER_NAME")
    set()
    """
    command = re.sub(r"(?m)(^|\s)#.*$", r"\1", command)  # a comment runs nothing
    words = [(m.group(0), m.start(), m.end()) for m in re.finditer(r"[\w-]+", command)]
    names = {
        w
        for w, start, end in words
        if command[max(start - 1, 0) : start] in ("$", "{")
        or command[end : end + 1] == "="
    }
    takes_x = any(w in _TAKES_X for w, *_ in words)
    return {
        w
        for w, *_ in words
        if (w.startswith(_SOMEBODYS) and w.isupper() and w not in names)
        or (_X_RUN in w and not takes_x)
    }


def placeholder_hits(text: str, *, command: bool = True) -> list[str]:
    """The values still to fill in that *text* holds (``<public-url>``, ``YOUR_TOKEN``),
    sorted, each once. In a ``command``, single-quoted text is literal and not searched.
    A heredoc's marker (``<<EOF``) and a spaced redirect (``<in >out``) are not
    placeholders; a heredoc's body is searched (a config it writes can hold one), and
    so is anything the shell would read as one: an unspaced ``<in.txt>`` is flagged.
    In a ``command``, a long run of X and a word like ``HER_USERNAME`` are too.

    >>> placeholder_hits("gh secret set X --body <the token> && cat <<EOF > f")
    ['<the token>']
    >>> placeholder_hits("echo '<b>'")
    []
    >>> placeholder_hits("x --to <the account's address> --name 'Bob'")
    ["<the account's address>"]

    Quotes are read as the shell reads them (#351): an apostrophe inside ``"..."`` or
    after a backslash opens no single-quoted text, and a single-quoted span that is all
    one spaced placeholder is still one:

    >>> placeholder_hits('''git commit -m "don't" && x --to <the host> && echo 'ok' ''')
    ['<the host>']
    >>> placeholder_hits("gh secret set X --body '<the token>'")
    ['<the token>']
    """
    text = text or ""
    if not command:
        return sorted({m.group(0) for m in _PLACEHOLDER.finditer(text)})

    # an apostrophe inside <...> must not pair with a later quote and hide the span
    def keep(m: re.Match) -> str:
        swapped = m.group(0).replace("'", _APOSTROPHE_KEPT)
        return swapped if _PLACEHOLDER.fullmatch(swapped) else m.group(0)

    kept = _ANGLED.sub(keep, text)
    searched = _outside_single_quotes(kept)
    return sorted(
        {
            m.group(0).replace(_APOSTROPHE_KEPT, "'")
            for m in _PLACEHOLDER.finditer(searched)
        }
        | (_words_to_fill_in(searched) if command else set())
    )


def placeholders(plan: Plan) -> list[str]:
    """Each step whose note or command still holds a value to fill in (``<public-url>``).

    A placeholder in what the owner reads before a step means its prerequisite may not
    exist yet (a URL nobody has made): the planner gives the real value, or holds the
    step as blocked on that prerequisite. In a command, single-quoted text is literal
    and not searched.

    >>> p = Plan('p', 'd', steps=[Step('t1', 'o/r#1', 'true',
    ...     note='Callback <public-url>/auth/callback.')])
    >>> placeholders(p)
    ['t1: the note has <public-url>: give the real value, or hold the step until it exists']
    >>> p.steps[0].note = ''; p.steps[0].command = "cat <<EOF > f; echo '<b>'"
    >>> placeholders(p)
    []
    """
    found: list[str] = []
    for step in plan.steps:
        for where, hits in (
            ("note", placeholder_hits(step.note or "", command=False)),
            ("command", placeholder_hits(step.command or "")),
        ):
            if hits:
                found.append(
                    f"{step.id}: the {where} has {', '.join(hits)}: give the real "
                    "value, or hold the step until it exists"
                )
    return found


def counts(plan: Plan) -> dict[str, int]:
    """The one-line summary: steps that run unattended, need hands, wait for a yes; held items.

    >>> counts(Plan('p', 'd', steps=[Step('s1', 'o/r#1', 'npm login', interactive=True)], skipped=[{}]))
    {'runs': 0, 'hands': 1, 'decide': 0, 'skipped': 1}
    """
    return {
        "runs": sum(1 for s in plan.steps if not s.interactive),
        "hands": sum(1 for s in plan.steps if s.interactive),
        "decide": len(plan.discuss),
        "skipped": len(plan.skipped),
    }


def steps_by_issue(steps: Sequence[Step]) -> dict[str, list[Step]]:
    """Steps grouped by issue, in plan order. A step with no issue (untracked) is left out.

    >>> [k for k in steps_by_issue([Step('a', 'o/r#1', 'x'), Step('b', '', 'y')])]
    ['o/r#1']
    """
    grouped: dict[str, list[Step]] = {}
    for step in steps:
        if step.issue:
            grouped.setdefault(step.issue, []).append(step)
    return grouped


#: What :func:`split` adds to the id of a plan to name its halves.
HALF_SUFFIXES = ("auto", "terminal")


def version_of(plan: Plan) -> str:
    """Which version of its id *plan* is: ``<plan_hash>@<created>``. The hash alone does not
    tell a plan made again with the same commands, nor the date one corrected the same day.

    >>> version_of(Plan('p', '2026-12-03')).endswith('@2026-12-03')
    True
    """
    return f"{plan_hash(plan)}@{plan.created}"


def split(plan: Plan) -> tuple[Plan, Plan]:
    """The plan as two: what runs without the owner, then what needs him at the terminal.

    A step goes to the terminal plan when it is ``interactive`` or waits (``after``,
    transitively) on a step that is, so nothing unattended ever waits on a 2FA prompt.
    The unattended plan runs first: a terminal step's ``after`` on an unattended step is
    satisfied by that order and is dropped from the terminal plan, and its ``note`` says
    so. ``discuss`` and ``skipped`` stay with the unattended plan. Ids are the plan's
    with ``-auto`` and ``-terminal`` (:data:`HALF_SUFFIXES`); each half is hashed and
    approved on its own, and ``split_from`` keeps the version it was made from
    (:func:`version_of`), whatever is changed in the half afterwards.

    >>> p = Plan('p', '2026-12-03', steps=[
    ...     Step('a', 'o/r#1', 'true'), Step('b', 'o/r#2', 'npm login', interactive=True),
    ...     Step('c', 'o/r#3', 'true', after=['b']), Step('d', 'o/r#4', 'true', after=['a'])])
    >>> auto, term = split(p)
    >>> [s.id for s in auto.steps], [s.id for s in term.steps]
    (['a', 'd'], ['b', 'c'])
    >>> auto.id, term.id
    ('p-auto', 'p-terminal')
    """
    attended: set[str] = set()
    changed = True
    while changed:  # the closure of "waits on a step that needs him"
        changed = False
        for step in plan.steps:
            if step.id not in attended and (
                step.interactive or any(a in attended for a in step.after)
            ):
                attended.add(step.id)
                changed = True

    def half(suffix: str, keep: Callable[[Step], bool], **extra: Any) -> Plan:
        steps = []
        for step in plan.steps:
            if not keep(step):
                continue
            ours = [a for a in step.after if keep_ids(keep, a)]
            gone = [a for a in step.after if a not in ours]
            note = step.note
            if gone:
                note = (note + " " if note else "") + (
                    f"Runs after the unattended plan's {', '.join(gone)}."
                )
            steps.append(
                Step.from_mapping({**asdict(step), "after": ours, "note": note})
            )
        return Plan(
            id=f"{plan.id}-{suffix}",
            created=plan.created,
            steps=steps,
            made_by=plan.made_by,
            title=f"{plan.title} ({'without you' if suffix == 'auto' else 'at your terminal'})"
            if plan.title
            else "",
            split_from=version_of(plan),
            taken={
                s.issue: plan.taken[s.issue] for s in steps if s.issue in plan.taken
            },
            **extra,
        )

    by_id = {s.id: s for s in plan.steps}

    def keep_ids(keep: Callable[[Step], bool], sid: str) -> bool:
        return sid in by_id and keep(by_id[sid])

    auto = half(
        "auto",
        lambda s: s.id not in attended,
        discuss=list(plan.discuss),
        skipped=list(plan.skipped),
    )
    terminal = half("terminal", lambda s: s.id in attended)
    return auto, terminal
