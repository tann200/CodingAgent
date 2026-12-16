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


def _ok_retrieval() -> dict[str, Any]:
    return {
        "cold_index_build": {
            "samples": 1,
            "errors": 0,
            "success_count": 1,
            "p95_ms": 1.0,
        },
        "symbol_lookup": {
            "samples": 1,
            "queries_per_sample": 5,
            "errors": 0,
            "success_count": 1,
            "p95_ms": 1.0,
            "expected": 5,
            "found": 5,
            "recall": 1.0,
        },
        "references": {
            "samples": 1,
            "queries_per_sample": 5,
            "errors": 0,
            "success_count": 1,
            "p95_ms": 1.0,
            "expected": 5,
            "found": 5,
            "recall": 1.0,
        },
        "test_selection": {
            "samples": 1,
            "queries_per_sample": 1,
            "errors": 0,
            "success_count": 1,
            "p95_ms": 1.0,
            "expected": 1,
            "found": 1,
            "recall": 1.0,
        },
    }


def test_measure_retrieval_reports_cold_warm_recall_and_test_selection(
    measure_module: ModuleType,
) -> None:
    result = measure_module._measure_retrieval(samples=3)

    assert set(result) == {
        "cold_index_build",
        "symbol_lookup",
        "references",
        "test_selection",
    }

    cold = result["cold_index_build"]
    assert cold["samples"] == 3
    assert cold["errors"] == 0
    assert cold["success_count"] == 3
    assert cold["p95_ms"] >= 0.0

    for cls in ("symbol_lookup", "references"):
        entry = result[cls]
        assert entry["samples"] == 3
        assert entry["errors"] == 0
        assert entry["success_count"] == 3
        assert entry["expected"] == len(measure_module.PLANTED_SYMBOLS)
        assert entry["found"] == entry["expected"]
        assert entry["recall"] == 1.0
        assert entry["p95_ms"] >= 0.0

    test_sel = result["test_selection"]
    assert test_sel["errors"] == 0
    assert test_sel["success_count"] == 3
    assert test_sel["recall"] == 1.0


def test_measure_stale_output_waste_uses_reduction_math(measure_module: ModuleType) -> None:
    result = measure_module._measure_stale_output_waste()

    assert result["messages_before"] == 17
    assert result["messages_after"] == 17
    assert result["estimated_tokens_before"] == 6008
    assert result["estimated_tokens_after"] == 2402
    assert result["estimated_tokens_saved"] == 3606
    assert result["waste_ratio_pct"] == 60.0


def test_main_emits_json_envelope_and_exits_zero(
    measure_module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(measure_module, "_measure_retrieval", _ok_retrieval)
    monkeypatch.setattr(
        measure_module,
        "_measure_stale_output_waste",
        lambda: {"waste_ratio_pct": 25.0},
    )

    assert measure_module.main() == 0
    payload = json.loads(capsys.readouterr().out)

    assert payload["ok"] is True
    assert payload["retrieval"]["symbol_lookup"]["recall"] == 1.0
    assert payload["stale_output_waste"]["waste_ratio_pct"] == 25.0


def test_main_exits_nonzero_when_a_class_has_no_successes(
    measure_module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    retrieval = _ok_retrieval()
    retrieval["references"] = {
        "samples": 1,
        "queries_per_sample": 5,
        "errors": 5,
        "success_count": 0,
        "p95_ms": 0.0,
        "expected": 5,
        "found": 0,
        "recall": 0.0,
    }
    monkeypatch.setattr(
        measure_module, "_measure_retrieval", lambda samples=1: retrieval
    )

    with pytest.raises(SystemExit) as excinfo:
        measure_module.main()

    assert excinfo.value.code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False


def test_main_exits_nonzero_when_recall_is_below_one(
    measure_module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    retrieval = _ok_retrieval()
    retrieval["symbol_lookup"]["recall"] = 0.6
    retrieval["symbol_lookup"]["found"] = 3
    monkeypatch.setattr(
        measure_module, "_measure_retrieval", lambda samples=1: retrieval
    )

    with pytest.raises(SystemExit) as excinfo:
        measure_module.main()

    assert excinfo.value.code == 1


def test_real_workspace_mode_proves_retrieval_on_a_real_workspace(
    measure_module: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    workspace = tmp_path / "ws"
    (workspace / "src").mkdir(parents=True)
    (workspace / "src" / "mod.py").write_text(
        "def planted_real():\n    return 1\n", encoding="utf-8"
    )
    (workspace / "test_mod.py").write_text(
        "import src.mod\n\n\ndef test_planted_real():\n"
        "    assert src.mod.planted_real() == 1\n",
        encoding="utf-8",
    )

    assert measure_module.main(["--workspace", str(workspace)]) == 0
    payload = json.loads(capsys.readouterr().out)

    assert payload["ok"] is True
    assert payload["mode"] == "real_workspace"
    assert payload["retrieval"]["_workspace"]["copied_files"] == 2
    for cls in ("cold_index_build", "symbol_lookup", "references", "test_selection"):
        entry = payload["retrieval"][cls]
        assert entry["success_count"] >= 1, cls
    assert payload["retrieval"]["symbol_lookup"]["recall"] == 1.0
