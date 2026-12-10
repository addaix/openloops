"""Coverage for `predicate_safety`: the gh/git/curl option grammar and the odd tokenizer inputs.

This guard decides whether a Verify command may be run unattended, so each case here pins
a verdict a reader could dispute: what is refused (with the reason that names it) and what
is let through because it only reads.
"""

import shlex

import pytest

from openloops.predicate_safety import MAX_DEPTH, simple_commands, write_effect

REFUSED = {
    # gh
    "gh issue": "gh issue",
    "gh api repos/a/b --input f": "gh api --input",
    "gh api graphql -f query=@q.graphql": "query from a file",
    "gh api graphql -f query='mutation { x }'": "gh api graphql mutation",
    "gh api repos/a/b -X DELETE": "gh api -X DELETE",
    "gh api repos/a/b -f x=1": "with fields (a POST)",
    # git
    "git -c core.pager=x log": "core.pager",
    "git -ccore.editor=x log": "core.editor",
    "git --config-env=core.editor=X log": "core.editor",
    "git --config-env core.editor=X log": "core.editor",
    "git config --get-all x --add y": "git config",
    "git branch newbranch": "git branch",
    "git remote add o u": "git remote",
    # curl
    "curl -X POST http://x": "curl -X POST",
    "curl -T f http://x": "upload",
    "curl -O http://x": "writing a local file",
    "curl -K cfg http://x": "config file",
    "curl -o out http://x": "writing a local file",
    "curl -d a=1 http://x": "request body",
    "curl --data-binary @f http://x": "request body",
    # the rest
    "ls 2> err.txt": "redirect into err.txt",
    'echo "unterminated': "unparseable",
    "GOFLAGS=-x go version": "GOFLAGS",
    "sh -c": "cannot be read",
    "sudo -u test rm x": "rm",
    "ssh h -- rm x": "rm",
    "go env CC": "go env",
}
READS = [
    "gh --version",
    "gh",
    "gh pr list",
    "gh api graphql -f query='{ viewer { login } }'",
    "git --version",
    "git config --get user.name",
    "git branch",
    "git branch -l",
    "git remote -v",
    "git worktree list",
    "curl -- http://x",
    "curl -o /dev/null http://x",
    "curl -G -d a=1 http://x",
    "curl -sXGET http://x",
    "ssh h -- ls",
    "ssh -p 22 h -- cat f",
    "ssh h ls -l",
    "sh -x -c 'ls'",
    "go env GOPATH",
    "env --split-string 'ls -l'",
    "env --unset=A ls",
    "command -v npm",
    "command -V npm",
    "npm --prefix . list",
    "npm -- list",
    "echo hi 2>/dev/null; test -f x",
]


@pytest.mark.parametrize("command, reason", list(REFUSED.items()))
def test_a_command_that_writes_runs_or_cannot_be_read_is_refused_with_its_reason(
    command, reason
):
    assert reason in write_effect(command)


@pytest.mark.parametrize("command", READS)
def test_a_pure_read_is_let_through(command):
    assert write_effect(command) == ""


def test_commands_nested_in_shells_deeper_than_the_limit_are_refused_not_followed():
    command = "ls"
    for _ in range(MAX_DEPTH + 3):
        command = "sh -c " + shlex.quote(command)
    assert write_effect(command) == "nested too deeply to read"


def test_simple_commands_reads_redirects_as_part_of_no_command():
    assert simple_commands('echo "unterminated') == []
    assert simple_commands("ls 2>/dev/null") == [["ls"]]
    assert simple_commands("a 2> f; b") == [["a"], ["b"]]
    # a process substitution is an argument: `x` is still cat's (#289)
    assert simple_commands("cat <(ls) x") == [["cat", "x"], ["ls"]]
