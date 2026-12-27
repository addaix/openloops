"""One manual-task issue, from its number to a reviewed run plan, with no agent in between.

ADR-018 amendment (2026-12-04). The ``openloops-runbook`` skill plans many issues at once
and rewrites their commands; for **one** issue whose body already carries the command, an
agent in between costs the owner more attention than it saves. ``ol runbook-issue REF``
does the planner's mechanical part in code and keeps the parts that matter:

- **still needed?** the issue must be open, a ``manual-task``, filed by the owner's own
  login, and waiting on no open issue; and every step's check is the issue's own
  ``**Verify:**`` line, so a task that is already done runs nothing;
- **safe?** the deterministic floor (:func:`openloops.command_risk.risk_floor`), then the
  independent reviewer (the shipped ``openloops-risk-reviewer`` agent, run as
  ``claude -p``), which can only raise a level; a weak check means the issue is not closed;
- **run, watched**: the plan is shown, the owner's one yes approves it at its hash, and
  :mod:`openloops.runbook_run` runs it at his terminal;
- **done?** the Verify line is run again, and :mod:`openloops.closer` closes the issue only
  when it passes.

Pure: :func:`plan_from_issue`, :func:`apply_review`, :func:`review_prompt`,
:func:`parse_review`. I/O: :func:`gather_facts`, :func:`claude_reviewer`. Imported by
nothing in the core; ``tools.runbook_issue`` loads it lazily. :func:`claude_reviewer` is
the one place openloops asks a model, and only when the owner runs this command.
"""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
import shlex
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timezone
from importlib import resources
from typing import Any

from openloops.base import record_lines
from openloops.command_syntax import SKIP_PROGRAMS, command_help, help_text, scripts_in
from openloops.command_risk import combine, interactive_reasons, risk_floor
from openloops.issue_now import digest_of
from openloops.obligations import (
    HAND_STEP,
    TWO_COMMANDS,
    command_blocks,
    done_by_hand,
    names_two_commands,
    parse_verify,
)
from openloops.runbook import Plan, Step, normal_ref, parse_ref
from openloops.stakes import no_undo

__all__ = [
    "plan_id",
    "plan_from_issue",
    "batch_id",
    "merge_plans",
    "gather_facts",
    "review_prompt",
    "parse_review",
    "apply_review",
    "claude_reviewer",
    "DFLT_REVIEW_MODEL",
    "DFLT_REVIEW_TIMEOUT",
    "newer_commands",
    "trusted_newer_command",
    "trusted_newer_verify",
    "read_stale_verifies",
    "read_stale_commands",
    "comment_bodies",
    "comments_since_edit",
    "foreign_editors",
    "foreign_edit_refusal",
    "issue_history",
]

#: The reviewer runs on the strongest tier (the agent definition says ``model: opus``).
DFLT_REVIEW_MODEL = "opus"
#: Seconds the reviewer may take before the plan is refused for want of a review.
DFLT_REVIEW_TIMEOUT = 300
#: The review timeout is allowed again for each this many steps of one plan.
DFLT_REVIEW_STEPS_PER_TIMEOUT = 12
#: A step's working directory when the issue's block sets its own with ``cd``.
DFLT_CWD = "~"

#: ``reviewer(plan, facts) -> [{id, level, changes, where, undo, reasons, weak_check}]``.
Reviewer = Callable[[Plan, Mapping[str, Sequence[str]]], list[dict[str, Any]]]


def plan_id(ref: str) -> str:
    """The plan id for an issue: one plan per issue, replaced when planned again.

    >>> plan_id('thorwhalen/_private-issues#202')
    'issue-thorwhalen-_private-issues-202'
    """
    owner, repo, number = parse_ref(ref)
    return re.sub(r"[^\w.-]", "-", f"issue-{owner}-{repo}-{number}")


def batch_id(refs: Sequence[str], also: Sequence[str] = ()) -> str:
    """The plan id of a batch: the same set of issues is the same batch, in any order.

    >>> batch_id(['o/r#2', 'o/r#1']) == batch_id(['o/r#1', 'o/r#2'])
    True
    >>> batch_id(['o/r#1']).startswith('batch-')
    True
    >>> batch_id(['o/r#1'], ['rm x']) != batch_id(['o/r#1'])
    True
    """
    key = "\n".join(sorted(normal_ref(r) for r in refs) + ["", *sorted(also)])
    return "batch-" + hashlib.sha1(key.encode()).hexdigest()[:10]  # noqa: S324 - a name


