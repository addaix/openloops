"""A block of several commands stops at the first that fails, or is not planned (#551)."""

from __future__ import annotations

import random
import re
import subprocess
import sys

import pytest

from openloops import runbook_run as rr
from openloops.block_failures import goes_on_after_failure, stop_at_failure
from openloops.obligations import not_runnable
from openloops.plan_page import plan_page
from openloops.runbook import Plan, Step, validate
from test_runbook import MADE, NOW, FakeGh, _closes, _issue, _store
from test_runbook_issue import QUIET, _batch, _plan, _reviewer

posix = pytest.mark.skipif(sys.platform == "win32", reason="bash only")


@pytest.mark.parametrize(
    "block",
    [
        "npm publish",
        "cd a && npm ci && npm publish",
        "cd a &&\n  npm ci && \\\n  npm publish  # and out",
        "[ -f x ] || { echo no; exit 1; }",
        "if a; then b; else c && d; fi",
        "a || { b || c; } && d",
        "python - <<'PY'\nimport x; y\nPY",
        'python -c "\nimport a; b\n"',
        "ssh h 'cd a; b'",
        "set -e\ncd a\nb",
        "set -euo pipefail; cd a; b | c",
        'echo "it\'s; fine"',
    ],
)
def test_a_block_that_stops_as_it_is_is_left_as_it_is(block):
    assert stop_at_failure(block) == block and goes_on_after_failure(block) == ""


@pytest.mark.parametrize(
    "line, block",
    [
        ("set -e", "cd a\nb"),
        ("set -e", "cd a; b"),
        ("set -e", "# first\ncd a\n\nb  # second"),
        ("set -e", "cat <<EOF > f\na; b && c\nEOF\nb"),
        ("set -e", "for p in a b; do b $p; done"),
        ("set -e", "a || exit 1\nb && c"),
        ("set -e", "[ -f x ] && [ -f y ] || { echo no; exit 1; }\nb"),
        ("set -e", "if a && b; then c; fi\nd"),
        ("set -e", "x=$(a)\nb"),
        ("set -e", "set -x\na\nb"),
        ("set -e", "set -- --release\na\nb"),
        ("set -e", "cp a b\nc"),
        ("set -eo pipefail", "a | b\nc"),
        ("set -eo pipefail", "a | b"),
        ("set -eo pipefail", "cd a && b | c && d"),
    ],
)
def test_the_line_that_makes_it_stop_is_put_first_and_once(line, block):
    guarded = stop_at_failure(block)
    assert guarded == f"{line}  # added: stop at the first failure\n{block}"
    assert stop_at_failure(guarded) == guarded and goes_on_after_failure(guarded) == ""
    assert goes_on_after_failure(block).endswith(guarded)


@pytest.mark.parametrize(
    "block, stops",
    [
        ("cd a && b\nc", "cd a && b || exit\nc"),
        ("cd a && b  # why\nc", "cd a && b || exit  # why\nc"),
        ("a && b; unset T", "a && b || exit; unset T"),
        ("a && cat <<E > f\nx; y\nE\nc", "a && cat <<E > f || exit\nx; y\nE\nc"),
        ("for p in x; do cd $p && b; done", "for p in x; do cd $p && b || exit; done"),
        ("{ a && b; }\nc", "{ a && b || exit; }\nc"),
        ("if a; then b && c; fi\nd", "if a; then b && c || exit; fi\nd"),
        ("a || b && c\nd", "a || b && c || exit\nd"),
        ("(cd a && b)\nc", "(cd a && b) || exit\nc"),
        ("[[ -f a ]]\nb", "[[ -f a ]] || exit\nb"),
        ("a && b | c; d", "a && b | c || exit; d"),
    ],
)
def test_an_exit_is_added_where_the_line_would_not_stop_it(block, stops):
    guarded = stop_at_failure(block)
    assert guarded.split("\n", 1)[1] == stops
    assert stop_at_failure(guarded) == guarded


