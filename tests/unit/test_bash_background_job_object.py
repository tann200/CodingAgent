"""SEC23-M1 regression tests: Windows Job Object confinement for background tasks.

Covers:
- the honest background-spawn receipt (AU-13: job objects confine the process
  tree but do NOT enforce FS/network isolation),
- the ``_BACKGROUND_JOBS`` registry lifetime: the job handle stays open for the
  child's lifetime and is closed — tripping ``KILL_ON_JOB_CLOSE`` and killing
  the leftover tree — plus the private TEMP dir removed when the task is reaped,
- refusal staying reserved for the no-backend case (the job-object backend,
  when available, confines instead of refusing even under enforcement).
"""

from __future__ import annotations

import platform
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.tools import _bash_exec as be
from src.tools import _sandbox_windows as sw
from src.tools import sandbox


def _cleanup_bg_registry(*pids: int) -> None:
    for pid in pids:
        be._SPAWNED_BG_PIDS.discard(pid)
        be._SPAWNED_BG_PROCS.pop(pid, None)


class TestWindowsBackgroundBranchRouting:
    """Mocked routing tests — run on every platform by faking sys.platform."""

    def test_bg_spawn_uses_job_object_backend_when_available(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake_proc = MagicMock()
        fake_proc.pid = 31337
        monkeypatch.setattr(be.sys, "platform", "win32")
        # Deterministic interpreter resolution: simulate a non-venv base
        # interpreter with python3 on PATH so the bare argv reaches the spawn
        # layer unchanged (venv resolution is covered by
        # test_bash_venv_python_resolution.py).
        monkeypatch.setattr(be.sys, "prefix", "/usr")
        monkeypatch.setattr(be.sys, "base_prefix", "/usr")
        monkeypatch.setattr(be.shutil, "which", lambda _name: "/usr/bin/python3")
        try:
            with (
                patch.object(be, "_build_background_sandbox", return_value=None),
                patch.object(sw, "windows_sandbox_available", return_value=True),
                patch.object(sw, "spawn_windows_background", return_value=fake_proc) as mock_spawn,
            ):
                res = be.bash("python3 spin.py", workdir=tmp_path, run_in_background=True)
            # The child must be tracked so check_background_task can poll/reap
            # it (checked before the finally-block cleanup).
            assert 31337 in be._SPAWNED_BG_PROCS
        finally:
            _cleanup_bg_registry(31337)

        assert res["status"] == "ok"
        # AU-13/SEC23-M1 honesty: job objects do NOT enforce FS/network.
        assert res["sandbox_enforced"] is False
        assert res["sandbox_backend"] == "windows_job_object"
        assert res["background_task_id"] == "31337"
        mock_spawn.assert_called_once()
        args, _kwargs = mock_spawn.call_args
        assert args[0] == ["python3", "spin.py"]
        assert args[2] == sandbox.get_sandbox_level()

    def test_bg_spawn_confined_even_when_enforcement_required(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # M1 consistency decision: when the job-object backend IS available the
        # spawn is confined (honest receipt), mirroring foreground
        # ``try_run_windows_sandbox`` — refusal stays reserved for the
        # no-backend case.
        fake_proc = MagicMock()
        fake_proc.pid = 31338
        monkeypatch.setattr(be.sys, "platform", "win32")
        # Deterministic interpreter resolution: simulate a non-venv base
        # interpreter with python3 on PATH so the bare argv reaches the spawn
        # layer unchanged (venv resolution is covered by
        # test_bash_venv_python_resolution.py).  Without this pin the bare
        # argv hits the REAL shutil.which() under the faked win32 platform:
        # CPython 3.12's which() routes through _win_path_needs_curdir ->
        # _winapi.NeedCurrentDirectoryForExePath, and _winapi is None on
        # Linux -> AttributeError (ubuntu CI, run 51804240837, 2026-12-25;
        # 3.11's shutil has no such code path, Windows has a real _winapi).
        # Same pin as the sibling test above; 8a1544e added _rewrite_bare_python's
        # which() call to the background path but pinned only one of the two.
        monkeypatch.setattr(be.sys, "prefix", "/usr")
        monkeypatch.setattr(be.sys, "base_prefix", "/usr")
        monkeypatch.setattr(be.shutil, "which", lambda _name: "/usr/bin/python3")
        try:
            with (
                patch.object(be, "_build_background_sandbox", return_value=None),
                patch.object(sw, "windows_sandbox_available", return_value=True),
                patch.object(sw, "spawn_windows_background", return_value=fake_proc),
                patch.object(be._sandbox, "_enforcement_required", return_value=True),
            ):
                res = be.bash("python3 spin.py", workdir=tmp_path, run_in_background=True)
        finally:
            _cleanup_bg_registry(31338)

        assert res["status"] == "ok"
        assert res["sandbox_backend"] == "windows_job_object"

    def test_release_unknown_pid_is_noop(self) -> None:
        sw.release_windows_background(999999)  # must not raise
        assert 999999 not in sw._BACKGROUND_JOBS


@pytest.mark.skipif(platform.system() != "Windows", reason="Windows-only live Job Object tests")
class TestLiveBackgroundJobObject:
    def test_live_spawn_registers_job_and_release_kills_tree(self, tmp_path: Path) -> None:
        assert sw.windows_sandbox_available() is True
        proc = sw.spawn_windows_background(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            tmp_path,
            "workspace",
            scrub_env_fn=sandbox._scrub_sandbox_env,
        )
        pid = proc.pid
        try:
            assert pid in sw._BACKGROUND_JOBS
            _job, _kernel32, private_tmp = sw._BACKGROUND_JOBS[pid]
            assert private_tmp.exists()
            assert "codingagent-sandbox-tmp-" in private_tmp.name
            # The job handle must stay open while the child lives: closing it
            # early would trip KILL_ON_JOB_CLOSE and kill the child at once.
            assert proc.poll() is None

            sw.release_windows_background(pid)

            # Release closed the handle → KILL_ON_JOB_CLOSE killed the sleeping
            # child (the audit's "grandchildren survive" gap); wait() returning
            # without timing out proves the child died well before its 30s sleep.
            assert pid not in sw._BACKGROUND_JOBS
            proc.wait(timeout=15)
            # ... and removed the private TEMP dir.
            assert not private_tmp.exists()
        finally:
            if pid in sw._BACKGROUND_JOBS:
                sw.release_windows_background(pid)
            try:
                proc.kill()
            except Exception:
                pass
            _cleanup_bg_registry(pid)

    def test_live_bash_bg_spawn_reports_job_object_and_reaps(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        assert sw.windows_sandbox_available() is True
        script = tmp_path / "spin.py"
        script.write_text("import time; time.sleep(3)\n", encoding="utf-8")
        # Isolate the M1 branch: no bwrap/SBPL/WSL wrapper applies.
        monkeypatch.setattr(be, "_build_background_sandbox", lambda parts, cwd: None)
        # shlex (posix mode) eats unquoted backslashes on Windows, so quote the
        # script path — otherwise the child receives a mangled path and dies
        # instantly (pre-existing parsing quirk, out of M1 scope).  Use the
        # allow-listed bare ``python``: spawn_windows_background prepends the
        # interpreter's own directory to PATH, so it resolves deterministically
        # (the command allow-list rejects absolute-path executables).
        res = be.bash(f'python "{script}"', workdir=tmp_path, run_in_background=True)
        pid: int | None = None
        try:
            assert res["status"] == "ok"
            assert res["sandbox_backend"] == "windows_job_object"
            assert res["sandbox_enforced"] is False
            pid = int(res["background_task_id"])
            assert pid in be._SPAWNED_BG_PIDS
            assert pid in sw._BACKGROUND_JOBS
            private_tmp = sw._BACKGROUND_JOBS[pid][2]
            assert private_tmp.exists()

            # While running: polling must NOT release the job handle (the
            # handle has to stay open or the child dies immediately).
            chk = be.check_background_task(str(pid), workdir=tmp_path)
            assert chk["status"] == "ok"
            assert chk["running"] is True
            assert pid in sw._BACKGROUND_JOBS

            # Wait for the child to finish, then let the reap path release it.
            deadline = time.time() + 20
            while time.time() < deadline:
                chk = be.check_background_task(str(pid), workdir=tmp_path)
                if chk.get("running") is False:
                    break
                time.sleep(0.25)
            assert chk["status"] == "ok"
            assert chk["running"] is False
            # Reap released the job object and removed the private TEMP dir.
            assert pid not in be._SPAWNED_BG_PIDS
            assert pid not in sw._BACKGROUND_JOBS
            assert not private_tmp.exists()
        finally:
            if pid is not None:
                if pid in sw._BACKGROUND_JOBS:
                    sw.release_windows_background(pid)
                _cleanup_bg_registry(pid)
