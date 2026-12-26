"""A step whose block goes on after a command in it that failed is marked, and a batch
leaves its task out (#551)."""

from __future__ import annotations

import random
import re
import subprocess
import sys
import time

import pytest

from openloops import __main__ as cli
from openloops import plan_approval, tools
from openloops import plan_page as plan_page_module
from openloops.block_failures import goes_on_after_failure, goes_on_text
from openloops.plan_page import plan_page
from openloops.task_lint import check_task
from test_runbook import FakeGh, _issue
from test_runbook_issue import QUIET, _batch, _plan, _reviewer

posix = pytest.mark.skipif(sys.platform == "win32", reason="bash only")


@pytest.mark.parametrize(
    "block",
    [
        "npm publish",
        "cd a && npm ci && npm publish",
        "cd a &&\n  npm ci && \\\n  npm publish  # and out",
        "[ -f x ] || { echo no; exit 1; }",
        "cd a || exit 1\nb",
        "cd a || { echo no >&2; exit 1; }\nb && c",
        "for p in a b; do b $p || exit 1; done",
        "if a; then b; else c && d; fi",
        "a || { b || c; } && d",
        "python - <<'PY'\nimport x; y\nPY",
        'python -c "\nimport a; b\n"',
        "ssh h 'cd a && b'",
        "ssh h uptime",
        "bash script.sh a",
        "bash -c 'set -e; a; b'",
        "set -e\ncd a\nb",
        "# why\nset -e\ncd a\nb",
        "set -euo pipefail; cd a; b | c",
        "set -e\ntrap 'rm -f x' EXIT\na\nb",
        "set -e\nif a | grep -q x; then b; fi\nc",
        'read -rs T && printf %s "$T" | a --token-stdin',
        'V=$(a) && b "$V"',
        'if [ -z "$(a)" ]; then b; fi',
        'echo "it\'s; fine, $(date)"',
        "echo first\nnpm publish",
        "set -e\ncommand -v a > /dev/null || exit 1\na\nb",
        "set -e\nsource venv/bin/activate\npip install x",
        "set -e\nmkdir -p d\ncat > d/f <<EOF\nat $HOME\nEOF\nb",
        "set -e\necho a#b ${#v} $((16#ff)) $((1 + (2 * 3)))\na\nb",
        "set -eo pipefail\n{ a; b; } 2>&1 | tee log",
        "set -e\nfor f in x; do a $f; done 2>&1\nb",
        "set -e\nif a; then b; fi 2>/dev/null\nc",
        "(a && b) 2>&1",
        "X=$(a) 2>/dev/null",
        "set -Eeuo pipefail\nshopt -s inherit_errexit\na\nb",
        "set -e\ntrap 'echo failed >&2; exit 1' ERR\na\nb",
        "ssh h 'cat >> .ssh/authorized_keys' < k.pub",
        "ssh -p 22 -o A=b h psql db < dump.sql",
        "gh issue comment 1 -F - <<'EOF'\nrun: bash; or sh\nEOF",
        "for p in a b; do b $p || exit 1; done && echo done",
        "a || exit",
        "docker exec -i c psql -c 'select 1; select 2'",
        "brew install bash && a",
        "set -e\nset -o pipefail\na | b\nc",
        "set -e; set -u; set -o pipefail; a | b; c",
        "set -u\nset -e\na\nb",
        "echo Start\nset -euo pipefail\na\nb",
        "cd x || exit 1\nset -euo pipefail\na\nb",
        "(set -euo pipefail; a; b)",
        'REPO=me/r\ngh a -R "$REPO" && b',
        'DIR=~/x; cd "$DIR" && b',
        "export A=1 B\na && b",
        "set -x\na && b",
        "set -o pipefail; a | b",
        "umask 077; a && b",
        "trap 'rm -f x' EXIT\na && b",
        "if [ ! -d x ]; then echo no >&2; exit 1; fi\ncd x && b",
        "cd x || exit $?\nb",
        "bash -ec 'a; b'",
        "set -o pipefail && a | b",
        "ssh h 'bash -s' <<'EOF'\nset -euo pipefail\na\nb | c\nEOF",
        "ssh h <<'EOF'\nset -e\na\nb\nEOF",
        "sudo bash -e <<EOF && c\na\nb\nEOF",
        "sudo -s <<-'EOF'\n\ta && b\n\tEOF",
        'set -e\nfiles=(a.txt b.txt\n  c.txt)\nfor f in "${files[@]}"; do cp $f d; done',
        "set -e\ncase $(uname) in\n  Darwin) a; b ;;\n  (x | y*) ;;\n  *) c\nesac\nd",
        "a=(x y)\nb",
        "clear && a; exit",
        "a; exit $?",
        "case $x in a) b;; esac",
        "case $1 in a) echo no; exit 1;; esac\ncd x && b",
        'die() { echo "$1" >&2; exit 1; }\n[ -f x ] || die "no x"\ncp x y',
        "set -e\ndie() {\n  echo no >&2\n  exit 1\n}\nif a; then die; fi\nb",
        "gh secret list | grep -q NAME && b",
        'cp f "f.bak-$(date +%F)" && a gui/$(id -u)/x',
        "D=$(date +%F)\na > log-$(date +%s) && b",
        "for i in $(seq 1 30); do if a; then exit 0; fi; sleep 2; done",
        '[ "$(git branch --show-current)" = main ] && b',
        '[[ "$(uname)" == Darwin ]] || exit 1',
        '[ -n "$(a)" ] && b',
        "a && time b",
        "bash -euo pipefail -c 'a | b; c'",
    ],
)
def test_a_block_that_stops_is_not_marked(block):
    assert goes_on_after_failure(block) == goes_on_text(block) == ""


