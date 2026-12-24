"""DE26-11: tests/integration/conftest.py must parse providers.json through
the canonical schema boundary.

The sessionstart hook parsed only legacy flat-list / single-dict shapes, so
on the canonical nested ``{providers: {...}}`` payload every entry lacked
the top-level keys the loop wanted and LM_STUDIO_URL/OLLAMA_URL were never
populated -- dead logic against the live format while the docstring still
promised the loading behavior.  The fix parses via ``load_providers_file``
(flat snake_case entries) and extracts the env loop into the testable
``_apply_provider_env``.
"""

import importlib.util
import os
from pathlib import Path

import pytest

from src.core.inference.provider_schema import load_providers_file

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


def test_apply_provider_env_populates_from_flat_entries(
    conftest_mod, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LM_STUDIO_URL", raising=False)
    monkeypatch.delenv("OLLAMA_URL", raising=False)

    conftest_mod._apply_provider_env(
        [
            {
                "type": "lm_studio",
                "name": "lm_studio",
                "base_url": "http://127.0.0.1:1234/v1",
            },
            {
                "type": "ollama",
                "name": "ollama",
                "base_url": "http://127.0.0.1:11434",
            },
        ]
    )

    assert os.environ.get("LM_STUDIO_URL") == "http://127.0.0.1:1234/v1"
    assert os.environ.get("OLLAMA_URL") == "http://127.0.0.1:11434"


def test_apply_provider_env_does_not_clobber_existing(
    conftest_mod, monkeypatch: pytest.MonkeyPatch
) -> None:
    """setdefault (non-destructive) semantics are unchanged from the
    original inline loop."""
    monkeypatch.setenv("LM_STUDIO_URL", "http://preset:1/v1")
    monkeypatch.setenv("OLLAMA_URL", "http://preset:11434")

    conftest_mod._apply_provider_env(
        [
            {
                "type": "lm_studio",
                "name": "lm_studio",
                "base_url": "http://127.0.0.1:1234/v1",
            }
        ]
    )

    assert os.environ["LM_STUDIO_URL"] == "http://preset:1/v1"
    assert os.environ["OLLAMA_URL"] == "http://preset:11434"


def test_bundled_providers_json_drives_both_env_vars(
    conftest_mod, monkeypatch: pytest.MonkeyPatch
) -> None:
    """End-to-end: the real bundled nested payload, parsed through the
    canonical boundary, populates both env vars.  The flat-list parser that
    preceded DE26-11 was dead logic against this exact shape."""
    monkeypatch.delenv("LM_STUDIO_URL", raising=False)
    monkeypatch.delenv("OLLAMA_URL", raising=False)

    entries = load_providers_file(_REPO_ROOT / "src" / "config" / "providers.json")
    conftest_mod._apply_provider_env(entries)

    # lm_studio precedes litellm/mlx_lm (which also contain "lm") in the
    # bundled file, so setdefault resolves to the lm_studio entry.
    assert os.environ.get("LM_STUDIO_URL") == "http://127.0.0.1:1234/v1"
    assert os.environ.get("OLLAMA_URL") == "http://127.0.0.1:11434"


def test_sessionfinish_restores_provider_env(
    conftest_mod, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The sessionstart env population must not leak past the session.

    Regression (found while validating the trio batch under the full
    gate): pytest_sessionstart populated LM_STUDIO_URL/OLLAMA_URL
    session-wide via setdefault with no cleanup, and pytest runs all
    five suites in ONE process -- the acceptance/e2e phases ran with
    the integration env still set.  pytest_sessionfinish must restore
    the pre-sessionstart snapshot.
    """
    monkeypatch.delenv("LM_STUDIO_URL", raising=False)
    monkeypatch.delenv("OLLAMA_URL", raising=False)

    conftest_mod.pytest_sessionstart(None)
    conftest_mod.pytest_sessionfinish(None, 0)

    assert "LM_STUDIO_URL" not in os.environ
    assert "OLLAMA_URL" not in os.environ


def test_providers_config_fixture_is_not_session_scoped() -> None:
    """providers_config mutates the process-wide ProviderManager
    singleton; a session-scoped fixture restores only at session END and
    leaks the temporary config into the acceptance/e2e suites that run
    later in the same process (observed in gate stderr: e2e orchestrators
    loading available providers from the leaked temp file).  The fixture
    must stay out of session scope."""
    import re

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
