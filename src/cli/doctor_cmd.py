"""``codingagent doctor`` — diagnose local model providers and validate tool schemas.

Provides a comprehensive pre-flight health check for modern local models
(vLLM, llama.cpp, MLX, OpenAI-compatible servers) and frontier providers:
- Endpoint reachability, protocol version, and network latency.
- Hardware capability profiling (RAM, VRAM, GPU acceleration, and context token capacity).
- Model architecture classification & ModelRuntimePolicy tier resolution (nano, compact, standard, frontier).
- Flat toolset schema validation and server-side native tool acceptance testing.
- Actionable remediation advice for local inference setup.
"""

from __future__ import annotations

import json
import logging
import platform
import time
from typing import Any, Dict, List, Optional, Tuple

import requests

from src.cli.context_report_cmd import estimate_tokens
from src.cli._helpers import (
    cli_version,
    git_branch,
    print_json,
    python_version,
    resolve_workdir,
    runtime_os,
)
from src.core.inference.hardware_capability_profile import detect_hardware
from src.cli.terminal_output import colors
from src.core.inference.context_in_use import WORDS as CONTEXT_WORDS
from src.core.orchestration.graph.runtime_policy import (
    ModelRuntimePolicy,
    resolve_runtime_policy,
)
from src.core.orchestration.graph.tool_budget import (
    budget_violations,
    get_tool_budget,
)
from src.config.toolsets.loader import get_tools_for_toolset
from src.tools._registry import build_registry
from src.tools.sandbox import (
    get_sandbox_level,
    sandbox_available,
    sandbox_exec_enforced,
)

logger = logging.getLogger(__name__)

# ANSI color codes for pretty terminal output
_C = colors()
_C_RESET = _C["reset"]
_C_BOLD = _C["bold"]
_C_DIM = _C["dim"]
_C_GREEN = _C["green"]
_C_YELLOW = _C["yellow"]
_C_RED = _C["red"]
_C_CYAN = _C["cyan"]
_C_BLUE = _C["blue"]
_C_MAGENTA = _C["magenta"]


def check_endpoint_reachability(url: str, timeout: float = 2.0) -> Tuple[bool, Optional[float], Optional[str]]:
    """Test HTTP reachability to an endpoint URL and measure round-trip latency in ms."""
    clean_url = (url or "").rstrip("/")
    if not clean_url:
        return False, None, "Empty endpoint URL"

    t0 = time.perf_counter()
    try:
        # Try a quick HEAD or GET to the base URL or root path
        _ = requests.get(clean_url, timeout=timeout, allow_redirects=True)
        latency_ms = (time.perf_counter() - t0) * 1000.0
        # Any status code indicates network reachability
        return True, round(latency_ms, 1), None
    except requests.exceptions.ConnectionError:
        return False, None, "Connection refused (server offline or port closed)"
    except requests.exceptions.Timeout:
        return False, None, f"Connection timed out after {timeout}s"
    except Exception as exc:
        return False, None, str(exc)


def get_tool_schemas_for_tier(
    toolset_name: str, policy_tier: Optional[str] = None
) -> List[Dict[str, Any]]:
    """Build and return OpenAI tool function schemas for a given flat toolset.

    Conditionally active tools (``git_read``, ``lsp``, ``lsp_rename``,
    ``read_tool_output``, ``ask_user``, ``test_report``) are counted as the
    default surface: their gate runs without a project context, so a tool
    that only appears with a live state (a CI report in the project, for
    ``test_report``) stays out of the count.  This answers "what does the
    model see by default", not "what could it ever see".

    With *policy_tier*, the bounded selection is applied as well (D8): a
    toolset larger than the tier cap reports the surface the runtime keeps —
    the displacable tool is the one left out.
    """
    try:
        from src.core.orchestration.graph.runtime_policy import _is_conditionally_active_tool

        reg = build_registry()
        tool_names = [
            name
            for name in (get_tools_for_toolset(toolset_name) or [])
            if _is_conditionally_active_tool(name, None)
        ]
        if policy_tier:
            from src.core.orchestration.graph.tool_budget import bounded_surface

            keep = set(bounded_surface(policy_tier, tool_names))
            tool_names = [name for name in tool_names if name in keep]
        sub_reg = reg.filter_by_names(tool_names)
        compact = "nano" in toolset_name.lower() or "compact" in toolset_name.lower()
        return sub_reg.get_openai_functions(compact=compact)
    except Exception as exc:
        logger.debug("Failed to build tool schemas for %s: %s", toolset_name, exc)
        return []


