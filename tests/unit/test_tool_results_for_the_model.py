"""Search results are short and phase notes fit the work (FA26-38, FA26-39)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from src.core.orchestration.graph.nodes.frontier_dispatch import build_native_tool_message
from src.core.orchestration.graph.quality_phase import phase_after_tools
from src.tools.system_tools import grep


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "src" / "pkg").mkdir(parents=True)
    (tmp_path / "src" / "pkg" / "mod.py").write_text("a = 1\nneedle = 2\nb = 3\n")
    return tmp_path


@pytest.mark.parametrize("without_binaries", [False, True])
def test_search_paths_are_relative_to_the_workspace(repo: Path, without_binaries: bool) -> None:
    def run() -> Any:
        return grep("needle", path="src", workdir=repo, context=1)

    if without_binaries:
        with patch("src.tools.sandbox.run_sandboxed", side_effect=FileNotFoundError):
            result = run()
    else:
        result = run()
    data = result["output"]
    assert str(repo) not in data["output"]
    assert "src/pkg/mod.py:2:needle = 2" in data["output"]
    assert data["matches"][0]["file_path"].endswith("mod.py")


def test_the_model_gets_each_match_once(repo: Path) -> None:
    raw = {"ok": True, "result": grep("needle", path=".", workdir=repo)}
    text = build_native_tool_message("c1", "grep", raw, dict)["content"]
    assert text.count("needle = 2") == 1
    assert "error" not in json.loads(text)["result"]
    assert raw["result"]["output"]["matches"], "other readers still get the list"


def test_failures_keep_their_message() -> None:
    failed = {"ok": True, "result": {"ok": False, "output": None, "error": "bad regex", "error_code": "invalid"}}
    assert json.loads(build_native_tool_message("c1", "grep", failed, dict)["content"]) == failed


@pytest.mark.parametrize(("tool", "ok", "expected"), [
    ("bash", True, "implement"),
    ("bash", False, "implement"),
    ("read_file", True, "implement"),
    ("edit_file_atomic", True, "review"),
    ("write_file", True, "review"),
    ("edit_file_atomic", False, "implement"),
])
def test_only_a_real_edit_asks_for_a_review(tool: str, ok: bool, expected: str) -> None:
    assert phase_after_tools("implement", tool, {"ok": ok}, failed_check=False) == expected


def test_a_reproduction_script_is_not_a_fix() -> None:
    new = {"ok": True, "result": {"status": "ok", "is_new_file": True}}
    assert phase_after_tools("implement", "write_file", new, failed_check=False) == "implement"


def test_a_failed_check_and_an_approval_come_first() -> None:
    assert phase_after_tools("implement", "bash", {"ok": True}, failed_check=True) == "repair"
    assert phase_after_tools("approval", "write_file", {"ok": True}, failed_check=False) == "approval"
