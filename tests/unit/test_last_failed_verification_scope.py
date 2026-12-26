"""FA26-11 regression: stale pytest last-failed entries must not poison verification.

Audit 2026-12-26 (rerun cells 4497 and 15471): with no matching test file,
targeted verification called ``run_tests(use_last_failed=True)``, which ran
``pytest --lf --co`` on the WHOLE repository.  Two failure modes, one root:

1. any test file that cannot be imported (a missing optional package) kills
   collection -> "Failed to collect last-failed tests" -> verification fails
   -> the run rolls back GOOD work;
2. the same pytest run rewrites the tracked ``.pytest_cache/v/cache/lastfailed``,
   so the revision check reports ``workspace_changed``.

Card fix: new ``src/tools/_last_failed.py`` reads the cache JSON and returns
the test FILES it names that still exist inside the workspace; ``run_tests``
runs only those files with ``-p no:cacheprovider``; nothing left -> ``skipped``
with a reason.  Traps: a named file that exists but cannot be imported must
still surface as an error/failure (never a silent skip); the old block is
REMOVED (``verification_tools.py`` is near its size limit).

The workspace fixture mirrors the production shape: the modified module has
no matching test (so ``discover_targeted_pytest_files`` stays empty and the
last-failed branch is reached), the session tracks the cache file (so the
revision check can see a rewrite), and one test file cannot be imported (so
any whole-repo collection dies).  Four test files keep the small-workspace
shallow-scan heuristic (<=3 adds all) from filling ``targeted_tests``.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from src.core.orchestration.graph.nodes.verification_node import verification_node

_LASTFAILED = ".pytest_cache/v/cache/lastfailed"


def _make_ws(tmp_path: Path, lastfailed: dict) -> Path:
    """Build a workspace shaped like the failing bench cells."""
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "ws"\nversion = "0.1"\n\n'
        '[tool.pytest.ini_options]\naddopts = ""\n',
        encoding="utf-8",
    )
    (tmp_path / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    tests = tmp_path / "tests"
    tests.mkdir()
    # Cannot be imported: poisons any whole-repo collection.
    (tests / "test_broken.py").write_text(
        "import definitely_not_installed_pkg_xyz\n\n"
        "def test_never_runs():\n    assert True\n",
        encoding="utf-8",
    )
    (tests / "test_ok.py").write_text(
        "def test_ok_passes():\n    assert 1 + 1 == 2\n", encoding="utf-8"
    )
    (tests / "test_bad.py").write_text(
        "def test_bad_fails():\n    assert 1 + 1 == 3\n", encoding="utf-8"
    )
    # 4th file: keeps the <=3 small-workspace heuristic from matching all.
    (tests / "test_dummy.py").write_text(
        "def test_dummy_is_quiet():\n    assert True\n", encoding="utf-8"
    )
    cache = tmp_path / ".pytest_cache" / "v" / "cache"
    cache.mkdir(parents=True)
    (cache / "lastfailed").write_text(json.dumps(lastfailed), encoding="utf-8")
    return tmp_path


def _state(ws: Path) -> dict:
    return {
        "working_dir": str(ws),
        # The cache file is tracked by the session (production shape): a
        # rewrite between the two revision hashes => workspace_changed.
        "modified_files": [str(ws / "app.py"), str(ws / _LASTFAILED)],
        "task": "Fix the bug in app.py",
        "current_plan": [{"description": "fix the bug"}],
        "current_step": 0,
        "runtime": {"policy": {"verification_mode": "targeted"}},
        "last_result": {"status": "ok", "path": str(ws / "app.py")},
        "last_tool_name": "write_file",
        "model_tier": "standard",
        "run": {},
    }


async def _run_node(ws: Path) -> dict:
    orch = SimpleNamespace(working_dir=str(ws))
    with patch(
        "src.core.orchestration.graph.nodes.verification_node._resolve_orchestrator",
        return_value=orch,
    ):
        return await verification_node(_state(ws), config={})


@pytest.mark.asyncio
async def test_deleted_file_entry_passes_with_skipped_tests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card case 1: entry for a deleted file -- passes, tests skipped."""
    monkeypatch.setenv("CODINGAGENT_AUTONOMOUS", "1")
    ws = _make_ws(tmp_path, {"tests/test_gone.py::test_was_deleted": True})

    res = await _run_node(ws)

    assert res["verification_passed"] is True, res["verification_result"]
    tests = res["verification_result"]["tests"]
    assert tests["status"] == "skipped", tests
    assert "last-failed" in str(tests.get("reason", ""))


