"""The pile: GTD's In list, kept as GitHub issues in a private repo, and its clarify step.

A capture (an Apple Shortcut, the `gh` CLI, anything that can send a request to the issues
API) is one open issue labelled ``pile`` in the owner's pile repo. This module is the one
place that reads and changes that pile, so the agent skill (``openloops-pile``), the
``ol pile-*`` commands and a voice surface (bosun) all do the same thing:

- :func:`items` / :func:`show`: what is on the pile, read-only;
- :func:`propose`: a first proposal per item, from a model-free heuristic by default
  (``proposer=`` is the seam an agent's own reading replaces);
- :func:`plan`: the steps that carry out one decision the owner said yes to (a loop, an
  idea, an issue in another repo, work handed to a session, done, dropped), ending with
  a signed comment on the pile item saying where it went. **openloops never writes to
  GitHub** (ADR-008, ADR-014): the caller runs the steps with its own tools;
- :func:`signed`: a signed progress note, for a session working on an item;
- :func:`nudge`: keep one reminder loop pending while items wait too long. It never
  acts on an item.

**Every write is signed** (:func:`signature`): the agent's name and, on private repos, a
link to its session, so an idea's development can always be traced back to who did it.
**Public destinations get no private content**: an issue filed in a public repo carries
only the text the caller wrote for it, no dictation, no pile link and no session link.

Nothing here runs on capture and nothing acts without being called: no Action, no
webhook (the owner's rule). GitHub is only read, through ``gh`` (``run_gh=``); the one
write is :func:`nudge`'s reminder loop, through openloops' own reminder runner.

>>> parse_item({"number": 7, "title": "call about zodal", "body": "call about zodal\\n\\n— pile: inbox",
...             "labels": [{"name": "pile"}, {"name": "inbox"}], "createdAt": "2026-11-20T10:00:00Z",
...             "url": "https://github.com/o/_pile/issues/7"}).hint
'inbox'
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from typing import Any

__all__ = [
    "PILE_LABEL",
    "KINDS",
    "DFLT_STALE_DAYS",
    "NUDGE_SOURCE",
    "PileItem",
    "pile_repo",
    "parse_item",
    "items",
    "working",
    "show",
    "heuristic_propose",
    "propose",
    "signature",
    "agent_identity",
    "RESULT",
    "signed",
    "plan",
    "migrate_status_plan",
    "is_own_private",
    "nudge",
]

#: The label every untriaged capture carries.
PILE_LABEL = "pile"
#: Outcome labels (created in the pile repo; see its README).
ROUTED, DROPPED, WORKING, NEEDS_OWNER = "routed", "dropped", "working", "needs-owner"
#: GitHub's native issue status for "handed to a session, still open": the same fact as
#: :data:`WORKING`, which it replaces (expand, migrate, contract: the label is still
#: written and read while readers move over).
IN_PROGRESS = "In progress"
#: What :func:`apply` can do with an item.
KINDS = ("loop", "idea", "issue", "work", "done", "drop", "ask", "repeat")
#: The hidden key ending a comment that records, on an earlier item, that the same want
#: came back (#361): ``<!-- openloops-returned {"from": <url>, "at": <iso>} -->``.
RETURNED_MARKER = "openloops-returned"
_RETURNED_LINE = re.compile(r"^<!--\s*" + RETURNED_MARKER + r"\s+(\{.*\})\s*-->$")
#: An item older than this many days makes :func:`nudge` keep a reminder pending.
DFLT_STALE_DAYS = 3.0
#: The ``source`` of the nudge loop: one per pile, found again by this.
NUDGE_SOURCE = "pile-nudge"
#: The line the capture Shortcut appends to the body: ``— pile: <hint>``.
_HINT_LINE = re.compile(r"\n*\s*[—-]+\s*pile:\s*(?P<hint>[\w.-]+)\s*$")
_DFLT_TIMEOUT = 30.0
_SAID_PREVIEW = 160


# --------------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------------


@dataclass(frozen=True)
class PileItem:
    """One capture. ``said`` is the dictation, with the Shortcut's hint line removed."""

    number: int
    title: str
    said: str
    hint: str | None
    labels: tuple[str, ...]
    created: str
    url: str
    state: str = "open"
    comments: tuple[Mapping[str, Any], ...] = field(default_factory=tuple)
    #: Where a capture made through :mod:`openloops.capture` came from (its hidden
    #: key's ``source``: typed, turn, voice, notes); ``None`` for any other item.
    source: str | None = None
    #: The board event that filed it (its hidden key's ``event``), for a phone-board
    #: capture made since #307; ``None`` otherwise.
    capture_event: str | None = None
    #: How often the same want came back as a later capture, and when it last did
    #: (:func:`returns_of`, #361): a strong priority signal a duplicate used to lose.
    returns: int = 0
    last_returned: str | None = None

    def age_days(self, now: datetime | None = None) -> float:
        """Days since the item was created, as of ``now`` (default: the present moment)."""
        now = now or datetime.now(timezone.utc)
        made = datetime.fromisoformat(self.created.replace("Z", "+00:00"))
        return max(0.0, (now - made).total_seconds() / 86400)

    def as_dict(self, *, now: datetime | None = None) -> dict[str, Any]:
        """The item as a JSON-ready dict, with ``age_days`` rounded to a tenth."""
        d = asdict(self)
        d["labels"] = list(self.labels)
        d["comments"] = [dict(c) for c in self.comments]
        d["age_days"] = round(self.age_days(now), 1)
        return d


