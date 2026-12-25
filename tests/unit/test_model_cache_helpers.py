from src.core.inference.model_cache import (
    extract_models_from_api_response,
    get_cached_models_if_fresh,
    store_cached_models,
)


def test_get_cached_models_if_fresh_returns_value_inside_ttl():
    cache = {"llama_server": ["a"]}
    cache_time = {"llama_server": 100.0}

    result = get_cached_models_if_fresh(
        provider_key="llama_server",
        cache=cache,
        cache_time=cache_time,
        ttl=300,
        now=200.0,
    )

    assert result == ["a"]


def test_store_cached_models_updates_cache_and_time():
    cache = {}
    cache_time = {}

    store_cached_models(
        provider_key="llama_server",
        models=["x"],
        cache=cache,
        cache_time=cache_time,
        now=123.0,
    )

    assert cache["llama_server"] == ["x"]
    assert cache_time["llama_server"] == 123.0


def test_extract_models_from_api_response_reads_ids_and_strings():
    result = extract_models_from_api_response(
        {
            "models": [
                {"id": "a"},
                {"name": "b"},
                "c",
                {"model": "d"},
            ]
        },
        valid_str=lambda value: bool(value),
    )

    assert result == ["a", "b", "c", "d"]
