"""FA26-2 regression: verification must speak the PROJECT's interpreter.

Audit 2026-12-26: ``_resolve_pytest_command_and_env`` always returned
``sys.executable -m pytest`` whenever CodingAgent had pytest, so project
tests ran in CA's environment on every OS -- false failures (440's scratch
test crashed inside CA's own ``pytest_asyncio``) and possible false passes
(a ``src/``-layout project's installed copy tested instead of the edit).
The turn-1 bootstrap summary looked only for ``.venv/bin/python`` and told
Windows models to use bare ``python``, which mapped to CA's interpreter.

Fix: one shared resolver (``src/core/context/workspace_interpreter.py``)
used for verification, bare ``python`` in ``bash()`` and the bootstrap
text.  Order per the task card: workspace venv (both layouts, confined by
``is_workspace_venv_python``), then ``sys.executable``.  A workspace venv
is repository-controlled code: it is used only when the workspace is
trusted (``deferred_init.is_trusted``), and a trusted venv without pytest
yields ``skipped`` -- never a silent fallback.  The interpreter used is
recorded in the ``run_tests`` result.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


def _make_venv(root: Path, layout: str, with_pytest: bool) -> Path:
    """Create root/.venv with the given layout; return the interpreter path.

    ``layout`` is ``"windows"`` (Scripts/python.exe + Lib/site-packages) or
    ``"posix"`` (bin/python + lib/python3.12/site-packages).  Both layouts
    are exercised on every host: the resolver is layout-driven, not
    platform-driven.
    """
    if layout == "windows":
        py = root / ".venv" / "Scripts" / "python.exe"
        sp = root / ".venv" / "Lib" / "site-packages"
    else:
        py = root / ".venv" / "bin" / "python"
        sp = root / ".venv" / "lib" / "python3.12" / "site-packages"
    py.parent.mkdir(parents=True, exist_ok=True)
    py.write_bytes(b"")
    (root / ".venv" / "pyvenv.cfg").write_text("home = C:\\fake\n", encoding="utf-8")
    if with_pytest:
        sp.mkdir(parents=True, exist_ok=True)
        (sp / "pytest").mkdir()
        (sp / "pytest" / "__init__.py").write_bytes(b"")
    return py


@pytest.fixture()
def trusted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "src.core.orchestration.deferred_init.is_trusted", lambda *a, **k: True
    )


@pytest.fixture()
def untrusted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "src.core.orchestration.deferred_init.is_trusted", lambda *a, **k: False
    )


# --------------------------------------------------------------------------
# The shared resolver
# --------------------------------------------------------------------------


def test_finds_windows_layout(trusted: None, tmp_path: Path) -> None:
    from src.core.context.workspace_interpreter import (
        find_workspace_venv_python,
        workspace_venv_python_abs,
    )

    ws = tmp_path / "ws"
    ws.mkdir()
    _make_venv(ws, "windows", with_pytest=True)

    assert find_workspace_venv_python(ws) == ".venv/Scripts/python.exe"
    abs_py = workspace_venv_python_abs(ws)
    assert abs_py is not None
    assert os.path.isabs(abs_py)
    assert abs_py == os.path.abspath(
        os.path.join(str(ws), ".venv", "Scripts", "python.exe")
    )


def test_finds_posix_layout(trusted: None, tmp_path: Path) -> None:
    from src.core.context.workspace_interpreter import find_workspace_venv_python

    ws = tmp_path / "ws"
    ws.mkdir()
    _make_venv(ws, "posix", with_pytest=True)

    assert find_workspace_venv_python(ws) == ".venv/bin/python"


def test_no_venv_is_host(trusted: None, tmp_path: Path) -> None:
    from src.core.context.workspace_interpreter import resolve_test_interpreter

    ws = tmp_path / "ws"
    ws.mkdir()

    interp, source = resolve_test_interpreter(ws)
    assert source == "host"
    assert interp == sys.executable


def test_untrusted_workspace_never_uses_venv(
    untrusted: None, tmp_path: Path
) -> None:
    """A workspace venv is repository-controlled code: trusted only."""
    from src.core.context.workspace_interpreter import (
        find_workspace_venv_python,
        resolve_test_interpreter,
    )

    ws = tmp_path / "ws"
    ws.mkdir()
    _make_venv(ws, "windows", with_pytest=True)

    assert find_workspace_venv_python(ws) is None
    interp, source = resolve_test_interpreter(ws)
    assert source == "host"
    assert interp == sys.executable


def test_venv_without_pytest_is_not_a_silent_fallback(
    trusted: None, tmp_path: Path
) -> None:
    from src.core.context.workspace_interpreter import resolve_test_interpreter

    ws = tmp_path / "ws"
    ws.mkdir()
    _make_venv(ws, "windows", with_pytest=False)

    interp, source = resolve_test_interpreter(ws)
    assert source == "venv_without_pytest"
    assert interp is None


def test_pytest_probe_sees_dist_info_naming(trusted: None, tmp_path: Path) -> None:
    from src.core.context.workspace_interpreter import workspace_venv_has_pytest

    ws = tmp_path / "ws"
    ws.mkdir()
    _make_venv(ws, "windows", with_pytest=False)
    sp = ws / ".venv" / "Lib" / "site-packages"
    sp.mkdir(parents=True)
    (sp / "pytest-9.0.3.dist-info").mkdir()

    assert workspace_venv_has_pytest(ws, ".venv/Scripts/python.exe") is True


def test_symlink_escape_is_rejected(trusted: None, tmp_path: Path) -> None:
    """``.venv`` linked outside the workdir must not be accepted.

    ``is_workspace_venv_python`` resolves symlinks before the confinement
    check, so a linked escape is rejected like a traversal.  Tries a real
    symlink, then a Windows junction (no privileges needed); skips only if
    the host can do neither.
    """
    from src.core.context.workspace_interpreter import find_workspace_venv_python

    ws = tmp_path / "ws"
    ws.mkdir()
    outside = tmp_path / "outside"
    (outside / "Scripts").mkdir(parents=True)
    (outside / "Scripts" / "python.exe").write_bytes(b"")

    link = ws / ".venv"
    made = "symlink"
    try:
        os.symlink(outside, link, target_is_directory=True)
    except OSError:
        made = "junction"
        rc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(outside)],
            capture_output=True,
        ).returncode
        if rc != 0:
            pytest.skip("host can create neither symlinks nor junctions")
    try:
        assert find_workspace_venv_python(ws) is None
    finally:
        try:
            os.unlink(link)
        except OSError:
            os.rmdir(link)


# --------------------------------------------------------------------------
# Verification consumer
# --------------------------------------------------------------------------


def test_resolve_pytest_cmd_uses_workspace_venv(trusted: None, tmp_path: Path) -> None:
    from src.tools._verification_formatters import _resolve_pytest_command_and_env

    ws = tmp_path / "ws"
    ws.mkdir()
    _make_venv(ws, "windows", with_pytest=True)

    base, env = _resolve_pytest_command_and_env(str(ws))
    assert base is not None
    assert base[0] == os.path.abspath(
        os.path.join(str(ws), ".venv", "Scripts", "python.exe")
    )
    assert base[1:] == ["-m", "pytest"]
    assert env.get("PYTHONPATH", "").startswith(str(ws))


def test_resolve_pytest_cmd_signature_is_a_two_tuple(
    trusted: None, tmp_path: Path
) -> None:
    """The 2-tuple signature is pinned by existing consumers/tests."""
    from src.tools._verification_formatters import _resolve_pytest_command_and_env

    ws = tmp_path / "ws"
    ws.mkdir()
    result = _resolve_pytest_command_and_env(str(ws))
    assert isinstance(result, tuple) and len(result) == 2


def test_run_tests_skips_venv_without_pytest_never_falls_back(
    trusted: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.tools import verification_tools

    ws = tmp_path / "ws"
    ws.mkdir()
    _make_venv(ws, "windows", with_pytest=False)

    def _no_spawn(*args, **kwargs):
        raise AssertionError("must never spawn a test run without workspace pytest")

    monkeypatch.setattr(verification_tools, "_run_subprocess", _no_spawn)

    result = verification_tools.run_tests(str(ws))
    assert result["status"] == "skipped"
    assert "lacks pytest" in result["reason"]


def test_run_tests_uses_workspace_venv_and_records_it(
    trusted: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.tools import verification_tools

    ws = tmp_path / "ws"
    ws.mkdir()
    py = _make_venv(ws, "windows", with_pytest=True)
    captured: list = []

    def _fake_spawn(cmd, **kwargs):
        captured.append(list(cmd))
        return SimpleNamespace(
            returncode=0, stdout="1 passed in 0.05s\n", sandbox_enforced=False
        )

    monkeypatch.setattr(verification_tools, "_run_subprocess", _fake_spawn)

    result = verification_tools.run_tests(str(ws))
    assert result["status"] == "ok", result
    assert captured, "no test run was spawned"
    assert captured[0][0] == str(py)
    assert result.get("interpreter") == str(py)


# --------------------------------------------------------------------------
# bash() bare-python consumer
# --------------------------------------------------------------------------


def test_rewrite_bare_python_prefers_workspace_venv(
    trusted: None, tmp_path: Path
) -> None:
    from src.tools._bash_exec import _rewrite_bare_python

    ws = tmp_path / "ws"
    ws.mkdir()
    py = _make_venv(ws, "windows", with_pytest=False)  # pytest not required

    out = _rewrite_bare_python(["python", "-m", "pip", "install", "x"], workdir=ws)
    assert out == [str(py), "-m", "pip", "install", "x"]


def test_rewrite_bare_python_without_workdir_keeps_legacy(
    untrusted: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.tools._bash_exec import _rewrite_bare_python

    monkeypatch.setattr(sys, "prefix", r"C:\proj\.venv")
    monkeypatch.setattr(sys, "base_prefix", r"C:\uv\cpython")
    monkeypatch.setattr(sys, "executable", r"C:\proj\.venv\Scripts\python.exe")
    monkeypatch.setattr("shutil.which", lambda _name: None)

    assert _rewrite_bare_python(["python", "-c", "print(1)"]) == [
        r"C:\proj\.venv\Scripts\python.exe",
        "-c",
        "print(1)",
    ]


def test_rewrite_bare_python_untrusted_ignores_workspace_venv(
    untrusted: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.tools._bash_exec import _rewrite_bare_python

    ws = tmp_path / "ws"
    ws.mkdir()
    _make_venv(ws, "windows", with_pytest=True)
    monkeypatch.setattr(sys, "prefix", "/usr")
    monkeypatch.setattr(sys, "base_prefix", "/usr")
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/python3")

    out = _rewrite_bare_python(["python", "-m", "pytest"], workdir=ws)
    assert out[0] != os.path.abspath(os.path.join(str(ws), ".venv", "Scripts", "python.exe"))


# --------------------------------------------------------------------------
# Bootstrap-text consumer
# --------------------------------------------------------------------------


def test_bootstrap_suggests_workspace_venv_both_layouts(
    trusted: None, tmp_path: Path
) -> None:
    from src.core.context.workspace_bootstrap import _detect_python

    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "pyproject.toml").write_text(
        '[project]\nname = "x"\ndependencies = ["pytest"]\n', encoding="utf-8"
    )
    _make_venv(ws, "windows", with_pytest=True)

    detected = _detect_python(ws)
    assert detected is not None
    assert detected[2].startswith(".venv/Scripts/python.exe -m pytest")

    ws2 = tmp_path / "ws2"
    ws2.mkdir()
    (ws2 / "pyproject.toml").write_text('[project]\nname = "y"\n', encoding="utf-8")
    detected2 = _detect_python(ws2)
    assert detected2 is not None
    assert detected2[2].startswith("python ")
