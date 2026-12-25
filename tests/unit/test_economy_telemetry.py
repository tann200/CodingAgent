"""TG-16 regression tests: economy telemetry across tracker → envelope → headless.

Named acceptance tests for the TASKLIST TG-16 row:
- usage payload carries cached_tokens/hit_rate/turns/tool_calls with correct
  values on a scripted (fake-tracker) run
- completion log includes batch rate (pinned in test_prompt_cache_stability)
- payload redaction unchanged (existing redaction-sink tests)

TG-32 extension: the per-call cache series (prompt_tokens/cache_read_tokens
per LLM call, in order) rides tracker → usage payload → headless envelope so
cache-hit-rate regressions can be decomposed without ring-buffer forensics.
"""

from types import SimpleNamespace

from src.core.orchestration.session_cost_tracker import SessionCostTracker


def test_cache_counters_accumulate_openai_style(tmp_path) -> None:
    t = SessionCostTracker(working_dir=tmp_path)
    # OpenAI-style: prompt_tokens INCLUDES cached tokens.
    t.record_llm_usage(
        prompt_tokens=1000,
        completion_tokens=50,
        cache_read_tokens=800,
        cache_creation_tokens=100,
    )
    totals = t.token_totals()
    assert totals["cache_read_tokens"] == 800
    assert totals["cache_creation_tokens"] == 100
    assert totals["llm_calls"] == 1
    # gross = 1000 (cache already inside prompt_tokens) -> 800/1000.
    assert totals["cache_hit_rate"] == 0.8


def test_cache_hit_rate_anthropic_style_adds_back_excluded_tokens(tmp_path) -> None:
    t = SessionCostTracker(working_dir=tmp_path)
    # Anthropic-style: input_tokens EXCLUDES cache reads/writes.
    t.record_llm_usage(
        prompt_tokens=200,
        completion_tokens=50,
        cache_read_tokens=800,
        cache_creation_tokens=100,
        input_excludes_cache=True,
    )
    totals = t.token_totals()
    # gross = 200 + 800 + 100 = 1100 -> 800/1100.
    assert totals["cache_hit_rate"] == round(800 / 1100, 4)


def test_hit_rate_zero_safe_and_clamped(tmp_path) -> None:
    t = SessionCostTracker(working_dir=tmp_path)
    assert t.token_totals()["cache_hit_rate"] == 0.0
    t.record_llm_usage(prompt_tokens=100, completion_tokens=10, cache_read_tokens=500)
    # Malformed input that would exceed 1.0 is clamped, never raises.
    assert t.token_totals()["cache_hit_rate"] <= 1.0


def test_reset_clears_telemetry(tmp_path) -> None:
    t = SessionCostTracker(working_dir=tmp_path)
    t.record_llm_usage(prompt_tokens=100, completion_tokens=10, cache_read_tokens=50)
    t.reset()
    totals = t.token_totals()
    assert totals["input_tokens"] == 0
    assert totals["llm_calls"] == 0
    assert totals["cache_read_tokens"] == 0
    assert totals["cache_hit_rate"] == 0.0


def test_usage_payload_carries_telemetry_and_run_counters(tmp_path) -> None:
    from src.core.orchestration.inference_loop_responses import _build_usage_payload

    t = SessionCostTracker(working_dir=tmp_path)
    t.record_llm_usage(
        prompt_tokens=1000, completion_tokens=100, cache_read_tokens=600, cache_creation_tokens=50
    )
    orch = SimpleNamespace(cost_tracker=t)
    payload = _build_usage_payload(orch, {"run": {"turns": 8, "tool_calls": 20}})
    assert payload == {
        "input_tokens": 1000,
        "output_tokens": 100,
        "cached_tokens": 600,
        "cache_creation_tokens": 50,
        "cache_hit_rate": 0.6,
        "llm_calls": 1,
        "turns": 8,
        "tool_calls": 20,
        "per_call_cache": [{"prompt_tokens": 1000, "cache_read_tokens": 600}],
    }


# ----------------------------------------------------------------------
# TG-32: per-call cache series (tracker -> payload -> headless envelope)
# ----------------------------------------------------------------------


def test_per_call_cache_series_accumulates_in_order(tmp_path) -> None:
    t = SessionCostTracker(working_dir=tmp_path)
    t.record_llm_usage(prompt_tokens=7000, completion_tokens=10, cache_read_tokens=0)
    t.record_llm_usage(prompt_tokens=7200, completion_tokens=12, cache_read_tokens=6900)
    t.record_llm_usage(prompt_tokens=7400, completion_tokens=14, cache_read_tokens=7100)
    series = t.per_call_cache_series()
    assert series == [
        {"prompt_tokens": 7000, "cache_read_tokens": 0},
        {"prompt_tokens": 7200, "cache_read_tokens": 6900},
        {"prompt_tokens": 7400, "cache_read_tokens": 7100},
    ]
    # Aggregates are unchanged by the series addition.
    totals = t.token_totals()
    assert totals["llm_calls"] == 3
    assert totals["cache_read_tokens"] == 14000


