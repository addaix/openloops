"""The agent-facing surface: two skills, one subagent, and the command that installs them.

The ``ol`` command is plumbing. What most people actually want is an agent that knows
how to use the plumbing and tells them what matters -- "what is being done, and what
needs my attention?" -- without their ever typing ``ol owed``. That agent is a file:
a ``SKILL.md`` an agent host loads when the question comes up. So openloops ships three
of them, inside the package, and this module is how they get from the wheel to the host.

===========================  ==================================================
``openloops``                the **read** skill. Runs the three commands, and
                             synthesises rather than pastes. The one to load.
``openloops-needs-human``    the **capture** skill. Without something filing
                             ``manual-task`` issues, ``ol owed`` reads an empty
                             list forever -- which is the state a stranger
                             installs into.
``openloops-sweep``          a subagent: the same sweep in a fresh context,
                             returning a page instead of three screens of output.
===========================  ==================================================

**Nothing here is openloops-specific machinery.** A skill is a markdown file in a
directory an agent host reads; installing one is a symlink. The whole module is a
hundred lines because that is genuinely all it is, and the alternative -- a copy of
each skill pasted into every user's config -- is a copy that goes stale the first time
``pip install -U openloops`` lands.

Two decisions worth stating, because both are the kind that get quietly reversed:

**A symlink, not a copy.** The point is that upgrading the package upgrades the skill.
Copying is the *fallback*, taken only where symlinks are unavailable (Windows without
Developer Mode, where creating one needs a privilege an ordinary process lacks), and
the plan says which happened rather than pretending they are the same thing.

**Nothing already there is ever overwritten.** A destination holding something that is
not ours reads ``conflict``: it is reported, not replaced, and ``force=True`` is the
only way past. Someone's hand-written skill of the same name is theirs, and silently
eating it would be a worse failure than not installing at all.

This is deliberately *not* in :mod:`openloops.tools`. That module is the list every
surface dispatches from -- an MCP server, an HTTP endpoint -- and "symlink files into
this machine's agent config" is not an operation a remote surface could honestly offer.
It belongs beside :mod:`openloops.job`, the other installer, which the CLI also wraps
directly.

    >>> skills_dir().name, agents_dir().name
    ('skills', 'agents')
    >>> sorted(asset.name for asset in bundled())
    ['openloops', 'openloops-needs-human', 'openloops-phone-board', 'openloops-pile', 'openloops-remind', 'openloops-risk-reviewer', 'openloops-runbook', 'openloops-sweep', 'openloops-to-try']
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__all__ = [
    "ALIASES",
    "HOST_ENV_VAR",
    "Asset",
    "agents_dir",
    "bundled",
    "host_dir",
    "install_skills",
    "skills_dir",
]

#: Where Claude Code keeps skills and subagents, and the variable that relocates it.
#: Honoured rather than reimplemented: a user who has moved their config has done so
#: for a reason, and an installer that ignores it writes to a directory nobody reads.
HOST_ENV_VAR = "CLAUDE_CONFIG_DIR"
DFLT_HOST = "~/.claude"

#: Bare names that standing instructions point at, mapped from the shipped skill that
#: should answer to them. Nothing else installs these, so an older copy of the same rule
#: (a research checkout predating this package) silently wins when a session loads
#: ``needs-human`` -- :func:`install_skills` reports that. It does not install the alias:
#: a second folder over one SKILL.md would give two skills the same triggers. A skill of
#: the bare name that sends its reader to the shipped one first (:func:`_defers_to`) holds
#: an owner's own choices, as the shipped skill recommends, and is not reported.
ALIASES = {"openloops-needs-human": "needs-human"}

#: Where each kind of asset lands under the host directory. A skill is a *directory*
#: (it may carry ``references/``); a subagent is a single markdown file.
_HOST_SUBDIR = {"skill": "skills", "agent": "agents"}


class SkillsNotBundled(RuntimeError):
    """This installation has no bundled skills, which means the wheel lost its data."""


def skills_dir() -> Path:
    """The bundled skills directory, inside the installed package.

    ``Path(__file__).parent`` rather than a configured root, so this answers correctly
    from a wheel, an editable install, a zip and a virtualenv without being told which.
    """
    return Path(__file__).parent / "data" / "skills"


def agents_dir() -> Path:
    """The bundled subagent definitions, inside the installed package."""
    return Path(__file__).parent / "data" / "agents"


def host_dir(target: str | Path | None = None) -> Path:
    """The agent host's config directory: ``target``, ``CLAUDE_CONFIG_DIR``, or ``~/.claude``.

    >>> import os
    >>> host_dir('/somewhere/else').name
    'else'
    """
    if target:
        return Path(target).expanduser()
    override = os.environ.get(HOST_ENV_VAR)
    return Path(override).expanduser() if override else Path(DFLT_HOST).expanduser()


@dataclass(frozen=True)
class Asset:
    """One installable thing: a skill directory or a subagent file.

    ``name`` is what the host will call it, and it is the file or folder name too --
    the agent-skill spec requires the folder name to equal the skill's ``name:``, so
    deriving one from the other cannot drift.
    """

    kind: str
    name: str
    source: Path

    def destination(self, host: Path) -> Path:
        """Where this asset goes under *host*."""
        directory = host / _HOST_SUBDIR[self.kind]
        return (
            directory / self.name
            if self.kind == "skill"
            else directory / f"{self.name}.md"
        )


def _existing(path: Path, what: str) -> Path:
    """`path`, or a readable failure naming what to do about it.

    A wheel built without the package data is the one failure mode of shipping skills
    this way, and it turns the first command a new user types into a traceback. Say what
    happened instead.
    """
    if path.is_dir():
        return path
    raise SkillsNotBundled(
        f"this openloops installation carries no bundled {what}: {path} does not exist. "
        "That means the wheel was built without its package data -- reinstall from PyPI "
        "(`pip install --force-reinstall openloops`), or from a source checkout with "
        "`pip install -e .`."
    )


def bundled() -> list[Asset]:
    """Every skill and subagent this package ships, sorted by name.

    Discovered from the directories rather than listed here: a list would be a second
    place to update, and the one that gets forgotten.
    """
    assets = [
        Asset("skill", path.name, path)
        for path in _existing(skills_dir(), "skills").iterdir()
        if (path / "SKILL.md").is_file()
    ]
    assets += [
        Asset("agent", path.stem, path)
        for path in agents_dir().glob("*.md")
        if path.is_file()
    ]
    return sorted(assets, key=lambda asset: asset.name)


#: The receipt ``skill`` (0.1.52 and later) writes into each copy it installs: who made
#: the copy, not part of the skill.
_COPY_RECEIPT = Path(".skill-install.json")


def _identical(source: Path, destination: Path) -> bool:
    """Is *destination* a byte-for-byte copy of *source*, the installer's own receipt
    aside?

    This is what tells a copy of ours from a different edition of the same skill
    (:func:`_shadows`).
    """
    if source.is_dir():
        if not destination.is_dir():
            return False
        left = {p.relative_to(source) for p in source.rglob("*") if p.is_file()}
        right = {
            p.relative_to(destination) for p in destination.rglob("*") if p.is_file()
        } - {_COPY_RECEIPT}
        return left == right and all(
            (source / rel).read_bytes() == (destination / rel).read_bytes()
            for rel in left
        )
    return destination.is_file() and source.read_bytes() == destination.read_bytes()


def _symlinks_work() -> bool:
    """Can this process create a symlink at all?

    On Windows it usually cannot: ``os.symlink`` needs Developer Mode or an elevated
    process, and the failure is a ``OSError`` at call time rather than anything you can
    read off the platform name. Probing in a temporary directory answers it without
    touching the host's config, so a dry run predicts the same thing the real run does.
    """
    with tempfile.TemporaryDirectory() as tmp:
        try:
            os.symlink(tmp, Path(tmp) / "probe", target_is_directory=True)
        except (OSError, NotImplementedError, AttributeError):
            return False
    return True


#: The sentence each verdict is printed with, by what :func:`skill.install_bundled` found
#: at the destination (``found``): the reason a reader acts on.
_REASONS = {
    ("install", ""): "not present",
    ("install", "link"): "replacing a link that pointed elsewhere",
    ("install", "copy"): "replacing different content",
    ("install", "other"): "replacing different content",
    ("ok", "link"): "already linked to this package",
    ("ok", "copy"): "an identical copy is already there",
    ("conflict", "link"): "a link pointing somewhere else is already there",
    ("conflict", "other"): "something else with this name is already there",
}


def _body(skill_dir: Path) -> str:
    """A skill's text minus its ``name:`` line, which legitimately differs under an alias."""
    try:
        text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    except OSError:
        return ""
    return "\n".join(l for l in text.splitlines() if not l.startswith("name:"))