def untracked_step(step_id: str, command: str) -> Step:
    """A step for a command that belongs to no issue: nothing to check, nothing to close.

    >>> s = untracked_step('u1', 'agent-trash empty'); (s.issue, s.close, s.check)
    ('', False, None)
    """
    floor, reasons = risk_floor(command)
    return Step(
        id=step_id,
        issue="",
        command=command,
        cwd=DFLT_CWD,
        close=False,
        interactive=bool(interactive_reasons(command)),
        level=floor,
        reasons=list(reasons),
    )


def merge_plans(
    plans: Sequence[Plan],
    *,
    also: Sequence[str] = (),
    in_order: bool = False,
    plan_id_: str | None = None,
    made_by: str = "ol runbook-issue (batch)",
    now: datetime | None = None,
) -> Plan:
    """One plan from several one-issue plans, run one after another. Pure.

    Issues whose steps need the owner's hands (a login, a one-time code) come last, so the
    unattended ones are done before he is asked; within each group they are sorted by
    reference, so the same set of issues is the same plan (and hash) in any order. Each
    issue's steps keep their own order and ``after`` links (renamed ``i1.s1``, ``i1.s2``,
    ``i2.s1`` ...) and never wait on another issue's, so one failed issue holds only
    itself. Each issue keeps its own ``close`` step: the batch closes what passes. ``also``
    are commands that belong to no issue: each is an untracked step (``u1``, ``u2`` ...,
    ``issue=""``, never closing anything) after the issues' steps, with its own risk floor.
    ``in_order`` keeps the plans in the order given.

    >>> a = plan_from_issue({'ref': 'o/r#1', 'title': 'A', 'body': '**Verify:** `true`\\n```bash\\nnpm publish\\n```'})
    >>> b = plan_from_issue({'ref': 'o/r#2', 'title': 'B', 'body': '**Verify:** `true`\\n```bash\\ntouch x\\n```'})
    >>> m = merge_plans([a, b])
    >>> [(s.id, s.issue) for s in m.steps]
    [('i1.s1', 'o/r#2'), ('i2.s1', 'o/r#1')]
    >>> merge_plans([b, a]).steps == m.steps
    True
    >>> [(s.id, s.issue, s.close) for s in merge_plans([b], also=['ls']).steps[-1:]]
    [('u1', '', False)]
    """
    if not plans:
        raise ValueError("a batch needs at least one plan")
    # By hands, then by issue: the same set of issues is the same plan, in any order given.
    ordered = (
        plans
        if in_order
        else sorted(
            plans,
            key=lambda p: (
                any(s.interactive for s in p.steps),
                normal_ref(p.steps[0].issue),
            ),
        )
    )
    loose = [untracked_step(f"u{n}", command) for n, command in enumerate(also, 1)]
    steps: list[Step] = []
    for k, plan in enumerate(ordered, 1):
        # The commands that need nobody go before the first issue that needs his hands.
        if any(s.interactive for s in plan.steps) and loose:
            steps += [s for s in loose if not s.interactive]
            loose = [s for s in loose if s.interactive]
        rename = {s.id: f"i{k}.{s.id}" for s in plan.steps}
        steps += [
            replace(s, id=rename[s.id], after=[rename[a] for a in s.after])
            for s in plan.steps
        ]
    steps += loose
    refs = [p.steps[0].issue for p in plans]
    stamp = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    return Plan(
        id=plan_id_ or batch_id(refs, also),
        created=stamp,
        steps=steps,
        made_by=made_by,
        title=f"batch of {len(plans)} manual tasks: "
        + ", ".join(p.steps[0].issue for p in ordered)
        + (f" and {len(also)} more command(s)" if also else ""),
        taken={issue: digest for p in ordered for issue, digest in p.taken.items()},
    )


def newer_commands(body: str, comments: Sequence[str]) -> list[str]:
    r"""Each shell block a comment gives that the body does not, oldest first.

    A plan runs the body's blocks only. An agent that refreshed the ask in a comment (a
    corrected command, a new Verify) left the body stale: running it would run the old
    command. Whitespace is ignored when comparing.

    >>> body = "```bash\nnpm trust github x\n```"
    >>> newer_commands(body, ["Fixed:\n```bash\nnpm publish && npm trust github x\n```"])
    ['npm publish && npm trust github x']
    >>> newer_commands(body, ["Same:\n```bash\nnpm  trust github x\n```", "no code"])
    []
    """

    def norm(code: str) -> str:
        return " ".join(code.split())

    known = {norm(b) for b in command_blocks(body)}
    out: list[str] = []
    for comment in comments:
        out.extend(b for b in command_blocks(comment) if norm(b) not in known)
    return out