def test_per_call_cache_series_returns_copy(tmp_path) -> None:
    t = SessionCostTracker(working_dir=tmp_path)
    t.record_llm_usage(prompt_tokens=100, completion_tokens=1, cache_read_tokens=50)
    series = t.per_call_cache_series()
    series[0]["prompt_tokens"] = 999999
    series.append({"prompt_tokens": -1, "cache_read_tokens": -1})
    assert t.per_call_cache_series() == [
        {"prompt_tokens": 100, "cache_read_tokens": 50}
    ]


def test_reset_clears_per_call_cache_series(tmp_path) -> None:
    t = SessionCostTracker(working_dir=tmp_path)
    t.record_llm_usage(prompt_tokens=100, completion_tokens=1, cache_read_tokens=50)
    t.reset()
    assert t.per_call_cache_series() == []


def test_usage_payload_per_call_cache_tolerates_tracker_without_series(tmp_path) -> None:
    from src.core.orchestration.inference_loop_responses import _build_usage_payload

    # A tracker predating TG-32 (or a mock) lacks the method: the payload
    # degrades to an empty series instead of raising.
    legacy = SimpleNamespace(token_totals=lambda: {
        "input_tokens": 5, "output_tokens": 2, "cache_read_tokens": 0,
        "cache_creation_tokens": 0, "llm_calls": 1, "cache_hit_rate": 0.0,
    })
    payload = _build_usage_payload(SimpleNamespace(cost_tracker=legacy), {"run": {}})
    assert payload is not None
    assert payload["per_call_cache"] == []


def test_usage_payload_per_call_cache_malformed_series_degrades(tmp_path) -> None:
    from src.core.orchestration.inference_loop_responses import _build_usage_payload

    def _boom():
        raise RuntimeError("corrupt series")

    tracker = SimpleNamespace(
        token_totals=lambda: {
            "input_tokens": 5, "output_tokens": 2, "cache_read_tokens": 0,
            "cache_creation_tokens": 0, "llm_calls": 1, "cache_hit_rate": 0.0,
        },
        per_call_cache_series=_boom,
    )
    payload = _build_usage_payload(SimpleNamespace(cost_tracker=tracker), {"run": {}})
    assert payload is not None
    assert payload["per_call_cache"] == []


def test_usage_payload_garbage_run_counters_degrade_to_zero(tmp_path) -> None:
    from src.core.orchestration.inference_loop_responses import _build_usage_payload

    t = SessionCostTracker(working_dir=tmp_path)
    orch = SimpleNamespace(cost_tracker=t)
    payload = _build_usage_payload(orch, {"run": {"turns": "x", "tool_calls": None}})
    assert payload is not None
    assert payload["turns"] == 0
    assert payload["tool_calls"] == 0
    # Missing run block entirely is also safe.
    payload2 = _build_usage_payload(orch, None)
    assert payload2 is not None
    assert payload2["turns"] == 0


def test_usage_payload_none_without_tracker() -> None:
    from src.core.orchestration.inference_loop_responses import _build_usage_payload

    # No cost tracker at all -> the envelope omits usage exactly as before.
    assert _build_usage_payload(SimpleNamespace(), {"run": {}}) is None


def test_token_usage_passes_dialect_flag() -> None:
    from src.core.orchestration.graph.token_usage import record_turn_token_usage

    recorded: dict = {}

    def _record(**kwargs):
        recorded.update(kwargs)

    orch = SimpleNamespace(
        cost_tracker=SimpleNamespace(record_llm_usage=_record),
        _current_task_id="t1",
    )
    # Anthropic-marked usage -> input_excludes_cache True.
    record_turn_token_usage(
        orch,
        {
            "usage": {
                "prompt_tokens": 500,
                "completion_tokens": 20,
                "cache_read_input_tokens": 400,
                "prompt_tokens_exclude_cache": True,
            }
        },
        "model-x",
    )
    assert recorded["input_excludes_cache"] is True
    assert recorded["cache_read_tokens"] == 400
    # Unmarked (OpenAI-style) usage -> default False.
    recorded.clear()
    record_turn_token_usage(
        orch,
        {
            "usage": {
                "prompt_tokens": 500,
                "completion_tokens": 20,
                "cache_read_input_tokens": 400,
            }
        },
        "model-x",
    )
    assert recorded["input_excludes_cache"] is False


def test_anthropic_adapter_marks_usage_as_cache_excluding_input() -> None:
    from src.core.inference.adapters.anthropic_adapter import AnthropicAdapter

    adapter = AnthropicAdapter(api_key="sk-ant-test")
    converted = adapter._anthropic_to_openai_response(
        {
            "content": [{"type": "text", "text": "hi"}],
            "usage": {
                "input_tokens": 200,
                "output_tokens": 30,
                "cache_read_input_tokens": 800,
                "cache_creation_input_tokens": 50,
            },
        },
        "claude-test",
    )
    usage = converted["usage"]
    assert usage["prompt_tokens"] == 200
    assert usage["cache_read_input_tokens"] == 800
    # The TG-16 dialect marker keeps the tracker's hit-rate denominator honest.
    assert usage.get("prompt_tokens_exclude_cache") is True
