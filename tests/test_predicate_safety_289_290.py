"""Write-guard bypasses found reviewing #280, #284 and #275 (#289), and false refusals
found replaying real commands (#290)."""

import pytest

from openloops.predicate_safety import write_effect

REFUSED = [
    # awk: a `"` in a regex or a comment hid `system(`; a program the shell expands
    'awk \'/"/{system("touch made")}#"\' f',
    'awk "$(cat prog.awk)" f',
    'P=\'BEGIN{system("touch made")}\'; awk "$P" f',
    "gawk 'BEGIN{getline l < \"/inet/tcp/0/example.com/80\"}'",
    # arithmetic on a value read at run time, in the forms that were missed
    "if x=$(cat ar); then echo $((x)); fi",
    "y=1 x=$(cat ar); echo $((x))",
    "x=$(cat ar); [[ $x -eq 1 && -n a[1] ]]",
    "set -- a b; x=$(cat ar); echo ${@:x}",
    # carriers
    "parallel ::: 'touch made'",
    "hyperfine 'touch made'",
    "chronic touch made",
    "gtimeout 5 touch made",
    "busybox rm a.txt",
    "genv touch made",
    "gxargs touch made < a.txt",
    "gnohup touch made",
    "gsed -i s/a/b/ a.txt",
    "watchexec -- touch made",
    "aws-vault exec p -- touch made",
    "fd a.txt --exec=touch made",
    "fd a.txt -x touch",
    # zsh's language
    "zsh -c 'repeat 1 touch made'",
    "zsh -c 'true; - touch made'",
    "zsh -c 'ls *(e:\"touch made\":)'",
    # inline code and interpreters reading code from their input
    'python3.14 -c \'from pathlib import Path; Path("a.txt").copy("made")\'',
    "echo 'touch made' | dc",
    "echo 'system(\"touch made\")' | R --vanilla --no-echo",
    "echo 'system \"touch made\"' | gnuplot",
    "echo 'import os' | pypy3",
    "echo 'x' | nodejs",
    "echo 'x' | irb",
    "echo x | ghci",
    "echo x | ipython",
    "echo x | ts-node",
    'ipython --InteractiveShellApp.code_to_run=\'open("made","w")\'',
    # tool verbs that build, format, publish or run
    "deno task build",
    "deno fmt",
    "deno install -g x",
    "deno publish",
    "swift build",
    "ghc Main.hs",
    "R CMD INSTALL x",
    # python -m outside the modules known to read
    "python3 -m zipfile -c made a.txt",
    "python3 -m venv v",
    "python3 -m http.server",
    "python3 -m compileall -q .",
    # cloud and cluster CLIs
    "terraform plan",
    "terraform -chdir=x plan",
    "doctl compute droplet delete x",
    "oc delete pod x",
    "eksctl delete cluster x",
    "cdk deploy",
    "heroku apps:destroy x",
    "wrangler deploy",
    "vault kv delete x",
    "podman rm x",
    # a backslashed parenthesis is a find word: the rest of find is still judged
    "find . \\( -name x \\) -delete",
    # the review of #296: quoted text bash still evaluates as arithmetic
    "read x<f; let 'y=x'",
    "read x<f; let 'x'",
    "read x<f; (( 'x' ))",
    "read x<f; [[ 'x' -eq 1 ]]",
    "read x<f; declare -i 'n=x'",
    "read x<f; trap 'echo $((x))' EXIT",
    "read x<f; a=(1 2); echo \"${a['x']}\"",
    'read x<f; echo "don\'t"; (( x )); echo "won\'t"',
    "read x<f; echo \\'; (( x )); echo \\'",
    "while read x; do echo $((x)); done < f",
    "read x<f; a=(1 2); echo ${#a[x]}",
    "read x<f; set -- abc; echo ${1:x}",
    # awk: a `/` read as division hid a regex holding `#` or `\"`
    "awk 'BEGIN{print /#/; system(\"touch X\")}'",
    "awk 'BEGIN{if (1) /#/; system(\"touch X\")}'",
    "awk 'function f(){return /#/} BEGIN{system(\"touch X\")}'",
    "awk '{n++ / 2; system(\"touch X\"); n = n / 1}' f",
    "awk 'BEGIN{print /#/ > \"F\"}'",
    'awk \'/[]/]"/ ; BEGIN{system("touch X")}\'',
    # python -m
    "python3 -m lib2to3 -w x.py",
    "ipython -m zipfile -- -e a.zip OUT",
    "python3 -m sysconfig --generate-posix-vars",
    "python3 -m json.tool in.json OUT",
    "python3 -m zipfile -e a.zip out",
    # Path.copy passed around
    'python3.14 -c \'import pathlib; c = pathlib.Path("a").copy; c("X")\'',
    'python3.14 -c \'import pathlib; list(map(pathlib.Path("a").copy, ["X"]))\'',
    # tools
    "echo 'Deno.removeSync(\"f\")' | deno run -A -",
    "deno run npm:cowsay",
    "deno run https://example.com/x.ts",
    "cdk ls --app 'touch x'",
    "vault read database/creds/role",
    "sem touch x",
    "env_parallel touch ::: a",
    "gmake",
    "gmkfifo p",
    "tmux display -p '#(touch made)'",
    "tmux display-message -p '#(touch made)'",
    'python3 -c \'T = type("T", (), {"__del__": print}); print(T)\'',
]

READS = [
    # #290 false refusals
    "find . -type d \\( -iname X -o -iname Y \\) -not -path P",
    "echo 'please read docs and see ${HOME:and}'",
    "python3 -c 'import sys\ntry:\n    1/0\nexcept Exception as e:\n    print(type(e).__name__)'",
    "tmux display -p '#S'",
    "tmux display-message -p '#S'",
    # honest reads near the new rules
    "awk '{print $1}' f",
    "awk -F, '{print $2}' f",
    "awk '/a|b/{n++} END{print n}' f",
    "awk '$3 > 5 && n/2 > 1 {print}' f",
    "awk '{print \"a|b\"}' f",
    "awk '/x/ {print} # it is fine' f",
    "n=3; echo $((n*2))",
    "python3 -m json.tool f",
    "python3 -m pytest -q",
    "python3 -c 'd={}; e=d.copy(); print(e)'",
    "oc get pods",
    "vault kv list x",  # `kv get` prints a secret (#320)
    "terraform validate",
    "deno info",
    "zsh --version",
    "fd -e py src",
    # found replaying real commands against this change
    "gh run watch 123 -R o/r -i 60",
    "gtimeout 200 gh run watch 123 -R o/r",
    "python -m whenthen status",
    "python3 -m mypackage --help",
    "perl -MData::Dumper=Dumper f.pl",
    "deno run main.ts",
    "python3 -m zipfile -l a.zip",
    "python3 -m tarfile -l a.tgz",
    "python3 -m pickletools f.pkl",
    "python3 -m json.tool in.json",
    'while read l; do echo "$l"; done < f',
    "python3 -c 'd = {\"a\": 1}; print(d.copy())'",
    "python3 -c 'import json; d = {}; print(type(d), list(d))'",
]


@pytest.mark.parametrize("command", REFUSED)
def test_refused(command):
    assert write_effect(command), command


@pytest.mark.parametrize("command", READS)
def test_still_a_read(command):
    assert write_effect(command) == "", command


def test_arithmetic_in_text_a_shell_reads_again_is_still_scanned():
    # single-quoted text is skipped only where no shell may read it again
    assert write_effect("x=$(cat ar); export x; bash -c 'echo $((x))'")
