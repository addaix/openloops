"""The write guard's review of #352: forms the new parser or the isolation let through."""

import pytest

from openloops.predicate_safety import write_effect


@pytest.mark.parametrize(
    "command",
    [
        "((touch m1))",  # dash: two subshells
        "((touch m2); ls)",
        "(( (touch m3) ))",
        "echo $((touch m2) )",  # bash: $( (touch m2) )
        'echo "$((touch m2) )"',
        "echo $((touch m3);(ls))",
        "echo $( case x in x) rm -rf y;; esac )",  # the pattern's `)` is no close
        "rm$X -f f",  # a program named at run time
        "r${X}m -rf y",
        "rm`true` -rf y",
        "rm$(true) -rf y",
        "sh$(true) -c 'touch y'",
        "pyenv exec python3 -c 'import json'",  # a runner puts its PATH first
        "env -v - python3 -c 'import json'",
        "env -u X - python3 -c 'import json'",
        # round 2: words swallowed as arithmetic, then merged at a lone `)`
        "echo $((true; touch m) )",
        "echo $((echo hi | tee v) )",
        "echo $((echo hi >victim) )",
        "echo $((cat x >>~/.bashrc) )",
        "x=$((true && touch m) )",
        "echo \"$((touch m; echo '(' ) )\"",  # a quoted paren
        'echo "$((touch m; echo \\( ) )"',  # an escaped one
        "ss -D out",  # dumps sockets into a file
        "ss --diag=out",
        "ss -tnpD out",
        "echo 'zzwriter() {'; ~/bin/zzwriter --apply",  # a definition in quotes
        "tailscale status --web --listen 0.0.0.0:8080",  # serves the page
        '"./my dir/$T" x',  # a computed program word with a space
        "gh auth status -t",  # prints a token
        "kubectl get secret/x -o yaml",
        "kubectl get Secret x -o json",
        "kubectl get secrets,configmaps -o yaml",
        "aws configure get aws_secret_access_key",
    ],
)
def test_refused(command):
    assert write_effect(command)


@pytest.mark.parametrize(
    "command",
    [
        "echo $(( (1+2)*3 ))",
        "echo $((1 > 0))",
        "ls $(pwd)/sub",
        "cat <(ls) x",
        "case $1 in a) ls ;; esac",
        'x=$(git rev-parse HEAD); case "$x" in abc*) echo yes;; esac',
        "case $(uname) in Linux) echo l;; esac",
        "echo $((a & b | c))",
        "echo $(( $(wc -l < f) - 1 ))",
        "ss -tlnp",
        "gh auth status",
        "kubectl get pods -o yaml",
        "aws configure get region",
        "openloopsfn42() { ls; }; openloopsfn42",  # a name no program has
    ],
)
def test_still_reads(command):
    assert write_effect(command) == ""


def test_a_function_named_like_a_program_is_judged_as_the_program(monkeypatch):
    """A definition in quotes, a comment or a subshell defines nothing at the call."""
    import openloops.predicate_safety as ps

    monkeypatch.setattr(ps.shutil, "which", lambda name: "/usr/bin/" + name)
    assert write_effect("echo 'ffmpeg() { :; }'; ffmpeg -y -i a b.mp3")
    assert write_effect("ffmpeg -y -i a b.mp3 # ffmpeg()")