def validate_tool_schemas(schemas: List[Dict[str, Any]]) -> Tuple[bool, List[str]]:
    """Validate JSON Schema correctness for tool definitions."""
    errors: List[str] = []
    if not schemas:
        return False, ["No tool schemas found for toolset"]

    for idx, s in enumerate(schemas):
        if not isinstance(s, dict):
            errors.append(f"Schema #{idx} is not a dictionary")
            continue
        if s.get("type") != "function":
            errors.append(f"Schema #{idx} type is '{s.get('type')}', expected 'function'")

        fn = s.get("function")
        if not isinstance(fn, dict):
            errors.append(f"Schema #{idx} missing 'function' object")
            continue

        name = fn.get("name")
        if not name or not isinstance(name, str):
            errors.append(f"Schema #{idx} missing or non-string 'name'")

        desc = fn.get("description")
        if not desc or not isinstance(desc, str) or len(desc.strip()) == 0:
            errors.append(f"Tool '{name}' missing descriptive documentation")

        params = fn.get("parameters")
        if not isinstance(params, dict) or params.get("type") != "object":
            errors.append(f"Tool '{name}' parameters must be an object schema")
            continue

        props = params.get("properties")
        if not isinstance(props, dict):
            errors.append(f"Tool '{name}' parameters.properties must be a dictionary")
            continue

        # Check parameter property types
        for p_name, p_def in props.items():
            if not isinstance(p_def, dict):
                errors.append(f"Tool '{name}' property '{p_name}' definition is not an object")
                continue
            has_type = bool(p_def.get("type") or p_def.get("anyOf") or p_def.get("oneOf"))
            if not has_type:
                errors.append(f"Tool '{name}' property '{p_name}' lacks a declared type")

        # Check required fields are in properties
        required = params.get("required", [])
        if isinstance(required, list):
            for r in required:
                if r not in props:
                    errors.append(f"Tool '{name}' required field '{r}' not in properties")

    return len(errors) == 0, errors


