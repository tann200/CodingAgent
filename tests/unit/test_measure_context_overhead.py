"""Regression coverage for the offline context-overhead measurement script."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def measure_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "measure_context_overhead", _ROOT / "scripts" / "measure_context_overhead.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_measure_retrieval_reports_status_and_match_count(
    measure_module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.tools import repo_read_tools

    calls: list[tuple[str, str]] = []

    def _fake_find_references(name: str, workdir: str) -> dict[str, Any]:
        calls.append((name, workdir))
        return {"status": "ok", "results": [{"file": "a.py"}, {"file": "b.py"}]}

    monkeypatch.setattr(repo_read_tools, "find_references", _fake_find_references)

    result = measure_module._measure_retrieval()

    assert list(result) == ["approval_gate", "call_model"]
    assert [call[0] for call in calls] == ["approval_gate", "call_model"]
    assert all(call[1] == str(_ROOT) for call in calls)
    for entry in result.values():
        assert entry["status"] == "ok"
        assert entry["matches"] == 2
        assert entry["elapsed_ms"] >= 0.0


def test_measure_stale_output_waste_uses_reduction_math(measure_module: ModuleType) -> None:
    result = measure_module._measure_stale_output_waste()

    assert result["messages_before"] == 17
    assert result["messages_after"] == 17
    assert result["estimated_tokens_before"] == 6008
    assert result["estimated_tokens_after"] == 2402
    assert result["estimated_tokens_saved"] == 3606
    assert result["waste_ratio_pct"] == 60.0


def test_main_emits_json_envelope(
    measure_module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        measure_module,
        "_measure_retrieval",
        lambda: {"symbol": {"elapsed_ms": 1.5, "status": "ok", "matches": 2}},
    )
    monkeypatch.setattr(
        measure_module,
        "_measure_stale_output_waste",
        lambda: {"waste_ratio_pct": 25.0},
    )

    measure_module.main()
    payload = json.loads(capsys.readouterr().out)

    assert payload["retrieval"]["symbol"]["matches"] == 2
    assert payload["stale_output_waste"]["waste_ratio_pct"] == 25.0
