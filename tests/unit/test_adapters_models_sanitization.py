# ruff: noqa: E501
from src.core.inference.adapters.openai_compat_adapter import OpenAICompatibleAdapter


def test_openai_compat_constructor_filters_magicmock_and_whitespace():
    """OpenAICompatibleAdapter constructor should sanitise default_model and models input."""
    # Pass a MagicMock-like default_model and an input models list with empty/placeholder entries
    adapter = OpenAICompatibleAdapter(
        base_url=None,
        default_model="MagicMock name='mm'",
        models=["valid-model", "  ", "MagicMock name='mm'", {"id": "ok"}],
        name="test-openai-compat",
    )

    # default_model should be rejected as MagicMock placeholder
    assert adapter.default_model is None

    # models should contain only concrete, stripped strings
    assert "valid-model" in adapter.models
    # The empty/whitespace entry and MagicMock should be filtered out
    assert all(m.strip() for m in adapter.models)
    assert all("MagicMock" not in m for m in adapter.models)
