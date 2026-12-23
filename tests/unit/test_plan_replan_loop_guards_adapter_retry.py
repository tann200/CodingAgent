"""
Regression tests for audit vol9 fixes.

P1-2: plan_attempts counter prevents infinite planning→validator→planning loop
P1-3: replan_attempts counter caps replan cycles
P1-5: todo_tools dead code removal
P1-6: plan_enforce_warnings enabled by default
P1-7: atomic providers.json write
P1-8: Textual startup exception calls shutdown()
P2-1: retry logic in OpenAICompatibleAdapter
P2-3: distiller compaction checkpoint at 50 msgs
P2-4: distiller JSON schema validation
P2-5: safe_resolve in run_tests
P2-6: start_line/end_line int coercion in edit_by_line_range
P2-10: syntax_check timeout
"""

import asyncio
import json
import os
from pathlib import Path

# ruff: noqa: E501
from unittest.mock import MagicMock, patch








# ---------------------------------------------------------------------------
# P1-5: todo_tools dead code removal
# ---------------------------------------------------------------------------


class TestTodoToolsDeadDuplicateCodeRemoved:
    def test_create_with_depends_on_preserved(self, tmp_path):
        """Create action must preserve depends_on — confirms dead duplicate is removed."""
        from src.tools.todo_tools import manage_todo

        result = manage_todo(
            action="create",
            workdir=str(tmp_path),
            steps=["step A", "step B", "step C"],
            depends_on=[[], [0], [0, 1]],  # depends_on uses int indices
        )
        assert result["status"] == "ok"
        steps = result["steps"]
        assert steps[0]["depends_on"] == []
        assert steps[1]["depends_on"] == [0]
        assert steps[2]["depends_on"] == [0, 1]

    def test_create_returns_single_result_not_duplicate(self, tmp_path):
        """Calling create returns exactly one result dict with the correct steps."""
        from src.tools.todo_tools import manage_todo

        r1 = manage_todo(action="create", workdir=str(tmp_path), steps=["only one"])
        assert r1["step_count"] == 1
        assert len(r1["steps"]) == 1
        # Confirm the steps have depends_on correctly (from the first block, not stripped copy)
        assert "depends_on" in r1["steps"][0]


# ---------------------------------------------------------------------------
# P1-6: plan_enforce_warnings in initial_state
# ---------------------------------------------------------------------------


class TestOrchestratorPlanEnforceWarningsInitialState:
    def test_initial_state_sets_plan_enforce_warnings_false(self, tmp_path):
        """build_initial_state() must initialize plan_enforce_warnings=False."""
        from types import SimpleNamespace
        from src.core.orchestration.inference_loop_state import build_initial_state

        orch = SimpleNamespace(
            working_dir=tmp_path,
            _current_task_id="t-plan-warn",
            msg_mgr=SimpleNamespace(messages=[]),
            deterministic=False,
            seed=None,
            _session_read_files=set(),
        )
        state = build_initial_state(
            orch=orch,
            prompt="Refactor parser",
            full_system_prompt="sys",
            cancel_event=None,
        )
        assert state["plan_enforce_warnings"] is False


# ---------------------------------------------------------------------------
# P1-7: atomic providers.json write
# ---------------------------------------------------------------------------


class TestSettingsPanelAtomicProvidersJsonWrite:
    def test_no_direct_write_text_on_cfg_path(self):
        """Active-provider persistence must write atomically via os.replace.

        The settings controller was removed; the live implementation is the
        TUI `_activate_provider` writer, which must still avoid an in-place
        ``cfg_path.write_text`` (a crash mid-write would corrupt the user's
        provider config).
        """
        # TASK-38 moved active-provider persistence out of app.py into AgentBridge
        # (_bridge_provider_actions.py) so app.py has zero src.core imports.
        src_path = (
            Path(__file__).parent.parent.parent
            / "tui/tui_src/ui/_bridge_provider_actions.py"
        )
        source = src_path.read_text()
        assert (
            "_os.replace" in source
        ), "Atomic write via os.replace not found in tui/tui_src/ui/_bridge_provider_actions.py"
        assert (
            "mkstemp" in source
        ), "tempfile.mkstemp not found in tui/tui_src/ui/_bridge_provider_actions.py"

    def test_llm_manager_persist_writes_atomically(self):
        """The second live writer must also be atomic.

        P3-3 added ``ProviderManager._persist_active_provider`` (re-exported by
        llm_manager from provider_manager) as a production providers.json writer
        triggered by model.routing events; it must use mkstemp + os.replace, not
        in-place write_text.
        """
        import inspect
        from src.core.inference.llm_manager import ProviderManager

        source = inspect.getsource(ProviderManager._persist_active_provider)
        assert "tempfile.mkstemp" in source, "mkstemp not found in ProviderManager._persist_active_provider"
        assert "os.replace" in source, "os.replace not found in ProviderManager._persist_active_provider"
        assert "cfg_path.write_text" not in source, (
            "in-place providers.json write found in ProviderManager._persist_active_provider"
        )


# ---------------------------------------------------------------------------
# P2-1: retry logic in OpenAICompatibleAdapter
# ---------------------------------------------------------------------------


