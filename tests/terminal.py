"""A pseudo-terminal of its own for a test: the child is a fresh interpreter, not a fork.

`pty.fork()` copies a process that may have other threads (pytest-xdist's, a server's),
and the copy can wait forever on a lock one of them held. Here a new Python is started in
its own session with the terminal as its controlling one, so nothing is inherited and
nothing depends on the terminal, or the background job, pytest itself runs in. Every wait
has an end: the child is killed at the deadline and the test fails, with what was shown.
"""

from __future__ import annotations

import os
import select
import signal
import subprocess
import sys
import time
from pathlib import Path

#: Seconds a child may live. Far above what a loaded machine needs.
DEADLINE = 60

_START = """
import fcntl, signal, sys, termios
sys.path[:0] = {path!r}
fcntl.ioctl(0, termios.TIOCSCTTY, 0)
# a shell's `&` and nohup leave these ignored, and a child inherits that
signal.signal(signal.SIGINT, signal.default_int_handler)
signal.signal(signal.SIGHUP, signal.SIG_DFL)
"""


class Terminal:
    """A child running Python *source* at a terminal of its own.

    ``shown`` is all the terminal showed so far. Used as a context manager, it leaves no
    child behind."""

    def __init__(self, source: str, *, deadline: float = DEADLINE):
        import pty

        self.shown = ""
        self._raw = b""
        self._end = time.monotonic() + deadline
        self._fd, theirs = pty.openpty()
        path = [str(Path(__file__).parent), str(Path(__file__).parent.parent)]
        try:
            self.process = subprocess.Popen(
                [sys.executable, "-c", _START.format(path=path) + source],
                stdin=theirs,
                stdout=theirs,
                stderr=theirs,
                start_new_session=True,
            )
        except BaseException:
            os.close(self._fd)
            raise
        finally:
            os.close(theirs)

    def __enter__(self) -> Terminal:
        return self

    def __exit__(self, *exc) -> None:
        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        os.close(self._fd)  # first: on macOS an exit can wait for its output to be read
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            if exc[0] is None:  # never hide the test's own failure
                raise

    def type(self, keys: bytes) -> None:
        os.write(self._fd, keys)

    def read(self, seconds: float) -> bool:
        """Take in what is shown for up to *seconds*; False once the terminal is closed."""
        ready, _, _ = select.select([self._fd], [], [], seconds)
        if not ready:
            return True
        try:
            data = os.read(self._fd, 4096)
        except OSError:  # Linux: every process of the terminal is gone
            return False
        self._raw += data
        self.shown = self._raw.decode(errors="replace")
        return bool(data)

    def until(self, text: str) -> str:
        """Read until *text* is shown; what was shown. Fails at the deadline."""
        while text not in self.shown:
            open_ = self.read(0.1)
            if text in self.shown:
                break
            if not open_ or time.monotonic() > self._end:
                raise AssertionError(f"never shown: {text!r}, only {self.shown!r}")
        return self.shown

    def finish(self) -> int:
        """Read to the end; the child's exit status. Fails at the deadline."""
        while self.process.poll() is None:
            if time.monotonic() > self._end:
                raise AssertionError(f"still running; it showed {self.shown!r}")
            if not self.read(0.1):
                time.sleep(0.02)
        while time.monotonic() < self._end:  # what is left; a grandchild may still print
            if not select.select([self._fd], [], [], 0)[0] or not self.read(0):
                break
        return self.process.returncode
