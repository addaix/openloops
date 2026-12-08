"""#311: a parameter expansion that assigns a variable that runs a program is a write."""

import pytest

from openloops.predicate_safety import write_effect


@pytest.mark.parametrize(
    "command",
    [
        "true ${PATH:=.}; git status",
        "echo ${CDPATH:=/tmp}; cd x && git log -1",
        "true ${BASH_CMDS[gh]=./gh}; gh pr list",
        ": ${HOME=/tmp}",
        'echo "${PATH:=.}"',
        "x=${PATH:=.}",
        '[ -n "${GIT_DIR:=x}" ]',
        "echo ${!r=x}",
        "bash -c 'true ${PATH:=.}; git status'",
        # from the review: nested or quoted subscripts, and arithmetic that assigns
        "true ${PATH[a[0]]:=.}; git status",
        'true ${PATH["]"]:=.}; git status',
        "true $[PATH=1]; git status",
        "true $(( PATH = 1 )); git status",
        "true $((1,PATH=1)); git status",
        "if ((x=0,PATH=1)); then git status; fi",
        "x=abc; true ${x:PATH=1}; git status",
        "a=(1); true ${a[PATH=1]}; git status",
        "arr[PATH=1]=2; git status",
        "EXECIGNORE=x; git status",
    ],
)
def test_it_is_a_write(command):
    assert write_effect(command)


@pytest.mark.parametrize(
    "command",
    [
        "echo ${x:=1}",
        "echo ${PATH:-.}",
        "echo ${#PATH}",
        "echo ${!r}",
        'echo "${HOME}/x"',
    ],
)
def test_it_is_still_a_read(command):
    assert write_effect(command) == ""
