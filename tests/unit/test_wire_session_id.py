"""WS-1 regression pins — wire-visible session attribution.

Covers the OpenCode-analogous session-id schema (``cas_`` prefix,
no-whitespace charset validation, length cap), the fail-closed payload
gate in ``OpenAICompatibleAdapter`` (``wireSessionId`` opt-in), the
``X-Session-Id`` header channel, the ``call_model`` kwargs injection
(and its survival into fallback re-dispatch), per-turn stickiness at
the frontier helper, and the providers.json / schema / factory wiring
for the ``wireSessionId`` entry option.

Multi-instance properties pinned here:
* same session id → same wire token across calls (stickiness);
* distinct session ids → distinct wire tokens (isolation);
* ids without a session context produce no wire attribution.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from src.core.inference.wire_session import (
    MAX_TOKEN_LEN,
    WIRE_SESSION_PREFIX,
    WIRE_SESSION_FIELD,
    WIRE_SESSION_HEADER,
    session_field_allowed,
    session_headers_from_kwargs,
    wire_session_token,
)


def _ok_response(model: str = "llama-3") -> dict:
    return {
        "choices": [
            {
                "message": {"role": "assistant", "content": "ok"},
                "finish_reason": "stop",
            }
        ],
        "model": model,
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


# ---------------------------------------------------------------------------
# Token schema (OpenCode analog: prefix + charset + no-whitespace validation)
# ---------------------------------------------------------------------------


class TestWireSessionToken:
    def test_hex_task_id_gets_cas_prefix(self):
        assert wire_session_token("d5aa3114effd") == "cas_d5aa3114effd"

    def test_resolver_fallback_id_hyphens_preserved(self):
        assert wire_session_token("session-abc123def456") == "cas_session-abc123def456"

    def test_same_input_same_token(self):
        # Property 1 (stickiness) at the token level.
        assert wire_session_token("turn-one") == wire_session_token("turn-one")

    def test_distinct_inputs_distinct_tokens(self):
        # Property 2 (isolation) at the token level.
        assert wire_session_token("instance-a") != wire_session_token("instance-b")

    @pytest.mark.parametrize("bad", ["", "   ", None, 123, object()])
    def test_unusable_candidates_yield_none(self, bad):
        assert wire_session_token(bad) is None

    def test_whitespace_rejected_per_opencode_schema(self):
        # OpenCode's session-id schema rejects ids containing whitespace.
        assert wire_session_token("ses\nion 1") is None

    def test_unsafe_chars_stripped(self):
        assert wire_session_token('a<b>c"d;e') == "cas_abcde"

    def test_length_capped(self):
        tok = wire_session_token("x" * 200)
        assert tok is not None
        assert len(tok) <= MAX_TOKEN_LEN
        assert tok.startswith(WIRE_SESSION_PREFIX)


class TestWireSessionHelpers:
    def test_headers_helper_only_with_token(self):
        assert session_headers_from_kwargs({}) is None
        assert session_headers_from_kwargs({"session_id": "cas_x"}) == {
            WIRE_SESSION_HEADER: "cas_x"
        }

    def test_field_allowed_reads_optin_flag(self):
        assert session_field_allowed(SimpleNamespace(wire_session_id=True)) is True
        assert session_field_allowed(SimpleNamespace()) is False
        assert session_field_allowed(object()) is False  # getattr default: fail-closed


# ---------------------------------------------------------------------------
# Adapter: fail-closed payload gate + unconditional header channel
# ---------------------------------------------------------------------------


class TestAdapterGating:
    @staticmethod
    def _adapter(**kw) -> "object":
        from src.core.inference.adapters.openai_compat_adapter import (
            OpenAICompatibleAdapter,
        )

        defaults = {
            "base_url": "http://localhost:1234/v1",
            "models": ["llama-3"],
            "name": "ws_test",
        }
        defaults.update(kw)
        return OpenAICompatibleAdapter(**defaults)

    @staticmethod
    def _capture_chat(adapter, **gen_kwargs) -> dict:
        captured: dict = {}

        def _post_safety(*args, **kwargs):
            # _safe_post(url, headers, payload, timeout=..., stream=...)
            captured["url"] = args[0]
            captured["headers"] = args[1]
            captured["payload"] = args[2]
            r = MagicMock()
            r.status_code = 200
            r.headers = {}
            r.json.return_value = _ok_response()
            return r

        with patch.object(adapter, "_safe_post", side_effect=_post_safety):
            adapter.generate(
                [{"role": "user", "content": "hi"}], model="llama-3", **gen_kwargs
            )
        return captured

    def test_wire_session_id_defaults_false(self):
        assert self._adapter().wire_session_id is False

    def test_opt_in_entry_sends_field_and_header(self):
        adapter = self._adapter(wire_session_id=True)
        cap = self._capture_chat(adapter, session_id="cas_deadbeef")
        assert cap["payload"].get(WIRE_SESSION_FIELD) == "cas_deadbeef"
        assert cap["headers"].get(WIRE_SESSION_HEADER) == "cas_deadbeef"

    def test_default_adapter_strips_field_fail_closed(self):
        adapter = self._adapter()  # no opt-in
        cap = self._capture_chat(adapter, session_id="cas_deadbeef")
        assert WIRE_SESSION_FIELD not in cap["payload"]
        # The header channel is unconditional (OpenCode analog): unknown
        # headers are ignored by strict providers.
        assert cap["headers"].get(WIRE_SESSION_HEADER) == "cas_deadbeef"

    def test_no_token_no_field_no_header(self):
        # Property 3: no session context → no wire attribution at all.
        adapter = self._adapter(wire_session_id=True)
        cap = self._capture_chat(adapter)
        assert WIRE_SESSION_FIELD not in cap["payload"]
        assert WIRE_SESSION_HEADER not in cap["headers"]


# ---------------------------------------------------------------------------
# call_model: kwargs injection (must survive fallback re-dispatch)
# ---------------------------------------------------------------------------


class TestCallModelInjection:
    @staticmethod
    def _patch_common(monkeypatch, captured) -> None:
        from src.core.inference import llm_manager

        async def _fake_internal(
            messages,
            provider=None,
            model=None,
            stream=False,
            format_json=False,
            tools=None,
            **kwargs,
        ):
            captured["kwargs"] = kwargs
            return _ok_response()

        monkeypatch.setattr(llm_manager, "_call_model_internal", _fake_internal)
        # Keep the test off global token-budget/telemetry state.
        monkeypatch.setattr(
            llm_manager, "_record_token_usage", lambda *a, **k: None, raising=False
        )

    @staticmethod
    def _run(monkeypatch, **call_kwargs):
        captured: dict = {}
        TestCallModelInjection._patch_common(monkeypatch, captured)
        from src.core.inference import llm_manager

        async def _go():
            return await llm_manager.call_model(
                [{"role": "user", "content": "hi"}], **call_kwargs
            )

        asyncio.run(_go())
        return captured

    def test_session_id_injected_as_cas_token(self, monkeypatch):
        cap = self._run(monkeypatch, session_id="deadbeef")
        assert cap["kwargs"].get("session_id") == "cas_deadbeef"

    def test_no_session_id_no_wire_field(self, monkeypatch):
        cap = self._run(monkeypatch)
        assert "session_id" not in cap["kwargs"]

    def test_sticky_across_turns_distinct_across_instances(self, monkeypatch):
        cap1 = self._run(monkeypatch, session_id="turn-one")
        cap2 = self._run(monkeypatch, session_id="turn-one")
        assert cap1["kwargs"]["session_id"] == cap2["kwargs"]["session_id"]
        cap3 = self._run(monkeypatch, session_id="instance-two")
        assert cap3["kwargs"]["session_id"] != cap1["kwargs"]["session_id"]

    def test_injection_preserves_existing_kwargs(self, monkeypatch):
        cap = self._run(monkeypatch, session_id="sid1", temperature=0.4)
        assert cap["kwargs"].get("temperature") == 0.4
        assert cap["kwargs"].get("session_id") == "cas_sid1"

    def test_token_survives_fallback_dispatch(self, monkeypatch):
        # The injection point must be *before* fallback re-dispatch, which
        # forwards only the kwargs dict.
        from src.core.inference import llm_manager

        async def _failing_internal(
            messages,
            provider=None,
            model=None,
            stream=False,
            format_json=False,
            tools=None,
            **kwargs,
        ):
            return {"ok": False, "error": "boom"}

        async def _fake_attempt(**fkwargs):
            captured["kwargs"] = fkwargs.get("kwargs")
            return {"ok": False, "error": "boom"}, None

        captured: dict = {}
        monkeypatch.setattr(llm_manager, "_call_model_internal", _failing_internal)
        monkeypatch.setattr(llm_manager, "_attempt_model_fallback", _fake_attempt)
        monkeypatch.setattr(
            llm_manager, "_record_token_usage", lambda *a, **k: None, raising=False
        )
        # Deterministic gates: privacy allows retry, cross-provider chain off.
        monkeypatch.setattr(llm_manager, "fallback_allowed_by_privacy", lambda: True)
        monkeypatch.setattr(
            llm_manager, "cross_provider_fallback_enabled", lambda: False
        )

        async def _go():
            return await llm_manager.call_model(
                [{"role": "user", "content": "hi"}],
                provider="ws_fb_test",
                session_id="fb-sid",
            )

        asyncio.run(_go())
        assert captured.get("kwargs", {}).get("session_id") == "cas_fb-sid"


# ---------------------------------------------------------------------------
# Frontier helper: per-turn stickiness at the source
# ---------------------------------------------------------------------------


class TestFrontierStickiness:
    def test_turn_helpers_send_task_id_as_session_id(self, monkeypatch):
        import src.core.orchestration.graph.nodes.frontier_turn_helpers as fth

        captured: dict = {}

        async def _fake_call_model(**kwargs):
            captured.update(kwargs)
            return _ok_response()

        monkeypatch.setattr(fth, "record_turn_token_usage", lambda *a, **k: None)
        orch = SimpleNamespace(_current_task_id="task-abc123", cancel_event=None)
        asyncio.run(
            fth.call_llm_for_turn_impl(
                [{"role": "user", "content": "hi"}],
                provider_name="basalt",
                model_name="qwen4-35b-a3b",
                orchestrator=orch,
                turns_taken=1,
                call_model_fn=_fake_call_model,
                tools_schema=[],
            )
        )
        assert captured.get("session_id") == "task-abc123"
        assert captured.get("provider") == "basalt"


# ---------------------------------------------------------------------------
# Config / schema / factory wiring
# ---------------------------------------------------------------------------


class TestConfigWiring:
    @staticmethod
    def _load_entries():
        path = Path(__file__).resolve().parents[2] / "src" / "config" / "providers.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            entries = data.get("providers", data)
        else:
            entries = data
        return entries

    def test_basalt_entry_opts_in(self):
        entries = self._load_entries()
        if isinstance(entries, dict):
            basalt = entries.get("basalt", {})
        else:
            basalt = next(e for e in entries if e.get("name") == "basalt")
        options = basalt.get("options", basalt)
        assert options.get("wireSessionId") is True

    def test_only_basalt_family_opts_in(self):
        entries = self._load_entries()
        if isinstance(entries, dict):
            items = list(entries.items())
        else:
            items = [(str(e.get("name")), e) for e in entries]
        opted = [
            key
            for key, val in items
            if (val.get("options", val) or {}).get("wireSessionId") is True
        ]
        # Both Basalt servers are on this computer and wire the session id;
        # no cloud provider does.
        assert opted == ["basalt", "basalt_qwen_abliterated"]

    def test_schema_roundtrip_wire_session(self):
        from src.core.inference.provider_schema import (
            entry_to_nested,
            nested_to_entry,
        )

        flat = {"name": "wsentry", "type": "openai_compat", "wire_session_id": True}
        nested = entry_to_nested(flat, provider_id="wsentry")
        assert nested["options"]["wireSessionId"] is True
        back = nested_to_entry(nested, "wsentry")
        assert back["wire_session_id"] is True

    def test_instantiate_adapter_passes_optin_only_when_set(self):
        from src.core.inference.provider_loading import instantiate_adapter

        captured: dict = {}

        class FakeAdapter:
            def __init__(self, **kw):
                captured.update(kw)

        adapter, err = instantiate_adapter(
            adapter_cls=FakeAdapter,
            provider={"name": "ws", "base_url": "http://x/v1", "wire_session_id": True},
            providers_config_path=None,
            normalize_models_for_provider=lambda p: [],
        )
        assert err is None and adapter is not None
        assert captured.get("wire_session_id") is True

        captured.clear()
        instantiate_adapter(
            adapter_cls=FakeAdapter,
            provider={"name": "ws2", "base_url": "http://x/v1"},
            providers_config_path=None,
            normalize_models_for_provider=lambda p: [],
        )
        # Strict-signature adapters see zero change when the entry is silent.
        assert "wire_session_id" not in captured
