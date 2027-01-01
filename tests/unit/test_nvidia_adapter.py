"""Tests for NVIDIA NIM OpenAI-compatible provider preset and adapter."""

from __future__ import annotations

from pathlib import Path

from src.core.inference.adapters.nvidia_adapter import Adapter, NvidiaAdapter
from src.core.inference.effective_route import build_effective_route
from src.core.inference.provider_config import canonical_provider_name


def test_nvidia_canonical_name_and_adapter_defaults(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CODINGAGENT_PREFS", str(tmp_path / "prefs.json"))
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test-key-secret")

    assert canonical_provider_name("nvidia") == "nvidia"
    assert canonical_provider_name("nvidia-nim") == "nvidia"
    assert canonical_provider_name("nim") == "nvidia"
    assert Adapter is NvidiaAdapter

    adapter = NvidiaAdapter()
    assert adapter.base_url == "https://integrate.api.nvidia.com/v1"
    assert adapter.api_key == "nvapi-test-key-secret"
    assert adapter.default_model == NvidiaAdapter.DEFAULT_MODEL
    assert adapter.supports_native_tools is True
    assert adapter.skip_functions_compat is True
    assert adapter.REQUIRES_API_KEY is True


def test_nvidia_effective_route_redacts_key_and_marks_remote(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("CODINGAGENT_PREFS", str(tmp_path / "prefs.json"))
    secret = "nvapi-super-secret-value-12345"
    monkeypatch.setenv("NVIDIA_API_KEY", secret)

    route = build_effective_route(
        workdir=tmp_path,
        provider="nvidia",
        model="nvidia/llama-3.3-nemotron-super-49b-v1",
    )
    assert route.provider.value.lower() == "nvidia"
    assert route.model.value == "nvidia/llama-3.3-nemotron-super-49b-v1"
    assert route.endpoint.value == "https://integrate.api.nvidia.com/v1"
    assert route.destination.value == "remote"
    assert route.credential.value == "present"
    assert route.credential.source == "environment"
    assert route.credential.detail == "NVIDIA_API_KEY"
    assert secret not in str(route.to_dict())


def test_nvidia_read_window_clears_the_hosted_first_byte_latency(
    tmp_path: Path, monkeypatch
) -> None:
    """The hosted endpoint's measured first-byte latency is ~250 s
    (glm-5.3-flash, 2027-01-01).  The base 120 s default times out before
    the first byte arrives — the GLM bench's whole CA side ended
    blocked/llm_call_failed after 3×120 s ReadTimeout retries (NIGHT-5
    N3).  The value is the owner's (2027-01-01): 500 s, more headroom
    than opencode parity (its headerTimeout/chunkTimeout default to
    300000 ms and its whole-request timeout is unset — opencode survives
    the latency where CA's 120 s did not).  CA's single requests read
    timeout is the analog of opencode's header/chunk waits; the per-run
    cap plays the whole-request role.  The window is a ceiling, not a
    wait: fast models pay nothing."""
    monkeypatch.setenv("CODINGAGENT_PREFS", str(tmp_path / "prefs.json"))
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-test-key-secret")

    adapter = NvidiaAdapter()
    # Contract: at least the measured first-byte latency.
    assert adapter.DEFAULT_TIMEOUT >= 250.0
    # The owner's chosen value; changing it is a deliberate edit.
    assert NvidiaAdapter.DEFAULT_TIMEOUT == 500.0


def test_the_agent_path_per_attempt_window_is_the_owner_value(
    tmp_path: Path, monkeypatch
) -> None:
    """The adapter default is not the whole story: the turn helper passes
    an explicit per-attempt timeout to every agent model call, and an
    explicit value overrides ``DEFAULT_TIMEOUT`` — the adapter only falls
    back to it when no timeout is given.  The GLM bench proved the gap:
    with the adapter pinned at 500 s above, the pr14987 CA cells still
    ended blocked after 3×120 s ReadTimeout retries — the turn helper's
    hosted base was still 120 s (NIGHT-5 N3, 2027-01-01).  The resolved
    hosted window is the owner's value end to end.  A ceiling, not a
    wait: fast models pay nothing."""
    import asyncio

    from src.core.orchestration.graph.nodes import frontier_turn_helpers as fth

    captured: dict = {}

    async def fake_call_model(**kwargs):
        captured.update(kwargs)
        return {"ok": True, "content": "stub", "tool_calls": []}

    # Deterministic: no project-settings override in scope.
    monkeypatch.setattr(
        "src.core.orchestration.project_settings.get_active_settings",
        lambda: None,
    )

    asyncio.run(
        fth.call_llm_for_turn_impl(
            messages=[{"role": "user", "content": "hi"}],
            provider_name="nvidia",
            model_name="z-ai/glm-5.3-flash",
            orchestrator=None,
            turns_taken=0,
            call_model_fn=fake_call_model,
            tools_schema=[],
        )
    )

    resolved = captured.get("timeout")
    assert resolved is not None, "the turn helper passed no per-attempt timeout"
    # Contract: at least the measured first-byte latency.
    assert resolved >= 250.0, (
        f"the hosted per-attempt window ({resolved} s) sits below the "
        "measured first-byte latency — the bench's CA side died here"
    )
    # The owner's chosen value; changing it is a deliberate edit.
    assert resolved == 500.0
