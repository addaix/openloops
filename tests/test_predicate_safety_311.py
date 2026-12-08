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
