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
5. mypy gate shape (DP-14 item 5): the repo-wide gate must keep the error
   summary visible (no ``--no-error-summary``), and the strict-island gate
   (typed core: messaging, pipeline, redaction) must keep its full flag set
   and island path coverage in CI, README, and AGENTS.md.
6. Scoped ruff gate (DP-14 item 6): the ``B,ASYNC,S`` gate command stays in
   CI, README, and AGENTS.md, the gate runs clean on the current tree, and
   the legacy deferral inventory in ``pyproject.toml``
   ``[tool.ruff.lint.per-file-ignores]`` is frozen.
7. Flake quarantine (DP-14 item 7): the ``quarantine`` marker is registered
   in ``pytest.ini``; the quarantine inventory under ``tests/`` is frozen and
   every marker passes the conftest expiry gate (valid ``expires=``/
   ``reason=``, window <= 120 days); every CI pytest step that filters with
   ``-m`` also excludes ``quarantine``, and the AGENTS.md/README/TASKLIST
   gate commands carry the exclusion.

Changing a budget is a deliberate two-file edit: mechanism + this pin, in the
same commit that justifies it.
"""

import ast
import configparser
import importlib.util
import re
import subprocess
import sys
import tomllib
from datetime import date, timedelta
from pathlib import Path

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CI_PATH = _REPO_ROOT / ".github" / "workflows" / "ci.yml"
_PYPROJECT_PATH = _REPO_ROOT / "pyproject.toml"
_README_PATH = _REPO_ROOT / "README.md"
_BUDGET_SCRIPT = _REPO_ROOT / "scripts" / "check_test_budget.py"
_MODULE_SIZES_TEST = _REPO_ROOT / "tests" / "unit" / "test_module_sizes.py"
_PYTEST_INI_PATH = _REPO_ROOT / "pytest.ini"
_CONFTEST_PATH = _REPO_ROOT / "tests" / "conftest.py"
_AGENTS_PATH = _REPO_ROOT / "AGENTS.md"
_TASKLIST_PATH = _REPO_ROOT / "docs" / "TASKLIST.md"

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
_PINNED_QUARANTINE_MAX_WINDOW_DAYS = 120

# Frozen quarantine inventory (DP-14 item 7): (repo-relative path, decorated
# name) for every @pytest.mark.quarantine under tests/.  Adding one is a
# deliberate two-file edit: marker (with valid expires= and reason=) + this
# pin, same commit.
_PINNED_QUARANTINE_INVENTORY = {
    (
        "tests/e2e/test_tui_session_journeys.py",
        "test_restart_search_fork_resume_and_delete",
    ),
    (
        "tests/e2e/test_tui_user_journeys.py",
        "test_copilot_cancel_and_disconnect_retry",
    ),
}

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


# --- Item 5: mypy gate shape pins (DP-14 slice 2) ---

# Strict-island flag set (DP-14 item 5).  The island is the typed core
# (messaging, pipeline, redaction); these flags make untyped defs, Any
# returns, implicit re-exports, and stale type: ignore comments errors, so
# the island cannot silently drift back to untyped status.
_ISLAND_FLAGS = (
    "--disallow-untyped-defs",
    "--strict-equality",
    "--warn-return-any",
    "--no-implicit-reexport",
    "--warn-unused-ignores",
)
_ISLAND_PATHS = (
    "src/core/messaging",
    "src/core/orchestration/pipeline",
    "src/core/security/redaction.py",
)


def test_mypy_repo_wide_gate_keeps_error_summary():
    """The repo-wide mypy gate must NOT pass --no-error-summary.

    DP-14 item 5: --no-error-summary hid the per-run error count behind the
    exit code.  The exit code is still the gate, but the summary stays so a
    failing run is diagnosable without re-running locally.
    """
    for path, label in (
        (_CI_PATH, "ci.yml"),
        (_README_PATH, "README.md"),
        (_REPO_ROOT / "AGENTS.md", "AGENTS.md"),
    ):
        text = path.read_text(encoding="utf-8")
        assert "--no-error-summary" not in text, (
            f"{label} still suppresses the mypy error summary"
        )


def test_mypy_island_gate_flags_pinned():
    """Every strict flag of the island gate stays in CI, README, and AGENTS.md."""
    for path, label in (
        (_CI_PATH, "ci.yml"),
        (_README_PATH, "README.md"),
        (_REPO_ROOT / "AGENTS.md", "AGENTS.md"),
    ):
        text = path.read_text(encoding="utf-8")
        for flag in _ISLAND_FLAGS:
            assert flag in text, f"island gate lost {flag} in {label}"


def test_mypy_island_gate_covers_island_paths():
    """The island gate must check exactly the typed-core paths, not a subset."""
    text = _CI_PATH.read_text(encoding="utf-8")
    for path in _ISLAND_PATHS:
        assert path in text, f"island gate does not cover {path}"


# --- Item 6: scoped ruff B/ASYNC/S gate pins (DP-14 slice 2) ---

# The scoped gate command line; must stay in CI, README, and AGENTS.md.
_SCOPED_RUFF_CMDLINE = "ruff check src tui --select=B,ASYNC,S"
_SCOPED_RUFF_ARGS = ("src", "tui", "--select=B,ASYNC,S")

# Frozen deferral inventory for the scoped gate (DP-14 item 6).  S110/S112
# (try-except-pass / except-without-logging) are deferred by blanket glob
# because per-site remediation is out of scope for this slice; S603/S607
# (subprocess untrusted input / partial executable path) are enumerated per
# file so new violations in unlisted files still fail the gate.  Changing
# pyproject.toml and this pin is a deliberate two-file edit.
_PINNED_S_GLOB_IGNORES: dict[str, set[str]] = {
    "src/**": {"S110", "S112"},
    "tui/**": {"E741", "E402", "S110", "S112"},
}
_PINNED_S603_S607_FILE_IGNORES: dict[str, set[str]] = {
    "src/cli/_helpers.py": {"S607"},
    "src/cli/diff_cmd.py": {"S603", "S607"},
    "src/cli/headless_stream.py": {"S603", "S607"},
    "src/cli/local_launch_cmd.py": {"S603"},
    "src/cli/ticket_loop.py": {"S603", "S607"},
    "src/core/evaluation/comparison_protocol.py": {"S603", "S607"},
    "src/core/evaluation/swebench.py": {"S603", "S607"},
    "src/core/inference/hardware_capability_profile.py": {"S603", "S607"},
    "src/core/orchestration/instruction_loader.py": {"S603", "S607"},
    "src/core/orchestration/orchestrator_helpers.py": {"S607"},
    "src/core/orchestration/session_manager.py": {"S603", "S607"},
    "src/core/orchestration/tool_hooks.py": {"S603"},
    "src/core/orchestration/work_summary.py": {"S603", "S607"},
    "src/tools/_bash_exec.py": {"S603"},
    "src/tools/_file_io.py": {"S603", "S607"},
    "src/tools/_sandbox_macos.py": {"S603"},
    "src/tools/_sandbox_windows.py": {"S603"},
    "src/tools/file_lock.py": {"S607"},
    "src/tools/lint_dispatch.py": {"S603"},
    "src/tools/sandbox.py": {"S603"},
    "tui/tui_src/ui/_app_session_mixin.py": {"S607"},
    "tui/tui_src/ui/_bridge_subscriptions.py": {"S603", "S607"},
    "tui/tui_src/ui/screens/session_screen.py": {"S603", "S607"},
}


def test_scoped_ruff_gate_command_pinned():
    """The scoped B/ASYNC/S ruff gate stays in CI, README, and AGENTS.md."""
    for path, label in (
        (_CI_PATH, "ci.yml"),
        (_README_PATH, "README.md"),
        (_REPO_ROOT / "AGENTS.md", "AGENTS.md"),
    ):
        text = path.read_text(encoding="utf-8")
        assert _SCOPED_RUFF_CMDLINE in text, f"scoped ruff gate missing in {label}"


def test_scoped_ruff_gate_runs_clean():
    """The scoped gate must exit 0 on the current tree — exit code is the gate."""
    result = subprocess.run(
        [sys.executable, "-m", "ruff", "check", *_SCOPED_RUFF_ARGS],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_scoped_ruff_deferral_inventory_pinned():
    """S-rule per-file-ignores in pyproject must match the frozen inventory.

    Every per-file-ignore entry that ignores any S rule must appear in this
    inventory exactly — no new keys, no extra rules — so the scoped gate
    stays strict for new violations outside the deferred legacy set.
    """
    data = tomllib.loads(_PYPROJECT_PATH.read_text(encoding="utf-8"))
    ignores = (
        data.get("tool", {}).get("ruff", {}).get("lint", {}).get("per-file-ignores", {})
    )
    s_entries = {
        pattern: set(rules)
        for pattern, rules in ignores.items()
        if any(str(rule).startswith("S") for rule in rules)
    }
    expected = {**_PINNED_S_GLOB_IGNORES, **_PINNED_S603_S607_FILE_IGNORES}
    assert s_entries == expected, (
        "S-rule deferral inventory drifted from the frozen pin: "
        f"changed/unexpected entries {sorted(set(s_entries) ^ set(expected))}; "
        "update pyproject.toml and this pin together, deliberately."
    )


# --- DP-14 item 7: flake quarantine pins ---


def _load_conftest():
    """Load tests/conftest.py by path.

    Module-level side effects are safe: the conftest's import-time work is
    the repo-root ``sys.path`` insert; HOME swapping happens in hooks that
    only pytest itself calls.
    """
    return _load_module(_CONFTEST_PATH, "conftest_pin_target")


def _dotted_name(node):
    """Return the dotted name of a decorator node (unwrapping Call), else None."""
    target = node.func if isinstance(node, ast.Call) else node
    parts = []
    while isinstance(target, ast.Attribute):
        parts.append(target.attr)
        target = target.value
    if isinstance(target, ast.Name):
        parts.append(target.id)
        return ".".join(reversed(parts))
    return None


def _literal_kwargs(dec):
    """Extract literal expires/reason kwargs from a quarantine decorator."""
    if not isinstance(dec, ast.Call):
        return {}
    kwargs = {}
    for kw in dec.keywords:
        if kw.arg is None:
            continue
        try:
            kwargs[kw.arg] = ast.literal_eval(kw.value)
        except (ValueError, TypeError):
            kwargs[kw.arg] = None  # non-literal; the validity check flags it
    return kwargs


def _scan_quarantine_decorators():
    """AST-scan tests/ for ``pytest.mark.quarantine`` usage.

    Returns ``(entries, inventory)``: entries are ``(nodeid, kwargs)`` pairs
    feedable to the conftest expiry gate; inventory is the set of
    ``(repo-relative path, decorated name)`` pairs to freeze.  Module-level
    ``pytestmark = pytest.mark.quarantine(...)`` applies to every test in the
    module and is recorded as ``("<path>::<module>", ...)``.
    """
    entries = []
    inventory = set()
    for path in sorted((_REPO_ROOT / "tests").rglob("*.py")):
        rel = path.relative_to(_REPO_ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(
                node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
            ):
                for dec in node.decorator_list:
                    if _dotted_name(dec) == "pytest.mark.quarantine":
                        entries.append((f"{rel}::{node.name}", _literal_kwargs(dec)))
                        inventory.add((rel, node.name))
            elif isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "pytestmark"
                for t in node.targets
            ):
                exprs = (
                    node.value.elts
                    if isinstance(node.value, (ast.List, ast.Tuple))
                    else [node.value]
                )
                match = next(
                    (e for e in exprs if _dotted_name(e) == "pytest.mark.quarantine"),
                    None,
                )
                if match is not None:
                    entries.append((f"{rel}::<module>", _literal_kwargs(match)))
                    inventory.add((rel, "<module pytestmark>"))
    return entries, inventory


def test_quarantine_marker_registered_in_pytest_ini():
    """The quarantine marker must be registered so a typo'd marker fails fast."""
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(_PYTEST_INI_PATH, encoding="utf-8")
    markers_text = parser.get("pytest", "markers", fallback="")
    names = {
        line.split(":", 1)[0].strip()
        for line in markers_text.splitlines()
        if line.strip()
    }
    assert "quarantine" in names, (
        "pytest.ini markers registry is missing 'quarantine' (DP-14 item 7)"
    )