@pytest.mark.parametrize(
    "block, says",
    [
        ("cd a\nb", "chain them with `&&`, or make `set -e` the first line"),
        ("cd a; b", "has a command after it"),
        ("cd a || exit 0\nb", "has a command after it"),
        ("for p in a b; do b $p; done", "goes on to its next round"),
        ("a | b", "make `set -eo pipefail` the first line"),
        ("set -e\na | b\nc", "make `set -eo pipefail` the first line"),
        ("set -e\na && b\nc", "end any other with `|| exit 1`"),
        ("set -e\n[ -f a ] && b\nc", "write a test or a retry as `if"),
        ("set -e\nfor i in 1 2; do a && break; done", "write a test or a retry as `if"),
        ("{ a; b; } && c", "join its commands with `&&`"),
        ("if a; b; then c; fi", "join its commands with `&&`"),
        ("! a\nb", "starts with `!`"),
        ("a & b", "runs beside the rest"),
        ("set -e\n(cd a && b)\nc", "older bash"),
        ("set -e\n[[ -f a ]]\nb", "older bash"),
        ("export X=$(a)", "whose failure is not seen"),
        ("a | head -1", "write that part's output to a file first"),
        ("cd a || { echo no; exit; }\nb", "as if all went well: write `exit 1`"),
        ("cd a || { echo no; exit; }", "as if all went well: write `exit 1`"),
        ("cd a || exit 1 > d/f\nb", "has a command after it"),
        ("ssh h cd a ';' b", "in several parts"),
        ("ssh h 'bash -s' < f", "reads from its input"),
        ("tmux new-session -d 'cd a; b'", "runs a script that goes on"),
        ("set -e\ntrap 'exit 0' EXIT\na\nb", "hide a failure"),
        ("a\n" * 20_000, "too long"),
        ("a\nset -e\nb\nc", "`a` has a command after it"),
        ("time a\nb", "has a command after it"),
        ("ssh h <<'EOF'\na\nb\nEOF", "runs a script that goes on"),
        ("sudo bash <<EOF\na $X\nEOF", "reads from its input"),
        ("cat f | bash", "reads from its input"),
        ("case $X in a) b; c;; esac", "has a command after it"),
        ("set -e\ncase $X in a) b && c;; esac\nd", "is passed over by `set -e`"),
        ("case $(a) in b) c;; esac", "goes on with what a `$(...)` gave"),
        ("X=(a $(b))\nc", "has a command after it"),
        ("X=($(a) $(b))", "only the last one's failure is seen"),
        ("f() { a; b; }\nf && c", "a function"),
        ("a; b; exit", "`a` has a command after it"),
        ("a; exit 0", "has a command after it"),
        ("die() { echo no; }\na || die\nb", "a function"),
        ("die() { a; exit 1; }\nb || die\nc", "a function"),
        ("a | grep -L x && b", "goes on when its first part fails"),
        ('[ -z "$(a)" ] && b', "goes on with what a `$(...)` gave"),
        ('[ "$(a)" = "$(b)" ] && c', "goes on with what a `$(...)` gave"),
        ('[ "$(a)" = "$X" ] && c', "goes on with what a `$(...)` gave"),
        ('cp "$(basename "$(a)")" b', "in which a failure is not seen"),
        ("set -o pipefail || a | b", "goes on when its first part fails"),
        ("a | b || exit 1\nset -o pipefail\nc", "goes on when its first part fails"),
        ("(set -e; a; b) && c", "where `set -e` is off"),
        ("A=$(a)\nb", "has a command after it"),
        ("A=1 > d/f\nb", "has a command after it"),
        ("if a; then b; fi\nc", "has a command after it"),
        ("cd a || { echo no; exit $?; }", "write `exit 1`"),
        ("bash -c 'a; b' -e", "runs a script that goes on"),
        ("bash -o pipefail <<'EOF'\na | b\nc\nEOF", "runs a script that goes on"),
        ("cat <<'EOF' | ssh h bash\na\nEOF", "reads from its input"),
        ("for i in $(ls d); do a || exit 1; done", "&& ... $X`"),
        ('cd "$(a)" && b', '&& ... "$X"`'),
        ("A=$(a) b", "a line of its own"),
        ("A=$(a)$(b)", "a line of its own"),
        ('a > "$(b)"', "give the value first"),
        ('cd "$(a)" && b', "give the value first"),
        ("cat <<EOF\n$(a)\nEOF", "give the value first"),
        ("x=$(a; b)", "`$(a; b)`"),
        ("ssh h 'cd a; b'", "runs a script that goes on after a failure"),
        ("sudo bash -c 'cd a; b'", "runs a script that goes on after a failure"),
        ("ssh h bash -s <<'E'\na\nb\nE", "runs a script that goes on"),
        ('ssh h "a \\"$b\\"; c"', "put it in single quotes"),
        ("set -e\nset +e\na\nb", "`set +e`"),
        ("f() { a; }\nf", "a function"),
        ("diff <(a) <(b)", "process substitution"),
        ("eval 'a; b'", "whose text is not read"),
        ("echo 'open\na", "nothing closes"),
        ("a )", "nothing should follow"),
        ("x=" + "$(cat " * 300 + ")" * 300, "nests too deep"),
    ],
)
def test_a_block_that_goes_on_is_marked_with_the_reason_and_what_to_write(block, says):
    assert says in goes_on_after_failure(block)
    assert goes_on_text(block).startswith("goes on after a failed command: ")