def pile_repo(
    repo: str | None = None, *, run_gh: Callable[..., str] | None = None
) -> str:
    """The pile repo: ``repo``, else ``OPENLOOPS_PILE_REPO``, else ``<gh login>/_pile``."""
    if repo:
        return repo
    if os.environ.get("OPENLOOPS_PILE_REPO"):
        return os.environ["OPENLOOPS_PILE_REPO"]
    login = _run(run_gh, ["api", "user", "-q", ".login"]).strip()
    return f"{login}/_pile"


def returned_comment(source: str, at: str) -> str:
    """The comment that records, on an earlier item, that ``source`` asked for it again.

    >>> print(returned_comment("https://github.com/o/p/issues/9", "2026-12-10T08:00:00Z"))
    Came back on 2026-12-10: https://github.com/o/p/issues/9
    <!-- openloops-returned {"from": "https://github.com/o/p/issues/9", "at": "2026-12-10T08:00:00Z"} -->
    """
    mark = json.dumps({"from": source, "at": at})
    return f"Came back on {at[:10]}: {source}\n<!-- {RETURNED_MARKER} {mark} -->"


#: Who may record a return: GitHub's ``authorAssociation`` of the pile's owner and the
#: people it shares the repository with. An org-owned pile works too.
TRUSTED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})


def returns_of(
    comments: Iterable[Mapping[str, Any]],
    *,
    associations: Iterable[str] | None = TRUSTED_ASSOCIATIONS,
) -> tuple[int, str | None]:
    """How many comments record a return (their last line is the marker), and when the
    latest was written (the comment's own ``at``, GitHub's time; the marker's only when
    the comment has none). A repeat recorded twice (a re-run step) counts once. Only a
    comment whose ``association`` is in ``associations`` counts (``None``: any), so a
    token that may comment on the pile cannot raise an item's count.

    >>> c = {"body": returned_comment("u1", "x"), "at": "2026-12-01T00:00:00Z",
    ...      "association": "OWNER"}
    >>> returns_of([c, c, {**c, "body": returned_comment("u2", "2026-12-05T00:00:00Z"),
    ...                    "at": None}])
    (2, '2026-12-05T00:00:00Z')
    >>> returns_of([{**c, "association": "NONE"}])
    (0, None)
    """
    allowed = None if associations is None else set(associations)
    seen: dict[str, str] = {}
    for comment in comments:
        if allowed is not None and comment.get("association") not in allowed:
            continue
        lines = (comment.get("body") or "").strip().splitlines()
        found = _RETURNED_LINE.match(lines[-1].strip()) if lines else None
        if not found:
            continue
        try:
            mark = json.loads(found.group(1))
        except ValueError:
            continue
        if isinstance(mark, Mapping) and isinstance(mark.get("from"), str):
            at = comment.get("at") or mark.get("at")
            at = at if isinstance(at, str) else ""
            seen[mark["from"]] = max(seen.get(mark["from"], ""), at)
    return len(seen), (max(seen.values()) or None) if seen else None


def parse_item(raw: Mapping[str, Any]) -> PileItem:
    """A :class:`PileItem` from ``gh``'s JSON for one issue. Pure.

    The hint is the first label that is not a status label, else the body's
    ``— pile: <hint>`` line (kept by the Shortcut in case a label is dropped).

    >>> parse_item({"number": 1, "title": "t", "body": "no hint here", "labels": [],
    ...             "createdAt": "2026-11-20T10:00:00Z", "url": "u"}).hint is None
    True
    """
    labels = tuple(
        (x["name"] if isinstance(x, Mapping) else str(x))
        for x in raw.get("labels") or ()
    )
    from openloops.capture import parse_capture_marker, strip_markers

    raw_body = raw.get("body") or ""
    marks = [m for m in map(parse_capture_marker, raw_body.splitlines()) if m]
    body = strip_markers(raw_body)  # a capture's hidden key is not said
    found = _HINT_LINE.search(body)
    said = body[: found.start()].rstrip() if found else body.strip()
    status = {PILE_LABEL, ROUTED, DROPPED, WORKING, NEEDS_OWNER, "manual-task"}
    comments = tuple(
        {
            "author": (c.get("author") or {}).get("login"),
            "at": c.get("createdAt"),
            "body": c.get("body") or "",
            "association": c.get("authorAssociation"),
        }
        for c in raw.get("comments") or ()
    )
    returns, last_returned = returns_of(comments)
    hint = next((x for x in labels if x not in status), None) or (
        found.group("hint") if found else None
    )
    return PileItem(
        number=int(raw["number"]),
        title=raw.get("title") or "",
        said=said,
        hint=hint,
        labels=labels,
        created=raw.get("createdAt") or raw.get("created_at") or "",
        url=raw.get("url") or raw.get("html_url") or "",
        state=str(raw.get("state") or "open").lower(),
        comments=comments,
        source=marks[-1]["source"] if marks else None,
        capture_event=marks[-1].get("event") if marks else None,
        returns=returns,
        last_returned=last_returned,
    )


