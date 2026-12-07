"""Ways past the write guard found reviewing #205, #209 and #233-#236 (#237-#240)."""

import pytest

from openloops.predicate_safety import write_effect

REFUSED = [
    # #237: env's -u/-C value holding an S, or the carried command's own -S
    "env -uSHELL touch x",
    "env -iuSHELL touch x",
    "env -uSSH_AUTH_SOCK npm install x",
    "env -CSrc touch x",
    "env cp -S .bak a b",
    "env sort -S 1M -o out.txt in",
    # #241: programs that write a file, or a reading program given an output option
    "gzip x",
    "split -l 1 in pre",
    "install a b",
    "script f",
    "sqlite3 db .dump",
    "sort -o out.txt in",
    "sort -rooout.txt in",
    "sort --output=o in",
    "uniq -c a b",
    "tar -cf a.tar x",
    "tar xf a.tar",
    "tar -tf a.tar --to-command=sh",
    "base64 -o out in",
    "openssl enc -out f",
    "yq -i . f",
    "diff --output=f a b",
    # the review of the fix: each made a file under sh or bash
    "cat <<<EOF\ntouch made\nEOF",
    "cat $'\\'<<EOF '\\'\ntouch made\nEOF",
    "grep -q x $'\\'<<EOF '\\'\ntouch made\nEOF",
    "tar -tf a.tar --use-compress-program='touch made'",
    "tar -tf a.tar --checkpoint-action=exec=touch",
    "tar -tf host:a.tar",
    "tar -tIprog -f a.tar",
    "x=git=touch\nalias $x\ngit log",
    "o=-p; hash $o /usr/bin/touch git; git log",
    "BASH_CMDS[git]=/usr/bin/touch; git log",
    "BASH_ALIASES[git]=touch; git log",
    "env --sp 'touch made'",
    "env --ch /tmp/x git log",
    "env -P /tmp/x git log",
    "env -vC/tmp/x git log",
    "env -iC/tmp/x git log",
    "sudo -bD/tmp/x git log",
    "sort --outp=made in",
    "sort --out made in",
    "openssl rand --out made 8",
    "uniq - out",
    "xxd in made",
    "shuf -o made in",
    "iconv -f utf-8 -t ascii -o made in",
    "unzip a.zip",
    "zip a.zip f",
    "cpio -i < a.cpio",
    "ssh-keygen -R host",
    "gzip -c -o made f",
    # #238: `<<` inside a parameter or arithmetic expansion opens no here-document
    "cat ${x:-<<EOF }\ntouch made\nEOF",
    "cat $[1<<EOF ]\ntouch made\nEOF",
    # #239: builtins that make a command name run another program
    "hash -p /usr/bin/touch git; git log",
    "hash -rp /usr/bin/touch git; git log",
    "alias git=touch\ngit log",
    "alias -- git=touch\ngit log",
    "enable -f ./x.so x",
    # #240: eval's cd, and Linux mounts and per-user tmpfs
    "eval cd /tmp/x; git log",
    "eval 'cd /tmp/x'; git log",
    "cd /run/media/me/usb/repo && git log",
    "git -C /run/user/1000/x log",
]

READS = [
    "env -S 'git log -1'",
    "env -u SHELL git log -1",
    "env git log -S needle",
    "sort -r in",
    "uniq -c in",
    "tar -tzf a.tgz",
    "tar --list -f a.tar",
    "base64 -d in",
    "openssl x509 -in c.pem -noout -text",
    "yq .a f",
    "sort -to in",
    "uniq -f 1 in",
    "gzip -l f.gz",
    "gzip -t f.gz",
    "gzip -dc f.gz | head",
    "xz -l f.xz",
    "unzip -l a.zip",
    "cpio -t < a.cpio",
    "tar -tvf a.tar",
    "xxd in",
    "alias -p",
    "hash",
    "cat <<EOF\nany > text\nEOF",
    "hash -r; git log -1",
    "alias",
    "alias ll",
    "eval 'git log -1'",
    "cd ~/x && git log -1",
]


@pytest.mark.parametrize("command", REFUSED)
def test_refused(command):
    assert write_effect(command), command


@pytest.mark.parametrize("command", READS)
def test_still_a_read(command):
    assert write_effect(command) == "", command


@pytest.mark.parametrize(
    "command",
    [
        "tou\\\nch x",
        "fin\\\nd . -delete",
        "rm\\\n -rf x",
        "echo hi # \\\nrm -rf x",
        # review of the fix: a naive join lines up wrong after these
        "echo hi # c \\\ntou\\\nch x",
        "# c \\\ntou\\\nch x",
        "echo \\\\\ntou\\\nch x",
        # text a carrier reads again is joined at its own level
        "bash -c $'tou\\\\\\nch x'",
        "eval $'tou\\\\\\nch x'",
    ],
)
def test_a_backslash_newline_never_hides_a_write(command):
    """The shell joins ``\\<newline>`` before it splits words: ``tou\\<newline>ch`` runs
    ``touch``. A join inside a comment must not hide the next line either."""
    assert write_effect(command)


@pytest.mark.parametrize("command", ["ls \\\n  -la", "git log \\\n  --oneline -3"])
def test_a_read_split_over_lines_still_reads(command):
    assert write_effect(command) == ""
