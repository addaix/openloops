"""Default-deny where the language is closed (#243).

The write guard (:func:`openloops.predicate_safety.write_effect`) refuses a shell builtin
or keyword it has no row for, and a sed script it cannot read command by command, rather
than listing what writes. ``REPLAY`` holds every bypass found in #237-#243 and the review
of #242, so no refactor reopens one.
"""

from __future__ import annotations

import shutil
import subprocess
import sys

import pytest

from openloops.predicate_safety import (
    BUILTIN_JUDGED,
    BUILTIN_READS,
    SHELL_BUILTINS,
    write_effect,
)

REPLAY = [
    # #237: env's short options read as getopt reads them
    "env -uSHELL touch x",
    "env -uSSH_AUTH_SOCK npm install x",
    "env cp -S .bak a b",
    # #238: a <<WORD inside ${...} or $[...] is not a here-document
    "cat ${x:-<<EOF }\ntouch made\nEOF",
    "cat $[1<<EOF ]\ntouch made\nEOF",
    # #239: builtins that rebind a command name
    "hash -p /usr/bin/touch git; git log",
    "alias git=touch\ngit log",
    "enable -f ./x.so x",
    # #240: eval of a cd; Linux drop places
    "eval cd /tmp/x; git log",
    "eval 'cd /tmp/x'; git log",
    "git -C /run/media/u/x log",
    # #241: writers
    "gzip x",
    "split f",
    "install a b",
    "script f",
    "sqlite3 db 'select 1'",
    "sort -o F in",
    "uniq in out",
    "tar -cf a.tar x",
    "base64 -o F in",
    "openssl rand -out F 8",
    "yq -i '.a=1' f",
    "diff --output=F a b",
    # the review of #242
    "cat <<<EOF\ntouch made",
    "tar -tf a --use-compress-program=PROG",
    "tar -tf a --checkpoint-action=exec=touch",
    "alias $x",
    "hash $o git",
    "BASH_CMDS[git]=/usr/bin/touch git log",
    "env --sp 'touch x'",
    "env --ch /tmp/x git log",
    "env -P /tmp/x git log",
    "env -vC/tmp/x git log",
    "sudo -bD/tmp/x git log",
    "sort --outp=F in",
    "openssl rand --out F 8",
    "uniq - out",
    "xxd in out",
    # #243: trap's command text, sed's w and e
    "trap 'touch made' EXIT; git log -1",
    "trap -- 'touch made' EXIT",
    "trap 'rm -rf x' INT TERM",
    "sed -n 'w made' in",
    "sed 's/a/b/w made' in",
    "sed '1e touch x' in",
    "sed 's/a/b/e' in",
    "sed -e p -e 'w x' in",
    "sed -n '/x/{p;w out\n}' in",
    "sed 'W out' in",
    "sed --expression='w x' in",
]

#: Builtins and keywords that had no rule: now refused because they have no row.
BUILTINS_REFUSED = [
    "coproc touch x",
    "history -w f",
    "bind -x '\"a\":touch x'",
    "complete -C 'touch x' ls",
    "compgen -C 'touch x' a",
    "fc -s",
    "function git { touch x; }; git log",
    "ulimit -c 0",
    "umask 0",
    "disown",
    "shopt -s expand_aliases",
]

#: sed forms that cannot be read command by command.
SED_REFUSED = [
    "sed -f script in",
    "sed --file=script in",
    "sed 'k' in",
    "sed 's/a/b' in",
    "sed 's/a/b/q' in",
    "sed --follow-symlinks p in",
]

READS = [
    "trap - EXIT",
    "trap '' INT",
    "trap -p",
    "trap -l",
    "trap 'echo done' EXIT; git log -1",
    "trap EXIT",
    "sed -n '1p' in",
    "sed 's/a/b/g' in",
    "sed -E 's/(a|b)+/x/2g' in",
    "sed -n '/x/{p;q}' in",
    "sed -n '$p' in",
    "sed -n '2,5p;7p' in",
    "sed -n '/start/,/end/p' in",
    "sed 's|/usr/bin|/bin|g' in",
    "sed 's/a\\/w/b/' in",
    "sed -n 's/x/y/p' in",
    "sed 'y/abc/xyz/' in",
    "sed '/^#/d' in",
    "sed -e 's/a/b/' -e 's/c/d/' in",
    "sed --expression=p -n in",
    "sed -n '/w/p' in",
    "sed '1i\\\nheader' in",
    "sed '$a footer' in",
    "sed ':a;N;$!ba;s/\\n/ /g' in",
    "sed -n 'l' in",
    "sed '=' in",
    "sed 'r other' in",
    "sed -z 's/x/y/' in",
    "sed 's/[/]/x/' in",
    "sed '\\,x,d' in",
    "sed '1~2d' in",
    "sed 's/a/b/I' in",
    "printf '%s\\n' a | sed 's/a/b/'",
    "shopt -s nullglob; ls *.md",
    "shopt -q extglob",
    "type git",
    "pwd",
    "unset X; git log",
    "wait",
    "[[ -f x ]] && echo ok",
    "true; : ; false",
    "for f in a b; do test -f $f; done",
    "case $x in a) echo a;; esac",
    "while read -r l; do echo $l; done < f",
    "time git log -1",
    "sed --version",
    "sed --help",
    "sed -e '/x/{' -e p -e '}' f",
    "sed -l 70 -n l in",
    "sed -n '$=' in",
    "sed '$!N' in",
    "sed '0~2d' in",
    "sed '0,/re/d' in",
    "sed -n '/a/,+2p' in",
    "sed 's%a%b%' in",
    "sed -n '\\%re%p' in",
    "trap -lp",
    "trap 'echo $x' EXIT",
    "jobs -l",
    "chdir ~/x && git log",
    "x=$(sed -n '$p' f); echo $x",
    "bash -c 'sed -n 1p in'",
    "echo $'plain'",
    "echo 'a$' 'b\\c'",
]