_FIELDS = "number,title,body,labels,createdAt,url,state"


#: The repository's own issue connection, not ``gh issue list --label`` (which goes
#: through the search index): a capture made seconds ago is listed at once. Measured
#: 2026-11-20: search lagged ~7 s, REST ~5 s, this connection 0 s.
_ITEMS_QUERY = """
query($owner: String!, $name: String!, $label: String!, $endCursor: String) {
  repository(owner: $owner, name: $name) {
    issues(first: 100, after: $endCursor, states: OPEN, labels: [$label],
           orderBy: {field: CREATED_AT, direction: ASC}) {
      nodes { number title body createdAt url state labels(first: 30) { nodes { name } }
              comments(last: 100) { nodes { body createdAt authorAssociation author { login } } } }
      pageInfo { hasNextPage endCursor }
    }
  }
}
"""


def _flat(row: dict[str, Any]) -> dict[str, Any]:
    """A GraphQL issue node with its ``labels`` and ``comments`` connections as lists
    (a test's fake may already give lists)."""
    for key in ("labels", "comments"):
        got = row.get(key) or []
        row[key] = (got.get("nodes") or []) if isinstance(got, Mapping) else got
    return row


def items(
    *,
    repo: str | None = None,
    label: str = PILE_LABEL,
    run_gh: Callable[..., str] | None = None,
) -> list[PileItem]:
    """The open items carrying ``label`` (default: untriaged), oldest first. Read-only.

    Each item's comments are read only to count its returns (``returns``,
    ``last_returned``); the items are listed without them, as before."""
    repo = pile_repo(repo, run_gh=run_gh)
    owner, name = repo.split("/", 1)
    out = _run(
        run_gh,
        ["api", "graphql", "--paginate", "-f", f"query={_ITEMS_QUERY}",
         "-F", f"owner={owner}", "-F", f"name={name}", "-F", f"label={label}",
         "--jq", ".data.repository.issues.nodes[]"],
    )  # fmt: skip
    rows = [json.loads(line) for line in (out or "").splitlines() if line.strip()]
    found = [replace(parse_item(r), comments=()) for r in map(_flat, rows)]
    return sorted(found, key=lambda i: (i.created, i.number))


#: Open issues of one repository in a native status. Search, because the issue
#: connection cannot filter by status; its few seconds of lag do not matter for items
#: that were handed off, not captured, moments ago.
_STATUS_QUERY = """
query($q: String!, $endCursor: String) {
  search(query: $q, type: ISSUE, first: 100, after: $endCursor) {
    nodes { ... on Issue {
      number title body createdAt url state labels(first: 30) { nodes { name } }
      comments(last: 100) { nodes { body createdAt authorAssociation author { login } } }
    } }
    pageInfo { hasNextPage endCursor }
  }
}
"""


def working(
    *, repo: str | None = None, run_gh: Callable[..., str] | None = None
) -> list[PileItem]:
    """The open items handed to a session: native status ``In progress`` or the ``working`` label.

    Either counts, so an item claimed the native way (a session's claim sets the status)
    and one handed off before the status existed are both listed, once each.
    """
    repo = pile_repo(repo, run_gh=run_gh)
    q = f'repo:{repo} is:issue is:open status:"{IN_PROGRESS}"'
    out = _run(
        run_gh,
        ["api", "graphql", "--paginate", "-f", f"query={_STATUS_QUERY}",
         "-F", f"q={q}", "--jq", ".data.search.nodes[]"],
    )  # fmt: skip
    rows = [json.loads(line) for line in (out or "").splitlines() if line.strip()]
    by_number = {i.number: i for i in items(repo=repo, label=WORKING, run_gh=run_gh)}
    for row in rows:
        if row.get("number"):
            item = replace(parse_item(_flat(row)), comments=())
            by_number.setdefault(item.number, item)
    return sorted(by_number.values(), key=lambda i: (i.created, i.number))


