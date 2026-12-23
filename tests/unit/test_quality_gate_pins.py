"""Quality-gate constant pins (DP-14 quick wins).

Every budget/threshold a CI gate or ratchet test relies on is pinned here by
exact value so it cannot drift silently:

1. ``_LEGACY_FILE_CEILINGS`` and the default module-size limits in
   ``tests/unit/test_module_sizes.py``.
2. ``_MAX_XFAIL`` / ``_MAX_SKIP`` in ``scripts/check_test_budget.py``, plus
   the budget parser/gate behavior.
3. The coverage ``fail_under`` floor in ``pyproject.toml``.
4. CI structure: every ``python -m pytest`` invocation in
   ``.github/workflows/ci.yml`` must enforce ``--timeout=`` (explicit, pinned
   exception list only), and CI must actually invoke the budget script.

Changing a budget is a deliberate two-file edit: mechanism + this pin, in the
same commit that justifies it.
"""

import importlib.util
import tomllib
from pathlib import Path

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CI_PATH = _REPO_ROOT / ".github" / "workflows" / "ci.yml"
_PYPROJECT_PATH = _REPO_ROOT / "pyproject.toml"
_BUDGET_SCRIPT = _REPO_ROOT / "scripts" / "check_test_budget.py"
_MODULE_SIZES_TEST = _REPO_ROOT / "tests" / "unit" / "test_module_sizes.py"

# --- Pinned values (DP-14): change mechanism + pin together, deliberately. ---

_PINNED_NODE_DEFAULT_LIMIT = 600
_PINNED_REPO_DEFAULT_LIMIT = 800
_PINNED_LEGACY_FILE_CEILINGS: dict[str, int] = {
    "src/tools/_bash_safety.py": 990,
    "src/core/inference/adapters/openai_compat_adapter.py": 985,
    "src/tools/_file_io.py": 935,
    "src/core/orchestration/rollback_manager.py": 1123,
    "src/core/inference/adapters/ollama_adapter.py": 925,
    "src/core/inference/llm_manager.py": 910,
    "src/cli/doctor_cmd.py": 895,
    "src/core/indexing/lsp_client.py": 879,
    "src/core/messaging/event_types.py": 875,
    "src/core/memory/sqlite_session_store.py": 875,
    "src/tools/sandbox.py": 870,
    "src/tools/_registry.py": 845,
    "src/core/evaluation/scenario_evaluator.py": 830,
    "src/core/orchestration/orchestrator_helpers.py": 825,
    "src/core/config_loader.py": 820,
    "src/tools/todo_tools.py": 815,
    "src/tools/_edit_tools.py": 815,
    "src/core/orchestration/graph/runtime_policy.py": 810,
}
_PINNED_MAX_XFAIL = 10
_PINNED_MAX_SKIP = 56
_PINNED_COVERAGE_FLOOR = 75

# Jobs whose pytest steps are declined from the per-test --timeout pin.  The
# nightly live-provider job calls real providers whose per-test durations are
# unbounded; its job-level timeout-minutes caps the whole run instead.
_TIMEOUT_EXCEPTION_JOBS = {"live-provider-checks"}


