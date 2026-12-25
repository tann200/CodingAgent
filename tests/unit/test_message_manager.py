from src.core.orchestration.message_manager import MessageManager


def test_message_manager_truncation():
    # Small token window so truncation happens quickly, but large enough that
    # at least one user/assistant pair fits under any estimator (tiktoken is
    # an optional dep: fallback regex counts ~8 tokens/pair, tiktoken ~30).
    # Pair-aware truncation drops whole pairs, so a window smaller than one
    # pair would leave only the system message.
    mm = MessageManager(max_tokens=40)

    # Append a system message (should be preserved if possible)
    mm.append('system', 'system initialization instructions')

    # Append user and assistant messages until we exceed window
    for i in range(10):
        mm.append('user', f'user message {i} ' + ('x'*50))
        mm.append('assistant', f'assistant reply {i} ' + ('y'*50))

    msgs = mm.all()
    # Ensure total tokens under limit
    total_tokens = sum(mm._estimate_tokens(m['content']) for m in msgs)
    assert total_tokens <= mm.max_tokens # type: ignore[operator]
    # Ensure last messages are preserved (assistant last)
    assert msgs[-1]['role'] == 'assistant'
    # System message should either be preserved or only removed if budget impossible
    roles = [m['role'] for m in msgs]
    assert 'assistant' in roles


def test_message_manager_preserves_recent():
    mm = MessageManager(max_tokens=50)
    for i in range(6):
        mm.append('user', 'short ' + str(i))
    # After appending, ensure at least the last 2 messages are present
    msgs = mm.all()
    assert len(msgs) >= 2
    assert msgs[-1]['content'].startswith('short')


# ── Compaction tests ──────────────────────────────────────────────────────────

class TestCompaction:
    """Tests for inline context compaction via compact_callback."""

    def _make_mm(self, max_tokens=40, callback=None):
        return MessageManager(max_tokens=max_tokens, compact_callback=callback)

    def test_compact_callback_called_on_overflow(self):
        """compact_callback receives the dropped messages when overflow occurs."""
        captured = []

        def cb(msgs):
            captured.extend(msgs)
            return "summary of dropped messages"

        mm = self._make_mm(max_tokens=30, callback=cb)
        mm.append("system", "sys")
        for i in range(8):
            mm.append("user", f"user turn {i} " + "x" * 20)
            mm.append("assistant", f"assistant turn {i} " + "y" * 20)

        assert len(captured) > 0, "compact_callback should have been called"

    def test_compacted_context_injected_inline(self):
        """The summary returned by compact_callback is present in the conversation."""
        summary_text = "PRIOR CONTEXT: user asked to fix auth.py"

        def cb(msgs):
            return summary_text

        mm = self._make_mm(max_tokens=30, callback=cb)
        mm.append("system", "sys")
        for i in range(8):
            mm.append("user", f"message {i} " + "x" * 20)
            mm.append("assistant", f"reply {i} " + "y" * 20)

        contents = [m["content"] for m in mm.all()]
        assert any(summary_text in c for c in contents), (
            "Compacted summary should be present in conversation history"
        )

    def test_compacted_context_contains_xml_wrapper(self):
        """Compacted message is wrapped in the canonical compaction_summary envelope."""

        def cb(msgs):
            return "the summary"

        mm = self._make_mm(max_tokens=30, callback=cb)
        mm.append("system", "sys")
        for i in range(8):
            mm.append("user", f"u{i} " + "x" * 25)
            mm.append("assistant", f"a{i} " + "y" * 25)

        all_content = "\n".join(m["content"] for m in mm.all())
        assert "<compaction_summary nonce=" in all_content

    def test_compacted_message_placed_after_system(self):
        """The compacted context message is inserted right after the system message."""

        def cb(msgs):
            return "summary"

        mm = self._make_mm(max_tokens=30, callback=cb)
        mm.append("system", "sys")
        for i in range(8):
            mm.append("user", f"u{i} " + "x" * 20)
            mm.append("assistant", f"a{i} " + "y" * 20)

        msgs = mm.all()
        assert msgs[0]["role"] == "system"
        assert msgs[1]["role"] == "assistant"
        assert "<compaction_summary nonce=" in msgs[1]["content"]

    def test_no_compaction_without_callback(self):
        """Without compact_callback, old silent-drop behaviour is preserved."""
        mm = MessageManager(max_tokens=30)  # no callback
        mm.append("system", "sys")
        for i in range(8):
            mm.append("user", f"u{i} " + "x" * 20)
            mm.append("assistant", f"a{i} " + "y" * 20)

        contents = "\n".join(m["content"] for m in mm.all())
        assert "<compaction_summary nonce=" not in contents

    def test_compact_callback_failure_is_non_fatal(self):
        """If compact_callback raises, truncation still completes normally."""
        def bad_cb(msgs):
            raise RuntimeError("LLM unavailable")

        mm = self._make_mm(max_tokens=30, callback=bad_cb)
        mm.append("system", "sys")
        for i in range(8):
            mm.append("user", f"u{i} " + "x" * 20)
            mm.append("assistant", f"a{i} " + "y" * 20)

        # Should not raise; token count should be within limit
        total = sum(mm._estimate_tokens(m["content"]) for m in mm.all())
        assert total <= mm.max_tokens + mm._COMPACT_BUDGET # type: ignore[operator]