# --- bash is the judge -----------------------------------------------------------------

_LOG = """say() { echo "$1" >> "$LOG"; return "$2"; }
take() { local l=; read -r l; [ "$l" = in ] || echo lost >> "$LOG"; say "$1" "$2"; }
"""


_PIPE = r"(?:say|take) (\w+) \d(?: <<E\d+)?\)? \| (?:x=\$\()?(?:say|take) (\w+)"


class _Blocks:
    """Random blocks of ``say NAME STATUS``: a name that starts with ``r`` is relied on, one
    with ``q`` is asked (a condition, or left of a ``||``)."""

    def __init__(self, seed: int, *, fail: float) -> None:
        self.r, self.n, self.fail = random.Random(seed), 0, fail

    def command(self, asked, depth):
        kind = self.r.choice("sssssgipl($") if depth else "s"
        if kind == "$":
            return self.substitution(asked, depth - 1)
        if kind == "g":
            return "{ " + self.list(asked, depth - 1) + "; }"
        if kind == "(":
            return "( " + self.list(asked, depth - 1) + " )"
        if kind == "i":
            text = (
                f"if {self.chain(True, depth - 1)}; then {self.list(asked, depth - 1)}"
            )
            if self.r.random() < 0.5:
                text += f"; else {self.list(asked, depth - 1)}"
            return text + "; fi"
        if kind == "l":
            return f"for i in 1 2; do {self.list(asked, depth - 1)}; done"
        if kind == "p":
            return f"{self.say(asked)} | {self.say(asked)}"
        return self.say(asked)

    def say(self, asked):
        self.n += 1
        status = int(self.r.random() < (0.5 if asked else self.fail))
        text = f"say {'q' if asked else 'r'}{self.n} {status}"
        if self.r.random() < 0.1:
            return f"x=$({text})"
        return f"take{text[3:]} <<E{self.n}" if self.r.random() < 0.15 else text

    def substitution(self, asked, depth):
        """``x=$(...)`` with any list in it, where ``set -e`` is off."""
        return f"x=$( {self.list(asked, depth)} )"

    def chain(self, asked, depth):
        size = self.r.choice([1, 1, 2, 3])
        joins = [self.r.choice(["&&", "&&", "||"]) for _ in range(size - 1)]
        last_or = max((n for n, j in enumerate(joins) if j == "||"), default=-1)
        parts = [self.command(asked or n <= last_or, depth) for n in range(size)]
        out = ("! " if self.r.random() < 0.05 and size == 1 and asked else "") + parts[
            0
        ]
        out += "".join(f" {j} {p}" for j, p in zip(joins, parts[1:]))
        return out + (" || exit 1" if not asked and self.r.random() < 0.15 else "")

    def block(self):
        """A list, with the text of each here-document after the line that opens it."""
        out = []
        for line in self.list(False, 2).split("\n"):
            out += [line, *(f"in\n{end}" for end in re.findall(r"<<(E\d+)", line))]
        return "\n".join(out)

    def list(self, asked, depth):
        return self.r.choice(["; ", "\n"]).join(
            self.chain(asked, depth) for _ in range(self.r.choice([1, 1, 2, 3]))
        )


