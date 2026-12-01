"""Guided first-run local setup engine (Deliverable 3).

Provides a strictly loopback-first, step-by-step setup flow built on top of
:mod:`src.core.inference.effective_route` and
:mod:`src.core.inference.local_runtime_autotune`:

1. Discover loopback runtimes (never contacts external hosts).
2. Select an installed model.
3. Inspect real context capacity (failing clearly if below the coding floor).
4. Test a minimal native tool exchange against the local runtime.
5. Save the verified route atomically (preserving the prior working route on
   any failure) and optionally create a disposable sample repair workspace.

Hosted connectivity is checked ONLY when a hosted provider is explicitly
selected and requested, and never from the local-only path.
"""

from __future__ import annotations

import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlparse

import requests

from src.core.inference.effective_route import (
    EffectiveRoute,
    LOCAL_PROVIDER_TYPES,
    build_effective_route,
)
from src.core.inference.hardware_capability_profile import detect_hardware
from src.core.inference.local_runtime_autotune import (
    LOCAL_RUNTIME_ENDPOINTS,
    _default_probe_endpoint,
    compute_safe_local_defaults,
)
from src.core.inference.provider_config import canonical_provider_name
from src.core.orchestration.graph.runtime_policy import resolve_runtime_policy
from src.core.user_prefs import UserPrefs

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "[::1]"})
MIN_CODING_CONTEXT_TOKENS = 8192

# Minimal single-tool schema used for the step-4 native tool exchange check.
_MINIMAL_PING_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "ping_check",
            "description": "Minimal connectivity check tool.",
            "parameters": {
                "type": "object",
                "properties": {
                    "ok": {"type": "boolean", "description": "Set true."}
                },
                "required": ["ok"],
            },
        },
    }
]


@dataclass(frozen=True)
class DiscoveredRuntime:
    """Result of probing one loopback local runtime."""

    provider: str
    endpoint: str
    online: bool
    models: tuple[str, ...] = ()
    served_context: Optional[int] = None
    latency_ms: Optional[float] = None
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "endpoint": self.endpoint,
            "online": self.online,
            "models": list(self.models),
            "served_context": self.served_context,
            "latency_ms": self.latency_ms,
            "error": self.error,
        }


@dataclass(frozen=True)
class SetupStepResult:
    """Outcome of a single step in the guided setup pipeline."""

    step: str
    ok: bool
    code: str = ""
    detail: str = ""
    remedy: str = ""
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DisposableSample:
    """A temporary self-contained Python workspace for a first verified repair."""

    workdir: Path
    prompt: str
    files: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "workdir": str(self.workdir),
            "prompt": self.prompt,
            "files": list(self.files),
        }


def is_loopback_url(url: str) -> bool:
    """Return True iff *url* uses http(s) and targets a loopback host."""
    raw = (url or "").strip()
    if not raw:
        return False
    try:
        parsed = urlparse(raw)
    except Exception:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower()
    return host in _LOOPBACK_HOSTS


def remedy_for_failure(
    code: str,
    *,
    provider: str = "ollama",
    min_context: int = MIN_CODING_CONTEXT_TOKENS,
) -> str:
    """Return exactly one actionable remedy for a setup failure code."""
    pkey = canonical_provider_name(provider) or "ollama"
    if code == "server_stopped":
        if pkey == "ollama":
            return "Start Ollama with `ollama serve` (or verify the loopback port), then retry."
        if pkey == "lm_studio":
            return "Start the LM Studio local server on port 1234 (or verify the loopback port), then retry."
        if pkey == "llama_server":
            return "Start `llama-server` on your loopback port (e.g. 8080), then retry."
        if pkey == "mlx":
            return "Start `mlx_lm.server` on your loopback port (e.g. 8081), then retry."
        return f"Start the local {pkey} server and confirm its loopback port, then retry."
    if code == "missing_model":
        if pkey == "ollama":
            return "Download a coding model with `ollama pull qwen3.5:9b`, then retry."
        return f"Load or install a model in {pkey}, then retry."
    if code == "insufficient_context":
        return (
            f"Increase the server's context window to at least {min_context:,} tokens "
            f"(recommended 16,384–32,768), then retry."
        )
    if code == "missing_hosted_credential":
        return (
            f"Configure an API key or OAuth login for {pkey} in Settings (or via environment variable) "
            f"before testing hosted connectivity."
        )
    if code == "non_loopback_blocked":
        return (
            "Local setup only probes loopback URLs (127.0.0.1 / localhost); "
            "use a loopback endpoint or explicitly select a hosted provider."
        )
    if code == "tool_exchange_failed":
        return (
            "Select a tool-capable model (such as `qwen3.5:9b`) or update your local runtime, then retry."
        )
    return "Check your local runtime configuration and retry."


