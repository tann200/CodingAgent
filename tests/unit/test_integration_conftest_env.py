"""Fixture-shape pins for tests/integration/conftest.py.

History: the conftest once populated LM_STUDIO_URL/OLLAMA_URL from the
bundled catalog at session start (DE26-11).  Both engines were removed and
the env mechanism retired with them — the ``providers_config`` fixture now
copies the bundled catalog into a per-test temporary config instead.

These pins keep that shape honest: the fixture must stay function-scoped
(it mutates the process-wide ProviderManager singleton) and the retired
env-population machinery must not come back.
"""

import importlib.util
import re
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CONFTEST_PATH = _REPO_ROOT / "tests" / "integration" / "conftest.py"


def _load_conftest_module():
    """Load tests/integration/conftest.py as a plain module.

    importlib.util.spec_from_file_location keeps this CWD-robust (repo
    precedent: test_module_sizes.py).  The module is imported twice (pytest
    loads it as the integration conftest plugin); the duplicate instance is
    harmless -- it shares no state beyond pure functions.
    """
    spec = importlib.util.spec_from_file_location(
        "_integration_conftest_under_test", _CONFTEST_PATH
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def conftest_mod():
    return _load_conftest_module()


def test_providers_config_fixture_is_not_session_scoped() -> None:
    """providers_config mutates the process-wide ProviderManager
    singleton; a session-scoped fixture restores only at session END and
    leaks the temporary config into the acceptance/e2e suites that run
    later in the same process (observed in gate stderr: e2e orchestrators
    loading available providers from the leaked temp file).  The fixture
    must stay out of session scope."""
    text = _CONFTEST_PATH.read_text(encoding="utf-8")
    match = re.search(
        r"((?:^@[^\n]*\n)+)^def providers_config\b", text, re.MULTILINE
    )
    assert match is not None, "providers_config fixture not found in integration conftest"
    decorators = match.group(1)
    assert not re.search(r"scope\s*=\s*[\"']session[\"']", decorators), (
        "providers_config must not be session-scoped (leaks the patched "
        f"ProviderManager path across suites); found: {decorators.strip()}"
    )


def test_provider_env_mechanism_is_retired(conftest_mod) -> None:
    """The LM_STUDIO_URL/OLLAMA_URL population machinery is gone for good:
    both engines were removed, so the session hooks and the mapping helper
    must not reappear."""
    assert not hasattr(conftest_mod, "_apply_provider_env")
    assert not hasattr(conftest_mod, "pytest_sessionstart")
    assert not hasattr(conftest_mod, "pytest_sessionfinish")
    text = _CONFTEST_PATH.read_text(encoding="utf-8")
    assert "LM_STUDIO_URL" not in text
    assert "OLLAMA_URL" not in text


def test_providers_config_copies_bundled_catalog(conftest_mod) -> None:
    """The fixture seeds the temporary config from the bundled catalog
    (not from env vars or hand-built entries)."""
    text = _CONFTEST_PATH.read_text(encoding="utf-8")
    assert "providers.json" in text
    assert "src" in text and "config" in text
    # The fixture must remain autouse so every integration test gets the
    # patched ProviderManager path.
    assert "@pytest.fixture(autouse=True)" in text
