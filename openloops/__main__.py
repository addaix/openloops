"""The ``ol`` command: the one surface v0.1.0 builds.

Every verb here is a thin renderer over a function in :mod:`openloops.tools`, which is
the single list all surfaces dispatch from. The core prints nothing and exits nothing;
that discipline is what keeps a later MCP or HTTP adapter from needing the core to
change, and it is why the formatting lives here rather than there.

Bare ``ol`` syncs and then shows the open loops, because a tool whose read path is not
reached daily is a tool that failed — the fewest possible keystrokes have to produce
the useful thing.
"""

# PYTHON_ARGCOMPLETE_OK

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from datetime import datetime, timezone
from pathlib import Path

from openloops import job as _job
from openloops import skills as _skills
from openloops import tools
from openloops.blockers import DFLT_CANDIDATE_LIMIT, UNBLOCKED, UNKNOWN
from openloops.claims import DFLT_STALE_DAYS as DFLT_CLAIM_STALE_DAYS
from openloops.obligations import DFLT_LIMIT
from openloops.runbook import visible
from openloops.stake_cues import cue_text
from openloops.stakes import read_step
from openloops.held_prs import DFLT_STALE_DAYS

__all__ = ["main"]

#: What bare ``ol`` runs.
DEFAULT_COMMAND = "brief"


def _age(epoch: float | None) -> str:
    if not epoch:
        return "never"
    seconds = max(0.0, datetime.now(timezone.utc).timestamp() - epoch)
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{seconds / size:.0f}{unit} ago"
    return f"{seconds:.0f}s ago"


def _rows_table(rows: list[dict]) -> str:
    if not rows:
        return "(no digests)"
    lines = []
    for row in rows:
        when = (row.get("last_turn") or "")[:16].replace("T", " ")
        session = (row.get("session") or "")[:8]
        where = row.get("project") or row.get("source") or ""
        title = row.get("ai_title") or row.get("title") or ""
        mark = " " if row.get("confidence", "high") == "high" else "?"
        lines.append(f"{when:<17}{mark} {session:<10}{where:<22}{title}")
    return "\n".join(lines)


#: "All history", spelled as a number because ``--since-days`` is a number.
#:
#: This started as a workaround for a dispatcher that read ``type=`` off the default
#: value rather than the annotation, which handed a ``None``-defaulted numeric option
#: through as a string. Neither argh 0.31 nor cw does that -- both read the ``float``
#: annotation, verified on this signature -- so the sentinel is no longer load-bearing
#: for parsing. It stays because it is what ``ol sync --help`` prints as the default,
#: and that line is part of the CLI's published surface.
ALL_HISTORY = -1.0


def sync(
    *,
    source: str = None,
    since_days: float = ALL_HISTORY,
    force: bool = False,
) -> str:
    """Read what changed in your sessions and write the digests.

    `--since-days` bounds the scan to transcripts modified that recently; the default
    reads all of them.

    Exit status: 0 when the sync ran, including when sessions were skipped on purpose (a
    digest matching a credential pattern, a transcript that read as empty: both are
    named in the output); 1 when a transcript could not be read.
    """
    from openloops._sync import failed_problem, sync_report_lines

    result = tools.sync(
        source=source,
        since_days=None if since_days is None or since_days < 0 else since_days,
        force=force,
    )
    report = "\n".join(sync_report_lines(result))
    if any(failed_problem(e) for e in result["errors"]):
        print(report, file=sys.stderr)
        sys.exit(1)
    return report


def ls(
    *,
    state: str = "open",
    source: str = None,
    project: str = None,
    confidence: str = None,
    limit: int = 20,
) -> str:
    """List digests, newest last-turn first. State is open, archive or all.

    `--confidence high` drops the ones that are open only because nothing in them said
    they were finished.
    """
    return _rows_table(
        tools.ls(
            state=state,
            source=source,
            project=project,
            confidence=confidence,
            limit=limit,
        )
    )


def show(session: str, *, source: str = None) -> str:
    """Print one digest in full, by session id or a unique prefix of one.

    `--source` narrows a store several machines write into.
    """
    return tools.show(session, source=source)["text"]


def who_made(
    target: str, *, source: str = None, limit: int = 10, as_json: bool = False
) -> str:
    """Which session made this pull request or branch? Likeliest first.

    TARGET is a PR URL, `owner/repo#N`, or a branch name. The role says how the session
    referred to it: `created` (it opened the PR), `pushed` or `branched` (a branch),
    `seen` (it only mentioned it; the earliest `seen` is the best guess when no session
    recorded opening it, as with a PR opened by a script). Reads the index `ol sync`
    writes, never a transcript; run `ol sync` first if the PR is very recent.
    """
    rows = tools.who_made(target, source=source, limit=limit)
    if as_json:
        return json.dumps(rows, indent=1)
    if not rows:
        return f"no session in the index refers to {target!r} (try `ol sync`)"
    return "\n".join(
        f"{r['role']:<9} {r['at'][:16].replace('T', ' '):<17} {r['session']}  "
        f"{r['source']}  {r.get('title') or r.get('project') or r['cwd']}"
        for r in rows
    )


def status() -> str:
    """Where the digests are, how many there are, and how stale the cache is."""
    info = tools.status()
    counts = info["digests"]
    return "\n".join(
        [
            f"source        {info['source']}",
            f"digests       {counts.get('open', 0)} open, {counts.get('archive', 0)} archive",
            f"sessions      {info['sessions_on_disk']} transcripts on disk",
            f"retained      {info['retained']} digests whose transcript is gone",
            f"digest store  {info['data_dir']}/digests",
            f"cache         {info['cache_file']} ({_age(info['cache_mtime'])})",
        ]
    )


def brief(*, limit: int = 20) -> str:
    """Sync, then show what your sessions left open. This is what bare `ol` runs.

    A `?` in the second column marks a session that is open only because nothing in it
    said it was finished.
    """
    from openloops._sync import sync_report_lines

    result = tools.sync()
    rows = tools.ls(state="open", limit=limit)
    lines = sync_report_lines(result)
    if result["errors"]:
        # The answer goes to stdout regardless. A session that cannot be digested is
        # worth shouting about, but it must not silence the other hundred and sixty —
        # a read command that prints nothing at all is the worse failure.
        print("\n".join(lines[1:]), file=sys.stderr)
        lines = lines[:1]
    return "\n".join([_rows_table(rows), "", *lines])


#: How the three states print. ASCII on purpose: this goes to a Windows console too,
#: and a surface that raises `UnicodeEncodeError` instead of answering is no surface.
_STATE_MARKS = {"open": "open", "discharged": "done", "unknown": "?"}


def _last_check(row: dict) -> str:
    """``last checked 2 d ago: still needed`` / ``never checked`` for a row read with checks."""
    from datetime import datetime, timezone

    from openloops import checks

    if not row.get("checked_at"):
        return "never checked"
    return checks.describe(
        {"at": datetime.fromisoformat(row["checked_at"]), "verdict": row["verdict"]},
        now=datetime.now(timezone.utc),
    )


def _owed_report(report: dict) -> str:
    """Render :func:`openloops.tools.owed`. Every verdict prints its own predicate."""
    if not report["listed"]:
        # ADR-013's rule, and the only line in this file that really matters: a surface
        # that says `0` because it could not check is worse than no surface at all.
        return f"owed ?  could not check - {report['error']}"

    counts = report["counts"]
    headline = (
        f"{counts['open']} open, {counts['discharged']} discharged, "
        f"{counts['unknown']} unknown"
    )
    notes = [f"owners: {', '.join(report['owners']) or '(none)'}"]
    notes.append(f"predicates: {counts['with_predicate']} of {counts['total']}")
    if not report["checked"]:
        notes.append("NOT evaluated (--no-verify): every predicate row reads ?")
    if report["truncated"]:
        notes.append("TRUNCATED: the result set hit its cap, so this count is a floor")
    if report.get("checks_error"):
        notes.append(f"checks NOT read: {report['checks_error']}")
    lines = [headline, "  " + "  |  ".join(notes), ""]

    for row in report["rows"]:
        mark = _STATE_MARKS.get(row["state"], row["state"])
        where = f"{row['repo']}#{row['number']}"
        lines.append(f"{mark:<5}{row['age_days']:>4}d  {where:<26} {row['title']}")
        tags = [
            *([f"due {row['due']}"] if row.get("due") else []),
            *(["attempted"] if row.get("attempted") else []),
            *([f"blocks {len(row['blocks'])}"] if row.get("blocks") else []),
            *(
                [f"lost its Run it line: ol run-line-fix {where}"]
                if row.get("run_line_missing")
                else []
            ),
        ]
        if tags:
            lines.append(f"          [{', '.join(tags)}]")
        if "checked_at" in row:
            lines.append(f"          {_last_check(row)}")
        if row.get("newer_command"):
            lines.append(
                "          body stale: the command changed in a comment (yours): "
                + row["newer_command"].splitlines()[0][:100]
            )
        if row.get("newer_verify"):
            lines.append(
                "          body stale: the Verify changed in a comment (yours): "
                + row["newer_verify"].splitlines()[0][:100]
            )
        if row.get("not_runnable"):
            # ol runbook-issue would refuse it: say so before anyone types the line (#347).
            lines.append(f"          not runnable yet: {row['not_runnable']}")
        # The predicate is never abbreviated. It is the reason to believe the verdict,
        # and a truncated one is something you cannot check for yourself.
        if row.get("run"):
            # The issue gives a command: the run plan wraps it (re-check, review, your
            # yes, run, verify, close), so that line comes before the bare command.
            lines.append(f"          run it: {row['run']}")
        lines.append(f"          verify: {row['predicate'] or '(none)'}")
        if row["evidence"]:
            lines.append(f"                  -> {row['evidence']}")
        for link in row.get("documents") or ():
            lines.append(f"          doc: {link}")
    if not report["rows"]:
        lines.append("(nothing owed)")
    snoozed = report.get("snoozed") or ()
    if snoozed:
        lines += ["", f"snoozed ({len(snoozed)}), back at their time:"]
        for row in snoozed:
            where = f"{row['repo']}#{row['number']}"
            lines.append(
                f"  until {row['snoozed_until'][:16]} UTC  {where:<24} {row['title']}"
            )
    return "\n".join(lines)


def _held_prs_report(report: dict) -> str:
    """Render :func:`openloops.held_prs.held_prs`: the PRs that wait on you."""
    if not report["listed"]:
        return f"PRs ?  could not check - {report['error']}"
    counts = report["counts"]
    head = (
        f"PRs: {counts['held']} held for you, {counts['stalled']} stalled "
        f"(open {report['stale_days']}d+ with no Held: line or draft)"
    )
    if report["truncated"]:
        head += "  |  TRUNCATED: a floor"
    lines = [head]
    for row in report["rows"]:
        where = f"{row['repo']}#{row['number']}"
        lines.append(
            f"{row['kind']:<8}{row['age_days']:>4}d  {where:<26} {row['title']}"
        )
        who = f" (waits on: {', '.join(row['waits_on'])})" if row["waits_on"] else ""
        lines.append(f"          why: {row['reason']}{who}")
    return "\n".join(lines)


def owed(
    *,
    limit: int = DFLT_LIMIT,
    no_verify: bool = False,
    owners: str = None,
    no_prs: bool = False,
    stale_days: int = DFLT_STALE_DAYS,
    lint: bool = False,
    checks: bool = False,
) -> str:
    """What you still owe your agents, re-checked before it is shown.

    `--checks` adds each task's last check ("checked 2 d ago: still needed", read from your
    own check comments) to its line.

    `--lint` lists instead the open manual tasks whose labels disagree with their body, or
    that have no usable Verify (nothing is run, nothing written).

    Lists the open `manual-task` issues and runs the `**Verify:**` predicate each one
    carries. `done` means the predicate returned 0 — the ask is finished and the issue
    is merely still open; nothing here ever closes it for you. `?` means nothing could
    be checked, which is never the same as nothing being owed.

    Then the pull requests you opened that wait on you: held ones (a draft, a body line
    `Held: <reason>`, or a title starting HELD, "Held:" or "[Held]") and stalled ones (no marker, untouched
    for `--stale-days`, 7). A body line `Waits-On: owner` (or `session`, `ci`, `release`,
    `upstream`; commas between several) says who a held one waits on. `--no-prs` leaves
    them out.

    Running a predicate executes a command out of an issue body, so it happens only for
    the owners you configured. `--no-verify` lists without executing anything.
    """
    owner_list = [o for o in (owners or "").replace(",", " ").split()] or None
    if lint:
        report = tools.owed_lint(owners=owner_list, limit=limit)
        if not report["listed"]:
            return f"lint ?  could not check - {report['error']}"
        lines = [
            f"{len(report['rows'])} of {report['checked']} open manual tasks need fixing"
        ]
        for row in report["rows"]:
            lines.append(row["ref"])
            lines.extend(f"  - {p}" for p in row["problems"])
        return "\n".join(lines)
    text = _owed_report(
        tools.owed(verify=not no_verify, limit=limit, owners=owner_list, checks=checks)
    )
    if no_prs:
        return text
    return (
        text
        + "\n\n"
        + _held_prs_report(tools.held_prs(owners=owner_list, stale_days=stale_days))
    )


#: How the cross-repo states print. ASCII again, and the words are the actions: a
#: `ready` row is work you can start now, a `waits` row is work you cannot.
_BLOCKED_MARKS = {"unblocked": "ready", "blocked": "waits", "unknown": "?"}


def _local_day(at: str) -> str:
    """The day of a stored time where the person is."""
    from openloops.loops import to_utc

    try:
        if len(at) == len("2026-12-31"):  # a day is that day everywhere
            return at
        return to_utc(at).astimezone().date().isoformat()
    except (OverflowError, OSError, ValueError):  # year 1: no local day everywhere
        return at[:10]


def _people_report(people: dict | None) -> str:
    """What people owe you, under what repositories do (:mod:`openloops.outside`)."""
    if people is None:
        return ""
    lines = [f"waiting on people: {len(people['rows'])}"]
    for row in people["rows"]:
        age = "   ?" if row["days"] is None else f"{row['days']:>4}"
        late = f"  (was due {_local_day(row['due'])})" if row["overdue"] else ""
        lines.append(f"{'waits':<6}{age}d  {row['on']:<28} {row['title']}{late}")
        lines.append(f"        {row['id']}  {row['url'] or ''}".rstrip())
    lines += [f"could not read {problem}" for problem in people["problems"]]
    return "\n\n" + "\n".join(lines)


def _blocked_report(report: dict) -> str:
    """Render :func:`openloops.tools.blocked`: the repositories, then the people."""
    return _edges_report(report) + _people_report(report.get("people"))


def _edges_report(report: dict) -> str:
    """The dependency edges of the report. Every verdict prints its own edges."""
    if not report["listed"]:
        # Same rule as `owed`, for the same reason: a clean board that was never read
        # is worse than no board at all.
        return f"blocked ?  could not check - {report['error']}"

    counts = report["counts"]
    headline = (
        f"{counts['unblocked']} unblocked, {counts['blocked']} blocked, "
        f"{counts['unknown']} unknown"
    )
    scope = ", ".join(report["repos"] or report["owners"]) or "(none)"
    notes = [f"scope: {scope}", f"candidates: {counts['candidates']}"]
    if counts["without_edges"]:
        # Search over-reports; saying by how much is what keeps discovery honest.
        notes.append(f"{counts['without_edges']} had no dependency edge at all")
    if not report["resolved"]:
        notes.append("NOT resolved (--no-resolve): every row reads ?")
    if report["truncated"]:
        notes.append("TRUNCATED: the candidate list hit its cap, so this is a floor")
    lines = [headline, "  " + "  |  ".join(notes), ""]

    for row in report["rows"]:
        mark = _BLOCKED_MARKS.get(row["state"], row["state"])
        where = f"{row['repo']}#{row['number']}"
        lines.append(f"{mark:<6}{row['age_days']:>4}d  {where:<28} {row['title']}")
        # The edges are never abbreviated. They are the reason to believe the verdict,
        # and the foreign repository they name is the answer to "waiting on whom".
        refs = " ".join(blocker["ref"] for blocker in row["blockers"])
        lines.append(f"        blocked by: {refs or '(unresolved)'}")
        if row["state"] == UNBLOCKED:
            # The number nobody currently has: how long the work has been free.
            lines.append(
                f"                    -> free for {row['unblocked_days']}d, "
                "and nothing has said so"
            )
        elif row["state"] == UNKNOWN and row["evidence"]:
            # Why it could not be read. For a `waits` row the line above already
            # carries every blocker and its state, and repeating it is noise.
            lines.append(f"                    -> {row['evidence']}")
    if not report["rows"]:
        lines.append("(nothing is waiting on another repo)")
    return "\n".join(lines)


def blocked(
    *,
    limit: int = DFLT_CANDIDATE_LIMIT,
    no_resolve: bool = False,
    owners: str = None,
    repos: str = None,
) -> str:
    """What your repos are waiting on, and what stopped waiting without telling anyone.

    The sibling of `ol owed`: that one points at you, this one points at another repo.
    Lists the open issues carrying a `blocked_by` dependency and resolves every edge.
    `ready` means every blocker is closed — the work is free and nobody was told, which
    is the row worth reading. `waits` names the foreign repo it is still waiting on.
    `?` means nothing could be resolved, which is never the same as nothing waiting.

    Resolving costs one API call per candidate, so `--limit` bounds it and a saturated
    list says so. `--repos owner/name,owner/other` enumerates those repos exactly
    instead of trusting the search index. `--no-resolve` spends nothing and reads `?`.
    """
    return _blocked_report(
        tools.blocked(
            resolve=not no_resolve,
            limit=limit,
            owners=[o for o in (owners or "").replace(",", " ").split()] or None,
            repos=[r for r in (repos or "").replace(",", " ").split()],
        )
    )


def _install_report(plan: dict) -> str:
    """Render :func:`openloops.skills.install_skills`. Every row prints its own reason.

    The reason is never dropped: ``conflict`` without it is a refusal with no way to act
    on it, and ``ok`` without it looks like nothing happened.
    """
    lines = [
        f"{'would install into' if plan['dry_run'] else 'installed into'} {plan['target']}",
        f"  method: {plan['method']}   "
        + "   ".join(f"{state}: {count}" for state, count in plan["counts"].items()),
        "",
    ]
    for row in plan["actions"]:
        lines.append(
            f"{row['action']:<9}{row['kind']:<7}{row['name']:<26}{row['reason']}"
        )
        lines.append(f"                  -> {row['destination']}")
    if plan["counts"]["conflict"]:
        # Nothing was touched at those destinations, and saying so is the whole point:
        # a skill someone wrote by hand is theirs, and eating it silently would be a
        # worse failure than not installing at all.
        lines.append("")
        lines.append(
            "conflict means nothing was written there. Look at the file, then re-run "
            "with --force to replace it."
        )
    for row in plan.get("shadowed", ()):
        lines.append("")
        lines.append(
            f"note: skill '{row['name']}' "
            + (
                "is a broken link"
                if row["dangling"]
                else f"resolves to {row['resolves_to']}"
            )
            + f", not the shipped {row['shadows']}; sessions that load '{row['name']}' "
            + ("read that one" if not row["dangling"] else "find nothing")
            + (" (same text)." if row["same_text"] else " (the text has drifted).")
            + f" Point instructions at '{row['shadows']}' or relink it."
        )
    return "\n".join(lines)