def _defers_to(skill_dir: Path, name: str) -> bool:
    """Whether a line of the skill opens by telling its reader to read ``name`` first.

    A mention is not enough: a stale copy of the rules names the shipped skill too, and
    quotes this very sentence.
    """
    opening = f"Read the `{name}` skill first"
    lines = _body(skill_dir).splitlines()
    return any(line.lstrip("*").startswith(opening) for line in lines)


def _shadows(assets: Sequence[Asset], host: Path) -> list[dict[str, Any]]:
    """Report each bare alias name that exists in the host and is not our shipped copy.

    Read-only. ``same_text`` compares bodies, so a reader can tell "a stale duplicate"
    from "a different edition of the same rule" before choosing which one to keep.
    """
    rows = []
    for asset in assets:
        alias = ALIASES.get(asset.name)
        if asset.kind != "skill" or not alias:
            continue
        found = host / _HOST_SUBDIR["skill"] / alias
        if not (found.exists() or found.is_symlink()):
            continue
        try:
            resolved = found.resolve()
        except OSError:
            resolved = found
        if resolved == asset.source.resolve() or _identical(asset.source, found):
            continue
        if _defers_to(resolved, asset.name):
            continue
        rows.append(
            {
                "name": alias,
                "shadows": asset.name,
                "path": str(found),
                "resolves_to": str(resolved),
                "dangling": not resolved.exists(),
                "same_text": _body(resolved) == _body(asset.source),
            }
        )
    return rows


