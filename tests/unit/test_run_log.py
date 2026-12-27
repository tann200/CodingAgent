"""The run log shows why a run went as it did, without secrets (FA26-53)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

from src.core import config_loader
from src.core.orchestration.run_log import log_event, log_turn

SECRET = "ghp_" + "a1B2" * 9


@pytest.fixture(autouse=True)
def settings(monkeypatch: pytest.MonkeyPatch) -> Dict[str, Any]:
    values: Dict[str, Any] = {}
    monkeypatch.setattr(config_loader, "get", lambda key, default=None, **_: values.get(key, default))
    return values


def _lines(root: Path) -> List[Dict[str, Any]]:
    path = root / ".codingAgent/run_log.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def _turn(number: int, tool: str, arguments: Dict[str, Any], result: str) -> List[Dict[str, Any]]:
    call = {"id": f"c{number}", "function": {"name": tool, "arguments": json.dumps(arguments)}}
    return [{"role": "assistant", "content": f"Step {number}", "tool_calls": [call]},
            {"role": "tool", "tool_call_id": f"c{number}", "content": result}]


def test_each_message_is_logged_once(tmp_path: Path) -> None:
    run = SimpleNamespace(working_dir=str(tmp_path), _current_task_id="t1")
    history = [{"role": "system", "content": "rules"}, {"role": "user", "content": "Fix it"}]
    history += _turn(1, "bash", {"command": "pytest a.py"}, "1 passed")
    log_turn(run, history)
    history += _turn(2, "bash", {"command": "pytest a.py"}, "1 passed")
    log_turn(run, history)
    lines = _lines(tmp_path)
    assert [line["event"] for line in lines] == ["message", "answer", "call", "result", "answer", "call", "result"]
    assert lines[2]["arguments"] == {"command": "pytest a.py"} and lines[3]["text"] == "1 passed"
    assert {line["run"] for line in lines} == {"t1"}


def test_secrets_and_file_contents_stay_out(tmp_path: Path) -> None:
    run = SimpleNamespace(working_dir=str(tmp_path))
    log_turn(run, _turn(1, "write_file", {"path": "a.py", "content": "x" * 50}, f"token {SECRET}"))
    log_turn(run, _turn(2, "bash", {"command": f"curl -H 'Authorization: Bearer {SECRET}' x"}, "ok"))
    text = (tmp_path / ".codingAgent/run_log.jsonl").read_text(encoding="utf-8")
    assert SECRET not in text and "[50 characters]" in text and "xxxxx" not in text


def test_it_can_be_switched_off_and_never_fails(tmp_path: Path, settings: Dict[str, Any]) -> None:
    log_event(SimpleNamespace(), "review")
    log_event(SimpleNamespace(working_dir=str(tmp_path / "missing/deep")), "review")
    settings["run_log"] = False
    log_event(SimpleNamespace(working_dir=str(tmp_path)), "review")
    assert not _lines(tmp_path)


def test_a_project_cannot_switch_it_off() -> None:
    assert "run_log" in config_loader.UNTRUSTED_WORKSPACE_KEYS