@pytest.mark.parametrize(
    "block, says",
    [
        ("{ a; b; } && c", "nothing stops at a failure"),
        ("if a; b; then c; fi", "nothing stops at a failure"),
        ("! a\nb", "starts with `!`"),
        ("a &\nb", "runs beside the rest"),
        ("a & b", "runs beside the rest"),
        ("(cd a; b)\nc", "nothing stops at a failure"),
        ("[ -f a ] && b\nc", "write it as `if"),
        ("for p in x; do a; done && b", "has a loop"),
        ("export X=$(a)\nb", "whose failure is not seen"),
        ("export X=$(a)", "whose failure is not seen"),
        ("readonly X=$(a)", "whose failure is not seen"),
        ("a=(x y)\nb", "put it in a script file"),
        ("time a\nb", "put it in a script file"),
        ("x=$(a; b)\nc", "`$(a; b)`"),
        ("x=`a; b`\nc", "`$(a; b)`"),
        ("if a | grep -q x; then b; else c; fi; d | e", "a pipe in a condition"),
        ("set -o pipefail; if a | grep -q x; then b; fi", "take it out"),
        ("set -e\nset +e\na\nb", "`set +e`"),
        ("case $x in a) b;; esac\nc", "`case`"),
        ("f() { a; }\nf", "a function"),
        ("diff <(a) <(b)\nc", "process substitution"),
        ("echo 'open\na", "nothing closes"),
        ("cat <<EOF\na", "no end"),
        ("a )", "nothing should follow"),
    ],
)
def test_a_block_that_no_such_line_would_stop_is_refused_with_the_reason(block, says):
    with pytest.raises(ValueError) as refused:
        stop_at_failure(block)
    assert says in str(refused.value)
    assert goes_on_after_failure(block) == str(refused.value)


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
        return out + "".join(f" {j} {p}" for j, p in zip(joins, parts[1:]))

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


def _planned(seeds, *, fail):
    for seed in seeds:
        block = _Blocks(seed, fail=fail).block()
        try:
            yield block, stop_at_failure(block)
        except ValueError:
            continue


@posix
def test_in_bash_nothing_runs_after_a_failed_command_that_was_relied_on(tmp_path):
    judged = failed = 0
    for block, guarded in _planned(range(1200), fail=0.25):
        added = re.sub(r"\Aset -e[^\n]*\n", "", guarded)
        assert re.sub(r" \|\| exit(?=[\s;)]|$)", "", added) == block  # and nothing else
        ran, status = _bash(guarded, tmp_path)
        judged += 1
        pipes = [{a, b} for a, b in re.findall(_PIPE, block)]
        at = [
            n
            for n, r in enumerate(ran)
            if re.search(rf"\b(say|take) {r} 1", block) and r[0] == "r"
        ]
        if at:
            failed += 1
            assert status != 0, guarded
            for name in ran[at[0] + 1 :]:  # only the other end of its own pipe
                assert {ran[at[0]], name} in pipes, (guarded, ran)
    assert judged > 300 and failed > 100  # it judged something


#: ``nodir`` and ``nofile`` do not exist; ``touch M`` stands after what fails.
PASSED_OVER = [
    # in a $(...), where nothing can be added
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
]


@posix
@pytest.mark.parametrize("block", PASSED_OVER)
def test_in_bash_a_failure_that_would_be_passed_over_is_refused_or_stops(
    block, tmp_path
):
    try:
        guarded = stop_at_failure(block)
    except ValueError:
        return
    subprocess.run(
        ["/bin/bash", "-c", guarded], cwd=tmp_path, capture_output=True, timeout=20
    )
    assert not (tmp_path / "M").exists(), guarded


@pytest.mark.parametrize(
    "block",
    [
        "log=$(for d in a; do ls $d && rm -r out/cache; done)\necho done",
        "log=$(for d in a; do ls $d && mv keep/old gone/old; done)\necho done",
        "echo ok; v=$({ a && npm publish; b; })\nc",
    ],
)
def test_nothing_is_ever_added_inside_a_substitution(block):
    with pytest.raises(ValueError, match="in which a failure is not seen"):
        stop_at_failure(block)


