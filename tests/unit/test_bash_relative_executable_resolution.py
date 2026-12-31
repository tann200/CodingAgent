"""FA26-1 regression: bash() must hand the runner an ABSOLUTE workspace
interpreter when the process cwd differs (audit 2026-12-26).

Windows ``CreateProcess`` resolves a relative executable against the PARENT
process's directory, not the spawn ``cwd=`` argument.  The bench starts
CodingAgent with cwd=REPO_ROOT (which has its own ``.venv``), so a relative
``.venv/Scripts/python.exe`` validated by Gate 5 against the WORKSPACE
actually executed CodingAgent's interpreter -- measured in all four faceoff
CA cells (the agents spent 12-19 of ~36 turns on the wrong interpreter, and
the CA-vs-OC comparison was confounded).  The fix absolutises argv[0]
lexically against the workdir after every gate and before both spawn paths
(``absolute_workdir_executable`` in ``src/tools/_security.py``).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


class _FakeResult:
    stdout = ""
    stderr = ""
    returncode = 0
    sandbox_enforced = False


def _capture_runner(monkeypatch: pytest.MonkeyPatch, captured: list) -> None:
    def fake_run_sandboxed(cmd_parts, **kwargs):
        captured.append(list(cmd_parts))
        return _FakeResult()

    monkeypatch.setattr("src.tools.sandbox.run_sandboxed", fake_run_sandboxed)


def _make_venv_marker(root: Path) -> Path:
    """Create root/.venv/Scripts/python.exe (dummy) and return its path."""
    scripts = root / ".venv" / "Scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    py = scripts / "python.exe"
    py.write_bytes(b"")
    return py


def test_argv0_is_absolutised_against_workdir_not_process_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.tools._bash_exec import bash

    workspace = tmp_path / "workspace"
    parent_cwd = tmp_path / "parent_cwd"
    _make_venv_marker(workspace)
    _make_venv_marker(parent_cwd)  # the decoy the quirk would have executed
    monkeypatch.chdir(parent_cwd)
    captured: list = []
    _capture_runner(monkeypatch, captured)

    result = bash(".venv/Scripts/python.exe --version", workdir=str(workspace))

    assert result.get("status") == "ok", result
    assert captured, "runner was not invoked"
    argv0 = captured[0][0]
    assert os.path.isabs(argv0), f"argv[0] must be absolute, got {argv0!r}"
    assert Path(argv0) == workspace / ".venv" / "Scripts" / "python.exe"
    assert "parent_cwd" not in argv0


def test_background_spawn_receives_absolute_workspace_executable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The background spawn path must see the same absolutised argv[0].

    Mirrors the routing pattern of test_bash_background_job_object.py: the
    Windows job-object branch is faked on every platform via sys.platform,
    and the spawn layer is mocked so no process is started.
    """
    from src.tools import _bash_exec as be
    from src.tools import _sandbox_windows as sw

    workspace = tmp_path / "workspace"
    parent_cwd = tmp_path / "parent_cwd"
    _make_venv_marker(workspace)
    _make_venv_marker(parent_cwd)
    monkeypatch.chdir(parent_cwd)
    monkeypatch.setattr(be.sys, "platform", "win32")
    fake_proc = MagicMock()
    fake_proc.pid = 424242
    try:
        with (
            patch.object(be, "_build_background_sandbox", return_value=None),
            patch.object(sw, "windows_sandbox_available", return_value=True),
            patch.object(
                sw, "spawn_windows_background", return_value=fake_proc
            ) as mock_spawn,
        ):
            result = be.bash(
                ".venv/Scripts/python.exe --version",
                workdir=str(workspace),
                run_in_background=True,
            )
        assert result.get("status") == "ok", result
        mock_spawn.assert_called_once()
        argv0 = mock_spawn.call_args.args[0][0]
        assert os.path.isabs(argv0), f"argv[0] must be absolute, got {argv0!r}"
        assert Path(argv0) == workspace / ".venv" / "Scripts" / "python.exe"
        assert "parent_cwd" not in argv0
    finally:
        be._SPAWNED_BG_PIDS.discard(fake_proc.pid)
        be._SPAWNED_BG_PROCS.pop(fake_proc.pid, None)