def _bash(block, tmp_path):
    log = tmp_path / "log"
    log.write_text("")
    done = subprocess.run(
        ["/bin/bash", "-c", _LOG + block],
        env={"LOG": str(log), "PATH": "/usr/bin:/bin"},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=20,
    )
    ran = log.read_text().split()
    assert "syntax error" not in done.stderr and "lost" not in ran, block
    return ran, done.returncode


def _unmarked(seeds, *, fail):
    """Random blocks, as they are and with ``set -eo pipefail`` first, that get no mark."""
    for seed in seeds:
        block = _Blocks(seed, fail=fail).block()
        for text in (block, f"set -eo pipefail\n{block}"):
            if not goes_on_after_failure(text):
                yield text


@posix
def test_in_bash_an_unmarked_block_runs_nothing_after_a_command_that_failed(tmp_path):
    judged = failed = 0
    for block in _unmarked(range(1200), fail=0.25):
        ran, status = _bash(block, tmp_path)
        judged += 1
        pipes = [{a, b} for a, b in re.findall(_PIPE, block)]
        at = [
            n
            for n, r in enumerate(ran)
            if re.search(rf"\b(say|take) {r} 1", block) and r[0] == "r"
        ]
        if at:
            failed += 1
            assert status != 0, block
            for name in ran[at[0] + 1 :]:  # only the other end of its own pipe
                assert {ran[at[0]], name} in pipes, (block, ran)
    assert judged > 300 and failed > 100  # it judged something