def needs_first_run_setup(prefs_path: Optional[str | Path] = None) -> bool:
    """Return True only for a fresh user without saved provider settings or dismissal.

    Existing users who already have a selected provider, any stored provider
    override/API key, or an explicit ``setup_dismissed`` flag skip setup.
    """
    try:
        prefs = UserPrefs.load(str(prefs_path) if prefs_path is not None else None)
    except Exception:
        return False
    if prefs.data.get("setup_dismissed"):
        return False
    if prefs.selected_model_provider:
        return False
    providers = prefs.data.get("providers")
    if isinstance(providers, dict) and any(
        isinstance(v, dict) and (v.get("api_key") or v.get("base_url") or v.get("active"))
        for v in providers.values()
    ):
        return False
    return True


def dismiss_first_run_setup(prefs_path: Optional[str | Path] = None) -> None:
    """Record that the user opted to skip guided first-run setup."""
    prefs = UserPrefs.load(
        str(prefs_path) if prefs_path is not None else None, strict=True
    )
    prefs.data["setup_dismissed"] = True
    prefs.save()


def discover_loopback_runtimes(
    *,
    endpoints: Optional[list[tuple[str, str]]] = None,
    probe_fn: Optional[Callable[[str, str, float], tuple[bool, list[str], Optional[int], Optional[float]]]] = None,
    timeout: float = 0.6,
) -> tuple[list[DiscoveredRuntime], SetupStepResult]:
    """Step 1: discover local runtimes strictly over loopback addresses."""
    targets: list[tuple[str, str]]
    if endpoints is not None:
        targets = [(canonical_provider_name(p) or p, url) for p, url in endpoints]
    else:
        # Prefer Ollama first for the M1 Pro / 9B local-first milestone, followed by
        # LM Studio, llama-server, and MLX.
        order = {"ollama": 0, "lm_studio": 1, "llama_server": 2, "mlx": 3}
        targets = sorted(
            [(p, url) for p, url, _ in LOCAL_RUNTIME_ENDPOINTS],
            key=lambda item: order.get(item[0], 99),
        )

    probe = probe_fn or _default_probe_endpoint
    results: list[DiscoveredRuntime] = []

    for provider, url in targets:
        if not is_loopback_url(url):
            results.append(
                DiscoveredRuntime(
                    provider=provider,
                    endpoint=url,
                    online=False,
                    error="non_loopback_blocked",
                )
            )
            continue
        try:
            online, models, live_ctx, latency_ms = probe(provider, url, timeout)
        except Exception as exc:
            online, models, live_ctx, latency_ms = False, [], None, None
            err = str(exc)
        else:
            err = "" if online else "connection_failed"
        results.append(
            DiscoveredRuntime(
                provider=provider,
                endpoint=url,
                online=bool(online),
                models=tuple(models or ()),
                served_context=int(live_ctx) if live_ctx else None,
                latency_ms=latency_ms,
                error=err,
            )
        )

    online_runtimes = [r for r in results if r.online]
    if online_runtimes:
        names = ", ".join(f"{r.provider} ({r.endpoint})" for r in online_runtimes)
        return results, SetupStepResult(
            step="discover",
            ok=True,
            detail=f"Found {len(online_runtimes)} local runtime(s): {names}",
            data={"runtimes": [r.to_dict() for r in results]},
        )

    first_provider = targets[0][0] if targets else "ollama"
    if results and all(r.error == "non_loopback_blocked" for r in results):
        code = "non_loopback_blocked"
    else:
        code = "server_stopped"
    return results, SetupStepResult(
        step="discover",
        ok=False,
        code=code,
        detail="No reachable local runtime found on loopback endpoints.",
        remedy=remedy_for_failure(code, provider=first_provider),
        data={"runtimes": [r.to_dict() for r in results]},
    )


