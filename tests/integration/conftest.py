from pathlib import Path
import pytest

# ruff: noqa: E501


@pytest.fixture(autouse=True)
def providers_config(tmp_path_factory):
    """Create a temporary providers.json for integration tests and set the ProviderManager path.

    The temporary config is a copy of the bundled catalog
    (src/config/providers.json), so integration tests exercise the same
    provider shapes as production without mutating the tracked file.

    Function-scoped (not session-scoped): the fixture mutates the process-wide
    ProviderManager singleton, and a session-scoped fixture would only restore
    it at session end — leaking the temporary config into the acceptance/e2e
    suites that run later in the same process (pytest collects all five suites
    in one session).  Per-test setup/teardown keeps the mutation confined to
    tests/integration.
    """
    tmpdir = tmp_path_factory.mktemp("providers")
    bundled = Path(__file__).parents[2] / "src" / "config" / "providers.json"
    providers_path = tmpdir / "providers.json"
    providers_path.write_text(bundled.read_text(encoding="utf-8"), encoding="utf-8")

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
