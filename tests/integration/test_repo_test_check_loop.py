"""The repo-test nudge rides the loop's append-only path — in-loop.

The full run caught the gap (2027-01-01): ``repo_test_check_sent`` and
``zero_net_change_sent`` were absent from the loop's continue tuple (the
one ``finish_check_sent`` already rides), so a nudge rejection broke the
loop with its error appended to the errors stream.  The error persisted
into settlement and the run settled blocked — "sent once per run, never
fails the run, the second declaration is accepted" collapsed for every
workspace that HAS tests.  (The smoke workspaces hold no test files, so
the nudge never fired there; that silence is pinned in
tests/unit/test_repo_test_check.py.)

These tests drive the real loop (``run_agent_once``) in a workspace with
a test file, so the nudge fires: the declaration is rejected once, the
loop continues, the second declaration is accepted, and the run ends
clean — no nudge residue in the errors stream.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

import pytest

from src.core.orchestration.orchestrator import Orchestrator

_CALL_MODEL_TARGETS = [
    "src.core.orchestration.graph.nodes.frontier_loop_node.call_model",
    "src.core.inference.llm_manager.call_model",
]


class _ScriptedAdapter:
    """Minimal scripted model: queued turns; the last one repeats."""

    def __init__(self, turns: List[Dict[str, Any]], model_id: str = "scripted"):
        self.turns = list(turns)
        self.call_count = 0
        self.model_id = model_id
        self.last_messages: List[Dict[str, Any]] = []

    async def __call__(self, messages: List[Dict[str, Any]], model: str | None = None, **kwargs):
        self.last_messages = list(messages)
        resp = self.turns[min(self.call_count, len(self.turns) - 1)]
        self.call_count += 1
        content = resp.get("content", "")
        tool_calls = resp.get("tool_calls")
        choice_message: Dict[str, Any] = {"role": "assistant", "content": content}
        if tool_calls is not None:
            choice_message["tool_calls"] = tool_calls
        return {
            "ok": True,
            "provider": "scripted",
            "model": self.model_id,
            "latency": 0.01,
            "prompt_tokens": 100,
            "completion_tokens": 20,
            "total_tokens": 120,
            "content": content,
            "choices": [{"message": choice_message}],
        }


def _patch(monkeypatch: pytest.MonkeyPatch, adapter: _ScriptedAdapter) -> None:
    monkeypatch.setattr("src.core.memory.distiller._call_llm_sync", lambda *a, **kw: "{}")
    for target in _CALL_MODEL_TARGETS:
        try:
            monkeypatch.setattr(target, adapter)
        except AttributeError:
            pass

    import subprocess

    def _fake_run_subprocess(cmd, *args, **kwargs):
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        if "pytest" in cmd_str:
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout="1 passed in 0.01s\n", stderr=""
            )
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr("src.tools.verification_tools._run_subprocess", _fake_run_subprocess)


def _workspace(tmp_path: Path) -> Path:
    """A repo WITH tests (the nudge's ask is satisfiable) and a source file
    the session modifies (not reverted — the zero-net-change nudge stays
    silent, so only the repo-test shape can fire)."""
    calc = tmp_path / "calc.py"
    calc.write_text("def calculate(a, b):\n    return a - b\n", encoding="utf-8")
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_calc.py").write_text(
        "from calc import calculate\n", encoding="utf-8"
    )
    return calc


def _run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
         adapter: _ScriptedAdapter) -> Dict[str, Any]:
    _patch(monkeypatch, adapter)
    # Isolate the mechanism under test: the quality-steps gate is a
    # separate mechanism with its own dynamics (its check/tests steps
    # fire in any workspace that holds test files).  Pinned elsewhere;
    # here only the nudge's append-only path is under test.
    monkeypatch.setattr(
        "src.core.orchestration.graph.quality_steps._switched_on", lambda: False
    )
    orch = Orchestrator(working_dir=str(tmp_path))
    orch._session_title = "Repo-test nudge loop"
    orch._model = "scripted"
    return orch.run_agent_once(
        system_prompt_name=None,
        messages=[{
            "role": "user",
            "content": "Fix the calculate function in calc.py so it adds a and b.",
        }],
        tools={},
    )


def test_the_nudge_continues_the_loop_and_the_run_ends_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Edit, declare (nudge fires: the journal shows no pytest execution),
    declare again: the loop continues in-loop, the second declaration is
    accepted, and the run ends clean — the nudge never fails the run."""
    _workspace(tmp_path)
    adapter = _ScriptedAdapter(
        turns=[
            {
                "content": "I need to inspect calc.py first.",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "read_file",
                            "arguments": json.dumps({"path": "calc.py"}),
                        },
                    }
                ],
            },
            {
                "content": "Editing calc.py.",
                "tool_calls": [
                    {
                        "id": "call_2",
                        "type": "function",
                        "function": {
                            "name": "edit_file_atomic",
                            "arguments": json.dumps({
                                "path": "calc.py",
                                "old_string": "return a - b",
                                "new_string": "return a + b",
                            }),
                        },
                    }
                ],
            },
            {
                "content": "calc.py fixed: calculate now returns a + b.",
            },
        ],
    )
    result = _run(tmp_path, monkeypatch, adapter)

    # The nudge fired (the second declaration is a model call) and the
    # run consumed exactly the turns the append-only design budgets:
    # read, edit, declare-rejected, declare-accepted.
    assert adapter.call_count == 4
    # The nudge reached the model: the turn after the rejection carries
    # the nudge instruction in history (the append-only path's purpose).
    assert any(
        "no pytest execution" in str(m.get("content") or "")
        for m in adapter.last_messages
    ), "the nudge text never reached the model's history"
    assert result.get("error") is None
    assert "repo_test_check_sent" not in str(result.get("errors") or [])
    assert (tmp_path / "calc.py").read_text(encoding="utf-8").strip() == \
        "def calculate(a, b):\n    return a + b"
