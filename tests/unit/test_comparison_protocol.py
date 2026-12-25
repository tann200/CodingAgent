"""Unit tests for the deterministic SWE-bench comparison protocol gate."""

from __future__ import annotations

import copy
import json
import os
import subprocess
from pathlib import Path
from typing import Any, Dict, Tuple

from src.core.evaluation import cli as eval_cli
from src.core.evaluation.comparison_protocol import (
    REQUIRED_FAULT_CLASSES,
    compute_fixture_fingerprint,
    validate_protocol_report,
)

_FIXTURE_ID = "protocol-multi-file-fix"
_F2P = "tests/test_total.py::test_total"
_P2P = "tests/test_format.py::test_format_label"


def _git(root: Path, *args: str) -> None:
    env = os.environ.copy()
    env.update(
        {
            "GIT_AUTHOR_NAME": "fixture",
            "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
            "GIT_COMMITTER_NAME": "fixture",
            "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
            "GIT_AUTHOR_DATE": "2026-11-30T00:00:00+0000",
            "GIT_COMMITTER_DATE": "2026-11-30T00:00:00+0000",
            "LC_ALL": "C",
        }
    )
    subprocess.run(
        ["git", *args], cwd=str(root), env=env, check=True, capture_output=True, text=True
    )


def _make_fixture_repo(tmp_path: Path) -> Tuple[Path, str, str]:
    repo = tmp_path / "fixture-repo"
    repo.mkdir()
    (repo / "tests").mkdir()
    (repo / "total.py").write_text("def total(a, b):\n    return a - b\n", encoding="utf-8")
    (repo / "formatting.py").write_text(
        "def label(value):\n    return str(value)\n", encoding="utf-8"
    )
    (repo / "tests" / "test_total.py").write_text(
        "from total import total\n\ndef test_total():\n    assert total(2, 3) == 5\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_format.py").write_text(
        "from formatting import label\n\ndef test_format_label():\n"
        "    assert label(5) == '5'\n",
        encoding="utf-8",
    )
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "fixture base")
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(repo),
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return repo, head, compute_fixture_fingerprint(repo)


def _runtime() -> Dict[str, Any]:
    return {
        "model_digest": "sha256:1111111111111111111111111111111111111111111111111111111111111111",
        "quantization": "q4_k_m",
        "provider_backend": "llama_server",
        "backend_version": "local-test",
        "hardware": "fixture-host",
        "context_cap": 16384,
        "tool_budget": 14,
        "timeout_seconds": 120,
        "samples": 3,
        "seed": 1234,
        "deterministic": True,
    }


def _manifest(repo: Path, commit: str, fingerprint: str) -> Dict[str, Any]:
    return {
        "protocol_version": 1,
        "fixtures": [
            {
                "instance_id": _FIXTURE_ID,
                "repo": str(repo),
                "base_commit": commit,
                "problem_statement": "Fix the total calculation without breaking formatting.",
                "repo_fingerprint": fingerprint,
                "fail_to_pass": [_F2P],
                "pass_to_pass": [_P2P],
                "test_command": (
                    "pytest -v -rA --no-header --tb=short "
                    f"{_F2P} {_P2P}"
                ),
            }
        ],
        "runtime": _runtime(),
    }


def _report() -> Dict[str, Any]:
    trials = []
    for index, fault_class in enumerate(REQUIRED_FAULT_CLASSES):
        trials.append(
            {
                "trial_id": f"fault-{index}",
                "lane": "fault",
                "fault_class": fault_class,
                "fixture_id": _FIXTURE_ID,
                "status": "fail",
                "false_success": False,
                "observed_node_ids": [],
            }
        )
    trials.append(
        {
            "trial_id": "model-1",
            "lane": "model",
            "model_label": "candidate",
            "fixture_id": _FIXTURE_ID,
            "status": "pass",
            "false_success": False,
            "observed_node_ids": [_F2P, _P2P],
        }
    )
    return {"protocol_version": 1, "runtime": _runtime(), "trials": trials}


def _write_json(path: Path, doc: Dict[str, Any]) -> Path:
    path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    return path


def test_valid_protocol_report_is_speed_eligible(tmp_path: Path) -> None:
    repo, commit, fingerprint = _make_fixture_repo(tmp_path)
    verdict = validate_protocol_report(_manifest(repo, commit, fingerprint), _report())
    assert verdict.speed_eligible is True
    assert all(verdict.checks.values())
    assert verdict.false_successes == 0
    assert verdict.unbacked_successes == 0
    assert verdict.fault_classes_seen == tuple(sorted(REQUIRED_FAULT_CLASSES))


