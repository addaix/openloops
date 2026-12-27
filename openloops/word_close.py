"""Close one issue on the owner's own word, relayed by an assistant (voice, a chat).

The owner says "close issue 207 in my private issues, not planned" to an assistant that
cannot be at his terminal. A close is reversible (reopen), but a wrong one is easy to miss:
an obligation drops out of ``ol owed`` and nobody notices. So every guard here is in code,
not in the assistant's promise, and every close is visible afterwards.

For one issue per call, :func:`close_on_word` refuses unless all of these hold:

1. the repository is PRIVATE, nobody but the person has access to it (an organisation's
   members count; unreadable counts as shared) unless it is listed in
   ``closer.voice_shared_repos``, and its owner is a trusted one (``closer.owners``,
   :func:`openloops.closer.close_settings`);
2. the number is an open issue, not a pull request, filed under the person's own login;
3. ``expect_title`` (a few words of the title the assistant read back) is in the title,
   compared without case, punctuation or extra spaces: a misheard number fails here;
4. fewer than ``cap`` closes were made this way today (UTC), counted in a local ledger;
5. a ``manual-task`` with a ``**Verify:**`` field is closed as ``completed`` only when the
   check in it was run and passed (``not planned`` needs none). A field no command can be
   read from (prose, a list item, a heading: whatever
   :func:`~openloops.obligations.verify_like_lines` recognises), a second field, a check
   that is not known to only read and one that cannot fail, or reads comments, count as
   not passed; only a
   field that says no check is possible, or no such line at all, leaves the owner's word
   as the evidence.

The closing comment starts with a fixed line that says how the issue was closed and that
what follows is the assistant's text. That text comes after it, quoted (scrubbed of home
paths and credentials, capped, no live mention, no HTML: nothing in it can hide the line
above), then a hidden marker as the last line. An assistant writes the
comment, so it is never the owner's answer to anything: on an issue that asks for one
(:func:`asks_for_an_answer`) the fixed line says that its question was not answered, and
code that looks for the owner's answers knows the comment by :func:`is_word_close`.

The label :data:`WORD_LABEL` goes on before the close, and without it nothing is closed:
:func:`word_closes` (``ol voice-log``) finds the closes by it, for a brief that shows each
one with how to reopen it.

Seams: ``gh=`` (``(args, *, input=None) -> (status, stdout)``, the ``gh`` CLI by
default), ``settings=`` (:class:`~openloops.closer.CloseSettings`), ``ledger=`` (a JSONL
file under ``~/.local/share/openloops/``), ``run_check=``, ``now=``.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from openloops.closer import (
    MANUAL_TASK_LABEL,
    CloseSettings,
    _gh_cli,
    _label_names,
    _plain,
    _safe,
    close_settings,
    other_readers,
    read_issue,
    who,
)
from openloops.obligations import (
    TWO_COMMANDS,
    PredicateOutcome,
    default_run_check,
    names_two_commands,
    parse_verify,
    says_no_check,
    verify_like_lines,
)
from openloops.predicate_safety import write_effect
from openloops.task_body import parse_task_body
from openloops.tasks import AGENT_DECIDED_LABEL, ASK_LABELS, NEEDS_HUMAN_MARKER
from openloops.vacuous import cannot_fail

__all__ = [
    "DFLT_DAILY_CAP",
    "REASONS",
    "WORD_LABEL",
    "asks_for_an_answer",
    "close_on_word",
    "is_word_close",
    "split_ref",
    "default_ledger",
    "title_matches",
    "word_closes",
]

WORD_LABEL = "closed-by-voice"
REASONS = ("completed", "not planned")
DFLT_DAILY_CAP = 5
DFLT_COMMENT_MAX = 600
#: What one GitHub search returns at most.
MAX_FOUND = 1000
MIN_EXPECT_CHARS = 4
#: The last line of every comment written here: how a reader knows it from the owner's words.
WORD_MARKER = "<!-- openloops-word-close -->"
_MARKED = re.compile(r"<!--\s*openloops-word-close\s*-->\s*\Z")
_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}")

Gh = Callable[..., tuple[int, str]]
_REF = re.compile(
    r"(?P<repo>[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100})#(?P<n>[0-9]{1,7})"
)


def split_ref(ref: str) -> tuple[str, int]:
    """``(repo, number)`` from ``OWNER/REPO#NUMBER`` only: a URL is refused, since
    ``gh issue close <url>`` would ignore the repository it was checked against.

    >>> split_ref('me/_private#207')
    ('me/_private', 207)
    >>> split_ref('https://github.com/me/x/issues/1')
    Traceback (most recent call last):
    ...
    ValueError: not OWNER/REPO#NUMBER: 'https://github.com/me/x/issues/1'
    """
    found = _REF.fullmatch((ref or "").strip())
    if not found:
        raise ValueError(f"not OWNER/REPO#NUMBER: {ref!r}")
    return found["repo"], int(found["n"])


def default_ledger() -> Path:
    """Where closes made this way are counted: ``~/.local/share/openloops/word-closes.jsonl``."""
    return Path.home() / ".local" / "share" / "openloops" / "word-closes.jsonl"


def is_word_close(body: str | None) -> bool:
    """Whether a comment was written by a close on the owner's word: its text is the
    assistant's, so a reader of the owner's answers skips it.

    >>> is_word_close(f"Yes, option B.\\n\\n{WORD_MARKER}\\n"), is_word_close("Yes, option B.")
    (True, False)
    >>> is_word_close(f"> {WORD_MARKER}\\n\\nI meant option A."), is_word_close(None)
    (False, False)
    """
    return bool(_MARKED.search(body or ""))


#: A title or an ask that is a question or a choice; a line that hands one over; a heading
#: over a list of options.
_ASKS = re.compile(r"\?|\b(?:decide|choose|pick)\b", re.IGNORECASE)
_DECIDE = re.compile(r"\W*(?:\[[^\]]*\]\s*)?decide\b", re.IGNORECASE)
_NEEDS = re.compile(
    r"^\W*needs the (?:user|owner|human)\b", re.IGNORECASE | re.MULTILINE
)
_OPTIONS = re.compile(r"^#{1,6}\s*(?:the\s+)?options\b", re.IGNORECASE | re.MULTILINE)


def _is_a_decision(names: set[str], body: str, title: str) -> bool:
    """The plain signs: a label, a title that starts with "Decide", the marker of a filed
    question or a line that hands one over, options, a recommendation."""
    if names & {*ASK_LABELS, AGENT_DECIDED_LABEL} or _DECIDE.match(title):
        return True
    if NEEDS_HUMAN_MARKER in body and MANUAL_TASK_LABEL not in names:
        return True
    record = parse_task_body(body)
    if record.options or record.recommendation:
        return True
    return bool(_OPTIONS.search(body) or _NEEDS.search(body))


def asks_for_an_answer(
    labels: Iterable[str], body: str | None, title: str = ""
) -> bool:
    """Whether an issue waits for the owner to answer or decide something: by a label
    (:data:`~openloops.tasks.ASK_LABELS`, or ``agent-decided``, which waits for Keep or
    Veto), the marker of a filed question, a title or an ask that puts a question, or a
    body that offers options, a recommendation or a default.

    Wide on purpose, so only for what is said about a close: a wrong yes adds a sentence,
    a wrong no lets an assistant's words pass for the owner's decision. What holds work
    back is :func:`closed_unanswered`.

    >>> asks_for_an_answer(["Needs-Decision"], ""), asks_for_an_answer(["bug"], "It crashes.")
    (True, False)
    >>> asks_for_an_answer(["manual-task"], "**Ask:** pick one\\n\\n**Recommendation:** the first")
    True
    """
    body = body or ""
    if _is_a_decision({str(label).lower() for label in labels}, body, title):
        return True
    record = parse_task_body(body)
    if record.default or record.confidence:
        return True
    return bool(_ASKS.search(f"{title}\n{record.ask}"))


def closed_unanswered(row: Mapping[str, Any]) -> bool:
    """Whether an issue (GitHub's REST row) is a decision that was closed by voice, so that
    work waiting on the decision still has none. Its label taken off says it was answered.

    Only the plain signs count, since a wrong yes hides work that is free; and a manual
    task closed as completed whose Verify is a command passed it, whatever it asked.

    >>> row = {"state": "closed", "labels": [{"name": "closed-by-voice"}, {"name": "needs-decision"}]}
    >>> closed_unanswered(row), closed_unanswered({**row, "state": "open"})
    (True, False)
    >>> closed_unanswered({**row, "labels": ["closed-by-voice"], "title": "Pick up the parcel"})
    False
    """
    names = {name.lower() for name in _label_names(row)}
    if str(row.get("state", "")).lower() != "closed" or WORD_LABEL not in names:
        return False
    body = str(row.get("body") or "")
    checked = MANUAL_TASK_LABEL in names and row.get("state_reason") == "completed"
    if checked and parse_verify(body)[0]:
        return False
    return _is_a_decision(names, body, str(row.get("title") or ""))


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").casefold()
    return " ".join(re.sub(r"[^\w\s]", " ", text).split())


def title_matches(expect: str, title: str) -> bool:
    """Whether the words read back are in the title (case, punctuation, spacing ignored).

    >>> title_matches('Bosun: close #207', '[tp] Bosun -- close #207 now')
    True
    >>> title_matches('wrong issue', 'Bosun close 207')
    False
    """
    want = _norm(expect)
    return bool(want) and want in _norm(title)


def _today_count(ledger: Path, now: datetime) -> int:
    if not ledger.exists():
        return 0
    day = now.astimezone(timezone.utc).date().isoformat()
    n = 0
    for line in ledger.read_text(encoding="utf-8").splitlines():
        try:
            n += json.loads(line).get("at", "")[:10] == day
        except ValueError:
            continue
    return n


def _refuse(ref: str, reason: str) -> dict[str, Any]:
    return {"ref": ref, "action": "refused", "reason": reason}


def _is_pull_request(owner_repo: str, number: int, gh: Gh) -> bool | None:
    status, out = gh(
        ["api", f"repos/{owner_repo}/issues/{number}", "--jq", ".pull_request != null"]
    )
    return None if status != 0 else out.strip() == "true"


#: "none possible ..." in words of its own, where :func:`says_no_check` wants a separator.
_NONE_POSSIBLE = re.compile(
    r"\W*(?:none possible|no predicate|not possible)\b", re.IGNORECASE
)
#: A word that turns "none" into "not yet" or "only this": the field then asks for a check.
_CONDITION = re.compile(
    r"\b(?:but|or|until|till|yet|then|after|before|once|when|if|unless|except|use|to)\b",
    re.IGNORECASE,
)
#: Where the reason starts, after "none possible by command".
_REASON = re.compile(r"[;:.,(\u2013\u2014]|\s-\s")
#: A reason that takes it back: "none possible, but look at the page".
_TAKES_BACK = re.compile(r"\W*(?:but|until|till|yet|unless|except)\b", re.IGNORECASE)


def _holds_a_command(text: str) -> bool:
    """Whether a code span of *text* is a command with its arguments, or a script
    (``./check.sh``), not the name of a tool."""
    spans = re.findall(r"`([^`\n]*)`", text)
    return any(len(s.split()) > 1 or s.strip().startswith("./") for s in spans)


def _says_no_check(text: str) -> bool:
    """Whether a Verify field's *text* says that no check is possible, and nothing else.

    >>> _says_no_check("none possible by command: a decision"), _says_no_check("n/a")
    (True, True)
    >>> _says_no_check("none - no `gh` query sees a decision")
    True
    >>> _says_no_check("none possible from here: on the Mac, `test -f x`")
    False
    >>> _says_no_check("none possible yet"), _says_no_check("none left in the inbox")
    (False, False)
    >>> _says_no_check("")
    False
    """
    if _holds_a_command(text):
        return False
    if not _NONE_POSSIBLE.match(text):
        said = re.split(r"\.\s", text, maxsplit=1)[0]
        return says_no_check(text) and not _CONDITION.search(said)
    said, *reason = _REASON.split(text, maxsplit=1)
    taken_back = _TAKES_BACK.match(reason[0]) if reason else None
    return not (_CONDITION.search(said) or taken_back)


def _not_verified(
    body: str, *, ref: str, run_check: Callable[[str], PredicateOutcome]
) -> str:
    """Why a manual task with this *body* may not close as completed (``''``: it may).

    >>> done = lambda command: PredicateOutcome(0)
    >>> _not_verified("**Verify:** `test -f x`", ref="o/r#1", run_check=done)
    ''
    >>> _not_verified("**Verify:** none possible", ref="o/r#1", run_check=done)
    ''
    >>> _not_verified("- **Verify:** `test -f x`", ref="o/r#1", run_check=done)[:44]
    'no command can be read from its Verify field'
    """
    command, text = parse_verify(body)
    if not command:
        fields = verify_like_lines(body)
        if not fields or (len(fields) == 1 and _says_no_check(text)):
            return ""
        if names_two_commands(command, text):
            return f"{TWO_COMMANDS}, so nothing was checked"
        return (
            "no command can be read from its Verify field, so nothing was checked "
            "(when no check is possible the field says only that: `none possible - why`)"
        )
    if len(verify_like_lines(body)) > 1:
        return "it has more than one Verify field, and only the first would be checked"
    if effect := write_effect(command):
        return (
            f"its Verify check is not known to only read ({effect}), so it was not run"
        )
    if vacuity := cannot_fail(command, ref=ref):
        return f"its Verify check does not count: {vacuity.fault} ({vacuity.reason})"
    outcome = run_check(command)
    if outcome.status is None or outcome.unusable:
        return "its Verify check could not be run, so nothing was checked"
    if outcome.status != 0:
        return "its Verify check does not pass, so it is not done yet"
    return ""


def _add_label(owner_repo: str, number: int, gh: Gh) -> tuple[int, str]:
    gh(
        ["label", "create", WORD_LABEL, "-R", owner_repo, "--force"]
        + ["--color", "BFD4F2", "--description", "Closed on the owner's word, by voice"]
    )
    return gh(
        ["issue", "edit", str(number), "-R", owner_repo, "--add-label", WORD_LABEL]
    )


def _closing_comment(comment: str, *, by: str, unanswered: bool) -> str:
    """The comment of a close: what it is, then the assistant's words, then the marker.

    The words come last and quoted, with every ``<`` escaped: an opened comment, fold or
    code fence in them ends with the quote and hides nothing before it.
    """
    by = _safe(_plain(by))[:40].replace("<", "&lt;")
    fixed = (
        f"Closed on the owner's spoken word, through {by}. "
        f"What follows is {by}'s text, not the owner's:"
    )
    if unanswered:
        fixed = (
            "**Closed without an answer to its question.** Nothing here is the owner's "
            f"decision.\n\n{fixed}"
        )
    words = _safe(_plain(comment, lines=True))[:DFLT_COMMENT_MAX].replace("<", "&lt;")
    quoted = "\n".join(f"> {line}".rstrip() for line in words.split("\n"))
    return f"{fixed}\n\n{quoted}\n\n{WORD_MARKER}"


def _closed_after_all(ref: str, gh: Gh) -> bool:
    """After a close that failed: whether it worked all the same (a call that timed out may
    have). If the issue is still open, its label comes off; if its state cannot be read, the
    label stays, so that a close that did work is on the lists."""
    repo, number = ref.split("#")
    status, out = gh(["api", f"repos/{repo}/issues/{number}", "--jq", ".state"])
    if status == 0 and out.strip().lower() == "open":
        gh(["issue", "edit", number, "-R", repo, "--remove-label", WORD_LABEL])
    return status == 0 and out.strip().lower() == "closed"


def close_on_word(
    repo: str,
    number: int,
    *,
    reason: str,
    comment: str,
    expect_title: str,
    by: str = "bosun",
    cap: int = DFLT_DAILY_CAP,
    gh: Gh = _gh_cli,
    settings: CloseSettings | None = None,
    ledger: Path | None = None,
    run_check: Callable[[str], PredicateOutcome] = default_run_check,
    now: datetime | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Close issue *number* of *repo* if every guard in the module docstring holds.

    Returns ``{ref, action, reason, title, say}``: ``action`` is ``closed``, ``would-close``
    (``dry_run``) or ``refused``; ``say`` is one line to read back to the owner.
    """
    ref = f"{repo}#{number}"
    if not _REPO.fullmatch(repo or ""):
        return _refuse(ref, "repo must be OWNER/NAME")
    if not isinstance(number, int) or number < 1:
        return _refuse(ref, "number must be a positive issue number")
    if reason not in REASONS:
        return _refuse(ref, f"reason must be one of {', '.join(REASONS)}")
    if not _norm(comment):
        return _refuse(ref, "a comment is required: no issue is closed silently")
    if len(_norm(expect_title)) < MIN_EXPECT_CHARS:
        return _refuse(ref, "expect_title: give a few words of the title you read back")
    now = now or datetime.now(timezone.utc)
    ledger = ledger or default_ledger()
    done_today = _today_count(ledger, now)
    if done_today >= cap:
        return _refuse(
            ref,
            f"cap reached: {done_today} issues closed this way today (at most {cap}); "
            "close more at the terminal",
        )
    try:
        issue = read_issue(ref, gh=gh)
    except LookupError as exc:
        return _refuse(ref, str(exc))
    title = str(issue.get("title", ""))
    pr = _is_pull_request(repo, number, gh)
    if pr is None:
        return _refuse(ref, "could not tell whether it is an issue or a pull request")
    if pr:
        return _refuse(
            ref, "that number is a pull request; only issues are closed here"
        )
    if str(issue.get("state", "")).upper() != "OPEN":
        return {**_refuse(ref, "the issue is already closed"), "title": title}
    if not issue.get("private"):
        return _refuse(ref, f"{repo} is not private: close it at the terminal")
    settings = settings or close_settings()
    owners, login, _ = who(gh=gh, settings=settings)
    if repo.split("/", 1)[0] not in owners:
        return _refuse(ref, f"owner of {repo} is not a trusted one (closer.owners)")
    author = (issue.get("author") or {}).get("login", "")
    if not login or author != login:
        return _refuse(ref, f"filed by {author!r}, not by the owner's login")
    home = issue["ref"].split("#")[0]  # a moved issue: where it lives now
    others = other_readers(home, login=login, gh=gh)
    if others != 0 and home not in settings.voice_shared_repos:
        n = "an unknown number of" if others is None else others
        return _refuse(
            ref, f"{home} is shared ({n} other{'' if others == 1 else 's'} with access)"
        )
    if not title_matches(expect_title, title):
        return {
            **_refuse(
                ref, f"the title does not match what was read back: it is {title!r}"
            ),
            "title": title,
        }
    if reason == "completed" and MANUAL_TASK_LABEL in _label_names(issue):
        if why := _not_verified(
            str(issue.get("body") or ""), ref=ref, run_check=run_check
        ):
            return {
                **_refuse(
                    ref, f"{why}; close it as not planned, or finish or repair it first"
                ),
                "title": title,
            }
    unanswered = asks_for_an_answer(_label_names(issue), issue.get("body"), title)
    body = _closing_comment(comment, by=by, unanswered=unanswered)
    say = f'{"Would close" if dry_run else "Closed"} {ref} "{title}" as {reason}.'
    if unanswered:
        say += " It asks for an answer, and closing it gives none."
    if dry_run:
        return {
            "ref": ref,
            "action": "would-close",
            "reason": "",
            "title": title,
            "say": say,
        }
    # Before the close: an unlabelled one would be on no list, so nobody would see it.
    status, out = _add_label(repo, number, gh)
    if status != 0:
        return {
            **_refuse(ref, f"could not label it {WORD_LABEL}: {out.strip()[:200]}"),
            "title": title,
        }
    status, out = gh(
        ["issue", "close", str(number), "-R", repo, "--reason", reason]
        + ["--comment", body]
    )
    if status != 0 and not _closed_after_all(ref, gh):
        return {
            **_refuse(ref, f"gh refused the close: {out.strip()[:200]}"),
            "title": title,
        }
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with ledger.open("a", encoding="utf-8") as fh:
        record = {"at": now.isoformat(), "ref": ref, "reason": reason, "by": by}
        fh.write(json.dumps(record) + "\n")
    say += f" To undo: reopen it (gh issue reopen {number} -R {repo})."
    return {"ref": ref, "action": "closed", "reason": "", "title": title, "say": say}


def word_closes(
    *,
    owners: Sequence[str] = (),
    days: int = 1,
    gh: Gh = _gh_cli,
    now: datetime | None = None,
) -> list[Mapping[str, Any]]:
    """Issues closed on the owner's word in the last *days*, newest first, from GitHub
    (the label is the record, so any machine can list them).

    Each row: ``{ref, title, closedAt, url, undo, unanswered}`` (``undo``: the command that
    reopens it; ``unanswered``: it asked for an answer and got none).

    Raises ``LookupError`` rather than give a list that may lack one: when GitHub refuses,
    when there are no *owners* (the search would cover everybody's issues), and when there
    are more than one search returns.
    """
    if not owners:
        raise LookupError("no owners to search (closer.owners, or a GitHub login)")
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=days)).date().isoformat()
    args = ["search", "issues", "--label", WORD_LABEL, "--state", "closed"]
    args += ["--closed", f">={since}", "--sort", "updated"]
    for owner in owners:
        args += ["--owner", owner]
    args += ["--json", "repository,number,title,closedAt,url,labels,body"]
    args += ["--limit", str(MAX_FOUND)]
    status, out = gh(args)
    if status != 0:
        raise LookupError(f"could not search GitHub: {out.strip()[:200]}")
    found = json.loads(out or "[]")
    if len(found) >= MAX_FOUND:
        raise LookupError(f"{MAX_FOUND} or more in {days} days: ask for fewer days")
    rows = []
    for row in found:
        if str(row.get("closedAt", ""))[:10] < since:
            continue
        name = (row.get("repository") or {}).get("nameWithOwner", "")
        rows.append(
            {
                "ref": f"{name}#{row.get('number')}",
                "title": row.get("title", ""),
                "closedAt": row.get("closedAt", ""),
                "url": row.get("url", ""),
                "undo": f"gh issue reopen {row.get('number')} -R {name}",
                "unanswered": asks_for_an_answer(
                    _label_names(row), row.get("body"), row.get("title", "")
                ),
            }
        )
    return sorted(rows, key=lambda r: r["closedAt"], reverse=True)
