"""DP-10a revalidation: every headless output sink redacts secrets.

The dated M-3 finding covered assistant text, pretty/raw output and JSON
exception envelopes. Keep a named regression on each user-visible sink so a
later formatting change cannot silently bypass redaction.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

SECRET = "sk-1234567890abcdefghijklmnopqrstuv"
PLACEHOLDER = "[REDACTED]"


def _fake_orchestrator(*, callbacks: dict[str, object] | None = None) -> MagicMock:
    orch = MagicMock()
    orch.event_bus = MagicMock()
    orch.get_current_task_id.return_value = "dp10-redaction"
    orch._usage_buffer = {"input_tokens": 10, "output_tokens": 5}

    if callbacks is not None:

        def subscribe(topic: str, fn: object) -> None:
            callbacks[topic] = fn

        orch.event_bus.subscribe.side_effect = subscribe

    def run_agent_once(**_kwargs: object) -> dict[str, object]:
        if callbacks is not None:
            on_chunk = callbacks.get("response.stream_chunk")
            if callable(on_chunk):
                # Split the secret across chunks to exercise the stream hold buffer.
                on_chunk({"chunk": "partial sk-1234567890"})
                on_chunk({"chunk": "abcdefghijklmnopqrstuv"})
        return {
            "status": "completed",
            "assistant_message": f"done with {SECRET}",
            "work_summary": f"summary with {SECRET}",
            "receipt": {
                "outcome": "success",
                "summary_line": f"receipt with {SECRET}",
            },
        }

    orch.run_agent_once.side_effect = run_agent_once
    return orch


@pytest.mark.parametrize("output_format", ["pretty", "raw", "json", "stream", "stream-json"])
def test_headless_output_sinks_redact_secrets(
    output_format: str,
    tmp_path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from src.cli.headless_runner import run_headless

    callbacks: dict[str, object] = {}
    orch = _fake_orchestrator(callbacks=callbacks)
    with patch("src.core.orchestration.orchestrator.Orchestrator", return_value=orch):
        run_headless(
            task="redaction check",
            output_format=output_format,
            workdir=str(tmp_path),
            private=True,
        )

    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert SECRET not in combined
    assert PLACEHOLDER in combined
    if output_format in ("json", "stream-json"):
        for line in captured.out.splitlines():
            if line.strip():
                json.loads(line)


@pytest.mark.parametrize("output_format", ["pretty", "json", "stream-json"])
def test_headless_exception_envelopes_redact_secrets(
    output_format: str,
    tmp_path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from src.cli.headless_runner import run_headless

    with patch(
        "src.core.orchestration.orchestrator.Orchestrator",
        side_effect=RuntimeError(f"constructor failed with {SECRET}"),
    ):
        assert run_headless(
            task="redaction check",
            output_format=output_format,
            workdir=str(tmp_path),
            private=True,
        ) == 1

    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert SECRET not in combined
    assert PLACEHOLDER in combined