#: The review of #245: each confirmed on a real shell, with the reason it must give.
REVIEW_245 = {
    "sed -n ':a e touch made' in": "cannot be read",
    "sed -n 'v 4.2 e touch made' in": "cannot be read",
    "sed -n 'b end w out' in": "cannot be read",
    "sed -n 'pw out' in": "cannot be read",
    "sed -l 'w out' in": "sed -l",
    "sed -nl 'w out' in": "sed -l",
    "sed -n 'w out' -e p in": "sed w",
    """p='w out'; sed -n "$p" in""": "not single-quoted",
    'sed -n "s/x/$V/" in': "not single-quoted",
    "sed -n -e 'a\\' -e 'w out' in": "sed w",
    'trap "echo $p" EXIT': "not single-quoted",
    "trap 'cd /tmp/x' DEBUG; git status": "folder change",
    "jobs -x touch made": "jobs -x",
    "chdir /tmp/x && git status": "temporary folder",
    # its second look: quoting read from the text, not searched for in it
    """p='w out'; sed -n "$p" in # '$p'""": "not single-quoted",
    """p=';touch made'; trap "echo $p" EXIT # 'echo $p'""": "not single-quoted",
    """echo '$p'; sed -n "$p" in""": "not single-quoted",
    'p=\'w out\'; bash -c "sed -n \'$p\' in"': "not single-quoted",
    'p=\'w out\'; sh -c "sed -n \'$p\' in"': "not single-quoted",
    'p=\'w out\'; ssh h "sed -n \'$p\' in"': "not single-quoted",
    'p=\';touch made\'; bash -c "trap \'echo $p\' EXIT"': "not single-quoted",
    # its last look: bash decodes escapes in $'...', no rule reads them decoded
    "sed -n $'s/x/y\\x2f\\x0aw out\\x0a\\x23/' in": "ANSI-C quoting",
    "trap 'echo hi'$'\\x3b''touch made' EXIT": "ANSI-C quoting",
    "git log $'--output\\x3dx'": "ANSI-C quoting",
}

#: The reason each #243 case must give, so a refusal for another reason does not pass.
PINNED = {
    **{c: "trap" for c in REPLAY if c.startswith("trap")},
    **{c: "sed" for c in REPLAY + SED_REFUSED if c.startswith("sed")},
    **{c: "shell builtin" for c in BUILTINS_REFUSED if not c.startswith("shopt")},
    "shopt -s expand_aliases": "shopt expand_aliases",
    **REVIEW_245,
}


@pytest.mark.parametrize("command", REPLAY + BUILTINS_REFUSED + SED_REFUSED)
def test_every_bypass_found_stays_refused(command):
    assert write_effect(command) != "", command


@pytest.mark.parametrize("command,reason", sorted(PINNED.items()))
def test_a_bypass_is_refused_for_its_own_reason(command, reason):
    assert reason in write_effect(command), (command, write_effect(command))


@pytest.mark.parametrize("command", READS)
def test_an_honest_read_stays_a_read(command):
    assert write_effect(command) == "", command


def test_every_builtin_has_a_row_and_unlisted_ones_are_refused():
    rowless = SHELL_BUILTINS - BUILTIN_READS - BUILTIN_JUDGED
    assert rowless, "the default-deny set is empty"
    assert not (BUILTIN_READS & BUILTIN_JUDGED)
    for name in rowless - {"coproc", "function", "select"}:
        assert write_effect(f"{name} x") != "", name


#: dash's builtins (its manual, 0.5.12): `/bin/sh` on the Debian and Ubuntu servers.
DASH_BUILTINS = frozenset(
    {":", ".", "[", "alias", "bg", "break", "cd", "chdir", "command", "continue"}
    | {"echo", "eval", "exec", "exit", "export", "false", "fc", "fg", "getopts"}
    | {"hash", "jobs", "kill", "local", "printf", "pwd", "read", "readonly"}
    | {"return", "set", "shift", "test", "times", "trap", "true", "type", "ulimit"}
    | {"umask", "unalias", "unset", "wait"}
)


def test_the_table_knows_every_builtin_of_dash():
    assert DASH_BUILTINS <= SHELL_BUILTINS, DASH_BUILTINS - SHELL_BUILTINS


@pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None,
    reason="no POSIX bash to ask (on Windows `bash` is the WSL launcher)",
)
def test_the_table_knows_every_builtin_of_this_machines_bash():
    listed = subprocess.run(
        ["bash", "-c", "compgen -b; compgen -k"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert len(listed) > 50, listed  # an empty answer must not pass
    assert set(listed) <= SHELL_BUILTINS, set(listed) - SHELL_BUILTINS
