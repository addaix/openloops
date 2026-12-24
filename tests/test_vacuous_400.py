"""#400: a Verify check that cannot fail must never close a task or read as discharged.

The four shapes from the issue are each a lint finding, a refusal in ``ol done`` (the
closer) and a ``?`` in ``ol owed``; a run plan does not skip its command on one.
"""

from __future__ import annotations

import pytest
from test_runbook import FakeGh, _issue

from openloops import closer, predicate_safety
from openloops.obligations import DISCHARGED, UNKNOWN, PredicateOutcome, owed
from openloops.runbook import Step
from openloops.runbook_run import run_task
from openloops.task_lint import check_task
from openloops.vacuous import cannot_fail

REF = "me/r#1"

#: (shape, command, level) for the four shapes the grooming pass found.
SHAPES = [
    ("no condition", "ssh host df -h /tmp", "error"),
    (
        "a word both answers contain",
        "ssh tw 'hatchway check owner/x' | grep -m1 allowed",  # the real line's form
        "warning",
    ),
    (
        "the issue's own text",
        "gh issue view 1 -R me/r --comments | grep -q deployed",
        "error",
    ),
    ("a stand-in", "xcrun xctrace list devices | grep -q iPhone", "warning"),
]


@pytest.fixture(autouse=True)
def _open_world(monkeypatch):
    """Judge an unknown program as a read (#289's open world), so that a check is refused
    here for being vacuous, not for naming a program the read allowlist does not list:
    the vacuity rule must hold whichever way #289 goes."""
    monkeypatch.setattr(predicate_safety, "UNKNOWN_PROGRAM", "read")


def _body(command):
    return f"**Ask:** do it\n**Verify:** `{command}`\n"


# ----------------------------------------------------------------------- the analyzer


@pytest.mark.parametrize(
    "command",
    [
        "true",
        ":",
        "echo done",
        "date",
        "df -h /tmp",
        "ssh -p 22 -o BatchMode=yes host df -h /tmp",
        "timeout 10 ssh host uptime",
        "bash -lc 'df -h /'",
        "gh api repos/o/r | jq .private",
        "ls ~/x | wc -l",
        "curl -sf https://x/health | head -1",
        "test -f x || true",
        "test -f x || echo missing",
        "test -f x; echo checked",
        "FOO=1 env BAR=2 echo hi",
        "gh issue view https://github.com/me/r/issues/1 | grep -q shipped",
        "gh api repos/me/r/issues/1/comments --jq '.[].body' | grep -q shipped",
        "gh issue view 1 --json body,state | grep -q shipped",
        "cd -- ~ || exit 1\nssh host df -h /tmp",  # a run plan's check, cwd first
        "cd /x\necho done",
        "echo a # a comment",
        "ssh host df -h / 2>&1",
        # found by the second review: ssh/sudo hid these, and so did a leading cd
        "ssh host 'df -h; true'",
        'ssh h "df -h; :"',
        "ssh host 'test -f x || true'",
        "sudo sh -c 'test -f x || true'",
        "ssh h 'test -f x; exit 0'",
        "cd ~ && df -h",
        "cd ~ && ls x | wc -l",
        "cd ~ && cd /x && echo done",
        "exit 0",
        "test -f x; exit 0",
        "test -f x || exit 0",
        "cd -- ~ || exit 1\n\ndf -h",
        "test -f x \\\n|| true",
        "df -h \\\n /tmp",
        'grep -q "x\\"" f\ndf -h',
        "test -f x &",
        # fix review: a substitution's own quotes, escapes and parentheses
        'test "$(echo ")")" = x || true',
        "[ \"$(sed -n 's/^v(//p' f)\" = 1 ] || true",
        "test -n \"$(echo '(')\" ; df -h",
        'test "`echo \\`date\\``" = x ; df -h',
        "test $(echo ')') = x ; df -h",
        "test -f x $(printf $'\\'' ) ; df",  # an ANSI-C string inside a substitution
    ],
)
def test_a_check_that_cannot_fail_is_an_error(command):
    found = cannot_fail(command, ref=REF)
    assert found is not None and found.level == "error", command


