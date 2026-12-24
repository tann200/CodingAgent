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
8. CI secret scan (DP-14 item 9): ``.gitleaks.toml`` extends the default
   ruleset (never vacuous) and every allowlist entry is path-AND-shape
   scoped (``condition = "and"`` with non-empty paths/regexes/description);
   the allowlist path inventory is frozen; live entries point at files that
   exist in the checkout and retired/gitignored ones stay in the frozen
   historical set (the CI history scan still needs them); the ``secret-scan``
   CI job downloads a version-pinned, sha256-verified gitleaks and scans git
   mode (tracked files/history, ``--redact``, explicit ``--exit-code 1``),
   and README/AGENTS.md document the scan.
 9. Pre-commit config (DP-14 item 8): ``.pre-commit-config.yaml`` pins the
   hook repos and revs (the ruff-pre-commit rev must equal the installed
   ruff version) and the ordered hook contracts (the three ruff hooks
   mirror the CI quality-job gates; the hygiene hooks keep diffs clean
   while preserving intentional Markdown hard line breaks);
   ``pre-commit`` ships in the ``[dev]`` extra and README/AGENTS.md carry
   the setup/run lines.
 10. Single gate entry point (DP-14 item 10): ``scripts/gates.py`` owns the
   canonical command table (frozen here: table, groups, repo-root
   normalization); the CI quality job calls it for its lint/type steps and
   duplicates no raw ruff/mypy command; AGENTS.md/README/TASKLIST point at
   it; the canonical pytest filter carries every live-provider and
   quarantine exclusion.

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

# --- DP-14 item 10: single gate entry point pins (slice 6) ---

_GATES_SCRIPT = _REPO_ROOT / "scripts" / "gates.py"

# Frozen canonical command table: gate name -> argv[1:] (argv[0] is
# sys.executable at run time).  Key order is the ``all`` execution order.
_PINNED_GATES_TABLE: dict[str, list[str]] = {
    "ruff": [
        "-m", "ruff", "check", "src", "tests", "tui",
        "--select=E,F,W", "--ignore=E501",
    ],
    "ruff-f821": [
        "-m", "ruff", "check", "src", "tests", "tui",
        "--isolated", "--select=F821", "--no-cache",
    ],
    "ruff-scoped": [
        "-m", "ruff", "check", "src", "tui", "--select=B,ASYNC,S",
    ],
    "mypy": [
        "-m", "mypy", "src", "tui/tui_src", "--ignore-missing-imports",
        "--follow-imports=silent", "--disable-error-code=import-untyped",
    ],
    "mypy-island": [
        "-m", "mypy", "src/core/messaging",
        "src/core/orchestration/pipeline", "src/core/security/redaction.py",
        "--ignore-missing-imports", "--follow-imports=silent",
        "--disallow-untyped-defs", "--strict-equality", "--warn-return-any",
        "--no-implicit-reexport", "--warn-unused-ignores",
    ],
    "pytest": [
        "-m", "pytest", "tests/unit", "tests/integration",
        "tests/integration_real", "tests/acceptance", "tests/e2e",
        "-p", "no:logging", "-m",
        "not real_llm and not lmstudio and not ollama "
        "and not strata and not basalt and not quarantine",
        "--timeout=60", "-o", "addopts=", "-q", "--tb=short",
    ],
}
_PINNED_GATES_GROUPS: dict[str, tuple[str, ...]] = {
    "lint": ("ruff", "ruff-f821", "ruff-scoped"),
    "types": ("mypy", "mypy-island"),
    "all": (
        "ruff", "ruff-f821", "ruff-scoped",
        "mypy", "mypy-island", "pytest",
    ),
}


def _load_gates():
    return _load_module(_GATES_SCRIPT, "gates_pin_target")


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
        (_GATES_SCRIPT, "gates.py"),
    ):
        text = path.read_text(encoding="utf-8")
        assert "--no-error-summary" not in text, (
            f"{label} still suppresses the mypy error summary"
        )


