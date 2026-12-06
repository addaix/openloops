"""Coverage for `closer`: the `gh` wrapper, unreadable reads, and each failing write.

The closer is the one module that writes to GitHub, so its failure paths are the ones that
must be known: a failed read writes nothing, a failed comment closes nothing, a failed
label is said in the reason rather than lost.
"""

import json
import subprocess

import pytest

from openloops import closer
from test_runbook import FakeGh, _issue

REF = "me/r#1"


def _report(gh, **kw):
    kw = {"attempt": "a1", "owners": ("me",), "shared_repos": (), "login": "me", **kw}
    return closer.report(REF, gh=gh, **kw)


def _gh(body="**Verify:** `gh issue view 9`", **kw):
    return FakeGh({REF: _issue(body, **kw)})


# --------------------------------------------------------------------------- _gh_cli


def test_gh_cli_says_so_when_gh_is_not_installed(monkeypatch):
    monkeypatch.setattr(closer.shutil, "which", lambda name: None)
    status, out = closer._gh_cli(["api", "user"])
    assert status == 127 and "not on PATH" in out


@pytest.mark.parametrize("exc", [subprocess.TimeoutExpired("gh", 1), OSError("boom")])
def test_gh_cli_turns_a_timeout_or_os_error_into_status_124(monkeypatch, exc):
    monkeypatch.setattr(closer.shutil, "which", lambda name: "/bin/gh")

    def run(*a, **k):
        raise exc

    monkeypatch.setattr(closer.subprocess, "run", run)
    assert closer._gh_cli(["x"])[0] == 124


@pytest.mark.parametrize(
    "code, stdout, stderr, expected",
    [(0, "fine", "ignored", "fine"), (1, "ignored", "bad", "bad")],
)
def test_gh_cli_returns_stdout_on_success_and_stderr_on_failure(
    monkeypatch, code, stdout, stderr, expected
):
    monkeypatch.setattr(closer.shutil, "which", lambda name: "/bin/gh")
    seen = {}

    def run(cmd, **k):
        seen.update(cmd=cmd, input=k["input"])
        return subprocess.CompletedProcess(cmd, code, stdout, stderr)

    monkeypatch.setattr(closer.subprocess, "run", run)
    assert closer._gh_cli(["issue", "view"], input="body") == (code, expected)
    assert seen == {"cmd": ["/bin/gh", "issue", "view"], "input": "body"}


# ------------------------------------------------------------------------ read_issue


def test_read_issue_refuses_a_login_that_is_not_one():
    with pytest.raises(ValueError, match="not a GitHub login"):
        closer.read_issue(REF, gh=_gh(), login='me" or true or "')


def test_read_issue_reads_nothing_when_the_comments_cannot_be_read():
    inner = _gh()

    def gh(args, *, input=None):
        if args[0] == "api" and args[1].endswith("/comments"):
            return 1, "HTTP 502"
        return inner(args, input=input)

    with pytest.raises(LookupError, match="could not read its comments"):
        closer.read_issue(REF, gh=gh)


def test_an_unparsable_collaborator_count_counts_as_unreadable():
    inner = _gh()

    def gh(args, *, input=None):
        if args[0] == "api" and "/collaborators?" in args[1]:
            return 0, "not-a-number"
        return inner(args, input=input)

    assert closer.read_issue(REF, gh=gh)["outside_collaborators"] is None


# ------------------------------------------------------------------------- the text


def test_safe_withholds_a_credential_and_an_unrewritable_path(monkeypatch):
    assert closer._safe("plain") == "plain"
    assert "credential" in closer._safe("token ghp_" + "a" * 36)

    def broken(text):
        raise AssertionError

    monkeypatch.setattr(closer, "scrub", broken)
    assert "path could not be rewritten" in closer._safe("x")


def test_a_comment_names_who_reported_it():
    text = closer._comment(
        "step s1", "done", source="", check="", status=0, attempt="a1", by="agent-7"
    )
    assert "Reported by" in text and "agent-7" in text


# ------------------------------------------------------------------- report: failures


def test_report_writes_nothing_when_the_issue_cannot_be_read():
    def gh(args, *, input=None):
        return 1, "HTTP 500"

    out = _report(gh)
    assert out["action"] == "error" and "could not read" in out["reason"]


def test_report_with_a_login_that_is_not_one_is_refused_not_raised():
    out = _report(_gh(), login="not a login")
    assert out["action"] == "refused" and "not a GitHub login" in out["reason"]


class _Deliver:
    """A deliver seam whose writes fail on request, recording what it was asked."""

    def __init__(self, *, comment=True, close=True, label=True):
        self.ok = {"comment": comment, "close": close, "label": label}
        self.calls = []

    def comment(self, ref, body):
        self.calls.append("comment")
        return self.ok["comment"], "comment refused"

    def close(self, ref):
        self.calls.append("close")
        return self.ok["close"], "close refused"

    def label(self, ref, name, *, add):
        self.calls.append(("label", name, add))
        return self.ok["label"], "label refused"


def test_a_failed_comment_closes_nothing():
    deliver = _Deliver(comment=False)
    out = _report(
        _gh(), run_check=lambda c: closer.PredicateOutcome(0, ""), deliver=deliver
    )
    assert out["action"] == "error" and "the comment failed" in out["reason"]
    assert deliver.calls == ["comment"]


def test_a_failed_close_after_the_comment_is_an_error_that_says_so():
    deliver = _Deliver(close=False)
    out = _report(
        _gh(), run_check=lambda c: closer.PredicateOutcome(0, ""), deliver=deliver
    )
    assert (
        out["action"] == "error" and "close failed after the comment" in out["reason"]
    )


def test_a_failed_attempted_label_is_named_in_the_reason():
    deliver = _Deliver(label=False)
    out = _report(
        _gh(), run_check=lambda c: closer.PredicateOutcome(1, ""), deliver=deliver
    )
    assert out["action"] == "attempted"
    assert f"`{closer.ATTEMPTED_LABEL}` label could not be added" in out["reason"]


def test_a_report_only_outcome_can_be_a_dry_run_and_a_failed_comment():
    dry = _report(_gh(), outcome="blocked", note="waiting", dry_run=True)
    assert dry["action"] == "reported" and "comment" in dry and not dry["commented"]
    failed = _report(_gh(), outcome="needs-owner", deliver=_Deliver(comment=False))
    assert failed["action"] == "error" and "the comment failed" in failed["reason"]
