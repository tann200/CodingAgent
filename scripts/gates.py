#!/usr/bin/env python3
"""Single local quality-gate entry point (DP-14 item 10).

One canonical definition of the offline quality gates, so the commands in
AGENTS.md, README.md and docs/TASKLIST.md cannot drift from each other or
from CI.  The CI quality job calls the same table for its lint and type
steps; the per-job pytest steps in ci.yml keep their explicit scopes
(unit / integration / e2e / acceptance / benchmarks) because they run on
different runners and schedules than the full local gate.

Usage (the working directory is normalized to the repo root)::

    python scripts/gates.py            # full gate: lint + types + pytest
    python scripts/gates.py lint       # the three ruff gates only
    python scripts/gates.py types      # the two mypy gates only
    python scripts/gates.py pytest     # the full offline pytest suite only
    python scripts/gates.py --list     # show gate names and commands

Gates run sequentially with fail-fast; the exit code of the first failing
gate is the process exit code (exit code is the gate — no error-count
budgets, same philosophy as the CI steps).  Every command is an argv list
executed with ``sys.executable`` from the repo root so the active
environment is explicit.

Deliberate non-inclusions (recorded, not oversights):

* ``tests/benchmarks`` — CI-only scope (the benchmarks job runs on
  schedule/PR/main); the local gate covers the five offline suites.
* ``scripts/check_test_budget.py`` — needs the pytest summary file a CI
  run produces; it is not a standalone local gate.
* Secret scanning — the CI secret-scan job owns it (full-history
  gitleaks against ``.gitleaks.toml``); there is no local equivalent
  without the version-pinned binary.

The command table is frozen by tests/unit/test_quality_gate_pins.py;
changing a gate is a deliberate two-file edit (this table + the pin).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

# Canonical offline pytest scope and marker filter (DP-14 item 10).  The
# filter is the CI unit-job filter: every live-provider marker and the
# quarantine marker are excluded.  This resolves the AGENTS.md (strata, no
# basalt) vs TASKLIST/README (benchmarks included, no strata/basalt) drift.
_PYTEST_SCOPE = (
    "tests/unit",
    "tests/integration",
    "tests/integration_real",
    "tests/acceptance",
    "tests/e2e",
)
_PYTEST_MARKER_FILTER = (
    "not real_llm and not strata and not basalt and not quarantine"
)

# Frozen command table.  Key order is the execution order of ``all``.
GATES: dict[str, list[str]] = {
    "ruff": [
        sys.executable, "-m", "ruff", "check", "src", "tests", "tui",
        "--select=E,F,W", "--ignore=E501",
    ],
    "ruff-f821": [
        sys.executable, "-m", "ruff", "check", "src", "tests", "tui",
        "--isolated", "--select=F821", "--no-cache",
    ],
    "ruff-scoped": [
        sys.executable, "-m", "ruff", "check", "src", "tui",
        "--select=B,ASYNC,S",
    ],
    "mypy": [
        sys.executable, "-m", "mypy", "src", "tui/tui_src",
        "--ignore-missing-imports", "--follow-imports=silent",
        "--disable-error-code=import-untyped",
    ],
    "mypy-island": [
        sys.executable, "-m", "mypy",
        "src/core/messaging", "src/core/orchestration/pipeline",
        "src/core/security/redaction.py",
        "--ignore-missing-imports", "--follow-imports=silent",
        "--disallow-untyped-defs", "--strict-equality", "--warn-return-any",
        "--no-implicit-reexport", "--warn-unused-ignores",
    ],
    "pytest": [
        sys.executable, "-m", "pytest", *_PYTEST_SCOPE,
        "-p", "no:logging", "-m", _PYTEST_MARKER_FILTER,
        # The CI pytest steps use --timeout=120 (ci.yml); the local gate
        # must not be stricter than the authoritative verdict.  Raised
        # from 60 on D13: tiktoken encodes a long run of identical
        # characters pathologically slowly (~100 s for 400 KB), so
        # test_notes_call_is_bounded needs the CI budget.  It fails at
        # 60 on HEAD too — the 60 was a false red, not a D13 one.
        "--timeout=120", "-o", "addopts=", "-q", "--tb=short",
    ],
}

GROUPS: dict[str, tuple[str, ...]] = {
    "lint": ("ruff", "ruff-f821", "ruff-scoped"),
    "types": ("mypy", "mypy-island"),
    "all": (
        "ruff", "ruff-f821", "ruff-scoped",
        "mypy", "mypy-island", "pytest",
    ),
}


def _run(name: str, argv: list[str]) -> int:
    print(f"== gate {name}: {' '.join(argv)}", flush=True)
    return subprocess.run(argv, cwd=REPO_ROOT).returncode


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--list" in args:
        for name, gate in GATES.items():
            print(f"{name}: {' '.join(gate)}")
        return 0
    unknown = [a for a in args if a not in GATES and a not in GROUPS]
    if unknown:
        print(
            f"unknown gate(s): {unknown}; "
            f"known: {sorted(GATES)} + {sorted(GROUPS)}"
        )
        return 2
    selected = args or ["all"]
    # Expand groups, preserve order, de-duplicate.
    names: list[str] = []
    for item in selected:
        for name in GROUPS.get(item, (item,)):
            if name not in names:
                names.append(name)
    for name in names:
        code = _run(name, GATES[name])
        if code != 0:
            print(f"gate {name} FAILED (exit {code})", flush=True)
            return code
    print("all gates passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