def test_mypy_island_gate_flags_pinned():
    """Every strict flag of the island gate stays in the canonical table."""
    island_cmd = " ".join(_load_gates().GATES["mypy-island"])
    for flag in _ISLAND_FLAGS:
        assert flag in island_cmd, (
            f"island gate lost {flag} in scripts/gates.py"
        )


def test_mypy_island_gate_covers_island_paths():
    """The island gate must check exactly the typed-core paths, not a subset."""
    island_args = " ".join(_load_gates().GATES["mypy-island"])
    for path in _ISLAND_PATHS:
        assert path in island_args, f"island gate does not cover {path}"


# --- Item 6: scoped ruff B/ASYNC/S gate pins (DP-14 slice 2) ---

# The scoped gate command line; lives in exactly one place — the canonical
# scripts/gates.py table (the docs point at the entry point instead of
# repeating commands, DP-14 item 10).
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
    """The scoped B/ASYNC/S ruff gate stays in the canonical table.

    The docs point at scripts/gates.py as the single entry point (pinned
    by test_gate_docs_point_at_gates_entry_point); the command itself
    lives in exactly one place: the frozen table.
    """
    scoped_cmd = " ".join(_load_gates().GATES["ruff-scoped"][1:])
    assert _SCOPED_RUFF_CMDLINE in scoped_cmd, (
        "scoped ruff gate missing in scripts/gates.py"
    )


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
    """The canonical pytest gate filter excludes quarantine and every
    live-provider marker (DP-14 items 7 and 10).

    The docs point at scripts/gates.py instead of repeating the command
    (test_gate_docs_point_at_gates_entry_point), so the filter itself is
    checked where it lives: the frozen table.
    """
    pytest_argv = " ".join(_load_gates().GATES["pytest"])
    for exclusion in (
        "not real_llm", "not lmstudio", "not ollama",
        "not strata", "not basalt", "not quarantine",
    ):
        assert exclusion in pytest_argv, (
            f"canonical pytest gate filter is missing '{exclusion}' "
            "(DP-14 item 7)"
        )


# --- DP-14 item 9: CI secret-scanning pins ---

_GITLEAKS_CONFIG_PATH = _REPO_ROOT / ".gitleaks.toml"

# Version-pinned gitleaks release artifact used by the CI secret-scan job
# (linux_x64 tarball from the official GitHub release).  The job verifies
# this sha256 before extraction; bumping the version is a deliberate
# two-file edit (ci.yml + this pin) after re-deriving the allowlist scan.
_PINNED_GITLEAKS_VERSION = "8.30.1"
_PINNED_GITLEAKS_LINUX_SHA256 = (
    "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb"
)

# Frozen allowlist inventory (DP-14 item 9): every `paths` regex in
# .gitleaks.toml.  Each entry is a triaged false-positive family scoped by
# path AND shape (condition = "and"); a new synthetic fixture that trips a
# rule is a deliberate two-file edit (config entry + this pin), the same
# discipline as the frozen S603/S607 deferral inventory.
_PINNED_GITLEAKS_ALLOWLIST_PATHS = frozenset(
    {
        r"\.codingAgent/repo_index_meta\.json",
        r"src/config/agent-brain/skills/security_review\.md",
        r"src/core/security/redaction\.py",
        r"tests/e2e/test_tui_user_journeys\.py",
        r"tests/integration/dp6_crash_child\.py",
        r"tests/integration/test_crud_live\.py",
        r"tests/integration/test_dp6_crash_recovery_integration\.py",
        r"tests/integration/test_dp6_cross_process_crash\.py",
        r"tests/integration/test_pipeline_mock\.py",
        r"tests/unit/orchestration/test_pipeline_orchestration\.py",
        r"tests/unit/test_advanced_memory\.py",
        r"tests/unit/test_audit_2026_12_02_remediation\.py",
        r"tests/unit/test_audit_phase0_security\.py",
        r"tests/unit/test_dp10_headless_redaction_sinks\.py",
        r"tests/unit/test_dp10_outcome_classifier_parity\.py",
        r"tests/unit/test_dp10_session_state_persistence\.py",
        r"tests/unit/test_dp4_init_failure\.py",
        r"tests/unit/test_dp6_durable_sqlite_state\.py",
        r"tests/unit/test_ergonomics_and_headless\.py",
        r"tests/unit/test_memory_provenance\.py",
        r"tests/unit/test_phase2_item4_memory_provenance\.py",
        r"tests/unit/test_repo_indexer\.py",
        r"tests/unit/test_secret_redaction\.py",
        r"tests/unit/test_secret_redaction_bypasses\.py",
        r"tests/unit/test_spec20_reliability_safety\.py",
        r"tests/unit/test_task04_trust_and_sandbox_bypasses\.py",
        r"tests/unit/test_task17_eval_otel_ci\.py",
        r"tests/unit/test_task35_gguf_header\.py",
        r"tests/unit/test_task36_ergonomics_and_headless\.py",
        r"tests/unit/test_trust_and_sandbox_bypasses\.py",
    }
)

