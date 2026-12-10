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
        # round 3: a case span ended early by an escaped `)` or a comment
        "echo $(echo \\) ; case x in x) touch q1;; esac)",
        "echo $(: \\) ; case x in x) touch q3 ;; esac )",
        "echo $(echo x #)\ncase x in x) touch q2;; esac)",
        # a function's name runs the program on another machine or in a child shell
        "ssh host 'pm2 delete all'; pm2() { :; }",
        "bash -lc 'pm2 delete all'; pm2() { :; }",
        "pm2() { :; }; sudo pm2 delete all",  # sudo runs a program, never a function
        # a quoted `$(` whose body holds a quote: the rest reads as one "word"
        'echo "$(echo "a)b"; touch p1)"',
        # fix-review of round 3: a `$(` that bash closes elsewhere than the count
        'echo "$(echo ${x:-)} ; touch q11)"',
        'echo "$(echo "a)b" > /dev/null; touch p10)"',
        'echo "$(echo \\";touch p12;\\")"',
        'echo "$(echo ${x:-)} ; case x in x) touch q8;; esac)"',
        'echo "${x:-$(echo ")"; touch p2)}"',
        # the scanner's fix-review: a quote inside a double-quoted `$(` body
        "echo \"$(echo '\"'; touch s1; echo '\"')\"",
        'echo "$(echo "\'"; touch s3 ; echo "\'")"',
        """test "$(gh pr view 3 --jq '"' ; touch s5 ; echo '"')" = x""",
        'echo "$(echo "\\""; touch b2; echo "\\"")"',
        'echo "${x:-$(echo "a\\"b"; touch b7; echo "c\\"d")}"',
        'cat <<<hi; echo "$(echo "a)b" >/dev/null; touch h1)"',
        '(( 1 << 2 )); echo "$(echo ${x:-)} ; touch k14)"',
        'cat <<EOF\nx\nEOF\necho "$(echo ${x:-)} ; touch h4)"',
        """bash -c 'echo "$(echo ${x/)/y}; touch k1)"'""",
        """trap 'echo "$(echo ${x:-)} ; touch k3)"' EXIT""",
        'bash -c "bash -c \'echo \\"\\$(echo \\${x:-)} ; touch k8)\\"\'"',
        # the last fix-review: a `#` after an escaped space is a word, not a comment
        "echo \\ #;touch M1",
        "grep -c x f\\ #; touch M3",
        'echo "$(echo \'""\'"x #"; touch z1)"\necho ")"',
        '"${x:-' * 3000,
        'echo "$(echo \'""\'"x #"; touch z5)"; echo $(echo "a)b")\necho ")"',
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
        "openloopsfn42() { ls; }; openloopsfn42",  # defined and called at the top level
        "echo $(( 1 << 3 ))",
        "ls # don't",
        "x=$(git rev-parse HEAD) # can't fail",
        'rg -F "\\$(" scripts/',
        'grep -q "\\${HOME:-" install.sh',
        'test "$(cat <<<x)" = x',
        """test "$(gh pr view 3 --json state --jq '.state')" = MERGED""",
        """[ "$(git status --porcelain)" = "" ]""",
        "openloopsfn42() { ls; }; openloopsfn42 x # list it",
        "x=$(gh pr view 3 --json state --jq '.state'); case $x in MERGED) echo ok;; esac",
        "x=$(git log -1 --format='%s'); case \"$x\" in fix*) echo y;; esac",
        '"/opt/My Tools/ls" -la',
        "echo \"$(git log -1 --format='(%h) %s')\" ${#PATH}",
        "gh auth status",
        "kubectl get pods -o yaml",
        "aws configure get region",
    ],
)
def test_still_reads(command):
    assert write_effect(command) == ""