@pytest.mark.parametrize(
    "command",
    [
        "gh secret list --repo o/r --json name -q '.[].name' | grep -qx NAME",
        'test "$(gh api repos/o/r --jq .private)" = true',
        "test -f ~/.config/x && echo ok",
        "echo checking && test -d /x",
        "gh api x | jq -e '.ok == true'",
        "gh api x | awk '/ok/{f=1} END{exit !f}'",
        "ls /etc/x",
        "cat /etc/x",
        "grep -q done notes.md",
        "grep -qx active status.txt",
        "systemctl is-active foo | grep -qx active",
        "gh issue view 1 -R me/r --json state -q .state | grep -qx CLOSED",
        "gh issue view 9 -R me/r | grep -q shipped",  # another issue: not judged
        "gh issue view 1 -R other/r | grep -q shipped",
        "gh api repos/me/r/issues/1 --jq .state | grep -qx closed",
        "xcrun xctrace list devices | grep -vi simulator | grep -q iPhone",
        "set -o pipefail; gh api x | head -1",
        "(cd /x && test -f y)",
        "! grep -q TODO f",
        "if test -f x; then echo y; fi",
        "unbalanced 'quote",
        "",
        # found by the #400 review: each of these fails when the task is not done
        "ssh -o BatchMode=yes -o ConnectTimeout=8 tw true",
        "sudo -n true",
        "timeout 5 ssh host :",
        "ssh host exit 0",
        "id deploy",
        "groups deploy",
        "ps -p 4242",
        "ssh host 'id deploy'",
        "gh api x | jq 'if length>0 then . else error(\"none\") end'",
        "gh api x | yq -e .x",
        "ls | sort -c",
        "gh api x | awk -f check.awk",
        "gh api x | sed -f check.sed",
        "command -v hostname",
        "gh api repos/o/r --jq .private | grep -q true",
        "gh run list -L1 --json conclusion -q '.[0].conclusion' | grep -q success",
        "kubectl get pods | grep -q Running",
        "docker ps --format '{{.Status}}' | grep -q Up",
        "xcrun simctl list devices | grep -q Booted",
        "gh issue view 1 -R me/r --json title -q .title | grep -q Foo",
        "cd ~/x && gh issue view 1 | grep -q merged",  # another repository's issue 1
        # third review: a substitution inside "..." has quotes of its own
        '[ "$(ssh h "ls /x | wc -l")" -ge 3 ]',
        '[ "$(ssh h "test -f /x && echo yes || echo no")" = yes ]',
        '[ "`ssh h "ls | wc -l"`" -ge 3 ]',
        '[ "$(cat "a b")" = x ] && test -f y',
        '[ "$(echo \')\' ; ssh h "ls | wc -l")" -ge 3 ]',
        "[ $(( $(wc -l < f) + 1 )) -ge 3 ]",
        "set -e; test -f x; echo ok",
        "set -o errexit; test -f x; echo ok",
        "bash -ec 'test -f x; echo ok'",
        "test -f x  # then; echo it",
        "test -f x; exit",
        "test -f x; exit $?",
        "systemctl is-enabled foo | grep -q enabled",
        "gh pr view 5 --json state | grep -qi open",
        "cd /x && test -f y",
        "sudo -n true",
    ],
)
def test_a_check_that_can_fail_or_is_not_judged_passes(command):
    assert cannot_fail(command, ref=REF) is None, command


def test_an_ssh_carried_read_of_the_issue_is_caught():
    found = cannot_fail("ssh h 'gh issue view 1 -R me/r' | grep -q foo", ref=REF)
    assert found is not None and found.level == "error"


def test_the_own_issue_rule_needs_the_ref():
    """Without the issue's ref (a draft), a grep over some issue is not judged."""
    command = "gh issue view 1 -R me/r | grep -q shipped"
    assert cannot_fail(command) is None
    assert cannot_fail(command, ref="ME/R#1").level == "error"