def select_installed_model(
    runtime: DiscoveredRuntime,
    requested_model: Optional[str] = None,
) -> SetupStepResult:
    """Step 2: verify and select an installed model from *runtime*."""
    if not runtime.online:
        return SetupStepResult(
            step="model",
            ok=False,
            code="server_stopped",
            detail=f"Runtime {runtime.provider} at {runtime.endpoint} is not reachable.",
            remedy=remedy_for_failure("server_stopped", provider=runtime.provider),
        )
    if not runtime.models:
        return SetupStepResult(
            step="model",
            ok=False,
            code="missing_model",
            detail=f"{runtime.provider} is online at {runtime.endpoint}, but no models are installed.",
            remedy=remedy_for_failure("missing_model", provider=runtime.provider),
        )
    if requested_model:
        wanted = requested_model.strip()
        if wanted in runtime.models:
            return SetupStepResult(
                step="model",
                ok=True,
                detail=f"Selected installed model {wanted}.",
                data={"model": wanted, "available_models": list(runtime.models)},
            )
        return SetupStepResult(
            step="model",
            ok=False,
            code="missing_model",
            detail=f"Model '{wanted}' is not installed on {runtime.provider}. Installed: {', '.join(runtime.models[:5])}",
            remedy=remedy_for_failure("missing_model", provider=runtime.provider),
            data={"available_models": list(runtime.models)},
        )

    # Prefer a coding-oriented compact model when multiple models are installed.
    preferred_prefixes = ("qwen3.5", "qwen3", "qwen2.5-coder", "devstral", "gemma-4", "llama")
    chosen = runtime.models[0]
    for prefix in preferred_prefixes:
        match = next((m for m in runtime.models if prefix in m.lower()), None)
        if match:
            chosen = match
            break
    return SetupStepResult(
        step="model",
        ok=True,
        detail=f"Selected installed model {chosen}.",
        data={"model": chosen, "available_models": list(runtime.models)},
    )


def _probe_ollama_model_context(endpoint: str, model: str, timeout: float = 1.5) -> Optional[int]:
    """Query Ollama's loopback ``/api/show`` for a cold model's declared context length."""
    if not is_loopback_url(endpoint):
        return None
    clean = endpoint.rstrip("/")
    try:
        resp = requests.post(
            f"{clean}/api/show",
            json={"name": model},
            timeout=timeout,
        )
        if resp.status_code != 200:
            return None
        data = resp.json() if resp.content else {}
        if not isinstance(data, dict):
            return None
        # Check explicit parameter override (`num_ctx`) first, then model_info metadata.
        params_text = str(data.get("parameters") or "")
        for line in params_text.splitlines():
            parts = line.strip().split()
            if len(parts) >= 2 and parts[0].lower() == "num_ctx":
                try:
                    val = int(parts[1])
                    if val > 0:
                        return val
                except ValueError:
                    pass
        model_info = data.get("model_info")
        if isinstance(model_info, dict):
            for k, v in model_info.items():
                if k.endswith(".context_length"):
                    try:
                        val = int(v)
                        if val > 0:
                            return val
                    except (TypeError, ValueError):
                        pass
    except Exception:
        return None
    return None


