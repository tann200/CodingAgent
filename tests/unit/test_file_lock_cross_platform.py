"""Regression coverage for cross-platform FileLock semantics.

Windows-specific traps these guard against:
- ``os.kill(pid, 0)`` raises EINVAL (not ESRCH) for a dead pid, so a
  liveness check that only handles ESRCH never reclaims stale locks.
- ``os.kill(pid, 0)`` keeps succeeding after the process has exited, while
  the process object still exists (a handle held by the parent or by
  antivirus, or a pid not yet reused); only the exit code says it is done.
- ``os.unlink`` on a file another process has open raises WinError 32
  (PermissionError); a release path that does not retry leaks the lock
  file and deadlocks every later acquisition.
"""

from __future__ import annotations

import errno
import os

import pytest

import src.tools.file_lock as file_lock
from src.tools.file_lock import FileLock, _process_alive, get_lock_metrics, reset_lock_metrics


def test_process_alive_live_pid() -> None:
    assert _process_alive(os.getpid()) is True


@pytest.mark.parametrize(
    "err",
    [errno.ESRCH, errno.EINVAL],
    ids=["posix-esrch", "windows-einval"],
)
def test_process_alive_dead_pid(err: int, monkeypatch: pytest.MonkeyPatch) -> None:
    # POSIX reports ESRCH for a dead pid; Windows reports EINVAL. Both mean
    # dead. The old code only handled ESRCH, so Windows stale locks were
    # never reclaimed.
    def raise_err(pid, sig):
        raise OSError(err, "no such process")

    monkeypatch.setattr(file_lock.os, "kill", raise_err)
    assert _process_alive(12345) is False


@pytest.mark.parametrize("err", [errno.EPERM, errno.EACCES], ids=["eperm", "eacces"])
def test_process_alive_permission_means_alive(
    err: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The process exists but cannot be signalled by us: conservatively alive,
    # never reclaim.
    def raise_err(pid, sig):
        raise OSError(err, "permission denied")

    monkeypatch.setattr(file_lock.os, "kill", raise_err)
    assert _process_alive(12345) is True


def test_a_child_that_died_is_not_alive() -> None:
    # FE30-7 on Windows: os.kill(pid, 0) keeps succeeding while the process
    # object still exists — a handle held by the parent, or a pid not yet
    # reused — after the process has exited.  Without the exit-code check a
    # killed run is never taken up at the next start, and a stale lock is
    # never reclaimed.  The check runs while the parent's handle is still
    # open, so the process object is surely there and only the exit code
    # can say the child is done.
    import subprocess
    import sys

    proc = subprocess.Popen([sys.executable, "-c", "import os; os._exit(9)"])
    pid = proc.pid
    proc.wait()
    assert _process_alive(pid) is False


def test_a_child_that_still_runs_is_alive() -> None:
    import subprocess
    import sys
    import time

    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        time.sleep(0.2)
        assert _process_alive(proc.pid) is True
    finally:
        proc.kill()
        proc.wait()


def test_unlink_retries_on_sharing_violation(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reset_lock_metrics()
    lockp = tmp_path / "repo" / ".codingAgent" / ".todo.lock"

    real_unlink = os.unlink
    calls = {"n": 0}

    def flaky_unlink(path):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise PermissionError(errno.EACCES, "WinError 32 sharing violation")
        return real_unlink(path)

    monkeypatch.setattr(file_lock.os, "unlink", flaky_unlink)

    lock = FileLock(lockp, timeout=2.0)
    lock._fcntl = None  # force the O_EXCL fallback path
    with lock:
        assert lockp.exists()

    # Release retried past the two sharing violations and removed the file.
    assert not lockp.exists()
    assert calls["n"] == 3
    assert get_lock_metrics()["unlink_race_retries"] >= 2