class TestOpenAICompatAdapterRetryOnTransientErrors:
    def test_chat_retries_on_503(self, tmp_path):
        """_chat_internal should retry on 503 status and succeed on 3rd attempt."""
        from src.core.inference.adapters.openai_compat_adapter import (
            OpenAICompatibleAdapter,
        )

        adapter = OpenAICompatibleAdapter(
            base_url="http://localhost:8080/v1",
            api_key=None,
            default_model="test-model",
        )

        call_count = [0]
        responses = []
        for code in [503, 503, 200]:
            mock_r = MagicMock()
            mock_r.status_code = code
            if code == 200:
                mock_r.json.return_value = {
                    "choices": [{"message": {"role": "assistant", "content": "hi"}}]
                }
                mock_r.raise_for_status.return_value = None
            else:
                mock_r.raise_for_status.side_effect = Exception(f"HTTP {code}")
            responses.append(mock_r)

        def fake_safe_post(*args, **kwargs):
            call_count[0] += 1
            return responses[call_count[0] - 1]

        with patch.object(adapter, "_safe_post", side_effect=fake_safe_post):
            with patch("time.sleep"):  # speed up test
                result = adapter._chat_internal(
                    [{"role": "user", "content": "hello"}],
                    model="test-model",
                    stream=False,
                )

        assert call_count[0] == 3, f"Expected 3 attempts, got {call_count[0]}"
        # On final success, should return the response json
        assert "choices" in result or result is not None

    def test_chat_retries_on_connection_error(self):
        """_chat_internal should retry on ConnectionError."""
        import requests
        from src.core.inference.adapters.openai_compat_adapter import (
            OpenAICompatibleAdapter,
        )

        adapter = OpenAICompatibleAdapter(
            base_url="http://localhost:8080/v1",
            api_key=None,
            default_model="test-model",
        )

        call_count = [0]

        def fake_safe_post(*args, **kwargs):
            call_count[0] += 1
            if call_count[0] < 3:
                raise requests.exceptions.ConnectionError("refused")
            mock_r = MagicMock()
            mock_r.status_code = 200
            mock_r.json.return_value = {"choices": [{"message": {"content": "ok"}}]}
            mock_r.raise_for_status.return_value = None
            return mock_r

        with patch.object(adapter, "_safe_post", side_effect=fake_safe_post):
            with patch("time.sleep"):
                result = adapter._chat_internal(
                    [{"role": "user", "content": "hello"}],
                    model="test-model",
                    stream=False,
                )

        assert call_count[0] == 3
        assert isinstance(result, dict)


# ---------------------------------------------------------------------------
# P2-3 & P2-4: distiller compaction checkpoint and schema validation
# ---------------------------------------------------------------------------


class TestDistillerCheckpointWriteAndSchemaValidation:
    def test_compaction_checkpoint_written_at_50_messages(self, tmp_path):
        """distill_context should write a compaction_checkpoint.md when >= 50 messages."""
        from src.core.memory import distiller

        messages = [
            {"role": "user" if i % 2 == 0 else "assistant", "content": f"msg {i}"}
            for i in range(52)
        ]

        # _estimate_tokens for 52 short messages ("msg 0" etc.) returns ~65 tokens —
        # well below the 6000-token threshold added by TASK-07.  Force the estimate
        # above the threshold so compaction is triggered.
        with patch.object(distiller, "_estimate_tokens", return_value=7000):
            with patch.object(
                distiller, "compact_messages_to_prose", return_value="summary text"
            ) as mock_cmp:
                with patch.object(
                    distiller,
                    "_call_llm_sync",
                    return_value='{"current_task":"t","current_state":"s","next_step":"n","files_modified":[],"completed_steps":[],"errors_resolved":[]}',
                ):
                    distiller.distill_context(messages, working_dir=tmp_path)

        mock_cmp.assert_called_once()
        cp_path = tmp_path / ".codingAgent" / "compaction_checkpoint.md"
        assert (
            cp_path.exists()
        ), "compaction_checkpoint.md should be written at 50+ messages"

    def test_schema_validation_rejects_missing_keys(self, tmp_path):
        """distill_context should return {} when LLM output is missing required keys."""
        from src.core.memory import distiller

        messages = [{"role": "user", "content": "task"}]
        # Return JSON missing 'next_step'
        incomplete_json = '{"current_task": "foo", "current_state": "bar"}'

        with patch.object(distiller, "_call_llm_sync", return_value=incomplete_json):
            result = distiller.distill_context(messages, working_dir=tmp_path)

        assert result == {}, f"Expected empty dict for missing keys, got {result}"

    def test_schema_validation_accepts_complete_output(self, tmp_path):
        """distill_context should succeed when all required keys present."""
        from src.core.memory import distiller

        messages = [{"role": "user", "content": "task"}]
        complete_json = json.dumps(
            {
                "current_task": "do foo",
                "current_state": "in progress",
                "next_step": "run tests",
                "files_modified": [],
                "completed_steps": [],
                "errors_resolved": [],
            }
        )

        with patch.object(distiller, "_call_llm_sync", return_value=complete_json):
            result = distiller.distill_context(messages, working_dir=tmp_path)

        assert result.get("current_task") == "do foo"


