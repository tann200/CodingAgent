"""Acceptance certification for unattended failure-to-exit-code behavior.

The model boundary is scripted so these tests stay deterministic and offline.
They verify the boundary that console entry points turn into process status.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CALL_MODEL_TARGETS = (
    "src.core.orchestration.graph.nodes.frontier_loop_node.call_model",
    "src.core.inference.llm_manager.call_model",
)


class _FakeBus:
    def __init__(self) -> None:
        self._subs: dict[str, list] = {}

    def subscribe(self, event: str, callback: Any) -> None:
        self._subs.setdefault(event, []).append(callback)

    def unsubscribe(self, event: str, callback: Any) -> None:
        if event in self._subs and callback in self._subs[event]:
            self._subs[event].remove(callback)

    def publish_typed(self, _event: Any) -> None:
        pass


class _SuccessOrchestrator:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.event_bus = _FakeBus()
        self.private = bool(kwargs.get("private", False))
        self._usage_buffer = {"input_tokens": 1, "output_tokens": 1}

    def run_agent_once(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {
            "ok": True,
            "status": "completed",
            "assistant_message": "done",
        }

    def close(self) -> None:
        pass


class _FailedFinalizeSession:
    def __init__(self, workdir: str) -> None:
        self.workdir = workdir

    def create(self) -> str:
        return self.workdir

    def finalize(self, **kwargs: Any) -> dict[str, Any]:
        return {"status": "commit_failed", "error": "scripted finalize failure"}


class _FailedOrchestrator:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.event_bus = _FakeBus()
        self.private = bool(kwargs.get("private", False))
        self._usage_buffer = {"input_tokens": 1, "output_tokens": 1}

    def run_agent_once(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {
            "ok": False,
            "status": "failed",
            "error": "scripted unattended failure",
            "assistant_message": "",
        }

    def close(self) -> None:
        pass


@pytest.mark.parametrize(
    "output_format",
    ["pretty", "json", "raw", "stream", "stream-json"],
)
def test_main_returns_nonzero_for_failed_unattended_task_in_every_format(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    output_format: str,
) -> None:
    from src.main import main

    monkeypatch.setenv("CODINGAGENT_PRIVATE", "1")
    with patch(
        "src.core.orchestration.orchestrator.Orchestrator", _FailedOrchestrator
    ):
        rc = main(
            [
                "--task",
                "Deliberate failure",
                "--workdir",
                str(tmp_path),
                "--private",
                "--output-format",
                output_format,
            ]
        )

    assert rc == 1
    stdout = capsys.readouterr().out.strip()
    if output_format in ("json", "stream-json"):
        lines = [line for line in stdout.splitlines() if line.strip()]
        payload = json.loads(lines[-1])
        assert payload["status"] == "failed"
        assert payload["type"] == "result"


@pytest.mark.parametrize("output_format", ["pretty", "json", "stream-json"])
def test_missing_resume_session_fails_instead_of_starting_fresh_run(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    output_format: str,
) -> None:
    from src.main import main

    with patch("src.core.session_snapshot.load_session", return_value=None):
        rc = main(
            [
                "--task",
                "Continue prior work",
                "--workdir",
                str(tmp_path),
                "--resume-session",
                "missing-session-id",
                "--output-format",
                output_format,
            ]
        )

    assert rc == 1
    captured = capsys.readouterr()
    if output_format in ("json", "stream-json"):
        payload = json.loads(captured.out.strip().splitlines()[-1])
        assert payload["status"] == "failed"
        assert "not found" in payload["error"]
    else:
        assert "not found" in captured.err


def test_parallel_finalize_failure_produces_nonzero_exit(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.main import main

    monkeypatch.setenv("CODINGAGENT_PRIVATE", "1")
    monkeypatch.setattr(
        "src.cli.headless_stream.ParallelWorktreeSession", _FailedFinalizeSession
    )
    with patch(
        "src.core.orchestration.orchestrator.Orchestrator", _SuccessOrchestrator
    ):
        rc = main(
            [
                "--task",
                "Successful task",
                "--workdir",
                str(tmp_path),
                "--private",
                "--parallel",
            ]
        )

    assert rc == 1
    assert "did not complete" in capsys.readouterr().err


def test_failed_unattended_task_produces_process_exit_code_one(tmp_path: Path) -> None:
    script = r"""
import sys
from unittest.mock import patch
from src.main import main

class Bus:
    def subscribe(self, event, callback):
        pass
    def unsubscribe(self, event, callback):
        pass
    def publish_typed(self, event):
        pass

class Orchestrator:
    def __init__(self, *args, **kwargs):
        self.event_bus = Bus()
        self._usage_buffer = {}
    def run_agent_once(self, *args, **kwargs):
        return {
            "ok": False,
            "status": "failed",
            "error": "scripted unattended failure",
            "assistant_message": "",
        }
    def close(self):
        pass

with patch("src.core.orchestration.orchestrator.Orchestrator", Orchestrator):
    raise SystemExit(main([
        "--task", "Deliberate failure",
        "--workdir", sys.argv[1],
        "--output", "json",
    ]))
