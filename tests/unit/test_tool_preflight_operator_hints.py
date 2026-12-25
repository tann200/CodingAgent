"""Named regression tests: actionable guidance in operator-block messages (P0b).

s2 bench evidence (2026-12-25, click cell): gemma retried the identical
heredoc command 6 times -- the preflight block named the operator but never
the way around it.  Both operator-branch messages now carry a pinned
escape-hatch hint.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from src.core.orchestration.tool_preflight import (
    _OPERATOR_BLOCK_HINT,
    preflight_check_impl,
)

_HEREDOC_CMD = "cat << EOF\nhello\nEOF"


def _orch(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(
        tool_registry={"bash": SimpleNamespace(side_effects=["execute"])},
        working_dir=str(tmp_path),
    )


def test_hint_names_the_workaround():
    assert "write_file" in _OPERATOR_BLOCK_HINT
    assert "quoted single-line" in _OPERATOR_BLOCK_HINT


def test_unenforced_operator_block_carries_hint(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("src.tools._bash_exec._is_os_sandbox_enforced",
                        lambda: False)
    res = preflight_check_impl(_orch(tmp_path), {
        "name": "bash",
        "arguments": {"command": _HEREDOC_CMD},
    })
    assert res["ok"] is False
    assert "dangerous shell operator" in res["error"]
    assert _OPERATOR_BLOCK_HINT in res["error"]


def test_enforced_operator_block_carries_hint(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("src.tools._bash_exec._is_os_sandbox_enforced",
                        lambda: True)
    res = preflight_check_impl(_orch(tmp_path), {
        "name": "bash",
        "arguments": {"command": _HEREDOC_CMD},
    })
    assert res["ok"] is False
    assert "dangerous shell operator" in res["error"]
    assert _OPERATOR_BLOCK_HINT in res["error"]