# Paths whose file is no longer in the checkout (renamed/deleted test files)
# or is a gitignored runtime artifact.  The CI scan covers full git history,
# so these entries stay necessary for the commits that still contain them;
# they are frozen here so a retired path cannot silently accumulate.
_PINNED_GITLEAKS_HISTORICAL_PATHS = frozenset(
    {
        r"\.codingAgent/repo_index_meta\.json",
        r"tests/integration/test_crud_live\.py",
        r"tests/integration/test_pipeline_mock\.py",
        r"tests/unit/test_advanced_memory\.py",
        r"tests/unit/test_phase2_item4_memory_provenance\.py",
        r"tests/unit/test_task04_trust_and_sandbox_bypasses\.py",
        r"tests/unit/test_task17_eval_otel_ci\.py",
        r"tests/unit/test_task35_gguf_header\.py",
        r"tests/unit/test_task36_ergonomics_and_headless\.py",
    }
)
# Gitignored runtime paths are never checked against the checkout disk state
# (they exist only on machines where the agent has run).
_PINNED_GITLEAKS_RUNTIME_PATHS = frozenset({r"\.codingAgent/repo_index_meta\.json"})


def _load_gitleaks_config():
    text = _GITLEAKS_CONFIG_PATH.read_text(encoding="utf-8")
    return tomllib.loads(text)


def test_gitleaks_config_non_vacuous_and_scoped():
    """The secret-scan config must extend defaults and scope every suppression.

    A vacuous config (default rules replaced/emptied) or a blanket allowlist
    (empty paths/regexes, no ``condition = "and"``) would make the CI scan
    pass while missing real secrets; both fail here.
    """
    data = _load_gitleaks_config()
    extend = data.get("extend") or {}
    assert extend.get("useDefault") is True, (
        ".gitleaks.toml must keep [extend] useDefault = true so the default "
        "ruleset stays active (DP-14 item 9)"
    )
    allowlists = data.get("allowlists") or []
    assert allowlists, ".gitleaks.toml has no allowlist entries"
    for entry in allowlists:
        desc = str(entry.get("description") or "").strip()
        assert desc, f"allowlist entry without description: {entry.get('paths')}"
        assert entry.get("condition") == "and", (
            f"allowlist entry must use condition = 'and' (path-AND-shape "
            f"scoping), got {entry.get('condition')!r}: {desc}"
        )
        paths = entry.get("paths") or []
        regexes = entry.get("regexes") or []
        assert paths and all(str(p).strip() for p in paths), (
            f"allowlist entry without concrete paths would suppress "
            f"globally: {desc}"
        )
        assert regexes and all(str(r).strip() for r in regexes), (
            f"allowlist entry without shape regexes would suppress "
            f"globally: {desc}"
        )