def show(
    number: int, *, repo: str | None = None, run_gh: Callable[..., str] | None = None
) -> PileItem:
    """One item with its comments (any state)."""
    number = int(number)
    repo = pile_repo(repo, run_gh=run_gh)
    out = _run(
        run_gh,
        ["issue", "view", str(number), "-R", repo, "--json", _FIELDS + ",comments"],
    )
    return parse_item(json.loads(out))


# --------------------------------------------------------------------------------
# Proposing (no model)
# --------------------------------------------------------------------------------

_REMIND = re.compile(r"\b(remind me|don'?t (let me )?forget|ping me)\b", re.I)
_IDEA = re.compile(r"^\s*(an? )?idea\b|\bidea:", re.I)


def heuristic_propose(item: PileItem) -> dict[str, Any]:
    """A first guess from the words alone. An agent's reading replaces it (``proposer=``).

    >>> it = parse_item({"number": 3, "title": "x", "body": "Remind me to call Ana tomorrow",
    ...                  "labels": [], "createdAt": "2026-11-20T10:00:00Z", "url": "u"})
    >>> heuristic_propose(it)["kind"]
    'loop'
    """
    text = item.said or item.title
    base = {"number": item.number, "title": item.title, "confidence": "heuristic"}
    if _REMIND.search(text):
        return {
            **base,
            "kind": "loop",
            "why": "says 'remind me'; the time is yours to read",
        }
    if _IDEA.search(text):
        return {**base, "kind": "idea", "why": "starts as an idea"}
    if item.hint and item.hint != "inbox":
        return {
            **base,
            "kind": "issue",
            "why": f"hint '{item.hint}': the pile README's routing map names the repo",
        }
    return {**base, "kind": "ask", "why": "nothing in the words places it"}


def propose(
    found: Iterable[PileItem],
    *,
    proposer: Callable[[PileItem], Mapping[str, Any]] = heuristic_propose,
) -> list[dict[str, Any]]:
    """One proposal per item. Proposals change nothing; :func:`apply` acts on a yes."""
    return [dict(proposer(item)) for item in found]


# --------------------------------------------------------------------------------
# Signing
# --------------------------------------------------------------------------------


