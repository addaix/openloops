"""``git -C DIR`` and ``cd DIR`` into a place where repositories arrive as files (#234).

A git read runs programs the repository's own config names (``log.showSignature`` with
``gpg.program``, ``core.fsmonitor``, ``diff.external``...). A repository git made has a
config written on this machine; one unpacked from an archive or a download brought its
config with it, and those land in temporary, download and trash folders. Those places,
and a place that cannot be read from the text, are refused; the rest stays a read.
"""

from __future__ import annotations

import pytest

from openloops.predicate_safety import write_effect

REFUSED = [
    "git -C /tmp/x log -1",
    "git -C /private/tmp/x log",
    "git -C /var/tmp/x log",
    "git -C /var/folders/ab/T/x status",
    "git -C /dev/shm/x log",
    "git -C $TMPDIR/x log",
    "git -C ${TMPDIR}/x log",
    'git -C "$TMP/x" log',
    "git -C $TEMP log",
    "git -C ~/Downloads/x log",
    "git -C $HOME/Downloads/x log",
    "git -C ${HOME}/Downloads/x log",
    "git -C /" + "Users/someone/Downloads/x log",
    "git -C /" + "home/someone/Downloads/x log",
    "git -C /" + "root/Downloads/x log",
    "git -C ~/.Trash/x log",
    "git -C ~/.local/share/Trash/files/x log",
    'git -C "$(mktemp -d)" log',
    "git -C `mktemp -d` log",
    "git -C ../x log",
    "git -C x/../../y log",
    "git -C ~/x -C /tmp/y log",
    "git -c core.quotepath=off -C /tmp/x log",
    "cd /tmp/x && git log",
    "cd ~/Downloads/x; git log -1",
    "pushd /tmp/x; git log",
    "builtin cd /tmp/x && git log",
    'cd "$(mktemp -d)" && git log',
    "ssh tw 'cd /tmp/x && git log'",
    "cd /tmp/x && bash -c 'git log'",
    "pushd /tmp/x; ls; git log",
    "cd /tmp/x && /usr/bin/git log",
    "cd /tmp/x && cd sub && git log",
    # Found by the review of the first version.
    "git -C $(mktemp -d) log",
    "cd $(echo /tmp/x) && git log",
    "git -C //tmp/x log",
    "git -C /tmp/./x log",
    "git -C /" + "home/../tmp/x log",
    "git -C /" + "Users/../tmp/x log",
    "env -C /tmp/x git log",
    "env --chdir=/tmp/x git log",
    "sudo -D /tmp/x git log",
    "git -C ~/downloads/x log",
    "git -C /TMP/x log",
    "git -C /private/var/tmp/x log",
    "git -C ${TMPDIR:-/tmp}/x log",
    "git -C ${TMPDIR}x log",
    "cd / && git -C tmp/x log",
    "git -C / -C tmp/x log",
    "cd ~ && cd Downloads/x && git log",
    "D=/tmp/x; git -C $D log",
    "read D; git -C $D log",
    "OLDPWD=/tmp/x; cd - && git log",
    "cd - && git log",
    "popd; git log",
    "git -C $PP/../../tmp log",
    "cd /tmp/x && gh pr status",
    "cd /tmp/x && git-lfs ls-files",
    "cd /tmp/x && python -m setuptools_scm",
    "git -C ~nobody/Downloads/x log",
    "git -C /Volumes/disk/x log",
    # Found by the review's second look.
    "set -- /tmp/x; git -C $1 log",
    'set -- /tmp/x; git -C "$@" log',
    "ls /tmp/x; git -C $_ log",
    "bash -c 'git -C $1 log' _ /tmp/x",
    "cd /tmp/x; cd ~; git -C $OLDPWD log",
    "cd /tmp/x; cd ~; git -C ~- log",
    "cd /tmp/x; cd ~+; git log",
    "cd /tmp/x; cd $PWD; git log",
    "cd / && sudo git -C tmp/x log",
    "cd / && nice git -C tmp/x log",
    "cd / && timeout 5 git -C tmp/x log",
    "cd / && bash -c 'git -C tmp/x log'",
    "cd / && bash -c 'cd tmp/x && git log'",
    "cd / && env git -C tmp/x log",
    "sudo -u me -D /tmp/x git log",
    "cd /tmp/x && hatch version",
    "ssh tw 'git -C ~/Downloads/x log'",
    "bash -c 'git -C /tmp/x log'",
]

READS = [
    # A checkout the owner named: its config was written on this machine.
    "git -C ~/x log -1",
    "git -C $HOME/x log",
    "git -C $PP/t/x tag --list v1.2",
    "git -C /opt/app log -1",
    "git -C x log",
    "git -C ./x/y log",
    "git -C . log",
    "git -C ~/Downloadsx log",
    "git -C /tmpx log",
    "git log -1",
    "cd ~/x && git log -1",
    "cd && git log",
    "pushd ~/x && git log; popd",
    "cd /tmp/x; cd ~/y; git log",
    "git --version",
    "git -C ${HOME}/x log",
    "cd ${PP}/t/x && git log",
    "git -C $HOME/x log --author=HOME",
    "git -C $PP/t/x log --format=%PP",
    "cd /tmp/x && ls a/git/b",
    "cd ~/Downloads/x && grep foo git-notes.txt",
    "git -C /mnt/data/repo log",
    "ssh tw 'cd /opt/app && git log -1'",
    # `cd` there is harmless until git runs: an honest check of downloaded files.
    "cd ~/Downloads/x && [ $(ls f/*.mp4 | wc -l) -ge 3 ]",
    "cd /tmp/x && test -f y",
    "git log -1; cd /tmp/x && ls",
]


#: Each refusal here is for its place, not for some other reason the guard has.
PLACE_REASONS = (
    "temporary folder",
    "download or trash folder",
    "computed at run time",
    "climbs out",
    "the command itself sets",
)


@pytest.mark.parametrize("command", REFUSED)
def test_a_repository_that_arrived_as_files_is_refused(command):
    # the open world, so `mktemp` (refused by the allowlist) does not hide the place rule
    reason = write_effect(command, unknown_program="read")
    assert any(word in reason for word in PLACE_REASONS), (command, reason)


@pytest.mark.parametrize("command", READS)
def test_a_repository_made_here_stays_a_read(command):
    assert write_effect(command) == "", command


def test_the_refusal_names_the_place():
    assert "/tmp/x" in write_effect("git -C /tmp/x log")
    assert "~/Downloads/x" in write_effect("cd ~/Downloads/x && git log")