#: ``nodir`` and ``nofile`` do not exist; ``touch M`` stands after what fails.
PASSED_OVER = [
    # in a $(...), where `set -e` is off
    "x=$(for i in 1 2; do cd nodir; touch M; done)\ntrue",
    "x=$({ cd nodir; touch M; })\ntrue",
    "x=$( (cd nodir; touch M) )\ntrue",
    "x=$(if true; then cd nodir; touch M; fi)\ntrue",
    "x=$(true && { cd nodir; touch M; })\ntrue",
    "x=$(echo a | while read l; do cd nodir; touch M; done)\ntrue",
    "x=`for i in 1; do cd nodir; touch M; done`\ntrue",
    'read -r v <<< "$(cd nodir; touch M)"\ntrue',
    'cat < "$(cd nodir; touch M)"',
    "[[ -z $(cd nodir; touch M) ]]\ntrue",
    "cat <<E\n$(cd nodir; touch M)\nE",
    # what writes a file can fail, whatever its name
    "echo tok > nodir/f\ntouch M",
    "printf a >> nodir/f\ntouch M",
    ": > nodir/f\ntouch M",
    "{ echo tok > nodir/f; touch M; } && true",
    # only the last status of an assignment counts, and none before a command
    'T="$(cat nofile)-$(date +%s)"\ntouch M',
    "A=$(cat nofile) B=$(date)\ntouch M",
    "A=$(cat nofile) touch M",
    "command export X=$(cat nofile)\ntouch M",
    "builtin export X=$(cat nofile)\ntouch M",
    "A=1 export X=$(cat nofile)\ntouch M",
    # `!` turns the stop off in what it stands before
    "! { cd nodir; touch M; }",
    # every way to turn it off
    *(
        f"set -e\n{off}\ncd nodir\ntouch M"
        for off in (
            "set '+e'",
            "set $o +e",
            "set +xo errexit",
            "set +uo errexit",
            "set +o errexit",
            "A=1 set +e",
            "builtin set +e",
            "command set +e",
            "\\set +e",
            "s\\\net +e",
            "shopt -uo errexit",
            "shopt -u -o errexit",
            "eval 'set +e'",
            "command -p set +e",
            "command -- set +e",
            "builtin -- set +e",
            "$'set' +e",
            '$"set" +e',
            "{set,+e}",
            "$'eval' 'set +e'",
        )
    ),
    # a first `set` that does not turn it on
    "set -- -e\ncd nodir\ntouch M",
    "set - -e\ncd nodir\ntouch M",
    "set -e > nodir/f\ncd nodir\ntouch M",
    # where a sum, a name or a here-document ends
    "x=$((cd nodir; touch M); (true))",
    "n=$((cd nodir; ls) | wc -l)\ncd nodir\ntouch M\n(true && (true))",
    "x=${ cd nodir; touch M; }",
    'echo "$\\\n(cd nodir; touch M)"',
    "cat <<END\nE\\\nND\ncd nodir\ntouch M\nEND\n",
    "cat <<END\nx\\\nEND\n$(cd nodir; touch M)\nEND",
    "cat <<EOF+x\nEOF\ncd nodir\ntouch M\nEOF+x\nexport X=$(cat nofile)\ntouch M",
    # where a comment starts, and a word ends
    'echo "$( (true)#)" ; : "\ncd nodir; touch M )"',
    "[[ x =~ (#|x) ]] || false; cd nodir; touch M; : ]]\n: ]]",
    "!\\\n true\ntouch M",
    "coproc\\\n false\ntouch M",
    'X="${x:-"\'$(cat nofile)$(true)\'"}"\ntouch M',
    # an eval of more than one $(...), and names that are not plain
    'eval "$(echo true); cd nodir; touch M; $(echo true)"',
    'eval "$(echo true)" "; cd nodir; touch M; $(echo true)"',
    "command -p export X=$(cat nofile)\ntouch M",
    "{export,X=$(cat nofile)}\ntouch M",
    # what a `$(...)` gave, though it failed
    'cd "$(cat nofile)" && touch M',
    'set -e\nls "$(cat nofile)" > f || exit 1\ntouch M',
    '[ -z "$(cat nofile)" ] || exit 1\ntouch M',
    'printf %s "$(cat nofile)" | cat > M',
    "set -e\nfor f in $(cat nofile) x; do touch M; done",
    'set -e\neval "$(cat nofile)"\ntouch M',
    # a script that another shell runs
    "bash -c 'cd nodir; touch M'",
    'bash -c "cd nodir; touch M"',
    "env A=1 sh -c 'cd nodir\ntouch M'",
    "/bin/bash -ec 'true' && bash -c 'cd nodir; touch M'",
    "echo 'cd nodir; touch M' | bash",
    "bash <<'EOF'\ncd nodir\ntouch M\nEOF",
    "bash -s <<< 'cd nodir; touch M'",
    "echo 'cd nodir; touch M' | bash 2>&1",
    "echo 'cd nodir; touch M' | env A=1 bash",
    "set -eo pipefail\ncat <<'EOF' | env bash -s\ncd nodir\ntouch M\nEOF",
    "bash -c $'cd nodir\\ntouch M'",
    "bash -c -- 'cd nodir; touch M'",
    "bash -c -x 'cd nodir; touch M'",
    # the message of a failure that is a value
    'set -e\nX=$(printf %s "$(cat nofile)")\ntouch M',
    "X=$(echo $(cat nofile)) && touch M",
    'set -e\n: "${X:=$(cat nofile)}"\ntouch M',
    'set -e\nprintf -v X %s "$(cat nofile)"\ntouch M',
    # an exit that does not say that it failed, or that cannot run
    "bash -c 'cd nodir || { echo no; exit; }' && touch M",
    "cd nodir || exit 1 > nodir/f\ntouch M",
    "cd nodir || { echo no; exit 1; } >> nodir/log\ntouch M",
    # a trap that turns the stop off
    "set -e\ntrap 'set +e' ERR\ncd nodir\ntouch M",
    # joined, or ended, in a way that the stop passes over
    "set -e\ncd nodir && true\ntouch M",
    "set -e\nfor i in 1; do cd nodir && break; done\ntouch M",
    "set -e\ncd nodir && { echo there; exit 0; }\ntouch M",
    "cd nodir | true\ntouch M",
    "set -e\ncd nodir | true\ntouch M",
    "cd nodir | touch M",
    "cd nodir || exit $((0))\ntouch M",
    "cd nodir &\nwait\ntouch M",
]


