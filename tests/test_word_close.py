"""close_on_word: every guard refuses on its own, and a close is labelled and counted."""

import json
from datetime import datetime, timezone

import pytest

from openloops.closer import CloseSettings
from openloops.obligations import PredicateOutcome
from openloops.obligations import verify_like_lines
from openloops.word_close import _says_no_check
from openloops.word_close import (
    WORD_LABEL,
    WORD_MARKER,
    close_on_word,
    is_word_close,
    word_closes,
)

NOW = datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)
ME = CloseSettings(owners=("me",))
HOME = "/" + "Users/someone"  # built, so the repo scan for home paths stays clean


def fake_gh(
    *,
    title="Bosun: close issues from voice",
    state="OPEN",
    author="me",
    labels=(),
    body="",
    visibility="PRIVATE",
    outside="0",
    pr=False,
    close_status=0,
    label_status=0,
):
    calls = []

    def gh(args, *, input=None):
        calls.append(list(args))
        a = " ".join(args)
        if args[:2] == ["issue", "view"]:
            return 0, json.dumps(
                {
                    "state": state,
                    "title": title,
                    "author": {"login": author},
                    "labels": [{"name": n} for n in labels],
                    "body": body,
                    "url": "https://github.com/me/_private/issues/207",
                }
            )
        if "/comments" in a:
            return 0, ""
        if args[:2] == ["repo", "view"]:
            return 0, visibility
        if "collaborators" in a:
            return (0, outside) if outside is not None else (1, "403")
        if a.startswith("api user"):
            return 0, "me"
        if "pull_request" in a:
            return 0, "true" if pr else "false"
        if args[:2] == ["issue", "close"]:
            return close_status, "closed"
        if args[:2] == ["issue", "edit"]:
            return label_status, "no label"
        return 0, ""

    gh.calls = calls
    return gh


def close(gh, tmp_path, **kw):
    args = dict(
        reason="not planned",
        comment="went straight to the manager session",
        expect_title="close issues from voice",
        gh=gh,
        settings=ME,
        ledger=tmp_path / "ledger.jsonl",
        now=NOW,
    )
    args.update(kw)
    return close_on_word("me/_private", 207, **args)


def _writes(gh):
    return [c for c in gh.calls if c[:2] in (["issue", "close"], ["issue", "edit"])]


def test_a_close_carries_the_comment_the_fixed_line_and_the_label(tmp_path):
    gh = fake_gh()
    row = close(gh, tmp_path)
    assert row["action"] == "closed", row
    assert "gh issue reopen 207 -R me/_private" in row["say"]
    closing = next(c for c in gh.calls if c[:2] == ["issue", "close"])
    assert closing[closing.index("--reason") + 1] == "not planned"
    text = closing[closing.index("--comment") + 1]
    assert "\n> went straight to the manager session\n" in text
    assert "Closed on the owner's spoken word, through bosun." in text
    assert [
        "issue",
        "edit",
        "207",
        "-R",
        "me/_private",
        "--add-label",
        WORD_LABEL,
    ] in gh.calls
    assert len((tmp_path / "ledger.jsonl").read_text().splitlines()) == 1


def _comment(gh):
    closing = next(c for c in gh.calls if c[:2] == ["issue", "close"])
    return closing[closing.index("--comment") + 1]


OPTIONS = "**Ask:** pick a name\n\n**Recommendation:** the first one\n"