def validate_tool_budget(
    policy: ModelRuntimePolicy,
    schemas: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Report the deterministic tool-schema budget for a runtime policy."""
    budget = get_tool_budget(policy.policy_tier)
    estimated_tokens = estimate_tokens(json.dumps(schemas, ensure_ascii=False))
    violations = budget_violations(
        policy.policy_tier,
        visible_tools=len(schemas),
        schema_tokens=estimated_tokens,
    )
    return {
        "max_tools": budget.max_visible_tools,
        "max_schema_tokens": budget.max_schema_tokens,
        "estimated_schema_tokens": estimated_tokens,
        "violations": violations,
        "within_budget": not violations,
    }


def test_server_native_tool_acceptance(
    url: str,
    provider_type: str,
    model: str,
    schemas: List[Dict[str, Any]],
    timeout: float = 30.0,
) -> Tuple[bool, Optional[str]]:
    """Send a minimal test payload with tool schemas to verify native tool compatibility."""
    clean_url = (url or "").rstrip("/")

    try:
        # OpenAI compatible (vLLM, LocalAI, local OpenAI-compatible servers)
        endpoint = clean_url if clean_url.endswith("/chat/completions") else f"{clean_url}/chat/completions"
        if not clean_url.endswith("/v1") and "/v1" not in clean_url and not clean_url.endswith("/chat/completions"):
            endpoint = f"{clean_url}/v1/chat/completions"

        compat_payload: Dict[str, Any] = {
            "model": model,
            "messages": [{"role": "user", "content": "Respond with 'READY'"}],
            "tools": schemas,
            "max_tokens": 5,
            "stream": False,
        }
        resp = requests.post(endpoint, json=compat_payload, timeout=timeout)
        if resp.status_code == 200:
            return True, None
        try:
            err_data = resp.json()
            err_msg = err_data.get("error", {}).get("message") or resp.text
        except Exception:
            err_msg = resp.text
        return False, f"HTTP {resp.status_code}: {err_msg[:200]}"

    except requests.exceptions.Timeout:
        return False, f"Server timed out after {timeout}s while validating tools"
    except Exception as exc:
        return False, str(exc)


def diagnose_hardware_profile() -> Dict[str, Any]:
    """Diagnose local system hardware and compute context capacity."""
    hw = detect_hardware()
    ram_gb = getattr(hw, "ram_gb", 0.0) or 0.0
    vram_gb = getattr(hw, "vram_gb", 0.0) or 0.0
    cores = getattr(hw, "cpu_cores", 4)
    threads = getattr(hw, "cpu_threads", cores * 2)
    os_name = getattr(hw, "os", platform.system().lower())

    # Assess recommended max context limits for coding workloads
    effective_vram = max(vram_gb, ram_gb if os_name == "darwin" else 0.0)
    if effective_vram >= 32.0:
        safe_ctx_compact = 65536
        safe_ctx_standard = 32768
    elif effective_vram >= 16.0:
        safe_ctx_compact = 32768
        safe_ctx_standard = 24576
    elif effective_vram >= 8.0:
        safe_ctx_compact = 16384
        safe_ctx_standard = 8192
    else:
        safe_ctx_compact = 8192
        safe_ctx_standard = 4096

    return {
        "os": os_name,
        "platform": platform.platform(),
        "machine": platform.machine(),
        "ram_gb": round(ram_gb, 1),
        "vram_gb": round(vram_gb, 1),
        "effective_accelerator_ram_gb": round(effective_vram, 1),
        "cpu_cores": cores,
        "cpu_threads": threads,
        "gpu_offload_supported": getattr(hw, "supports_gpu_offload", True),
        "recommended_context": {
            "compact_9b_14b": safe_ctx_compact,
            "standard_15b_70b": safe_ctx_standard,
            "frontier": 200000,
        },
    }


def diagnose_sandbox_status() -> Dict[str, Any]:
    """Audit the active shell sandbox configuration."""
    level = get_sandbox_level()
    available = sandbox_available()
    enforced = sandbox_exec_enforced()
    return {
        "level": level,
        "available": available,
        "enforced": enforced,
        "healthy": level != "off" and (available or enforced),
    }


def diagnose_openai_compat_provider(
    provider_name: str,
    provider_cfg: Dict[str, Any],
    target_model: Optional[str] = None,
    validate_tools: bool = False,
    endpoint_override: Optional[str] = None,
) -> Dict[str, Any]:
    """Diagnose an OpenAI-compatible endpoint (vLLM, LocalAI, local servers)."""
    base_url = endpoint_override or provider_cfg.get("base_url") or "http://127.0.0.1:1234/v1"
    clean_url = base_url.rstrip("/")

    diag: Dict[str, Any] = {
        "provider": provider_name,
        "type": "openai_compat",
        "endpoint": clean_url,
        "online": False,
        "latency_ms": None,
        "models_discovered": [],
        "target_model": None,
        "model_architecture": None,
        "policy": None,
        "tool_validation": None,
        "context_audit": None,
        "status": "offline",
        "recommendations": [],
    }

    # Try models endpoint
    models_url = f"{clean_url}/models" if not clean_url.endswith("/models") else clean_url
    online, latency_ms, err = check_endpoint_reachability(models_url)
    if not online and clean_url.endswith("/v1"):
        # Try parent URL
        online, latency_ms, err = check_endpoint_reachability(clean_url[:-3])

    if not online:
        diag["status"] = "offline"
        diag["error"] = err
        if "vllm" in provider_name.lower():
            diag["recommendations"].append(
                "vLLM server is offline. Start with: `vllm serve <model> --port 8000 --enable-auto-tool-choice`"
            )
        else:
            diag["recommendations"].append(
                f"Local server at {clean_url} is not reachable. Verify the server is running."
            )
        return diag

    diag["online"] = True
    diag["latency_ms"] = latency_ms

    # Query available models
    models_found: List[str] = []
    try:
        resp = requests.get(models_url, timeout=3.0)
        if resp.status_code == 200:
            data = resp.json()
            model_items = data.get("data") if isinstance(data, dict) else data
            if isinstance(model_items, list):
                for item in model_items:
                    m_id = item.get("id") if isinstance(item, dict) else item
                    if m_id:
                        models_found.append(str(m_id))
    except Exception as exc:
        logger.debug("Failed to query models from %s: %s", models_url, exc)

    diag["models_discovered"] = models_found

    # Select target model
    cfg_models = provider_cfg.get("models") or []
    default_cfg_model = cfg_models[0] if cfg_models else None
    if isinstance(default_cfg_model, dict):
        default_cfg_model = default_cfg_model.get("id") or default_cfg_model.get("name")

    chosen_model = target_model or default_cfg_model or (models_found[0] if models_found else "qwen/qwen3.5-9b")
    diag["target_model"] = chosen_model

    # Resolve ModelRuntimePolicy
    from src.core.inference.server_context import served_size, working_size

    served = served_size(models_url, str(chosen_model))
    policy: ModelRuntimePolicy = resolve_runtime_policy(
        model=chosen_model, provider=provider_name,
        context_window=working_size(str(chosen_model), served, provider_cfg.get("model_context_limits")),
    )
    diag["policy"] = {
        "tier": policy.policy_tier,
        "toolset": policy.toolset_name,
        "tool_limit": policy.tool_limit,
        "turn_limit": policy.turn_limit,
        "recovery_limit": policy.recovery_limit,
        "verification_mode": policy.verification_mode,
        "parallel_reads": policy.max_parallel_reads,
        "context_window": policy.context_window,
        "served_context": served,
        "thinking_enabled": policy.thinking_enabled,
    }

    # Validate tool schemas
    schemas = get_tool_schemas_for_tier(policy.toolset_name, policy.policy_tier)
    schemas_valid, schema_errors = validate_tool_schemas(schemas)
    diag["tool_validation"] = {
        "schemas_count": len(schemas),
        "schemas_valid": schemas_valid,
        "schema_errors": schema_errors,
        "server_acceptance_tested": False,
        "server_acceptance_ok": None,
        "budget": validate_tool_budget(policy, schemas),
    }
    if not diag["tool_validation"]["budget"]["within_budget"]:
        diag["recommendations"].append(
            "Tool schema budget exceeded: "
            + "; ".join(diag["tool_validation"]["budget"]["violations"])
        )

    if validate_tools and schemas_valid:
        acc_ok, acc_err = test_server_native_tool_acceptance(
            url=clean_url,
            provider_type=provider_name,
            model=chosen_model,
            schemas=schemas,
        )
        diag["tool_validation"]["server_acceptance_tested"] = True
        diag["tool_validation"]["server_acceptance_ok"] = acc_ok
        diag["tool_validation"]["server_acceptance_error"] = acc_err
        if not acc_ok:
            diag["recommendations"].append(
                f"Server rejected native tools for '{chosen_model}'. Reason: {acc_err}"
            )

    # Context window audit
    ctx = policy.context_window
    if ctx >= 32768:
        ctx_verdict = "healthy"
    elif ctx >= 16384:
        ctx_verdict = "adequate"
    else:
        ctx_verdict = "warning"
        diag["recommendations"].append(
            f"Context window ({ctx} tokens) is constrained. Increase the server context to at least 32768."
        )

    diag["context_audit"] = {
        "context_tokens": ctx,
        "verdict": ctx_verdict,
    }

    if (
        not schemas_valid
        or not diag["tool_validation"]["budget"]["within_budget"]
        or (diag["tool_validation"]["server_acceptance_ok"] is False)
    ):
        diag["status"] = "error"
    elif ctx_verdict == "warning" or not models_found:
        diag["status"] = "warning"
        if not models_found:
            diag["recommendations"].append(
                "No loaded model found in local server. Load a model before running agent tasks."
            )
    else:
        diag["status"] = "healthy"

    return diag


def diagnose_cloud_provider(
    provider_name: str,
    provider_cfg: Dict[str, Any],
    target_model: Optional[str] = None,
) -> Dict[str, Any]:
    """Diagnose configuration and policy for cloud/frontier providers."""
    import os
    cfg_models = provider_cfg.get("models") or []
    first_model = cfg_models[0] if cfg_models else "claude-sonnet-4.6"
    if isinstance(first_model, dict):
        first_model = first_model.get("id") or first_model.get("name")
    chosen_model = target_model or first_model

    policy: ModelRuntimePolicy = resolve_runtime_policy(model=chosen_model, provider=provider_name)
    schemas = get_tool_schemas_for_tier(policy.toolset_name, policy.policy_tier)
    schemas_valid, schema_errors = validate_tool_schemas(schemas)

    # Check for credentials (api_key or OAuth token)
    api_key = provider_cfg.get("api_key") or ""
    if not api_key:
        try:
            from src.core.inference.provider_config import load_provider_credentials
            api_key = load_provider_credentials(provider_name).get("api_key") or ""
        except Exception:
            pass
    if not api_key:
        env_vars = [
            f"{provider_name.upper().replace('-', '_').replace(' ', '_')}_API_KEY",
            f"{provider_name.upper().replace('-', '_').replace(' ', '_')}_KEY",
        ]
        norm_name = provider_name.lower().replace("-", "_").replace(" ", "_")
        if "anthropic" in norm_name:
            env_vars.append("ANTHROPIC_API_KEY")
        elif "openai" in norm_name:
            env_vars.append("OPENAI_API_KEY")
        elif "groq" in norm_name:
            env_vars.append("GROQ_API_KEY")
        elif "gemini" in norm_name:
            env_vars.append("GEMINI_API_KEY")
        for ev in env_vars:
            val = os.getenv(ev)
            if val:
                api_key = val
                break

    has_creds = bool(api_key)
    if "copilot" in provider_name.lower():
        try:
            from src.core.inference.adapters import github_copilot_auth as _copilot
            has_creds = bool(_copilot.is_authenticated()) or has_creds
        except Exception:
            pass

    recommendations: List[str] = []
    tool_budget_result = validate_tool_budget(policy, schemas)
    if not tool_budget_result["within_budget"]:
        recommendations.append(
            "Tool schema budget exceeded: "
            + "; ".join(tool_budget_result["violations"])
        )
    if not schemas_valid or not tool_budget_result["within_budget"]:
        status = "error"
    elif has_creds:
        status = "configured"
    else:
        status = "no_credentials"
        recommendations.append(
            f"No API key or credentials configured for {provider_name}. Set environment variable or configure in settings."
        )

    return {
        "provider": provider_name,
        "type": "cloud",
        "target_model": chosen_model,
        "policy": {
            "tier": policy.policy_tier,
            "toolset": policy.toolset_name,
            "tool_limit": policy.tool_limit,
            "turn_limit": policy.turn_limit,
            "verification_mode": policy.verification_mode,
            "parallel_reads": policy.max_parallel_reads,
            "context_window": policy.context_window,
        },
        "tool_validation": {
            "schemas_count": len(schemas),
            "schemas_valid": schemas_valid,
            "schema_errors": schema_errors,
            "budget": tool_budget_result,
        },
        "status": status,
        "recommendations": recommendations,
    }


def load_providers_config() -> List[Dict[str, Any]]:
    """Load the declared provider configurations with UserPrefs layered in memory."""
    try:
        import src.core.inference.provider_config as _pc

        cfg_path = _pc.resolve_providers_config_path(None, _pc.__file__)
        if cfg_path and cfg_path.exists():
            from src.core.inference.provider_schema import normalize_providers_payload

            entries = normalize_providers_payload(json.loads(cfg_path.read_text(encoding="utf-8")))
            if _pc.is_bundled_providers_config(cfg_path):
                entries = _pc.apply_user_prefs_to_providers(
                    entries, _pc.canonical_provider_name
                )
            return entries
    except Exception as exc:
        logger.debug("Failed to load providers config: %s", exc)
    return []


def build_doctor_diagnosis(args: Any = None) -> Dict[str, Any]:
    """Audit system, hardware, sandbox, and model providers without printing."""
    workdir = resolve_workdir(getattr(args, "workdir", None)) if args else resolve_workdir(None)
    provider_filter = getattr(args, "provider", None) if args else None
    model_filter = getattr(args, "model", None) if args else None
    endpoint_override = getattr(args, "endpoint", None) if args else None
    validate_tools = getattr(args, "validate_tools", False) if args else False

    from src.core.inference.effective_route import build_effective_route

    effective_route = build_effective_route(
        workdir,
        trusted=getattr(args, "trusted", None) if args else None,
        provider=provider_filter if (provider_filter and provider_filter.lower() != "all") else None,
        model=model_filter,
        endpoint=endpoint_override,
    ).to_dict()

    # 1. System & Hardware Diagnosis
    sys_diag = {
        "version": cli_version(),
        "python": python_version(),
        "os": runtime_os(),
        "workdir": workdir,
        "git_branch": git_branch(workdir),
    }
    hw_diag = diagnose_hardware_profile()
    sb_diag = diagnose_sandbox_status()

    # 2. Providers Diagnosis
    all_configs = load_providers_config()
    target_configs: List[Dict[str, Any]] = []

    if provider_filter:
        p_filt_norm = provider_filter.lower().replace("-", "_")
        for p in all_configs:
            name = str(p.get("name") or p.get("type") or "").lower().replace("-", "_")
            if name == p_filt_norm or p_filt_norm in name:
                target_configs.append(p)
        if not target_configs:
            target_configs.append({
                "name": provider_filter,
                "type": provider_filter,
                "base_url": endpoint_override,
            })
    else:
        target_configs = all_configs

    provider_results: List[Dict[str, Any]] = []
    all_recommendations: List[str] = []

    for p_cfg in target_configs:
        name = str(p_cfg.get("name") or p_cfg.get("type") or "unknown").lower()
        p_type = str(p_cfg.get("type") or name).lower()

        if p_type in ("openai_compat", "vllm", "local", "litellm", "mlx", "llama_server") or any(
            k in name for k in ("litellm", "mlx", "llama_server")
        ):
            res = diagnose_openai_compat_provider(
                provider_name=name,
                provider_cfg=p_cfg,
                target_model=model_filter,
                validate_tools=validate_tools,
                endpoint_override=endpoint_override,
            )
        else:
            res = diagnose_cloud_provider(
                provider_name=name,
                provider_cfg=p_cfg,
                target_model=model_filter,
            )

        provider_results.append(res)
        # A service on the internet that nobody chose needs no key (FE30-16).
        wanted = provider_filter or str(res.get("provider") or "").lower() == str((effective_route.get("provider") or {}).get("value") or "").lower()
        if res.get("recommendations") and (wanted or res.get("status") != "no_credentials"):
            all_recommendations.extend(res["recommendations"])

    # The route is built without asking a server; show what this one reported.
    route_name = str((effective_route.get("provider") or {}).get("value") or "").lower()
    for res in provider_results:
        served = (res.get("policy") or {}).get("served_context")
        if served and res["provider"] == route_name:
            effective_route["served_context"] = served
            effective_route["requested_context"] = {
                "value": str(res["policy"]["context_window"]), "source": "server",
                "detail": "working limit within the size that the server reports",
            }
            size, limited = int(res["policy"]["context_window"]), int(res["policy"]["context_window"]) < int(served)
            effective_route["context"] = {
                "value": str(size), "source": "user_limit" if limited else "server",
                "detail": CONTEXT_WORDS["user_limit" if limited else "server"],
            }

    # Compute overall health score
    online_count = sum(1 for p in provider_results if p.get("online") or p.get("status") in ("healthy", "configured"))
    error_count = sum(1 for p in provider_results if p.get("status") == "error")

    overall_status = "healthy"
    if error_count > 0:
        overall_status = "error"
    elif online_count == 0 and len(provider_results) > 0:
        overall_status = "offline"
    elif all_recommendations and any(p.get("status") in ("warning", "no_credentials") for p in provider_results):
        overall_status = "warning"

    # Zero-config local runtime auto-tune profile (TASK-27)
    try:
        from src.core.inference.local_runtime_autotune import detect_local_runtime_profile

        local_autotune = detect_local_runtime_profile(
            existing_provider_results=provider_results
        )
    except Exception:
        local_autotune = {}

    return {
        "status": overall_status,
        "system": sys_diag,
        "effective_route": effective_route,
        "hardware": hw_diag,
        "sandbox": sb_diag,
        "providers": provider_results,
        "local_autotune": local_autotune,
        "recommendations": all_recommendations,
        "online_count": online_count,
        "provider_filter": provider_filter,
    }


def check_images(provider: Optional[str], model: Optional[str], endpoint: Optional[str]) -> int:
    """Show whether the model can see (PK-9); changes nothing."""
    from src.core.inference.image_support import eye_test, passed
    from src.core.inference.thinking_utils import strip_thinking

    entries = {str(e.get("name") or "").lower(): e for e in load_providers_config()}
    entry = entries.get((provider or "basalt").lower(), {})
    url = (endpoint or str(entry.get("base_url") or "")).rstrip("/")
    name = model or str(entry.get("default_model") or "")
    if not url or not name:
        print("No server or model known. Use --provider, --model or --endpoint.")
        return 1
    messages, colors = eye_test()
    body: Any = {"model": name, "messages": messages, "max_tokens": 4_000}
    try:
        reply = requests.post(f"{url}/chat/completions", json=body, timeout=180)
        reply.raise_for_status()
        answer = strip_thinking(str(reply.json()["choices"][0]["message"].get("content") or "")).strip()
    except (requests.RequestException, KeyError, IndexError, ValueError, TypeError) as exc:
        print(f"{name} cannot see pictures here: the server did not accept one ({type(exc).__name__}).")
        return 1
    sees = passed(answer, colors)
    print(f"Shown: {', '.join(colors)}. Answer: {answer[:200]}")
    print(f"{name} {'can' if sees else 'cannot'} see pictures.")
    return 0 if sees else 1


def run_doctor(args: Any) -> int:
    """Execute the full doctor diagnostic audit and output findings."""
    if args is not None and getattr(args, "images", False) is True:
        return check_images(getattr(args, "provider", None), getattr(args, "model", None), getattr(args, "endpoint", None))
    payload = build_doctor_diagnosis(args)
    overall_status = payload["status"]
    provider_filter = payload["provider_filter"]
    online_count = payload["online_count"]
    as_json = getattr(args, "json", False) if args else False

    if as_json:
        clean_payload = {k: v for k, v in payload.items() if k not in ("online_count", "provider_filter")}
        print_json(clean_payload)
        return 0 if overall_status in ("healthy", "warning") else 1

    from src.cli._doctor_render import print_doctor_report

    print_doctor_report(payload)
    # Exit with code 1 if explicitly filtered provider was offline, otherwise 0
    if provider_filter and online_count == 0:
        return 1
    return 0 if overall_status in ("healthy", "warning") else 1