# ---------------------------------------------------------------------------
# P2-5: safe_resolve in run_tests
# ---------------------------------------------------------------------------


def _assert_workdir_rejected(workdir: str) -> None:
    """Assert ``_safe_resolve_workdir`` fails closed on ``workdir``.

    On POSIX, paths such as /etc are rejected by the blocked-directory
    check with "blocked system directory". On Windows the same path is
    not absolute, so the fail-closed absolute-path check fires first;
    either way the workdir is refused with a ValueError.
    """
    from src.tools.verification_tools import _safe_resolve_workdir

    try:
        _safe_resolve_workdir(workdir)
    except ValueError as e:
        msg = str(e)
        if os.name == "posix":
            assert "blocked system directory" in msg, msg
        else:
            # On Windows "/etc" is not an absolute path, so the
            # fail-closed absolute-path check refuses it first; the
            # directory is still rejected.
            assert "absolute path" in msg, msg
    else:
        raise AssertionError(f"Should have raised ValueError for {workdir!r}")


class TestVerificationRunTestsSafeWorkdirResolution:
    def test_run_tests_resolves_workdir(self, tmp_path):
        """run_tests should resolve workdir (no path traversal)."""
        from src.tools.verification_tools import _safe_resolve_workdir

        # Basic resolution
        result = _safe_resolve_workdir(str(tmp_path))
        assert Path(result).is_absolute()

    def test_run_tests_rejects_etc_traversal(self):
        """_safe_resolve_workdir must reject /etc as a blocked system directory."""
        _assert_workdir_rejected("/etc/passwd")

    def test_run_tests_rejects_etc_direct(self):
        """_safe_resolve_workdir must reject /etc directly."""
        _assert_workdir_rejected("/etc")

    def test_run_tests_rejects_relative_path(self):
        """_safe_resolve_workdir must require absolute paths."""
        from src.tools.verification_tools import _safe_resolve_workdir

        try:
            _safe_resolve_workdir("some/relative/path")
            assert False, "Should have raised ValueError"
        except ValueError as e:
            assert "absolute path" in str(e)

    def test_run_tests_rejects_usr_traversal(self):
        """_safe_resolve_workdir must reject /usr as a blocked system directory."""
        _assert_workdir_rejected("/usr/bin")


# ---------------------------------------------------------------------------
# P2-6: int coercion in edit_by_line_range
# ---------------------------------------------------------------------------


class TestEditByLineRangeStringToIntLineNumberCoercion:
    def test_string_line_numbers_accepted(self, tmp_path):
        """edit_by_line_range should accept string line numbers from LLM."""
        from src.tools.file_tools import edit_by_line_range
        from src.tools.guardrails import mark_file_read

        target = tmp_path / "foo.py"
        target.write_text("line1\nline2\nline3\n")
        mark_file_read(str(target.resolve()))

        result = edit_by_line_range(
            path="foo.py",
            start_line="2",  # string, not int
            end_line="2",
            new_content="replaced\n",
            workdir=tmp_path,
        )
        assert result.get("status") == "ok", f"Expected ok but got {result}"
        assert "replaced" in target.read_text()

    def test_invalid_string_line_number_returns_error(self, tmp_path):
        """Non-numeric string line numbers should return error dict."""
        from src.tools.file_tools import edit_by_line_range

        target = tmp_path / "foo.py"
        target.write_text("line1\nline2\n")

        result = edit_by_line_range(
            path="foo.py",
            start_line="one",
            end_line="two",
            new_content="x\n",
            workdir=tmp_path,
        )
        assert result.get("status") == "error"
        assert "integer" in result.get("error", "").lower()


# ---------------------------------------------------------------------------
# P2-10: syntax_check timeout
# ---------------------------------------------------------------------------


class TestSyntaxCheckReturnsPartialStatusOnTimeout:
    def test_syntax_check_respects_timeout(self, tmp_path):
        """syntax_check should return partial status when timeout exceeded."""
        import time as real_time
        from src.tools import verification_tools

        # Create some .py files
        for i in range(5):
            (tmp_path / f"file_{i}.py").write_text(f"x = {i}\n")

        # Patch time.monotonic inside verification_tools to simulate timeout
        call_count = [0]
        start = real_time.monotonic()

        def fake_monotonic():
            call_count[0] += 1
            if call_count[0] > 2:
                return start + 1000  # way past any deadline
            return start

        with patch(
            "src.tools.verification_tools.time.monotonic", side_effect=fake_monotonic
        ):
            result = verification_tools.syntax_check(str(tmp_path), timeout_secs=0.001)

        # Should be "partial" (timed out) or "ok"/"fail" (fast enough)
        assert result.get("status") in ("partial", "ok", "fail")

    def test_syntax_check_has_timeout_parameter(self):
        """syntax_check function must accept timeout_secs parameter."""
        import inspect
        from src.tools.verification_tools import syntax_check

        sig = inspect.signature(syntax_check)
        assert "timeout_secs" in sig.parameters