@pytest.mark.parametrize(
    "command",
    [
        "systemctl is-active foo | grep -q active",
        "curl -s https://x/api | grep -qi ALLOWED",
        "adb devices | grep -q device",
        "flutter devices | grep -q -e iPhone",
        "xcrun xctrace list devices 2>&1 | grep -q iPhone",
        "gh api x --jq .state | grep -q active",  # one value, and `inactive` matches
        "kubectl get nodes | grep -q Ready",  # `NotReady` holds it
        "ssh tw 'hatchway check o/x' | grep -m1 allowed",
    ],
)
def test_likely_vacuous_checks_are_warnings(command):
    found = cannot_fail(command)
    assert found is not None and found.level == "warning", command


# ----------------------------------------------------------------------- the lint


@pytest.mark.parametrize("shape, command, level", SHAPES)
def test_each_shape_is_a_lint_finding(shape, command, level):
    findings = [
        f for f in check_task(_body(command), ref=REF) if f.code == "vacuous-verify"
    ]
    assert [f.level for f in findings] == [level], shape
    assert findings[0].repair == "author"


def test_a_prose_answer_is_said_once():
    """`echo 3` prints `3` is already verify-prose-condition: not a second finding."""
    codes = [f.code for f in check_task("**Verify:** `echo 3` prints `3`")]
    assert codes == ["verify-prose-condition"]


def test_a_real_check_has_no_vacuous_finding():
    found = check_task(_body("test -f ~/.ssh/id_ed25519.pub"), ref=REF)
    # done by hand, it still lacks its Run it line (#178); nothing says the check is vacuous
    assert [f.code for f in found] == ["run-line-missing"]


# ----------------------------------------------------------------------- ol done


@pytest.mark.parametrize("shape, command, level", SHAPES)
def test_ol_done_leaves_each_shape_open_and_never_runs_it(shape, command, level):
    gh = FakeGh({REF: _issue(_body(command))})
    ran = []

    def run_check(cmd):
        ran.append(cmd)
        return PredicateOutcome(0, "")

    out = closer.task_done(
        REF, gh=gh, run_check=run_check, owners=("me",), login="me", shared_repos=()
    )
    assert out["action"] == "no-check", shape
    assert out["reason"].startswith("left open: the check cannot fail"), out["reason"]
    assert ran == [] and gh.writes == []


def test_a_run_with_a_vacuous_check_comments_and_never_closes():
    """`ol do` ran the command: one comment saying why it stays open, no close."""
    gh = FakeGh({REF: _issue(_body("ssh host df -h /tmp"))})
    kw = dict(
        attempt="a",
        ran="ssh host do-the-thing",
        gh=gh,
        run_check=lambda cmd: PredicateOutcome(0, ""),
        owners=("me",),
        login="me",
        shared_repos=(),
    )
    preview = closer.report(REF, dry_run=True, **kw)
    assert "The check cannot fail" in preview["comment"]
    assert "returned exit status" not in preview["comment"]
    out = closer.report(REF, **kw)
    assert out["action"] == "no-check" and out["commented"]
    assert gh.writes == [("comment", REF)]


# ----------------------------------------------------------------------- ol owed


@pytest.mark.parametrize("shape, command, level", SHAPES)
def test_ol_owed_lists_each_shape_as_unknown(shape, command, level):
    issue = {
        "repository": {"nameWithOwner": "me/r"},
        "number": 1,
        "title": "t",
        "body": _body(command),
        "url": "https://github.com/me/r/issues/1",
        "createdAt": "2026-12-01T00:00:00Z",
        "labels": [{"name": "manual-task"}],
    }
    ran = []
    report = owed(
        owners=["me"],
        issues_source=lambda **_: [issue],
        run_predicate=lambda cmd: ran.append(cmd) or 0,
    )
    (row,) = report["rows"]
    assert row["state"] == UNKNOWN != DISCHARGED, shape
    assert "cannot fail" in row["evidence"] and ran == []