def trusted_newer_command(issue: Mapping[str, Any], login: str) -> str | None:
    r"""The newest shell block that a comment of *login* alone gives and the body does not,
    or ``None`` (#276). Same provenance rule as a plan: a comment another account wrote or
    edited is theirs, never shown; only comments posted after the body's last edit count.

    >>> node = {'body': '```bash\nold\n```', 'createdAt': '2026-01-01T00:00:00Z',
    ...   'comments': {'nodes': [{'createdAt': '2026-01-02T00:00:00Z', 'author': {'login': 'me'},
    ...     'body': '```bash\nnew\n```', 'userContentEdits': {'totalCount': 0, 'nodes': []}}]}}
    >>> trusted_newer_command(node, 'me'), trusted_newer_command(node, 'someone')
    ('new', None)
    """
    comments = comments_since_edit("o/r#1", history=issue)
    mine = [c["body"] for c in comments if {c["author"], *c["editors"]} <= {login}]
    newer = newer_commands(issue.get("body") or "", mine)
    return newer[-1] if newer else None


def _asked_check(body: str) -> str:
    """The check a text asks for: its Verify command, or the whole field when it has two
    (no reader runs it, but a correction written that way still corrects)."""
    command, text = parse_verify(body)
    return command or (text if names_two_commands(command, text) else "")


def trusted_newer_verify(issue: Mapping[str, Any], login: str) -> str | None:
    r"""The newest ``**Verify:**`` predicate that a comment of *login* alone gives and the
    body does not, or ``None`` (#276): the same provenance rule as
    :func:`trusted_newer_command`. Whitespace is ignored when comparing.

    >>> node = {'body': '**Verify:** `test -f old`', 'createdAt': '2026-01-01T00:00:00Z',
    ...   'comments': {'nodes': [{'createdAt': '2026-01-02T00:00:00Z', 'author': {'login': 'me'},
    ...     'body': 'Now:\n**Verify:** `test -f new`', 'userContentEdits': {'totalCount': 0, 'nodes': []}}]}}
    >>> trusted_newer_verify(node, 'me'), trusted_newer_verify(node, 'someone')
    ('test -f new', None)
    """
    comments = comments_since_edit("o/r#1", history=issue)
    known = " ".join(_asked_check(issue.get("body") or "").split())
    newer = [
        predicate
        for c in comments
        if {c["author"], *c["editors"]} <= {login}
        if (predicate := _asked_check(c["body"]))
        and " ".join(predicate.split()) != known
    ]
    return newer[-1] if newer else None


_STALE_QUERY = """
query($q: String!, $endCursor: String) {
  search(query: $q, type: ISSUE, first: 50, after: $endCursor) {
    nodes { ... on Issue {
      number body createdAt lastEditedAt repository { nameWithOwner }
      comments(last: 30) { nodes { createdAt body author { login }
        userContentEdits(last: 20) { totalCount nodes { editor { login } } } } }
    } }
    pageInfo { hasNextPage endCursor }
  }
}
"""


def read_stale_commands(
    owners: Sequence[str],
    *,
    login: str,
    label: str = "manual-task",
    run_gh: Callable[..., str] | None = None,
) -> dict[str, str]:
    """``{"owner/repo#N" (lower case): the current command}`` for each open *label* issue
    of *owners* whose command was corrected in a comment by *login* alone (one GraphQL
    search per owner). Raises ``LookupError`` with no login or when no owner could be read."""
    return _read_stale(trusted_newer_command, owners, login, label, run_gh)


def read_stale_verifies(
    owners: Sequence[str],
    *,
    login: str,
    label: str = "manual-task",
    run_gh: Callable[..., str] | None = None,
) -> dict[str, str]:
    """As :func:`read_stale_commands`, for the ``**Verify:**`` predicate."""
    return _read_stale(trusted_newer_verify, owners, login, label, run_gh)


