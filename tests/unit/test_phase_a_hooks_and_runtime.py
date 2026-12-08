"""Regression tests for Phase A Step 3:
- A5: `codingagent hooks status|approve|revoke` CLI + get_data_dir() trust store.
- A7: repo_context.py unwrapping real find_symbol / find_references dict shapes.
- A8: ProviderManager provider_supports_parallel_tools, OllamaAdapter timeout/redaction/payload,
      and model_capability_profile longest-key-first matching (claude-sonnet-4.6).
- A10: LAWS.md loaded by ContextBuilder & workspace_bootstrap persisted stably across Turn 1+.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Dict
from unittest.mock import MagicMock, patch

import pytest

from src.core.context.context_builder import ContextBuilder
from src.core.inference.adapters.ollama_adapter import OllamaAdapter
from src.core.inference.model_capability_profile import get_model_profile
from src.core.orchestration.graph.nodes.repo_context import _retrieve_context
from src.core.orchestration.loop_guards import augment_turn_messages
from src.core.orchestration.tool_hooks import (
    _trusted_hooks_store_path,
    is_project_hook_hash_trusted,
)
from src.main import main as cli_main


# ---------------------------------------------------------------------------
# A5: `codingagent hooks status|approve|revoke` CLI + canonical data dir
# ---------------------------------------------------------------------------


def test_hooks_cli_status_approve_revoke_lifecycle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    data_dir = tmp_path / "data"
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(data_dir))
    assert _trusted_hooks_store_path() == data_dir / "trusted_hooks.json"

    ws = tmp_path / "repo"
    hooks_dir = ws / ".codingAgent" / "hooks"
    hooks_dir.mkdir(parents=True)
    hook_file = hooks_dir / "pre_tool.sh"
    hook_file.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

    # 1. Initially unapproved
    rc = cli_main(["hooks", "status", "--workdir", str(ws), "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert len(out["hooks"]) == 1
    assert out["hooks"][0]["trusted"] is False
    assert not is_project_hook_hash_trusted(hook_file)

    # 2. Approve
    rc = cli_main(["hooks", "approve", "--workdir", str(ws), "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert len(out["approved"]) == 1
    assert is_project_hook_hash_trusted(hook_file)

    # 3. Tamper -> immediately untrusted
    hook_file.write_text("#!/bin/sh\necho pwned\n", encoding="utf-8")
    assert not is_project_hook_hash_trusted(hook_file)

    # 4. Re-approve then revoke
    assert cli_main(["hooks", "approve", "--workdir", str(ws), "--json"]) == 0
    capsys.readouterr()
    assert is_project_hook_hash_trusted(hook_file)

    rc = cli_main(["hooks", "revoke", "--workdir", str(ws), "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert len(out["revoked"]) == 1
    assert not is_project_hook_hash_trusted(hook_file)


# ---------------------------------------------------------------------------
# A7: repo_context unwraps real find_symbol / find_references dict results
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_repo_context_unwraps_real_symbol_and_reference_dict_shapes(tmp_path: Path):
    calls: list[str] = []

    class _FakeRegistry:
        def get(self, name: str):
            def _fn(**kwargs: Any) -> Dict[str, Any]:
                calls.append(name)
                if name == "find_symbol":
                    return {
                        "status": "ok",
                        "results": [
                            {
                                "file": "src/auth.py",
                                "name": "verify_token",
                                "snippet": "def verify_token(tok): ...",
                            }
                        ],
                    }
                if name == "find_references":
                    return {
                        "status": "ok",
                        "results": [
                            {
                                "file": "src/routes.py",
                                "line": 42,
                                "snippet": "verify_token(req.token)",
                            }
                        ],
                    }
                return {"status": "error"}

            return {"fn": _fn}

    orch = MagicMock()
    orch.tool_registry = _FakeRegistry()
    state: Dict[str, Any] = {
        "task": "Fix verify_token in src/auth.py",
        "working_dir": str(tmp_path),
        "rounds": 0,
    }
    snippets = await _retrieve_context(state, orch)

    # Never calls dead search_code stub
    assert "search_code" not in calls
    reasons = {s.get("reason") for s in snippets}
    assert "find_symbol" in reasons
    assert "find_references" in reasons
    files = {s.get("file_path") for s in snippets}
    assert "src/auth.py" in files
    assert "src/routes.py" in files


# ---------------------------------------------------------------------------
# A8: Inference fixes (parallel tools key, OllamaAdapter timeout/redaction, claude-sonnet-4.6)
# ---------------------------------------------------------------------------


def test_provider_manager_reads_provider_supports_parallel_tools():
    from src.core.inference.provider_manager import ProviderManager

    pm = ProviderManager.__new__(ProviderManager)
    adapter = MagicMock()
    adapter.provider = {"type": "nvidia", "provider_supports_parallel_tools": True}
    adapter.supports_parallel_tools = False
    adapter.supports_function_call = True
    adapter.supports_streaming = True
    adapter.default_model = "meta/llama-3.1-70b"
    adapter.context_window = 131072
    pm._providers = {"nvidia": adapter}
    pm._initialized = True
    pm._active_context_length = {}
    pm._default_provider = "nvidia"
    pm._lock = asyncio.Lock()

    caps = pm.get_provider_capabilities("nvidia")
    assert caps["provider_supports_parallel_tools"] is True


def test_ollama_adapter_honors_timeout_strips_internal_keys_and_redacts_errors():
    adapter = OllamaAdapter(models=["qwen3:8b"], base_url="http://127.0.0.1:11434/api")
    captured: Dict[str, Any] = {}

    def _fake_post_retry(url: str, payload: Dict[str, Any], timeout: float = 0.0):
        captured["payload"] = payload
        captured["timeout"] = timeout
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = {"model": "qwen3:8b", "message": {"role": "assistant", "content": "ok"}}
        return resp

    adapter._post_generation_with_retry = _fake_post_retry  # type: ignore[method-assign]
    out = adapter._chat_internal(
        [{"role": "user", "content": "hi"}],
        model="qwen3:8b",
        timeout=42.5,
        correlation_id="corr-123",
        max_tokens=256,
    )
    assert out["response"] == "ok"
    assert captured["timeout"] == 42.5
    assert "correlation_id" not in captured["payload"]
    assert "max_tokens" not in captured["payload"]
    assert captured["payload"]["options"]["num_predict"] == 256

    # Redact secrets on error path
    fake_secret = "sk-" + "ant-api03-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"

    def _boom(*a: Any, **kw: Any):
        raise RuntimeError(f"auth header leaked {fake_secret}")

    adapter._post_generation_with_retry = _boom  # type: ignore[method-assign]
    err_out = adapter._chat_internal([{"role": "user", "content": "hi"}], model="qwen3:8b")
    assert fake_secret not in err_out["meta"]["exception"]


def test_model_capability_profile_matches_claude_sonnet_4_6_before_generic_claude():
    prof = get_model_profile("claude-sonnet-4.6")
    assert prof.max_context == 1_000_000


# ---------------------------------------------------------------------------
# A10: LAWS.md loaded by ContextBuilder & workspace_bootstrap KV-cache stability
# ---------------------------------------------------------------------------


def test_context_builder_includes_laws_md_in_identity(tmp_path: Path):
    cb = ContextBuilder(working_dir=str(tmp_path))
    assert "# LAWS" in cb.soul
    assert "Zero elision" in cb.soul


def test_augment_turn_messages_persists_workspace_bootstrap_across_turns(tmp_path: Path):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
    state: Dict[str, Any] = {"working_dir": str(tmp_path)}
    turn0_msgs = [{"role": "system", "content": "sys"}, {"role": "user", "content": "Fix bug"}]
    t0 = augment_turn_messages(turn0_msgs, state, turns_taken=0)
    assert "<workspace_bootstrap>" in t0[1]["content"]
    assert state.get("_workspace_bootstrap")

    turn1_msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "Fix bug"},
        {"role": "assistant", "content": "Checking..."},
        {"role": "user", "content": "Continue"},
    ]
    t1 = augment_turn_messages(turn1_msgs, state, turns_taken=1)
    # First user message stays byte-identical across turns (KV-cache stability)
    assert t1[1]["content"] == t0[1]["content"]
    assert "<workspace_bootstrap>" not in t1[-1]["content"]