def test_the_vacuity_seam_restores_the_old_reading():
    issue = {
        "repository": {"nameWithOwner": "me/r"},
        "number": 1,
        "title": "t",
        "body": _body("true"),
        "url": "u",
        "createdAt": "2026-12-01T00:00:00Z",
        "labels": [],
    }
    report = owed(
        owners=["me"],
        issues_source=lambda **_: [issue],
        run_predicate=lambda cmd: 0,
        vacuity=lambda cmd, ref=None: None,
    )
    assert report["rows"][0]["state"] == DISCHARGED


# ----------------------------------------------------------------------- run plans


def test_a_run_plan_check_with_its_folder_never_closes():
    """The closer gets `cd -- ~ || exit 1` and the check on the next line (#400 review)."""
    from openloops.runbook_run import check_command

    step = Step("s1", REF, "do-it", cwd="~", check="ssh host df -h /tmp")
    gh = FakeGh({REF: _issue(_body("test -f /x"))})
    out = closer.report(
        REF,
        attempt="a",
        check=check_command(step),
        check_source="run plan",
        ran="do-it",
        gh=gh,
        run_check=lambda cmd: PredicateOutcome(0, ""),
        owners=("me",),
        login="me",
        shared_repos=(),
    )
    assert out["action"] == "no-check", out
    assert gh.writes == [("comment", REF)]


def test_a_run_plan_step_with_a_vacuous_check_still_runs_its_command():
    step = Step("s1", REF, "do-it", check="ssh host df -h /tmp")
    ran = []

    def runner(command, **_):
        ran.append(command)
        return 0, ""

    out = run_task(step, runner=runner, run_check=lambda cmd: PredicateOutcome(0, ""))
    assert out["result"] == "ok" and ran == ["do-it"]


def test_an_ansi_c_string_inside_a_substitution_ends_where_the_shell_ends_it():
    assert cannot_fail("echo $(printf $'\\'' ) ; test -f x") is None


def test_substitutions_nested_too_deep_are_not_judged_and_do_not_crash():
    deep = "test -n " + "$(" * 1200 + "x" + ")" * 1200
    assert cannot_fail(deep) is None
    assert cannot_fail('test -n "' + '$(echo "' * 600 + "x" + '")' * 600 + '"') is None


def test_the_pid_before_a_quote_is_no_ansi_c_string():
    """`$$'...'` is the shell's pid, then a quoted string: the substitution still ends at `)`."""
    found = cannot_fail("test -f $(echo $$'\\') || true")
    assert found is not None and found.level == "error"
    assert cannot_fail("x=$(echo $$'\\'); true") is not None


# ----------------------------------------------------------------------- #436: leftovers


@pytest.mark.parametrize(
    "command",
    [
        # `pipefail` or `set -e` in a comment or an argument sets nothing
        "df -h  # pipefail",
        "ssh h df | head  # set -e",
        "echo errexit",
        "bash -c 'df -h' # -e",
        # the words after `ssh h --` are the command
        "ssh h -- df -h",
        "ssh -p 22 h -o BatchMode=yes -- df -h",
        # every command of a carried list feeds the pipe
        "sh -c 'gh issue view 1 -R me/r; true' | grep -q done",
        "ssh h 'gh issue view 1 -R me/r && date' | grep -q done",
        # a read of a value that nothing tests
        "gh issue view 1 -R me/r --json state,stateReason",
        "gh issue view 7 -R o/r --json state --jq .state",
        "gh pr view https://github.com/o/r/pull/3 --json state",
        "gh repo view o/r --json visibility",
        "cd ~ && gh repo view o/r --json isPrivate -q .isPrivate",
        # still the issue's own words
        "gh issue view 1 -R me/r --json comments --jq '.comments[].body' | grep -q done",
        "gh issue view 1 -R me/r --json comments --jq '.comments' | grep -q done",
        "gh issue view 1 -R me/r --json body --jq . | grep -q done",
        "gh issue view 1 -R me/r | grep -qE '^state:.*CLOSED|done'",
        "gh issue view 1 -R me/r | grep -qF '^state:'",
        "gh issue view 1 -R me/r | grep -qv '^state: CLOSED'",
        "ssh h 'cd /x; df -h'",
        "ssh h 'cd /x && df -h'",
        "ssh h timeout 5 df -h",
        # a key of the header with no value: every issue has it
        "gh issue view 1 -R me/r | grep -q '^state:'",
        "gh issue view 1 -R me/r | grep -qE '^labels:'",
        "gh issue view 1 -R me/r | grep -qE '^state:\\s+[A-Z]+'",
        # nearby forms of the read that nothing tests
        "gh issue view '#7' -R o/r --json state",
        "gh run view 123 -R o/r --json conclusion",
        "gh api repos/o/r/issues/7 --jq .state",
        "gh repo view o/r --json name,isPrivate -q .isPrivate",
        "set -- -e; df -h",
    ],
)
def test_the_leftover_shapes_are_errors(command):
    found = cannot_fail(command, ref=REF)
    assert found is not None and found.level == "error", command


