from src.core.context.context_builder import ContextBuilder

# ruff: noqa: E501
import json


def test_context_builder_uses_summary_cache(tmp_path):
    # prepare .codingAgent with file_summaries.json
    ac = tmp_path / ".codingAgent"
    ac.mkdir(parents=True, exist_ok=True)
    summaries = {
        "src/main.py": "SHORT SUMMARY FROM CACHE",
        "src/other.py": "OTHER CACHED SUMMARY",
    }
    (ac / "file_summaries.json").write_text(json.dumps(summaries))

    # Pass working_dir so the builder finds the cache without needing to mock cwd (NEW-10 fix)
    builder = ContextBuilder(working_dir=str(tmp_path))
    retrieved = [
        {"file_path": "src/main.py", "snippet": "TARGETED MATCH LINE"},
        {"file_path": "src/other.py"},
    ]

    msgs = builder.build_prompt(
        role_name="assistant",
        active_skills=[],
        task_description="Do task",
        tools=[],
        conversation=[],
        retrieved_snippets=retrieved,
    )
    system = msgs[0]["content"]
    assert "TARGETED MATCH LINE" in system
    assert "SHORT SUMMARY FROM CACHE" not in system
    assert "OTHER CACHED SUMMARY" in system
