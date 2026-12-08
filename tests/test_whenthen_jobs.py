"""The periodic jobs as whenthen jobs: one job per installer, the launchd agent taken over,
secrets in a private file, status and uninstall reading the job. A fake whenthen and a
fake launchd: nothing here touches the real scheduler."""

from __future__ import annotations

import json
import stat
import sys

import pytest

from openloops import job, whenthen_job as wt


class FakeWhenthen:
    def __init__(self, *, fail_add=False):
        self.calls, self.fail_add, self.jobs = [], fail_add, {}

    def __call__(self, *args):
        self.calls.append(args)
        verb = args[0]
        if verb == "add" and "--dry-run" in args:
            return 0, {"echo": f"{args[1]}: runs x"}
        if verb == "add":
            if self.fail_add:
                return 1, "boom"
            self.jobs[args[1]] = args
            return 0, {"echo": f"{args[1]}: runs x"}
        if verb == "show":
            if args[1] not in self.jobs:
                return 1, "no such job"
            return 0, {
                "state": "active",
                "when": "every 1m",
                "next": "n",
                "last": "ok",
                "job": {"task": {"argv": ["/no/such/python", "-m", "x"]}},
            }
        if verb == "rm":
            self.jobs.pop(args[1], None)
        if verb == "run":
            return 0, {"status": "ok"}
        return 0, {}

    def adds(self):
        return [c for c in self.calls if c[0] == "add" and "--dry-run" not in c]


@pytest.fixture
def fake(monkeypatch, tmp_path):
    f = FakeWhenthen()
    monkeypatch.setattr(wt, "whenthen", f)
    monkeypatch.setattr(wt, "available", lambda: True)
    removed, restored = [], []
    monkeypatch.setattr(job, "_remove_launchd", removed.append)
    monkeypatch.setattr(job, "_restore_launchd", restored.append)
    monkeypatch.setattr(job, "JOB_ENV_FILE", tmp_path / "job.env")
    f.removed, f.restored = removed, restored
    return f


def _flag(call, name):
    return call[call.index(name) + 1]


def test_job_name_and_interval_flags():
    assert wt.job_name("openloops.board-receiver") == "openloops-board-receiver"
    assert [wt.every_flag(s) for s in (60, 900, 3600, 21600, 90)] == [
        "1m",
        "15m",
        "1h",
        "6h",
        "90s",
    ]


def test_every_intent_file_is_valid():
    keys = {json.loads(p.read_text())["key"] for p in wt.INTENTS_DIR.glob("*.json")}
    assert keys == {
        "openloops-sync",
        "openloops-remind-tick",
        "openloops-pile-nudge",
        "openloops-blocking-nudge",
        "openloops-board-refresh",
        "openloops-board-receiver",
    }


@pytest.mark.parametrize(
    "install, label, every",
    [
        (lambda **k: job.install(**k), "openloops.sync", "15m"),
        (lambda **k: job.install_remind(**k), "openloops.remind-tick", "1h"),
        (
            lambda **k: job.install_pile_nudge(stale_days=3, **k),
            "openloops.pile-nudge",
            "6h",
        ),
        (
            lambda **k: job.install_blocking_nudge(at="08:30", **k),
            "openloops.blocking-nudge",
            "6h",
        ),
    ],
)
def test_each_simple_job_is_one_whenthen_job_and_the_agent_is_removed(
    fake, install, label, every
):
    result = install(source="s", quote="q")
    (add,) = fake.adds()
    assert add[1] == wt.job_name(label) and _flag(add, "--every") == every
    assert _flag(add, "--source") == "s" and _flag(add, "--quote") == "q"
    assert fake.removed == [label] and result["scheduler"] == "whenthen"


def test_a_secret_goes_in_a_private_file_not_on_the_command_line(
    fake, monkeypatch, tmp_path
):
    monkeypatch.setenv("NTFY_TOPIC", "a-secret-topic")
    job.install_remind()
    (add,) = fake.adds()
    assert "a-secret-topic" not in " ".join(add)
    env_file = tmp_path / "job.env"
    assert _flag(add, "--env-file") == str(env_file)
    assert env_file.read_text() == "NTFY_TOPIC=a-secret-topic\n"
    if sys.platform != "win32":  # Windows has no owner-only mode bits
        assert stat.S_IMODE(env_file.stat().st_mode) == 0o600


def test_a_failed_add_puts_the_agent_back(fake):
    fake.fail_add = True
    with pytest.raises(RuntimeError):
        job.install_remind()
    assert fake.restored


def test_a_dry_run_changes_nothing(fake):
    result = job.install(dry_run=True)
    assert result["dry_run"] == "true" and not fake.adds() and not fake.removed


@pytest.mark.skipif(
    sys.platform == "win32", reason="the receiver's env file must be mode 600"
)
def test_the_receiver_runs_in_its_folder_with_its_limits(fake, tmp_path):
    work = tmp_path / "work"
    (work / "board").mkdir(parents=True)
    (work / "board" / "tasks.json").write_text("[]")
    env = tmp_path / "board.env"
    env.write_text("BOARD_ORIGIN=x\n")
    env.chmod(0o600)
    job.install_receiver(work, claude="/bin/echo", env_file=env, max_budget_usd=2.0)
    (add,) = fake.adds()
    assert add[1] == "openloops-board-receiver" and _flag(add, "--cwd") == str(
        work.resolve()
    )
    params = [
        a for a in add if a.startswith(("env_file=", "claude=", "budget=", "model="))
    ]
    assert (
        f"env_file={env}" in params
        and "budget=2.0" in params
        and "model=sonnet" in params
    )


def test_the_refresh_job_runs_in_the_board_folder(fake, tmp_path):
    job.install_refresh(tmp_path)
    (add,) = fake.adds()
    assert (
        _flag(add, "--cwd") == str(tmp_path.resolve())
        and f"work={tmp_path.resolve()}" in add
    )


def test_status_reads_the_job(fake):
    job.install_remind()
    info = job.job_status(label=job.REMIND_LABEL)
    assert info["scheduled_by"] == "whenthen" and info["installed"] and info["loaded"]
    assert info["pinned_missing"] == ["/no/such/python"]


def test_uninstall_removes_the_whenthen_job(fake, monkeypatch):
    job.install_remind()
    monkeypatch.setattr(job.sys, "platform", "linux")
    assert job.uninstall(label=job.REMIND_LABEL)["removed"] == "true"
    assert not fake.jobs


def test_without_whenthen_the_installers_behave_as_before(monkeypatch):
    monkeypatch.setattr(wt, "available", lambda: False)
    result = job.install_remind(dry_run=True)
    assert "xml" in result and "scheduler" not in result


def test_the_receiver_tick_builds_the_packaged_session_command():
    from openloops.receiver_tick import session_command

    command = session_command(
        [
            "--session",
            "--claude",
            "/x/claude",
            "--model",
            "opus",
            "--max-budget-usd",
            "3",
        ]
    )
    assert command[:2] == ["/x/claude", "-p"] and "receiver.md" in command[2]
    assert command[command.index("--model") + 1] == "opus"
    assert command[-1] == "3"


def test_the_blocking_nudge_job_runs_the_nudge_at_its_time():
    spec = job.blocking_nudge_job_spec(at="07:15")
    assert spec["program_args"][-3:] == ["blocking-nudge", "--at", "07:15"]
    assert spec["label"] == "openloops.blocking-nudge" and spec["interval"] == 21600
    with pytest.raises(ValueError):
        job.blocking_nudge_job_spec(at="7pm")
