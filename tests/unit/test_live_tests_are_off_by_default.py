"""R1: the live server tests are off by default.

They fail without a server and disturb one that runs, so they were never
meant to run here: a bare suite skips them and ``CODINGAGENT_LIVE_TESTS=1``
opens the gate.  The CI command excludes them by marker anyway.  Each test
runs a module in a subprocess, the way a user runs it: a test that did not
run is not a test that passed.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
_MODULES = ("tests/unit/test_basalt_local_provider.py", "tests/unit/test_strata_local_provider.py")


def _run_module(module: str, *, live: bool) -> subprocess.CompletedProcess:
    env = {key: value for key, value in os.environ.items() if key != "CODINGAGENT_LIVE_TESTS"}
    if live:
        env["CODINGAGENT_LIVE_TESTS"] = "1"
    return subprocess.run(
        [
            sys.executable, "-m", "pytest", module,
            "-q", "-p", "no:logging", "-p", "no:cacheprovider",
            "--timeout=120", "-o", "addopts=", "--tb=no",
        ],
        cwd=str(_REPO), env=env, capture_output=True, text=True, timeout=300,
    )


def test_the_live_tests_skip_without_an_explicit_yes():
    for module in _MODULES:
        proc = _run_module(module, live=False)
        assert "failed" not in proc.stdout, f"{module}: {proc.stdout[-400:]}"
        assert "skipped" in proc.stdout, f"{module}: {proc.stdout[-400:]}"


def test_the_gate_opens_with_the_environment_variable():
    proc = _run_module(_MODULES[0], live=True)
    last = proc.stdout.strip().splitlines()[-1]
    # Without a server they fail; with one they pass.  Either way they ran:
    # the gate is open, they are not skipped.
    assert "failed" in last or "passed" in last, last
