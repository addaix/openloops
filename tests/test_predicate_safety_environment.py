"""Command forms that let a planted program or config run, or make a read write a file (#232)."""

from __future__ import annotations

import pytest

from openloops.predicate_safety import write_effect

REFUSED = [
    "git --git-dir=/tmp/x log",
    "git --git-dir /tmp/x log",
    "GIT_COMMON_DIR=/tmp/x git log",
    "GIT_SSH_COMMAND+='touch x' git fetch",
    "printf -v PATH /tmp/x; git log",
    "read PATH < f; git log",
    "mapfile -t PATH < f; git log",
    "readarray PATH < f; git log",
    "getopts a PATH; git log",
    "let PATH=1; git log",
    "LD_LIBRARY_PATH=/tmp/x git log",
    "LD_AUDIT=/tmp/x.so git log",
    "DYLD_LIBRARY_PATH=/tmp/x git log",
    "DYLD_FRAMEWORK_PATH=/tmp/x git log",
    "DYLD_FALLBACK_LIBRARY_PATH=/tmp/x git log",
    "SSH_ASKPASS=/tmp/x SSH_ASKPASS_REQUIRE=force git fetch",
    "ZDOTDIR=/tmp/x zsh -c true",
    "LESSKEY=/tmp/x git log",
    "LESSKEYIN=/tmp/x git log",
    "MANPAGER=/tmp/x man ls",
    "SYSTEMD_PAGER=/tmp/x systemctl status x",
    "JAVA_TOOL_OPTIONS=-javaagent:/tmp/x java -version",
    "_JAVA_OPTIONS=-javaagent:/tmp/x java -version",
    "GIT_TRACE=/tmp/f git log",
    "GIT_TRACE2_EVENT=/tmp/f git log",
    "LESSHISTFILE=/tmp/f git log",
    "SSLKEYLOGFILE=/tmp/f curl -s https://example.com",
    "PYTHONPYCACHEPREFIX=/tmp/f git log",
    "path=/tmp/x git log",
]

READS = [
    "home=x ls",
    "browser=x ls",
    "printf '%s\\n' hi",
    "printf -v msg '%s' hi; echo $msg",
    "read -r line < f",
    "let n=1",
    "git -C ~/x log -1",
    "git log --oneline",
    "FOO=1 git log",
]


@pytest.mark.parametrize("command", REFUSED)
def test_a_way_to_run_a_planted_program_or_write_a_file_is_refused(command):
    assert write_effect(command) != "", command


@pytest.mark.parametrize("command", READS)
def test_what_only_reads_is_not_refused(command):
    assert write_effect(command) == "", command


REFUSED_MORE = [
    "printf -vPATH %s /tmp/x; git log",
    "read -aPATH < f; git log",
    "PATH[0]=/tmp/x; git log",
    "read 'PATH[0]' < f; git log",
    "printf -v PATH[0] %s /tmp/x; git log",
    "x=PATH; read $x < f; git log",
    'x=PATH; read "$x" < f; git log',
    'x=PATH; printf -v "$x" %s /tmp/x; git log',
    "mapfile -C 'touch /tmp/pwn' -c 1 arr < f",
    "readarray -C'touch /tmp/pwn' -c 1 arr < f",
    "let 'PATH = 1'",
]


@pytest.mark.parametrize("command", REFUSED_MORE)
def test_the_other_forms_of_setting_a_name_are_refused_too(command):
    assert write_effect(command) != "", command


@pytest.mark.parametrize(
    "command", ["read -r line < f", "mapfile -t lines < f", "printf -v msg '%s' \"$x\"", "arr[0]=1; echo $arr"]
)
def test_ordinary_setters_still_read(command):
    assert write_effect(command) == "", command