@posix
@pytest.mark.parametrize(
    "block, writes",
    [
        ("mkdir -p d && cat > d/f <<EOF\nin\nEOF\nwc -c < d/f", "in\n"),
        ("mkdir -p d && cat > d/f <<-'EOF'\n\tin\n\tEOF\nwc -c < d/f", "in\n"),
        ("mkdir -p d && cat > d/f \\\n  <<EOF\nin\nEOF\ntrue", "in\n"),
        ("mkdir -p d && (cat > d/f) <<EOF\nin\nEOF\ntrue", "in\n"),
        ("mkdir -p d && cat <<A - <<EOF > d/f\nno\nA\nin\nEOF\ntrue", "in\n"),
        ("for i in 1; do mkdir -p d && cat > d/f <<EOF\nin\nEOF\ndone\ntrue", "in\n"),
        ("mkdir -p d && cat > d/f <<< in\ntrue", "in\n"),
    ],
)
def test_a_here_document_stays_with_its_command(block, writes, tmp_path):
    guarded = stop_at_failure(block)
    assert "|| exit" in guarded
    subprocess.run(
        ["/bin/bash", "-c", guarded],
        cwd=tmp_path,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=20,
        check=True,
    )
    assert (tmp_path / "d/f").read_text() == writes


@pytest.mark.parametrize(
    "block, says",
    [
        ("mkdir -p d && [ -f d/x ] && touch d/y\nb", "write it as `if"),
        ("grep -q x f && exit 0\nmake", "write it as `if"),
        ("a && exit 0\nmake", "write it as `if"),
        ("A=$(a) b", "a line of its own"),
        ("A=$(a)$(b)\nc", "a line of its own"),
        ('a > "$(b)"', "give the value first"),
        ("eval 'a; b'", "write its commands as they are"),
        ("x=" + "$(echo " * 300 + ")" * 300, "nests too deep"),
    ],
)
def test_a_refusal_says_what_to_write(block, says):
    with pytest.raises(ValueError, match=re.escape(says)):
        stop_at_failure(block)


@pytest.mark.parametrize(
    "block",
    [
        'eval "$(ssh-agent -s)"\nssh-add k',
        "set +x\na\nb",
        "set -a; . ./f.env; set +a\nb",
        "v=$( (cd a && b) )\nc",
        "echo $((1 + (2 * 3)))\na\nb",
        "echo no >&2\na\nb",
        "for f in $(ls d); do a $f; done",
        "mkdir -p d\ncat > d/f <<EOF\nat $(date)\nEOF\nb",
        'v="${X:-none}"\na $v',
        "eval $(a -s)\nb",
        "x=$(cat <<< a)\nb",
        "x=$( (a)# why\n)\nb",
        "echo a#b ${#v} $((16#ff))\na\nb",
        "command -v a > /dev/null || exit 1\na\nb",
        "source venv/bin/activate\npip install x",
    ],
)
def test_an_ordinary_block_only_gets_the_first_line(block):
    assert stop_at_failure(block).split("\n", 1)[1] == block


@posix
def test_in_bash_the_line_changes_nothing_when_nothing_relied_on_fails(tmp_path):
    seen = 0
    for block, guarded in _planned(range(5000, 5800), fail=0):
        assert sorted(_bash(block, tmp_path)[0]) == sorted(_bash(guarded, tmp_path)[0])
        seen += guarded != block
    assert seen > 100


