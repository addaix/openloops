"""A draft on its way to a public tracker: cleaned, or refused with the reason.

What an agent writes about a blocker is composed from a failing command and the machine it
ran on, which is where home paths and credentials are. :func:`clean_draft` is the last look
before it is published (``ol task-scrub``; the ``openloops-needs-human`` skill runs it on
every title, body and comment): home paths are rewritten, and a credential, another
absolute path or a template placeholder nobody filled in refuses the whole draft.

>>> clean_draft({"title": "Set the token", "body": "**Ask:** set it"})["title"]
'Set the token'
"""

from __future__ import annotations

import os
import re
import uuid
from collections.abc import Iterable, Mapping
from pathlib import Path

from openloops.egress import CredentialFound, default_aliases, scrub

#: What :func:`openloops.egress.scrub` leaves alone: an absolute path outside a home.
_OTHER_PATH = re.compile(r"(?<![\w~.:/-])/(?!/)[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)+")
#: ``<the ask, in one line>``. The space tells it from ``<details>`` and ``Dict<str, int>``
#: (the lookbehind), the missing ``=`` from a real tag with attributes. It may be wrapped,
#: but not across a blank line: then it is two stray brackets.
#: The lengths are bounded so that a stray ``<`` in a long body stays cheap to rule out.
_WRAP = r"\n(?![ \t]*\n)"
_INSIDE = rf"(?:[^<>=\n]|{_WRAP}){{0,400}}"
_PLACEHOLDER = re.compile(rf"(?<!\w)<[a-z]{_INSIDE}(?:[^\S\n]|{_WRAP}){_INSIDE}>")


class DraftRefused(ValueError):
    """The draft must not be published as it is; the message says why and what to do."""


def clean_draft(
    texts: Mapping[str, str],
    *,
    aliases: Mapping[str, str] | None = None,
    paths_reviewed: bool = False,
) -> dict[str, str]:
    """``texts`` (``{name: text}``) safe to publish, or :class:`DraftRefused`.

    ``aliases`` are the path rewrites (default: this machine's home to ``~``).
    ``paths_reviewed`` says that someone looked at the absolute paths left and that they
    are not local ones: a URL's path, an API route, a quoted line of configuration.

    >>> clean_draft({"body": "see /etc/" + "app/app.conf"})
    Traceback (most recent call last):
    ...
    openloops.draft.DraftRefused: absolute paths that are not rewritten for you:
      body:1  /etc/app/app.conf
    Write a repo-relative path, or the role instead of the place.
    >>> clean_draft({"title": "<the ask, imperative>"})
    Traceback (most recent call last):
    ...
    openloops.draft.DraftRefused: template placeholders nobody filled in:
      title:1  <the ask, imperative>
    Write the real text.
    """
    aliases = default_aliases() if aliases is None else aliases
    clean = {}
    for name, text in texts.items():
        try:
            clean[name] = scrub(text, aliases=aliases, where=name)
        except CredentialFound as found:
            raise DraftRefused(
                f"{found}\nAsk the owner for safe wording; do not redact it and publish."
            ) from None
    if holes := _places(clean, _PLACEHOLDER):
        raise DraftRefused(
            f"template placeholders nobody filled in:\n{holes}\nWrite the real text."
        )
    paths = "" if paths_reviewed else _places(clean, _OTHER_PATH)
    if paths:
        raise DraftRefused(
            f"absolute paths that are not rewritten for you:\n{paths}\n"
            "Write a repo-relative path, or the role instead of the place."
        )
    return clean


def folder_aliases(
    names: Iterable[str], *, env: Mapping[str, str] | None = None
) -> dict[str, str]:
    """``{folder: "$NAME"}`` for the environment variables ``names``; one not set is left out.

    Only a folder below the home folder can be written as a variable: a path there is
    rewritten anyway, so this changes what it reads as and never lets another path through.

    >>> home = str(Path.home())
    >>> folder_aliases(["WORK", "NOT_SET"], env={"WORK": home + "/work/"}) == {home + "/work": "$WORK"}
    True
    >>> folder_aliases(["WORK"], env={"WORK": "/"})
    Traceback (most recent call last):
    ...
    openloops.draft.DraftRefused: $WORK is not a folder below your home folder: /
    """
    env = os.environ if env is None else env
    found = {}
    for name in filter(env.get, names):
        folder = os.path.normpath(env[name])
        if not folder.startswith(str(Path.home()) + os.sep):
            raise DraftRefused(
                f"${name} is not a folder below your home folder: {env[name]}"
            )
        found[folder] = f"${name}"
    return found


def clean_files(files: Iterable[str | Path], **how) -> None:
    """:func:`clean_draft` on the files, in place: all of them, or none."""
    paths = {str(file): Path(file).resolve() for file in files}
    texts = {}
    for name, path in paths.items():
        try:
            texts[name] = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as odd:
            raise DraftRefused(f"{name} is not UTF-8 text ({odd.reason})") from None
    staged = []
    try:
        for name, text in clean_draft(texts, **how).items():
            temp = paths[name].with_name(f".{paths[name].name}.{uuid.uuid4().hex}")
            staged.append((temp, paths[name]))
            temp.write_text(text, encoding="utf-8")
        for temp, path in staged:
            os.replace(temp, path)
    finally:
        for temp, _ in staged:
            temp.unlink(missing_ok=True)


def _places(texts: Mapping[str, str], pattern: re.Pattern) -> str:
    """Every match of ``pattern``, one ``name:line  match`` per line."""
    return "\n".join(
        f"  {name}:{number}  {' '.join(match.group(0).split()).rstrip('.,;:')}"
        for name, text in texts.items()
        for match in pattern.finditer(text)
        for number in [text.count("\n", 0, match.start()) + 1]
    )
