"""A close on the person's spoken word, and the icebox's reason, stay where nobody else has
access: an organisation's members count, and an answer that cannot be read is a no."""

import json
import re
from datetime import datetime, timezone

import pytest

from openloops import closer
from openloops.closer import CloseSettings
from openloops.word_close import close_on_word

REPO = "org/private"
REF = f"{REPO}#7"
NOW = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
#: What ``other_readers`` asks ``gh`` to count: everyone but one login, in any case.
COUNTED = re.compile(
    r'if length == 0 then "nobody" else '
    r'\[\.\[\] \| select\(\(\.login \| ascii_downcase\) != "([^"]+)"\)\] \| length end'
)


class Org:
    """A fake ``gh`` over one issue: who has access to its repository, by affiliation. It
    counts as the real one does, from the query it is given, so a wrong query gives a wrong
    count. ``alone``: repositories only the person has access to, whoever is here."""

    def __init__(self, *, members=("Me",), outside=(), listed=True, url=REF, alone=()):
        self.members, self.outside = list(members), list(outside)
        self.listed, self.url, self.alone = listed, url, alone
        self.calls = []

    def __call__(self, args, *, input=None):
        args = list(args)
        self.calls.append(args)
        if args[:2] == ["api", "user"]:
            return 0, "me\n"
        if args[:2] == ["repo", "view"]:
            return 0, "PRIVATE\n"
        if args[:2] == ["issue", "view"]:
            repo, number = self.url.split("#")
            return 0, json.dumps(
                {
                    "state": "OPEN",
                    "title": "Renew the certificate",
                    "author": {"login": "me"},
                    "labels": [{"name": "manual-task"}],
                    "body": "**Verify:** `test -f done`",
                    "url": f"https://github.com/{repo}/issues/{number}",
                }
            )
        if args[0] == "api" and "/collaborators?" in args[1]:
            return self._collaborators(args)
        if args[0] == "api" and args[-1] == ".pull_request != null":
            return 0, "false\n"
        return 0, ""

    def _collaborators(self, args):
        everyone = "affiliation=all" in args[1]
        if everyone and not self.listed:
            return (
                1,
                "HTTP 403: Must have push access to view repository collaborators.",
            )
        people = self.outside + (self.members if everyone else [])
        if any(args[1].startswith(f"repos/{repo}/") for repo in self.alone):
            people = ["Me"] if everyone else []
        jq = args[args.index("--jq") + 1]
        if jq != "length":
            me = COUNTED.fullmatch(jq)[1]
            if not people:
                return 0, "nobody\n"
            people = [p for p in people if p.lower() != me]
        return 0, f"{len(people)}\n"

    @property
    def writes(self):
        verbs = (["issue", "close"], ["issue", "edit"], ["issue", "comment"])
        return [c for c in self.calls if c[:2] in (*verbs, ["label", "create"])]


def _by_voice(gh, tmp_path, **settings):
    return close_on_word(
        REPO,
        7,
        reason="not planned",
        comment="it went elsewhere",
        expect_title="renew the certificate",
        gh=gh,
        settings=CloseSettings(owners=("org",), **settings),
        ledger=tmp_path / "ledger.jsonl",
        now=NOW,
    )


def _report(gh, **kw):
    kw = {"owners": ("org",), "login": "me", "shared_repos": (), **kw}
    passes = lambda command: closer.PredicateOutcome(0)  # noqa: E731
    return closer.report(REF, attempt="a", gh=gh, run_check=passes, **kw)


def _icebox(gh, **kw):
    kw = {"owners": ("org",), "login": "me", "shared_repos": (), "now": NOW, **kw}
    return closer.icebox_issue(REF, until="90d", why="the budget", gh=gh, **kw)


@pytest.mark.parametrize(
    "who, said",
    [
        (dict(members=("Me", "ana")), "(1 other with access)"),
        (dict(members=("Me", "ana", "bo")), "(2 others with access)"),
        (dict(outside=("client",)), "(1 other with access)"),
        (dict(members=("Me", "ana"), outside=("client",)), "(2 others with access)"),
        (dict(members=()), "(an unknown number of others with access)"),
        (dict(listed=False), "(an unknown number of others with access)"),
    ],
)
def test_no_spoken_close_where_somebody_else_has_access(tmp_path, who, said):
    gh = Org(**who)
    row = _by_voice(gh, tmp_path)
    assert row["action"] == "refused", row
    assert row["reason"] == f"{REPO} is shared {said}" and gh.writes == []


def test_a_spoken_close_where_only_the_person_has_access(tmp_path):
    """The login itself is not another one, however its letters are cased."""
    assert _by_voice(Org(), tmp_path)["action"] == "closed"


def test_only_the_voice_list_opens_a_shared_repository_to_a_spoken_close(tmp_path):
    who = dict(members=("Me", "ana"), outside=("client",))
    listed = _by_voice(Org(**who), tmp_path, voice_shared_repos=(REPO,))
    assert listed["action"] == "closed"
    gh = Org(**who)
    assert _by_voice(gh, tmp_path, shared_repos=(REPO,))["action"] == "refused"
    assert gh.writes == []


def test_a_moved_issue_is_judged_by_the_repository_it_lives_in(tmp_path):
    """Who is counted, and what the list names, is where people can read it now, not the
    repository it was asked by."""
    moved = dict(members=("Me", "ana"), url="org/team#3")
    gh = Org(**moved, alone=(REPO,))
    row = _by_voice(gh, tmp_path, voice_shared_repos=(REPO,))
    assert row["action"] == "refused" and "org/team is shared" in row["reason"]
    assert gh.writes == []
    assert _by_voice(Org(**moved, alone=("org/team",)), tmp_path)["action"] == "closed"


def test_the_writers_that_ask_for_more_count_outside_collaborators():
    """A passing check closes in an organisation's repository; an outside collaborator
    still has it refused."""
    assert _report(Org(members=("Me", "ana")))["action"] == "closed"
    gh = Org(outside=("client",))
    assert _report(gh)["action"] == "refused" and gh.writes == []
    issue = closer.read_issue(REF, gh=Org(members=("Me", "ana"), outside=("client",)))
    assert issue["outside_collaborators"] == 1


@pytest.mark.parametrize(
    "who, shown",
    [
        (dict(), True),
        (dict(members=("Me", "ana")), False),
        (dict(listed=False), False),
        (dict(members=()), False),
    ],
)
def test_the_icebox_shows_its_reason_only_where_nobody_else_has_access(who, shown):
    gh = Org(**who)
    row = _icebox(gh)
    assert row["action"] == "iceboxed" and row["why_shown"] is shown
    said = _icebox(Org(**who), dry_run=True)["comment"]
    assert ("the budget" in said) is shown


@pytest.mark.parametrize("answer", [(0, ""), (0, "\n"), (0, "nobody\n"), (1, "0\n")])
def test_an_answer_that_is_not_a_count_is_unreadable(answer):
    assert closer.other_readers(REPO, login="me", gh=lambda args: answer) is None


def test_without_a_login_to_leave_out_nothing_is_asked():
    gh = Org()
    assert closer.other_readers(REPO, login="", gh=gh) is None and gh.calls == []


def test_the_voice_list_is_read_from_the_config_file(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"closer": {"voice_shared_repos": [REPO]}}))
    got = closer.close_settings(environ={}, path=path)
    assert got == CloseSettings(voice_shared_repos=(REPO,))