def install_skills(
    *,
    target: str | Path | None = None,
    only: Sequence[str] | None = None,
    copy: bool = False,
    force: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Make the bundled skills and subagent visible to an agent host. Idempotent.

    Links each one into ``target`` (default: ``CLAUDE_CONFIG_DIR`` or ``~/.claude``) so
    that upgrading the package upgrades the skill. ``copy=True`` takes a copy instead,
    which is also what happens by itself where symlinks are unavailable.

    Returns the plan it carried out -- one row per asset, each carrying its verdict and
    the reason for it. ``dry_run=True`` returns the same plan having touched nothing,
    which is the only way to see what a run would do *before* it does it.

    Nothing that is already there is overwritten: an occupied destination reads
    ``conflict`` and is left exactly as it was until ``force=True``. A link whose target
    is gone (a removed virtual environment's copy) holds nothing, so it is replaced.

    The placing is :func:`skill.install_bundled`, the fleet's one installer
    (addaix/crowsnest#229); this function keeps openloops' plan shape, its reasons and the ``shadowed`` check.

    ``only=`` installs a subset by name. The case it exists for: you already have your
    own capture skill, adapted to your own fleet, and a second one competing for the same
    triggers is worse than either alone -- so take the reader and the subagent and leave
    the capture skill out.

    The plan's ``shadowed`` list names any bare-named skill (``needs-human``) that
    resolves somewhere other than the shipped copy, and whether its text matches ours;
    nothing is changed on its account.

    >>> plan = install_skills(target='/nonexistent/host', only=['openloops'], dry_run=True)
    >>> [row['name'] for row in plan['actions']]
    ['openloops']

    >>> plan = install_skills(target='/nonexistent/host', dry_run=True)
    >>> plan['counts']['install'] == len(list(bundled())), plan['dry_run']
    (True, True)
    >>> sorted({row['action'] for row in plan['actions']})
    ['install']
    """
    from skill import install_bundled, install_counts

    host = host_dir(target)
    assets = list(bundled())
    if only is not None:
        wanted = {str(name).strip() for name in only if str(name).strip()}
        known = {asset.name for asset in assets}
        unknown = wanted - known
        if unknown:
            raise ValueError(
                f"no bundled asset named {', '.join(sorted(unknown))}; "
                f"available: {', '.join(sorted(known))}"
            )
        assets = [asset for asset in assets if asset.name in wanted]
    shadowed = _shadows(assets, host)
    placed = install_bundled(
        skills_dir().parent,
        homes=[host],
        only=[asset.name for asset in assets],
        force=force,
        dry_run=dry_run,
        copy=copy,
    )
    copied = copy or not _symlinks_work() or any(r["method"] == "copy" for r in placed)
    method = "copy" if copied else "symlink"
    rows = [
        {
            "kind": r["kind"],
            "name": r["name"],
            "source": r["source"],
            "destination": r["destination"],
            "action": r["action"],
            # a dry run says how it would place each one, as a real run does
            "method": r["method"] or (method if r["action"] == "install" else ""),
            "reason": _REASONS.get((r["action"], r["found"]), r["reason"]),
        }
        for r in sorted(placed, key=lambda r: r["name"])
    ]
    return {
        "target": str(host),
        "method": method,
        "dry_run": dry_run,
        "actions": rows,
        "counts": install_counts(rows),
        "shadowed": shadowed,
    }
