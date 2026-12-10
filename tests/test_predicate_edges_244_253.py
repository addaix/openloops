"""The write guard's open edges: awk, find, command carriers, zsh builtins (#244), arithmetic (#253)."""

import pytest

from openloops.predicate_safety import write_effect

REFUSED = [
    # found by an independent review of the first version
    "watch --no-wrap rm -rf x",
    "watch -q 5 touch x",
    "su -s /tmp/evil -c ls",
    "su --shell=/tmp/evil -c ls",
    "awk 'BEGIN{x = 1 / 2; system(\"touch y\"); z = 4 / 2}'",
    'awk \'BEGIN{print "a" \\\n> "y"}\'',
    'awk \'BEGIN{print "a",\n"b" > "y"}\'',
    "find . \\( -name victim \\) -delete",
    "tmux ls \\; run-shell 'touch x'",
    "tmux has-session -t x \\; send-keys 'touch x' Enter",
    "x=$(cat f); echo $((x))",
    "x=$(gh issue view 1 --json body -q .body); [[ $x -eq 0 ]]",
    "read x < f; echo $(( (1+(x)) ))",
    "read x < f; a=(1); echo ${a[x]}",
    "read x < f; echo ${a[$x]}",
    "read x < f; arr[x]=1",
    "read x < f; s=abc; echo ${s:x:1}",
    "read x < f; echo $[x]",
    "read x < f; declare -i y=x",
    "read x < f; y=x; echo $((y))",
    "y=x; read x < f; echo $((y))",
    "chroot / touch x",
    "setsid touch x",
    "flock L -c 'touch x'",
    "fish -c 'touch x'",
    "expect -c 'spawn touch x'",
    "gfind . -delete",
    "fd -x touch",
    # carriers of a command
    "screen -dm touch x",
    "tmux new -d touch x",
    "tmux new-session -d 'touch x'",
    "tmux -f evil.conf ls",
    "at now <<< 'touch x'",
    "batch <<< 'touch x'",
    "osascript -e 'do shell script \"touch x\"'",
    "vim -c wq f",
    "ex -c wq f",
    "watch 'touch made'",
    "watch -n 5 'touch made'",
    "su -c 'touch made'",
    "su -c 'rm -rf x' root",
    "su root",
    # awk
    "awk '{print > \"x\"}' f",
    "awk '{print >> \"x\"}' f",
    "awk '{print $1 > \"/dev/stdout\"}' f",
    "awk 'BEGIN{system(\"touch x\")}'",
    "awk '{print | \"sh\"}' f",
    "awk 'BEGIN{\"date\" | getline d}'",
    "gawk '@load \"x\"'",
    "awk -f prog.awk f",
    "gawk -i inplace '{print}' f",
    "gawk --dump-variables '{print}' f",
    'mawk \'BEGIN { printf "x" > "out" }\'',
    # find
    "find . -fprintf out x",
    "find . -fls out",
    "find . -fprint0 out",
    "find . -fprint out",
    "find . -execdir rm {} +",
    "find . -delete",
    "find . -okdir rm {} ;",
    "find . -name x -newerzz y -frobnicate",
    # zsh
    "zsh -c 'zmodload zsh/files'",
    "zsh -c 'autoload x'",
    "zsh -c 'sched +1 ls'",
    "zsh -c 'zcompile f'",
    # arithmetic on a name built at run time
    "printf -v x 'a[%s(touch made)]' '$'; echo $((x))",
    "printf -v x 'a[%s(touch made)]' '$'; echo $(($x))",
    "read x <<< 'a[$(touch made)]'; echo $((x))",
    "x='a[b]'; (( x ))",
    "printf -v x a; let x",
    "printf -v x a; [[ $x -eq 1 ]]",
    "mapfile -t x < f; echo $((x))",
]
READS = [
    "find . -type f -size +1M -ls",
    "tmux display-message -p '#S'",
    "tmux capture-pane -p",
    "awk -W version",
    "x=$(date +%s); echo $((x-5))",
    "y=5; echo $(( (y+1)*2 ))",
    "echo ${a[1]}",
    "awk '{print $1}' f",
    "awk -F, '{s+=$2} END{print s}' f",
    "awk '/a|b/ {n++} END{print n}' f",
    "awk '$3 > 100' f",
    "awk 'NR>1 && $2==\"x\" {print $1}' f",
    "awk '{print ($1 > 5)}' f",
    "awk -v n=3 '$1>n' f",
    "awk '$1 ~ /x|y/ {c++} END {print c}' f",
    "awk '{ if ($1 > 2) print $2; else print $3 }' f",
    "awk 'BEGIN{print 1 || 0}'",
    "find . -name '*.py' -type f",
    "find . -newer x -print",
    "find ~/x -maxdepth 2 -name y",
    "find . -mtime -1 -name z | wc -l",
    "find . -newermt '2026-01-01' -type d",
    "find . -size +1M -printf '%p\\n'",
    "at -l",
    "tmux ls",
    "tmux list-sessions",
    "screen -ls",
    "vim --version",
    "echo $((n+1))",
    "x=3; echo $((x*2))",
    "n=$(wc -l < f); echo $((n-1))",
    "[ $((a+1)) -gt 2 ]",
    # `(( 1+1 ))` is two subshells to sh (dash): its words are judged as a command (#352 review)
    "watch -n 5 'ls'",
    "su -c 'ls' root",
    'sed -n "$((l-2)),$((l+1))p" f',
]


@pytest.mark.parametrize("command", REFUSED)
def test_an_open_edge_is_refused(command):
    assert write_effect(command) != "", command


@pytest.mark.parametrize("command", READS)
def test_a_common_read_is_still_a_read(command):
    assert write_effect(command) == "", (command, write_effect(command))