def agent_identity(
    by: str | None = None,
    session: str | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> dict[str, str | None]:
    """Who is writing: ``by`` (an agent or session name) and ``session`` (a URL or address).

    Defaults: ``OPENLOOPS_AGENT``; then Claude Code's own variables, the Remote Control
    session (``https://claude.ai/code/<CLAUDE_CODE_BRIDGE_SESSION_ID>``) or the local
    session id (``claude-code:<CLAUDE_CODE_SESSION_ID>``). ``session="none"`` signs with
    the name alone (a surface that is not this Claude Code session, such as a connector
    started from one, passes it rather than borrow the session it inherited).

    >>> agent_identity(env={"CLAUDE_CODE_BRIDGE_SESSION_ID": "session_01X"})["session"]
    'https://claude.ai/code/session_01X'
    >>> agent_identity("bosun@tw", "none", env={"CLAUDE_CODE_SESSION_ID": "abc"})
    {'by': 'bosun@tw', 'session': None}
    """
    env = os.environ if env is None else env
    bridge = env.get("CLAUDE_CODE_BRIDGE_SESSION_ID")
    local = env.get("CLAUDE_CODE_SESSION_ID")
    if session == "none":
        session = None
    elif session is None:
        if bridge:
            session = f"https://claude.ai/code/{bridge}"
        elif local:
            session = f"claude-code:{local}"
    by = (
        by
        or env.get("OPENLOOPS_AGENT")
        or (f"claude-code {local[:8]}" if local else None)
    )
    for name, value in (("by", by), ("session", session)):
        if value and _UNSAFE.search(value):
            raise ValueError(f"{name} must be one line of plain text: {value!r}")
    return {"by": by, "session": session}


_UNSAFE = re.compile(r"[\x00-\x1f\x7f]")


def signature(by: str, session: str | None = None, *, public: bool = False) -> str:
    """The last lines of every comment an agent writes here.

    On a public repo only the name: a session link is private context.

    >>> print(signature("gtd-capture@mac", "https://claude.ai/code/session_01X"))
    <BLANKLINE>
    —
    Agent: gtd-capture@mac
    Claude-Session: https://claude.ai/code/session_01X
    >>> signature("gtd-capture@mac", "https://claude.ai/code/session_01X", public=True).splitlines()[-1]
    'Agent: gtd-capture@mac'
    """
    if not by:
        raise ValueError("an agent writing on the pile must name itself (by=, --by)")
    lines = ["", "—", f"Agent: {by}"]
    if session and not public:
        key = "Claude-Session" if session.startswith("http") else "Session"
        lines.append(f"{key}: {session}")
    return "\n".join(lines)


def is_own_private(
    repo: str, *, owner: str, run_gh: Callable[..., str] | None = None
) -> bool:
    """True only for a ``PRIVATE`` repo of ``owner`` with no outside collaborators:
    anything else is treated as public.

    Fails closed: an internal repo, another owner's private repo (a client's, shared with
    other people), a private repo of the owner that has outside collaborators, or a
    visibility or collaborator list that cannot be read all get the public treatment.
    """
    if repo.split("/")[0].lower() != owner.lower():
        return False
    try:
        if _visibility(repo, run_gh=run_gh) != "PRIVATE":
            return False
        out = _run(
            run_gh,
            ["api", f"repos/{repo}/collaborators?affiliation=outside", "--paginate"]
            + ["--jq", "length"],
        )
        return sum(int(n) for n in out.split()) == 0 if out.strip() else False
    except Exception:  # noqa: BLE001 - unreadable means not provably private
        return False


#: How many words in a row a public issue may share with the dictation it came from.
DICTATION_RUN = 8


def shared_run(text: str, source: str, *, words: int = DICTATION_RUN) -> str:
    """The first run of ``words`` words ``text`` repeats from ``source``, or ``""``.

    A public issue made from a capture gets new technical text, never the owner's words:
    case and punctuation are ignored, so a light edit of the dictation is still caught.

    >>> said = "the voice tool refused to close issue 207 for the travel client today"
    >>> shared_run("Bosun: the voice tool refused to close issue 207 for a user", said)
    'the voice tool refused to close issue 207'
    >>> shared_run("close_issue: refuse a URL positional", said)
    ''
    """

    def norm(s: str) -> list[str]:
        return re.sub(r"[^\w\s]", " ", s.casefold()).split()

    src = norm(source)
    grams = {tuple(src[i : i + words]) for i in range(len(src) - words + 1)}
    out = norm(text)
    for i in range(len(out) - words + 1):
        if tuple(out[i : i + words]) in grams:
            return " ".join(out[i : i + words])
    return ""


def _private_pile(repo: str, *, run_gh: Callable[..., str] | None) -> None:
    if not is_own_private(repo, owner=repo.split("/")[0], run_gh=run_gh):
        raise ValueError(
            f"{repo} is not a private repo: a pile carries dictation and session links,"
            " so openloops plans nothing on it"
        )


# --------------------------------------------------------------------------------
# Planning a yes (openloops never writes to GitHub: the caller carries the plan out)
# --------------------------------------------------------------------------------

#: The placeholder a plan's later steps carry for what the first step produced (an
#: issue URL, a loop id, an idea id). The caller substitutes it.
RESULT = "{result}"
#: The comment line that records a destination already made; a second plan refuses.
_ROUTED_LINE = re.compile(r"^→ (issue|loop|idea|repeat of) \S", re.M)
#: What ``of=`` may name for a repeat: a pile item (``N`` or ``#N``) or a loop id.
_PILE_REF = re.compile(r"^#?(\d+)$")
_LOOP_ID = re.compile(r"^loop-[0-9]{8}-[0-9a-f]+$")
#: GitHub's REST spelling of each ``gh issue close --reason`` value.
_REST_REASON = {"completed": "completed", "not planned": "not_planned"}


def signed(
    text: str,
    *,
    by: str | None = None,
    session: str | None = None,
    to_repo: str | None = None,
    run_gh: Callable[..., str] | None = None,
) -> dict[str, Any]:
    """``text`` with the writer's signature, for a comment on ``to_repo`` (default: the pile).

    The session link is kept only when ``to_repo`` is a private repo of the pile's owner;
    anywhere else (public, internal, a client's, unreadable) the name alone.
    """
    who = agent_identity(by, session)
    pile = pile_repo(None, run_gh=run_gh)
    target = to_repo or pile
    private = is_own_private(target, owner=pile.split("/")[0], run_gh=run_gh)
    body = (
        text.rstrip()
        + "\n"
        + signature(who["by"] or "", who["session"], public=not private)
    )
    return {"body": body, "to_repo": target, "public": not private, **who}


def plan(
    number: int,
    kind: str,
    *,
    reading: str | None = None,
    by: str | None = None,
    session: str | None = None,
    title: str | None = None,
    when: str | None = None,
    reveal: bool = False,
    place: str | None = None,
    target_repo: str | None = None,
    issue_body: str | None = None,
    tags: str | None = None,
    reason: str | None = None,
    force: bool = False,
    of: str | None = None,
    repo: str | None = None,
    run_gh: Callable[..., str] | None = None,
    method: Any = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """The steps that carry out one decision the owner said yes to, as data. Changes nothing.

    openloops never writes to GitHub (ADR-008, ADR-014): the caller runs the steps in
    order, with its own tools (``gh`` in a Claude Code session, the connector's comment
    and create tools on a voice surface), substituting :data:`RESULT` in later steps
    with what the first step produced. ``reading`` is the agent's interpretation, and
    opens the signed comment. Per ``kind``:

    - ``loop``: ``remind`` (``ol remind``; source = the item's URL), then close as routed;
      ``title`` is required with ``reveal`` (the push crosses a public relay);
    - ``idea``: ``idea`` (``ideadump add`` with the dictation verbatim), then close as routed;
    - ``issue``: ``create_issue`` in ``target_repo`` (``title`` + ``issue_body``
      required); anything but a private repo of the pile's owner gets that text only,
      no pile link and no session link;
    - ``work``: hand-off to a session; labelled ``working``, its native status set to
      ``In progress`` (the labels step's ``status``), and left open; the session
      posts :func:`signed` notes and finishes with ``done``;
    - ``done``: close as routed, ``reason`` = the evidence;
    - ``drop``: close as not planned, ``reason`` required (never silent);
    - ``ask``: stays on the pile, labelled ``needs-owner``, ``reason`` = the question;
    - ``repeat``: the same want as an earlier item or loop, ``of`` = that pile item
      (``N`` or ``#N``) or loop id. The earlier one records the return (a marked
      ``comment`` on the item, counted by :func:`returns_of`; or a ``loop_returned``
      step, ``ol loop-returned``, for a loop), then this one closes as not planned (#361).

    A destination already recorded on the item (a ``→ issue/loop/idea`` line from an
    earlier, half-run plan) refuses a second one unless ``force``: finish that plan's
    remaining steps instead. The pile itself must be a private repo of its owner.

    Step ops: ``remind``, ``idea``, ``create_issue``, ``comment``, ``loop_returned``,
    ``labels``, ``close``
    (``reason`` in ``gh``'s spelling, ``rest_reason`` in the REST API's). A ``labels``
    step may carry ``status``, the native issue status to set as well; a caller that
    cannot set one (no tool for it, a repository without statuses) skips it.
    """
    number = int(number)
    if kind not in KINDS:
        raise ValueError(f"unknown kind {kind!r}; expected one of {KINDS}")
    if not reading or not reading.strip():
        raise ValueError(
            "say how you read the item (reading=): the comment starts with it"
        )
    who = agent_identity(by, session)
    if not who["by"]:
        raise ValueError("an agent writing on the pile must name itself (by=, --by)")
    repo = pile_repo(repo, run_gh=run_gh)
    _private_pile(repo, run_gh=run_gh)
    owner = repo.split("/")[0]
    item = show(number, repo=repo, run_gh=run_gh)
    if item.state != "open":
        raise ValueError(f"{repo}#{number} is {item.state}: nothing to do")
    if kind in ("loop", "idea", "issue", "repeat") and not force:
        for c in item.comments:
            if _ROUTED_LINE.search(c.get("body") or "") and "Agent:" in (
                c.get("body") or ""
            ):
                raise ValueError(
                    f"{repo}#{number} already records a destination; finish that plan's"
                    " steps (labels, close) instead, or pass force=True"
                )

    first: dict[str, Any] | None = None
    close: str | None = "completed"
    add, remove = [ROUTED], [PILE_LABEL, NEEDS_OWNER, WORKING]
    went = f"→ {RESULT}"
    if kind == "loop":
        if reveal and not title:
            raise ValueError(
                "kind=loop with reveal needs title=: a short label, not the dictation"
            )
        first = {"op": "remind", "title": title or item.title, "when": when,
                 "reveal": reveal, "source": item.url}  # fmt: skip
        if place:
            from openloops.method import check_place, default_method

            first["place"] = check_place(method or default_method(), place)
        went = f"→ loop {RESULT}"
    elif kind == "idea":
        first = {"op": "idea", "words": item.said or item.title, "title": title,
                 "summary": reading.strip(), "tags": tags, "source": item.url}  # fmt: skip
        went = f"→ idea {RESULT}"
    elif kind == "issue":
        if not (target_repo and title and issue_body):
            raise ValueError("kind=issue needs target_repo, title and issue_body")
        public = not is_own_private(target_repo, owner=owner, run_gh=run_gh)
        if public:
            from openloops.egress import CredentialFound, scrub

            said = f"{item.title}\n{item.said}"
            repeated = shared_run(f"{title}\n{issue_body}", said)
            if repeated:
                raise ValueError(
                    f"{target_repo} is public (or shared): its issue gets new technical "
                    f"text, never the dictation; this repeats {repeated!r}. Put the "
                    "owner's context in a private tracker and link it from the pile"
                )
            try:
                title, issue_body = scrub(title), scrub(issue_body)
            except (CredentialFound, AssertionError) as exc:
                raise ValueError(
                    f"{target_repo} is public: the issue text held a credential or a "
                    "home path that could not be rewritten"
                ) from exc
        body = (
            issue_body.rstrip()
            + "\n"
            + signature(who["by"], who["session"], public=public)
        )
        if not public:
            body += f"\nFrom the pile: {item.url}"
        first = {"op": "create_issue", "repo": target_repo, "title": title,
                 "body": body, "public": public}  # fmt: skip
        went = f"→ issue {RESULT}" + (
            " (public: technical text only)" if public else ""
        )
    elif kind == "repeat":
        target = (of or "").strip()
        if not target:
            raise ValueError(
                "kind=repeat needs of=: the earlier pile item (N or #N) or loop id"
            )
        at = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
        if pile_ref := _PILE_REF.match(target):
            earlier = int(pile_ref.group(1))
            if earlier == number:
                raise ValueError(f"{repo}#{number} cannot be a repeat of itself")
            original = show(earlier, repo=repo, run_gh=run_gh)
            if original.state != "open":
                went_to = [
                    m.group(0)
                    for c in original.comments
                    for m in [re.search(r"^→ .*$", c.get("body") or "", re.M)]
                    if m
                ]
                raise ValueError(
                    f"{repo}#{earlier} is {original.state}"
                    + (f" ({went_to[-1]})" if went_to else "")
                    + ": a return recorded there is never listed. Name where it went "
                    "(the loop id, with of=) or plan this item on its own"
                )
            first = {"op": "comment", "repo": repo, "number": earlier,
                     "body": returned_comment(item.url, at)}  # fmt: skip
            went = f"→ repeat of {original.url}"
        elif _LOOP_ID.match(target):
            first = {"op": "loop_returned", "loop": target, "source": item.url,
                     "by": who["by"]}  # fmt: skip
            went = f"→ repeat of loop {target}"
        else:
            raise ValueError(
                f"of={target!r} is neither a pile item (N or #N) nor a loop id "
                "(loop-YYYYMMDD-hex)"
            )
        close = "not planned"
    elif kind in ("work", "done", "drop", "ask") and not reason:
        need = {"work": "who takes it, and how they report", "done": "the evidence",
                "drop": "why: a drop is never silent", "ask": "the question"}[kind]  # fmt: skip
        raise ValueError(f"kind={kind} needs reason=: {need}")
    if kind == "work":
        went, close, add = f"→ handed off: {reason}", None, [WORKING]
        remove = [PILE_LABEL, NEEDS_OWNER]
    elif kind == "done":
        went = f"→ done: {reason}"
    elif kind == "drop":
        went, close, add = f"→ dropped: {reason}", "not planned", [DROPPED]
    elif kind == "ask":
        went, close, add, remove = (
            f"→ question for the owner: {reason}",
            None,
            [NEEDS_OWNER],
            [],
        )

    note = f"{reading.strip()}\n\n{went}\n" + signature(who["by"], who["session"])
    steps: list[dict[str, Any]] = [first] if first else []
    steps.append({"op": "comment", "repo": repo, "number": number, "body": note})
    labels = {"op": "labels", "repo": repo, "number": number, "add": add,
              "remove": [x for x in remove if x in item.labels]}  # fmt: skip
    if kind == "work":
        labels["status"] = IN_PROGRESS
    steps.append(labels)
    if close:
        steps.append({"op": "close", "repo": repo, "number": number, "reason": close,
                      "rest_reason": _REST_REASON[close]})  # fmt: skip
    return {"repo": repo, "number": number, "kind": kind, "item": item.url,
            "steps": steps, **who}  # fmt: skip


def migrate_status_plan(
    *, repo: str | None = None, run_gh: Callable[..., str] | None = None
) -> dict[str, Any]:
    """The steps that give items handed off before the native status the status too. Changes nothing.

    The migrate step of expand, migrate, contract (#95): an open item carrying the
    :data:`WORKING` label but not the native status :data:`IN_PROGRESS` gets one
    ``labels`` step that adds and removes no label and sets that status, in the shape
    :func:`plan` already uses, so the caller runs it as it runs any other (a repository
    without statuses is skipped by the caller, as there). Nothing is removed: the label
    stays until the contract step. Items already in the status are counted, not planned,
    so running it again once the steps ran plans nothing.

    Returns ``{repo, kind: "migrate-status", labelled, already, steps}``.
    """
    repo = pile_repo(repo, run_gh=run_gh)
    _private_pile(repo, run_gh=run_gh)
    labelled = items(repo=repo, label=WORKING, run_gh=run_gh)
    have = _numbers_in_status(repo, run_gh=run_gh)
    steps = [
        {"op": "labels", "repo": repo, "number": i.number, "add": [], "remove": [],
         "status": IN_PROGRESS}
        for i in labelled
        if i.number not in have
    ]  # fmt: skip
    return {"repo": repo, "kind": "migrate-status", "labelled": len(labelled),
            "already": len(labelled) - len(steps), "steps": steps}  # fmt: skip


def _numbers_in_status(
    repo: str, *, run_gh: Callable[..., str] | None = None
) -> set[int]:
    """The numbers of the open items of ``repo`` whose native status is :data:`IN_PROGRESS`."""
    q = f'repo:{repo} is:issue is:open status:"{IN_PROGRESS}"'
    out = _run(
        run_gh,
        ["api", "graphql", "--paginate", "-f", f"query={_STATUS_QUERY}",
         "-F", f"q={q}", "--jq", ".data.search.nodes[]"],
    )  # fmt: skip
    rows = [json.loads(line) for line in (out or "").splitlines() if line.strip()]
    return {int(r["number"]) for r in rows if r.get("number")}


# --------------------------------------------------------------------------------
# Nudging (never acting)
# --------------------------------------------------------------------------------

#: At most one nudge is made in this window, whatever happened to the last one.
NUDGE_EVERY_HOURS = 24.0


def nudge(
    *,
    stale_days: float = DFLT_STALE_DAYS,
    at: str = "09:00",
    repo: str | None = None,
    run_gh: Callable[..., str] | None = None,
    loops_api: Any = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Keep one reminder coming while any pile item waits longer than ``stale_days``.

    Idempotent; run it from a timer. An item counts while it is on the pile (``pile``)
    or handed to a session (:func:`working`): a session that died leaves it there. When
    something is stale, no nudge is still to come, and none was made in the last
    :data:`NUDGE_EVERY_HOURS`, it closes the nudges that already fired and makes one loop
    (source ``pile-nudge``) for the next ``at`` in the owner's zone. The push says only the
    count and the oldest age (it crosses a public relay). When nothing is stale, every
    open nudge is withdrawn. It never touches a pile item.
    """
    from openloops import tools as _tools  # imported on use: tools imports this module

    api = loops_api or _tools
    now = now or datetime.now(timezone.utc)
    found = list(
        {
            i.number: i
            for i in items(repo=repo, run_gh=run_gh) + working(repo=repo, run_gh=run_gh)
        }.values()
    )  # an item both on the pile and in progress counts once
    stale = [i for i in found if i.age_days(now) >= stale_days]
    every = [
        lp
        for lp in api.loops(state="all")["loops"]
        if (lp.get("source") or {}).get("ref") == NUDGE_SOURCE
    ]
    still_open = [lp for lp in every if lp.get("state") not in _CLOSED]
    to_come = [
        lp
        for lp in still_open
        if lp.get("state") == "submitted" and _after(lp.get("remind_at"), now)
    ]
    recent = [
        lp for lp in every if _within(lp.get("created"), now, hours=NUDGE_EVERY_HOURS)
    ]
    report: dict[str, Any] = {
        "count": len(found),
        "stale": len(stale),
        "oldest_days": round(max((i.age_days(now) for i in found), default=0.0), 1),
        "made": None,
        "closed": [],
    }

    def close_all(rows, note):
        for lp in rows:
            api.done(lp["id"], note=note, only_source=NUDGE_SOURCE)
            report["closed"].append(lp["id"])

    if not stale:
        close_all(still_open, "pile no longer stale")
        return report
    if to_come or recent:
        return report
    close_all(still_open, "superseded by the next nudge")
    title = f"Pile: {len(found)} waiting, oldest {report['oldest_days']:.0f}d"
    made = api.remind(title, when=at, reveal=True, source=NUDGE_SOURCE, daily_cap=1)
    report["made"] = made.get("id")
    report["echo"] = made.get("echo")
    return report


_CLOSED = frozenset({"completed", "failed", "canceled", "rejected"})


def _when(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _after(value: str | None, now: datetime) -> bool:
    when = _when(value)
    return when is not None and when > now


def _within(value: str | None, now: datetime, *, hours: float) -> bool:
    when = _when(value)
    return when is not None and (now - when).total_seconds() < hours * 3600


# --------------------------------------------------------------------------------
# The outside world, each behind one seam
# --------------------------------------------------------------------------------


def _run(run_gh: Callable[..., str] | None, args: Sequence[str]) -> str:
    if run_gh is None:
        from openloops.obligations import _gh as run_gh  # the package's one gh runner
    return run_gh(list(args), timeout=_DFLT_TIMEOUT)


def _visibility(repo: str, *, run_gh: Callable[..., str] | None = None) -> str:
    out = _run(
        run_gh, ["repo", "view", repo, "--json", "visibility", "-q", ".visibility"]
    )
    return out.strip().upper()
