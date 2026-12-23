from unittest.mock import patch

# ruff: noqa: E501
import asyncio

from src.core.inference.adapters.lm_studio_adapter import LmStudioAdapter
from src.core.inference.llm_manager import call_model, get_provider_manager, get_circuit_breaker
import src.core.inference.llm_manager as _llm_manager_mod


def make_response(status_code=200, json_data=None, text_data=None):
    class Resp:
        def __init__(self):
            self.status_code = status_code
            self._json = json_data
            self.text = text_data or ""

        def json(self):
            if self._json is None:
                raise ValueError("no json")
            return self._json

        def raise_for_status(self):
            if self.status_code >= 400:
                raise Exception("http error")

    return Resp()


def test_resolve_model_name_uses_api(monkeypatch):
    # Mock requests.get for /v1/models
    sample = {"data": [{"id": "qwen/qwen3.5-9b"}, {"id": "other/1b"}]}

    with patch("requests.get") as mock_get:
        mock_get.return_value = make_response(200, sample)
        adapter = LmStudioAdapter(base_url="http://localhost:1234/v1", models=[])
        resolved = adapter.resolve_model_name("qwen3.5-9b")
        # Prefer the canonical full id
        assert resolved == "qwen/qwen3.5-9b"


def test_chat_returns_user_message_on_model_load_error(monkeypatch):
    # Simulate LM Studio returning a model-load error body
    body = {
        "error": {
            "message": 'Failed to load model "qwen/qwen3.5-9b". Error: insufficient system resources. requires approximately 8.89 GB'
        }
    }

    def fake_post(*args, **kwargs):
        # accept any signature and return a response-like object with 400
        return make_response(400, body)

    with patch("requests.post", new=fake_post):
        adapter = LmStudioAdapter(base_url="http://localhost:1234/v1", models=[])
        messages = [
            {"role": "system", "content": "hi"},
            {"role": "user", "content": "test"},
        ]
        # use long model id when calling
        res = adapter.generate(messages, model="qwen/qwen3.5-9b")
        assert isinstance(res, dict)
        assert res.get("ok") is False
        assert "insufficient system resources" in res.get("error", "")


def test_llm_manager_fallback(monkeypatch):
    # Create a MockAdapter with chat that first returns a model-load error, then success for alt model
    class MockAdapter:
        def __init__(self):
            self.calls = []

        def get_models_from_api(self):
            return {
                "models": [
                    {"name": "qwen3.5-9b", "id": "qwen/qwen3.5-9b"},
                    {"name": "smallmodel", "id": "small/smallv1"},
                ]
            }

        def generate(self, messages, model=None, stream=False, format_json=False):
            return self.chat(messages, model, stream, format_json)

        def chat(self, messages, model=None, stream=False, format_json=False):
            self.calls.append(model)
            # expect long model ids
            if model == "qwen/qwen3.5-9b":
                raise Exception("Model not available")
            # success for smallmodel
            return {
                "ok": True,
                "message": {"role": "assistant", "content": "ok from " + str(model)},
            }

    # Register mock adapter in provider manager
    pm = get_provider_manager()
    _orig_providers = dict(pm._providers)
    _orig_initialized = pm._initialized
    _orig_models_cache_entry = pm._models_cache.pop("lm_studio", None)
    try:
        pm._providers["lm_studio"] = MockAdapter()
        pm._initialized = True

        # Prevent any re-initialization from overwriting the mock state.
        # If a previous test left _initialized=False, get_available_models would
        # call pm.initialize() and reload from disk, losing the MockAdapter.
        async def _noop_initialize():
            pass
        monkeypatch.setattr(pm, "initialize", _noop_initialize)

        # Disable cross-provider fallback so only model-level fallback within
        # lm_studio is exercised — prevents interference from other providers.
        monkeypatch.setenv("LLM_PROVIDER_FALLBACK_ENABLED", "0")

        # Reset circuit breaker for lm_studio so a previous test's failure
        # count does not cause fast-fail before the MockAdapter is even called.
        cb = get_circuit_breaker("lm_studio")
        with cb._lock:
            cb._state = cb.CLOSED
            cb._failure_count = 0
            cb._opened_at = 0.0
            cb._probe_in_flight = False
        # Clear module-level model cache AFTER installing the mock so the adapter
        # probe in _get_models_for_provider_key discovers the MockAdapter's models.
        # This prevents cross-test contamination from a cached empty list (ET-4 fix).
        with _llm_manager_mod._MODEL_CACHE_LOCK:
            _llm_manager_mod._MODEL_CACHE.pop("lm_studio", None)
            _llm_manager_mod._MODEL_CACHE_TIME.pop("lm_studio", None)

        # enable fallback via env
        monkeypatch.setenv("LLM_MANAGER_ENABLE_MODEL_FALLBACK", "1")

        messages = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "hello"},
        ]

        # run the async call_model via asyncio.run with long id
        resp = asyncio.run(
            call_model(
                messages,
                provider="lm_studio",
                model="qwen/qwen3.5-9b",
                stream=False,
                format_json=False,
            )
        )
        assert isinstance(resp, dict)
        # should have retried with smallmodel
        assert "message" in resp
        assert "ok from" in resp["message"]["content"]
    finally:
        pm._providers = _orig_providers
        pm._initialized = _orig_initialized
        if _orig_models_cache_entry is not None:
            pm._models_cache["lm_studio"] = _orig_models_cache_entry
        else:
            pm._models_cache.pop("lm_studio", None)
        # Also clear module-level cache so restored state is reflected
        with _llm_manager_mod._MODEL_CACHE_LOCK:
            _llm_manager_mod._MODEL_CACHE.pop("lm_studio", None)
            _llm_manager_mod._MODEL_CACHE_TIME.pop("lm_studio", None)


