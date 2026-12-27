"""A repository is the person's own when nobody else has access to it: an organisation's
members count as outside collaborators do, and an answer that cannot be read is a no."""

import json
import re
from datetime import datetime, timezone

import pytest

from openloops import closer
from openloops import runbook_issue as ri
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
    """A fake ``gh`` over one repository: who has access to it, by affiliation. It counts
    as the real one does, from the query it is given, so a wrong query gives a wrong count.
    """

    def __init__(
        self, *, members=("Me",), outside=(), login="me", listed=True, url=REF
    ):
        self.members, self.outside = list(members), list(outside)
        self.login, self.listed = login, listed
        self.url = url
        self.calls = []

    def __call__(self, args, *, input=None):
        args = list(args)
        self.calls.append(args)
        if args[:2] == ["api", "user"]:
            return (0, f"{self.login}\n") if self.login else (1, "HTTP 401")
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
        if not self.listed:
            return (
                1,
                "HTTP 403: Must have push access to view repository collaborators.",
            )
        everyone = "affiliation=all" in args[1]
        people = self.outside + (self.members if everyone else [])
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


SHARED = [
    (dict(members=("Me", "ana")), "(1 other with access)"),
    (dict(members=("Me", "ana", "bo")), "(2 others with access)"),
    (dict(outside=("client",)), "(1 other with access)"),
    (dict(members=("Me", "ana"), outside=("client",)), "(2 others with access)"),
    (dict(members=()), "unknown number of others with access)"),
    (dict(listed=False), "unknown number of others with access)"),
]


@pytest.mark.parametrize("who, said", SHARED)
def test_a_repository_somebody_else_has_access_to_is_refused(tmp_path, who, said):
    for close in (lambda gh: _by_voice(gh, tmp_path), _report):
        gh = Org(**who)
        row = close(gh)
        assert row["action"] == "refused" and said in row["reason"], row
        assert "is shared (" in row["reason"] and gh.writes == []
    issue = closer.read_issue(REF, gh=Org(**who))
    assert said in closer.decision_refusal(issue, owners=("org",))


def test_an_organisations_repository_only_the_person_reads_is_their_own(tmp_path):
    """The login itself is not another reader, however its letters are cased."""
    assert _by_voice(Org(), tmp_path)["action"] == "closed"
    assert _report(Org())["action"] == "closed"


def test_each_list_opens_a_shared_repository_to_its_own_kind_of_close(tmp_path):
    who = dict(members=("Me", "ana"))
    assert _report(Org(**who), shared_repos=(REPO,))["action"] == "closed"
    allowed = _by_voice(Org(**who), tmp_path, voice_shared_repos=(REPO,))
    assert allowed["action"] == "closed"
    gh = Org(**who)
    assert _by_voice(gh, tmp_path, shared_repos=(REPO,))["action"] == "refused"
    assert gh.writes == []


def test_a_moved_issue_is_judged_by_the_repository_it_lives_in(tmp_path):
    """The list names the repository people can read now, not the one it was asked by."""
    gh = Org(members=("Me", "ana"), url="org/team#3")
    row = _by_voice(gh, tmp_path, voice_shared_repos=(REPO,))
    assert row["action"] == "refused" and "org/team is shared" in row["reason"]


def test_without_a_login_to_leave_out_nothing_is_counted_and_it_is_shared():
    gh = Org(login="")
    assert closer.read_issue(REF, gh=gh)["outside_collaborators"] is None
    assert not any("/collaborators?" in " ".join(c) for c in gh.calls)


@pytest.mark.parametrize("answer", [(0, ""), (0, "\n"), (0, "null\n"), (1, "0\n")])
def test_an_answer_that_is_not_a_count_is_unreadable(answer):
    assert closer.other_readers(REPO, login="me", gh=lambda args: answer) is None


def test_the_voice_list_is_read_from_the_config_file(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"closer": {"voice_shared_repos": [REPO]}}))
    got = closer.close_settings(environ={}, path=path)
    assert got == CloseSettings(voice_shared_repos=(REPO,))


def test_the_reviewer_is_told_how_many_others_read_the_repository():
    gh = Org(members=("Me", "ana", "bo"))
    rows = ri._github_facts(REPO, run=lambda argv: gh(argv[1:]))
    assert f"{REPO} has 0 outside collaborators" in rows
    assert (
        f"{REPO} has 2 others with access, an organisation's members included" in rows
    )
    gh = Org(listed=False)
    rows = ri._github_facts(REPO, run=lambda argv: gh(argv[1:]))
    assert any(f"{REPO} has an unknown number of others" in row for row in rows)