def test_absolute_workdir_executable_passes_bare_and_absolute_through() -> None:
    from src.tools._security import absolute_workdir_executable

    wd = Path("C:\\ws") if sys.platform == "win32" else Path("/ws")
    assert absolute_workdir_executable(["python", "-x"], wd) == ["python", "-x"]
    abs_name = (
        "C:\\Windows\\System32\\cmd.exe" if sys.platform == "win32" else "/bin/sh"
    )
    parts = [abs_name, "-c"]
    assert absolute_workdir_executable(parts, wd) == parts
    assert absolute_workdir_executable([], wd) == []


def test_root_relative_posix_path_is_not_joined_on_windows() -> None:
    """The sandbox-enforced branch produces ``/bin/sh`` argv[0].

    On Windows ``os.path.isabs("/bin/sh")`` is False (no drive letter), so a
    bare isabs check would join it with the workdir and corrupt it into
    ``C:\\bin\\sh`` (empirically verified 2026-12-26; this is the deviation
    from the audit card's helper, which was prototyped on Linux only).
    The root/drive guard keeps every already-rooted path untouched.
    """
    from src.tools._security import absolute_workdir_executable

    parts = ["/bin/sh", "-c", "echo hi"]
    wd = Path("C:\\ws") if sys.platform == "win32" else Path("/ws")
    assert absolute_workdir_executable(parts, wd) == parts


def test_absolute_workdir_executable_joins_relative_lexically() -> None:
    from src.tools._security import absolute_workdir_executable

    wd = Path("C:\\ws") if sys.platform == "win32" else Path("/ws")
    out = absolute_workdir_executable(
        [".venv/Scripts/python.exe", "-m", "pytest"], wd
    )
    # Lexical join only: no symlink resolution (a venv trampoline must stay
    # a trampoline); abspath/normpath are purely lexical too.
    expected = os.path.abspath(os.path.join(str(wd), ".venv/Scripts/python.exe"))
    assert out[0] == expected
    assert out[1:] == ["-m", "pytest"]


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="CreateProcess relative-executable resolution is a Windows quirk",
)
def test_real_spawn_relative_resolves_against_parent_cwd_absolute_does_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real-spawn proof of the quirk and of the fix contract (FA26-1).

    Two sibling roots each carry a COPY of this venv's trampoline plus a
    ``pyvenv.cfg`` pointing at the base interpreter.  With the process cwd
    at ``pa_root`` and Popen cwd at ``ws_root``, a RELATIVE
    ``.venv/Scripts/python.exe`` executes the PARENT-side copy (CreateProcess
    resolves against the parent cwd), while the ABSOLUTE workspace path --
    what the fix now hands the runner -- executes the workspace copy.
    """
    base = getattr(sys, "_base_executable", None)
    if not base or not Path(base).is_file():
        pytest.skip("no relocated base executable available")
    tramp = Path(sys.executable)
    roots = {}
    for name in ("ws", "pa"):
        root = tmp_path / name
        scripts = root / ".venv" / "Scripts"
        scripts.mkdir(parents=True)
        shutil.copy(tramp, scripts / "python.exe")
        (root / ".venv" / "pyvenv.cfg").write_text(
            f"home = {Path(base).parent}\n"
            "include-system-site-packages = false\n",
            encoding="utf-8",
        )
        roots[name] = root
    ws_root, pa_root = roots["ws"], roots["pa"]

    # N4: the app's SEC-4 rule (NoDefaultCurrentDirectoryInExePath, set by
    # main() with a bare os.environ write and never restored) changes the
    # very rule this test proves: with it set, Windows stops looking in the
    # current folder and the relative spawn fails with WinError 2.  A test
    # that called main() earlier on this worker leaked it into os.environ.
    # The test establishes its own premise.
    from src.tools.windows_programs import ONLY_FROM_PATH

    monkeypatch.delenv(ONLY_FROM_PATH, raising=False)

    monkeypatch.chdir(pa_root)
    code = "import sys;print(sys.executable)"
    rel = subprocess.run(
        [".venv/Scripts/python.exe", "-c", code],
        cwd=str(ws_root),
        capture_output=True,
        text=True,
    )
    assert rel.returncode == 0, rel.stderr
    assert Path(rel.stdout.strip()) == pa_root / ".venv" / "Scripts" / "python.exe", (
        "the quirk must execute the parent-side copy"
    )

    fix = subprocess.run(
        [str(ws_root / ".venv" / "Scripts" / "python.exe"), "-c", code],
        cwd=str(ws_root),
        capture_output=True,
        text=True,
    )
    assert fix.returncode == 0, fix.stderr
    assert Path(fix.stdout.strip()) == ws_root / ".venv" / "Scripts" / "python.exe"
