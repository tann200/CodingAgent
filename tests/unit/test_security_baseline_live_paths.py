"""FA26-13 follow-up: the security baseline must work with ABSOLUTE paths.

Bench rerun 2 (2026-12-26, pytest-15471): ``post_hooks`` records session
files as resolved absolute paths while the step journal is keyed by
workspace-relative paths, so ``preimage_texts`` never found a baseline and an
untouched upstream ``eval()`` still blocked and rolled back a correct fix.
These tests drive the real ``verification_node`` with a real journal and the
path form production uses.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from src.core.orchestration.graph.nodes.verification_node import verification_node
from src.core.orchestration.rollback_manager import RollbackManager
from src.core.security.finding_baseline import preimage_texts

_BEFORE = (
    "def load(data):\n    return eval(data)\n\n\n"
    "def popen(env=None):\n    env = {}\n    return env\n"
)
_FIXED = _BEFORE.replace("    env = {}\n", "    env = env or {}\n")


async def _verify(ws: Path, edited: str) -> dict:
    ws = ws.resolve()
    (ws / "pyproject.toml").write_text('[project]\nname = "w"\nversion = "0.1"\n', encoding="utf-8")
    target = ws / "pkg" / "mod.py"
    target.parent.mkdir()
    target.write_text(_BEFORE, encoding="utf-8", newline="\n")
    manager = RollbackManager(str(ws), private=True)
    step = manager.capture_preimages(["pkg/mod.py"], step_id="step_live")
    target.write_text(edited, encoding="utf-8", newline="\n")
    absolute = str(target)  # what post_hooks records
    orch = SimpleNamespace(
        working_dir=str(ws), rollback_manager=manager,
        _step_snapshot_id=step, _current_snapshot_id=None,
        _session_modified_files={absolute},
    )
    state = {
        "working_dir": str(ws), "modified_files": [absolute], "task": "Fix the bug",
        "current_plan": [{"description": "fix"}], "current_step": 0,
        "runtime": {"policy": {"verification_mode": "targeted"}},
        "last_result": {"status": "ok", "path": absolute},
        "last_tool_name": "edit_file_atomic", "model_tier": "standard", "run": {},
    }
    with patch(
        "src.core.orchestration.graph.nodes.verification_node._resolve_orchestrator",
        return_value=orch,
    ):
        return await verification_node(state, config={})


@pytest.mark.asyncio
async def test_untouched_old_eval_does_not_block_live_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODINGAGENT_AUTONOMOUS", "1")
    res = await _verify(tmp_path, _FIXED)
    security = res["verification_result"]["security"]
    assert security["status"] == "ok", security
    assert security["baseline_old_count"] == 1
    assert res["verification_passed"] is True


@pytest.mark.asyncio
async def test_new_eval_still_blocks_live_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODINGAGENT_AUTONOMOUS", "1")
    res = await _verify(tmp_path, _FIXED + "\n\ndef other(cmd):\n    return eval(cmd)\n")
    security = res["verification_result"]["security"]
    assert security["blocking_count"] == 1, security
    assert security["baseline_old_count"] == 1
    assert res["verification_passed"] is False


def test_path_outside_workspace_gets_no_baseline(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    (ws / "pkg").mkdir(parents=True)
    (ws / "pkg" / "mod.py").write_text(_BEFORE, encoding="utf-8")
    outside = tmp_path / "pkg" / "mod.py"
    outside.parent.mkdir()
    outside.write_text(_BEFORE, encoding="utf-8")
    manager = RollbackManager(str(ws), private=True)
    step = manager.capture_preimages(["pkg/mod.py"], step_id="step_out")
    orch = SimpleNamespace(rollback_manager=manager, _step_snapshot_id=step)
    assert preimage_texts(orch, [str(outside)]) == {}