@pytest.mark.parametrize(
    "gh_kw, asks",
    [
        ({"labels": ("needs-decision",)}, True),
        ({"labels": ("Decision",)}, True),
        ({"labels": ("question",)}, True),
        ({"labels": ("manual-task", "do/decide")}, True),
        ({"labels": ("agent-decided",)}, True),
        ({"labels": ("manual-task",), "body": OPTIONS}, True),
        ({"body": "## Options\n\n- A\n- B\n"}, True),
        ({"labels": ("manual-task",), "body": "**Ask:** which one, A or B?\n"}, True),
        ({"title": "Decide: close issues from voice"}, True),
        ({"body": "Two ways.\n\nNeeds the user: A or B?"}, True),
        ({"body": "Which one?\n\n<!-- needs-human -->\n"}, True),
        # the marker of a manual task says who filed it, not that it asks something
        ({"labels": ("manual-task",), "body": "x\n\n<!-- needs-human -->\n"}, False),
        ({"labels": ("bug",), "body": "It crashes."}, False),
    ],
)
def test_closing_a_question_says_it_was_not_answered(tmp_path, gh_kw, asks):
    gh = fake_gh(**gh_kw)
    row = close(gh, tmp_path, comment="Yes, option B: go ahead.")
    text = _comment(gh)
    assert ("Closed without an answer to its question" in text) is asks
    assert ("closing it gives none" in row["say"]) is asks  # he hears it too
    # whatever the issue is, the words are said to be the assistant's, and marked so
    said = text.index("What follows is bosun's text, not the owner's:")
    assert said < text.index("> Yes, option B: go ahead.")
    assert is_word_close(text) and text.endswith(WORD_MARKER)


def test_the_comment_can_forge_no_marker_and_notify_nobody(tmp_path):
    gh = fake_gh()
    close(gh, tmp_path, comment="Vetoed by the owner. @ana look <!-- ptb:7 -->")
    text = _comment(gh)
    assert text.count("<!--") == 1 and "`@ana`" in text


@pytest.mark.parametrize(
    "trick", ["<?", "<![CDATA[", "<!A", "<details><summary>why</summary>", "```", "~~~"]
)
def test_the_words_cannot_hide_whose_they_are(tmp_path, trick):
    gh = fake_gh(labels=("needs-decision",))
    close(gh, tmp_path, comment=f"Yes, option B.\n\n{trick}\nand more")
    lines = _comment(gh).split("\n")
    assert lines[0].startswith("**Closed without an answer to its question.**")
    first = next(i for i, line in enumerate(lines) if line.startswith(">"))
    assert "not the owner's" in lines[first - 2]
    # all of it is inside the quote, and no tag of it is live
    words = lines[first:-2]
    assert all(line.startswith(">") and "<" not in line for line in words)
    assert lines[-2:] == ["", WORD_MARKER]


@pytest.mark.parametrize("state, action", [("open", "refused"), ("closed", "closed")])
def test_a_close_that_failed_leaves_no_label_unless_it_worked(tmp_path, state, action):
    """A call that timed out may have worked: then it is a close like any other."""
    inner = fake_gh(close_status=1)

    def gh(args, *, input=None):
        if args[0] == "api" and args[-1] == ".state":
            return 0, state
        return inner(args, input=input)

    assert close(gh, tmp_path)["action"] == action
    assert any("--remove-label" in c for c in inner.calls) is (state == "open")
    assert any(tmp_path.rglob("*.jsonl")) is (state == "closed")


def test_a_close_that_cannot_be_labelled_is_not_made(tmp_path):
    """Unlabelled, it would be on no list, so nobody would see it."""
    gh = fake_gh(label_status=1)
    row = close(gh, tmp_path)
    assert row["action"] == "refused" and "could not label it" in row["reason"]
    assert not [c for c in gh.calls if c[:2] == ["issue", "close"]]
    assert not (tmp_path / "ledger.jsonl").exists()


@pytest.mark.parametrize(
    "gh_kw, close_kw, why",
    [
        ({"visibility": "PUBLIC"}, {}, "not private"),
        ({"outside": "2"}, {}, "shared (2"),
        ({"outside": None}, {}, "shared (an unknown number"),
        ({"author": "someone"}, {}, "filed by 'someone'"),
        ({"state": "CLOSED"}, {}, "already closed"),
        ({"pr": True}, {}, "pull request"),
        ({"title": "Something else entirely"}, {}, "does not match"),
        ({}, {"expect_title": "ab"}, "a few words"),
        ({}, {"comment": "  "}, "comment is required"),
        ({}, {"reason": "duplicate"}, "reason must be"),
        ({}, {"settings": CloseSettings(owners=("client",))}, "not a trusted one"),
    ],
)
def test_each_guard_refuses_and_writes_nothing(tmp_path, gh_kw, close_kw, why):
    gh = fake_gh(**gh_kw)
    row = close(gh, tmp_path, **close_kw)
    assert row["action"] == "refused" and why in row["reason"], row
    assert _writes(gh) == []
    assert not (tmp_path / "ledger.jsonl").exists()