class TestContextBuilderSessionSummary:
    """Tests that TASK_STATE.md is auto-injected into the prompt.

    TG-9: session_summary is a volatile block — it lives in the trailing
    ``<turn_state>`` reminder (appended after the history), NOT in the
    cacheable system-message prefix.
    """

    def test_task_state_injected_when_present(self, tmp_path, monkeypatch):
        from src.core.context.context_builder import ContextBuilder

        agent_ctx = tmp_path / ".codingAgent"
        agent_ctx.mkdir()
        task_state = agent_ctx / "TASK_STATE.md"
        task_state.write_text(
            "# Current Task\nFix auth bug\n\n"
            "# Current State\nIn progress\n\n"
            "# Next Step\nRun tests"
        )
        monkeypatch.chdir(tmp_path)

        cb = ContextBuilder()
        msgs = cb.build_prompt(
            role_name="coder",
            active_skills=[],
            task_description="do something",
            tools=[],
            conversation=[],
        )
        system_content = msgs[0]["content"]
        trailing_content = msgs[-1]["content"]
        assert "<session_summary>" not in system_content
        assert "<session_summary>" in trailing_content
        assert "Fix auth bug" in trailing_content

    def test_empty_task_state_not_injected(self, tmp_path, monkeypatch):
        from src.core.context.context_builder import ContextBuilder

        agent_ctx = tmp_path / ".codingAgent"
        agent_ctx.mkdir()
        task_state = agent_ctx / "TASK_STATE.md"
        task_state.write_text("# Current Task\n\n# Completed Steps\n\n# Next Step")
        monkeypatch.chdir(tmp_path)

        cb = ContextBuilder()
        msgs = cb.build_prompt(
            role_name="coder",
            active_skills=[],
            task_description="do something",
            tools=[],
            conversation=[],
        )
        assert all(
            "<session_summary>" not in str(m.get("content", "")) for m in msgs
        )

    def test_missing_task_state_file_does_not_crash(self, tmp_path, monkeypatch):
        from src.core.context.context_builder import ContextBuilder

        monkeypatch.chdir(tmp_path)  # no .codingAgent dir

        cb = ContextBuilder()
        msgs = cb.build_prompt(
            role_name="coder",
            active_skills=[],
            task_description="do something",
            tools=[],
            conversation=[],
        )
        assert len(msgs) >= 1  # should not raise