def _bash_reads(block):
    """The block as bash prints what it read (it runs nothing), without the added exits;
    and how many redirects an ``exit`` holds."""
    done = subprocess.run(
        ["/bin/bash", "-c", f"f() {{\n{block}\n}}\ndeclare -f f"],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert not done.stderr, (block, done.stderr)
    words = re.sub(r"\|\||\bexit\b|;", " ", done.stdout).split()
    return words, len(re.findall(r"\bexit\s*[<>]", done.stdout))


@posix
def test_bash_reads_the_same_commands_with_the_same_redirects():
    seen = here_documents = 0
    for block, guarded in _planned(range(9000, 10200), fail=0):
        if "|| exit" in guarded:
            first = re.match(r"set -e.*\n|", guarded)[0]
            assert _bash_reads(guarded) == _bash_reads(first + block), guarded
            seen += 1
            here_documents += bool(re.search(r"<<E\d+ \|\| exit", guarded))
    assert seen > 50 and here_documents > 5


# --- in a plan -------------------------------------------------------------------------

TWO = "cd /no/such/folder\ntouch {made}"


def _body(block):
    return f"**Verify:** `test -f /no/such/done`\n\n```bash\n{block}\n```\n"


@posix
def test_a_failed_first_line_ends_the_step_and_the_next_line_does_not_run(tmp_path):
    made = tmp_path / "made"
    body = _body(TWO.format(made=made))
    row = _plan(FakeGh({"me/r#1": _issue(body)}), tmp_path, _reviewer(["show"]))
    (step,) = row["steps"]
    assert step["command"].startswith("set -e  # added") and "set -e" in plan_page(row)
    store = rr.runbooks_store(str(tmp_path))
    plan = rr.load_plan(row["plan"], store=store)
    rr.approve(plan, via="terminal", store=store)
    report = rr.run_plan(
        plan, store=store, close=_closes()[1], log_dir=tmp_path / "logs"
    )
    assert report["steps"][0]["result"] == "failed" and not made.exists()


def test_an_issue_whose_block_cannot_be_made_to_stop_is_not_planned(tmp_path):
    gh = FakeGh({"me/r#1": _issue(_body("export T=$(a)\nb")), "me/r#2": _issue(QUIET)})
    with pytest.raises(ValueError, match="me/r#1: block 1 could go on after a failed"):
        _plan(gh, tmp_path)
    row = _batch(gh, tmp_path, ["me/r#1", "me/r#2"])
    assert [s["issue"] for s in row["steps"]] == ["me/r#2"]
    assert "whose failure is not seen" in row["skipped"][0]["why"]


def test_commands_with_no_issue_stop_too_or_are_left_out(tmp_path):
    gh = FakeGh({"me/r#2": _issue(QUIET)})
    also = ["touch a; touch b", "! touch a; touch b"]
    row = _batch(gh, tmp_path, ["me/r#2"], also=also)
    (step,) = [s for s in row["steps"] if not s["issue"]]
    assert step["command"].split("\n")[1:] == ["touch a; touch b"]
    (left,) = row["skipped"]
    assert "starts with `!`" in left["why"]


def test_a_loose_command_that_is_refused_ends_the_planning(tmp_path):
    gh = FakeGh({"me/r#2": _issue(QUIET)})
    row = _batch(gh, tmp_path, ["me/r#2"], also=["sudo ls\ntouch b"])
    assert [s["issue"] for s in row["steps"]] == ["me/r#2"]
    (left,) = row["skipped"]
    assert "sudo ls" in left["why"]


def test_a_task_whose_block_is_refused_is_not_handed_out_as_runnable():
    assert not_runnable(_body("cd a\nnpm publish")) == []
    (why,) = not_runnable(_body("export T=$(a)\nnpm publish"))
    assert why.startswith("s1: could go on after a failed command: `export T=$(a)`")


def test_a_saved_plan_with_a_step_that_could_go_on_is_refused(tmp_path):
    plan = Plan("p", MADE, steps=[Step("s1", "o/r#1", "touch a\ntouch b", close=False)])
    (problem,) = validate(plan)
    assert "could go on after a failed command" in problem and "set -e" in problem
    store = _store(tmp_path)
    with pytest.raises(ValueError, match="could go on"):
        rr.approve(plan, via="terminal", store=store, now=NOW)


def test_a_task_done_by_hand_is_planned_as_before(tmp_path):
    gh = FakeGh({"me/r#1": _issue("**Verify:** `test -f /no/such/done`\n\nDo it.\n")})
    (step,) = _plan(gh, tmp_path, _reviewer(["show"]))["steps"]
    assert "set -e" not in step["command"]