def test_gitleaks_allowlist_inventory_frozen():
    """The allowlist path inventory must match the frozen pin exactly.

    Adding, removing or re-scoping a suppression is a deliberate two-file
    edit (.gitleaks.toml + this pin) in the same commit that justifies it.
    """
    data = _load_gitleaks_config()
    actual = {
        pattern
        for entry in data.get("allowlists") or []
        for pattern in entry.get("paths") or []
    }
    assert actual == _PINNED_GITLEAKS_ALLOWLIST_PATHS, (
        "gitleaks allowlist inventory drifted: "
        f"{sorted(actual ^ _PINNED_GITLEAKS_ALLOWLIST_PATHS)}"
    )


def test_gitleaks_allowlist_paths_stay_honest():
    """Live entries point at checkout files; retired ones stay classified.

    Every non-historical, non-runtime path must resolve to a file that
    exists in the checkout (a stale entry for a deleted/renamed file is
    dead weight); every frozen historical path except gitignored runtime
    artifacts must NOT exist (if it comes back, reclassify it
    deliberately).  The CI history scan still needs the historical entries,
    so they are kept, frozen.
    """
    data = _load_gitleaks_config()
    for entry in data.get("allowlists") or []:
        for pattern in entry.get("paths") or []:
            if pattern in _PINNED_GITLEAKS_RUNTIME_PATHS:
                continue
            # These path regexes escape only dots; unescape to the literal.
            literal = pattern.replace(r"\.", ".")
            exists = (_REPO_ROOT / literal).is_file()
            if pattern in _PINNED_GITLEAKS_HISTORICAL_PATHS:
                assert not exists, (
                    f"gitleaks allowlist path {pattern} is classified as "
                    "historical but exists in the checkout; if the file is "
                    "back, move it out of the historical pin deliberately"
                )
            else:
                assert exists, (
                    f"gitleaks allowlist path {pattern} does not exist in "
                    "the checkout; if the file was renamed/deleted, move "
                    "the entry into the frozen historical set deliberately"
                )


def test_ci_secret_scan_job_pinned():
    """The secret-scan job stays wired: pinned artifact, git mode, redaction.

    Pins: job present with a bounded timeout; full-history checkout; the
    version-pinned, sha256-verified gitleaks download; the repo config;
    git-mode ``detect`` (never ``--no-git``, which would scan untracked
    build artifacts); ``--redact`` so a future finding cannot leak into
    the CI log; and an explicit non-zero exit code on findings.
    """
    ci = yaml.safe_load(_CI_PATH.read_text(encoding="utf-8"))
    assert isinstance(ci, dict)
    job = (ci.get("jobs") or {}).get("secret-scan")
    assert isinstance(job, dict), "ci.yml is missing the secret-scan job (DP-14 item 9)"
    assert isinstance(job.get("timeout-minutes"), int), (
        "secret-scan job must carry a timeout-minutes bound"
    )
    steps = job.get("steps") or []
    checkout = steps[0] if steps else {}
    assert (checkout.get("with") or {}).get("fetch-depth") == 0, (
        "secret-scan checkout must use fetch-depth: 0 so the scan covers "
        "full history, not the shallow default"
    )
    scripts = [s.get("run") for s in steps if isinstance(s.get("run"), str)]
    assert scripts, "secret-scan job has no run step"
    script = "\n".join(scripts)
    assert _PINNED_GITLEAKS_VERSION in script, (
        f"secret-scan must download gitleaks v{_PINNED_GITLEAKS_VERSION}"
    )
    assert _PINNED_GITLEAKS_LINUX_SHA256 in script, (
        "secret-scan must verify the gitleaks artifact sha256 before use"
    )
    assert ".gitleaks.toml" in script, "secret-scan must use the repo config"
    assert "gitleaks detect" in script and "--no-git" not in script, (
        "secret-scan must run gitleaks in git mode (tracked files/history)"
    )
    assert "--redact" in script, "secret-scan must redact findings from logs"
    assert "--exit-code 1" in script, (
        "secret-scan must fail the job explicitly on findings"
    )