class TestDistillerRicherFormat:
    """Tests for the enriched TASK_STATE.md format."""

    def test_compact_messages_to_prose_fallback(self):
        """compact_messages_to_prose returns a fallback when LLM is unavailable."""
        from src.core.memory.distiller import compact_messages_to_prose
        import unittest.mock as mock

        with mock.patch(
            "src.core.memory.distiller._call_llm_sync", side_effect=Exception("no LLM")
        ):
            result = compact_messages_to_prose(
                [{"role": "user", "content": "fix the bug"}]
            )
        assert isinstance(result, str)
        assert len(result) > 0

    def test_compact_messages_empty_returns_empty(self):
        from src.core.memory.distiller import compact_messages_to_prose
        result = compact_messages_to_prose([])
        assert result == ""

    def test_distill_context_writes_richer_format(self, tmp_path):
        """distill_context writes the enriched TASK_STATE.md when LLM succeeds."""
        from src.core.memory.distiller import distill_context
        import json
        import unittest.mock as mock

        (tmp_path / ".codingAgent").mkdir()
        rich_state = {
            "current_task": "Fix login bug",
            "current_state": "Identified root cause",
            "files_modified": ["src/auth.py"],
            "completed_steps": ["Read auth.py", "Found bug"],
            "errors_resolved": ["AttributeError fixed"],
            "next_step": "Apply fix",
        }

        with mock.patch(
            "src.core.memory.distiller._call_llm_sync",
            return_value=json.dumps(rich_state),
        ):
            _ = distill_context(
                [{"role": "user", "content": "fix auth"}],
                working_dir=tmp_path,
            )

        task_state = (tmp_path / ".codingAgent" / "TASK_STATE.md").read_text()
        assert "Fix login bug" in task_state
        assert "Identified root cause" in task_state
        assert "src/auth.py" in task_state
        assert "AttributeError fixed" in task_state
        assert "# Files Modified" in task_state
        assert "# Errors Resolved" in task_state


def test_sync_msg_mgr_with_final_history_never_fires_compact_callback():
    """Post-commit history sync must not invoke synchronous LLM compact_callback."""
    from types import SimpleNamespace
    from src.core.orchestration.inference_loop_responses import (
        _sync_msg_mgr_with_final_history,
    )

    callback_calls = []

    def _boom_callback(msgs):
        callback_calls.append(msgs)
        return "unexpected llm summary"

    mgr = MessageManager(max_tokens=100, compact_callback=_boom_callback)
    mgr.append("user", "initial task")
    orch = SimpleNamespace(msg_mgr=mgr)

    large_history = [
        {"role": "user", "content": "initial task"},
        {"role": "assistant", "content": "working " * 200},
        {"role": "user", "content": "tool output " * 200},
        {"role": "assistant", "content": "final answer"},
    ]
    _sync_msg_mgr_with_final_history(orch, {"history": large_history})

    assert callback_calls == []
    assert mgr.compact_callback is _boom_callback
    assert any("final answer" in str(m.get("content", "")) for m in mgr.messages)



# ---------------------------------------------------------------------------
# DP-10g pinning tests (Nov-28 audit §6.6 / §12.2 residuals)
# ---------------------------------------------------------------------------


def test_message_tokens_counts_tool_calls_payload():
    """_total_tokens must include tool_calls JSON, not just content (§12.2 residual)."""
    mm = MessageManager()
    payload = [{"id": "1", "function": {"name": "f", "arguments": " ".join(f"arg{i}" for i in range(200))}}]
    msg = {"role": "assistant", "content": "short", "tool_calls": payload}
    assert mm._message_tokens(msg) > mm._estimate_tokens("short") * 5
    mm.append("assistant", "short", tool_calls=payload)
    assert mm._total_tokens() >= mm._message_tokens(mm.messages[-1])


def test_truncation_accounts_tool_calls_payload_tokens():
    """A message whose bulk is in tool_calls must be dropped by truncation."""
    mm = MessageManager(max_tokens=120)
    mm.append("system", "sys")
    mm.append(
        "assistant",
        "short",
        tool_calls=[
            {
                "id": "1",
                "function": {"name": "f", "arguments": " ".join(f"arg{i}" for i in range(300))},
            }
        ],
    )
    for i in range(6):
        mm.append("user", f"u{i} " + "w" * 30)
    assert mm._total_tokens() <= 120
    # Content-only accounting would have kept the heavy assistant message.
    assert not any(m.get("tool_calls") for m in mm.all())


def test_tokenizer_is_resolved_once_per_process():
    """§12.2: encoding_for_model must not run per message; cache is shared."""
    from src.core.orchestration import message_manager as mm_mod

    mm_mod._resolve_tokenizer.cache_clear()
    try:
        mm = MessageManager()
        first = mm_mod._resolve_tokenizer()
        assert mm_mod._resolve_tokenizer() is first  # cache hit, same object
        assert mm._estimate_tokens("hello world") >= 1
    finally:
        mm_mod._resolve_tokenizer.cache_clear()