def test_quarantine_expiry_helper_pinned():
    """The conftest expiry gate: window cap constant and hook presence."""
    conftest = _load_conftest()
    assert (
        conftest._QUARANTINE_MAX_WINDOW_DAYS == _PINNED_QUARANTINE_MAX_WINDOW_DAYS
    ), "conftest quarantine window cap drifted from the pin"
    hook = getattr(conftest, "pytest_collection_modifyitems", None)
    assert callable(hook), (
        "tests/conftest.py must define pytest_collection_modifyitems so every "
        "pytest run validates quarantine markers (DP-14 item 7)"
    )


def test_quarantine_inventory_frozen_and_expiry_valid():
    """Frozen quarantine inventory + every current marker passes the gate.

    Adding a quarantine outside the pin, or shipping one with a missing /
    malformed / expired / over-long-window ``expires=`` or ``reason=``, fails
    here and in every pytest run via the conftest hook.
    """
    entries, inventory = _scan_quarantine_decorators()
    assert inventory == _PINNED_QUARANTINE_INVENTORY, (
        "quarantine inventory drifted: "
        f"{sorted(inventory ^ _PINNED_QUARANTINE_INVENTORY)}; "
        "update the marker and this pin together, deliberately."
    )
    conftest = _load_conftest()
    violations = conftest._quarantine_violations(entries, date.today())
    assert violations == [], (
        "quarantine marker violations in the current tree: "
        + "; ".join(violations)
    )