def test_secret_scan_docs_mention_gitleaks():
    """README documents the CI scan; AGENTS.md carries the scoping rule."""
    readme = _README_PATH.read_text(encoding="utf-8")
    assert "gitleaks" in readme, (
        "README must document the CI gitleaks secret scan (DP-14 item 9)"
    )
    agents = _AGENTS_PATH.read_text(encoding="utf-8")
    assert ".gitleaks.toml" in agents, (
        "AGENTS.md must carry the .gitleaks.toml allowlist-scoping rule "
        "(DP-14 item 9)"
    )


# ---------------------------------------------------------------------------
# DP-14 item 8: pre-commit configuration pins (slice 5).
# ---------------------------------------------------------------------------

_PRECOMMIT_CONFIG_PATH = _REPO_ROOT / ".pre-commit-config.yaml"

# Frozen hook-repository revisions.  The ruff rev must equal the installed
# ruff version (dev dependency ``ruff==0.12.0``): a dev-dependency bump is
# a deliberate multi-place edit (pyproject + config rev + this pin).
_PINNED_PRECOMMIT_REPOS = {
    "https://github.com/astral-sh/ruff-pre-commit": "v0.12.0",
    "https://github.com/pre-commit/pre-commit-hooks": "v6.0.0",
}

# Frozen ordered hook contracts: (repo, id, args, files).  The three ruff
# hooks mirror the CI quality-job gate commands; the hygiene hooks keep
# diffs clean without touching intentional Markdown hard line breaks.
# Note: every args list must be YAML-quoted per element — an unquoted
# flow sequence splits on commas (``[--select=E,F,W]`` becomes three args
# and the bare tokens become phantom file paths, ruff E902).
_PINNED_PRECOMMIT_HOOK_CONTRACTS = [
    (
        "https://github.com/astral-sh/ruff-pre-commit", "ruff",
        ("--select=E,F,W", "--ignore=E501"), "^(src|tests|tui)/",
    ),
    (
        "https://github.com/astral-sh/ruff-pre-commit", "ruff",
        ("--isolated", "--select=F821"), "^(src|tests|tui)/",
    ),
    (
        "https://github.com/astral-sh/ruff-pre-commit", "ruff",
        ("--select=B,ASYNC,S",), "^(src|tui)/",
    ),
    (
        "https://github.com/pre-commit/pre-commit-hooks", "trailing-whitespace",
        ("--markdown-linebreak-ext=md",), None,
    ),
    (
        "https://github.com/pre-commit/pre-commit-hooks", "end-of-file-fixer",
        (), None,
    ),
    (
        "https://github.com/pre-commit/pre-commit-hooks", "check-yaml",
        (), None,
    ),
    (
        "https://github.com/pre-commit/pre-commit-hooks", "check-toml",
        (), None,
    ),
]


def test_precommit_config_pinned():
    """Repos, revs and hook contracts stay exactly as frozen.

    The ruff hook rev must equal the installed ruff version so hook
    verdicts equal gate verdicts on the contributor machine; any added,
    removed or re-scoped hook fails here until the pin is updated in the
    same deliberate edit.
    """
    config = yaml.safe_load(_PRECOMMIT_CONFIG_PATH.read_text(encoding="utf-8"))
    assert isinstance(config, dict)
    repos = config.get("repos") or []
    assert isinstance(repos, list) and repos
    revs = {
        str(entry.get("repo")): str(entry.get("rev"))
        for entry in repos
        if isinstance(entry, dict)
    }
    assert revs == _PINNED_PRECOMMIT_REPOS, (
        f"pre-commit repos/revs drifted: {revs}"
    )
    version = subprocess.run(
        [sys.executable, "-m", "ruff", "--version"],
        capture_output=True, text=True, timeout=60,
    ).stdout.split()
    assert version, "could not read the installed ruff version"
    assert (
        revs["https://github.com/astral-sh/ruff-pre-commit"]
        == f"v{version[-1]}"
    ), "ruff-pre-commit rev must equal the installed ruff version"
    actual = [
        (
            str(entry.get("repo")),
            str(hook.get("id")),
            tuple(str(a) for a in hook.get("args") or []),
            hook.get("files"),
        )
        for entry in repos
        if isinstance(entry, dict)
        for hook in entry.get("hooks") or []
    ]
    assert actual == _PINNED_PRECOMMIT_HOOK_CONTRACTS, (
        "pre-commit hook contracts drifted: "
        f"{sorted(set(map(str, actual)) ^ set(map(str, _PINNED_PRECOMMIT_HOOK_CONTRACTS)))}"
    )