@pytest.mark.parametrize(
    "command",
    [
        "bash -o pipefail -c 'gh api x | head -1'",
        "bash -euo pipefail -c 'test -f x; echo ok'",
        "bash -c 'set -euo pipefail; test -f x; echo ok'",
        "ssh h 'set -o pipefail; gh api x | head'",
        "test -d /x; set -e; test -f x; echo ok",
        "shopt -so errexit; test -f x; echo ok",
        # getting in is the check, whatever carries it
        "ssh h timeout 5 true",
        "ssh h 'cd /opt/app && true'",
        "ssh h -- true",
        "sudo -n sh -c true",
        # the header `gh` prints, not the body
        "gh issue view 1 -R me/r | grep -qE '^state:\\s+CLOSED'",
        "gh issue view 1 -R me/r | grep -q '^labels:.*shipped'",
        # with -w, `inactive` is no longer `active`, and nothing prints "not active"
        "systemctl is-active foo | grep -qw active",
        "systemctl --user is-active foo | grep -q -w active",
        # it fails when the thing is not there
        "gh repo view o/r --json name",
        "gh repo view o/new --json name,visibility",
        "gh repo view o/new --json nameWithOwner,isPrivate -q .nameWithOwner",
        "gh run view 123 -R o/r --exit-status",
        "gh api repos/o/r/issues/7 --jq .state | grep -qx closed",
        "ssh h 'cd /opt && systemctl is-active foo' | grep -qw active",
        "gh repo view o/r",
        "gh release view v1 --json tagName",
        "gh pr view my-branch --json state",
        "gh issue view 7 -R o/r --json state --jq 'if .state==\"CLOSED\" then . else error(\"open\") end'",
        "gh issue view 7 -R o/r --json state | jq -e '.state==\"CLOSED\"'",
    ],
)
def test_the_leftover_shapes_that_can_fail_are_not_judged(command):
    assert cannot_fail(command, ref=REF) is None, command


@pytest.mark.parametrize(
    "command",
    [
        "systemctl is-active foo | grep -q active",
        "kubectl get nodes | grep -qw ready",  # `not ready` still holds it
        "hatchway check x | grep -qw allowed",  # and so does `"allowed": false`
        # a line of the body may start so, though the Verify line itself does not
        "gh issue view 1 -R me/r | grep -q '^Shipped'",
        # `ol done` comments here itself, under the owner's login
        "gh issue view 1 -R me/r --json comments --jq '.comments[].author.login' | grep -q someone",
        "gh issue view 1 -R me/r --json comments --jq '.comments | length' | grep -qv '^0$'",
        "gh issue view 1 -R me/r | grep -qE '^comments:\\s+[1-9]'",
        "gh issue view 1 -R me/r | grep -q '^author:.*me'",
        # the last command feeds the pipe: what came before it hides nothing
        "ssh h 'make -j 4 && curl -s localhost/health' | grep -q ok",
        "ssh h 'grep -q x f && curl -s localhost/health' | grep -q ok",
        "ssh h 'systemctl is-active foo || echo not active' | grep -qw active",
        "ssh h 'systemctl is-active foo; systemctl status bar' | grep -qw active",
    ],
)
def test_the_leftover_shapes_that_are_only_likely_are_warnings(command):
    found = cannot_fail(command, ref=REF)
    assert found is not None and found.level == "warning", command
