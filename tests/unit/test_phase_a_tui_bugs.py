"""Regression tests for Phase A Step 4: TUI functional bugs (A9) and ContextController retirement."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from unittest.mock import MagicMock

from tui.tui_src.ui._bridge_provider import BridgeProviderMixin
from tui.tui_src.ui.features.settings.screen import _is_local_provider


def test_settings_classifies_llama_server_and_mlx_as_local_providers():
    assert _is_local_provider({"type": "llama_server"}) is True
    assert _is_local_provider({"type": "llama-server"}) is True
    assert _is_local_provider({"type": "mlx"}) is True
    assert _is_local_provider({"type": "mlx_lm"}) is True
    assert _is_local_provider({"type": "strata"}) is True
    assert _is_local_provider({"type": "gemini"}) is False


def test_provider_unavailable_notification_has_no_raw_rich_markup():
    posted = []

    class _Dummy(BridgeProviderMixin):
        def _post(self, msg):
            posted.append(msg)

    _Dummy()._on_provider_unavailable({"reason": "Connection refused"})
    assert len(posted) == 1
    assert "[bold" not in posted[0].message
    assert "[dim]" not in posted[0].message
    assert "Connection refused" in posted[0].message


def test_setup_start_sample_uses_user_input_selector_not_chat_input():
    src = Path("tui/tui_src/ui/app.py").read_text(encoding="utf-8")
    assert '"#chat_input"' not in src
    assert '"#user_input"' in src


def test_context_controller_module_retired_and_budget_uses_token_monitor():
    assert importlib.util.find_spec("src.core.context.context_controller") is None
    assert importlib.util.find_spec("src.core.context.retrieved_snippets") is None

    from src.core.orchestration.orchestrator_helpers import get_budget_status_impl

    orch = MagicMock()
    budget = MagicMock(
        used_tokens=1500,
        max_tokens=32000,
        usage_ratio=1500 / 32000,
        should_compact=False,
        should_warn=False,
        current_turn=2,
    )
    orch.token_monitor.get_budget.return_value = budget
    status = get_budget_status_impl(orch, "s1")
    assert status["used_tokens"] == 1500
    assert "context_budget" not in status