@posix
@pytest.mark.parametrize("block", PASSED_OVER)
def test_in_bash_a_block_that_goes_on_is_marked(block, tmp_path):
    subprocess.run(
        ["/bin/bash", "-c", block],
        cwd=tmp_path,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=20,
    )
    if (tmp_path / "M").exists():
        assert goes_on_after_failure(block)


@posix
@pytest.mark.parametrize(
    "block, instead",
    [
        ("cd nodir\ntouch M", "cd nodir && touch M"),
        ("cd nodir\ntouch M", "set -e\ncd nodir\ntouch M"),
        ("ls nofile | cat\ntouch M", "set -eo pipefail\nls nofile | cat\ntouch M"),
        ("ls nofile | head -1\ntouch M", "ls nofile > f && head -1 f && touch M"),
        ("cd nodir && true\ntouch M", "cd nodir && true || exit 1\ntouch M"),
        ("export X=$(cat nofile)\ntouch M", "X=$(cat nofile) && export X && touch M"),
        ('ls "$(cat nofile)"; touch M', 'X=$(cat nofile) && ls "$X" && touch M'),
        ("(cd nodir; touch M)", "(cd nodir && touch M)"),
        (
            "for i in 1; do cd nodir; touch M; done && true",
            "for i in 1; do cd nodir && touch M || exit 1; done && true",
        ),
    ],
)
def test_in_bash_a_block_written_as_the_mark_says_stops_and_has_no_mark(
    block, instead, tmp_path
):
    assert goes_on_after_failure(block) and not goes_on_after_failure(instead)
    done = subprocess.run(
        ["/bin/bash", "-c", instead], cwd=tmp_path, capture_output=True, timeout=20
    )
    assert done.returncode and not (tmp_path / "M").exists()


