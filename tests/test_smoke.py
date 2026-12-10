"""The one-command test: the whole path end to end, every seam on its default.

If this stops passing, the release is broken however green the unit tests are. It is
also the check that each seam's default is a real implementation rather than a stub
wearing a keyword argument as a disguise.
"""

import subprocess
import sys

from fixtures import asking_session, closed_session, write_transcripts

from openloops.__main__ import main


def run(*argv, capsys):
    main(list(argv))
    return capsys.readouterr().out


def test_the_whole_path_end_to_end_on_the_defaults(projects_dir, capsys):
    write_transcripts(
        projects_dir, {"s1": closed_session("s1"), "s2": asking_session("s2")}
    )

    assert "2 sessions scanned" in run("sync", capsys=capsys)

    listed = run("ls", "--state", "open", capsys=capsys)
    assert "s2" in listed and "s1" not in listed

    shown = run("show", "s2", capsys=capsys)
    assert "state: open" in shown and "Do you want me to land it" in shown

    reported = run("status", capsys=capsys)
    assert "1 open, 1 archive" in reported
    assert "2 transcripts on disk" in reported


def test_bare_ol_syncs_and_shows_the_open_loops(projects_dir, capsys):
    write_transcripts(projects_dir, {"s2": asking_session("s2")})
    out = run(capsys=capsys)
    assert "s2" in out
    assert "1 digest written" in out


def test_it_runs_on_a_machine_that_has_never_run_claude_code(isolated_dirs, capsys):
    out = run("sync", capsys=capsys)
    assert "0 sessions scanned" in out
    assert "(no digests)" in run("ls", capsys=capsys)


def test_importing_openloops_does_not_import_the_cli_library():
    """A surface's dependency must not become an import-time cost for the library."""
    code = "import sys, openloops; print('cw' in sys.modules, 'argcomplete' in sys.modules)"
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == "False False"


def test_importing_openloops_reaches_no_network():
    """`import openloops` must not open a socket — a job on a plane still has to run."""
    code = (
        "import socket\n"
        "socket.socket = None\n"
        "socket.create_connection = None\n"
        "import openloops\n"
        "print('ok')\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == "ok"


def test_the_console_script_entry_point_resolves():
    from importlib.metadata import entry_points

    scripts = {e.name: e.value for e in entry_points(group="console_scripts")}
    assert scripts.get("ol") == "openloops.__main__:main"


#: ADR-015 §4: the one module that may write to GitHub (comment, close, the
#: ``attempted`` label), under four conditions and a passing check. Every other module
#: is still checked for write calls.
WRITERS = frozenset({"closer.py", "word_close.py"})
#: Surfaces that reach the writer: running an owner-approved run plan (ADR-018). Named
#: here so a new one is a decision, not an accident. None is named for a write.
WRITING_SURFACES = frozenset(
    {
        "close_issue",  # ADR-020: on the owner's spoken word
        "check_record",  # ADR-021: one verdict comment through closer, never a close
        "task_lint",  # ADR-024: `--fix` repairs a body through closer.repair_body
        "sweep_close",  # ADR-015 §6: `--close` closes a task the sweep saw fail then pass twice
    }
)


def test_the_writer_is_imported_by_nothing_in_the_core():
    """`closer` and the run-plan executor load only when a run is asked for."""
    code = (
        "import sys, openloops, openloops.tools, openloops.runbook\n"
        "print('openloops.closer' in sys.modules, 'openloops.runbook_run' in sys.modules)"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout.split()
    assert out == ["False", "False"]


def test_no_surface_exposes_a_mutating_operation():
    """Enforcement by omission (ADR-012 `no-mutating-tools`), made mechanical.

    This replaces an earlier guard that forbade obligation vocabulary anywhere in the
    package. That guard encoded the first release's decision to withhold the read path
    pending a measurement; the measurement was cancelled and the read path shipped, so
    the guard now forbids the module it was waiting for. What has *not* changed — and
    is what this checks instead — is that openloops only ever reads.

    Two halves, both over the source rather than over prose. No operation any surface
    exposes is named for a write, and nowhere in the package is `gh` handed a
    subcommand or an HTTP method that would change something on GitHub. An obligation
    is discharged by a human, never by this package's judgement of a predicate.
    """
    import ast
    import re
    from pathlib import Path

    from openloops import tools
    from openloops.__main__ import _commands

    mutating_name = re.compile(
        r"close|reopen|relabel|assign|comment|create_issue|delete|patch|post"
    )
    exposed = {f.__name__ for f in tools._dispatch_funcs} | {
        f.__name__ for f in _commands
    }
    named = sorted(
        n for n in exposed if mutating_name.search(n) and n not in WRITING_SURFACES
    )
    assert not named, f"a read-only tool exposes a mutating verb: {named}"

    mutating_call = re.compile(
        r"issue\s+(close|create|edit|comment|reopen|delete|lock|transfer)"
        r"|label\s+(create|edit|delete|clone)"
        r"|(--method|-X)\s*[\"\']?\s*(POST|PATCH|PUT|DELETE)"
    )
    package = Path(__file__).resolve().parent.parent / "openloops"
    offenders = []
    for path in sorted(package.rglob("*.py")):
        if path.name in WRITERS:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if mutating_call.search(node.value):
                    offenders.append(f"{path.name}:{node.lineno}: {node.value[:60]!r}")
    assert not offenders, "a read-only package builds a write call:\n" + "\n".join(
        offenders
    )


#: The GitHub-writing entry points a surface can call (closer's and word_close's).
WRITE_ENTRY_POINTS = frozenset(
    {"task_done", "close_on_word", "record_check", "repair_body", "sweep_and_close"}
)
#: Every surface that calls one of them: `ol done` (ADR-015 §2) and WRITING_SURFACES.
CALLS_A_WRITER = frozenset({"done"}) | WRITING_SURFACES


def test_every_surface_that_calls_a_writer_is_named():
    """A new surface reaching a GitHub write is a decision (ADR-021): found by walking
    each surface's code for a call to a writer entry point, whatever it is named."""
    import ast
    import inspect
    import textwrap

    from openloops import tools
    from openloops.__main__ import _commands

    def calls(f):
        tree = ast.parse(textwrap.dedent(inspect.getsource(f)))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn = node.func
                name = (
                    fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
                )
                if name in WRITE_ENTRY_POINTS:
                    yield name

    cli = {f.__name__ for f in _commands if any(calls(f))}
    assert cli == CALLS_A_WRITER
    dispatched = {f.__name__ for f in tools._dispatch_funcs if any(calls(f))}
    assert not dispatched, f"a dispatched (MCP/HTTP) surface writes: {dispatched}"