def _read_stale(
    pick: Callable[[Mapping[str, Any], str], str | None],
    owners: Sequence[str],
    login: str,
    label: str,
    run_gh: Callable[..., str] | None,
) -> dict[str, str]:
    from openloops.obligations import GhUnavailable, _gh

    if not login:
        raise LookupError(
            "no GitHub login: a command is trusted only from your own comments"
        )
    run = run_gh or (lambda args, timeout: _gh(args, timeout=timeout))
    found: dict[str, str] = {}
    read_any, errors = False, []
    for owner in owners:
        q = f'user:{owner} is:issue is:open label:"{label}"'
        try:
            out = run(
                ["api", "graphql", "--paginate", "-f", f"query={_STALE_QUERY}",
                 "-F", f"q={q}", "--jq", ".data.search.nodes[]"],
                timeout=120.0,
            )  # fmt: skip
        except GhUnavailable as error:
            errors.append(f"{owner}: {error}")
            continue
        read_any = True
        for line in record_lines(out):
            try:
                node = json.loads(line)
                ref = f"{node['repository']['nameWithOwner']}#{node['number']}".lower()
            except (ValueError, KeyError, TypeError):
                continue
            if value := pick(node, login):
                found[ref] = value
    if not read_any and errors:
        raise LookupError("; ".join(errors))
    return found


#: The issue's body, its author, its creation and last body edit, who edited the body (the
#: newest 100 edits), and its comments with their authors and editors (the newest 100).
_COMMENTS_QUERY = (
    "query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){issue(number:$n)"
    "{body createdAt lastEditedAt author{login}"
    " userContentEdits(last:100){totalCount nodes{editor{login}}}"
    " comments(last:100){nodes{createdAt lastEditedAt body author{login}"
    " userContentEdits(last:20){totalCount nodes{editor{login}}}}}}}}"
)


def issue_history(
    ref: str, *, gh: Callable[..., tuple[int, str]] | None = None
) -> dict[str, Any]:
    """Issue *ref*'s body edits and comments, as GitHub's GraphQL gives them (one read).

    :func:`comment_bodies` and :func:`foreign_editors` take it, so a plan reads it once.
    """
    from openloops.closer import _gh_cli

    owner, repo, number = parse_ref(ref)
    status, out = (gh or _gh_cli)(
        [
            "api",
            "graphql",
            "-f",
            f"query={_COMMENTS_QUERY}",
            "-F",
            f"o={owner}",
            "-F",
            f"r={repo}",
            "-F",
            f"n={number}",
            "--jq",
            ".data.repository.issue",
        ]
    )
    if status != 0:
        raise LookupError(f"{ref}: could not read its comments ({out.strip()[:120]})")
    try:
        issue = json.loads(out)
    except ValueError as exc:
        raise LookupError(f"{ref}: could not read its comments ({exc})") from exc
    if not isinstance(issue, dict):
        raise LookupError(f"{ref}: could not read its comments (no issue)")
    return issue


def comment_bodies(
    ref: str,
    *,
    gh: Callable[..., tuple[int, str]] | None = None,
    history: Mapping[str, Any] | None = None,
) -> list[str]:
    """The comments of issue *ref* posted after its body was last edited, oldest first.

    Read only to find shell blocks in them (:func:`newer_commands`). A comment older than
    the body's last edit was already folded into it, or superseded by it. ``history``
    (:func:`issue_history`) saves the read when the caller already has it.
    """
    return [c["body"] for c in comments_since_edit(ref, gh=gh, history=history)]


def _editors(edits: Any) -> list[str]:
    """The logins in a ``userContentEdits`` block (``[]`` when it names none)."""
    if not isinstance(edits, Mapping):
        return ["(unread)"]  # an edit list GitHub did not give is not "no edits"
    nodes = edits.get("nodes") or []
    who = {((n or {}).get("editor") or {}).get("login") or "ghost" for n in nodes}
    if int(edits.get("totalCount") or 0) > len(nodes):
        who.add("(unread)")
    return sorted(who)


def comments_since_edit(
    ref: str,
    *,
    gh: Callable[..., tuple[int, str]] | None = None,
    history: Mapping[str, Any] | None = None,
) -> list[dict[str, str]]:
    """:func:`comment_bodies` with each comment's author and the others who edited it:
    ``[{body, author, editors}]``, oldest first; a deleted account is ``"ghost"``. An edit
    list that could not be read whole reads ``["(unread)"]`` among the editors."""
    issue = history if history is not None else issue_history(ref, gh=gh)
    since = issue.get("lastEditedAt") or issue.get("createdAt") or ""
    nodes = (issue.get("comments") or {}).get("nodes") or []
    return [
        {
            "body": c.get("body") or "",
            "author": (c.get("author") or {}).get("login") or "ghost",
            "editors": _editors(c["userContentEdits"])
            if "userContentEdits" in c
            else [],
        }
        for c in nodes
        if (c.get("createdAt") or "") > since
    ]