def inspect_capacity(
    *,
    provider: str,
    model: str,
    endpoint: str,
    served_context: Optional[int] = None,
    min_context: int = MIN_CODING_CONTEXT_TOKENS,
    probe_context_fn: Optional[Callable[[str, str], Optional[int]]] = None,
) -> SetupStepResult:
    """Step 3: inspect real served context capacity and compute runtime policy."""
    pkey = canonical_provider_name(provider) or provider
    detected_ctx = int(served_context) if served_context else None
    if detected_ctx is None:
        if probe_context_fn is not None:
            try:
                probed = probe_context_fn(endpoint, model)
                detected_ctx = int(probed) if probed else None
            except Exception:
                detected_ctx = None
        elif pkey == "ollama":
            detected_ctx = _probe_ollama_model_context(endpoint, model)

    hw = detect_hardware()
    defaults = compute_safe_local_defaults(
        ram_gb=getattr(hw, "ram_gb", 0.0) or 0.0,
        vram_gb=getattr(hw, "vram_gb", 0.0) or 0.0,
        os_name=getattr(hw, "os", "unknown"),
        model=model,
        provider=pkey,
        live_n_ctx=detected_ctx,
    )
    effective_ctx = detected_ctx or int(defaults.get("recommended_n_ctx") or 0)
    policy = resolve_runtime_policy(model=model, provider=pkey, context_window=effective_ctx)

    payload = {
        "served_context": detected_ctx,
        "recommended_context": defaults.get("recommended_n_ctx"),
        "min_context": min_context,
        "policy_tier": policy.policy_tier,
        "toolset": policy.toolset_name,
        "tool_limit": policy.tool_limit,
    }

    if detected_ctx is not None and detected_ctx < min_context:
        return SetupStepResult(
            step="capacity",
            ok=False,
            code="insufficient_context",
            detail=(
                f"Served context is {detected_ctx:,} tokens, below the minimum "
                f"{min_context:,} tokens needed for reliable tool-backed edits."
            ),
            remedy=remedy_for_failure(
                "insufficient_context", provider=pkey, min_context=min_context
            ),
            data=payload,
        )

    ctx_note = (
        f"served {detected_ctx:,} tokens"
        if detected_ctx is not None
        else f"recommended {defaults.get('recommended_n_ctx', 0):,} tokens (model not yet loaded)"
    )
    return SetupStepResult(
        step="capacity",
        ok=True,
        detail=(
            f"Capacity OK ({ctx_note}; policy {policy.policy_tier} / "
            f"{policy.toolset_name}, {policy.tool_limit} tools)."
        ),
        data=payload,
    )


def test_minimal_tool_exchange(
    *,
    provider: str,
    model: str,
    endpoint: str,
    timeout: float = 30.0,
    num_ctx: Optional[int] = None,
    exchange_fn: Optional[Callable[[str, str, str, list[dict[str, Any]], float], tuple[bool, Optional[str]]]] = None,
) -> SetupStepResult:
    """Step 4: verify the local runtime accepts a minimal tool-enabled exchange."""
    pkey = canonical_provider_name(provider) or provider
    if not is_loopback_url(endpoint):
        return SetupStepResult(
            step="tool_exchange",
            ok=False,
            code="non_loopback_blocked",
            detail=f"Refused non-loopback endpoint '{endpoint}' in local-only setup.",
            remedy=remedy_for_failure("non_loopback_blocked", provider=pkey),
        )

    if exchange_fn is not None:
        ok, err = exchange_fn(endpoint, pkey, model, _MINIMAL_PING_TOOL_SCHEMAS, timeout)
    else:
        from src.cli.doctor_cmd import test_server_native_tool_acceptance

        ok, err = test_server_native_tool_acceptance(
            url=endpoint,
            provider_type=pkey,
            model=model,
            schemas=_MINIMAL_PING_TOOL_SCHEMAS,
            timeout=timeout,
            num_ctx=num_ctx,
        )

    if ok:
        return SetupStepResult(
            step="tool_exchange",
            ok=True,
            detail=f"{pkey} accepted a minimal tool exchange with {model}.",
            data={"provider": pkey, "model": model, "endpoint": endpoint},
        )
    return SetupStepResult(
        step="tool_exchange",
        ok=False,
        code="tool_exchange_failed",
        detail=f"Minimal tool exchange failed: {err or 'unknown error'}",
        remedy=remedy_for_failure("tool_exchange_failed", provider=pkey),
        data={"provider": pkey, "model": model, "endpoint": endpoint, "error": err or ""},
    )


def commit_setup_selection(
    *,
    provider: str,
    model: str,
    endpoint: str,
    prefs_path: Optional[str | Path] = None,
) -> EffectiveRoute:
    """Persist a verified setup route atomically in one private UserPrefs write.

    Never called until verification succeeds, so failed setup attempts always
    leave the prior working route intact.
    """
    pkey = canonical_provider_name(provider) or provider
    prefs = UserPrefs.load(
        str(prefs_path) if prefs_path is not None else None, strict=True
    )
    providers = prefs.data.setdefault("providers", {})
    entry = providers.setdefault(pkey, {})
    if endpoint and endpoint.strip():
        entry["base_url"] = endpoint.strip()
    prefs.selected_model_provider = pkey
    prefs.selected_model_name = model.strip()
    prefs.data.pop("setup_dismissed", None)
    prefs.save()
    return build_effective_route()


