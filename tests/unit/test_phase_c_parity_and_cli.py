"""Regression tests for Phase C parity, CLI eval, lazy paths, and TUI boundary fixes."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest


def test_thinking_mode_is_single_canonical_enum():
    from src.core.inference.model_capability_profile import ThinkingMode as MCPThinkingMode
    from src.core.inference.thinking_utils import ThinkingMode as TUThinkingMode

    assert MCPThinkingMode is TUThinkingMode


def test_anthropic_adapter_wires_extended_thinking_and_omits_temperature():
    from src.core.inference.adapters.anthropic_adapter import AnthropicAdapter

    adapter = AnthropicAdapter(api_key="test-key")
    payload, ep = adapter._build_payload(
        messages=[{"role": "user", "content": "Solve this"}],
        model_name="claude-sonnet-4-6",
        kwargs={"max_tokens": 512, "temperature": 0.4, "reasoning_effort": "medium"},
    )
    assert ep and ep.endswith("/messages")
    assert payload["thinking"]["type"] == "enabled"
    assert payload["thinking"]["budget_tokens"] == 2560
    assert payload["max_tokens"] > payload["thinking"]["budget_tokens"]
    assert "temperature" not in payload


def test_openai_compat_forwards_reasoning_effort_and_parses_cached_tokens(monkeypatch):
    from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter

    openai_adapter = OpenAICompatibleAdapter(
        base_url="https://api.openai.com/v1",
        api_key="test-key",
        name="openai",
        provider={"name": "OpenAI", "type": "openai"},
    )
    payload, _ = openai_adapter._build_payload(
        messages=[{"role": "user", "content": "Think"}],
        model_name="o3",
        kwargs={"reasoning_effort": "high"},
    )
    assert payload["reasoning_effort"] == "high"

    # Cached token parsing: prompt_tokens_details.cached_tokens
    monkeypatch.setattr(
        openai_adapter,
        "_chat_internal",
        lambda *a, **kw: {
            "model": "o3",
            "choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
            "usage": {
                "prompt_tokens": 1000,
                "completion_tokens": 50,
                "prompt_tokens_details": {"cached_tokens": 750},
            },
        },
    )
    res = openai_adapter.generate([{"role": "user", "content": "hi"}], model="o3")
    assert res["ok"] is True
    assert res["cache_read_input_tokens"] == 750

    # Cached token parsing: Gemini cached_content_token_count
    monkeypatch.setattr(
        openai_adapter,
        "_chat_internal",
        lambda *a, **kw: {
            "model": "gemini-2.5-flash",
            "choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
            "usage": {
                "prompt_tokens": 500,
                "completion_tokens": 20,
                "cached_content_token_count": 300,
            },
        },
    )
    res2 = openai_adapter.generate([{"role": "user", "content": "hi"}], model="gemini-2.5-flash")
    assert res2["cache_read_input_tokens"] == 300


def test_providers_json_includes_anthropic_openai_openrouter_and_compat_alias():
    from src.core.inference.adapters.openai_compat_adapter import (
        Adapter,
        OpenAICompatibleAdapter,
        OpenaiCompatAdapter,
    )

    # The generic adapter module exposes resolver aliases so every
    # openai_compat-typed entry resolves regardless of camelize output.
    assert Adapter is OpenAICompatibleAdapter
    assert OpenaiCompatAdapter is OpenAICompatibleAdapter
    from src.core.inference.provider_schema import load_providers_file

    cfg_path = Path(__file__).resolve().parents[2] / "src" / "config" / "providers.json"
    entries = load_providers_file(cfg_path)
    by_type = {str(e.get("type")): e for e in entries if isinstance(e, dict)}
    for ptype in ("anthropic", "openai", "openrouter"):
        assert ptype in by_type
        assert by_type[ptype].get("active") is False


def test_get_active_model_id_prefers_active_provider_over_first(monkeypatch):
    from src.core.inference import thinking_utils
    from src.core.user_prefs import UserPrefs

    monkeypatch.setattr(UserPrefs, "load", classmethod(lambda cls, path=None, **kw: cls(data={})))
    monkeypatch.setattr(
        "src.core.inference.llm_manager.load_provider",
        lambda _p: [
            {"name": "first", "type": "first", "default_model": "m-first", "active": False},
            {"name": "second", "type": "second", "default_model": "m-active", "active": True},
        ],
    )
    assert thinking_utils.get_active_model_id() == "m-active"


def test_cli_eval_subcommand_dispatches(capsys):
    from src.main import main

    rc = main(["eval", "list"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "simple_function" in out


def test_lazy_codingagent_data_dir_resolution(tmp_path, monkeypatch):
    from src.core import config_loader, session_snapshot, user_prefs

    data_dir = tmp_path / "custom_data"
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(data_dir))
    monkeypatch.delenv("CODINGAGENT_PREFS", raising=False)

    assert config_loader._resolve_user_config_path() == data_dir / "config.json"
    assert session_snapshot._resolve_sessions_dir() == data_dir / "sessions"
    assert user_prefs._default_prefs_path() == data_dir / "prefs.json"


def test_messaging_exports_permission_and_validation_events():
    import src.core.messaging as msg

    for name in ("ToolPermissionGranted", "ToolPermissionDenied", "NodeResultValidationFailed"):
        assert hasattr(msg, name)
        assert name in msg.__all__


def test_sqlite_migrate_v3_mistakes_trigger_binds_rowid():
    from src.core.memory.sqlite_store_collaborators import SchemaManager

    conn = sqlite3.connect(":memory:")
    try:
        sm = SchemaManager.__new__(SchemaManager)
        sm._migrate_v3(conn)
        conn.execute(
            "INSERT INTO mistakes (session_id, summary, context, tool) VALUES (?, ?, ?, ?)",
            ("s1", "bad edit", "ctx", "edit_file_atomic"),
        )
        m_id = conn.execute("SELECT id FROM mistakes WHERE session_id='s1'").fetchone()[0]
        fts_rowid = conn.execute("SELECT rowid FROM mistakes_fts WHERE session_id='s1'").fetchone()[0]
        assert fts_rowid == m_id
    finally:
        conn.close()


def test_slash_help_documents_revert_reasoning_skill_and_markdown():
    from tui.tui_src.ui._app_slash_commands_mixin import SLASH_HELP

    assert "/revert" in SLASH_HELP
    assert "/reasoning" in SLASH_HELP
    assert "/skill" in SLASH_HELP
    assert "Markdown" in SLASH_HELP
