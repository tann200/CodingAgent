from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from src.main import main


def _make_workdir(tmp_path: Path) -> Path:
    (tmp_path / ".codingAgent").mkdir()
    (tmp_path / "notes.txt").write_text("hello\n", encoding="utf-8")
    return tmp_path


def test_acceptance_headless_cli_returns_assistant_message(tmp_path, capsys):
    workdir = _make_workdir(tmp_path)

    with patch("src.core.orchestration.orchestrator.Orchestrator") as mock_orchestrator:
        orch = mock_orchestrator.return_value
        orch.run_agent_once.return_value = {
            "ok": True,
            "assistant_message": "Acceptance CLI summary",
            "work_summary": "Validated headless path",
        }

        exit_code = main(
            [
                "--task",
                "Summarize the repository",
                "--output-format",
                "json",
                "--workdir",
                str(workdir),
            ]
        )

    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["assistant_message"] == "Acceptance CLI summary"
    mock_orchestrator.assert_called_once_with(
        working_dir=str(workdir), dry_run=False, trusted=None, plugin_dir=None
    )


def test_acceptance_write_guardrails_block_unsafe_writes(tmp_path):
    from src.core.orchestration.orchestrator import Orchestrator

    workdir = _make_workdir(tmp_path)
    orch = Orchestrator(working_dir=str(workdir))

    read_before_write = orch.execute_tool(
        {
            "name": "edit_file",
            "arguments": {
                "path": "notes.txt",
                "old_content": "hello\n",
                "new_content": "updated\n",
            },
        }
    )
    assert read_before_write.get("ok") is False
    assert "read" in read_before_write.get("error", "").lower()

    outside_path = orch.execute_tool(
        {
            "name": "write_file",
            "arguments": {
                "path": "../outside.txt",
                "content": "blocked\n",
            },
        }
    )
    assert outside_path.get("ok") is False
    assert "outside working directory" in outside_path.get("error", "").lower()
