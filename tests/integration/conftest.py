import os
import json
from pathlib import Path
import pytest

# ruff: noqa: E501


def _apply_provider_env(providers):
    """Populate LM_STUDIO_URL/OLLAMA_URL from flat provider entries (DE26-11).

    Extracted from pytest_sessionstart so the mapping is unit-testable;
    the heuristic and the setdefault (non-destructive) semantics are
    unchanged from the original inline loop.
    """
    for p in providers:
        try:
            ptype = str(p.get("type") or "").lower()
            pname = str(p.get("name") or "").lower()
            base = (
                p.get("base_url")
                or p.get("baseUrl")
                or p.get("url")
                or p.get("base")
            )
            if not base:
                continue
            if (
                "lm" in ptype
                or "lm" in pname
                or "lm_studio" in ptype
                or "lmstudio" in pname
            ):
                # set LM_STUDIO_URL for tests that expect it
                os.environ.setdefault("LM_STUDIO_URL", str(base))
            if "ollama" in ptype or "ollama" in pname:
                # tests expect OLLAMA_URL to include /api prefix in some usages
                candidate = str(base)
                # if base likely missing /api, do not modify; tests rely on their own fallback
                os.environ.setdefault("OLLAMA_URL", candidate)
        except Exception:
            continue


_PROVIDER_ENV_KEYS = ("LM_STUDIO_URL", "OLLAMA_URL")
_ORIGINAL_PROVIDER_ENV: dict = {}


def pytest_sessionstart(session):
    """Before tests run, load src/config/providers.json if present and populate env vars used by integration tests.

    This keeps tests provider-driven and avoids relying on the user to set environment variables manually.

    DE26-11: parsing goes through the canonical schema boundary
    (load_providers_file), which normalizes the bundled nested
    {providers: {...}} payload into flat snake_case entries.  The
    previous flat-list/single-dict parser silently no-oped on the live
    nested shape, so LM_STUDIO_URL/OLLAMA_URL were never populated from
    the bundled config.

    The originals of the populated vars are recorded here and restored in
    pytest_sessionfinish so the session-wide env does not leak into suites
    that run after the integration phase.
    """
    try:
        for key in _PROVIDER_ENV_KEYS:
            _ORIGINAL_PROVIDER_ENV.setdefault(key, os.environ.get(key))
        cfg_path = Path(__file__).parents[2] / "src" / "config" / "providers.json"
        if cfg_path.exists():
            from src.core.inference.provider_schema import load_providers_file

            _apply_provider_env(load_providers_file(cfg_path))
    except Exception:
        # be silent; integration skip logic will handle missing providers
        pass


def pytest_sessionfinish(session, exitstatus):
    """Restore the provider env vars populated at session start (no leak)."""
    try:
        for key, original in _ORIGINAL_PROVIDER_ENV.items():
            if original is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = original
        _ORIGINAL_PROVIDER_ENV.clear()
    except Exception:
        pass


@pytest.fixture(autouse=True)
def providers_config(tmp_path_factory):
    """Create a temporary providers.json for integration tests and set the ProviderManager path.

    This ensures adapters prefer providers.json over environment variables during tests.
    If LM_STUDIO_URL or OLLAMA_URL env vars are present, they are used to populate providers.json
    so tests continue to run in CI without additional setup.

    Function-scoped (not session-scoped): the fixture mutates the process-wide
    ProviderManager singleton, and a session-scoped fixture would only restore
    it at session end — leaking the temporary config into the acceptance/e2e
    suites that run later in the same process (pytest collects all five suites
    in one session).  Per-test setup/teardown keeps the mutation confined to
    tests/integration.
    """
    tmpdir = tmp_path_factory.mktemp("providers")
    providers: dict = {}
    # prefer explicit env vars if present
    lm_url = os.getenv("LM_STUDIO_URL")
    ollama_url = os.getenv("OLLAMA_URL") or os.getenv("OLLAMA_BASE_URL")
    if lm_url:
        providers["lm_studio"] = {
            "options": {"name": "lm_studio", "type": "lm_studio", "baseURL": lm_url},
            "models": {},
        }
    if ollama_url:
        providers["ollama"] = {
            "options": {"name": "ollama", "type": "ollama", "baseURL": ollama_url},
            "models": {},
        }
    # fallback to a default local host for LM Studio (non-destructive)
    if not providers:
        providers["lm_studio"] = {
            "options": {
                "name": "lm_studio",
                "type": "lm_studio",
                "baseURL": "http://localhost:1234/v1",
            },
            "models": {},
        }

    providers_path = tmpdir / "providers.json"
    providers_path.write_text(
        json.dumps({"providers": providers}), encoding="utf-8"
    )

    # Ensure the project's provider manager uses this path
    _orig_config_path = None
    _orig_initialized = None
    _orig_providers = None
    _orig_models_cache = None
    try:
        import src.core.inference.llm_manager as lm

        _orig_config_path = lm._provider_manager.providers_config_path
        _orig_initialized = lm._provider_manager._initialized
        _orig_providers = dict(lm._provider_manager._providers)
        _orig_models_cache = dict(lm._provider_manager._models_cache)
        lm._provider_manager.providers_config_path = str(providers_path)
        # reset initialized state so tests get a fresh load
        lm._provider_manager._initialized = False
        lm._provider_manager._providers = {}
        lm._provider_manager._models_cache = {}
    except Exception:
        pass

    yield str(providers_path)

    # Restore provider manager state so subsequent test files are not affected
    try:
        import src.core.inference.llm_manager as lm

        if _orig_config_path is not None:
            lm._provider_manager.providers_config_path = _orig_config_path
        if _orig_initialized is not None:
            lm._provider_manager._initialized = _orig_initialized
        if _orig_providers is not None:
            lm._provider_manager._providers = _orig_providers
        if _orig_models_cache is not None:
            lm._provider_manager._models_cache = _orig_models_cache
    except Exception:
        pass