def foreign_editors(history: Mapping[str, Any], login: str) -> list[str]:
    """Who, other than *login*, edited the issue's body: its text is then not only the
    person's own, and a command in it is not theirs to run from a plan (#189).

    Anyone with write access to a repository (an organisation member, an outside
    collaborator) can edit a body the person filed. An edit history that could not be read
    whole (missing, or more edits than were read) counts as foreign: ``["(unread)"]``. A
    deleted account reads as ``"ghost"``.

    >>> edits = lambda *who: {'userContentEdits': {'totalCount': len(who),
    ...     'nodes': [{'editor': {'login': w} if w else None} for w in who]}}
    >>> foreign_editors(edits(), 'me'), foreign_editors(edits('me', 'me'), 'me')
    ([], [])
    >>> foreign_editors(edits('me', 'mallory', None), 'me')
    ['ghost', 'mallory']
    >>> foreign_editors({}, 'me')
    ['(unread)']
    """
    edits = history.get("userContentEdits")
    if not isinstance(edits, Mapping):
        return ["(unread)"]
    nodes = edits.get("nodes") or []
    if int(edits.get("totalCount") or 0) > len(nodes):
        return ["(unread)"]
    who = {((n or {}).get("editor") or {}).get("login") or "ghost" for n in nodes}
    return sorted(w for w in who if w != login)


def foreign_edit_refusal(
    ref: str, history: Mapping[str, Any], login: str, *, body: str | None = None
) -> str:
    """Why issue *ref*'s body is not the person's own text to run, or ``""`` (#189).

    *body* (the body as another read gave it) must be the one the history describes:
    two reads that disagree saw an edit land between them.

    >>> h = {'body': 'x', 'author': {'login': 'me'},
    ...      'userContentEdits': {'totalCount': 0, 'nodes': []}}
    >>> foreign_edit_refusal('o/r#1', h, 'me', body='x')
    ''
    >>> foreign_edit_refusal('o/r#1', {**h, 'userContentEdits': None}, 'me')[:52]
    'o/r#1: its edit history could not be read whole, so '
    """
    if body is not None and isinstance(history.get("body"), str):
        if history["body"].replace("\r\n", "\n") != body.replace("\r\n", "\n"):
            return f"{ref}: its body changed while it was being read: run this again"
    author = (history.get("author") or {}).get("login")
    if author != login:
        return (
            f"{ref}: it was filed by {author or 'someone unknown'!r}, not by you "
            f"({login!r}): a command in it is not yours to run from here"
        )
    others = foreign_editors(history, login)
    if others == ["(unread)"]:
        return (
            f"{ref}: its edit history could not be read whole, so nothing shows the "
            f"body is only yours ({login}): file a fresh manual-task issue and plan that"
        )
    if others:
        return (
            f"{ref}: its body was edited by {', '.join(o for o in others if o != '(unread)')}, "
            f"not only by you ({login}): a command in it is not yours to run from here. "
            "Read the body, file a fresh manual-task issue with the commands you mean, "
            "and plan that"
        )
    return ""


def plan_from_issue(
    issue: Mapping[str, Any],
    *,
    keep_open: str = "",
    made_by: str = "ol runbook-issue",
    now: datetime | None = None,
) -> Plan:
    """A plan of one step per shell block of *issue*'s body, in order, each checked first
    by the issue's own ``**Verify:**`` line. Pure.

    ``issue`` is what :func:`openloops.closer.read_issue` returns (``ref``, ``title``,
    ``body``). ``keep_open`` is a reason the issue must stay open after the run (the
    closer would refuse it, or it has no Verify line); the last step then has
    ``close: false`` and the reason in its note.

    >>> body = '**Verify:** `test -f done`\\n\\n```bash\\ntouch done\\n```'
    >>> p = plan_from_issue({'ref': 'o/r#3', 'title': 'Make it', 'body': body})
    >>> [(s.id, s.command, s.check, s.close) for s in p.steps]
    [('s1', 'touch done', 'test -f done', True)]
    """
    ref = issue["ref"]
    if names_two_commands(*parse_verify(issue.get("body") or "")):
        raise ValueError(f"{ref}: {TWO_COMMANDS}, so a run could not check it first")
    blocks = command_blocks(issue.get("body") or "")
    by_hand = not blocks and done_by_hand(issue.get("body") or "")
    if by_hand:
        # a task done by hand (#178): one step that waits for his Enter, then the check
        blocks = [HAND_STEP]
    if not blocks:
        raise ValueError(
            f"{ref}: its body carries no shell code block to run, and no **Verify:** "
            "command that could close it"
        )
    verify = parse_verify(issue.get("body") or "")[0]
    if not verify:
        keep_open = keep_open or (
            "it has no **Verify:** line, so nothing can show the task is done"
        )
    steps = []
    for n, block in enumerate(blocks, 1):
        floor, reasons = risk_floor(block)
        steps.append(
            Step(
                id=f"s{n}",
                issue=ref,
                command=block,
                cwd=DFLT_CWD,
                check=verify or None,
                after=[f"s{n - 1}"] if n > 1 else [],
                close=False,
                interactive=bool(interactive_reasons(block)),
                level=floor,
                reasons=list(reasons),
                note="nothing to run: do the steps in the issue, then press Enter"
                if by_hand
                else "",
            )
        )
    last = steps[-1]
    last.close = not keep_open
    if keep_open:
        last.note = f"the issue stays open: {keep_open}"
    stamp = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    return Plan(
        id=plan_id(ref),
        created=stamp,
        steps=steps,
        made_by=made_by,
        title=f"{ref}: {issue.get('title') or ''}".strip(": "),
        taken={last.issue: digest_of({"body": issue.get("body")})},
    )


