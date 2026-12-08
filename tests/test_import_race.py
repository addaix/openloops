"""Two threads importing openloops at once must both get it whole (_equerry#34).

The package's ``__init__`` used to import ``openloops.tools``, which imports the package's
own submodules. A thread importing ``openloops.tools`` (as crowsnest does) while another
imported ``openloops.obligations`` deadlocked on the module locks, and CPython broke the
deadlock by handing one of them a half-built module: ``cannot import name 'ls'``.
"""

from __future__ import annotations

import subprocess
import sys
import textwrap

RACE = textwrap.dedent(
    """
    import threading
    barrier, errors = threading.Barrier(3), []

    def load(statement):
        barrier.wait()
        try:
            exec(statement, {})
        except Exception as exc:
            errors.append(repr(exc))

    statements = ("from openloops.tools import show", "from openloops.obligations import owed",
                  "import openloops")
    threads = [threading.Thread(target=load, args=(s,)) for s in statements]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    from openloops import ls, show, status
    print(errors or "ok")
    """
)


# The deadlock made certain (#93): the package's own loading is slowed after its import
# lock is taken and before it is in sys.modules, so a thread importing a submodule
# directly always takes that submodule's lock first and then waits for the package.
DETERMINISTIC = textwrap.dedent(
    """
    import sys, threading, time
    from importlib.machinery import PathFinder

    class SlowLoader:
        def __init__(self, inner):
            self.inner = inner
        def create_module(self, spec):
            time.sleep(0.3)
            return None
        def exec_module(self, module):
            self.inner.exec_module(module)

    class Slow:
        def find_spec(self, name, path=None, target=None):
            if name != "openloops":
                return None
            spec = PathFinder.find_spec(name, path)
            spec.loader = SlowLoader(spec.loader)
            return spec

    sys.meta_path.insert(0, Slow())
    errors = []

    def load(statement, delay):
        time.sleep(delay)
        try:
            exec(statement, {})
        except Exception as exc:
            errors.append(repr(exc))

    threads = [threading.Thread(target=load, args=a) for a in (
        ("import openloops; openloops.owed", 0),
        ("from openloops.obligations import owed", 0.1),
        ("from openloops.tools import show", 0.15),
    )]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    print(errors or "ok")
    """
)


def test_a_direct_submodule_import_during_the_package_import_does_not_deadlock():
    out = subprocess.run(
        [sys.executable, "-c", DETERMINISTIC],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert out.returncode == 0 and out.stdout.strip() == "ok", out.stdout + out.stderr


def test_concurrent_imports_in_a_fresh_interpreter_all_succeed():
    for _ in range(
        3
    ):  # the race was deterministic, but a fresh process each time is cheap
        out = subprocess.run(
            [sys.executable, "-c", RACE], capture_output=True, text=True, timeout=60
        )
        assert out.returncode == 0 and out.stdout.strip() == "ok", (
            out.stdout + out.stderr
        )