def create_disposable_sample(base_dir: Optional[str | Path] = None) -> DisposableSample:
    """Step 5: create a disposable sample repair workspace outside the user's repo."""
    if base_dir is not None:
        root = Path(base_dir)
        root.mkdir(parents=True, exist_ok=True)
        sample_dir = Path(tempfile.mkdtemp(prefix="codingagent-sample-", dir=str(root)))
    else:
        sample_dir = Path(tempfile.mkdtemp(prefix="codingagent-sample-"))

    (sample_dir / "calculator.py").write_text(
        '"""Tiny disposable sample module for first-run verification."""\n\n'
        "def sum_inclusive(n: int) -> int:\n"
        '    """Return 1 + 2 + ... + n for n >= 0."""\n'
        "    # Intentional off-by-one bug for the first-run sample repair.\n"
        "    return sum(range(1, n))\n",
        encoding="utf-8",
    )
    (sample_dir / "test_calculator.py").write_text(
        "from calculator import sum_inclusive\n\n\n"
        "def test_sum_inclusive_basic() -> None:\n"
        "    assert sum_inclusive(0) == 0\n"
        "    assert sum_inclusive(1) == 1\n"
        "    assert sum_inclusive(5) == 15\n",
        encoding="utf-8",
    )
    return DisposableSample(
        workdir=sample_dir,
        prompt="Fix the off-by-one bug in calculator.py so pytest passes.",
        files=("calculator.py", "test_calculator.py"),
    )


def check_hosted_provider(
    *,
    provider: str,
    endpoint: Optional[str] = None,
    test_connection: bool = False,
    probe_fn: Optional[Callable[[str, str], tuple[bool, Optional[str]]]] = None,
    workdir: Optional[str | Path] = None,
) -> SetupStepResult:
    """Check a hosted provider ONLY when explicitly selected by the user.

    Never makes an external request unless *test_connection* is True AND a
    credential is already present.
    """
    pkey = canonical_provider_name(provider) or provider
    if pkey in LOCAL_PROVIDER_TYPES:
        return SetupStepResult(
            step="hosted_check",
            ok=False,
            code="not_hosted",
            detail=f"'{pkey}' is a local provider; use the local loopback setup path.",
            remedy="Run local loopback discovery instead.",
        )

    route = build_effective_route(workdir, provider=pkey, endpoint=endpoint)
    if route.credential.value != "present":
        return SetupStepResult(
            step="hosted_check",
            ok=False,
            code="missing_hosted_credential",
            detail=f"No credential configured for hosted provider '{pkey}'.",
            remedy=remedy_for_failure("missing_hosted_credential", provider=pkey),
            data={"provider": pkey, "credential": route.credential.value},
        )

    if not test_connection:
        return SetupStepResult(
            step="hosted_check",
            ok=True,
            detail=(
                f"Hosted provider '{pkey}' has a credential from {route.credential.source}; "
                "external connectivity was not tested (opt in to test)."
            ),
            data={
                "provider": pkey,
                "endpoint": route.endpoint.value,
                "credential_source": route.credential.source,
                "tested": False,
            },
        )

    target_url = route.endpoint.value
    if probe_fn is not None:
        ok, err = probe_fn(pkey, target_url)
    else:
        from src.cli.doctor_cmd import check_endpoint_reachability

        ok, _lat, err = check_endpoint_reachability(target_url)
    if ok:
        return SetupStepResult(
            step="hosted_check",
            ok=True,
            detail=f"Hosted endpoint for '{pkey}' is reachable ({target_url}).",
            data={"provider": pkey, "endpoint": target_url, "tested": True},
        )
    return SetupStepResult(
        step="hosted_check",
        ok=False,
        code="hosted_unreachable",
        detail=f"Hosted endpoint for '{pkey}' was unreachable: {err or 'connection failed'}",
        remedy=f"Verify network access and endpoint URL for {pkey}, then retry.",
        data={"provider": pkey, "endpoint": target_url, "tested": True},
    )