def test_local_provider_defaults_use_ipv4_loopback():
    """Bundled local providers and adapters default to 127.0.0.1 (avoids Windows ::1 stalls)."""
    from pathlib import Path

    from src.core.inference.adapters._ollama_format import build_base_variants
    from src.core.inference.adapters.litellm_adapter import _DEFAULT_BASE_URL
    from src.core.inference.adapters.llama_server_adapter import LlamaServerAdapter
    from src.core.inference.adapters.mlx_adapter import MlxAdapter
    from src.core.inference.adapters.ollama_adapter import OllamaAdapter
    from src.core.inference.provider_schema import load_providers_file

    providers_path = Path("src/config/providers.json")
    providers = load_providers_file(providers_path)
    local_types = {"lm_studio", "ollama", "litellm", "mlx", "llama_server"}
    for entry in providers:
        if str(entry.get("type", "")).lower() in local_types:
            url = str(entry.get("base_url") or "")
            assert url.startswith("http://127.0.0.1:"), f"Expected IPv4 loopback for {entry['name']}, got {url}"
            assert "localhost" not in url

    assert LlamaServerAdapter().base_url == "http://127.0.0.1:8080/v1"
    assert MlxAdapter().base_url == "http://127.0.0.1:8080/v1"
    assert _DEFAULT_BASE_URL == "http://127.0.0.1:4000"
    assert build_base_variants(None) == ["http://127.0.0.1:11434"]
    oa = OllamaAdapter(config_path="/nonexistent/providers.json", models=["qwen3.5:9b"])
    assert oa.base_url and oa.base_url.startswith("http://127.0.0.1:11434")


def test_lm_studio_context_probe_caches_by_url_and_model_and_reuses_session(monkeypatch):
    """get_loaded_context_length caches per (api_root, model), reuses Session, and respects TTL."""
    import src.core.inference.adapters.lm_studio_adapter as lma

    LmStudioAdapter.clear_context_length_cache()
    now_box = [1000.0]
    monkeypatch.setattr(lma.time, "monotonic", lambda: now_box[0])

    calls: list[tuple[str, float]] = []
    sessions_created: list[object] = []

    class FakeSession:
        def __init__(self):
            sessions_created.append(self)

        def get(self, url, headers=None, timeout=None):
            calls.append((url, timeout))
            return make_response(
                200,
                {
                    "data": [
                        {"id": "qwen/qwen3.8-27b", "loaded_context_length": 32768},
                        {"id": "gemma-4-e4b-it", "loaded_context_length": 16384},
                    ]
                },
            )

    with patch("requests.Session", FakeSession):
        adapter = LmStudioAdapter(base_url="http://127.0.0.1:1234/v1", default_model="qwen/qwen3.8-27b")
        try:
            # First call hits network and caches result
            assert adapter.get_loaded_context_length("qwen/qwen3.8-27b") == 32768
            assert len(calls) == 1
            assert calls[0] == ("http://127.0.0.1:1234/api/v0/models", adapter.PROBE_TIMEOUT)

            # Second call within TTL hits cache (no extra HTTP probe)
            now_box[0] += 10.0
            assert adapter.get_loaded_context_length("qwen/qwen3.8-27b") == 32768
            assert len(calls) == 1

            # Different model key misses cache and reuses the same Session
            assert adapter.get_loaded_context_length("gemma-4-e4b-it") == 16384
            assert len(calls) == 2
            assert len(sessions_created) == 1

            # force_refresh bypasses cache
            assert adapter.get_loaded_context_length("qwen/qwen3.8-27b", force_refresh=True) == 32768
            assert len(calls) == 3

            # After TTL expires, refetches cleanly
            now_box[0] += adapter.CONTEXT_PROBE_TTL_SECONDS + 1.0
            assert adapter.get_loaded_context_length("qwen/qwen3.8-27b") == 32768
            assert len(calls) == 4
            assert len(sessions_created) == 1
        finally:
            LmStudioAdapter.clear_context_length_cache()


def test_lm_studio_context_probe_uses_short_negative_ttl_on_error(monkeypatch):
    """Offline/error probes are cached briefly (negative TTL) and recover once server comes up."""
    import src.core.inference.adapters.lm_studio_adapter as lma

    LmStudioAdapter.clear_context_length_cache()
    now_box = [2000.0]
    monkeypatch.setattr(lma.time, "monotonic", lambda: now_box[0])

    online = [False]
    call_count = [0]

    class FakeSession:
        def get(self, url, headers=None, timeout=None):
            call_count[0] += 1
            if not online[0]:
                raise ConnectionError("connection refused")
            return make_response(
                200,
                {"data": [{"id": "qwen/qwen3.8-27b", "loaded_context_length": 32768}]},
            )

    with patch("requests.Session", FakeSession):
        adapter = LmStudioAdapter(base_url="http://127.0.0.1:1234/v1", default_model="qwen/qwen3.8-27b")
        try:
            assert adapter.get_loaded_context_length() == 0
            assert call_count[0] == 1

            # Immediate retry within negative TTL does not hammer the stopped server
            now_box[0] += 1.0
            assert adapter.get_loaded_context_length() == 0
            assert call_count[0] == 1

            # Once negative TTL elapses and server is online, probe recovers
            online[0] = True
            now_box[0] += adapter.CONTEXT_PROBE_NEGATIVE_TTL_SECONDS + 1.0
            assert adapter.get_loaded_context_length() == 32768
            assert call_count[0] == 2
        finally:
            LmStudioAdapter.clear_context_length_cache()
