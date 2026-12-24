from src.core.context.prompt_blocks import (
    build_repository_intelligence_block,
    build_session_context_blocks,
    build_task_prompt_content,
    conversation_has_tool_results,
)


def test_conversation_has_tool_results_detects_tool_result_message():
    conversation = [
        {"role": "assistant", "content": "thinking"},
        {
            "role": "user",
            "content": '{"tool_execution_result": {"tool_name": "read_file"}}',
        },
    ]

    assert conversation_has_tool_results(conversation) is True


def test_build_session_context_blocks_skips_session_summary_during_tool_turns():
    conversation = [
        {
            "role": "user",
            "content": '{"tool_execution_result": {"tool_name": "grep"}}',
        }
    ]

    blocks = build_session_context_blocks(
        conversation=conversation,
        task_description="fix auth",
        get_task_state_content=lambda: "Current task details that would otherwise be injected",
        get_todo_content=lambda: "- [ ] step one",
        get_preferences_content=lambda: "Prefer small patches",
        get_past_mistakes=lambda _task: "Do not skip tests",
        min_task_state_chars=10,
        min_todo_chars=5,
        min_prefs_chars=5,
    )

    joined = "\n".join(blocks)
    assert "<session_summary>" not in joined
    assert "<past_mistakes>" not in joined
    assert "<task_progress>" in joined
    assert "<user_preferences>" in joined


def test_build_session_context_blocks_includes_expected_blocks_without_tool_results():
    blocks = build_session_context_blocks(
        conversation=[],
        task_description="fix auth",
        get_task_state_content=lambda: "Current task details that should be included",
        get_todo_content=lambda: "- [ ] step one",
        get_preferences_content=lambda: "Prefer small patches",
        get_past_mistakes=lambda _task: "Do not skip tests",
        min_task_state_chars=10,
        min_todo_chars=5,
        min_prefs_chars=5,
    )

    joined = "\n".join(blocks)
    assert "<session_summary>" in joined
    assert "<task_progress>" in joined
    assert "<user_preferences>" in joined
    assert "<past_mistakes>" in joined


def test_build_repository_intelligence_block_preserves_targeted_snippet_and_falls_back():
    block = build_repository_intelligence_block(
        retrieved_snippets=[
            {
                "file_path": "src/app.py",
                "snippet": "raw snippet",
            },
            {
                "file_path": "src/other.py",
            },
        ],
        summary_cache={"src/app.py": "cached summary", "src/other.py": "other summary"},
        sanitize_text=lambda text: text,
    )

    assert "<repository_intelligence>" in block
    assert "raw snippet" in block
    assert "other summary" in block


def test_build_session_context_blocks_respects_token_ceilings():
    """FU23-H5: min-char gates alone let one unbounded block consume the
    whole system budget; every block must be capped before tagging."""
    huge = "z" * 20_000  # over every ceiling under any estimator
    blocks = build_session_context_blocks(
        conversation=[],
        task_description="fix auth",
        get_task_state_content=lambda: huge,
        get_todo_content=lambda: huge,
        get_preferences_content=lambda: huge,
        get_past_mistakes=lambda _task: huge,
        min_task_state_chars=10,
        min_todo_chars=5,
        min_prefs_chars=5,
    )

    joined = "\n".join(blocks)
    # Capped, not injected raw.
    assert len(joined) < len(huge)
    assert "[TRUNCATED]" in joined
    # Cap is applied pre-tag, so every wrapper stays closed.
    for tag in (
        "session_summary",
        "task_progress",
        "user_preferences",
        "past_mistakes",
    ):
        assert f"<{tag}>\n" in joined
        assert f"\n</{tag}>" in joined


def test_build_session_context_blocks_within_ceilings_pass_through():
    """FU23-H5: within-ceiling rendering is byte-identical (no marker)."""
    todo = "- [ ] step one\n- [ ] step two"
    blocks = build_session_context_blocks(
        conversation=[],
        task_description="fix auth",
        get_task_state_content=lambda: "Current task details that should be included",
        get_todo_content=lambda: todo,
        get_preferences_content=lambda: "Prefer small patches",
        get_past_mistakes=lambda _task: "Do not skip tests",
        min_task_state_chars=10,
        min_todo_chars=5,
        min_prefs_chars=5,
    )

    joined = "\n".join(blocks)
    assert "[TRUNCATED]" not in joined
    assert todo in joined
    assert "Current task details that should be included" in joined


def test_build_repository_intelligence_block_snippets_capped():
    """FU23-H5: retrieved snippet text is unbounded at the source; the
    per-snippet ceiling keeps ten large snippets from blowing the budget."""
    huge_snippet = "q" * 10_000
    block = build_repository_intelligence_block(
        retrieved_snippets=[{"file_path": "src/big.py", "snippet": huge_snippet}],
        summary_cache={},
        sanitize_text=lambda text: text,
    )

    assert "<repository_intelligence>" in block
    assert "</repository_intelligence>" in block
    assert "File: src/big.py" in block
    assert "[TRUNCATED]" in block
    assert len(block) < len(huge_snippet)


def test_build_task_prompt_content_matches_expected_shape():
    content = build_task_prompt_content("Fix login bug", "2026-05-04")

    assert "<task>\nFix login bug\n</task>" in content
    assert "Today's date: 2026-05-04" in content
    assert content.endswith("Execute the next action using JSON function calling format.")