def run_local_setup_pipeline(
    *,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    endpoint: Optional[str] = None,
    min_context: int = MIN_CODING_CONTEXT_TOKENS,
    commit: bool = True,
    create_sample: bool = False,
    sample_base_dir: Optional[str | Path] = None,
    probe_fn: Optional[Callable[[str, str, float], tuple[bool, list[str], Optional[int], Optional[float]]]] = None,
    probe_context_fn: Optional[Callable[[str, str], Optional[int]]] = None,
    exchange_fn: Optional[Callable[[str, str, str, list[dict[str, Any]], float], tuple[bool, Optional[str]]]] = None,
    prefs_path: Optional[str | Path] = None,
) -> dict[str, Any]:
    """Run steps 1–4 (and optionally save + sample) without touching external hosts.

    If any step fails, the pipeline stops immediately, identifies the failing
    step with one remedy, and leaves existing user preferences untouched.
    """
    steps: list[SetupStepResult] = []
    endpoints: Optional[list[tuple[str, str]]] = None
    if endpoint:
        pkey = canonical_provider_name(provider) or "ollama"
        endpoints = [(pkey, endpoint)]
    elif provider:
        pkey = canonical_provider_name(provider) or provider
        matched = [(p, u) for p, u, _ in LOCAL_RUNTIME_ENDPOINTS if p == pkey]
        if matched:
            endpoints = matched

    runtimes, disc_step = discover_loopback_runtimes(
        endpoints=endpoints, probe_fn=probe_fn
    )
    steps.append(disc_step)
    if not disc_step.ok:
        return {
            "ok": False,
            "failed_step": disc_step.step,
            "code": disc_step.code,
            "remedy": disc_step.remedy,
            "steps": [s.to_dict() for s in steps],
            "route": build_effective_route().to_dict(),
        }

    chosen_runtime = next((r for r in runtimes if r.online), runtimes[0])
    model_step = select_installed_model(chosen_runtime, requested_model=model)
    steps.append(model_step)
    if not model_step.ok:
        return {
            "ok": False,
            "failed_step": model_step.step,
            "code": model_step.code,
            "remedy": model_step.remedy,
            "steps": [s.to_dict() for s in steps],
            "route": build_effective_route().to_dict(),
        }
    chosen_model = str(model_step.data["model"])

    cap_step = inspect_capacity(
        provider=chosen_runtime.provider,
        model=chosen_model,
        endpoint=chosen_runtime.endpoint,
        served_context=chosen_runtime.served_context,
        min_context=min_context,
        probe_context_fn=probe_context_fn,
    )
    steps.append(cap_step)
    if not cap_step.ok:
        return {
            "ok": False,
            "failed_step": cap_step.step,
            "code": cap_step.code,
            "remedy": cap_step.remedy,
            "steps": [s.to_dict() for s in steps],
            "route": build_effective_route().to_dict(),
        }

    _warm_num_ctx: Optional[int] = None
    if chosen_runtime.provider == "ollama":
        _rec_ctx = cap_step.data.get("recommended_context")
        try:
            _rec_int = int(_rec_ctx) if _rec_ctx is not None else min_context
        except (TypeError, ValueError):
            _rec_int = min_context
        _warm_num_ctx = min(max(min_context, _rec_int), 16384)

    exch_step = test_minimal_tool_exchange(
        provider=chosen_runtime.provider,
        model=chosen_model,
        endpoint=chosen_runtime.endpoint,
        num_ctx=_warm_num_ctx,
        exchange_fn=exchange_fn,
    )
    steps.append(exch_step)
    if not exch_step.ok:
        return {
            "ok": False,
            "failed_step": exch_step.step,
            "code": exch_step.code,
            "remedy": exch_step.remedy,
            "steps": [s.to_dict() for s in steps],
            "route": build_effective_route().to_dict(),
        }

    if commit:
        route = commit_setup_selection(
            provider=chosen_runtime.provider,
            model=chosen_model,
            endpoint=chosen_runtime.endpoint,
            prefs_path=prefs_path,
        )
    else:
        route = build_effective_route(
            provider=chosen_runtime.provider,
            model=chosen_model,
            endpoint=chosen_runtime.endpoint,
        )

    sample_dict: Optional[dict[str, Any]] = None
    if create_sample:
        sample = create_disposable_sample(base_dir=sample_base_dir)
        sample_dict = sample.to_dict()

    return {
        "ok": True,
        "failed_step": "",
        "code": "",
        "remedy": "",
        "selected": {
            "provider": chosen_runtime.provider,
            "model": chosen_model,
            "endpoint": chosen_runtime.endpoint,
        },
        "steps": [s.to_dict() for s in steps],
        "route": route.to_dict(),
        "sample": sample_dict,
    }
