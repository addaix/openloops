"""Coverage for `pile`: the refusals and fallbacks that the happy-path tests skip.

Every one of these is a place where the pile either refuses to write or falls back to
the cautious reading (an unreadable repo is not provably private; a public issue never
repeats the dictation or carries a credential).
"""

import pytest

from openloops import pile as P
from test_pile import ME, NOW, REPO, FakeGh, _issue


def _plan(gh, kind, number=1, **kw):
    kw = {"reading": "my reading", "repo": REPO, "run_gh": gh, **ME, **kw}
    return P.plan(number, kind, **kw)


def test_an_item_as_a_dict_has_lists_and_a_rounded_age():
    gh = FakeGh([_issue(1, "first", created="2026-11-20T00:00:00Z")])
    d = P.items(repo=REPO, run_gh=gh)[0].as_dict(now=NOW)
    assert d["age_days"] == 5.5 and isinstance(d["labels"], list)
    assert d["comments"] == [] and d["number"] == 1


def test_the_pile_repo_is_the_argument_then_the_env_then_the_login(monkeypatch):
    monkeypatch.delenv("OPENLOOPS_PILE_REPO", raising=False)
    assert P.pile_repo("a/b") == "a/b"
    seen = []

    def gh(args, *, timeout):
        seen.append(args)
        return "me\n"

    assert P.pile_repo(run_gh=gh) == "me/_pile" and seen == [
        ["api", "user", "-q", ".login"]
    ]
    monkeypatch.setenv("OPENLOOPS_PILE_REPO", "env/_pile")
    assert P.pile_repo(run_gh=gh) == "env/_pile"


def test_the_default_gh_runner_is_the_packages_own(monkeypatch):
    from openloops import obligations

    monkeypatch.setattr(obligations, "_gh", lambda args, timeout: "from-obligations")
    assert P._run(None, ["api", "user"]) == "from-obligations"


def test_a_hint_routes_to_an_issue_and_no_hint_asks():
    gh = FakeGh(
        [_issue(1, "label overlap", labels=("pile", "cosmograph")), _issue(2, "hm")]
    )
    by_number = {p["number"]: p for p in P.propose(P.items(repo=REPO, run_gh=gh))}
    assert by_number[1]["kind"] == "issue" and "cosmograph" in by_number[1]["why"]
    assert by_number[2]["kind"] == "ask"


def test_a_signature_needs_the_agent_to_name_itself():
    with pytest.raises(ValueError, match="must name itself"):
        P.signature("", "https://claude.ai/code/session_01X")


def test_a_repo_that_cannot_be_read_is_not_provably_private():
    def broken(args, *, timeout):
        raise RuntimeError("gh is down")

    assert P.is_own_private("owner/x", owner="owner", run_gh=broken) is False

    # no collaborator output at all: also not provable
    class Silent(FakeGh):
        def __call__(self, args, *, timeout):
            if args[0] == "api" and "collaborators" in args[1]:
                return "  \n"
            return super().__call__(args, timeout=timeout)

    assert P.is_own_private("owner/x", owner="owner", run_gh=Silent()) is False


def test_planning_refuses_an_unknown_kind_and_a_missing_reading():
    gh = FakeGh([_issue(1, "x")])
    with pytest.raises(ValueError, match="unknown kind"):
        _plan(gh, "nonsense")
    with pytest.raises(ValueError, match="say how you read"):
        _plan(gh, "idea", reading="  ")


def test_an_issue_plan_needs_a_target_a_title_and_a_body():
    with pytest.raises(ValueError, match="needs target_repo, title and issue_body"):
        _plan(FakeGh([_issue(1, "x")]), "issue", target_repo="owner/_priv", title="t")


def test_a_public_issue_never_repeats_the_dictation():
    gh = FakeGh(
        [_issue(1, "Ana said the cosmograph client hates the overlapping labels")],
        visibility="PUBLIC",
    )
    with pytest.raises(ValueError, match="never the dictation"):
        _plan(
            gh, "issue", target_repo="org/pub", title="t",
            issue_body="Ana said the cosmograph client hates the overlapping labels",
        )  # fmt: skip


def test_a_public_issue_with_a_credential_is_refused():
    gh = FakeGh([_issue(1, "x")], visibility="PUBLIC")
    with pytest.raises(ValueError, match="credential or a home path"):
        _plan(
            gh, "issue", target_repo="org/pub", title="t",
            issue_body="use ghp_" + "a" * 36,
        )  # fmt: skip


def test_an_idea_plan_files_the_idea_then_notes_it_on_the_item():
    plan = _plan(FakeGh([_issue(1, "idea: a podcast")]), "idea", title="Podcast")
    assert plan["steps"][0]["op"] == "idea"
    assert plan["steps"][0]["summary"] == "my reading"
    assert P.RESULT in plan["steps"][1]["body"]