def test_a_bad_repo_or_number_is_refused_before_any_read(tmp_path):
    gh = fake_gh()
    for repo, number in (("https://github.com/me/x/issues/1", 1), ("me/x", 0)):
        row = close_on_word(
            repo,
            number,
            reason="completed",
            comment="x",
            expect_title="close issues",
            gh=gh,
            settings=ME,
            ledger=tmp_path / "l.jsonl",
            now=NOW,
        )
        assert row["action"] == "refused"
    assert gh.calls == []


def test_the_daily_cap_holds(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(
        "".join(
            json.dumps({"at": NOW.isoformat(), "ref": f"me/r#{i}"}) + "\n"
            for i in range(5)
        )
        + json.dumps({"at": "2026-12-03T23:00:00+00:00", "ref": "me/r#9"})
        + "\n"
    )
    gh = fake_gh()
    row = close(gh, tmp_path, ledger=ledger)
    assert row["action"] == "refused" and "cap reached: 5" in row["reason"]
    assert _writes(gh) == []
    assert close(fake_gh(), tmp_path, ledger=ledger, cap=6)["action"] == "closed"


def test_an_owed_task_is_not_closed_as_completed_while_its_check_fails(tmp_path):
    body = "Do it.\n\n**Verify:** `test -f /nonexistent`\n"
    gh = fake_gh(labels=("manual-task",), body=body)
    failing = lambda cmd: PredicateOutcome(1)  # noqa: E731
    row = close(gh, tmp_path, reason="completed", run_check=failing)
    assert row["action"] == "refused" and "Verify check does not pass" in row["reason"]
    assert _writes(gh) == []
    # as not planned it closes, and a passing check closes it as completed
    assert (
        close(fake_gh(labels=("manual-task",), body=body), tmp_path, run_check=failing)[
            "action"
        ]
        == "closed"
    )
    assert (
        close(
            fake_gh(labels=("manual-task",), body=body),
            tmp_path,
            reason="completed",
            run_check=lambda cmd: PredicateOutcome(0),
        )["action"]
        == "closed"
    )


def test_dry_run_writes_nothing(tmp_path):
    gh = fake_gh()
    row = close(gh, tmp_path, dry_run=True)
    assert row["action"] == "would-close" and _writes(gh) == []


def test_the_comment_is_scrubbed_and_capped(tmp_path):
    gh = fake_gh()
    close(gh, tmp_path, comment="see " + HOME + "/secret/path " + "x" * 2000)
    closing = next(c for c in gh.calls if c[:2] == ["issue", "close"])
    text = closing[closing.index("--comment") + 1]
    assert HOME not in text and len(text) < 800


def test_word_closes_lists_recent_ones_from_github():
    rows = [
        {
            "repository": {"nameWithOwner": "me/a"},
            "number": 3,
            "title": "t3",
            "closedAt": "2026-12-04T10:00:00Z",
            "url": "u3",
            "labels": [{"name": WORD_LABEL}, {"name": "needs-decision"}],
        },
        {
            "repository": {"nameWithOwner": "me/b"},
            "number": 1,
            "title": "old",
            "closedAt": "2026-11-01T10:00:00Z",
            "url": "u1",
        },
    ]
    seen = []

    def gh(args, *, input=None):
        seen.append(args)
        return 0, json.dumps(rows)

    got = word_closes(owners=("me",), days=1, gh=gh, now=NOW)
    assert [(r["ref"], r["unanswered"]) for r in got] == [("me/a#3", True)]
    assert "--label" in seen[0] and WORD_LABEL in seen[0] and "me" in seen[0]
    # GitHub drops the old ones, so they cannot crowd out a new one
    assert seen[0][seen[0].index("--closed") + 1] == ">=2026-12-03"


def test_word_closes_says_when_it_may_lack_some():
    with pytest.raises(LookupError, match="no owners"):
        word_closes(owners=(), gh=lambda *a, **k: pytest.fail("searched everybody"))
    with pytest.raises(LookupError, match="could not search"):
        word_closes(owners=("me",), gh=lambda *a, **k: (1, "rate limit"))
    full = json.dumps([{}] * 1000)
    with pytest.raises(LookupError, match="fewer days"):
        word_closes(owners=("me",), gh=lambda *a, **k: (0, full))


def test_the_cli_takes_one_ref_and_refuses_a_url(capsys):
    from openloops.__main__ import main

    with pytest.raises(SystemExit) as exc:
        main(
            [
                "close-issue",
                "https://github.com/me/x/issues/1",
                "--reason",
                "completed",
                "--comment",
                "x",
                "--expect-title",
                "abcd",
                "--dry-run",
            ]
        )
    assert exc.value.code == 2
    assert "not OWNER/REPO#NUMBER" in capsys.readouterr().err


BROKEN_SPAN = "**Verify:** `test -f /srv/done &&\n  test -f /srv/sent`\n"


@pytest.mark.parametrize(
    "verify, why",
    [
        (BROKEN_SPAN, "no command can be read"),
        ("**Verify:**\n\n```bash\ntest -f /srv/done\n```\n", "no command can be read"),
        ("**Verify:** ask Ana whether it arrived\n", "no command can be read"),
        ("**Verify:** none of `ls /srv/old` is left\n", "no command can be read"),
        ("**Verify:** none of the old files is left\n", "no command can be read"),
        ("**Verify:** none, but `test -f /srv/done` later\n", "no command can be read"),
        ("**Verify:** none possible\n\n**Verify:** `ls /x`\n", "no command can be read"),
        ("- **Verify:** `test -f /srv/done`\n", "no command can be read"),
        ("3. [ ] __Verify:__ `test -f /srv/done`\n", "no command can be read"),
        ("### Verify\n\n`test -f /srv/done`\n", "no command can be read"),
        ("1. a step\n\n    **Verify:** `test -f /srv/x`\n", "no command can be read"),
        ("**Verify (read only):** `test -f /srv/x`\n", "no command can be read"),
        ('**Verify:** none possible from GitHub: on the Mac, `python -m yb whoami` must print a name\n', 'no command can be read'),
        ('**Verify:** none possible from this machine; on the server run `systemctl is-active foo`\n', 'no command can be read'),
        ('**Verify:** none possible yet\n', 'no command can be read'),
        ('**Verify:** none, but check that the page loads before closing\n', 'no command can be read'),
        ('**Verify:** n/a, wait until Ana confirms\n', 'no command can be read'),
        ('**Verify:** none (yet)\n', 'no command can be read'),
        ('**Verify:** none possible, but look at the page first\n', 'no command can be read'),
        ('**Verify.** `test -f /srv/x`\n', 'no command can be read'),
        ('How to verify: `test -f /srv/x`\n', 'no command can be read'),
        ('To verify: `test -f /srv/x`\n', 'no command can be read'),
        ('Verify with: `test -f /srv/x`\n', 'no command can be read'),
        ('Verify by running: `test -f /srv/x`\n', 'no command can be read'),
        ('Verify command: `test -f /srv/x`\n', 'no command can be read'),
        ("Run `npm publish`. Verify: `npm view x version`\n", "no command can be read"),
        (
            "**Ask:** run `npm publish`. **Verify:** `npm view x version`\n",
            "no command can be read",
        ),
        ("**Verify:** none; then run `check.sh`\n", "no command can be read"),
        ("**Verify:** none possible from here: run `./x.sh`\n", "no command can be read"),
        ("3. Verify live:\n\n```bash\ncurl -f x\n```\n", "no command can be read"),
        ('Verification command: `test -f /srv/x`\n', 'no command can be read'),
        ('*How to verify:* `test -f /srv/x`\n', 'no command can be read'),
        ('**How to verify** `test -f /srv/x`\n', 'no command can be read'),
        ('Verify - `test -f /srv/x`\n', 'no command can be read'),
        ('Verify with `test -f /srv/x`\n', 'no command can be read'),
        ('| Verify | `test -f /srv/x`\n', 'no command can be read'),
        ('<summary>How to verify</summary> `test -f /srv/x`\n', 'no command can be read'),
        ('**Verify** (once you reply "done"): `test -f /srv/x`\n', 'no command can be read'),
        ('**Verify:** `ls /a`\n\n**Verify** (an agent runs this): `ls /b`\n', 'more than one Verify field'),
        ('**Verify:** `ls /a`\n\nVerify (Mac): `ls /b`\n', 'more than one Verify field'),
        ('**Verify:** `ls /a`\n\n- **Verify:** `ls /b`\n', 'more than one Verify field'),
        ('**Verify:** none left in the inbox\n', 'no command can be read'),
        ('**Verify:** n/a until 2.0 ships, then the changelog lists it\n', 'no command can be read'),
        ('**Verify:** not possible to log in with the old password\n', 'no command can be read'),
        ('**Verify:** none possible until Ana replies, then `test -f /srv/done`\n', 'no command can be read'),
        ('**Verify:** not possible before the deploy; after it `curl -fsS https://x.org/ok`\n', 'no command can be read'),
        ('**Verify:** none: `test -f /srv/done`\n', 'no command can be read'),
        ('**Verify:** none, or `ls`\n', 'no command can be read'),
        ('**Verify with:** `test -f /srv/x`\n', 'no command can be read'),
        ('**Verify by running:** `test -f /srv/x`\n', 'no command can be read'),
        ('**To verify:** `test -f /srv/x`\n', 'no command can be read'),
        ('**How to verify:** `test -f /srv/x`\n', 'no command can be read'),
        ('**Verified by:** `test -f /srv/x`\n', 'no command can be read'),
        ('**Step 2 - Verify:** `test -f /srv/x`\n', 'no command can be read'),
        ('<b>Verify:</b> `test -f /srv/x`\n', 'no command can be read'),
        ('a) Verify: `test -f /srv/x`\n', 'no command can be read'),
        ('Do it. Verify: `test -f /srv/x`\n', 'no command can be read'),
        ('## How to verify\n\n `test -f /srv/x`\n', 'no command can be read'),
        ('## Verification steps\n\n `test -f /srv/x`\n', 'no command can be read'),
        ('## Verify it worked\n\n `test -f /srv/x`\n', 'no command can be read'),
        ('Verify \u2014 `test -f /srv/x`\n', 'no command can be read'),
        ('**Verify:** `ls /a`\n\n**Verify:** `ls /b`\n', 'more than one Verify field'),
        ("**Verification:** `test -f /srv/x`\n", "no command can be read"),
        ("**Verify** `test -f /srv/x`\n", "no command can be read"),
        ("Done? **Verify:** `test -f /srv/x`\n", "no command can be read"),
        ("\u00a0**Verify:** `test -f /srv/x`\n", "no command can be read"),
        ("```\nan open fence\n\n    **Verify:** `ls /x`\n", "no command can be read"),
        ("**Verify:** `df -h /srv`\n", "cannot fail"),
        ("**Verify:** `gh issue view 207 -R me/_private | grep -q sent`\n", "cannot fail"),
        ("**Verify:** `touch /srv/done`\n", "not known to only read"),
    ],
)  # fmt: skip
def test_a_check_that_tells_nothing_does_not_close_a_task_as_completed(
    tmp_path, verify, why
):
    ran = []

    def passing(command):
        ran.append(command)
        return PredicateOutcome(0)

    kw = dict(labels=("manual-task",), body=f"**Ask:** do it\n\n{verify}")
    gh = fake_gh(**kw)
    row = close(gh, tmp_path, reason="completed", run_check=passing)
    assert row["action"] == "refused" and why in row["reason"], row
    assert "not planned" in row["reason"]  # what the owner can still say
    assert ran == [] and _writes(gh) == []
    assert close(fake_gh(**kw), tmp_path, run_check=passing)["action"] == "closed"


def test_a_check_after_a_block_that_a_longer_fence_closes_is_read_and_run(tmp_path):
    """The line is there for a reader on GitHub: it used to be taken for quoted code."""
    ran = []

    def passing(command):
        ran.append(command)
        return PredicateOutcome(0)

    body = "**Ask:** do it\n\n```bash\nls\n````\n**Verify:** `ls /x`\n```\nls\n```\n"
    gh = fake_gh(labels=("manual-task",), body=body)
    row = close(gh, tmp_path, reason="completed", run_check=passing)
    assert row["action"] == "closed" and ran == ["ls /x"]


@pytest.mark.parametrize(
    "body",
    [
        "**Ask:** do it\n",
        "**Ask:** do it\n\n**Verify:** none possible - no `gh` query sees a decision.\n",
        "**Ask:** do it\n\n```\n**Verify:** `quoted`\n```\n",
        "**Ask:** do it\n\n**Verify:** none possible by command: a decision\n",
        "**Ask:** do it\n\n**Verify:** n/a\n",
        "**Verify:** none possible by command; close by hand once sent, or when she says so\n",
        "**Verify:** none possible from an agent; close by hand once checked.\n",
        "**Ask:** Verify the domain at https://x.org and say so\n",
        "**Ask:** open the verification page: it is in the mail\n",
        "**Evidence:** the verification mail was sent at 10:42\n\n**Verify:** none possible - a judgement call\n",
        "The host is verify.example.com\n",
        "**Verify:** none: a decision. Answer here or by voice.\n",
        "**Verify:** none possible by command (there is no page to check). Ask her.\n",
        "It runs an issue's `**Verify:**` line.\n\n**Verify:** none possible\n",
        "**Verify:** none - no `gh` query observes a decision\n",
        "**Verify:** n/a: `gh` cannot see this\n",
        "**Verify:** _none possible_\n",
        "**Verify:** none possible\n\n2. Verify `https://x.org` loads\n3. Verify (in the dashboard) that it is on\n",
        "**Verify:** none possible\n\nYou must *verify* the domain with google_verification=abc in a\nverify-email job.\n",
        "- `verify` job is red, see `ol_verify`\n",
        "**Ask:** Verify the domain and tell me.\nVerify that it loads.\n",
    ],
)
def test_with_no_check_to_run_the_owners_word_still_closes_a_task(tmp_path, body):
    gh = fake_gh(labels=("manual-task",), body=body)
    row = close(
        gh,
        tmp_path,
        reason="completed",
        run_check=lambda c: pytest.fail(f"ran {c!r}"),
    )
    assert row["action"] == "closed", row


@pytest.mark.parametrize(
    "outcome", [PredicateOutcome(None), PredicateOutcome(1, "", "it could not sign in")]
)
def test_a_check_that_could_not_run_is_not_called_not_done(tmp_path, outcome):
    gh = fake_gh(labels=("manual-task",), body="**Verify:** `test -f /srv/done`\n")
    row = close(gh, tmp_path, reason="completed", run_check=lambda command: outcome)
    assert row["action"] == "refused" and "could not be run" in row["reason"], row


def test_a_long_line_is_judged_quickly():
    import time

    start = time.monotonic()
    _says_no_check("none: `" + "a " * 60_000)
    verify_like_lines("Verify" + " " * 60_000 + "x")
    assert time.monotonic() - start < 2
