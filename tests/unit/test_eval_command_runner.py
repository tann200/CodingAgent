"""Unit tests for the shared sandboxed evaluation command runner."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from src.core.evaluation import regression
from src.core.evaluation._command_runner import EvalCommandResult, run_eval_command
from src.core.evaluation import cli as eval_cli


def _legacy_factory():
    return object()


class _FakeSandbox:
    @staticmethod
    def sandbox_available() -> bool:
        return True

    @staticmethod
    def get_sandbox_level() -> str:
        return "workspace"

    @staticmethod
    def _scrub_sandbox_env(env):
        return env

    @staticmethod
    def run_sandboxed(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 0, "ok", "")


def test_run_eval_command_passes_scrubbed_env_and_seed(tmp_path: Path) -> None:
    with patch("src.core.evaluation._command_runner.sandbox", _FakeSandbox):
        with patch.object(
            _FakeSandbox, "run_sandboxed", wraps=_FakeSandbox.run_sandboxed
        ) as mocked_run:
            with patch.dict(os.environ, {"OPENAI_API_KEY": "secret-value"}, clear=False):
                result = run_eval_command(
                    "pytest -q tests/test_x.py",
                    cwd=tmp_path,
                    timeout=30,
                    seed=42,
                    deterministic=True,
                )

    assert result == EvalCommandResult(0, "ok", "", None)
    env = mocked_run.call_args.kwargs["env"]
    assert env["PYTHONHASHSEED"] == "42"
    assert "OPENAI_API_KEY" not in env
    assert env["HOME"] == str(tmp_path.resolve())


def test_run_eval_command_rejects_dangerous_command(tmp_path: Path) -> None:
    with patch("src.core.evaluation._command_runner.sandbox", _FakeSandbox):
        result = run_eval_command("rm -rf /", cwd=tmp_path, timeout=30)
    assert result.returncode == -1
    assert result.error and "rejected" in result.error


def test_run_eval_command_fails_closed_without_sandbox(tmp_path: Path) -> None:
    class NoSandbox(_FakeSandbox):
        @staticmethod
        def sandbox_available() -> bool:
            return False

    with patch("src.core.evaluation._command_runner.sandbox", NoSandbox):
        result = run_eval_command("echo ok", cwd=tmp_path, timeout=30)
    assert result.returncode == -1
    assert result.error and "no enforcing sandbox" in result.error


def test_missing_scenarios_are_hard_regressions() -> None:
    verdict = regression.diff_runs(
        {"scenarios": {"a": {"status": "pass"}, "b": {"status": "pass"}}},
        {"scenarios": {"a": {"status": "pass"}}},
    )
    assert "b" in verdict.hard_regressions
    assert set(verdict.missing_scenarios) == {"b"}


def test_resolve_agent_factory_is_backwards_compatible() -> None:
    factory = eval_cli._resolve_agent_factory(
        "tests.unit.test_eval_command_runner:_legacy_factory"
    )
    assert factory() is not None
