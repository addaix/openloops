"""Holes and regressions found verifying the default-deny guard (#245): #246-#250."""

import pytest

from openloops.predicate_safety import write_effect

REFUSED = [
    # #246: a config file included by -c / --config-env can set any program to run
    "git -c include.path=/x/evil.cfg status",
    "CFG=/x/evil.cfg git --config-env=include.path=CFG status",
    "git -c includeIf.onbranch:main.path=/x/evil.cfg log",
    # #247: curl caches and the write-out file
    "curl -sS --hsts made file:///etc/hosts",
    "curl -sS --alt-svc made file:///etc/hosts",
    "curl -sS -w '%output{made}x' file:///etc/hosts",
    "curl -sS -w @fmt file:///etc/hosts",
    # #248: a browser opened from an unattended check
    "gh pr view 1 --web",
    "gh issue list -w",
    # #249: decoding $'...' still leaves every rule to read the decoded text
    "sed -n $'1w out' f",
    "sed -n $'s/x/y\\x2fw out/' f",
    "echo $'a\\'b'; touch x",
    # the review of #251: each made a file in sh, bash or dash
    "true $$'\\'\ntouch pwn2\necho '\\'",
    "echo $'\\'\ntouch pwn3\necho '\\'",
    "cat <<'E'\n$'\nE\necho \\\\\ntouch pwn6\necho \"'\"",
    "sed -n \"$((1))p\"'\n#$((\nw pwn7\n#))' f",
    "gh issue view 1 -cw",
    # #252: an apostrophe in a comment
    "true # don't\ntouch made\ntrue # don't",
    "true # it's\nrm -rf x",
    "cat $'\\'<<EOF '\\'\ntouch made\nEOF",
    # #250: only an arithmetic expansion is a number
    'x="1w made"; sed -n "$x" f',
    'sed -n "$((1))w made" f',
    'sed -n "$(echo 1w made)" f',
]

READS = [
    "gh pr checks 46 -R o/r | grep -cE $'\\t(fail|pending)\\t'",
    "grep -c $'\\t' log",
    "printf %s $'a\\nb' | wc -l",
    'sed -n "$((l-2)),$((l+1))p" f',
    'sed -n "$((n*(2+1))),+3p" f',
    "curl -sS -w '%{http_code}' -o /dev/null https://example.com",
    "gh pr view 1 --json state -q .state",
    "git -c core.quotepath=false log -1",
    "gh run list -w ci.yml",
    "gh pr list --search '-w'",
    "git log -1 # don't worry\ngit status",
    "echo 'a #b' c#d",
]


@pytest.mark.parametrize("command", REFUSED)
def test_refused(command):
    assert write_effect(command), command


@pytest.mark.parametrize("command", READS)
def test_still_a_read(command):
    assert write_effect(command) == "", command