def test_commit_truncation_aborts_on_mutation_seq_change():
    """A stale plan must not revert a mutation that raced ahead of the callback."""
    mm = MessageManager()
    mm.append("system", "sys")
    mm.append("user", "bulk " * 200)
    mm.max_tokens = 100  # set after appends so no auto-truncation ran yet
    with mm._lock:
        plan = mm._plan_truncation()
    assert plan is not None
    seq_before = mm._mutation_seq
    mm._mutation_seq += 1  # simulate an append/clear racing ahead
    assert mm._commit_truncation(plan) is False
    # Messages untouched by the stale plan.
    assert len(mm.messages) == 2
    assert mm._mutation_seq == seq_before + 1


def test_commit_truncation_aborts_on_messages_list_reassignment():
    """Direct ``messages = [...]`` write-backs invalidate the plan via identity."""
    mm = MessageManager()
    mm.append("system", "sys")
    mm.append("user", "bulk " * 200)
    mm.max_tokens = 100
    with mm._lock:
        plan = mm._plan_truncation()
    assert plan is not None
    mm.messages = list(mm.messages)  # reassignment keeps content, breaks identity
    assert mm._commit_truncation(plan) is False
    assert len(mm.messages) == 2


def test_commit_truncation_succeeds_without_race():
    mm = MessageManager()
    mm.append("system", "sys")
    for i in range(8):
        mm.append("user", f"filler {i} " + "word " * 30)
    mm.max_tokens = 100
    with mm._lock:
        plan = mm._plan_truncation()
    assert plan is not None
    assert mm._commit_truncation(plan) is True
    assert mm._total_tokens() <= 100


def test_mutation_during_compact_callback_is_not_reverted():
    """End-to-end: a racing append during the (lock-free) callback survives."""
    mm = MessageManager(max_tokens=650)  # > _COMPACT_BUDGET so target stays positive
    raced = []

    def cb(dropped):
        if not raced:
            raced.append(True)
            mm.append("user", "raced message that must survive " + "word " * 10)
        return "summary"

    mm.compact_callback = cb
    mm.append("system", "sys")
    for i in range(20):
        mm.append("user", f"filler {i} " + "word " * 40)

    assert raced, "callback never fired"
    assert any("raced message" in str(m.get("content", "")) for m in mm.all())


def test_compact_callback_failure_still_commits_truncation():
    """Callback errors are non-fatal: the truncated list is still committed."""
    def bad_cb(dropped):
        raise RuntimeError("llm down")

    mm = MessageManager(max_tokens=650, compact_callback=bad_cb)
    mm.append("system", "sys")
    for i in range(20):
        mm.append("user", f"filler {i} " + "word " * 40)
    # Truncation committed despite the callback failure.
    assert mm._total_tokens() <= mm.max_tokens
    assert len(mm.all()) < 21


# ---------------------------------------------------------------------------
# FU23-M3 (system-drop half): the system message is never droppable
# ---------------------------------------------------------------------------


def test_system_message_never_dropped_when_oversized():
    """FU23-M3: an oversized system message must not be silently amputated;
    non-system truncation still works."""
    mm = MessageManager(max_tokens=20)
    # Repeated words (not a z-run): ANY estimator sees this as oversized
    # (the regex fallback counts a z-run as a single token).
    mm.append("system", "sys " + "word " * 500)
    for i in range(5):
        mm.append("user", f"u{i} " + "word " * 30)

    msgs = mm.all()
    roles = [m["role"] for m in msgs]
    assert "system" in roles  # never dropped
    assert msgs[0]["role"] == "system"
    # Non-system messages were still truncated away.
    assert roles.count("user") < 5


def test_system_never_drop_path_warns():
    """FU23-M3: the never-drop path is loud, not silent."""
    # Cannot use pytest's caplog fixture because tests are run with
    # -p no:logging (which disables the logging plugin).  Use a manual
    # logging.Handler instead (repo pattern).
    import logging

    captured: list = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            captured.append(record)

    handler = _Capture(level=logging.WARNING)
    target_logger = logging.getLogger("src.core.orchestration.message_manager")
    target_logger.addHandler(handler)
    try:
        mm = MessageManager(max_tokens=20)
        mm.append("system", "sys " + "word " * 500)
        mm.append("user", "u0 " + "word " * 30)
        assert any("FU23-M3" in r.getMessage() for r in captured)
    finally:
        target_logger.removeHandler(handler)