def dashboard(
    *,
    out: str = None,
    limit: int = DFLT_CANDIDATE_LIMIT,
    sessions: int = 40,
    no_verify: bool = False,
    no_resolve: bool = False,
    fragment: bool = False,
    owners: str = None,
    no_published: bool = False,
    claimed: bool = False,
) -> str:
    """Render all three answers as one self-contained HTML page you can look at.

    Writes the page to `--out FILE`, or to stdout so you can pipe it: `ol dashboard >
    board.html`. It carries no stylesheet, no script and no request to anywhere, which
    is also why it is a *snapshot* — a page cannot re-check anything, so it stamps the
    moment it was made and says so in its largest type.

    `--fragment` drops the document scaffold for a host that supplies its own `<head>`,
    which is what publishing it somewhere usually wants. `--sessions` bounds the
    in-flight register; the true total is printed either way.

    A "Handed to you" register lists each session's recent annals documents (read with
    `annals ls`, never published from here); `--no-published` leaves it off.
    `--claimed` adds a "Claimed on GitHub" register: the issues claimed In progress, who
    holds each, the stale ones named (the same as `ol in-flight`).
    """
    result = tools.dashboard(
        claimed=claimed,
        published_report=False if no_published else None,
        verify=not no_verify,
        resolve=not no_resolve,
        candidate_limit=limit,
        max_sessions=sessions,
        standalone=not fragment,
        path=out,
        owners=[o for o in (owners or "").replace(",", " ").split()] or None,
    )
    if not out:
        return result["html"]
    counts = result["counts"]
    figures = "  ".join(
        f"{name}: {'?' if value is None else value}" for name, value in counts.items()
    )
    return f"wrote {result['bytes']} bytes to {result['path']}\n  {figures}"


def install_skills(
    *,
    target: str = None,
    only: str = "",
    copy: bool = False,
    force: bool = False,
    dry_run: bool = False,
) -> str:
    """Make the bundled skills and the sweep subagent visible to your coding agent.

    Links `openloops` (the read skill), `openloops-needs-human` (the capture skill) and
    the `openloops-sweep` subagent into `~/.claude`, or into `--target`. Linking rather
    than copying means `pip install -U openloops` upgrades them too; `--copy` takes a
    copy, which is also what happens by itself where symlinks are unavailable.

    Re-running changes nothing. A destination that already holds something else reads
    `conflict` and is left alone until `--force`. `--dry-run` prints the plan and
    touches nothing.

    `--only openloops,openloops-sweep` installs a subset. Use it when you already have
    your own capture skill: two skills competing for the same triggers and answering
    differently is worse than either one alone.

    A bare `needs-human` skill that resolves somewhere other than the shipped
    `openloops-needs-human` is reported with whether its text matches; it is never
    changed. One with a line that opens "Read the `openloops-needs-human` skill first" holds an
    owner's own choices and is not reported. Point your instructions at the shipped name, or replace that link yourself.
    """
    return _install_report(
        _skills.install_skills(
            target=target,
            only=[n for n in only.replace(",", " ").split() if n] or None,
            copy=copy,
            force=force,
            dry_run=dry_run,
        )
    )


def _whenthen_text(result: dict) -> str | None:
    """The report for a job that whenthen schedules (its echo line), or ``None`` for launchd."""
    if result.get("scheduler") != "whenthen":
        return None
    prefix = (
        "(dry run, nothing installed) "
        if result.get("dry_run")
        else "scheduled by whenthen: "
    )
    text = prefix + str(result["echo"])
    if result.get("first_run"):
        text += f"\n  first run: {result['first_run']}"
    return text


def install_job(
    *,
    interval: int = _job.DFLT_INTERVAL,
    dry_run: bool = False,
    use_whenthen: bool = None,
    asked_by: str = "ol install-job",
    quote: str = "",
) -> str:
    """Install the periodic sync job: a whenthen job when whenthen is installed (the launchd
    agent is then removed), else a macOS launchd agent. Re-run to change the interval.

    `--use-whenthen false` keeps launchd. `--asked-by` and `--quote` are recorded with a
    whenthen job: who asked, and the request in the words it was made.
    """
    result = _job.install(
        interval=interval,
        dry_run=dry_run,
        use_whenthen=use_whenthen,
        source=asked_by,
        quote=quote,
    )
    if (text := _whenthen_text(result)) is not None:
        return text
    if dry_run:
        return result["xml"]
    return f"installed {_job.DFLT_LABEL} every {result['interval']}s\n  plist: {result['plist']}\n  log:   {result['log']}"


def uninstall_job() -> str:
    """Unload and remove the periodic sync job."""
    result = _job.uninstall()
    removed = result["removed"] == "true"
    return f"{'removed' if removed else 'nothing to remove at'} {result['plist']}"


def job_status() -> str:
    """Is the periodic job installed, loaded, and has it actually written anything?"""
    info = _job.job_status()
    return "\n".join(
        [
            *_whenthen_status_lines(info),
            f"label      {info['label']}",
            f"platform   {'supported' if info['platform_supported'] else 'NOT macOS — see `ol install-job` for the cron form'}",
            _plist_line(info),
            f"loaded     {info['loaded']}",
            f"last write {_age(info['last_write'])}",
            f"log        {info['log']}",
            *_pinned_warning(info),
        ]
    )


def _whenthen_status_lines(info: dict) -> list[str]:
    """Which scheduler was found (#343): whenthen with its job's state, next and last run,
    launchd, or neither (and how whenthen was asked, so a miss can be told apart from a
    whenthen this Python cannot run)."""
    job = info.get("whenthen")
    if job:
        lines = [
            f"scheduler  whenthen: job {job['job']}, {job['state']}, {job['when']}; "
            f"next {job['next']}; last {job['last']}"
        ]
        if info.get("whenthen_available") is False:
            lines.append(
                "warning    whenthen no longer runs under this Python: the job may not "
                "find openloops; put whenthen in this Python and re-install the job"
            )
        return lines
    asked = info.get("whenthen_runner")
    whenthen = (
        f"no whenthen job (asked: {asked})"
        if asked
        else "whenthen not found (not under this Python, not on PATH)"
    )
    where = "launchd" if info.get("scheduled_by") == "launchd" else "NONE found"
    return [f"scheduler  {where}; {whenthen}"]


def _plist_line(info: dict) -> str:
    """The plist line: present or ABSENT, or not used when whenthen schedules the job."""
    if info.get("scheduled_by") == "whenthen":
        still = (
            " - STILL PRESENT: remove it, or the job may run twice"
            if info.get("plist_present")
            else ""
        )
        return (
            f"plist      not used (whenthen schedules the job): {info['plist']}{still}"
        )
    present = info.get("plist_present", info["installed"])
    return f"plist      {info['plist']} ({'present' if present else 'ABSENT'})"


def _pinned_warning(info: dict) -> list[str]:
    """A line naming pinned paths that no longer exist: the job cannot start."""
    if not info.get("pinned_missing"):
        return []
    return [
        "WARNING    the job pins a path that no longer exists, so it fails every tick: "
        + ", ".join(info["pinned_missing"])
        + " (reinstall the job)"
    ]


def install_receiver_job(
    work_dir: str,
    *,
    model: str = "sonnet",
    interval: int = _job.RECEIVER_INTERVAL,
    max_budget_usd: float = 1.0,
    allowed_tools: str = _job.RECEIVER_TOOLS,
    dry_run: bool = False,
    use_whenthen: bool = None,
    asked_by: str = "ol install-receiver-job",
    quote: str = "",
) -> str:
    """Install the phone-board receiver job (ADR-011): a whenthen job when whenthen is
    installed (the launchd agent is then removed), else a macOS launchd agent.

    Every `interval` seconds it asks the board store, without a model, whether anything
    is pending (and writes the board's heartbeat), and only then starts `claude -p`
    with the receiver prompt in WORK_DIR (the directory `ol board-build` wrote into).
    Needs the receiver's credentials file (`~/.config/openloops/board-receiver.env`,
    mode 600). `--max-budget-usd` caps the tick's own session, not the workers it
    dispatches. `--allowed-tools` replaces the session's tool allowlist. `--dry-run`
    prints the plist.
    """
    result = _job.install_receiver(
        work_dir,
        model=model,
        interval=interval,
        max_budget_usd=max_budget_usd,
        allowed_tools=allowed_tools,
        dry_run=dry_run,
        use_whenthen=use_whenthen,
        source=asked_by,
        quote=quote,
    )
    if (text := _whenthen_text(result)) is not None:
        return text
    if dry_run:
        return result["xml"]
    missing = result.get("missing_commands")
    warning = (
        f"\nWARNING: not on PATH, so the receiver cannot run them: {missing}"
        " (a missing crowsnest leaves every answer queued: no worker is dispatched)"
        if missing
        else ""
    )
    return (
        f"installed {_job.RECEIVER_LABEL} every {result['interval']}s\n"
        f"  plist: {result['plist']}\n  log:   {result['log']}\n"
        "check by hand any time: python3 -m openloops.receiver_tick --check-only"
        + warning
    )


def install_refresh_job(
    work_dir: str,
    *,
    interval: int = _job.REFRESH_INTERVAL,
    owners: str = None,
    exclude_owners: str = None,
    exclude_repos: str = None,
    run_specs: str = None,
    run_extras: str = None,
    publish_to: str = None,
    dry_run: bool = False,
    use_whenthen: bool = None,
    asked_by: str = "ol install-refresh-job",
    quote: str = "",
) -> str:
    """Install the phone-board rebuild job: `ol board-refresh` on a timer, as a whenthen job when
    whenthen is installed (the launchd agent is then removed), else a macOS launchd agent.

    Every `interval` seconds (default six hours) it runs `ol board-refresh WORK_DIR`, so
    the board stays within a day of GitHub without a session remembering to. The flags
    given here are saved in WORK_DIR/refresh.json, exactly as `ol board-refresh` saves
    them, and the job reads them from there: the plist names only WORK_DIR. Owners and
    excluded repos not given as flags are resolved now (OPENLOOPS_OWNERS or the default
    owners, OPENLOOPS_EXCLUDE_REPOS) and saved as explicit lists, because the job does
    not get the shell's environment. No model is called. The job needs `gh` logged in
    for the same user. `--dry-run` prints the plist and saves nothing. Keep one install of
    openloops on a WORK_DIR: two with different pages rebuild it at every run, each
    undoing the other.
    """
    if not dry_run:
        from openloops.board_refresh import pin_env_scope, remember_scope
        from openloops.obligations import GhUnavailable, configured_owners

        def default_owners():
            try:
                return configured_owners()
            except GhUnavailable:  # the first run's sweep pins them instead
                return ()

        remember_scope(
            work_dir,
            owners=_words(owners),
            exclude_owners=_words(exclude_owners),
            exclude_repos=_words(exclude_repos),
            run_specs=run_specs,
            run_extras=run_extras,
            publish_to=publish_to,
        )
        pin_env_scope(work_dir, resolve_owners=default_owners)
    result = _job.install_refresh(
        work_dir,
        interval=interval,
        dry_run=dry_run,
        use_whenthen=use_whenthen,
        source=asked_by,
        quote=quote,
    )
    if (text := _whenthen_text(result)) is not None:
        return text
    if dry_run:
        return result["xml"]
    return (
        f"installed {_job.REFRESH_LABEL} every {result['interval']}s\n"
        f"  plist: {result['plist']}\n  log:   {result['log']}\n"
        f"  scope: {work_dir}/refresh.json"
    )


def uninstall_refresh_job() -> str:
    """Unload and remove the phone-board rebuild job."""
    result = _job.uninstall(label=_job.REFRESH_LABEL)
    removed = result["removed"] == "true"
    return f"{'removed' if removed else 'nothing to remove at'} {result['plist']}"