def _load_module(path: Path, name: str):
    """Execute a non-test module/test file by path and return the module."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_module_size_ratchet_constants_pinned():
    mod = _load_module(_MODULE_SIZES_TEST, "test_module_sizes_pin_target")
    assert mod._NODE_DEFAULT_LIMIT == _PINNED_NODE_DEFAULT_LIMIT
    assert mod._REPO_DEFAULT_LIMIT == _PINNED_REPO_DEFAULT_LIMIT
    assert mod._LEGACY_FILE_CEILINGS == _PINNED_LEGACY_FILE_CEILINGS


def test_budget_constants_pinned():
    mod = _load_module(_BUDGET_SCRIPT, "check_test_budget_pin_target")
    assert mod._MAX_XFAIL == _PINNED_MAX_XFAIL
    assert mod._MAX_SKIP == _PINNED_MAX_SKIP


def test_coverage_floor_pinned():
    data = tomllib.loads(_PYPROJECT_PATH.read_text(encoding="utf-8"))
    report_cfg = data.get("tool", {}).get("coverage", {}).get("report", {})
    assert "fail_under" in report_cfg, (
        "pyproject.toml [tool.coverage.report] fail_under is missing"
    )
    assert report_cfg["fail_under"] == _PINNED_COVERAGE_FLOOR


def test_ci_invokes_budget_script():
    text = _CI_PATH.read_text(encoding="utf-8")
    assert "scripts/check_test_budget.py" in text


def _pytest_steps():
    """Yield (job_name, run_script) for every CI step that invokes pytest."""
    ci = yaml.safe_load(_CI_PATH.read_text(encoding="utf-8"))
    assert isinstance(ci, dict)
    jobs = ci.get("jobs") or {}
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        for step in job.get("steps") or []:
            if not isinstance(step, dict):
                continue
            script = step.get("run")
            if isinstance(script, str) and "python -m pytest" in script:
                yield str(job_name), script


def test_every_ci_pytest_step_enforces_per_test_timeout():
    missing = []
    jobs_seen = set()
    for job_name, script in _pytest_steps():
        jobs_seen.add(job_name)
        if job_name in _TIMEOUT_EXCEPTION_JOBS:
            continue
        if "--timeout=" not in script:
            missing.append(job_name)
    assert missing == [], (
        f"CI pytest steps missing --timeout=: {sorted(set(missing))}. "
        "Add the flag or move the job into the pinned exception list."
    )
    # The pinned exception list must not go stale: every exception job must
    # still exist and still invoke pytest.
    stale = _TIMEOUT_EXCEPTION_JOBS - jobs_seen
    assert stale == set(), (
        f"Timeout-pin exception jobs no longer run pytest: {sorted(stale)}"
    )


# --- Budget script behavior (scripts/check_test_budget.py) ---

_SUMMARY = "5229 passed, 51 skipped, 24 deselected, 3 xfailed, 1 xpassed in 301.02s (0:05:01)\n"


def test_budget_parser_reads_summary_counts():
    mod = _load_module(_BUDGET_SCRIPT, "check_test_budget_parser_target")
    assert mod.parse_counts(_SUMMARY) == {"xfailed": 3, "xpassed": 1, "skipped": 51}


def test_budget_parser_uses_last_occurrence():
    mod = _load_module(_BUDGET_SCRIPT, "check_test_budget_parser_last_target")
    noisy = "log line claiming 99 skipped mid-run\n" + _SUMMARY
    assert mod.parse_counts(noisy)["skipped"] == 51


def test_budget_gate_passes_within_budgets():
    mod = _load_module(_BUDGET_SCRIPT, "check_test_budget_ok_target")
    ok, report = mod.check_budgets(_SUMMARY)
    assert ok
    assert "ERROR" not in report


def test_budget_gate_fails_on_skip_blowup():
    mod = _load_module(_BUDGET_SCRIPT, "check_test_budget_skip_fail_target")
    ok, report = mod.check_budgets(f"1 passed, {_PINNED_MAX_SKIP + 1} skipped\n")
    assert not ok
    assert "skip count" in report


def test_budget_gate_fails_on_xfail_blowup():
    mod = _load_module(_BUDGET_SCRIPT, "check_test_budget_xfail_fail_target")
    ok, report = mod.check_budgets(f"1 passed, {_PINNED_MAX_XFAIL + 1} xfailed\n")
    assert not ok
    assert "xfail+xpass" in report


def test_budget_parser_reports_zero_without_summary():
    # A pytest run with no summary line yields zero counts; in CI the pytest
    # step itself fails first (non-zero exit), so the budget gate never sees
    # a crashed run as "within budget".
    mod = _load_module(_BUDGET_SCRIPT, "check_test_budget_empty_target")
    assert mod.parse_counts("no summary here\n") == {
        "xfailed": 0,
        "xpassed": 0,
        "skipped": 0,
    }
