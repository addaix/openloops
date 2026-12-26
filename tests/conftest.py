"""Test isolation: no network, no credentials, and never the real ``~/.claude``.

The suite has to pass on a machine that has never run Claude Code, so every test that
touches a path gets a temporary one, and the environment overrides are set for the
whole session rather than per-test — a single test that forgot would otherwise write
into the developer's own digest store.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path, monkeypatch):
    """Point every openloops directory at a fresh temporary one."""
    monkeypatch.setenv("OPENLOOPS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OPENLOOPS_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("OPENLOOPS_SOURCE", "testhost")
    monkeypatch.setenv("CLAUDE_PROJECTS_DIR", str(tmp_path / "projects"))
    # The obligation reader resolves its owner list from the environment first. A
    # developer who has one set would otherwise get a different answer from CI, and
    # the failure would be an owner list nobody wrote down in the test.
    monkeypatch.delenv("OPENLOOPS_OWNERS", raising=False)
    # Same for the closer's settings: never the developer's own config file.
    monkeypatch.setenv("OPENLOOPS_CONFIG", str(tmp_path / "config" / "config.json"))
    monkeypatch.delenv("OPENLOOPS_CLOSE_OWNERS", raising=False)
    # Nor the developer's own drafts, where correspond is installed.
    monkeypatch.setenv("CORRESPOND_DATA_DIR", str(tmp_path / "correspond"))
    # Nor their ledger of asks, where acquaint is installed.
    monkeypatch.setenv("ACQUAINT_DATA_DIR", str(tmp_path / "acquaint"))
    return tmp_path


@pytest.fixture
def projects_dir(isolated_dirs):
    """An empty Claude-Code-shaped projects directory."""
    path = isolated_dirs / "projects"
    path.mkdir(parents=True, exist_ok=True)
    return path


@pytest.fixture(autouse=True)
def no_real_dependency_graph(monkeypatch):
    """The board refresh reads GitHub's dependency edges; a test never reaches GitHub.
    Unread edges are what the code must survive anyway."""
    from openloops import blockers

    monkeypatch.setattr(blockers, "blocked_edges", lambda **kw: None)


@pytest.fixture(autouse=True)
def no_real_whenthen(monkeypatch):
    """Never the real whenthen: a test that installs a job would add one to the developer's
    scheduler and take over their launchd agent. whenthen tests install a fake."""
    from openloops import whenthen_job

    monkeypatch.setattr(whenthen_job, "available", lambda: False)
    monkeypatch.setattr(whenthen_job, "runner", lambda: None)