def receiver_password(
    *,
    copy_to: str = None,
    forget_copy: str = None,
    env_file: str = None,
    dry_run: bool = False,
) -> str:
    """Give the board receiver's account a new password that nobody sees or types.

    It is made here, set on the server, written to the receiver's settings file and to each
    copy, and checked; the old one must be refused, and is kept nowhere. The files keep
    their other lines, and nothing restarts. Stopped halfway, the same command goes on from
    there; run again after it finished, it makes another password, everywhere again.

    `<settings file>.changed` (the date and the copies' hosts, no password) is written last:
    only once the server refuses the old password, every copy was read back with the new
    one, and the receiver signed in with the settings file. The next change removes it first.

    `--copy-to HOST[:PATH]` names another machine that keeps a copy of the settings, reached
    over ssh (several: 'A B'; PATH is this machine's by default). `--forget-copy HOST` drops
    a copy that an earlier run still owes and that is gone. `--dry-run` checks the files and
    the sign-in and changes nothing.
    """
    from openloops.receiver_password import ChangeError, change_password
    from openloops.receiver_tick import DFLT_ENV_FILE

    try:
        change_password(
            env_file or DFLT_ENV_FILE,
            copies=_words(copy_to) or (),
            forget=_words(forget_copy) or (),
            dry_run=dry_run,
            say=lambda line: print(line, flush=True),
        )
    except (ChangeError, OSError) as exc:
        print(f"ol receiver-password: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
    except KeyboardInterrupt:
        print(
            "\nol receiver-password: stopped; run it again to finish", file=sys.stderr
        )
        raise SystemExit(130) from None
    return ""


def uninstall_receiver_job() -> str:
    """Unload and remove the phone-board receiver job."""
    result = _job.uninstall(label=_job.RECEIVER_LABEL)
    removed = result["removed"] == "true"
    return f"{'removed' if removed else 'nothing to remove at'} {result['plist']}"


def receiver_job_status() -> str:
    """Is the receiver job installed and loaded, when did a check last succeed, and when
    did a tick last have work?

    "last check" is every tick whose check reached the store (it also keeps the board's
    heartbeat green); "last work" is the log, touched only by ticks that found work or
    failed. A recent check with old work is an idle board; an old check is a dead job.
    """
    info = _job.job_status(label=_job.RECEIVER_LABEL)
    return "\n".join(
        [
            *_whenthen_status_lines(info),
            f"label      {info['label']}",
            f"platform   {'supported' if info['platform_supported'] else 'NOT macOS'}",
            _plist_line(info),
            f"loaded     {info['loaded']}",
            f"last check {_age(info['last_check'])}",
            f"last work  {_age(info['last_write'])}",
            f"log        {info['log']}",
            *_pinned_warning(info),
        ]
    )


def published(*, limit: int = 20, session: str = None) -> str:
    """What your agents handed you lately: recent annals documents, with their sessions.

    Reads `annals ls`; a missing annals prints why instead of an empty list, because
    "nothing published" and "could not look" are different answers.
    """
    report = tools.published(limit=limit, session=session)
    if not report["listed"]:
        return f"(could not list documents: {report['error']})"
    if not report["rows"]:
        return "(no published documents)"
    return "\n".join(
        f"{r['when'][:16].replace('T', ' '):<17} {r['session'][:16]:<17}{r['title'][:50]:<52}{r['url']}"
        for r in report["rows"]
    )


def _words(raw: str | None) -> list[str] | None:
    return [w for w in (raw or "").replace(",", " ").split() if w] or None


def board_gather(
    *,
    out: str = None,
    owners: str = None,
    exclude_owners: str = None,
    exclude_repos: str = None,
    searches: str = None,
    review_prs: bool = False,
    all_kinds: bool = False,
    limit: int = 1000,
) -> str:
    """Gather every open item that asks something of you, across owners (the board's input).

    Sweeps `manual-task` per owner with no 50-row cap. `--searches decide,needs-user,agent-decided`
    adds the title/body searches, `--review-prs` the PRs waiting on your review, and
    `--all-kinds` all of them. `--exclude-repos 'acme/secret-*'` takes globs. Writes
    the result to `--out` as JSON, or prints it. Read-only.
    """
    from openloops.tasks import DFLT_SEARCHES

    report = tools.board_gather(
        owners=_words(owners),
        exclude_owners=_words(exclude_owners),
        exclude_repos=_words(exclude_repos),
        searches=list(DFLT_SEARCHES) if all_kinds else _words(searches),
        review_prs=review_prs or all_kinds,
        limit=limit,
        out=out,
    )
    if not out:
        return json.dumps(report, ensure_ascii=False, indent=1)
    head = f"gathered {report['counts']['total']} items from {len(report['owners'])} owners -> {report['path']}"
    if report["saturated"]:
        head += f"\n  saturated (more exist than were listed): {', '.join(report['saturated'])}"
    if not report["listed"]:
        head += f"\n  ? incomplete - {report['error']}"
    return head


def board_enrich(work_dir: str, *, enriched: str = None, publish_to: str = None) -> str:
    """Fold classifier-brief records into the live board: one command after the brief.

    `ol board-enrich WORK --enriched 'WORK/batches/out_*.json'` overlays the records the
    classifier brief wrote onto the live `WORK/board/tasks.json` (a record wins over the
    heuristic one), takes the folded ids out of `WORK/new-items.json`, rebuilds with the
    board's saved settings (an edited `kit.html` is kept) and publishes as `board-refresh`
    does (`--publish-to DIR|host:DIR`, saved). A record whose item closed while the
    classifier ran is skipped, never brought back. Never run it while a refresh runs.
    """
    if not enriched:
        raise SystemExit("give --enriched 'WORK/batches/out_*.json'")
    result = tools.board_enrich(
        work_dir=work_dir, enriched=_words(enriched), publish_to=publish_to
    )
    head = (
        f"folded {len(result['folded'])} classifier records into the board "
        f"({result['tasks']} tasks, {result['remaining']} still waiting in new-items.json)"
    )
    if result["skipped"]:
        head += f"\n  skipped {len(result['skipped'])}: no longer on the board"
    if result["needs_republish"]:
        head += (
            "\n  needs_republish: True (an Artifact board: republish it from a session)"
        )
    return head


def board_refresh(
    work_dir: str,
    *,
    owners: str = None,
    exclude_owners: str = None,
    exclude_repos: str = None,
    run_specs: str = None,
    run_extras: str = None,
    publish_to: str = None,
    force: bool = False,
    checks: bool = False,
    no_checks: bool = False,
    pile: str = None,
    pile_only: bool = False,
) -> str:
    """Rebuild WORK_DIR/board if any item opened, closed or was retitled since the last build.

    The model-free rebuild for a timer (`ol install-refresh-job WORK_DIR`): gathers every
    kind of open item, compares ids with the live `tasks.json`, and rebuilds only on a
    change (of an item, or of the page, your run specs or the board's settings), keeping
    the records of items still open. New items get the heuristic record and accumulate in WORK_DIR/new-items.json for a classifier-brief pass. The board's
    settings come from its `board.json` (build it once by hand first). Flags given are
    saved in WORK_DIR/refresh.json and reused when absent. `--publish-to DIR|host:DIR`
    copies the files whenever they differ from what was last published. Closing over
    half the board is refused (`--force` overrides): those closes are withheld and named,
    while additions and retitles still apply (a partial rebuild, exit 0). Exits 1 when
    the sweep was incomplete, a refused close left nothing else to apply, or publishing
    failed. `--checks` (saved; `--no-checks` undoes it) also reads each manual task's last
    check ("checked 2 d ago: still needed") and the stale-command flag from your own
    comments, so each card can show them, on every later refresh too. `--pile on`
    (saved; `--pile off` undoes it) also puts your open captures beside the board, for the
    Pile page it links to: the pile's words then travel wherever
    the board is published. `--pile-only` (alone) writes and publishes just that list, with
    no sweep and no rebuild: the receiver job does the same every few minutes.
    """
    from openloops.board_refresh import PublishError

    if pile_only:
        others = (owners, exclude_owners, exclude_repos, run_specs, run_extras)
        if any((*others, publish_to, force, checks, no_checks, pile)):
            raise SystemExit("--pile-only goes alone: it uses the saved settings")
        return _refresh_pile_only(work_dir)

    if pile not in (None, "on", "off"):
        raise SystemExit("--pile is on or off")
    if checks and no_checks:
        raise SystemExit("--checks and --no-checks: pick one")

    try:
        result = tools.board_refresh(
            work_dir=work_dir,
            owners=_words(owners),
            exclude_owners=_words(exclude_owners),
            exclude_repos=_words(exclude_repos),
            run_specs=run_specs,
            run_extras=run_extras,
            publish_to=publish_to,
            force=force,
            **({"checks": bool(checks)} if checks or no_checks else {}),
            **({"pile": pile == "on"} if pile else {}),
        )
    except PublishError as exc:
        print(f"ol: {exc}", file=sys.stderr)
        sys.exit(1)
    if result.get("not_compared"):
        print(result["not_compared"], file=sys.stderr)
    if result["status"] in ("incomplete", "refused"):
        print(f"board left as it was: {result['reason']}", file=sys.stderr)
        sys.exit(1)
    if result["rebuilt"]:
        head = (
            f"rebuilt the board: {result['tasks']} tasks (+{result['added']} opened, "
            f"-{result['closed']} closed, {result['kept']} kept, "
            f"{result['updated']} retitled)"
        )
    else:
        head = f"board left as it was: {result['reason']}"
    if result.get("refused_closes"):
        head += (
            f"\n  partial: {result['refused_closes']} closes refused and withheld (a "
            f"mass close); if they are really closed, run `{result['remedy']}`"
        )
    if result["withheld"]:
        head += f"\n  {result['withheld']} unseen items kept: the sweep was saturated"
    if "pile" in result:
        held = result.get("pile_held")
        line = f"  pile: {result['pile']}" + (
            f" (held {held}: they look like they hold a credential; see `ol pile`)"
            if held
            else ""
        )
        if str(result["pile"]).startswith("error"):
            print(line.strip(), file=sys.stderr)
        head += "\n" + line
    if result.get("pile_note"):
        head += f"\n  {result['pile_note']}"
    if result["published"]:
        head += "\n  published"
    if result["needs_republish"]:
        head += (
            "\n  needs_republish: True (an Artifact board: republish it from a session)"
        )
    if result.get("needs_enrichment"):
        head += f"\n  {result['needs_enrichment']} new items have only the heuristic record: {result['new_items']}"
    if result["saturated"]:
        head += f"\n  saturated: {', '.join(result['saturated'])}"
    if result.get("not_compared"):
        head += f"\n  {result['not_compared']}"
    if str(result.get("pile", "")).startswith("error") or result.get("not_compared"):
        print(head)
        sys.exit(1)  # the rest went out; this did not: the timer's log says so
    return head


def _refresh_pile_only(work_dir: str) -> str:
    """`ol board-refresh WORK --pile-only`: what it did, or exit 1 with why not."""
    from openloops.board_refresh import PublishError

    try:
        result = tools.board_refresh_pile(work_dir=work_dir)
    except PublishError as exc:
        raise SystemExit(f"ol: {exc}") from exc
    if result["status"] == "skipped":
        raise SystemExit(f"pile left as it was: {result['reason']}")
    if result["status"] == "error":
        raise SystemExit(f"pile: {result['pile']}")
    held = f" (held {result['pile_held']})" if result["pile_held"] else ""
    published = ", published" if result["published"] else ""
    return f"pile {result['status']}: {result['pile']} captures{held}{published}"


def refresh_status(work_dir: str, *, json_out: bool = False) -> str:
    """Is the board rebuild job alive, and is the board where it should be?

    Reads WORK_DIR/refresh.json and the job: installed, loaded, when the last tick ran
    and what it did, when tasks.json last changed, whether the published copy is the
    local one, how many items await enrichment. Reads files only.
    """
    row = tools.refresh_status(work_dir=work_dir)
    if json_out:
        return json.dumps(row, indent=1)
    published = {None: "nowhere to publish", True: "yes", False: "NO: differs"}[
        row["published"]
    ]
    return "\n".join(
        [
            f"rebuild job: {'installed' if row['installed'] else 'NOT installed'}"
            + (f" ({row['scheduled_by']})" if row.get("scheduled_by") else "")
            + (f", loaded: {row['loaded']}" if row["loaded"] is not None else ""),
            f"last tick: {row['last_run'] or 'never'} ({row['last_status'] or '-'})",
            f"last rebuild: {row['last_rebuild'] or 'never'}, {row['tasks']} tasks",
            f"published copy is the local one: {published}",
            f"items awaiting enrichment: {row['pending_enrichment']}",
            *(
                [f"mass closes withheld: {row['refused_closes']}"]
                if row["refused_closes"]
                else []
            ),
        ]
    )


def blocking_nudge(*, at: str = "09:00") -> str:
    """One daily count-only reminder while a manual task blocks other work (for a timer).

    Says how many tasks block how many issues and how old the oldest is, never which.
    Makes none for a task that blocks nothing, and withdraws it when the last blocking
    task closes. Idempotent.
    """
    row = tools.blocking_nudge(at=at)
    if row.get("unread"):
        return "blocking edges could not be read: nothing changed"
    if not row["tasks"]:
        return f"no manual task blocks anything; withdrew {len(row['closed'])}"
    what = f"{row['tasks']} task(s) block {row['blocked']} issue(s), oldest {row['oldest_days']:.0f}d"
    return what + (
        f"; reminder {row['made']} made" if row["made"] else "; one is pending"
    )


def board_classify(*candidates: str, out: str = None, enriched: str = None) -> str:
    """Classify gathered items into task records (deterministic heuristic, no model).

    `--enriched 'batches/out_*.json'` overlays records written by the classifier
    brief, which win over the heuristic record for the same item.
    """
    report = tools.board_classify(
        candidates=list(candidates), enriched=_words(enriched), out=out
    )
    if not out:
        return json.dumps(report["records"], ensure_ascii=False, indent=1)
    figures = "  ".join(f"{k}: {v}" for k, v in report["counts"].items())
    return f"wrote {report['counts']['total']} records to {report['path']}\n  {figures}"


def board_build(
    out_dir: str,
    *records: str,
    candidates: str = None,
    reviews: str = None,
    run_specs: str = None,
    run_extras: str = None,
    title: str = "Phone Task Board",
    session: str = None,
    read_only_orgs: str = None,
    machine: str = None,
    store: str = "artifact",
    api: str = None,
    moved_to: str = None,
    links: str = None,
) -> str:
    """Build the phone task board (page + tasks.json + runs.json) into OUT_DIR from RECORDS.

    Publish the directory as an Artifact with the `db` capability, or with
    `--store http --api <base>` serve it yourself beside a board store API (see
    `openloops.board_store`). `--moved-to URL` builds a page that forwards to a new
    board. `--reviews 'batches/rev_*.json'` sets only the `review` of matching records
    from `{id, review}` files. `--links FILE` (JSON: a list of `{"name", "url"}` or a
    name-to-address object; `https://` or `/path` only) puts a row of links to sibling
    pages in the header and keeps them in board.json. The `openloops-phone-board` skill covers publishing and the receiving side.
    """
    result = tools.board_build(
        records=list(records),
        out_dir=out_dir,
        candidates=_words(candidates),
        reviews=_words(reviews),
        run_specs=run_specs,
        run_extras=run_extras,
        title=title,
        session=session,
        read_only_orgs=_words(read_only_orgs),
        machine=machine,
        store=store,
        api=api,
        moved_to=moved_to,
        links=links,
    )
    runs = ", ".join(f"{r['key']} {r['items']}" for r in result["runs"]) or "none"
    return f"wrote {result['tasks']} tasks to {result['out_dir']}\n  runs: {runs}"


def _loop_line(row: dict) -> str:
    from openloops import remind as _remind
    from openloops.loops import to_utc

    when = "-"
    if row.get("remind_at"):
        zone = _remind.RemindSettings.from_env().zone
        when = f"{_remind.local(to_utc(row['remind_at']), zone):%Y-%m-%d %H:%M}"
    flags = ("armed " if row.get("armed") else "") + (
        "" if row.get("reveal") else "hidden"
    )
    return f"{row['id']:<22} {row['state']:<15} {when:<17} {row['title']}  [{flags.strip()}]"


def remind(
    title: str,
    *,
    when: str = None,
    due: str = None,
    reveal: bool = False,
    source: str = None,
    daily_cap: int = 0,
    place: str = None,
    waiting_on: str = None,
    until_done: bool = False,
    issue: str = None,
    idempotency_key: str = None,
    link: list[str] = None,
) -> str:
    """Remind me of TITLE at WHEN: a push to the phone, even if this machine sleeps.

    --until-done: keep coming back after each push (daily at that time, every 3 days
    after a week) until `ol done ID`; --issue owner/repo#N also ends it once that issue
    is closed. Without WHEN it first comes at OPENLOOPS_REMIND_MORNING (default 09:00).

    WHEN is a duration (20m, 3h, 2d, 1h30m) or a time (15:30, 2026-11-20,
    2026-11-20T09:00; naive means OPENLOOPS_TZ or this machine's zone). Within three days
    the push is scheduled on ntfy at once; further out, the hourly tick
    (`ol install-remind-job`) schedules it when it comes within three days. The push says
    only "a reminder is due" unless --reveal: ntfy.sh is a public relay, so reveal short
    labels only, never names, clients or secrets. Prints the one-line echo to repeat.
    `--daily-cap N` refuses a new reminder once N came from the same `--source` in the
    last 24 hours (a surface a model drives pins it). `--place someday` (or another of
    `ol method`'s lists) files it there instead of Next; `--place waiting` needs
    `--waiting-on WHO`. `--idempotency-key K` makes a retry safe: the same key prints the
    reminder the first call made (no second push); the same key with another title or
    time is refused.

    `--link A B` (after TITLE) says what it is about: an https address, owner/repo#N, or
    LABEL=one of these ("The digest=https://..."). The reminder shows them to tap, on
    private channels only, never on ntfy. References in TITLE are found by themselves; a
    `no address` line names one that was not: give it with `ol loop-link ID ADDRESS`.
    """
    row = tools.remind(
        title,
        when=when,
        due=due,
        reveal=reveal,
        source=source,
        daily_cap=daily_cap or None,
        place=place,
        waiting_on=waiting_on,
        until_done=until_done,
        issue=issue,
        idempotency_key=idempotency_key,
        links=link,
    )
    return (
        f"{row['id']}: {row['title']}\n  {row['echo']}"
        + _until_line(row)
        + _links_lines(row)
    )


def _links_lines(row: dict) -> str:
    lines = [
        f"\n  opens: {x.get('label', '') and x['label'] + ': '}{x['url']}"
        for x in row.get("links") or ()
    ] + [
        f"\n  no address for {m['words']!r}: {m['why']}; add it: "
        f"ol loop-link {row['id']} ADDRESS"
        for m in row.get("links_missing") or ()
    ]
    return "".join(lines)


def loop_link(ref: str = None, *links: str, every: bool = False) -> str:
    """Give open loop REF the addresses it lacks, so its reminder has something to tap.

    LINKS are https addresses, owner/repo#N, or LABEL=one of these; what the loop's title
    mentions is found by itself. The reminder already in Apple Reminders changes its words
    in place: no new alert, no new time, nothing marked done; a channel that would alert
    again keeps its old words. `--every` does all open loops instead of one, from their
    titles. Running it again changes nothing that is right.
    """
    if every == bool(ref):
        raise ValueError("name one loop, or --every")
    rows = tools.relink()["loops"] if every else [tools.loop_link(ref, list(links))]
    lines = []
    for row in rows:
        lines.append(f"{row['id']}: {row['title']}" + _links_lines(row))
        lines += [
            f"  {c['channel']}: "
            + ("changed in place" if c["amended"] else c["why"] or "already right")
            for c in row.get("copies") or ()
        ]
        if row.get("error"):
            lines.append(f"  FAILED: {row['error']}")
    print("\n".join(lines) or "(no open loops)")
    if any(r.get("error") for r in rows):
        raise SystemExit(1)


def _until_line(row):
    if not row.get("repeat"):
        return ""
    end = (row.get("done_when") or {}).get("issue")
    return (
        f"\n  comes back after each push until {end + ' closes or ' if end else ''}"
        f"`ol done {row['id']}`"
    )


def until_done(ref: str, *, issue: str = None) -> str:
    """Make open loop REF come back until it is done: after each push it re-arms (daily at
    that time of day, every 3 days after a week), the push saying how often it has asked.
    --issue owner/repo#N also ends it when that issue is closed. `ol done REF` drops it."""
    row = tools.until_done(ref, issue=issue)
    return f"{row['id']}: {row['title']}\n  {row['echo']}" + _until_line(row)


def loops(*, state: str = "open", sort: str = "soonest", json_out: bool = False) -> str:
    """List loops, soonest first: open (default), closed, all, or one state.

    `--sort returns` lists first the loops whose want came back most often (#361)."""
    rows = tools.loops(state=state, sort=sort)["loops"]
    if json_out:
        return json.dumps(rows, indent=1)
    return (
        "\n".join(
            _loop_line(r)
            + (f"  (came back {r['returns']}x)" if r.get("returns") else "")
            for r in rows
        )
        or f"(no {state} loops)"
    )


def loop(ref: str, *, json_out: bool = False) -> str:
    """Show one loop: by id, a unique prefix or its last part (the short id a hidden
    reminder's push shows), with its log. `ol done REF` closes it."""
    row = tools.loop(ref)
    if json_out:
        return json.dumps(row, indent=1)
    lines = [_loop_line(row)]
    for key in ("list", "project", "due", "done_when", "source"):
        if row.get(key):
            lines.append(f"  {key}: {row[key]}")
    if row.get("links"):
        lines.append(_links_lines(row).lstrip("\n"))
    lines += [
        f"  {e.get('at', '')}  {e.get('event', '')}  {e.get('note') or ''}".rstrip()
        for e in row["log"][-5:]
    ]
    lines.append(f"  close it: ol done {row['id']}")
    return "\n".join(lines)


def loop_returned(ref: str, *, source: str, by: str = "owner") -> str:
    """Record on loop REF that --source (a later capture's URL) asked for it again.

    One `returned` event in the loop's log, signed `--by` (the plan step's `by`); nothing
    else changes. A loop that is no longer open is refused. The pile's `repeat`
    plan names this step. `ol loops --sort returns` lists the loops that came back most."""
    row = tools.loop_returned(ref, source=source, by=by)
    said = "recorded" if row["recorded"] else "already recorded"
    return f"{row['id']}: {row['title']}\n  {said}: came back {row['returns']}x"


#: `ol done <task>` exit statuses: 0 closed, 1 refused, 2 reported but left open
#: (the check fails, or there is none), 3 `gh` failed (retry), so a script can tell
#: "closed" from "not yet" from "try again".
_TASK_EXIT = {"closed": 0, "refused": 1, "error": 3}
_TASK_NOT_CLOSED = 2


def _no_task_from_surface(ref: str, only_source: str | None) -> None:
    if only_source is not None:
        raise SystemExit(
            f"{ref} is a manual task, and --only-source {only_source} may touch only that "
            "surface's own reminders: report a task at the Mac"
        )


def done(
    ref: str,
    *,
    note: str = None,
    only_source: str = None,
    dry_run: bool = False,
    outcome: str = "done",
    by: str = "",
    json_out: bool = False,
) -> str | None:
    """Close loop REF (an id or a unique prefix) as done; cancels its scheduled push.

    REF may be a manual task (owner/repo#N, owner/repo/N or its URL): its Verify check
    runs, and the issue is closed only if it passes (one comment says so, and its
    reminder loops close too); on a fail it stays open, marked `attempted`. A task with
    no check is left for you to close. --dry-run says what would happen to a task and
    writes nothing. `--outcome blocked|needs-owner` reports instead that the task could
    not be finished: one comment (--note says why), no check, nothing closed, so a
    browser agent or a script can say so on the record; `--by WHO` names who reports. The same report (same outcome) repeated on the same UTC day posts nothing new; another day, or another outcome, is a new report and posts one comment. The line and `--json` name the issue's title (untrusted text, scrubbed to one line). Exit 0 closed, 1 refused, 2 left open, 3 gh failed (retry).
    `--only-source NAME` touches only a loop set with `--source NAME` (a surface's own).
    """
    if tools.is_task_ref(ref):
        _no_task_from_surface(ref, only_source)
        if note and outcome == "done":
            raise SystemExit(
                "--note is for a loop, or for --outcome blocked|needs-owner; a done "
                "task's comment says what its check returned"
            )
        from openloops.closer import TASK_OUTCOMES

        if outcome not in TASK_OUTCOMES:
            raise SystemExit(f"--outcome is {', '.join(TASK_OUTCOMES)}")
        row = tools.task_done(
            ref, outcome=outcome, by=by, note=note or "", dry_run=dry_run
        )
        if row["action"] == "closed" and not dry_run:
            row["unblocks"] = tools.task_unblocks(
                ref, closed_loops=row.get("loops_closed") or []
            )  # what it freed, as data
        if json_out:
            print(json.dumps(row, indent=1))
        else:
            act = row["action"]
            would = (
                "would be "
                if dry_run and act in ("closed", "attempted", "reported")
                else ""
            )
            loops = (
                f"; closed loop(s) {', '.join(row['loops_closed'])}"
                if row.get("loops_closed")
                else ""
            )
            named = f" [title: {row['title']}]" if row.get("title") else ""
            print(f"{row['ref']}: {would}{act}: {row['reason']}{loops}{named}")
            for line in _unblocks_lines(row.get("unblocks")):
                print(line)
        status = _TASK_EXIT.get(row["action"], _TASK_NOT_CLOSED)
        if dry_run and row["action"] != "refused":
            status = 0
        if status:
            sys.exit(status)
        return None
    if dry_run:
        raise SystemExit("--dry-run is for a manual task (owner/repo#N)")
    if outcome != "done" or by:
        raise SystemExit("--outcome and --by are for a manual task (owner/repo#N)")
    row = tools.done(ref, note=note, only_source=only_source)
    if json_out:
        return json.dumps(row, indent=1)
    warning = f"\n  note: {row['warning']}" if row.get("warning") else ""
    return f"done: {row['id']} {row['title']}{warning}"


def in_flight(
    *,
    owners: str = None,
    stale_days: int = DFLT_CLAIM_STALE_DAYS,
    json_out: bool = False,
) -> str:
    """The issues claimed In progress on GitHub, who holds each, and the stale claims.

    The GitHub side of "in flight" (`ol` shows live sessions): one search per owner for
    the native status In progress, each issue's holder read from the claim comment a
    session left (only comments by your own login count). A claim is stale when no live
    claim holds it and nothing happened for `--stale-days` (default 14). Read-only.
    """
    report = tools.in_flight(
        owners=[o for o in (owners or "").replace(",", " ").split()] or None,
        stale_days=stale_days,
    )
    if json_out:
        return json.dumps(report, indent=1)
    if not report["listed"]:
        return "could not read the claims: " + "; ".join(report["errors"])
    lines = [
        f"{r['ref']}  {r['state']}  "
        + (", ".join(h["session"][:8] for h in r["holders"]) or "-")
        + f"  {r['age_days']}d  {r['title'][:60]}"
        for r in report["rows"]
    ]
    c = report["counts"]
    lines.append(
        f"{c['in_flight']} in flight: {c['claimed']} claimed, "
        f"{c['unexplained']} unexplained, {c['stale']} stale"
    )
    return "\n".join(lines + [f"could not read: {e}" for e in report["errors"]])


def vetoes(
    *,
    days: int = 30,
    owners: str = None,
    login: str = None,
    json_out: bool = False,
) -> str:
    """How you answered the decisions agents made on their own (ADR-010).

    Each `agent-decided` issue your login (`--login`, default the one `gh` is signed in
    as) opened in the last `--days` (default 30) is kept, vetoed (the board's Keep or
    Veto, read from the receiver's comment), commented by hand (read those: a veto can be
    written by hand), closed with no answer, or unanswered. The veto rate, vetoed over
    kept and vetoed, is the evidence for tightening or loosening what agents may decide.
    Read-only.
    """
    report = tools.vetoes(
        days=days,
        owners=[o for o in (owners or "").replace(",", " ").split()] or None,
        login=login,
    )
    if json_out:
        return json.dumps(report, indent=1)
    if not report["listed"]:
        return "could not read the decisions: " + (
            "; ".join(report["errors"]) or "no owner to read"
        )
    c = report["counts"]
    rate = report["veto_rate"]
    lines = [f"{r['ref']}  {r['state']}  {r['title'][:60]}" for r in report["rows"]]
    lines.append(
        f"{c['total']} decided since {report['since']}: {c['kept']} kept, "
        f"{c['vetoed']} vetoed, {c['hand']} commented by hand (read them), "
        f"{c['closed']} closed with no answer, "
        f"{c['unanswered']} unanswered; veto rate "
        + (f"{rate:.0%} of answered" if rate is not None else "- (none answered)")
    )
    if c["not_owner"]:
        lines.append(f"{c['not_owner']} labelled by someone else, not counted")
    return "\n".join(lines + [f"could not read: {e}" for e in report["errors"]])


def _unblocks_lines(plan: dict | None) -> list[str]:
    """The lines ``ol done`` adds after a close: what it freed (empty when nothing)."""
    if not plan:
        return []
    lines = [
        f"  unblocks {row['ref']}: "
        + {
            True: "now free",
            False: "still blocked by " + ", ".join(row["other_blockers"] or ()),
            None: "other blockers unknown",
        }[row["free"]]
        for row in plan["blocked"]
    ]
    if plan["loops"]:
        lines.append(f"  loops that pointed at it: {', '.join(plan['loops'])}")
    lines += [f"  could not read: {e}" for e in plan["errors"]]
    return lines


def unblocks(ref: str, *, json_out: bool = False) -> str:
    """What closing manual task REF frees up, as data: the open issues it blocks (GitHub's
    blocked-by edges, else the body's `**Blocks:**` line), whether each is now free of
    other blockers, and the open loops that pointed at it. Reads only; tells nobody
    (ADR-015 section 5). `ol done` prints the same after it closes a task."""
    plan = tools.task_unblocks(ref)
    if json_out:
        return json.dumps(plan, indent=1)
    lines = _unblocks_lines(plan) or [f"{plan['ref']} blocks no open issue"]
    return "\n".join([plan["ref"], *lines])


def sweep_close(
    *, close: bool = False, recheck: bool = False, json_out: bool = False
) -> str:
    """The sweep for tasks nobody reported (ADR-015 section 6): re-check every open
    manual task, remember what its check said, and say which look done.

    With --close, a task closes only when an agent filed it, it is the person's own, its
    check failed once since filing and then passed twice some minutes apart; every other
    passing task is listed as "looks done" with what is missing. Without --close nothing
    is written to GitHub. --recheck also lists the tasks closed in the last week whose
    check fails now or gives no answer. Run it from a periodic job to have the passes counted."""
    from openloops import sweep_close as sweeper

    try:
        result = sweeper.sweep_and_close(close=close)
    except BlockingIOError as exc:
        return f"({exc}: try again when it ends)"
    if recheck:
        result["reopen_candidates"] = sweeper.recheck_closed()
    if json_out:
        return json.dumps(result, indent=1)
    lines = [f"? {result['incomplete']}"] if result.get("incomplete") else []
    for row in result["rows"]:
        if row["decision"] == sweeper.CLOSE:
            done = row["action"] if close else "would close (pass --close)"
            lines.append(f"{row['ref']}  {done}  {row['title']}")
        elif row["action"] == "error":
            lines.append(f"{row['ref']}  error ({row['reason']})  {row['title']}")
        elif row["decision"] == sweeper.LOOKS_DONE:
            why = "; ".join(row["missing"])
            lines.append(f"{row['ref']}  looks done ({why})  {row['title']}")
    for row in result.get("reopen_candidates", ()):
        said = (
            f"? ({row['evidence']})"
            if row["state"] == "?"
            else "closed, but its check fails now"
        )
        lines.append(f"{row['ref']}  {said}  {row['title']}".rstrip())
    return "\n".join(lines) or "(no task looks done)"


def lint_body(path: str = "-", *, json_out: bool = False) -> str:
    """Check a manual-task issue body before posting it: PATH is a file; with none, the body is read from stdin.

    Says what would stop its `**Verify:**` check from ever running: no Verify field, or a
    command the write guard refuses. Exit 0 when the body is fine, 1 when not. Reads only.
    """
    import sys
    from pathlib import Path

    text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    result = tools.lint_body(text)
    out = (
        json.dumps(result, indent=1)
        if json_out
        else "\n".join(result["problems"] or ["ok"])
    )
    if result["problems"]:
        print(out)
        raise SystemExit(1)
    return out


def browser_ask(*files: str, place: str = "reply", json_out: bool = False) -> str:
    """Does a text hand a person steps in a browser, with no prompt to paste? (ADR-029)

    FILE is the text (one file); with none, or `-`, it is read from stdin. `--place` says where it goes:
    `reply`, `issue`, `comment`, `page`, `note`, or `pr` (whose readers are reviewers).
    Exit 1 when a Browser prompt is owed (`decision: ask`), else 0; 2 for a bad argument.
    `ol browser-prompt` writes the prompt; `**Browser prompt:** none: <reason>` in the text
    says that none is due. Reads only.
    """
    import sys
    from pathlib import Path

    if len(files) > 1:
        raise ValueError("one text at a time")
    path = files[0] if files else "-"
    text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    read = tools.browser_ask(text, place=place)
    if json_out:
        out = json.dumps(read, indent=1)
    elif read["decision"] == "pass":
        out = "ok"
    else:
        out = "\n".join(
            [
                f"{read['decision']}: browser steps with no Browser prompt "
                f"({read['verdict']}, {', '.join(read['why'])})",
                *(f"  {step}" for step in read["steps"]),
                read["advice"],
            ]
        )
    if read["decision"] == "ask":
        print(out)
        raise SystemExit(1)
    return out


def browser_prompt(
    goal: str,
    start: str,
    *steps: str,
    if_lost: str = "",
    signed_in: str = "",
    done_when: str = "",
) -> str:
    """Write a Browser prompt from the one template: what a person pastes into Claude in Chrome.

    GOAL is the end state, START the deepest https:// page, each STEP one action with its
    exact values. `--if-lost` is the click path to START, `--signed-in` the account the page
    must show, `--done-when` what it shows once done. Prints the `**Browser prompt:**` field
    with its fenced block; the stop rules (passwords, codes, final consent) are always there.
    """
    return tools.browser_prompt(
        goal,
        start,
        list(steps),
        if_lost=if_lost,
        signed_in=signed_in,
        done_when=done_when,
    )


def task_scrub(
    *files: str, paths_reviewed: bool = False, path_variables: str = None
) -> str:
    """Make the drafts in FILES (a title, a body, a comment) safe to publish, in place.

    Home paths become `~`. A credential, any other absolute path, or a template
    placeholder nobody filled in refuses them all: exit 1, nothing rewritten.
    --paths-reviewed: you looked, and the absolute paths left are not local ones.
    --path-variables PP,WORK: write `$PP` for the folder that variable names (one below
    your home folder).
    """
    from openloops.draft import DraftRefused, clean_files, folder_names

    if not files:
        raise SystemExit("ol task-scrub: name the files to publish")
    names = [name.strip() for name in (path_variables or "").split(",")]
    try:
        clean_files(
            files,
            folders=folder_names(names),
            paths_reviewed=paths_reviewed,
        )
    except (DraftRefused, OSError) as refused:
        hint = "\n(--paths-reviewed, if none of them is a local path)"
        said = f"{refused}{hint if 'absolute paths' in str(refused) else ''}"
        raise SystemExit(f"REFUSED: {said}") from None
    return "ok"


def task_lint(
    *refs: str,
    body_file: str = None,
    ref: str = None,
    json_out: bool = False,
    body_out: str = None,
    fix: bool = False,
    dry_run: bool = False,
    all: bool = False,
    owners: str = None,
    exit_zero_on_findings: bool = False,
) -> str:
    """Check a manual-task body against ADR-024, and repair what needs no judgement.

    `ol task-lint OWNER/REPO#N` reads the issue; `--body-file FILE|-` checks a draft (add
    `--ref REF` to check its Run line too). `--json` prints the findings as data.
    `--body-out FILE` writes the repaired body (nothing is written to GitHub). `--fix`
    writes the repairs to the issue (the Run it section, an inline Run it command moved into
    its block, the marker last, stop rules, a drafted Browser prompt), then adds the task
    labels the body gives (`do/run`, `do/hands`, ...; add-only): additive, idempotent,
    under the closer's five conditions, no comment.
    `--dry-run` (with `--fix`) says what would be repaired and writes nothing. `--all` checks every open manual task across your owners (`--owners a,b`); with `--fix`
    it repairs each one it may. Exit 0: no error-level finding; 1: errors; 2: could not read.
    `--exit-zero-on-findings` makes a scheduled sweep tell the two apart: error-level findings
    still print but exit 0, so only a failed run (exit 2, or a crash) reads as failed.
    """
    import sys
    from pathlib import Path

    from openloops import closer
    from openloops.obligations import GhUnavailable

    target = refs[0] if refs else None
    if len(refs) > 1:
        raise ValueError("one issue at a time")
    if fix and body_file:
        raise ValueError("--fix repairs an issue on GitHub: give REF, not --body-file")
    owner_list = [o for o in (owners or "").replace(",", " ").split()] or None
    if all:
        relist_failed = False
        report = tools.task_lint_all(owners=owner_list)
        if not report["listed"]:
            print(f"could not list: {report['error']}", file=sys.stderr)
            raise SystemExit(2)
        if fix:
            report["fixed"] = []
            for row in report["rows"]:
                if not any(f["repair"] == "auto" for f in row["findings"]):
                    continue
                done = closer.repair_body(row["ref"], dry_run=dry_run)
                report["fixed"].append(done)
                said = (
                    f"{done.get('reason', '')} {done.get('labels_error', '')}".lower()
                )
                if (
                    "rate limit" in said
                ):  # GitHub's secondary limit: stop, run again later
                    report["stopped"] = "GitHub rate limit: run it again later"
                    break
            if not dry_run and any(r["action"] == "repaired" for r in report["fixed"]):
                again = tools.task_lint_all(
                    owners=owner_list
                )  # the exit code is what is left
                if again["listed"]:
                    report = {**again, "fixed": report["fixed"]}
                else:
                    relist_failed = True
        out = json.dumps(report, indent=1) if json_out else _task_lint_all_lines(report)
        failed = relist_failed or _repair_failed(report.get("fixed"))
        if any(row["errors"] for row in report["rows"]) or failed:
            print(out)
            if exit_zero_on_findings and not failed:
                return None
            raise SystemExit(2 if failed and exit_zero_on_findings else 1)
        return out
    try:
        if body_file:
            text = (
                sys.stdin.read()
                if body_file == "-"
                else Path(body_file).read_text(encoding="utf-8")
            )
            result = tools.task_lint(ref, body=text)
        elif target:
            result = tools.task_lint(target)
            ref = result["ref"]
        else:
            raise ValueError("give an issue (OWNER/REPO#N), --body-file FILE or --all")
        if body_out:
            from openloops.task_lint import repair_task

            source = text if body_file else tools._view_issue(ref)["body"]
            Path(body_out).write_text(
                repair_task(source, ref or "").body, encoding="utf-8"
            )
        if fix and not body_file:
            row = closer.repair_body(ref, dry_run=dry_run)
            result["fixed"] = row
            if row["action"] == "repaired":
                result = {**tools.task_lint(ref), "fixed": row}
    except GhUnavailable as exc:
        print(f"could not read {target or ref}: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    out = json.dumps(result, indent=1) if json_out else _task_lint_lines(result)
    failed = _repair_failed(result.get("fixed"))
    if not result["ok"] or (failed and exit_zero_on_findings):
        print(out)
        if exit_zero_on_findings and not failed:
            return None
        raise SystemExit(2 if failed and exit_zero_on_findings else 1)
    return out


def _repair_failed(fixed) -> bool:
    """True when a repair that was tried did not write (`action == "error"`): a failed run, not a finding."""
    rows = [fixed] if isinstance(fixed, dict) else (fixed or [])
    return any(r.get("action") == "error" for r in rows)


def _task_lint_lines(result: dict) -> str:
    lines = [f"{f['level']} {f['code']}: {f['message']}" for f in result["findings"]]
    fixed = result.get("fixed")
    if fixed:
        lines.append(f"fix: {_fix_said(fixed)}")
    return "\n".join(lines or ["ok"])


def _fix_said(fixed: dict) -> str:
    """What a repair did, in one line: every label it moved or could not move is named."""
    said = f"{fixed['action']}: {fixed['reason']}"
    moved = [f"+{n}" for n in fixed.get("labels_added") or ()]
    moved += [f"-{n}" for n in fixed.get("labels_swapped") or ()]
    if moved and not said.endswith(labels := "labels: " + ", ".join(moved)):
        said += f"; {labels}"
    if error := fixed.get("labels_error"):
        said += f"; labels not changed: {error}"
    return said


def _task_lint_all_lines(report: dict) -> str:
    lines = [
        f"{report['checked']} open manual tasks checked, {len(report['rows'])} with findings"
    ]
    lines += [f"  {code}: {n}" for code, n in report["counts"].items()]
    for row in report["rows"]:
        lines.append(f"{row['ref']}  " + " ".join(f["code"] for f in row["findings"]))
    lines += [f"fix {r['ref']}: {_fix_said(r)}" for r in report.get("fixed", ())]
    return "\n".join(lines)


def run_line_fix(ref: str, *, body_out: str | None = None) -> str:
    """Put a manual task's lost `**Run it:**` line back (#299): prints the repaired body.

    `ol owed` flags an open manual task that asks for a command and names its check but
    lost the line (`run_line_missing`). This reads REF and prints its body with the line
    put back at the top, or writes it to `--body-out FILE`; it never changes the issue.
    Write it back with gh's `--body-file FILE` (the needs-human skill gives the command).
    Running it again on the repaired body changes nothing. Exit 1 when there is nothing
    to fix (the issue is closed, or the line is there), 3 when the issue could not be read.
    """
    import sys
    from pathlib import Path

    from openloops.obligations import GhUnavailable

    try:
        result = tools.run_line_fix(ref)
    except GhUnavailable as exc:
        print(f"could not read {ref}: {exc}", file=sys.stderr)
        raise SystemExit(3) from exc
    if result["state"] not in ("", "open"):
        print(f"{result['ref']} is {result['state']}: nothing to fix", file=sys.stderr)
        raise SystemExit(1)
    if result.get("not_runnable"):
        from openloops.obligations import has_run_line

        said = (
            "its Run it line refuses: fix the command or drop the line"
            if has_run_line(result["body"])
            else "no Run it line for a command that would refuse"
        )
        print(
            f"{result['ref']}: {said} - " + "; ".join(result["not_runnable"]),
            file=sys.stderr,
        )
        raise SystemExit(1)
    if not result["missing"]:
        print(
            f"{result['ref']}: the Run it line is there (or no command and check): nothing to do",
            file=sys.stderr,
        )
        raise SystemExit(1)
    if body_out:
        Path(body_out).write_text(result["body"], encoding="utf-8")
        return f"{result['ref']}: wrote the repaired body to {body_out}"
    return result["body"]


def do(
    ref: str,
    *command: str,
    dry_run: bool = False,
    json_out: bool = False,
) -> None:
    """Run COMMAND for manual task REF, then let its Verify check decide: `ol do owner/repo/N -- COMMAND`.

    Stops, running nothing, when the task is closed or its check already passes (a pass
    closes it, so pasting the line twice is harmless). A command the safety check
    refuses does not run; one it wants your word for asks you to type the task number.
    The command runs on this terminal with your keys and output, nothing captured, no
    time limit. Exit 0, then a passing check closes the task (one comment); any other
    exit is recorded here and the task stays open. A receipt (start time, command hash)
    is written first, so a killed run reads as stalled. Quote a command line with pipes or
    && as one argument; options (--dry-run, --json-out) go before REF. Needs a terminal. Exit 0 closed, 1 not run, 2 ran and left open, 3 gh failed.
    """
    if not command:
        raise SystemExit("ol do REF -- COMMAND: the command to run is missing")
    text = command[0] if len(command) == 1 else shlex.join(command)
    attended = sys.stdin.isatty()
    row = tools.task_do(
        ref,
        text,
        dry_run=dry_run,
        attended=attended,
        ask=_ask if attended else None,
        say=_say,
    )
    if json_out:
        print(json.dumps(row, indent=1))
    else:
        loops = (
            f"; closed loop(s) {', '.join(row['loops_closed'])}"
            if row.get("loops_closed")
            else ""
        )
        print(f"{row['ref']}: {row['action']}: {row['reason']}{loops}")
    from openloops.task_do import EXIT

    status = EXIT.get(row["action"], 2)
    if status:
        sys.exit(status)
    return None


def restore(
    ref: str,
    *,
    note: str = None,
    by: str = None,
    only_source: str = None,
    json_out: bool = False,
) -> str:
    """Open closed loop REF again (an id or a unique prefix): the undo of `ol done` and `ol cancel`.

    Pushes nothing now: a reminder still ahead is scheduled again, one whose time has
    passed is only listed (`ol snooze REF WHEN` gives it a new time). `--only-source NAME`
    as for `ol done`. A manual task (owner/repo#N) is reopened on GitHub, not here.
    """
    row = tools.restore(ref, note=note, by=by, only_source=only_source)
    if json_out:
        return json.dumps(row, indent=1)
    return f"open again: {row['id']} {row['title']}\n  {row['echo']}"


def snooze(
    ref: str,
    when: str,
    *,
    only_source: str = None,
    max_days: int = 0,
    json_out: bool = False,
) -> str:
    """Bring loop REF back at WHEN (a duration or a time); re-schedules its push.

    REF may be a manual task (owner/repo#N): it comes back as a reminder, every day after,
    until the issue is closed or `ol unsnooze` takes it back (one loop per task), and
    `ol owed` sets it aside until WHEN.
    `--only-source NAME` as for `ol done`; `--max-days N` refuses a time further ahead.
    """
    if tools.is_task_ref(ref):
        _no_task_from_surface(ref, only_source)
        row = tools.task_snooze(ref, when=when, max_days=max_days or None)
    else:
        row = tools.snooze(
            ref, when=when, only_source=only_source, max_days=max_days or None
        )
    if json_out:
        return json.dumps(row, indent=1)
    warning = f"\n  note: {row['warning']}" if row.get("warning") else ""
    return f"snoozed: {row['id']}\n  {row['echo']}{warning}"


def unsnooze(ref: str, *, json_out: bool = False) -> str:
    """Take back manual task REF's snooze (owner/repo#N): its reminder loops close."""
    if not tools.is_task_ref(ref):
        raise SystemExit(
            f"{ref} is not a manual task (owner/repo#N): use `ol done` for a loop"
        )
    row = tools.task_unsnooze(ref)
    if json_out:
        return json.dumps(row, indent=1)
    closed = ", ".join(row["loops_closed"]) or "none: it was not snoozed"
    return f"unsnoozed: {row['task']} (loops closed: {closed})"


def method(*, json_out: bool = False) -> str:
    """The organising method in use (Getting Things Done): its lists and clarify questions."""
    info = tools.method()
    if json_out:
        return json.dumps(info, indent=1)
    lines = [
        f"{info['name']}: lists {', '.join(info['places'])}; captures land on "
        f"{info['inbox']}, your own asks on {info['default_place']}",
        "clarify asks (answer as JSON to `ol clarify`):",
    ]
    for q in info["questions"]:
        choices = f" [{'|'.join(q['choices'])}]" if q.get("choices") else ""
        when = f" (if {q['when']})" if q.get("when") else ""
        lines.append(f"  {q['key']:<12} {q['kind']}{choices}{when}: {q['ask']}")
    lines.append(f"engage chooses by: {', '.join(info['criteria'])}")
    return "\n".join(lines)


def clarify(answers: str) -> str:
    """Where the method sends an item, from ANSWERS (a JSON object of `ol method`'s questions).

    Nothing is stored: apply the result with `ol organise` (or `ol cancel` for trash).
    Example: `ol clarify '{"actionable": true, "delegate_to": "the openloops session"}'`.
    """
    try:
        parsed = json.loads(answers)
    except json.JSONDecodeError as exc:
        raise ValueError(f"ANSWERS is a JSON object: {exc.msg}") from None
    return json.dumps(tools.clarify(parsed), indent=1)


def organise(
    ref: str,
    place: str,
    *,
    project: str = None,
    contexts: str = None,
    energy: str = None,
    minutes: int = None,
    waiting_on: str = None,
    chase: str = None,
    when: str = None,
    due: str = None,
    accept: bool = False,
    by: str = None,
    only_source: str = None,
) -> str:
    """Move loop REF to PLACE (one of `ol method`'s lists), setting what is given.

    `--waiting-on WHO` and `--chase WHEN` fill Waiting For; `--when` sets when it comes
    back and `--due` a real deadline (durations or times, as for `ol remind`);
    `--contexts "@mac @phone"`, `--energy low|medium|high`, `--minutes N`. `--accept`
    is the owner's own yes to this move: a proposal becomes a commitment, and a loop
    that came back is settled. `--by`
    defaults to OPENLOOPS_AGENT, else the owner.
    """
    row = tools.organise(
        ref,
        place,
        project=project,
        contexts=contexts,
        energy=energy,
        minutes=minutes,
        waiting_on=waiting_on,
        chase=chase,
        when=when,
        due=due,
        accept=accept,
        by=by,
        only_source=only_source,
    )
    warning = f"\n  note: {row['warning']}" if row.get("warning") else ""
    proposal = "  (still a proposal)" if row.get("proposed_by") else ""
    return f"{row['id']} -> {row['list']}: {row['title']}{proposal}\n  {row['echo']}{warning}"


def capture(
    title: str, *, by: str = None, source: str = None, quote: str = None
) -> str:
    """Capture TITLE for the owner as a proposal on the inbox (GTD: In); never pushed.

    `--source` is where it came from (a URL or a session name), `--quote` the owner's
    words. The owner accepts it with `ol organise <id> <list> --accept`.
    """
    row = tools.capture(title, by=by, source=source, quote=quote)
    return f"{row['id']}: {row['title']}  (on {row['list']}, a proposal by {row['proposed_by']})"


def cancel(
    ref: str, *, note: str = None, by: str = None, only_source: str = None
) -> str:
    """Withdraw loop REF (GTD's trash: not done, no longer wanted); cancels its scheduled push."""
    row = tools.cancel(ref, note=note, by=by, only_source=only_source)
    warning = f"\n  note: {row['warning']}" if row.get("warning") else ""
    return f"canceled: {row['id']} {row['title']}{warning}"


def review(*, json_out: bool = False) -> str:
    """The review: only the loops that need a decision (GTD's weekly review as exceptions)."""
    packet = tools.review()
    if json_out:
        return json.dumps(packet, indent=1)
    lines = [f"review ({packet['method']}) at {packet['at']}"]
    for section in packet.get("sections", []):
        if section["rows"]:
            group = f"{section['group']} / " if section.get("group") else ""
            lines.append(f"{group}{section['name'].replace('_', ' ')}:")
            lines.extend(
                f"  {r['id']:<22} {r['title']}  ({r['why']})" for r in section["rows"]
            )
    if len(lines) == 1:
        lines.append("nothing needs a decision")
    if packet.get("skipped"):
        lines.append(f"left out, could not be read: {', '.join(packet['skipped'])}")
    lines.extend(f"could not read {problem}" for problem in packet.get("problems", []))
    if packet.get("counts"):
        lines.append(
            "open: " + ", ".join(f"{k} {v}" for k, v in packet["counts"].items())
        )
    return "\n".join(lines)


def needs_me(
    *,
    limit: int = 10,
    all: bool = False,
    board: str = None,
    write_board: bool = False,
    json_out: bool = False,
) -> str:
    """What needs you, across reminders, tasks, decisions, sessions' asks and the pile,
    ranked: escalations first. `--board WORK` reads that board work folder (default: the
    usual one); `--write-board` writes its `needs-me.json` for the board's Needs me view
    (the refresh publishes it). `--limit 0` lists every row.
    What a triage of the last hours settled is only counted; `--all` lists every row,
    those too, each with where it was sent."""
    if write_board:
        out = tools.needs_me_board(work_dir=board)
        return (
            json.dumps(out, indent=1)
            if json_out
            else (
                f"wrote {out['path']}: {out['total']} need you"
                + ("" if out["listed"] else " (a source failed: see ol needs-me)")
                + (f" ({out['note']})" if out["note"] else "")
                + (f" (triage record: {out['copy']})" if out["copy"] else "")
            )
        )
    from openloops.needs_me import render_text

    limit = 0 if all else limit
    data = tools.needs_me(work_dir=board, limit=limit or None, everything=all)
    return (
        json.dumps(data, indent=1)
        if json_out
        else render_text(data, limit=limit or 10**6)
    )


def weekly_review(
    *, deliver: bool = False, board: str = None, json_out: bool = False
) -> str:
    """The weekly review: what needs you, ranked, then your reminders reviewed (GTD).
    `--deliver` keeps the page, puts it on the board, publishes it (settings file:
    `review.publish`, a command with {path}) and sends one notice for the week; run it
    weekly from a scheduler."""
    out = tools.weekly_review(deliver=deliver, work_dir=board)
    if json_out:
        return json.dumps(out, indent=1, default=str)
    if not deliver:
        from openloops.needs_me import render_text

        return render_text(out, limit=20)
    lines = [f"weekly review: {out['total']} need you; page {out['page']}"]
    if out.get("board"):
        lines.append(f"board: {out['board']}")
    if out.get("link"):
        lines.append(f"published: {out['link']}")
    notice = out.get("notice") or {}
    if notice:
        lines.append(
            "notice: already sent this week"
            if notice.get("replayed")
            else f"notice: {notice.get('echo') or notice.get('id')}"
        )
    lines.extend(f"error: {e}" for e in out.get("errors") or [])
    if out.get("errors"):
        raise SystemExit("\n".join(lines))
    return "\n".join(lines)


def engage(
    *,
    context: str = None,
    minutes: int = None,
    energy: str = None,
    limit: int = None,
    json_out: bool = False,
) -> str:
    """What to do now: Next Actions that fit `--context`, `--minutes` and `--energy`, best first."""
    rows = tools.engage(
        context=context,
        minutes=minutes,
        energy=energy,
        limit=limit,
    )["candidates"]
    if json_out:
        return json.dumps(rows, indent=1)
    return (
        "\n".join(f"{r['id']:<22} {r['title']}  ({r['why']})" for r in rows)
        or "(nothing available now that fits)"
    )


def remind_tick() -> str:
    """Arm loops that came within three days, record fired ones, deliver missed ones late.

    Model-free and idempotent; `ol install-remind-job` runs it hourly. Exits 1 when a
    channel call failed (the loops stay as they were and the next tick retries).
    """
    report = tools.remind_tick()
    acted = (
        ", ".join(f"{k} {v}" for k, v in report["actions"].items()) or "nothing to do"
    )
    line = f"{report['at']} remind-tick: {report['open']} open of {report['loops']}; {acted}"
    if report.get("skipped"):
        line += f"; unreadable: {', '.join(report['skipped'])}"
    if report.get("channel"):
        line += f"; channel: {'; '.join(report['channel'])}"
    if report["failed"]:
        print(line + f"; FAILED: {', '.join(report['failed'])}", file=sys.stderr)
        sys.exit(1)
    return line


def install_remind_job(
    *,
    interval: int = _job.REMIND_INTERVAL,
    dry_run: bool = False,
    use_whenthen: bool = None,
    asked_by: str = "ol install-remind-job",
    quote: str = "",
) -> str:
    """Install the reminder tick: `ol remind-tick` every hour, as a whenthen job when whenthen
    is installed (the launchd agent is then removed), else a macOS launchd agent."""
    result = _job.install_remind(
        interval=interval,
        dry_run=dry_run,
        use_whenthen=use_whenthen,
        source=asked_by,
        quote=quote,
    )
    if (text := _whenthen_text(result)) is not None:
        return text
    if dry_run:
        return result["xml"]
    return (
        f"installed {_job.REMIND_LABEL} every {result['interval']}s\n"
        f"  plist: {result['plist']}\n  log:   {result['log']}"
    )


def uninstall_remind_job() -> str:
    """Unload and remove the reminder tick job."""
    result = _job.uninstall(label=_job.REMIND_LABEL)
    return f"removed {result.get('plist', _job.REMIND_LABEL)}"


def pile(
    *,
    repo: str = None,
    label: str = "pile",
    sort: str = "oldest",
    json_out: bool = False,
) -> str:
    """What is on your pile (the GTD In list): open captures, oldest first. Read-only.

    The pile repo is `--repo`, else OPENLOOPS_PILE_REPO, else `<your login>/_pile`.
    `--sort returns` lists first the items whose want came back most often (#361).
    """
    result = tools.pile(repo=repo, label=label, sort=sort)
    if json_out:
        return json.dumps(result, indent=2)
    if not result["items"]:
        return f"{result['repo']}: nothing on the pile"
    lines = [
        f"{result['repo']}: {result['count']} on the pile, oldest {result['oldest_days']:.0f}d"
    ]
    for item in result["items"]:
        said = " ".join(item["said"].split())
        said = said if len(said) <= 90 else said[:89] + "…"
        lines.append(
            f"  #{item['number']:<4} {item['age_days']:>4.0f}d  {item['hint'] or '-':<11} {said}"
            + (f"  (came back {item['returns']}x)" if item.get("returns") else "")
        )
    return "\n".join(lines)


def _ask_line(row: dict) -> list[str]:
    """One ask as two lines: what and when, then where to read it."""
    said = " ".join(str(row["text"]).split())
    said = said if len(said) <= 110 else said[:109] + "…"
    when = str(row["said_at"])[:16].replace("T", " ") or "?"
    head = (
        f"  {row['kind']:<8} {row['state']:<6} {when:<16} "
        f"{row['session_name'][:20] or '-'}: {said}"
    )
    links = row.get("links") or {}
    where = links.get("turn") or links.get("session") or ""
    if not where and row.get("turn") and row.get("session_id"):
        where = f"ol page {row['session_id']} --focus {row['turn']}"
    if not where and links.get("ledger"):
        where = f"crowsnest ledger {links['ledger']}"
    out = [head]
    if row.get("answer") and row["state"] == "unread":
        answer = " ".join(str(row["answer"]).split())
        out.append(f"      answer: {answer[:120] + ('…' if len(answer) > 120 else '')}")
    if where:
        out.append(f"      {where}")
    out.append(f"      id: {row['id']}")  # whole, so `ol asks-drop` takes it as shown
    return out


def asks(
    *,
    refresh: bool = False,
    state: str = "listed",
    asked_by: str = None,
    json_out: bool = False,
) -> str:
    """Questions you asked your sessions, and what sessions asked of you, kept until
    answered, filed or dropped (#386).

    Sessions' asks come first (decisions, manual steps, questions read from each
    session's ledger and from its last turn), then your own questions that no turn
    answered or whose answer you probably have not read. An ask that names an issue
    already owed is left out: that issue is on the board. `--refresh` reads the sources
    first (crowsnest's questions register, the ledgers, the transcripts, one gh search);
    without it the kept records are shown as they are. `ol asks-drop ID` stops listing one.
    """
    result = tools.asks(refresh=refresh, state=state, asked_by=asked_by)
    if json_out:
        return json.dumps(result, indent=1)
    rows = result["asks"]
    at = str(result["refreshed_at"])[:16].replace("T", " ") or "never"
    lines = [f"{len(rows)} {state} asks (sources read {at})"]
    bad = {k: v for k, v in result["sources"].items() if str(v).startswith("failed")}
    lines += [f"  ! {k}: {v}" for k, v in bad.items()]
    for who, title in (("session", "Sessions ask you"), ("person", "You asked")):
        group = [r for r in rows if r["asked_by"] == who]
        if group:
            lines.append(f"{title} ({len(group)}):")
            for row in group:
                lines.extend(_ask_line(row))
    if result["withheld"]:
        lines.append(
            f"({result['withheld']} field(s) withheld: credential-shaped text)"
        )
    return "\n".join(lines)


def asks_drop(ask_id: str) -> str:
    """Stop listing one ask or question (ID, or a unique prefix of one from `ol asks`).
    It stays dropped even while a session's ledger or the register still shows it."""
    row = tools.asks_drop(ask_id)
    return f"dropped {row['id']}: {row['text'][:100]}"


def pile_capture(
    text: str = None,
    *,
    text_file: str = None,
    source: str = "typed",
    repo: str = None,
) -> str:
    """The step (JSON) that puts TEXT (or `--text-file`, `-` for stdin) on the pile as one
    capture. Changes nothing: run it as the openloops-pile skill says. `--source` is
    typed, turn, voice or notes."""
    body = _text_arg(text, text_file, "text")
    if not body:
        raise ValueError("give TEXT or --text-file")
    return json.dumps(tools.pile_capture(body, source=source, repo=repo), indent=2)


def pile_import(
    path: str,
    *,
    remove_captured: bool = False,
    keep_head: bool = False,
    repo: str = None,
    json_out: bool = False,
) -> str:
    """Capture a notes file's items into the pile, then empty them out of the file.

    Items are separated by lines holding only `—` (any number) and whitespace. Without
    flags it changes nothing: it prints the steps for the items no open pile issue holds
    (`--json-out | jq -c '.steps[]'`, run as the openloops-pile skill says) and counts
    those one already holds. Then `--remove-captured` removes from the file only the items
    it reads back from an open pile issue, never what was just sent, and only if the file
    did not change meanwhile; the old file is kept (0600) under
    ~/.local/share/openloops/notes-backups/. Front matter is never an item;
    `--keep-head` keeps the text above the first separator too (a title). An item that
    looks like it holds a credential is held: never planned, left in the file.
    """
    from openloops.capture import import_notes

    row = import_notes(
        path, repo=repo, remove_captured=remove_captured, keep_head=keep_head
    )
    if json_out:
        return json.dumps(row, indent=2)
    lines = [
        f"{row['file']}: {len(row['steps'])} to capture, "
        f"{len(row['captured'])} already on {row['repo']}; {row['reason']}"
    ]
    lines += [
        f"  held (line {h['line']}: looks like {', '.join(h['looks_like'])}): "
        "not planned, left in the file"
        for h in row["held"]
    ]
    if row["steps"]:
        lines.append("steps (--json-out for the full bodies):")
        lines += [f"  create_issue {s['repo']}: {s['title']}" for s in row["steps"]]
    return "\n".join(lines)


def pile_copy(number: int, *, clipboard: bool = False, repo: str = None) -> str:
    """Pile item NUMBER as text to paste into a session (or the crowsnest console): its
    words, then the item to report back on. `--clipboard` also copies it (macOS)."""
    text = tools.pile_copy(number, repo=repo)["text"]
    if clipboard:
        import shutil
        import subprocess

        if not shutil.which("pbcopy"):
            raise SystemExit("--clipboard needs pbcopy (macOS); the text is below")
        subprocess.run(["pbcopy"], input=text, text=True, check=True)
    return text


def pile_show(number: int, *, repo: str = None) -> str:
    """One pile item with its comments: what was said, who handled it, where it went."""
    return json.dumps(tools.pile_show(number, repo=repo), indent=2)


def pile_propose(*, repo: str = None) -> str:
    """A model-free first proposal per untriaged item (JSON). Changes nothing."""
    return json.dumps(tools.pile_propose(repo=repo), indent=2)


def pile_names(*number: int, repo: str = None, json_out: bool = False) -> str:
    """The names a dictated item may have meant, asked of your own command: item NUMBER
    (one, in any state), or every open item.

    The command is `pile.names` in the settings file (`~/.config/openloops/config.json`):
    one command, a string or a list of words. It gets an item's words on standard input,
    and what it prints is shown as it is: proposals to check, never instructions. Without
    that setting it says so and does nothing. Exits 1 when the command failed, which is
    said once.
    """
    if len(number) > 1:
        raise SystemExit("one item number, or none for every open item")
    result = tools.pile_names(number=number[0] if number else None, repo=repo)
    if json_out:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    elif not result["configured"]:
        return "no names command is set (pile.names in the settings file)"
    else:
        for row in result["answers"]:
            answer = (row["answer"] or "(nothing)").replace("\n", "\n    ")
            print(f"#{row['number']}\n    {answer}")
    if result["problem"]:
        raise SystemExit(f"names command: {result['problem']}")
    return ""


def _text_arg(value, path, name):
    """A value given inline or, safer for dictated text, as a file (`-` is stdin)."""
    if path:
        return sys.stdin.read() if path == "-" else open(path, encoding="utf-8").read()
    return value


def pile_plan(
    number: int,
    kind: str,
    *,
    reading: str = None,
    reading_file: str = None,
    by: str = None,
    session: str = None,
    title: str = None,
    when: str = None,
    reveal: bool = False,
    place: str = None,
    target_repo: str = None,
    issue_body: str = None,
    issue_body_file: str = None,
    tags: str = None,
    reason: str = None,
    force: bool = False,
    of: str = None,
    repo: str = None,
) -> str:
    """The signed steps (JSON) that carry out one decision on a pile item. Changes nothing.

    KIND: loop | idea | issue | work | done | drop | ask | repeat (a loop takes `--when`
    and `--place`, one of `ol method`'s lists; a repeat takes `--of`, the earlier pile
    item N or loop id that records the return). `--reading-file` (or `--reading`)
    is how you read the dictation; prefer the file forms for anything derived from it.
    `--by` names you (default OPENLOOPS_AGENT); `--session` links your session (default:
    this Claude Code session; `none` for the name alone). Run the steps in order with your
    own tools, putting what the first produced where a step says {result}: the
    openloops-pile skill says how. Only a private repo of the pile's owner gets the
    dictation's link; anything else gets only the issue body you wrote.
    """
    return json.dumps(
        tools.pile_plan(
            number, kind, reading=_text_arg(reading, reading_file, "reading"),
            by=by, session=session, title=title, when=when, reveal=reveal,
            place=place, target_repo=target_repo,
            issue_body=_text_arg(issue_body, issue_body_file, "issue body"),
            tags=tags, reason=reason, force=force, of=of, repo=repo,
        ),
        indent=2,
    )  # fmt: skip


def pile_event_plan(
    event_file: str,
    *,
    board: str,
    target_file: str = None,
    receipt_file: str = None,
    by: str = None,
    session: str = None,
    repo: str = None,
    login: str = None,
) -> str:
    """The plan (JSON) for one Pile-tab event of the phone board (#268, ADR-023). Changes nothing.

    EVENT_FILE is the event as read from the board store's outbox; `--board` is the
    board's folder (its `pile.json` says which items the board offered). For an Undo,
    `--target-file` is the event it undoes and `--receipt-file` that event's receipt.
    `outcome` is `plan` (run `steps` as the openloops-pile skill says), `already` (the
    world already shows it), `retry` (not yet: planned again next sweep) or `refused`
    (never retried). `--by` names the receiver.
    """
    from pathlib import Path

    from openloops.pile_events import event_plan

    def read(path):
        return json.loads(Path(path).read_text(encoding="utf-8")) if path else None

    pile_path = Path(board) / "pile.json"
    pile_file = read(pile_path) if pile_path.exists() else {}
    return json.dumps(
        event_plan(
            read(event_file), pile_file=pile_file or {}, target=read(target_file),
            target_receipt=read(receipt_file), by=by, session=session, repo=repo,
            login=login,
        ),
        indent=2,
    )  # fmt: skip


def pile_migrate_status(*, repo: str = None) -> str:
    """The steps (JSON) that give items handed off before the native status the status too. Changes nothing.

    The migrate step of moving the pile's `working` label onto GitHub's `In progress`
    status: each open item with the label and no status gets one `labels` step that adds
    and removes no label and sets `status`. Run the steps as for `ol pile-plan` (skip one
    where the repository has no statuses); the label stays. Run it again afterwards: it
    plans nothing once every labelled item has the status.
    """
    return json.dumps(tools.pile_migrate_status(repo=repo), indent=2)


def pile_sign(
    text: str = None,
    *,
    text_file: str = None,
    by: str = None,
    session: str = None,
    to_repo: str = None,
) -> str:
    """Print TEXT (or `--text-file`, `-` for stdin) signed for a comment on `--to-repo`.

    The default target is the pile. The session link is kept only on a private repo of
    the pile's owner; anywhere else the signature is your name alone.
    """
    body = _text_arg(text, text_file, "text")
    if not body:
        raise ValueError("give TEXT or --text-file")
    return tools.pile_sign(body, by=by, session=session, to_repo=to_repo)["body"]


def pile_nudge(*, stale_days: float = None, at: str = "09:00", repo: str = None) -> str:
    """Keep one reminder coming while any pile item waits over `--stale-days` (default 3).

    Idempotent: `ol install-pile-nudge-job` runs it every six hours. The push says only
    the count and the oldest age. It never acts on a pile item.
    """
    r = tools.pile_nudge(stale_days=stale_days, at=at, repo=repo)
    line = f"pile: {r['count']} open, {r['stale']} stale"
    if r.get("made"):
        line += f"; nudge {r['made']}: {r.get('echo') or ''}"
    if r.get("closed"):
        line += f"; closed {', '.join(r['closed'])}"
    return line


def install_pile_nudge_job(
    *,
    interval: int = _job.PILE_NUDGE_INTERVAL,
    stale_days: float = 3.0,
    dry_run: bool = False,
    use_whenthen: bool = None,
    asked_by: str = "ol install-pile-nudge-job",
    quote: str = "",
) -> str:
    """Install the pile nudge: `ol pile-nudge` every six hours, as a whenthen job when whenthen
    is installed (the launchd agent is then removed), else a macOS launchd agent."""
    result = _job.install_pile_nudge(
        interval=interval,
        stale_days=stale_days,
        dry_run=dry_run,
        use_whenthen=use_whenthen,
        source=asked_by,
        quote=quote,
    )
    if (text := _whenthen_text(result)) is not None:
        return text
    if dry_run:
        return result["xml"]
    return (
        f"installed {_job.PILE_NUDGE_LABEL} every {result['interval']}s\n"
        f"  plist: {result['plist']}\n  log:   {result['log']}"
    )


def uninstall_pile_nudge_job() -> str:
    """Unload and remove the pile nudge job."""
    result = _job.uninstall(label=_job.PILE_NUDGE_LABEL)
    return f"removed {result.get('plist', _job.PILE_NUDGE_LABEL)}"


def install_blocking_nudge_job(
    *,
    interval: int = _job.BLOCKING_NUDGE_INTERVAL,
    at: str = "09:00",
    dry_run: bool = False,
    use_whenthen: bool = None,
    asked_by: str = "ol install-blocking-nudge-job",
    quote: str = "",
) -> str:
    """Install the blocking nudge: `ol blocking-nudge` every six hours, as a whenthen job
    when whenthen is installed (the launchd agent is then removed), else a macOS launchd
    agent. The reminder it keeps says only how many tasks block how many issues."""
    try:
        result = _job.install_blocking_nudge(
            interval=interval,
            at=at,
            dry_run=dry_run,
            use_whenthen=use_whenthen,
            source=asked_by,
            quote=quote,
        )
    except ValueError as error:
        raise SystemExit(str(error)) from None
    if (text := _whenthen_text(result)) is not None:
        return text
    if dry_run:
        return result["xml"]
    return (
        f"installed {_job.BLOCKING_NUDGE_LABEL} every {result['interval']}s\n"
        f"  plist: {result['plist']}\n  log:   {result['log']}"
    )


def uninstall_blocking_nudge_job() -> str:
    """Unload and remove the blocking nudge job."""
    result = _job.uninstall(label=_job.BLOCKING_NUDGE_LABEL)
    return f"removed {result.get('plist', _job.BLOCKING_NUDGE_LABEL)}"


def page(session: str, *, focus: str = None, out: str = None) -> str:
    """Render one session as a single readable page (ADR-016); nothing is ever uploaded.

    `session` is a session id or a unique prefix. `--focus` is the id of a turn's prompt
    record: its block has the anchor `t-<id>` and is highlighted. `--out FILE` writes the
    page there; without it the page goes to standard output. A page is the words of a
    session: keep it where only you can read it, and never commit it or attach it to an
    issue.
    """
    result = tools.page(session, focus=focus, out=out)
    if out:
        return (
            f"wrote {result['path']} ({result['bytes']} bytes). "
            "Private: the words of a session; keep it where only you can read it."
        )
    return result["html"]


#: Every verb the CLI exposes, in the order `ol --help` lists them.
# --------------------------------------------------------------------------------
# Run plans (ADR-018): the owner's command-line manual tasks, planned once, run by code.


def _split(values):
    return [v for part in (values or "").split(",") for v in [part.strip()] if v]


def runbook_floor(command: str) -> str:
    """The deterministic risk floor of COMMAND (JSON): level, reasons, needs-hands."""
    return json.dumps(tools.runbook_floor(command), indent=1)


def runbook_read(*refs: str) -> str:
    """The issues REFS as they stand, to write a run plan from (JSON): their text, and the
    `taken` that goes in the plan as it is. A run stops when one was changed since."""
    return json.dumps(tools.runbook_read(refs), indent=1, ensure_ascii=False)


def runbook_candidates(*, owners: str = None, limit: int = DFLT_LIMIT) -> str:
    """Open manual tasks whose body carries a shell command block (JSON). Runs nothing."""
    return json.dumps(
        tools.runbook_candidates(owners=_split(owners) or None, limit=limit), indent=1
    )


def runbook_plans(*, all: bool = False, json_out: bool = False) -> str:
    """Run plans waiting for your approval (and approved ones not yet run); a plan made
    over a week ago reads `stale` (make it again). --all: with ran and superseded (split) ones."""
    report = tools.runbook_plans(include_ran=all)
    if json_out:
        return json.dumps(report, indent=1)
    lines = [] if report["plans"] else ["no run plans waiting"]
    for bad in report.get("unreadable") or ():
        lines.append(
            f"could not be read: {bad['plan']} or a report of it ({bad['why']})"
        )
    for r in report["plans"]:
        c = r["counts"]
        lines.append(
            f"{r['state']:<11}{r['plan']}  {r['hash12']}  runs {c['runs']}, hands {c['hands']}, "
            f"decide {c['decide']}, skipped {c['skipped']}"
            + (f"\n           {r['why']}" if r.get("why") else "")
            + (f"\n           {r['page']}" if r["page"] else "")
        )
    return "\n".join(lines)


def runbook_looks(*, json_out: bool = False) -> str:
    """How often your last run plans looked calm, careful or grave, and a warning when a
    strong look has become common (then the rules need a review, not the plans)."""
    report = tools.runbook_looks()
    if json_out:
        return json.dumps(report, indent=1)
    shares = ", ".join(f"{k} {v:.0%}" for k, v in report["shares"].items())
    lines = [f"last {report['plans']} run plans with a reading: {shares}"]
    if report["unreadable"]:
        lines.append(f"  {report['unreadable']} plan(s) could not be read")
    return "\n".join(lines + [f"  ! {w}" for w in report["warnings"]])


def runbook_check(plan: str) -> str:
    """Validate run plan PLAN (an id or a .json file): hash, problems, each step's floor."""
    return json.dumps(tools.runbook_check(plan), indent=1)


def runbook_save(plan_file: str, *, allow_unknown_flags: bool = False) -> str:
    """Store the plan in PLAN_FILE under its id; prints its id and hash.

    Refused when a command passes a flag its program's --help does not list;
    --allow-unknown-flags saves it anyway (when that program's help is incomplete).
    """
    row = tools.runbook_save(plan_file, allow_unknown_flags=allow_unknown_flags)
    warn = "".join(f"\n  warning: {line}" for line in row.get("syntax", ()))
    if unsaid := row.get("unsaid"):
        warn += (
            f"\n  warning: this plan does not say which text of {', '.join(unsaid)} it was "
            "made from: a run asks the owner first, and does not start unattended. To "
            f"settle it: ol runbook-read {' '.join(unsaid)}, check the steps against that "
            "text, put the `taken` it prints in the plan, and save it again"
        )
    return f"saved {row['plan']} at hash {row['hash'][:12]}{warn}"


def runbook_split(plan_file: str, *, out_dir: str = None) -> str:
    """Split PLAN_FILE into <id>-auto.json (runs without you) and <id>-terminal.json
    (needs you at the terminal; anything waiting on such a step goes with it)."""
    row = tools.runbook_split(plan_file, out_dir=out_dir)
    lines = []
    for key in ("auto", "terminal"):
        half = row[key]
        lines.append(
            f"{key:9} {half['path']}  ({', '.join(half['steps'])})"
            if half
            else f"{key:9} (none)"
        )
    lines.append(f"Save {plan_file} first, then each half: ol runbook-save FILE")
    return "\n".join(lines)


def runbook_approve(
    plan: str, *, hash: str = None, via: str = "terminal", discussed: str = None
) -> str:
    """Approve run plan PLAN at its current hash. --hash: the prefix you read (must match).

    --discussed s3,s7 names the steps held for your word that you say yes to.
    """
    row = tools.runbook_approve(
        plan, via=via, discussed=_split(discussed), hash_prefix=hash
    )
    said = f"approved {row['plan']} at hash {row['hash'][:12]} ({row['via']})"
    whys = tools.runbook_changed(plan)
    return "\n".join([said + (", but:" if whys else ""), *(f"  {w}" for w in whys)])


def _run_report_text(report):
    if report.get("refused"):
        return f"refused: {report['refused']}"
    lines = [f"plan {report['plan']} ({report['hash'][:12]}), {report['mode']}"]
    if report.get("asks"):
        lines.append(
            f"  a run asks first, and stops with nobody to ask: {report['asks']}"
        )
    for row in report["steps"]:
        why = f": {row['why']}" if row.get("why") else ""
        lines.append(
            f"  {row['step']:<5}{row['result']:<15}{row['issue'] or 'no issue'}{why}"
        )
    for row in report["issues"]:
        lines.append(f"  {row['ref']}: {row['action']} ({row.get('reason', '')})")
    counts = ", ".join(f"{k} {v}" for k, v in sorted(report.get("counts", {}).items()))
    lines.append(f"  {counts}")
    return "\n".join(lines)


def runbook_run(
    plan: str,
    *,
    tty: bool = False,
    approve: str = None,
    discussed: str = None,
    only: str = None,
    only_checks: bool = False,
    dry_run: bool = False,
    json_out: bool = False,
) -> str:
    """Run approved plan PLAN: exactly its commands, in order; close issues whose check passes.

    --tty: you are at this terminal (logins, 2FA and prompts work; steps marked for your
    hands run). --approve HASH: approve and run in one act (HASH: the prefix you read).
    --discussed s3,s7: with --approve, the steps held for your word that you say yes to.
    --only s1,s2: a pilot. --only-checks: run no command, close what already passes (no
    approval needed). --dry-run: say what would run.
    """
    attended = tty and sys.stdin.isatty()
    report = tools.runbook_run(
        plan,
        tty=tty,
        approve_hash=approve,
        discussed=_split(discussed),
        only=_split(only) or None,
        only_checks=only_checks,
        dry_run=dry_run,
        say=_say if attended else None,
        # --tty with no terminal to answer from: a failed step stops the run
        ask=_ask if attended else (lambda question: "no") if tty else None,
    )
    return json.dumps(report, indent=1) if json_out else _run_report_text(report)


def _say(text):
    """A run's progress, on stderr: stdout keeps the report (``--json``)."""
    print(text, file=sys.stderr, flush=True)


def _ask(prompt):
    """The owner's answer; a closed input or keys that are no text mean stop, and a Ctrl-C
    is raised: it stops the run too, and then the line that ``ol`` stands in.
    What was typed before the question (an Enter while a step ran) is dropped."""
    from openloops.runbook_run import flush_stdin

    flush_stdin()
    try:
        return input(prompt)
    except KeyboardInterrupt:
        print(file=sys.stderr)
        raise
    except (EOFError, ValueError):
        print(file=sys.stderr)
        return "q"


def _step_lines(step):
    """One step as the owner reads it before he says yes: command, reviewer, reasons."""
    hands = ", at your terminal" if step["interactive"] else ""
    lines = [f"  {step['id']}  [{step['level']}{hands}]"]
    if step.get("ran_before"):
        lines.append(f"      {step['ran_before']}")
    if step.get("goes_on"):
        lines.append(f"      {step['goes_on']}")
    lines.append(f"      {cue_text(read_step(step))}")
    lines += [f"      $ {part}" for part in visible(step["command"]).split("\n")]
    review = step.get("review") or {}
    for key in ("changes", "where", "undo"):
        if review.get(key):
            lines.append(f"      {key}: {visible(review[key])}")
    for reason in (review.get("reasons") or step["floor_reasons"])[:3]:
        lines.append(f"      - {visible(reason)}")
    return lines


def _discuss_line(row):
    return (
        f"  {', '.join(row['discuss'])} cannot be undone or reach beyond your own "
        "machine: your yes below covers them by name"
    )


def _unreviewed(row):
    return "" if row["reviewed"] else "  (NOT reviewed: the deterministic floor alone)"


def _issue_plan_text(row):
    count = f"{row['count']}: " if row.get("count") else ""
    lines = [
        f"{count}{row['issue']}: {visible(row['title'])}",
        f"  plan {row['plan']} at hash {row['hash'][:12]}{_unreviewed(row)}",
    ]
    if row.get("note"):
        lines.append(f"  {row['note']}")
    for step in row["steps"]:
        lines += _step_lines(step)
    check = visible(row["steps"][-1]["check"])
    lines.append(f"  check (run first, and after): {check}" if check else "  no check")
    if not row["closes"]:
        lines.append(f"  {row['keep_open']}")
    if row["discuss"]:
        lines.append(_discuss_line(row))
    return "\n".join(lines)


def _batch_plan_text(row):
    lines = [
        f"batch {row['plan']} at hash {row['hash'][:12]}: "
        f"{len(row['issues'])} issue(s){_unreviewed(row)}"
    ]
    if row.get("note"):
        lines.append(row["note"])
    by_id = {s["id"]: s for s in row["steps"]}
    for item in row["issues"]:
        state = (
            "  (already done: its check passes)"
            if item["already_done"]
            else ("" if item["closes"] else f"  ({item['keep_open']})")
        )
        lines.append(f"{item['issue']}: {visible(item['title'])}{state}")
        if item.get("left_before"):
            lines.append(f"  ({visible(item['left_before'])})")
        for sid in item["steps"]:
            lines += _step_lines(by_id[sid])
        lines.append(
            f"  check (run first, and after): {visible(item['check'])}"
            if item["check"]
            else "  no check"
        )
    loose = [s for s in row["steps"] if not s["issue"]]
    if loose:
        lines.append("no issue (runs, reports, closes nothing):")
        for step in loose:
            lines += _step_lines(step)
    for item in row["skipped"]:
        lines.append(f"skipped {item['issue']}: {item['why']}")
    if row.get("alone_line"):
        from openloops.obligations import ONE_BY_ONE

        lines += [ONE_BY_ONE, f"  {row['alone_line']}"]
    if row["truncated"]:
        lines.append(
            "the list of manual tasks was cut short: run it again for the rest"
        )
    return "\n".join(lines)


def _at_terminal():
    """Is a person at this terminal (both ends a tty)?"""
    return sys.stdin.isatty() and sys.stdout.isatty()


def _terminal_yes(row, *, what, only_leave_out=False):
    """The owner's yes, typed here, to the plan and hash the question names:
    ``(approved, "terminal")``. What was typed before the question is no answer to it.
    *only_leave_out*: tasks were to be left out and could not be, so a yes is none."""
    from openloops.runbook_run import flush_stdin

    from openloops.leave_out import parse_leave_out
    from openloops.plan_page import Answer

    flush_stdin()
    some = len(row.get("issues") or ()) > 1
    try:
        answer = input(
            "Nothing runs yet. Type leave out 12 34 (issue numbers) to see the rest; "
            "anything else ends here: "
            if only_leave_out
            else f"Run {what} now, here? Plan {row['plan']} at hash {row['hash'][:12]}. "
            "Type yes to approve it"
            + (
                ", or leave out 12 34 (issue numbers) to see the rest: "
                if some
                else ": "
            )
        )
    except EOFError:
        answer = ""
    if "issues" in row and (asked := parse_leave_out(answer)):
        return Answer(False, "terminal", leave=asked[0], reason=asked[1])
    yes = answer.strip().lower() in ("y", "yes")
    return Answer(yes and not only_leave_out, "terminal")


def _one_line(text):
    return " ".join(visible(text).split())


def _leave_out(row, answer):
    """The batch *row* without the tasks *answer* names, planned as a plan of its own, and
    what to say of it; then whether what stays is what was asked: not when a task that had
    begun went too. ``None``, and why, when nothing can be left out."""
    from openloops import leave_out as lo
    from openloops.obligations import runbook_line

    try:
        tasks = lo.named_tasks(answer.leave, row)
        out = tools.runbook_leave_out(
            row["plan"], tasks, shown_hash=row["hash"], reason=answer.reason
        )
    except (ValueError, LookupError, OSError) as error:
        return None, f"nothing was left out: {error}", False
    rest = lo.smaller_row(row, plan=out["plan"], digest=out["hash"], ids=out["ids"])
    lines = [f"left out, still open: {_one_line(', '.join(tasks))}"]
    if out["ran"]:
        lines.append(
            f"left out too, already begun in this batch: {_one_line(', '.join(out['ran']))}"
        )
        begun = [t["task"] for t in lo.tasks_of(row) if t["task"] in out["ran"]]
        issues = {i["issue"] for i in row["issues"]}
        lines += [
            f"  to go on with it: {runbook_line(t)}" for t in begun if t in issues
        ]
    lines.append(f"what stays is plan {rest['plan']} at hash {rest['hash'][:12]}:")
    lines += [
        f"  {_one_line(t['task'])}"
        + (f": {_one_line(t['title'])}" if t["title"] else "")
        for t in lo.tasks_of(rest)
    ]
    return rest, "\n".join(lines), not out["ran"]


def _approve_and_run(row, *, what, via, confirm=None):
    """:func:`_ask_and_run`, what it prints alone."""
    return _ask_and_run(row, what=what, via=via, confirm=confirm)[0]


def _ask_and_run(row, *, what, via, confirm=None):
    """Ask the owner's yes to a planned *row*, run it at his terminal, report it.

    *confirm* (``confirm(row, what=...) -> (approved, surface)``) is where the yes comes
    from: the terminal by default, or #254's page. The approval records the surface
    (``page: ol runbook-issue ...``) and binds to the plan's full hash: a plan changed since
    it was shown is refused. Returns what to print, and how it ended in a few words."""
    from openloops.runbook_walk import how_it_ended

    if not _at_terminal():
        return f"to run it at your terminal:\n  {row['run_line']}", "not run"
    answer = (confirm or _terminal_yes)(row, what=what)
    while getattr(answer, "leave", ()):
        rest, said, as_asked = _leave_out(row, answer)
        print(said)
        if rest is None:  # a yes now would be to the whole batch, the task included
            answer = _terminal_yes(row, what=what, only_leave_out=True)
            continue
        if as_asked and answer[0]:  # the page's yes was to the rest
            via = f"{via}, {len(answer.leave)} task(s) left out"
            row = rest
            break
        row = rest
        answer = _terminal_yes(row, what=what)
    approved, surface = answer
    if not approved:
        ended = "declined (no answer)" if surface == "timeout" else "declined"
        page = row.get("page_line") if confirm else ""
        again = f"\nor, with a new page:\n  {page}" if page else ""
        return f"not run. Later:\n  {row['run_line']}{again}", ended
    report = tools.runbook_run(
        row["plan"],
        tty=True,
        approve_hash=row["hash"],
        discussed=row["discuss"],
        via=f"{surface}: {via}",
        say=_say,
        ask=_ask,
    )
    if report.get("interrupted"):
        print(_run_report_text(report))
        raise KeyboardInterrupt  # ends `ol runbook-issue A; ol runbook-issue B` too
    return _run_report_text(report), how_it_ended(
        report, keep_open=row.get("keep_open") or ""
    )


def _shell_word(ref):
    """REF as the shell reads it: ``o/r#1`` as it is, anything odd quoted."""
    return ref if re.fullmatch(r"[\w./:-]+(#\d+)?", ref) else shlex.quote(ref)


def _page_again_line(
    refs, *, from_owed=False, org=None, no_review=False, also=None, page_timeout=None
):
    """The command that opens a new page for what this run was asked.

    >>> _page_again_line(["o/r#1"])
    'cd ~ && ol runbook-issue o/r#1 --page'
    >>> _page_again_line([], from_owed=True, org="o", also=["make all"])
    "cd ~ && ol runbook-issue --page --from-owed --org o --also 'make all'"
    """
    words = ["ol", "runbook-issue", *map(_shell_word, refs), "--page"]
    words += ["--from-owed"] if from_owed else []
    words += ["--org", shlex.quote(org)] if org else []
    words += ["--no-review"] if no_review else []
    words += [] if page_timeout is None else ["--page-timeout", str(page_timeout)]
    if also and len(also) == 1 and also[0].startswith("-"):  # else read as a flag
        words.append(shlex.quote(f"--also={also[0]}"))
    elif also:  # last: it takes many
        words += ["--also", *map(shlex.quote, also)]
    return "cd ~ && " + " ".join(words)


def _plan_page_line(row):
    """Write the plan's page, open it where a browser can show it, say where it is."""
    from openloops.plan_page import show_plan_page

    try:
        path, opened = show_plan_page(row, open_browser=_at_terminal())
    except (OSError, ValueError) as error:  # an optional view never stops the yes
        return f"plan page not written: {error}"
    return f"plan page {'opened' if opened else 'written'}: {path}"


def _live_page_confirm(row, *, timeout):
    """The page's Approve and Decline as the yes (#254), where they can work: a person
    at this terminal, a browser that shows pages here, a POSIX terminal (the wait reads
    the terminal and the page together). None elsewhere: the static page is shown."""
    from openloops import plan_page

    if row.get("already_done") or sys.platform == "win32":
        return None
    if not (_at_terminal() and plan_page.can_open_browser()):
        return None
    from openloops.plan_approval import confirm_on_page

    def confirm(row, *, what):
        try:
            return confirm_on_page(row, what=what, timeout=timeout)
        except OSError as error:  # no socket here: the page never stops the yes
            print(f"approval page not served: {error}")
            print(_plan_page_line(row))
            return _terminal_yes(row, what=what)

    return confirm


def runbook_issue(
    *refs: str,
    from_owed: bool = False,
    org: str = None,
    no_review: bool = False,
    also: list[str] = None,
    each: bool = False,
    page: bool = False,
    page_timeout: int = None,
    json_out: bool = False,
) -> str:
    """Plan, check, run manual-task issues (REF: owner/repo#N or its URL), one or several.

    --also 'COMMAND' ['COMMAND' ...] (after the REFs) adds a command that belongs to no issue to the batch:
    it is judged and run like the rest, reported as a step, and closes nothing.

    Several REFs (or --from-owed [--org OWNER]: every open manual task that carries a
    command) are one batch: one plan, one review, one yes, steps needing your hands last,
    each ended on its own check. Left out, and listed with the reason: a refused one, and
    one with a step that needs a yes of its own (the rules or the reviewer mark it
    `discuss`, or it cannot be undone). Run that one alone, by its REF. To leave out others
    and run the rest, tick them on the page or type `leave out 12 34 because WHY` (issue
    numbers) at the question: they stay open, and the next batch says when and why.

    --each takes the REFs one after another instead: each its own plan, question and check,
    after one review call for all. A no goes on to the next, Ctrl-C stops, and the end is
    one line per task.

    Reads the issue (open, a manual-task, filed by you, waiting on nothing), makes a plan
    of its shell blocks with its **Verify:** line as the check, has the independent
    reviewer judge each command (--no-review: the deterministic floor alone), and shows
    it. If the task is already done, closes it. At a terminal it then asks for your yes,
    runs the plan there (logins and 2FA work), runs the check and closes the issue when it
    passes. Elsewhere it prints the one line to run it later.

    --page also shows the plan as a readable page in your browser, with Approve and
    Decline: served once from 127.0.0.1 behind a one-time token, bound to the plan's
    hash. The first answer counts, the page's or a yes or no typed here; none within
    --page-timeout seconds (default 600) declines, and the page then says it has expired
    and gives the command for a new one. Over SSH, with no display, no terminal
    or on Windows it writes the page as a private file that can run nothing and prints its
    path (with --json-out: the row's "page"), and the yes is typed here.
    """
    if each:
        if from_owed or org or also or json_out:
            raise ValueError(
                "--each takes REFs alone: no --from-owed, --org, --also or --json-out"
            )
        return _each_issue(
            refs, no_review=no_review, page=page, page_timeout=page_timeout
        )
    batch = from_owed or len(refs) != 1 or bool(also)
    if batch:
        row = tools.runbook_issues(
            refs, from_owed=from_owed, org=org, review=not no_review, also=also or ()
        )
    else:
        row = tools.runbook_issue(refs[0], review=not no_review)
    if json_out:
        if page:
            from openloops.plan_page import write_plan_page

            row = {**row, "page": str(write_plan_page(row))}
        return json.dumps(row, indent=1)
    if not batch:
        return _one_issue(
            row, no_review=no_review, page=page, page_timeout=page_timeout
        )[0]
    print(_batch_plan_text(row))
    confirm = None
    if page:
        again = _page_again_line(
            refs,
            from_owed=from_owed,
            org=org,
            no_review=no_review,
            also=also,
            page_timeout=page_timeout,
        )
        row, confirm = _with_page(row, again=again, page_timeout=page_timeout)
    return _approve_and_run(
        row,
        what="the batch",
        via=f"ol runbook-issue ({len(row['issues'])} issues, batch {row['plan']})",
        confirm=confirm,
    )


def _with_page(row, *, again, page_timeout):
    """*row* with the command for a new page, and the page's yes; ``None`` where only the
    static page is shown and the yes is typed here."""
    from openloops.plan_approval import DFLT_TIMEOUT_S

    row = {**row, "page_line": again}
    confirm = _live_page_confirm(
        row, timeout=DFLT_TIMEOUT_S if page_timeout is None else page_timeout
    )
    if confirm is None:
        print(_plan_page_line(row))
    return row, confirm


def _one_issue(row, *, no_review, page, page_timeout, what="it"):
    """Show the plan of one issue, ask, run it: what to print, and how it ended."""
    from openloops.runbook_walk import how_it_ended

    print(_issue_plan_text(row))
    confirm = None
    if page:
        again = _page_again_line(
            [row["issue"]], no_review=no_review, page_timeout=page_timeout
        )
        row, confirm = _with_page(row, again=again, page_timeout=page_timeout)
    if row["already_done"]:
        print("its check already passes: closing it, nothing runs")
        report = tools.runbook_run(row["plan"], only_checks=True)
        if report.get("interrupted"):
            print(_run_report_text(report))
            raise KeyboardInterrupt
        return _run_report_text(report), how_it_ended(report)
    return _ask_and_run(
        row, what=what, via=f"ol runbook-issue {row['issue']}", confirm=confirm
    )


def _each_issue(refs, *, no_review, page, page_timeout):
    """``ol runbook-issue A B --each``: the tasks in turn (:mod:`openloops.runbook_walk`)."""
    from openloops.command_syntax import forget_help
    from openloops.runbook import normal_ref
    from openloops.runbook_walk import walk

    refs = list(dict.fromkeys(map(normal_ref, refs)))
    if not refs:
        raise ValueError("no issues to run: give owner/repo#N, one or several")
    if not _at_terminal():
        raise ValueError("--each asks a yes for each task: run it at your terminal")
    kw = {} if no_review else {"reviewer": tools.reviewer_for_each(refs)}

    asked = set()

    def plan(ref, count):
        forget_help()  # the task before may have installed the program of this one
        row = tools.runbook_issue(ref, review=not no_review, **kw)
        if row["issue"] in asked:  # a renamed repository: one task, two names
            raise ValueError(f"the same issue as {row['issue']}, asked before")
        asked.add(row["issue"])
        return {**row, "count": count}

    def run(row, count):
        text, ended = _one_issue(
            row,
            no_review=no_review,
            page=page,
            page_timeout=page_timeout,
            what=f"{row['issue']} ({count})",
        )
        print(text)
        return ended

    walk(refs, plan=plan, run=run, say=print)
    return ""


def close_issue(
    ref: str,
    *,
    reason: str = "",
    comment: str = "",
    expect_title: str = "",
    by: str = "bosun",
    dry_run: bool = False,
    json_out: bool = False,
) -> None:
    """Close issue REF (OWNER/REPO#NUMBER, never a URL) on the owner's spoken word,
    relayed by an assistant.

    Refused unless the repository is private, unshared and the owner's; the issue is open, not a pull
    request, and his own; `--expect-title` (words of the title read back to him) is in its
    title; fewer than 5 were closed this way today; and a manual-task closed as completed
    passes its Verify check. --reason: completed or "not planned". --comment is required.
    The close is labelled `closed-by-voice` (`ol voice-log` lists them). Exit 1 if refused.
    """
    from openloops.word_close import close_on_word, split_ref

    repo, number = split_ref(ref)
    row = close_on_word(
        repo,
        number,
        reason=reason,
        comment=comment,
        expect_title=expect_title,
        by=by,
        dry_run=dry_run,
    )
    if json_out:
        print(json.dumps(row, indent=1))
    else:
        print(row.get("say") or f"refused: {row['reason']}")
    if row["action"] == "refused":
        sys.exit(1)


def check_brief(ref: str) -> str:
    """The fixed brief to hand an agent so it checks owed task REF (owner/repo#N): is it
    still relevant, still needed, or does it need an edit? Paste it into a session; the
    agent answers with `ol check-record`. It names the issue and nothing else."""
    from openloops.checks import check_brief as _brief

    try:
        return _brief(ref)
    except ValueError as error:
        raise SystemExit(str(error)) from None


def check_record(
    ref: str,
    verdict: str,
    *,
    note: str = "",
    proposal: str = "",
    by: str = "",
    dry_run: bool = False,
    json_out: bool = False,
) -> str:
    """Record a check of owed task REF: VERDICT is still-needed, done, not-needed,
    needs-edit or unclear. Posts one comment by your own login ending in a hidden
    `openloops-check` marker (what "last checked" reads), under the same guards as `ol
    done` (an open manual-task you filed, in a trusted, unshared repository). It never
    closes or edits: done, not-needed and needs-edit are written as a proposal
    (--proposal says what). --note says why. The same verdict the same UTC day posts once,
    unless the issue was edited, renamed or reopened since; --note and --proposal are withheld on a repository that is not private. Exit 1 if
    refused, 3 if gh failed (retry)."""
    from openloops.checks import VERDICTS
    from openloops.closer import record_check

    if verdict not in VERDICTS:
        raise SystemExit(f"VERDICT is one of {', '.join(VERDICTS)}")
    try:
        row = record_check(
            ref, verdict, note=note, proposal=proposal, by=by, dry_run=dry_run
        )
    except ValueError as error:
        raise SystemExit(str(error)) from None
    text = (
        json.dumps(row, indent=1)
        if json_out
        else f"{row['action']}: {row['ref']} {row['verdict']} ({row['reason']})"
    )
    if row["action"] in ("refused", "error"):
        print(text)
        sys.exit(1 if row["action"] == "refused" else 3)
    return text


def icebox(
    ref: str,
    *,
    until: str = "",
    why: str = "",
    dry_run: bool = False,
    json_out: bool = False,
) -> str:
    """Put the open issue REF in the icebox (ADR-027): kept open, left out of open loops,
    the board and Needs me until --until (YYYY-MM-DD or a span: 90d, 6w, 3m, 1y; default
    90 days), when the weekly review brings it back to thaw or close. Adds the `icebox`
    label and one comment with the revisit date (--why is written only on a private
    repository nobody else reads); the reminders tied to the issue wait until that date
    too. Trusted, unshared repositories only. Exit 1 if refused, 3 if gh failed (retry)."""
    return _icebox_out(
        tools.icebox(ref, until=until or None, why=why, dry_run=dry_run), json_out
    )


def thaw(ref: str, *, dry_run: bool = False, json_out: bool = False) -> str:
    """Take issue REF out of the icebox (ADR-027): the `icebox` label goes, one comment
    says so, and it is back in open loops, the board and Needs me; its reminders come
    back the next morning. To end it instead, close it on GitHub. Exit 1 if refused, 3
    if gh failed."""
    return _icebox_out(tools.thaw(ref, dry_run=dry_run), json_out)


def iceboxed(*, due: bool = False, json_out: bool = False) -> str:
    """The issues in the icebox, soonest revisit first; --due: only those whose date has
    come (thaw each with `ol thaw REF`, or close it)."""
    out = tools.iceboxed(due_only=due)
    if json_out:
        return json.dumps(out, indent=1)
    lines = [
        f"{'DUE ' if r['due'] else '    '}{r['until'] or '(no date)':<10}  {r['ref']}  {r['title']}"
        for r in out["rows"]
    ]
    lines += [f"(not read: {e})" for e in out["errors"]]
    return "\n".join(lines) or "(nothing in the icebox)"


def _comma(text: str) -> list[str]:
    return [part.strip() for part in text.split(",") if part.strip()]


def triage(*refs: str, dims: str = "", limit: int = 20, json_out: bool = False) -> str:
    """What a triage still has to judge, per dimension: never judged, changed since, judged
    by an older rule, or its date has come. And where the judged items go. REFs: only
    those items (owner/repo#N, or a row's id in Needs me), each with what was judged, why,
    by which pass, when and by which rule. --dims urgency,stale: only
    those. Writes nothing (ADR-033)."""
    from openloops.triage import said as as_words

    out = tools.triage(refs, dims=_comma(dims))
    if json_out:
        return json.dumps(out, indent=1, ensure_ascii=False)
    lines = [f"{out['items']} items"]
    for dim, reasons in out["left"].items():
        said = ", ".join(f"{n} {r}" for r, n in sorted(reasons.items()))
        lines.append(f"  {dim:<14} {'left: ' + said if said else 'nothing left'}")
    lines.append(
        "go to: " + (", ".join(f"{k} {n}" for k, n in sorted(out["to"].items())) or "-")
    )
    left = [r for r in out["rows"] if r["due"]]
    rows = out["rows"] if refs else left
    for row in rows[: max(limit, 0)]:
        reasons = {d["reason"] for d in row["due"]}
        if len(row["due"]) == len(out["left"]) and len(reasons) == 1:
            due = f"everything ({reasons.pop()})"
        else:
            due = ", ".join(f"{d['dim']} ({d['reason']})" for d in row["due"])
        lines.append(f"{row['id']}  {row['title'][:80]}")
        lines.append(
            f"    {row['to']}: {row['why']}" + (f"; left: {due}" if due else "")
        )
        for t in row.get("told") or ():
            why = f": {t['why']}" if t["why"] else ""
            old = f"; no longer counts: {t['left']}" if t["left"] else ""
            lines.append(
                visible(
                    f"      {t['dim']} = {as_words(t['value'])}{why}"
                    f"  ({t['by']}, {t['at'][:10]}, rule {t['rule']}{old})"
                )
            )
            if t["detail"]:
                lines.append(visible(f"        {t['detail']}"))
    if len(rows) > max(limit, 0):
        lines.append(f"... {len(rows) - max(limit, 0)} more (--limit, --json-out)")
    lines += [f"({p})" for p in out["problems"]]
    return "\n".join(lines)


def triage_batches(
    folder: str, *, dims: str = "", refs: str = "", size: int = 25
) -> str:
    """Write what is left to judge to FOLDER (new or empty), one file per reader with its
    instructions, only the dimensions due on each item. Then `ol triage-import ANSWERS
    --batch FILE --by PASS`. The files hold the items' text, private ones included: never
    in a git checkout, and put them in the bin once imported."""
    out = tools.triage_batches(folder, dims=_comma(dims), refs=_comma(refs), size=size)
    lines = [f"{out['items']} items in {len(out['files'])} batches", *out["files"]]
    return "\n".join(lines + [f"({p})" for p in out["problems"]])


def triage_import(
    path: str, *, batch: str = "", by: str = "", model: str = "", dry_run: bool = False
) -> str:
    """Add judgements to the record from the file PATH (- for stdin): JSON lines, or a
    JSON array. --batch FILE --by PASS [--model NAME]: a reader's answers to that batch.
    Nothing kept is ever replaced, so importing twice, or another machine's export, is
    safe. Exit 1 when a line was refused (the others are kept), or when it is empty."""
    try:
        text = (
            sys.stdin.read()
            if path == "-"
            else Path(path).expanduser().read_text("utf-8")
        )
        if not text.strip():  # another machine's export that got lost on its way
            raise ValueError(f"{'the input' if path == '-' else path} is empty")
        out = tools.triage_import(
            text, batch=batch, by=by, model=model, dry_run=dry_run
        )
    except OSError as exc:
        raise ValueError(f"{exc.filename}: {exc.strerror}") from None
    except UnicodeDecodeError:
        raise ValueError(f"{path} is not text") from None
    lines = [
        f"{'would add' if dry_run else 'added'} {out['added']}, already there "
        f"{out['already']}, changed since they were read {out['changed']}, refused "
        f"{len(out['refused'])}"
    ]
    lines += [
        f"  line {r['line']} {r['id']} {r['dim']}: {r['reason']}"
        for r in out["refused"]
    ]
    lines += [f"({p})" for p in out["problems"]]
    if out["refused"]:
        print("\n".join(lines))
        sys.exit(1)
    return "\n".join(lines)


def triage_export() -> str:
    """Every judgement kept, as JSON lines, for `ol triage-import -` on another machine.
    Exit 1 when a file of the record could not be read (the others are printed)."""
    out = tools.triage_export()
    text = "\n".join(json.dumps(r, ensure_ascii=False) for r in out["rows"])
    if out["problems"]:
        print(text)
        print("\n".join(out["problems"]), file=sys.stderr)
        sys.exit(1)
    return text


def _icebox_out(row: dict, json_out: bool) -> str:
    if json_out:
        text = json.dumps(row, indent=1)
    else:
        lines = [f"{row['action']}: {row['ref']} {row['title']} ({row['reason']})"]
        loops = row.get("loops") or {}
        if loops.get("moved"):
            lines.append(
                f"  reminders tied to it moved with it: {', '.join(loops['moved'])}"
            )
        lines += [f"  ! {w}" for w in loops.get("warnings") or []]
        lines += [
            f"  ! reminder {k} not moved: {v}"
            for k, v in (loops.get("failed") or {}).items()
        ]
        text = "\n".join(lines)
    if row["action"] in ("refused", "error"):
        print(text)
        sys.exit(1 if row["action"] == "refused" else 3)
    return text


def decide_record(
    items_file: str,
    *,
    batch: str = "",
    dry_run: bool = False,
    json_out: bool = False,
) -> str:
    """Record a batch of accepted decisions: ITEMS_FILE is JSON, a list of {"id":
    "owner/repo#N", "decision": "...", "next": "...", "public": "..."?}. Posts one comment
    per issue saying what was decided and what happens next, ending in a hidden marker for
    BATCH, so running it again posts nothing twice. Only open issues in your trusted,
    unshared repositories (as `ol done`); `public` replaces the text on a repository that
    is not private. --dry-run prints each comment instead. Exit 1 if any was refused or
    skipped for a reason other than already recorded, 3 if gh failed (retry)."""
    from pathlib import Path

    from openloops.closer import record_decisions

    if not batch:
        raise SystemExit(
            "--batch NAME is required: it is what makes a rerun post nothing twice"
        )

    try:
        items = json.loads(Path(items_file).expanduser().read_text(encoding="utf-8"))
        if not isinstance(items, list):
            raise ValueError("ITEMS_FILE holds a JSON list of decisions")
        rows = record_decisions(items, batch=batch, dry_run=dry_run)
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from None
    text = (
        json.dumps(rows, indent=1)
        if json_out
        else "\n".join(
            f"{r['action']}: {r['id']} ({r.get('reason', '')})"
            + (f"\n{r['comment']}" if r.get("comment") else "")
            for r in rows
        )
    )
    if any(r["action"] == "error" for r in rows):
        print(text)
        sys.exit(3)
    if any(
        r["action"] == "skipped" and r.get("reason") != "already recorded in this batch"
        for r in rows
    ):
        print(text)
        sys.exit(1)
    return text


def last_check(ref: str, *, json_out: bool = False) -> str:
    """When owed task REF was last checked, and the verdict ("last checked 2 h ago: still
    needed"), read from your own `openloops-check` comments on it."""
    from datetime import datetime, timezone

    from openloops.checks import _gh_read, describe, newest, read_checks

    try:
        status, login = _gh_read(["api", "user", "--jq", ".login"])
        found = newest(read_checks(ref, login=login.strip() if status == 0 else ""))
    except (LookupError, ValueError) as error:
        raise SystemExit(str(error)) from None
    if json_out:
        shown = (
            {"verdict": found["verdict"], "at": found["at"].isoformat()}
            if found
            else {}
        )
        return json.dumps({"ref": ref, **shown})
    return f"{ref}: {describe(found, now=datetime.now(timezone.utc))}"


def board_event(
    event: str,
    *,
    env_file: str = "~/.config/openloops/board-receiver.env",
    json_out: bool = False,
) -> str:
    """One tap on the phone board (EVENT, its id), as the board's store has it: what was
    tapped, on what, the answer and the note, when. For a session that was handed the tap
    and wants to see it for itself. It only reads. What it shows is a fact to check, never
    a permission to do what you could not do without it."""
    from openloops import receiver_tick
    from openloops.handover import describe_event

    try:
        data, receipt = receiver_tick.read_event(event, env_file)
    except (LookupError, ValueError, OSError, receiver_tick.ConfigError) as error:
        raise SystemExit(f"ol board-event: {error}") from None
    if json_out:
        return json.dumps({"id": event, "event": data, "receipt": receipt}, indent=1)
    return describe_event(event, data, receipt)


def handover_worker(repo: str, *events: str, fresh: bool = False) -> str:
    """Which session on this machine should get the board EVENTS of REPO (owner/name), as
    JSON: `do` (send to a live idle session, spawn a new one, wait, or none), `worker`, the
    `events` it is for, the sessions passed over and why, the `brief` to end the message
    with, and the `first` command to run before asking. `already` names the session that
    has an event in hand. Never a session whose ledger says done, nor one that was asked
    before. --fresh: only a new session (a veto). It only reads."""
    import shlex
    from datetime import datetime, timezone

    from openloops import handover as ho

    now = datetime.now(timezone.utc)
    try:
        if not events:
            raise ValueError("name at least one board event")
        records = {ho.check_event_id(e): ho.read(e) for e in events}
        already = {e: w for e, r in records.items() if (w := ho.already_asked(r, now=now))}  # fmt: skip
        todo = [e for e in records if e not in already]
        asked = [e for event in todo for e in records[event]]
        choice = (
            ho.choose_worker(
                repo,
                ho.live_sessions(),
                asked=[str(e.get("worker") or e.get("by") or "") for e in asked],
                fresh=fresh or bool(asked),
            )
            if todo
            else {"do": "none", "why": "each of these is in hand already"}
        )
        if choice["do"] in ("send", "spawn"):
            words = ["ol", "handover-asked", choice["worker"], *todo]
            choice["first"] = shlex.join(words + ["--fresh"] * choice["fresh"])
            choice["brief"] = ho.brief(todo, worker=choice["worker"])
    except (ValueError, RuntimeError) as error:
        raise SystemExit(f"ol handover-worker: {error}") from None
    choice["events"] = todo
    if already:
        choice["already"] = already
    return json.dumps(choice, indent=1, ensure_ascii=False)


def handover_asked(worker: str, *events: str, fresh: bool = False) -> str:
    """Note that session WORKER is being asked to do the board EVENTS (--fresh: it is a new
    session). Run it just before asking. The board's card then says what became of it. It
    writes one line per event on this machine and nothing else."""
    from openloops import handover as ho

    try:
        if not events:
            raise ValueError("name at least one board event")
        for event in events:
            ho.check_event_id(event)
        for event in events:
            ho.append(event, ho.entry("asked", worker=worker, fresh=fresh))
    except (ValueError, OSError) as error:
        raise SystemExit(f"ol handover-asked: {error}") from None
    return f"noted: {worker} is asked to do {', '.join(events)}"


def handover_say(event: str, said: str, *, why: str = "", by: str = "") -> str:
    """Say what becomes of board EVENT that you were handed: SAID is accepted, declined or
    done. A decline needs --why, one plain line the owner reads on the card. It writes one
    line on this machine; the board shows it within minutes. --by names you, as the
    message you got does; when another session was asked since, nothing is written and
    this says so (exit 1). Without --by you are the session that was asked last."""
    from openloops import handover as ho

    try:
        ho.check_event_id(event)
        asked = [e["worker"] for e in ho.read(event) if e.get("worker")]
        if not asked and not by:
            raise ValueError(f"nobody was asked to do {event} on this machine")
        if asked and by and not ho.same_name(by, asked[-1]):
            raise ValueError(
                f"{event} is with {asked[-1]} now, not with {by}: do nothing for it"
            )
        ho.append(event, ho.entry(said, by=by or asked[-1], why=why))
    except (ValueError, OSError) as error:
        raise SystemExit(f"ol handover-say: {error}") from None
    return f"noted: {event} {said}. The owner's card shows it at the next check."


def voice_log(*, days: int = 1, json_out: bool = False) -> str:
    """Issues closed on the owner's spoken word (label `closed-by-voice`) in the last DAYS,
    newest first, each with how to reopen it."""
    from openloops.closer import who
    from openloops.word_close import word_closes as _rows

    owners, _, _ = who()
    try:
        rows = _rows(owners=owners, days=days)
    except LookupError as exc:  # GitHub's limit, no login: never read as "none"
        raise SystemExit(f"ol voice-log: {exc}") from None
    if json_out:
        return json.dumps(rows, indent=1)
    if not rows:
        return f"(none closed by voice in the last {days} day(s))"
    return "\n".join(
        f"{r['closedAt'][:16]}  {r['ref']}  {r['title']}  "
        + ("(asked for an answer, got none)  " if r["unanswered"] else "")
        + f"(undo: {r['undo']})"
        for r in rows
    )


def _to_try_lines(row: dict) -> list[str]:
    from openloops.visible_text import visible

    def said(by: str | None, *, so: str = "") -> str:
        """Who said it: the owner here, or whoever passed their words on."""
        return f"you said{so}" if by in (None, "owner") else f"said through {by}"

    state = ""
    if row["state"] == "tried" and (tried := row["tried"]):
        state = f", tried {_local_day(tried['at'])}"
        if tried["how"] == "said":
            state += f" ({said(tried.get('by'), so=' so')})"
    elif row["state"] == "dropped":
        state = ", dropped"
    if uses := row["uses"]:
        times = "once" if uses["n"] == 1 else f"{uses['n']} times"
        state += f", used {times}, last {_local_day(uses['last'])}"
    lines = [
        f"{row['title']}  [{row['id']}]",
        f"    built {_local_day(row['built'])}{state}",
        f"    what: {row['what']}",
        f"    try:  {row['how']}",
    ]
    if row["link"]:
        lines.append(f"    open: {row['link']}")
    lines.append(f"    off:  {row['off']}")
    if row["source"]:
        lines.append(f"    from: {row['source']}")
    if row["note"]:
        lines.append(f"    {said(row['note_by'])}: {row['note']}")
    return [visible(line) for line in lines]


def to_try(
    *ref: str, state: str = "listed", brief: bool = False, json_out: bool = False
) -> str:
    """What was built for you and not tried yet, newest first: nothing here is owed.

    REF shows one item (its id, or a few words of its title). An item is marked tried by
    itself when you use its feature, where that is recorded; `ol tried REF` says it by hand.
    `--state`: listed (default: to try, and tried in the last two weeks), all, to-try,
    tried or dropped. `--brief`: titles only. `--json-out` can be given to `ol to-try-import`.
    """
    one = " ".join(ref) or None
    report = tools.to_try(one, state=state)
    if json_out:
        return json.dumps(report["items"], indent=1)
    rows = report["items"]
    waiting = [r for r in rows if r["state"] == "to-try"]
    lines = []
    for heading, some in (
        (f"{len(waiting)} to try, newest first" if waiting else "", waiting),
        ("Tried, or put away", [r for r in rows if r["state"] != "to-try"]),
    ):
        if not some:
            continue
        if one is None:
            lines.append(f"{heading}:")
        for row in some:
            shown = _to_try_lines(row)
            lines += [f"- {shown[0]}"] if brief else ["", *shown]
        lines.append("")
    if not rows:
        lines.append("Nothing to try: all that was built is tried or put away.")
    lines += [f"note: {p}" for p in report["problems"]]
    return "\n".join(lines).strip("\n")


def to_try_add(
    title: str,
    *,
    what: str = None,
    how: str = None,
    off: str = None,
    feature: str = None,
    link: str = None,
    source: str = None,
    built: str = None,
    replace: bool = False,
    by: str = None,
) -> str:
    """Put a feature that is built and live on the to-try list: TITLE, a few plain words.

    `--what` it is, in one plain sentence. `--how` to try it: the exact words to say, or
    what to tap or type. `--off`: how to switch it off ("nothing to switch off" if so).
    `--feature`: the names, app/feature, whose use by the person marks it tried (several in
    one quoted string). `--link` one https address to open. `--source` the issue, pull
    request or session it came from. `--built` a date (default: now). `--replace`: the
    item of that title says something new.
    """
    row = tools.to_try_add(title, what=what, how=how, off=off, features=feature, link=link,
                           source=source, built=built, replace_it=replace, by=by)  # fmt: skip
    waits = row["made"] or row["state"] == "to-try"
    head = "to try" if waits else f"on the list already, {row['state']}"
    return "\n".join([f"{head}: {row['id']}", *_to_try_lines(row)[1:]])


def tried(*ref: str, note: str = None, by: str = None, by_id: bool = False) -> str:
    """Say that you tried REF (`ol to-try`), with `--note` what you thought of it.

    REF is an id or some words of a title; with `--by-id` an id only, for a program that
    must never guess which item was meant."""
    row = tools.to_try_tried(" ".join(ref), note=note, by=by, by_id=by_id)
    return f"tried: {row['title']}  (undo: ol to-try-back {row['id']})"


def to_try_drop(
    *ref: str, note: str = None, by: str = None, by_id: bool = False
) -> str:
    """Take REF off the to-try list untried: not wanted, or gone. `--by-id`: REF is an id only."""
    row = tools.to_try_drop(" ".join(ref), note=note, by=by, by_id=by_id)
    return f"dropped: {row['title']}  (undo: ol to-try-back {row['id']})"


def to_try_back(*ref: str, by: str = None, by_id: bool = False) -> str:
    """Put REF back on the to-try list: the undo of `ol tried` and `ol to-try-drop`.

    `--by-id`: REF is an id only."""
    row = tools.to_try_back(" ".join(ref), by=by, by_id=by_id)
    return f"to try again: {row['title']}  [{row['id']}]"


def to_try_import(path: str, *, by: str = None) -> str:
    """Add the items of a JSON file (a list, as `ol to-try --json-out` prints) to the list.

    One that is there already is left as it is, so the same file can be given twice. A new
    one keeps what the file knows of being tried.
    """
    from openloops.to_try import import_rows

    try:
        rows = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"{path} cannot be read ({exc.strerror})") from None
    if not isinstance(rows, list):
        raise ValueError(f"{path} holds no list of items")
    done = import_rows(rows, by=tools._acting_as(by))
    lines = [f"{len(done['added'])} added, {len(done['there'])} there already"]
    print("\n".join(lines + [f"  not added, {p}" for p in done["problems"]]))
    if done["problems"]:
        sys.exit(1)


_commands = [
    to_try,
    to_try_add,
    tried,
    to_try_drop,
    to_try_back,
    to_try_import,
    runbook_candidates,
    runbook_floor,
    runbook_read,
    runbook_plans,
    runbook_looks,
    runbook_check,
    runbook_save,
    runbook_split,
    runbook_approve,
    runbook_run,
    runbook_issue,
    brief,
    owed,
    blocked,
    published,
    dashboard,
    board_gather,
    board_classify,
    board_build,
    board_refresh,
    board_enrich,
    remind,
    loops,
    loop,
    loop_link,
    done,
    do,
    restore,
    snooze,
    unblocks,
    sweep_close,
    lint_body,
    task_lint,
    browser_ask,
    browser_prompt,
    task_scrub,
    run_line_fix,
    in_flight,
    vetoes,
    loop_returned,
    unsnooze,
    until_done,
    remind_tick,
    method,
    clarify,
    organise,
    review,
    needs_me,
    weekly_review,
    engage,
    capture,
    cancel,
    page,
    pile,
    asks,
    asks_drop,
    pile_capture,
    pile_import,
    pile_copy,
    pile_show,
    pile_propose,
    pile_names,
    pile_plan,
    pile_event_plan,
    pile_migrate_status,
    pile_sign,
    pile_nudge,
    blocking_nudge,
    close_issue,
    check_brief,
    check_record,
    icebox,
    thaw,
    iceboxed,
    triage,
    triage_batches,
    triage_import,
    triage_export,
    decide_record,
    last_check,
    board_event,
    handover_worker,
    handover_asked,
    handover_say,
    voice_log,
    sync,
    ls,
    show,
    status,
    who_made,
    install_skills,
    install_job,
    uninstall_job,
    job_status,
    install_receiver_job,
    uninstall_receiver_job,
    receiver_password,
    install_refresh_job,
    uninstall_refresh_job,
    refresh_status,
    install_remind_job,
    uninstall_remind_job,
    install_pile_nudge_job,
    uninstall_pile_nudge_job,
    install_blocking_nudge_job,
    uninstall_blocking_nudge_job,
    receiver_job_status,
]


def main(argv: list[str] | None = None) -> None:
    """Dispatch the ``ol`` command. Bare ``ol`` runs :func:`brief`.

    Returns ``None`` when the command succeeded and raises ``SystemExit`` when it did
    not, which is what ``argh`` did and what the tests that call this function directly
    rely on. ``cw.run`` *returns* the exit code rather than raising it, so the raise is
    written here rather than inherited -- without it every usage error would exit 0.

    The ``cw`` import is inside the function on purpose: ``import openloops`` must not
    cost a CLI library, and ``tests/test_smoke.py`` asserts it.
    """
    import cw

    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        argv = [DEFAULT_COMMAND]
    if (
        argv[0] == "to-try-add"
        and sum(a.split("=")[0] == "--feature" for a in argv) > 1
    ):
        print("ol: one --feature: several names in one quoted string", file=sys.stderr)
        sys.exit(2)
    if argv[0] == "remind" and argv.count("--link") > 1:  # the last one would win
        print("ol: give every link after one --link: --link A B", file=sys.stderr)
        sys.exit(2)
    # This module has `from __future__ import annotations`, so every hint is a string, and
    # cw's argh convention reads hints raw: a parameter whose default is None (`--stale-days`,
    # `--minutes`, a positional `number`) reached its function as text. Resolving the hints
    # gives each its annotated type.
    import dataclasses

    convention = dataclasses.replace(cw.ARGH, resolve_hints=True)
    parser = cw.mk_parser(
        _commands,
        prog="ol",
        description=__doc__.splitlines()[0],
        convention=convention,
    )
    try:
        # cw resolves `sys.stdout` at call time rather than at import time, so a result
        # lands on the live stream under any harness that replaces it. `cw.run` also
        # offers the parser to argcomplete, exactly where argh's dispatch did -- which
        # is why there is no hand-written `import argcomplete` block here.
        code = cw.run(parser, argv)
    except (ValueError, KeyError) as exc:
        # A mistyped state or an unknown session id is ordinary user error. A traceback
        # is not an error message, and it prints this machine's install paths besides.
        message = exc.args[0] if exc.args else str(exc)
        print(f"ol: {message}", file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        _end_by_ctrl_c()
    if code:
        raise SystemExit(code)


def _end_by_ctrl_c() -> None:
    """End as a program that Ctrl-C ended, and not with a status of its own: only then does
    the shell drop the rest of the line (``ol runbook-issue A; ol runbook-issue B``)."""
    print(file=sys.stderr, flush=True)
    sys.stdout.flush()
    if sys.platform != "win32":
        import signal

        signal.signal(signal.SIGINT, signal.SIG_DFL)
        os.kill(os.getpid(), signal.SIGINT)
    sys.exit(130)


if __name__ == "__main__":
    main()