def test_quarantine_violations_helper_behavior():
    """Synthetic entries through the pure helper: fixed today, deterministic."""
    check = _load_conftest()._quarantine_violations
    today = date(2026, 12, 23)
    ok_expires = (today + timedelta(days=30)).isoformat()

    # Valid marker: no violation.
    valid = {"expires": ok_expires, "reason": "flake under repair"}
    assert check([("a::t", valid)], today) == []
    # Boundary: expires == today is the last allowed day.
    assert check([("a::t", {"expires": today.isoformat(), "reason": "r"})], today) == []
    # Expired: today > expires fails.
    expired = check(
        [("a::t", {"expires": (today - timedelta(days=1)).isoformat(), "reason": "r"})],
        today,
    )
    assert len(expired) == 1 and "expired" in expired[0]
    # Window cap: today + 120 is allowed, + 121 violates.
    at_cap = {"expires": (today + timedelta(days=120)).isoformat(), "reason": "r"}
    assert check([("a::t", at_cap)], today) == []
    capped = check(
        [("a::t", {"expires": (today + timedelta(days=121)).isoformat(), "reason": "r"})],
        today,
    )
    assert len(capped) == 1 and "cap" in capped[0]
    # Missing/malformed expires fails with an expires= message.
    for bad in (None, "not-a-date", "23-03-2027", 20270323):
        violations = check([("a::t", {"expires": bad, "reason": "r"})], today)
        assert len(violations) == 1 and "expires" in violations[0], bad
    # Missing/empty/non-string reason fails with a reason= message.
    for bad_kwargs in (
        {"expires": ok_expires},
        {"expires": ok_expires, "reason": "   "},
        {"expires": ok_expires, "reason": 123},
    ):
        violations = check([("a::t", bad_kwargs)], today)
        assert len(violations) == 1 and "reason" in violations[0], bad_kwargs
    # Both kwargs missing: two violations, fail closed.
    assert len(check([("a::t", {})], today)) == 2


def test_ci_marker_filtered_pytest_steps_exclude_quarantine():
    """Every CI pytest step with a -m marker filter also excludes quarantine.

    Steps without -m (benchmarks, integration-real, live-provider) are not
    affected by the rule.  The regex matches only a quoted marker filter
    (``-m "..."`` / ``-m '...'``), never ``python -m pytest``.
    """
    marker_filter = re.compile(r"""-m\s+["']""")
    offenders = []
    for job_name, script in _pytest_steps():
        if marker_filter.search(script) and "not quarantine" not in script:
            offenders.append(job_name)
    assert offenders == [], (
        "CI pytest steps filtering with -m but missing 'not quarantine': "
        f"{sorted(set(offenders))} (DP-14 item 7)"
    )


def test_gate_docs_carry_quarantine_exclusion():
    """AGENTS.md, README, and TASKLIST gate commands exclude quarantine."""
    for path in (_AGENTS_PATH, _README_PATH, _TASKLIST_PATH):
        text = path.read_text(encoding="utf-8")
        assert "and not quarantine" in text, (
            f"{path.name} gate command is missing 'and not quarantine' "
            "(DP-14 item 7)"
        )