# --------------------------------------------------------------------------------
# The independent review.

_CD = re.compile(r"(?:^|&&|;|\|\||\n)\s*cd\s+([^\s;&|]+)")
#: ``ssh [options] host``: the options that take a value, then the bare ones.
_SSH = re.compile(
    r"\bssh\s+(?:-[bcDEeFIiJLlmOopQRSWw]\s*\S+\s+|-\w+\s+)*([\w.@][\w.@-]*)"
)


def _dirs(step: Step) -> list[str]:
    """The folders a step works in: its ``cwd``, then each ``cd`` target, a relative one
    joined to the folder before it (POSIX paths: the steps run with ``bash``).

    >>> _dirs(Step('s1', 'o/r#1', 'cd ~/p/x && git pull && cd ui && make', cwd='~'))
    ['~', '~/p/x', '~/p/x/ui']
    """
    here = step.cwd or DFLT_CWD
    found = [here]
    for target in _CD.findall(step.command):
        target = target.strip("'\"")
        absolute = target.startswith(("/", "~")) or os.path.isabs(target)
        here = target if absolute else posixpath.join(here, target)
        found.append(posixpath.normpath(here) if not here.startswith("~") else here)
    return list(dict.fromkeys(found))


_GITHUB = re.compile(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$")


#: Programs any reviewer knows: their help would only make the review longer.
KNOWN_PROGRAMS = frozenset(
    "git gh ssh scp rsync curl wget docker npm npx pnpm yarn node uv pip pip3 brew make "
    "launchctl systemctl sudo bash sh zsh".split()
)
#: How much of one command's help the reviewer is given.
HELP_CHARS = 3000
#: How much of a script the task starts: the reviewer is to judge what it does.
SCRIPT_CHARS = 12_000


def gather_facts(
    plan: Plan,
    *,
    run: Callable[[list[str]], tuple[int, str]] | None = None,
    help_of: Callable[..., str] = help_text,
) -> dict[str, list[str]]:
    """Facts a tool gathered for each step, for the reviewer: the hosts it reaches by
    ``ssh``, for each folder it works in that is a git checkout, its status and remote, and
    the head of the help of a program it cannot know (else it judges a command by its
    name), and the text of a script it starts, which is read, not started
    (:func:`openloops.command_syntax.help_text`). Reads only."""

    def _run(argv: list[str]) -> tuple[int, str]:
        try:
            done = subprocess.run(  # noqa: S603 - fixed read-only git commands
                argv,
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
                env={**os.environ, **_QUIET_GIT},
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return 1, str(exc)
        return done.returncode, done.stdout

    run = run or _run
    facts: dict[str, list[str]] = {}
    for step in plan.steps:
        rows = [f"reaches host {h} over ssh" for h in _SSH.findall(step.command)]
        checkouts: set[str] = set()
        for folder in _dirs(step):
            path = os.path.expanduser(folder)
            if not os.path.isdir(path):
                rows.append(f"{folder}: no such folder on this machine now")
                continue
            status, top = run(["git", "-C", path, "rev-parse", "--show-toplevel"])
            if status != 0 or top.strip() in checkouts:
                continue  # not a checkout, or one already described
            checkouts.add(top.strip())
            named = ["config", "-z", "--get-regexp", r"^filter\..*\.(clean|process)$"]
            _, out = run(["git", "-C", path, *named])
            filters = [f for f in out.split("\0") if f.startswith("filter.")]
            if not all(map(_LFS_FILTER.fullmatch, filters)):
                rows.append(
                    f"git status of {folder}: not asked, it has filters of its own"
                )
            else:
                asked = ["status", "--porcelain", "-b", "--ignore-submodules=all"]
                status, out = run(["git", "-C", path, *asked])
                if status != 0:
                    continue
                lines = out.splitlines()
                more = f" (+{len(lines) - 6} more lines)" if len(lines) > 6 else ""
                rows.append(f"git status of {folder}: " + " | ".join(lines[:6]) + more)
            status, out = run(["git", "-C", path, "remote", "get-url", "origin"])
            if status != 0 or not out.strip():
                continue
            rows.append(f"remote of {folder}: {out.strip()}")
            if m := _GITHUB.search(out.strip()):
                rows += _github_facts(m.group(1), run=run)
        skip = SKIP_PROGRAMS | KNOWN_PROGRAMS
        helps = command_help(step.command, cwd=step.cwd, help_of=help_of, skip=skip)
        for label, text in helps.items():
            more = " [cut]" if len(text) > HELP_CHARS else ""
            rows.append(f"`{label} --help` says: {text[:HELP_CHARS].strip()}{more}")
        for name, text in scripts_in(step.command, cwd=step.cwd).items():
            rows.append(_script_fact(name, text))
        facts[step.id] = rows
    return facts


#: The one filter ``git status`` may start: git's own large-file one.
_LFS_FILTER = re.compile(r"filter\.\S+\ngit-lfs (?:clean|filter-process)[-\w %]*")
#: ``git status`` as a read alone: it starts no file-system monitor and writes no index.
_QUIET_GIT = {
    "GIT_OPTIONAL_LOCKS": "0",
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "core.fsmonitor",
    "GIT_CONFIG_VALUE_0": "false",
}


def _script_fact(name: str, text: str) -> str:
    from openloops.egress import redact_credentials

    if not text.strip():
        return f"`{name}` is a file with no text to read; it was not started"
    text = redact_credentials(text)
    more = f" [cut: {len(text)} characters in all]" if len(text) > SCRIPT_CHARS else ""
    return f"the text of `{name}`, not started: {text[:SCRIPT_CHARS].strip()}{more}"


def _github_facts(
    repo: str, *, run: Callable[[list[str]], tuple[int, str]]
) -> list[str]:
    """Who else can write *repo*, and who can read it: what decides "the owner's own"."""
    from openloops.closer import _others, other_readers

    rows = []
    status, out = run(
        ["gh", "repo", "view", repo, "--json", "visibility", "-q", ".visibility"]
    )
    if status == 0 and out.strip():
        rows.append(f"{repo} is {out.strip().lower()}")
    status, out = run(
        [
            "gh",
            "api",
            f"repos/{repo}/collaborators?affiliation=outside",
            "--jq",
            "length",
        ]
    )
    rows.append(
        f"{repo} has {out.strip()} outside collaborators"
        if status == 0 and out.strip().isdigit()
        else f"{repo}: its outside collaborators could not be read"
    )
    status, out = run(["gh", "api", "user", "--jq", ".login"])
    login = out.strip() if status == 0 else ""
    others = other_readers(repo, login=login, gh=lambda args: run(["gh", *args]))
    rows.append(
        f"{repo} has {_others(others, unknown='an unknown number of')}, "
        "an organisation's members included"
    )
    return rows


def review_prompt(plan: Plan, facts: Mapping[str, Sequence[str]]) -> str:
    """What the reviewer is given: each step's command, folder and check, and the facts.
    Not the issue's text, not the floor's levels: a second opinion has not read the first.

    >>> p = Plan('p', 'now', steps=[Step('s1', 'o/r#1', 'echo hi', cwd='~')])
    >>> text = review_prompt(p, {'s1': ['clean checkout']})
    >>> 'echo hi' in text, 'clean checkout' in text, 'o/r#1' in text
    (True, True, False)
    """
    rows = [
        {
            "id": s.id,
            "command": s.command,
            "cwd": s.cwd,
            "check": s.check,
            "after": s.after,
            "owner_at_terminal": s.interactive,
            "facts": list(facts.get(s.id, ())),
        }
        for s in plan.steps
    ]
    return (
        "Review these run-plan steps (they run in order). Return only the JSON list "
        "your instructions describe.\n\n" + json.dumps(rows, indent=1)
    )


_JSON_LIST = re.compile(r"\[\s*\{.*\}\s*\]", re.DOTALL)


def parse_review(text: str, *, ids: Sequence[str]) -> list[dict[str, Any]]:
    """The reviewer's JSON list, one object per step id in *ids*; an error otherwise.

    >>> parse_review('```json\\n[{"id": "s1", "level": "show"}]\\n```', ids=['s1'])
    [{'id': 's1', 'level': 'show'}]
    """
    match = _JSON_LIST.search(text or "")
    try:
        rows = json.loads(match.group(0)) if match else None
    except ValueError:
        rows = None
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValueError("the reviewer's answer is not a JSON list of steps")
    got = {str(r.get("id")) for r in rows}
    if missing := [i for i in ids if i not in got]:
        raise ValueError(f"the reviewer did not judge {', '.join(missing)}")
    if len(got) < len(rows):
        raise ValueError("the reviewer judged a step twice")
    return rows


def apply_review(plan: Plan, reviews: Sequence[Mapping[str, Any]]) -> Plan:
    """*plan* with each step's ``review`` stored and its level raised to the reviewer's.

    A review can only raise a level. No undo named, or none by its words or its
    ``stakes``, means ``discuss``. A weak check on the
    issue's last step means the issue is not closed by this run (``close: false``).

    >>> p = Plan('p', 'now', steps=[Step('s1', 'o/r#1', 'echo hi', level='run')])
    >>> q = apply_review(p, [{'id': 's1', 'level': 'show', 'undo': 'none',
    ...                       'weak_check': True}])
    >>> q.steps[0].level, q.steps[0].close
    ('discuss', False)
    """
    by_id = {str(r.get("id")): dict(r) for r in reviews}
    steps = []
    for step in plan.steps:
        review = by_id.get(step.id)
        if review is None:
            steps.append(step)
            continue
        level = str(review.get("level") or "discuss")
        undo = str(review.get("undo") or "").strip().lower()
        if not undo or undo.startswith("none") or no_undo(review):
            level = combine(level, "discuss")
        review["level"] = level
        changed = replace(step, review=review, level=combine(step.level, level))
        if step.close and review.get("weak_check"):
            changed.close = False
            changed.note = (
                "the issue stays open: the reviewer says its Verify line could pass "
                "without the task being done"
            )
        steps.append(changed)
    return replace(plan, steps=steps)


def _agent_prompt() -> str:
    text = (
        resources.files("openloops")
        .joinpath("data/agents/openloops-risk-reviewer.md")
        .read_text(encoding="utf-8")
    )
    return re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.DOTALL).strip()


def claude_reviewer(
    *,
    claude: str = "claude",
    model: str = DFLT_REVIEW_MODEL,
    timeout: float = DFLT_REVIEW_TIMEOUT,
) -> Reviewer:
    """The default reviewer: the shipped ``openloops-risk-reviewer`` instructions, run as
    ``claude -p`` with no tools and no saved session. Raises when it cannot run or its
    answer cannot be read: a plan without its review is refused, never run on the floor
    alone unless the owner says so (``--no-review``)."""

    def run(plan: Plan, facts: Mapping[str, Sequence[str]]) -> list[dict[str, Any]]:
        exe = shutil.which(claude)
        if exe is None:
            raise RuntimeError(
                f"the reviewer needs `{claude}` on PATH; or run with --no-review "
                "to rely on the deterministic floor alone"
            )
        argv = [exe, "-p", "--model", model, "--tools", "", "--no-session-persistence"]
        argv += ["--system-prompt", _agent_prompt(), "--output-format", "text"]
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE_CODE_")}
        env.pop("CLAUDECODE", None)
        # A batch is judged in one call: the time allowed grows with its steps.
        allowed = timeout * max(1, -(-len(plan.steps) // DFLT_REVIEW_STEPS_PER_TIMEOUT))
        try:
            done = subprocess.run(  # noqa: S603 - fixed argv; the prompt is data
                argv,
                capture_output=True,
                text=True,
                timeout=allowed,
                check=False,
                env=env,
                # not an argument: one is limited in length, and shown by `ps`
                input=review_prompt(plan, facts),
                encoding="utf-8",
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"the reviewer gave no answer in {allowed:g}s") from None
        except OSError as exc:
            raise RuntimeError(f"the reviewer could not be started: {exc}") from exc
        if done.returncode != 0:
            tail = (done.stderr or done.stdout).strip()[-300:]
            raise RuntimeError(f"the reviewer failed ({shlex.quote(claude)}): {tail}")
        return parse_review(done.stdout, ids=[s.id for s in plan.steps])

    return run