def test_precommit_dev_dependency_and_docs_pinned():
    """pre-commit ships in [dev] and the docs carry the setup/run lines."""
    data = tomllib.loads(_PYPROJECT_PATH.read_text(encoding="utf-8"))
    dev = (
        data.get("project", {})
        .get("optional-dependencies", {})
        .get("dev", [])
    )
    assert any(str(dep).startswith("pre-commit") for dep in dev), (
        "pre-commit must be a dev dependency so `pip install -e '.[dev]'` "
        "provides the local gates (DP-14 item 8)"
    )
    for path, token in (
        (_README_PATH, "pre-commit"),
        (_AGENTS_PATH, "pre-commit install"),
    ):
        text = path.read_text(encoding="utf-8")
        assert token in text, (
            f"{path.name} is missing the pre-commit '{token}' guidance "
            "(DP-14 item 8)"
        )


# ---------------------------------------------------------------------------
# DP-14 item 10: single gate entry point pins (slice 6).
# ---------------------------------------------------------------------------


def test_gates_command_table_pinned():
    """The canonical gate table, groups and repo-root normalization stay frozen."""
    mod = _load_gates()
    assert Path(mod.REPO_ROOT) == _REPO_ROOT
    table = {name: argv[1:] for name, argv in mod.GATES.items()}
    assert table == _PINNED_GATES_TABLE, (
        "scripts/gates.py command table drifted from the pin"
    )
    assert all(argv[0] == sys.executable for argv in mod.GATES.values())
    assert mod.GROUPS == _PINNED_GATES_GROUPS, (
        "scripts/gates.py gate groups drifted from the pin"
    )


def test_ci_quality_job_calls_gates_entry_point():
    """The CI quality job calls the shared entry point, no duplicated commands."""
    ci = yaml.safe_load(_CI_PATH.read_text(encoding="utf-8"))
    assert isinstance(ci, dict)
    job = (ci.get("jobs") or {}).get("quality")
    assert isinstance(job, dict), "ci.yml quality job missing"
    scripts = [
        step.get("run")
        for step in job.get("steps") or []
        if isinstance(step, dict) and isinstance(step.get("run"), str)
    ]
    joined = "\n".join(scripts)
    assert "scripts/gates.py lint" in joined, (
        "quality job must run the lint gates through scripts/gates.py"
    )
    assert "scripts/gates.py types" in joined, (
        "quality job must run the type gates through scripts/gates.py"
    )
    for script in scripts:
        assert (
            "python -m ruff" not in script
            and "python -m mypy" not in script
        ), (
            "quality job still duplicates a raw ruff/mypy gate command; "
            "scripts/gates.py is the single entry point (DP-14 item 10)"
        )


def test_gate_docs_point_at_gates_entry_point():
    """AGENTS.md, README and TASKLIST point at the single entry point."""
    for path in (_AGENTS_PATH, _README_PATH, _TASKLIST_PATH):
        text = path.read_text(encoding="utf-8")
        assert "scripts/gates.py" in text, (
            f"{path.name} must point at scripts/gates.py (DP-14 item 10 "
            "single gate entry point)"
        )