"""
    completed = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)],
        cwd=str(_REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert completed.returncode == 1, completed.stderr
    payload = json.loads(completed.stdout.strip().splitlines()[-1])
    assert payload["status"] == "failed"
    assert payload["type"] == "result"


def test_real_orchestrator_provider_failure_exits_nonzero(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.core.inference.adapters.mock_adapter import MockAdapter
    from src.core.orchestration.orchestrator import Orchestrator as RealOrchestrator
    from src.main import main

    async def _raise_failure(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("scripted provider failure")

    for target in _CALL_MODEL_TARGETS:
        monkeypatch.setattr(target, _raise_failure, raising=False)
    # Patch at the bootstrap import site so the real Orchestrator is constructed
    # without probing or contacting any live provider.
    monkeypatch.setattr(
        "src.core.orchestration.orchestrator_bootstrap._init_providers",
        lambda orch: None,
    )
    monkeypatch.setattr(
        "src.core.orchestration.orchestrator.Orchestrator._background_model_check",
        lambda self: None,
    )

    adapter = MockAdapter(responses=[], strict=False)

    def _orchestrator_factory(**kwargs: Any) -> RealOrchestrator:
        kwargs["adapter"] = adapter
        kwargs["allow_external_working_dir"] = True
        return RealOrchestrator(**kwargs)

    monkeypatch.setattr(
        "src.core.orchestration.orchestrator.Orchestrator", _orchestrator_factory
    )
    monkeypatch.setattr(
        "src.core.memory.distiller.generate_session_title",
        lambda _msg: "Acceptance Session",
    )
    monkeypatch.setattr(
        "src.core.memory.distiller.compact_messages_to_prose",
        lambda *args, **kwargs: "Summary",
    )

    try:
        import src.core.orchestration.graph.builder as _builder

        _builder._reset_compiled_graph()
    except Exception:
        pass

    monkeypatch.setenv("CODINGAGENT_PRIVATE", "1")
    rc = main(
        [
            "--task",
            "Deliberate provider failure",
            "--workdir",
            str(tmp_path),
            "--private",
            "--output",
            "json",
        ]
    )

    assert rc == 1
    stdout = capsys.readouterr().out.strip()
    payload = json.loads(stdout.splitlines()[-1])
    assert payload["status"] == "failed"
    assert payload["error"] == "llm_call_failed"
    assert "llm_call_failed" in payload.get("errors", [])
    assert os.environ.get("CODINGAGENT_PRIVATE") == "1"


class _WorkingSuccessOrchestrator(_SuccessOrchestrator):
    """The scripted success, with the workdir the receipt reads."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.working_dir = str(kwargs.get("working_dir") or "")


def test_a_headless_task_in_an_empty_folder_is_asked_nothing(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S8 item 2: without a window (``--task``) nothing is asked — the
    receipt says what was assumed, and ``--profile`` sets it."""
    from src.main import main

    monkeypatch.setenv("CODINGAGENT_PREFS", str(tmp_path / "prefs.json"))
    # main() with --private writes CODINGAGENT_PRIVATE straight into the
    # environment (src/main.py); without a monkeypatch record of the key its
    # value outlives this test, and every later test in the run — the whole
    # e2e suite included — would build private apps (no session screens, no
    # session store).  The record makes the teardown restore the pre-test
    # value.
    monkeypatch.delenv("CODINGAGENT_PRIVATE", raising=False)
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    with patch("src.core.orchestration.orchestrator.Orchestrator", _WorkingSuccessOrchestrator):
        rc = main(
            [
                "--task",
                "build me a todo app",
                "--workdir",
                str(fresh),
                "--private",
                "--output-format",
                "json",
            ]
        )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    receipt = payload.get("receipt") if isinstance(payload.get("receipt"), dict) else {}
    # Nothing is asked: the receipt is the record of the safe setting.
    assert "defaults apply" in receipt.get("security_setup", "")

    # --profile sets it: a chosen profile is what the receipt says.
    with patch("src.core.orchestration.orchestrator.Orchestrator", _WorkingSuccessOrchestrator):
        rc = main(
            [
                "--task",
                "build me a todo app",
                "--workdir",
                str(fresh),
                "--profile",
                "payment",
                "--private",
                "--output-format",
                "json",
            ]
        )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    receipt = payload.get("receipt") if isinstance(payload.get("receipt"), dict) else {}
    assert "payment (chosen)" in receipt.get("security_setup", "")


def test_the_private_flag_does_not_outlive_the_app(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S8 second review, point 3: the product keeps CODINGAGENT_PRIVATE only
    while main() runs — the app's variable, not the process's.  A --private
    start that leaves the variable behind breaks every later test in the run
    (the full run's 24 e2e failures were this).  Two phases: absent before →
    absent after; an outer value before → the outer value after."""
    from src.main import main

    monkeypatch.setenv("CODINGAGENT_PREFS", str(tmp_path / "prefs.json"))
    fresh = tmp_path / "fresh"
    fresh.mkdir()

    def run_private() -> int:
        with patch("src.core.orchestration.orchestrator.Orchestrator", _WorkingSuccessOrchestrator):
            return main(
                [
                    "--task",
                    "build me a todo app",
                    "--workdir",
                    str(fresh),
                    "--private",
                    "--output-format",
                    "json",
                ]
            )

    # Phase 1: the key is absent before the start; it must be absent after.
    monkeypatch.delenv("CODINGAGENT_PRIVATE", raising=False)
    assert run_private() == 0
    capsys.readouterr()
    assert "CODINGAGENT_PRIVATE" not in os.environ

    # Phase 2: an outer value must survive the start unchanged.
    monkeypatch.setenv("CODINGAGENT_PRIVATE", "outer-value")
    assert run_private() == 0
    capsys.readouterr()
    assert os.environ.get("CODINGAGENT_PRIVATE") == "outer-value"
