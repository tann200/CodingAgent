"""Interface-neutral setup and grading; never grade by model self-report."""

from __future__ import annotations

import os
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass

from tests.exercises.catalog import Exercise


@dataclass(frozen=True)
class Grade:
    passed: bool
    reason: str


@dataclass(frozen=True)
class Turn:
    completed: bool
    category: str


def classify_turn(receipt, *, finished: bool, approval: bool = False, timed_out: bool = False) -> Turn:
    """Project untrusted terminal data onto fixed labels only."""
    data = receipt if isinstance(receipt, dict) else {}
    evidence = data.get("evidence")
    details = [
        item.get("details") for item in evidence[:15] if isinstance(item, dict)
    ] if isinstance(evidence, list) else []
    if approval or data.get("phase") == "awaiting_approval" or "blocked_approval" in details:
        return Turn(False, "blocked_approval")
    if timed_out or "timeout" in details:
        return Turn(False, "timeout")
    if "missing_toolchain" in details:
        return Turn(False, "missing_toolchain")
    if data.get("checks_failed") or "verifier_failed" in details:
        return Turn(False, "verifier_failed")
    if finished and data.get("outcome") == "success":
        return Turn(True, "completed")
    return Turn(False, "incomplete_turn")


def headless_turn(returncode: int, stdout: str) -> Turn:
    try:
        payload = json.loads(stdout)
    except (ValueError, RecursionError):
        return Turn(False, "incomplete_turn")
    if not isinstance(payload, dict):
        return Turn(False, "incomplete_turn")
    return classify_turn(
        payload.get("receipt"),
        finished=returncode == 0 and payload.get("status") in ("completed", "complete"),
        approval=payload.get("requires_approval") is True or payload.get("status") == "awaiting_approval"
        or payload.get("outcome") == "approval_required",
        timed_out=payload.get("status") in ("timeout", "timed_out"),
    )


def revision(exercise: Exercise, workspace: Path) -> str:
    """Hash only catalog inputs; generated files cannot impersonate a source edit."""
    digest = hashlib.sha256()
    try:
        for name in sorted(exercise.files):
            path = workspace / name
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 1_000_000:
                return "unavailable"
            digest.update(name.encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    except OSError:
        return "unavailable"
    return digest.hexdigest()


def assess(exercise: Exercise, workspace: Path, turn: Turn) -> dict[str, str]:
    """Grade a fresh copy even on failure; never execute leftover builds or hooks."""
    before = revision(exercise, workspace)
    verdict = Grade(False, "invalid_inputs")
    if before != "unavailable":
        try:
            with tempfile.TemporaryDirectory() as temp:
                snapshot = Path(temp)
                for name in exercise.files:
                    target = snapshot / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(workspace / name, target, follow_symlinks=False)
                if revision(exercise, snapshot) == before:
                    verdict = grade(exercise, snapshot)
                    if revision(exercise, snapshot) != before:
                        verdict = Grade(False, "revision_changed")
        except (OSError, ValueError, RuntimeError):
            verdict = Grade(False, "verifier_environment_unavailable")
    after = revision(exercise, workspace)
    if before != after:
        verdict = Grade(False, "revision_changed")
    category = turn.category
    if turn.completed:
        category = "passed" if verdict.passed else "verifier_failed"
        if verdict.reason == "verifier_timeout":
            category = "timeout"
    return {
        "phase": "grading" if turn.completed else "turn",
        "category": category, "final_revision": after, "verification": verdict.reason,
    }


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
