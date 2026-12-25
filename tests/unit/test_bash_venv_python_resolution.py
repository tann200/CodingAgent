"""Named regression tests: bare ``python`` resolution in the bash tool.

The 2026-12-25 gemma faceoff (creation/codingagent cell) burned ~10 turns on
``python -m pytest tests`` -> "No module named pytest" (rc=1).  CA ran inside
a uv venv whose ``Scripts\\python.exe`` is a trampoline re-exec'ing the base
interpreter, so the loaded image directory was the BASE dir; Windows
CreateProcess searches the parent's application directory *before* PATH, so
the bash child's bare ``python`` silently landed on the venv-less base
interpreter -- while ``shutil.which("python")`` reported an unrelated system
python and the sandbox PATH prepend lost to app-dir precedence.  Reproduced
byte-identically outside the bench.  ``_rewrite_bare_python`` now pins
resolution to ``sys.executable`` whenever CA itself runs inside a virtualenv.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from src.tools._bash_exec import _rewrite_bare_python, bash

VENV_PY = r"C:\proj\.venv\Scripts\python.exe"
PY311 = r"C:\Py311\python.EXE"


@pytest.fixture()
def in_venv(monkeypatch: pytest.MonkeyPatch) -> None:
    """Simulate CA running inside a virtualenv (the bench/gate situation)."""
    monkeypatch.setattr(sys, "prefix", r"C:\proj\.venv")
    monkeypatch.setattr(sys, "base_prefix", r"C:\uv\cpython-3.13.11")
    monkeypatch.setattr(sys, "executable", VENV_PY)


@pytest.fixture()
def not_in_venv(monkeypatch: pytest.MonkeyPatch) -> None:
    """Simulate CA running on a base interpreter (no virtualenv)."""
    monkeypatch.setattr(sys, "prefix", "/usr")
    monkeypatch.setattr(sys, "base_prefix", "/usr")
    monkeypatch.setattr(sys, "executable", "/usr/bin/python3")


class TestRewriteBarePython:
    def test_venv_python_prefers_venv_over_path_hit(
        self, in_venv: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # which() finds an UNRELATED system python; the venv must still win
        # (app-dir precedence would otherwise hijack the bare spawn).
        monkeypatch.setattr("shutil.which", lambda _name: PY311)
        out = _rewrite_bare_python(["python", "-m", "pytest", "tests"])
        assert out == [VENV_PY, "-m", "pytest", "tests"]

    def test_venv_python3_also_rewritten(self, in_venv: None) -> None:
        out = _rewrite_bare_python(["python3", "-c", "print(1)"])
        assert out == [VENV_PY, "-c", "print(1)"]

    def test_venv_which_missing_still_rewrites(
        self, in_venv: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("shutil.which", lambda _name: None)
        out = _rewrite_bare_python(["python", "--version"])
        assert out == [VENV_PY, "--version"]

    def test_non_venv_path_hit_no_rewrite(
        self, not_in_venv: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Outside a venv, a resolvable PATH python is left alone.
        monkeypatch.setattr("shutil.which", lambda _name: PY311)
        assert _rewrite_bare_python(["python", "-m", "pytest"]) == [
            "python", "-m", "pytest",
        ]

    def test_non_venv_missing_python_falls_back(
        self, not_in_venv: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Pre-existing behaviour, preserved.
        monkeypatch.setattr("shutil.which", lambda _name: None)
        out = _rewrite_bare_python(["python", "-c", "print(1)"])
        assert out == ["/usr/bin/python3", "-c", "print(1)"]

    def test_other_commands_untouched(
        self, in_venv: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("shutil.which", lambda _name: None)
        assert _rewrite_bare_python(["python3.11", "-c", ""]) == [
            "python3.11", "-c", "",
        ]
        assert _rewrite_bare_python(["pytest", "-q"]) == ["pytest", "-q"]
        assert _rewrite_bare_python(["pip", "install", "x"]) == [
            "pip", "install", "x",
        ]
        assert _rewrite_bare_python([]) == []


class TestBashVenvSpawnEndToEnd:
    def test_bare_python_spawns_venv_executable(
        self, tmp_path: Path, in_venv: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Inside a venv, bare `python` must spawn sys.executable even when
        PATH resolution would find a different interpreter."""
        fake_ok = subprocess.CompletedProcess(
            args=[VENV_PY, "-c", "print(1)"], returncode=0, stdout="1\n", stderr=""
        )
        monkeypatch.setattr("shutil.which", lambda _name: PY311)
        with (
            patch("src.tools._bash_exec._is_os_sandbox_enforced", return_value=True),
            patch("src.tools.sandbox.run_sandboxed", return_value=fake_ok) as mock_run,
        ):
            out = bash('python -c "print(1)"', workdir=tmp_path)
        assert out["status"] == "ok"
        assert mock_run.call_args.args[0][0] == VENV_PY
