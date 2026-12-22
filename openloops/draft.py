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
import shutil
import uuid
from collections.abc import Iterable, Mapping
from pathlib import Path

from openloops.egress import CredentialFound, default_aliases, rewrite_paths, scrub

#: What :func:`openloops.egress.scrub` leaves alone: an absolute path outside a home.
_OTHER_PATH = re.compile(r"(?<![\w~.:/-])/(?!/)[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)+")
#: ``<the ask, in one line>``. The space tells it from ``<details>`` and ``Dict<str, int>``
#: (the lookbehind), the missing ``=`` from a real tag with attributes. It may be wrapped,
#: but not across a blank line or over more than :data:`MAX_WRAPS` lines: then it is two
#: stray brackets (a redirection, a comparison).
_PLACEHOLDER = re.compile(r"(?<!\w)<[a-z][^\s<>=]*(?=\s)(?:[^<>=\n]|\n(?![ \t]*\n))*>")
MAX_WRAPS = 2


class DraftRefused(ValueError):
    """The draft must not be published as it is; the message says why and what to do."""


def clean_draft(
    texts: Mapping[str, str],
    *,
    folders: Mapping[str, str] | None = None,
    paths_reviewed: bool = False,
) -> dict[str, str]:
    """``texts`` (``{name: text}``) safe to publish, or :class:`DraftRefused`.

    ``folders`` are folders to write another way, as :func:`folder_names` gives them. They
    play no part in the checks, so they never change what is refused.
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
    Write the real text (or, for a redirection or a comparison, a space after the `<`).
    """
    clean = {}
    for name, text in texts.items():
        try:
            clean[name] = scrub(text, where=name)
        except CredentialFound as found:
            raise DraftRefused(
                f"{found}\nAsk the owner for safe wording; do not redact it and publish."
            ) from None
    if holes := _places(clean, _PLACEHOLDER):
        raise DraftRefused(
            f"template placeholders nobody filled in:\n{holes}\nWrite the real text "
            "(or, for a redirection or a comparison, a space after the `<`)."
        )
    paths = "" if paths_reviewed else _places(clean, _OTHER_PATH)
    if paths:
        raise DraftRefused(
            f"absolute paths that are not rewritten for you:\n{paths}\n"
            "Write a repo-relative path, or the role instead of the place."
        )
    if not folders:
        return clean
    aliases = {**default_aliases(), **folders}
    return {name: rewrite_paths(text, aliases) for name, text in texts.items()}


def folder_names(
    names: Iterable[str], *, env: Mapping[str, str] | None = None
) -> dict[str, str]:
    """``{folder: "$WORK"}`` for the environment variables ``names``; one not set is left out.

    The value must be a folder below the home folder. A refusal never shows it: a name
    given by mistake may hold a secret.

    >>> work = str(Path.home() / "work")
    >>> folder_names(["WORK", "NOT_SET"], env={"WORK": work + "/"}) == {work: "$WORK"}
    True
    >>> folder_names(["WORK"], env={"WORK": "/"})
    Traceback (most recent call last):
    ...
    openloops.draft.DraftRefused: $WORK does not name a folder below your home folder
    """
    env = os.environ if env is None else env
    home = str(Path.home()) + os.sep
    found = {}
    for name in filter(env.get, names):
        folder = os.path.normpath(env[name])
        if not folder.startswith(home):
            raise DraftRefused(f"${name} does not name a folder below your home folder")
        for spelling in (folder, env[name].rstrip("/\\")):  # Windows mixes `/` and `\`
            found[spelling] = f"${name}"
    return found


def clean_files(files: Iterable[str | Path], **how) -> None:
    """:func:`clean_draft` on the files, in place; a refused or unwritable one changes none.

    (Only a disk that fails between two renames can leave the first files cleaned and the
    rest not. Running it again is harmless.)
    """
    try:
        paths = {str(file): Path(file).resolve(strict=True) for file in files}
    except RuntimeError as loop:  # what a link to itself raises before Python 3.13
        raise DraftRefused(str(loop)) from None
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
            shutil.copymode(paths[name], temp)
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
        if match.group(0).count("\n") <= MAX_WRAPS
        for number in [text.count("\n", 0, match.start()) + 1]
    )