@pytest.mark.asyncio
async def test_existing_passing_entry_passes_without_workspace_changed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card case 2: entry for an existing passing test -- passes, and the
    verification run must not rewrite the tracked cache (workspace_changed)."""
    monkeypatch.setenv("CODINGAGENT_AUTONOMOUS", "1")
    entry = {"tests/test_ok.py::test_ok_passes": True}
    ws = _make_ws(tmp_path, entry)
    cache_before = (ws / _LASTFAILED).read_text(encoding="utf-8")

    res = await _run_node(ws)

    assert res["verification_passed"] is True, res["verification_result"]
    results = res["verification_result"]
    assert results["tests"]["status"] == "ok", results["tests"]
    assert "revision" not in results, f"workspace_changed: {results.get('revision')}"
    # The scoped run must leave the cache file untouched (-p no:cacheprovider).
    assert (ws / _LASTFAILED).read_text(encoding="utf-8") == cache_before


@pytest.mark.asyncio
async def test_existing_failing_entry_fails_on_the_real_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card case 3: entry for an existing failing test -- fails, and the
    failure is the real test failure, not a collection error."""
    monkeypatch.setenv("CODINGAGENT_AUTONOMOUS", "1")
    ws = _make_ws(tmp_path, {"tests/test_bad.py::test_bad_fails": True})

    res = await _run_node(ws)

    assert res["verification_passed"] is False
    results = res["verification_result"]
    assert results["tests"]["status"] == "fail", results["tests"]
    assert any(
        "test_bad_fails" in str(t) for t in results["tests"].get("failed_tests", [])
    ), results["tests"]


# ---------------------------------------------------------------------------
# The new module (unit level)
# ---------------------------------------------------------------------------


def test_last_failed_returns_existing_files_only(tmp_path: Path) -> None:
    from src.tools._last_failed import last_failed_test_files

    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    cache = tmp_path / ".pytest_cache" / "v" / "cache"
    cache.mkdir(parents=True)
    (cache / "lastfailed").write_text(
        json.dumps(
            {
                "tests/test_a.py::test_a": True,
                "tests/test_a.py::TestOther::test_x": True,  # dedupe
                "tests/test_deleted.py::test_gone": True,  # deleted -> out
                "tests/test_broken.py": True,  # file-level, missing -> out
            }
        ),
        encoding="utf-8",
    )

    assert last_failed_test_files(tmp_path) == ["tests/test_a.py"]


def test_last_failed_rejects_escapes_and_malformed(tmp_path: Path) -> None:
    from src.tools._last_failed import last_failed_test_files

    cache = tmp_path / ".pytest_cache" / "v" / "cache"
    cache.mkdir(parents=True)
    (cache / "lastfailed").write_text(
        json.dumps(
            {
                "../../outside.py::test_x": True,
                str(tmp_path.parent / "elsewhere.py") + "::test_y": True,
            }
        ),
        encoding="utf-8",
    )
    assert last_failed_test_files(tmp_path) == []

    (cache / "lastfailed").write_text("not json {", encoding="utf-8")
    assert last_failed_test_files(tmp_path) == []
    (cache / "lastfailed").unlink()
    assert last_failed_test_files(tmp_path) == []


def test_run_tests_still_errors_on_unimportable_named_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card trap: a named file that exists but cannot be imported must still
    surface -- the scope fix must never turn a broken file into a silent skip."""
    from src.tools.verification_tools import run_tests

    monkeypatch.setenv("CODINGAGENT_AUTONOMOUS", "1")
    ws = _make_ws(tmp_path, {"tests/test_broken.py": True})  # file-level entry

    result = run_tests(str(ws), use_last_failed=True)

    assert result["status"] == "fail", result
    assert "no:cacheprovider" in str(result.get("command", ""))
    assert "tests/test_broken.py" in str(result.get("command", ""))
