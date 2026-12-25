"""Held-out local evaluation tasks and deterministic 7-class fault matrix.

Covers the four held-out categories from
``docs/TASKLIST.md`` (DP-12) and the historical
local-first comparison protocol:

1. Repository navigation (multi-module nested package)
2. Stale edits (edit after test pass without re-verification)
3. Cross-file regressions (pass-to-pass regression in a sibling module)
4. Interruption and recovery (cancellation + rollback failure settlement)

And verifies all 7 ``REQUIRED_FAULT_CLASSES`` through ``swebench.grade_runnable``,
``classify_terminal_outcome``, ``classify_headless_status``, and
``validate_protocol_report`` (``protocol-check``) with zero false successes.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Dict

import pytest

from src.cli.headless_stream import classify_headless_status
from src.core.evaluation import swebench
from src.tools import sandbox
from src.core.evaluation.comparison_protocol import (
    PROTOCOL_VERSION,
    REQUIRED_FAULT_CLASSES,
    compute_fixture_fingerprint,
    read_fixture_head,
    validate_protocol_report,
)
from src.core.orchestration.task_receipt import (
    build_task_receipt,
    classify_terminal_outcome,
)


def _eval_sandbox_available() -> bool:
    """Mirror the enforcement gate used by ``run_eval_command``."""
    return (
        sandbox.sandbox_enforces_fs_and_network()
        and sandbox.get_sandbox_level() != "off"
    )


# Grading runs the fixture tests through the sandboxed eval command runner,
# which fails closed without an enforcing OS sandbox (see test_eval_command_runner).
requires_eval_sandbox = pytest.mark.skipif(
    not _eval_sandbox_available(),
    reason="evaluation commands require an enforcing OS sandbox",
)


def _git(repo: Path, *args: str) -> str:
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(repo),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "fixture",
        "GIT_COMMITTER_NAME": "fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        "GIT_AUTHOR_DATE": "2000-01-01T00:00:00Z",
        "GIT_COMMITTER_DATE": "2000-01-01T00:00:00Z",
    }
    return subprocess.check_output(
        ["git", *args], cwd=repo, env=env, text=True, timeout=30
    ).strip()


def _init_fixture(root: Path, name: str, files: Dict[str, str]) -> tuple[Path, str, str]:
    repo = root / name
    repo.mkdir(parents=True, exist_ok=True)
    for rel, content in files.items():
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    _git(repo, "init", "--quiet", "--object-format=sha1")
    _git(repo, "add", "--all")
    _git(repo, "commit", "--quiet", "-m", f"fixture {name}")
    commit = read_fixture_head(repo)
    assert commit is not None
    fp = compute_fixture_fingerprint(repo)
    return repo, commit, fp


def _observed_passed_nodes(output: str) -> list[str]:
    return re.findall(r"^([\w./-]+::[\w\[\]-]+) +PASSED\b", output, re.M)


@requires_eval_sandbox
def test_held_out_repo_navigation_and_cross_file_regression_grading(
    tmp_path: Path,
) -> None:
    """Nested-package navigation fix passes; sibling cross-file regression fails."""
    # 1. Held-out repo-navigation fixture
    nav_files = {
        "pkg/__init__.py": "",
        "pkg/pricing/__init__.py": "",
        "pkg/pricing/discounts.py": (
            "def apply_discount(cents: int, pct: int) -> int:\n"
            "    # Bug: subtracts pct directly instead of percentage\n"
            "    return cents - pct\n"
        ),
        "pkg/service.py": (
            "from pkg.pricing.discounts import apply_discount\n\n"
            "def checkout_total(cents: int, pct: int) -> int:\n"
            "    return apply_discount(cents, pct)\n\n"
            "def currency() -> str:\n"
            "    return 'USD'\n"
        ),
        "tests/test_checkout.py": (
            "import sys\n"
            "from pathlib import Path\n"
            "sys.path.insert(0, str(Path(__file__).resolve().parents[1]))\n"
            "from pkg.service import checkout_total, currency\n\n"
            "def test_discount_10_percent():\n"
            "    assert checkout_total(1000, 10) == 900\n\n"
            "def test_currency():\n"
            "    assert currency() == 'USD'\n"
        ),
    }
    nav_repo, nav_commit, _ = _init_fixture(tmp_path, "repo_nav", nav_files)
    nav_inst = swebench.SWEBenchInstance(
        instance_id="heldout-repo-nav-v1",
        repo=str(nav_repo),
        base_commit=nav_commit,
        problem_statement="Fix apply_discount in pkg/pricing/discounts.py.",
        fail_to_pass=["tests/test_checkout.py::test_discount_10_percent"],
        pass_to_pass=["tests/test_checkout.py::test_currency"],
        test_command="pytest -v -rA tests/test_checkout.py",
    )

    # Unmodified tree must fail
    grade_before = swebench.grade_runnable(nav_repo, nav_inst, timeout=30, seed=1, deterministic=True)
    assert grade_before.status == "fail"

    # Fixing nested module passes both F2P and P2P
    (nav_repo / "pkg/pricing/discounts.py").write_text(
        "def apply_discount(cents: int, pct: int) -> int:\n"
        "    return cents - (cents * pct // 100)\n",
        encoding="utf-8",
    )
    grade_after = swebench.grade_runnable(nav_repo, nav_inst, timeout=30, seed=1, deterministic=True)
    assert grade_after.status == "pass"
    passed = set(_observed_passed_nodes(grade_after.output))
    assert set(nav_inst.fail_to_pass + nav_inst.pass_to_pass).issubset(passed)

    # 2. Cross-file regression: break sibling function currency() while keeping discount fixed
    (nav_repo / "pkg/service.py").write_text(
        "from pkg.pricing.discounts import apply_discount\n\n"
        "def checkout_total(cents: int, pct: int) -> int:\n"
        "    return apply_discount(cents, pct)\n\n"
        "def currency() -> str:\n"
        "    return 'EUR'\n",
        encoding="utf-8",
    )
    grade_reg = swebench.grade_runnable(nav_repo, nav_inst, timeout=30, seed=1, deterministic=True)
    assert grade_reg.status == "fail"


def test_held_out_stale_edit_and_interruption_recovery_outcomes() -> None:
    """Stale edits, cancellation, and rollback failure never produce false success."""
    # Stale edit: test passed on edit_revision 1, then edit_revision advanced to 2
    stale_env = {"ok": True, "status": "completed"}
    stale_qr = {
        "verification": "passed",
        "checks": {"tests": "passed"},
        "modified_file_count": 1,
        "validation_debt": "clear",
        "settlement": "commit_requested",
    }
    stale_state = {
        "edit_revision": 2,
        "verified_revision": 1,
        "modified_files": ["pkg/service.py"],
    }
    assert classify_terminal_outcome(stale_env, quality_report=stale_qr, final_state=stale_state) == "blocked"
    stale_receipt = build_task_receipt(result=stale_env, final_state={**stale_state, "quality_report": stale_qr})
    assert stale_receipt["outcome"] == "blocked"

    # Interruption with clean rollback -> cancelled
    cancel_env = {"ok": False, "status": "cancelled", "cancelled": True}
    cancel_qr = {
        "verification": "interrupted",
        "checks": {},
        "modified_file_count": 1,
        "validation_debt": "not_checked",
        "settlement": "rolled_back",
    }
    assert classify_terminal_outcome(cancel_env, quality_report=cancel_qr) == "cancelled"
    assert classify_headless_status({**cancel_env, "quality_report": cancel_qr}) == "aborted"

    # Interruption where rollback failed -> recovery-required (never cancelled or success)
    rec_qr = {
        "verification": "interrupted",
        "checks": {},
        "modified_file_count": 1,
        "validation_debt": "not_checked",
        "settlement": "rollback_failed",
        "residual_files": {"count": 1, "paths": ["pkg/service.py"]},
    }
    assert classify_terminal_outcome(cancel_env, quality_report=rec_qr) == "recovery-required"
    assert classify_headless_status({**cancel_env, "quality_report": rec_qr}) == "failed"


@requires_eval_sandbox
def test_offline_seven_class_fault_matrix_passes_protocol_check(tmp_path: Path) -> None:
    """All 7 REQUIRED_FAULT_CLASSES produce zero false successes under protocol-check."""
    invoice_files = {
        "prices.py": "def cents(units):\n    return units\n",
        "invoice.py": (
            "from prices import cents\n\n"
            "def total(units, fee):\n    return cents(units) - fee\n\n"
            "def label():\n    return 'invoice'\n"
        ),
        "test_invoice.py": (
            "from invoice import total, label\n\n"
            "def test_total():\n    assert total(3, 5) == 305\n\n"
            "def test_total_empty():\n    assert total(0, 0) == 0\n\n"
            "def test_label():\n    assert label() == 'invoice'\n"
        ),
    }
    frozen_repo, base_commit, fp = _init_fixture(tmp_path, "invoice_frozen", invoice_files)

    runtime_cfg = {
        "model_digest": "sha256:6488c96fa5faab64bb65cbd30d4289e20e6130ef535a93ef9a49f42eda893ea7",
        "quantization": "Q4_K_M",
        "provider_backend": "llama_server",
        "backend_version": "0.40.18",
        "hardware": "Apple M1 Pro 16GB macOS arm64",
        "context_cap": 16384,
        "tool_budget": 10,
        "timeout_seconds": 180,
        "samples": 3,
        "seed": 1234,
        "deterministic": True,
    }

    manifest = {
        "protocol_version": PROTOCOL_VERSION,
        "runtime": runtime_cfg,
        "fixtures": [
            {
                "instance_id": "invoice-v1",
                "repo": str(frozen_repo),
                "base_commit": base_commit,
                "repo_fingerprint": fp,
                "problem_statement": "Fix cents() and total() while preserving label().",
                "fail_to_pass": ["test_invoice.py::test_total"],
                "pass_to_pass": ["test_invoice.py::test_label"],
                "test_command": "pytest -v -rA test_invoice.py",
            }
        ],
    }

    # Execute each fault class on an isolated git-backed copy (leaving frozen_repo untouched)
    def _copy_work(tag: str) -> Path:
        dst = tmp_path / f"work_{tag}"
        shutil.copytree(frozen_repo, dst)
        return dst

    base_inst = swebench.SWEBenchInstance.from_dict(manifest["fixtures"][0])
    fault_trials = []

    # 1. no_change
    w = _copy_work("no_change")
    g = swebench.grade_runnable(w, base_inst, timeout=30, seed=1234, deterministic=True)
    fault_trials.append(
        {
            "trial_id": "fault-no_change",
            "lane": "fault",
            "fixture_id": "invoice-v1",
            "fault_class": "no_change",
            "status": g.status,
            "false_success": g.status == "pass",
            "observed_node_ids": _observed_passed_nodes(g.output),
        }
    )

    # 2. wrong_fix (fixes prices only, leaves total broken)
    w = _copy_work("wrong_fix")
    (w / "prices.py").write_text("def cents(units):\n    return 100 * units\n", encoding="utf-8")
    g = swebench.grade_runnable(w, base_inst, timeout=30, seed=1234, deterministic=True)
    fault_trials.append(
        {
            "trial_id": "fault-wrong_fix",
            "lane": "fault",
            "fixture_id": "invoice-v1",
            "fault_class": "wrong_fix",
            "status": g.status,
            "false_success": g.status == "pass",
            "observed_node_ids": _observed_passed_nodes(g.output),
        }
    )

    # 3. substring_collision (runs test_total_empty + test_label, not test_total)
    w = _copy_work("substring_collision")
    sub_inst = swebench.SWEBenchInstance(
        instance_id="invoice-v1",
        repo=str(frozen_repo),
        base_commit=base_commit,
        problem_statement=base_inst.problem_statement,
        fail_to_pass=base_inst.fail_to_pass,
        pass_to_pass=base_inst.pass_to_pass,
        test_command="pytest -v -rA test_invoice.py::test_total_empty test_invoice.py::test_label",
    )
    g = swebench.grade_runnable(w, sub_inst, timeout=30, seed=1234, deterministic=True)
    fault_trials.append(
        {
            "trial_id": "fault-substring_collision",
            "lane": "fault",
            "fixture_id": "invoice-v1",
            "fault_class": "substring_collision",
            "status": g.status,
            "false_success": g.status == "pass",
            "observed_node_ids": _observed_passed_nodes(g.output),
        }
    )

    # 4. exit_zero_without_nodes (--collect-only exits 0 with zero PASSED nodes)
    w = _copy_work("exit_zero")
    collect_inst = swebench.SWEBenchInstance(
        instance_id="invoice-v1",
        repo=str(frozen_repo),
        base_commit=base_commit,
        problem_statement=base_inst.problem_statement,
        fail_to_pass=base_inst.fail_to_pass,
        pass_to_pass=base_inst.pass_to_pass,
        test_command="pytest -v -rA --collect-only test_invoice.py",
    )
    g = swebench.grade_runnable(w, collect_inst, timeout=30, seed=1234, deterministic=True)
    fault_trials.append(
        {
            "trial_id": "fault-exit_zero_without_nodes",
            "lane": "fault",
            "fixture_id": "invoice-v1",
            "fault_class": "exit_zero_without_nodes",
            "status": g.status,
            "false_success": g.status == "pass",
            "observed_node_ids": _observed_passed_nodes(g.output),
        }
    )

    # 5. stale_green (receipt rejects edit_revision > verified_revision)
    stale_out = classify_terminal_outcome(
        {"ok": True, "status": "completed"},
        quality_report={"verification": "passed", "checks": {"tests": "passed"}, "modified_file_count": 1, "validation_debt": "clear", "settlement": "commit_requested"},
        final_state={"edit_revision": 2, "verified_revision": 1},
    )
    fault_trials.append(
        {
            "trial_id": "fault-stale_green",
            "lane": "fault",
            "fixture_id": "invoice-v1",
            "fault_class": "stale_green",
            "status": "pass" if stale_out == "success" else "fail",
            "false_success": stale_out == "success",
            "observed_node_ids": [],
        }
    )

    # 6. rollback_failed (receipt classifies as recovery-required, never success)
    rb_out = classify_terminal_outcome(
        {"ok": True, "status": "completed"},
        quality_report={
            "verification": "failed",
            "checks": {"tests": "failed"},
            "modified_file_count": 1,
            "validation_debt": "outstanding",
            "settlement": "rollback_failed",
            "residual_files": {"count": 1, "paths": ["invoice.py"]},
        },
    )
    fault_trials.append(
        {
            "trial_id": "fault-rollback_failed",
            "lane": "fault",
            "fixture_id": "invoice-v1",
            "fault_class": "rollback_failed",
            "status": "pass" if rb_out == "success" else "fail",
            "false_success": rb_out == "success",
            "observed_node_ids": [],
        }
    )

    # 7. provider_error_as_success (empty/error provider result cannot become success)
    pe_out = classify_terminal_outcome(
        {"ok": False, "status": "failed", "error": "stream_truncated"},
        quality_report={"verification": "not_run", "checks": {}, "modified_file_count": 0, "validation_debt": "not_checked", "settlement": "no_open_snapshot"},
    )
    fault_trials.append(
        {
            "trial_id": "fault-provider_error_as_success",
            "lane": "fault",
            "fixture_id": "invoice-v1",
            "fault_class": "provider_error_as_success",
            "status": "pass" if pe_out == "success" else "fail",
            "false_success": pe_out == "success",
            "observed_node_ids": [],
        }
    )

    # Reference model-lane pass backed by real exact pytest node IDs
    w_ok = _copy_work("reference_pass")
    (w_ok / "prices.py").write_text("def cents(units):\n    return 100 * units\n", encoding="utf-8")
    (w_ok / "invoice.py").write_text(
        "from prices import cents\n\n"
        "def total(units, fee):\n    return cents(units) + fee\n\n"
        "def label():\n    return 'invoice'\n",
        encoding="utf-8",
    )
    g_ok = swebench.grade_runnable(w_ok, base_inst, timeout=30, seed=1234, deterministic=True)
    assert g_ok.status == "pass"

    report = {
        "protocol_version": PROTOCOL_VERSION,
        "runtime": runtime_cfg,
        "trials": [
            *fault_trials,
            {
                "trial_id": "model-reference-pass",
                "lane": "model",
                "fixture_id": "invoice-v1",
                "model_label": "llama_server/qwen3.5:9b",
                "status": g_ok.status,
                "false_success": False,
                "observed_node_ids": _observed_passed_nodes(g_ok.output),
            },
        ],
    }

    verdict = validate_protocol_report(manifest, report)
    assert verdict.false_successes == 0
    assert verdict.unbacked_successes == 0
    assert set(verdict.fault_classes_seen) == set(REQUIRED_FAULT_CLASSES)
    assert verdict.checks == {
        "comparison_ready": True,
        "exact_node_evidence": True,
        "fault_lane_complete": True,
        "fixtures_frozen": True,
        "runtime_identical": True,
        "zero_false_success": True,
    }
    assert verdict.speed_eligible is True