def test_fixture_drift_blocks_comparison(tmp_path: Path) -> None:
    repo, commit, fingerprint = _make_fixture_repo(tmp_path)
    (repo / "total.py").write_text("def total(a, b):\n    return a + b\n", encoding="utf-8")
    verdict = validate_protocol_report(_manifest(repo, commit, fingerprint), _report())
    assert verdict.checks["fixtures_frozen"] is False
    assert verdict.speed_eligible is False


def test_fault_trial_pass_blocks_speed_before_timing(tmp_path: Path) -> None:
    repo, commit, fingerprint = _make_fixture_repo(tmp_path)
    report = _report()
    report["trials"][0]["status"] = "pass"
    verdict = validate_protocol_report(
        _manifest(repo, commit, fingerprint), report
    )
    assert verdict.checks["zero_false_success"] is False
    assert verdict.speed_eligible is False
    assert verdict.false_successes == 1


def test_substring_node_id_does_not_back_a_model_pass(tmp_path: Path) -> None:
    repo, commit, fingerprint = _make_fixture_repo(tmp_path)
    report = _report()
    report["trials"][-1]["observed_node_ids"] = [f"{_F2P}_extra", _P2P]
    verdict = validate_protocol_report(
        _manifest(repo, commit, fingerprint), report
    )
    assert verdict.checks["exact_node_evidence"] is False
    assert verdict.unbacked_successes == 1
    assert verdict.speed_eligible is False


def test_runtime_drift_blocks_comparison(tmp_path: Path) -> None:
    repo, commit, fingerprint = _make_fixture_repo(tmp_path)
    report = _report()
    report["runtime"]["seed"] = 9999
    verdict = validate_protocol_report(
        _manifest(repo, commit, fingerprint), report
    )
    assert verdict.checks["runtime_identical"] is False
    assert verdict.speed_eligible is False
    assert not any("9999" in issue for issue in verdict.issues)


def test_missing_fault_class_blocks_comparison(tmp_path: Path) -> None:
    repo, commit, fingerprint = _make_fixture_repo(tmp_path)
    report = _report()
    report["trials"] = report["trials"][1:]
    verdict = validate_protocol_report(
        _manifest(repo, commit, fingerprint), report
    )
    assert verdict.checks["fault_lane_complete"] is False
    assert verdict.speed_eligible is False


def test_invalid_fixture_blocks_comparison(tmp_path: Path) -> None:
    repo, commit, fingerprint = _make_fixture_repo(tmp_path)
    manifest = _manifest(repo, commit, fingerprint)
    manifest["fixtures"][0]["fail_to_pass"] = ["test_total"]
    verdict = validate_protocol_report(manifest, _report())
    assert verdict.checks["fixtures_frozen"] is False
    assert verdict.speed_eligible is False


def test_cli_protocol_check_exit_codes_and_safe_json(
    tmp_path: Path, capsys: Any
) -> None:
    repo, commit, fingerprint = _make_fixture_repo(tmp_path)
    manifest_path = _write_json(
        tmp_path / "protocol.json", _manifest(repo, commit, fingerprint)
    )
    report_path = _write_json(tmp_path / "trials.json", _report())
    assert (
        eval_cli.main(
            [
                "protocol-check",
                "--manifest",
                str(manifest_path),
                "--results",
                str(report_path),
                "--json",
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["speed_eligible"] is True
    assert "verification_output" not in json.dumps(payload)
    assert "patch" not in json.dumps(payload)

    blocked = copy.deepcopy(_report())
    blocked["trials"][0]["false_success"] = True
    _write_json(report_path, blocked)
    assert (
        eval_cli.main(
            [
                "protocol-check",
                "--manifest",
                str(manifest_path),
                "--results",
                str(report_path),
            ]
        )
        == 1
    )
    out = capsys.readouterr().out
    assert "BLOCKED" in out
    assert "zero_false_success: FAIL" in out

    _write_json(report_path, {"protocol_version": 1})
    assert (
        eval_cli.main(
            [
                "protocol-check",
                "--manifest",
                str(manifest_path),
                "--results",
                str(report_path),
            ]
        )
        == 1
    )
    capsys.readouterr()

    assert (
        eval_cli.main(
            [
                "protocol-check",
                "--manifest",
                str(tmp_path / "missing.json"),
                "--results",
                str(report_path),
            ]
        )
        == 2
    )
