"""F5 regression: Windows backslash first-token normalisation (audit 2026-12-26).

POSIX-mode ``shlex.split`` eats backslashes as escapes: the model-written
``.venv\\Scripts\\python.exe`` reached the gates as
``.venvScriptspython.exe`` and was denied as an unknown command -- the
corruption the faceoff cells hit (click-3362 CA cell denial).  The pre-Gate-1
helper converts the first token only when its slash form names an existing
file confined to the workdir; arguments, quoted tokens and escapes such as
``\\;`` are never rewritten, and the shlex mode is unchanged.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture()
def win_mode(monkeypatch: pytest.MonkeyPatch):
    """Exercise the Windows code path on any host."""
    from src.tools import _security

    monkeypatch.setattr(_security, "_IS_WINDOWS", True)


def _existing_ws(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    (ws / ".venv" / "Scripts").mkdir(parents=True)
    (ws / ".venv" / "Scripts" / "python.exe").write_bytes(b"")
    return ws


def test_backslash_existing_file_converts(win_mode, tmp_path: Path) -> None:
    from src.tools._security import normalize_windows_backslash_token

    ws = _existing_ws(tmp_path)
    out = normalize_windows_backslash_token(r".venv\Scripts\python.exe -m pytest", ws)
    assert out == ".venv/Scripts/python.exe -m pytest"


def test_missing_file_untouched(win_mode, tmp_path: Path) -> None:
    from src.tools._security import normalize_windows_backslash_token

    out = normalize_windows_backslash_token(
        r".venv\Scripts\python.exe -m pytest", tmp_path
    )
    assert out == r".venv\Scripts\python.exe -m pytest"


def test_escape_token_untouched(win_mode, tmp_path: Path) -> None:
    from src.tools._security import normalize_windows_backslash_token

    # ``\;``-style escapes never name an existing file -> fail closed.
    out = normalize_windows_backslash_token(r"foo\;bar baz", tmp_path)
    assert out == r"foo\;bar baz"


def test_quoted_first_token_untouched(win_mode, tmp_path: Path) -> None:
    from src.tools._security import normalize_windows_backslash_token

    ws = _existing_ws(tmp_path)
    out = normalize_windows_backslash_token(
        r'".venv\Scripts\python.exe" --version', ws
    )
    assert out == r'".venv\Scripts\python.exe" --version'


def test_argument_backslashes_untouched(win_mode, tmp_path: Path) -> None:
    from src.tools._security import normalize_windows_backslash_token

    ws = _existing_ws(tmp_path)
    out = normalize_windows_backslash_token(
        r".venv\Scripts\python.exe C:\some\file.py", ws
    )
    # First token converts; the argument keeps its backslashes (never rewritten).
    assert out == r".venv/Scripts/python.exe C:\some\file.py"


def test_traversal_outside_workdir_untouched(win_mode, tmp_path: Path) -> None:
    from src.tools._security import normalize_windows_backslash_token

    ws = _existing_ws(tmp_path)
    outside = tmp_path / "outside.exe"
    outside.write_bytes(b"")
    out = normalize_windows_backslash_token(r"..\outside.exe --version", ws)
    assert out == r"..\outside.exe --version"


def test_non_windows_is_noop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.tools import _security

    monkeypatch.setattr(_security, "_IS_WINDOWS", False)
    ws = _existing_ws(tmp_path)
    cmd = r".venv\Scripts\python.exe --version"
    assert _security.normalize_windows_backslash_token(cmd, ws) == cmd


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="F5 corruption is specific to Windows shlex-mode splitting",
)
def test_bash_backslash_venv_path_reaches_runner_intact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Full-chain proof: the backslash command survives Gate 1, shlex, Gate 5
    and the absolutisation step, and the runner receives the intact workspace
    interpreter."""
    from src.tools._bash_exec import bash

    ws = _existing_ws(tmp_path)
    captured: list = []

    def fake_run_sandboxed(cmd_parts, **kwargs):
        captured.append(list(cmd_parts))
        return SimpleNamespace(stdout="", stderr="", returncode=0, sandbox_enforced=False)

    monkeypatch.setattr("src.tools.sandbox.run_sandboxed", fake_run_sandboxed)
    result = bash(r".venv\Scripts\python.exe --version", workdir=str(ws))
    assert result.get("status") == "ok", result
    assert captured, "runner was not invoked (command was denied)"
    argv0 = captured[0][0]
    assert Path(argv0) == ws / ".venv" / "Scripts" / "python.exe"
