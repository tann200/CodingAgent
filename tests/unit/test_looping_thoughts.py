"""A thought in a loop is not sent back whole (FA26-45)."""

from __future__ import annotations

from pathlib import Path

from src.core.inference.thought_trim import trim_thought
from src.core.orchestration.graph.nodes.frontier_dispatch import build_native_assistant_message

START = "The finalizer runs in the setup of the next test, see runner.py:565. "
LOOP = "Wait, let me check the fixture again. Actually, the scope is module. Hmm, but the item is skipped.\n"


def test_a_loop_is_cut_and_its_start_is_kept() -> None:
    text = trim_thought(START + LOOP * 300) or ""
    assert text.startswith(START) and "went in circles" in text
    assert len(text) < 1_500


def test_a_loop_with_small_changes_is_found() -> None:
    varied = "".join(f"Attempt {i}: wait, let me check the fixture again. Actually, the scope is module.\n" for i in range(300))
    assert len(trim_thought(START + varied) or "") < 2_000


def test_real_text_and_code_are_not_a_loop() -> None:
    root = Path(__file__).resolve().parents[2]
    for name in ("README.md", "ARCHITECTURE.md", "src/core/security/redaction.py", "src/core/orchestration/task_receipt.py"):
        assert "went in circles" not in (trim_thought((root / name).read_text(encoding="utf-8")) or ""), name


def test_long_thoughts_keep_start_and_conclusion() -> None:
    body = (Path(__file__).resolve().parents[2] / "ARCHITECTURE.md").read_text(encoding="utf-8")
    text = trim_thought("FIRST " + body + " CONCLUSION") or ""
    assert text.startswith("FIRST") and text.endswith("CONCLUSION") and len(text) < 8_200


def test_short_thoughts_are_unchanged() -> None:
    assert trim_thought(START * 3) == START * 3
    assert trim_thought(None) is None and trim_thought("") == ""


def test_the_history_holds_the_trimmed_thought() -> None:
    response = {"choices": [{"message": {"reasoning_content": START + LOOP * 300}}]}
    message = build_native_assistant_message("", [], response=response)
    assert len(message["reasoning_content"]) < 1_500
