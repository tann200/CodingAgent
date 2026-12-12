"""Interface-neutral setup and grading; never grade by model self-report."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
from dataclasses import dataclass

from tests.exercises.catalog import Exercise


@dataclass(frozen=True)
class Grade:
    passed: bool
    reason: str


def missing_tools(exercise: Exercise) -> list[str]:
    return [tool for tool in exercise.tools if shutil.which(tool) is None]


def seed(exercise: Exercise, workspace: Path) -> None:
    workspace.mkdir(parents=True, exist_ok=True)
    if any(workspace.iterdir()):
        raise ValueError("Exercise workspace must be empty")
    for name, content in exercise.files.items():
        path = workspace / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def verifier_env(workspace: Path) -> dict[str, str]:
    """Allowlist instead of inheriting credentials/provider configuration."""
    env = {
        key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR", "LANG")
        if key in os.environ
    }
    cache = workspace / ".exercise-cache"
    cache.mkdir(exist_ok=True)
    env.update(
        HOME=str(cache), TMPDIR=str(cache), TEMP=str(cache), TMP=str(cache),
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONNOUSERSITE="1",
        GOTOOLCHAIN="local", GOPROXY="off", GOSUMDB="off",
        GOCACHE=str(cache / "go-build"),
    )
    return env


def init_repo(workspace: Path) -> None:
    """Fixed git setup commands with an isolated home and no provider secrets."""
    env = verifier_env(workspace)
    for args in (
        ("init", "-q"),
        ("config", "user.email", "exercise@local"),
        ("config", "user.name", "Exercise"),
        ("add", "."),
        ("commit", "-q", "-m", "exercise baseline"),
    ):
        subprocess.run(
            ["git", *args], cwd=workspace, env=env, check=True,
            capture_output=True, timeout=30,
        )


def grade(exercise: Exercise, workspace: Path, *, require_change: bool = True) -> Grade:
    """Protect tests/config and run fixed verifiers with network-disabled sandbox."""
    from src.tools.sandbox import run_sandboxed

    def integrity() -> bool:
        for name, original in exercise.files.items():
            path = workspace / name
            if path.is_symlink() or not path.is_file():
                return False
            if name not in exercise.solutions and path.read_text(encoding="utf-8") != original:
                return False
        return True

    if not integrity():
        return Grade(False, "protected_file_changed_or_missing")
    if require_change and not any(
        (workspace / name).read_text(encoding="utf-8") != exercise.files[name]
        for name in exercise.solutions
    ):
        return Grade(False, "no_source_change")
    env = verifier_env(workspace)
    for command in exercise.verify:
        try:
            result = run_sandboxed(
                list(command), cwd=workspace, timeout=60, network=False,
                sandbox_level="full", env=env, capture_output=True, text=True,
            )
        except subprocess.TimeoutExpired:
            return Grade(False, "verifier_timeout")
        except (OSError, RuntimeError):
            return Grade(False, "verifier_environment_unavailable")
        if not getattr(result, "sandbox_enforced", False):
            return Grade(False, "verifier_environment_unavailable")
        if result.returncode:
            return Grade(False, "verifier_failed")
    if not integrity():
        return Grade(False, "protected_file_changed_during_verification")
    return Grade(True, "verified")


def headless_command(exercise: Exercise, workspace: Path, model: str) -> list[str]:
    return [
        sys.executable, "-m", "src.main", "--workdir", str(workspace),
        "--trusted", "--provider", "gemini", "--model", model,
        "--output", "json",
        "--task", exercise.prompt,
    ]