@pytest.mark.parametrize(
    "text", ["ssh ", "ssh h ", "a | b && ", "a\\\n", "x=$(", "'a' ", "{ "]
)
def test_a_long_block_is_judged_at_once(text):
    start = time.monotonic()
    goes_on_after_failure(text * (19_000 // len(text)) + "'x'")
    assert time.monotonic() - start < 5


def test_no_text_says_that_a_block_with_no_mark_is_safe(tmp_path):
    gh = FakeGh({"me/r#1": _issue(QUIET)})
    row = _plan(gh, tmp_path, _reviewer(["show"]))
    assert row["steps"][0]["goes_on"] == ""
    shown = plan_page(row) + cli._issue_plan_text(row)
    assert "failed command" not in shown


# --- in a plan -------------------------------------------------------------------------

GOES_ON = "cd /no/such/folder\ntouch x"
MARK = "goes on after a failed command: `cd /no/such/folder` has a command after it"


def _body(block):
    return f"**Verify:** `test -f /no/such/done`\n\n```bash\n{block}\n```\n"


def test_one_task_runs_as_it_stands_with_the_mark(tmp_path):
    gh = FakeGh({"me/r#1": _issue(_body(GOES_ON))})
    row = _plan(gh, tmp_path, _reviewer(["show"]))
    (step,) = row["steps"]
    assert step["command"] == GOES_ON and step["goes_on"].startswith(MARK)
    assert MARK in plan_page(row).replace("&#x27;", "'")
    (checked,) = tools.runbook_check(row["plan"], store=str(tmp_path))["steps"]
    assert checked["goes_on"] == step["goes_on"]


@pytest.mark.parametrize("page", [False, pytest.param(True, marks=posix)])
def test_the_mark_stands_before_the_question_when_one_task_is_run(
    page, tmp_path, monkeypatch, capsys
):
    gh = FakeGh({"me/r#1": _issue(_body(GOES_ON))})
    row = _plan(gh, tmp_path, _reviewer(["show"]))
    seen = []

    def question(prompt):
        seen.append(capsys.readouterr().out)
        return "no"

    def question_on_page(row, **kw):
        question("")
        seen.append(plan_page(row).replace("&#x27;", "'"))
        return False, "page"

    monkeypatch.setattr(tools, "runbook_issue", lambda ref, review=True: row)
    monkeypatch.setattr(cli, "_at_terminal", lambda: True)
    monkeypatch.setattr(plan_page_module, "can_open_browser", lambda: True)
    monkeypatch.setattr(plan_approval, "confirm_on_page", question_on_page)
    monkeypatch.setattr("builtins.input", question)
    assert cli.runbook_issue("me/r#1", page=page).startswith("not run")
    assert len(seen) == 1 + page and all(MARK in text for text in seen)


def test_a_batch_leaves_the_task_out_and_says_how_to_run_it_alone(tmp_path):
    gh = FakeGh({"me/r#1": _issue(_body(GOES_ON)), "me/r#2": _issue(QUIET)})
    row = _batch(gh, tmp_path, ["me/r#1", "me/r#2"])
    assert [s["issue"] for s in row["steps"]] == ["me/r#2"]
    (left,) = row["skipped"]
    assert left["issue"] == "me/r#1" and f"s1 {MARK}" in left["why"]
    assert "run it alone: cd ~ && ol runbook-issue me/r#1" in left["why"]
    alone = _batch(gh, tmp_path, ["me/r#2"])
    assert (row["plan"], row["hash"]) == (alone["plan"], alone["hash"])


def test_a_batch_leaves_out_a_command_with_no_issue_that_goes_on(tmp_path):
    gh = FakeGh({"me/r#2": _issue(QUIET)})
    row = _batch(gh, tmp_path, ["me/r#2"], also=["touch a; touch b", "touch c"])
    assert [s["command"] for s in row["steps"] if not s["issue"]] == ["touch c"]
    (left,) = row["skipped"]
    assert left["command"] == "touch a; touch b"
    assert "goes on after a failed command" in left["why"]


def test_a_task_done_by_hand_is_not_marked(tmp_path):
    gh = FakeGh({"me/r#1": _issue("**Verify:** `test -f /no/such/done`\n\nDo it.\n")})
    (step,) = _plan(gh, tmp_path, _reviewer(["show"]))["steps"]
    assert step["goes_on"] == ""


def test_the_lint_says_it_with_how_to_write_it():
    line = "**Run it:**\n\n```text\ncd ~ && ol runbook-issue me/r#1\n```\n\n"
    found = {f.code: f for f in check_task(line + _body(GOES_ON), ref="me/r#1")}
    assert found["goes-on"].level == "warning" and MARK in found["goes-on"].message
    assert "make `set -e` the first line" in found["goes-on"].message
    stops = check_task(line + _body(f"set -e\n{GOES_ON}"), ref="me/r#1")
    assert "goes-on" not in {f.code for f in stops}
