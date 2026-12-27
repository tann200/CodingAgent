"""Model-aware runtime policy resolution and flat toolset schema filtering.

Maps 2026 model capabilities across four operational profiles while sharing a
single unified AgentRunner state machine (turns: ``effort: fast``, see effort.py):
- ``nano``     (<8.5B local, e.g. Gemma 4 4B, Qwen 2.5 7B): 10 tools, 16 turns, verification optional
- ``compact``  (8.5B–14.9B local, e.g. Qwen3.5-9B, Qwen3-14B, Gemma 4 12B, Phi-4): 10 tools, 24 turns, targeted verification
- ``standard`` (15B–70B dense & MoE, e.g. Gemma 4 26B-A4B, Qwen3.5-27B/35B-A3B): 14 tools, 120 turns, targeted verification
- ``frontier`` (>70B & 2026 cloud frontier, e.g. Claude 4.5/4.6, GPT-5/o3/o4, Gemini 2.5/3, DeepSeek R1/V3): 18 tools, 150 turns, full verification
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import logging
from pathlib import Path
from typing import Any, Dict, List, Literal, Mapping, Optional

from src.core.context.quality_profiles import (
    QualityProfile,
    resolve_quality_profile,
)
from src.core.inference.model_tiers import ModelTier, classify_model, is_nano_model
from src.core.orchestration.effort import with_effort
from src.core.orchestration.graph.tool_budget import (
    effective_tool_limit,
    is_model_visible_mcp,
    mcp_tool_limit,
    prioritize_tool_names,
    select_bounded_schemas,
)
from src.tools._tool import PermissionKind

logger = logging.getLogger(__name__)

PolicyTier = Literal["nano", "compact", "standard", "frontier"]
TargetTier = Literal["medium", "frontier"]
VerificationMode = Literal["targeted", "full"]

_STRICT_READONLY_ROLES: frozenset[str] = frozenset(
    {"analyst", "scout", "explore", "strategic", "planner", "researcher"}
)
_STRICT_READONLY_BLOCKED_NAMES: frozenset[str] = frozenset(
    {
        "edit_file",
        "edit_file_atomic",
        "edit_by_line_range",
        "write_file",
        "multiedit",
        "apply_patch",
        "delete_file",
        "create_directory",
        "rename_file",
        "copy_file",
        "ast_rename",
        "bash",
        "run_tests",
        "run_linter",
        "git_commit",
        "manage_todo",
    }
)
_REVIEWER_BLOCKED_NAMES: frozenset[str] = frozenset(
    {
        "edit_file",
        "edit_file_atomic",
        "edit_by_line_range",
        "write_file",
        "multiedit",
        "apply_patch",
        "delete_file",
        "create_directory",
        "rename_file",
        "copy_file",
        "ast_rename",
        "bash",
        "git_commit",
    }
)


@dataclass(frozen=True)
class ModelRuntimePolicy:
    """Immutable runtime execution profile derived from model + workflow config."""

    policy_tier: PolicyTier
    target_tier: TargetTier
    toolset_name: str
    tool_limit: int
    turn_limit: int
    recovery_limit: int
    compaction_limit: int
    verification_mode: VerificationMode
    use_verification: bool
    readonly_parallelism: bool
    max_parallel_reads: int
    thinking_enabled: bool
    compaction_trigger_ratio: float
    compaction_target_ratio: float
    context_window: int
    tool_output_max_chars: int = 24_000
    quality_profile: QualityProfile = "standard"

    def to_policy_dict(self) -> Dict[str, Any]:
        """Serialize into the ``state['runtime']['policy']`` contract dictionary."""
        return {
            "policy_tier": self.policy_tier,
            "toolset_name": self.toolset_name,
            "turn_limit": self.turn_limit,
            "tool_limit": self.tool_limit,
            "recovery_limit": self.recovery_limit,
            "compaction_limit": self.compaction_limit,
            "verification_mode": self.verification_mode,
            "use_verification": self.use_verification,
            "readonly_parallelism": self.readonly_parallelism,
            "max_parallel_reads": self.max_parallel_reads,
            "mutations_serialized": True,
            "preflight_required": True,
            "thinking_enabled": self.thinking_enabled,
            "compaction_trigger_ratio": self.compaction_trigger_ratio,
            "compaction_target_ratio": self.compaction_target_ratio,
            "context_window": self.context_window,
            "tool_output_max_chars": self.tool_output_max_chars,
            "quality_profile": self.quality_profile,
        }


NANO_RUNTIME_POLICY = ModelRuntimePolicy(
    policy_tier="nano",
    target_tier="medium",
    toolset_name="compact-flat",
    tool_limit=10,
    turn_limit=16,
    recovery_limit=1,
    compaction_limit=1,
    verification_mode="targeted",
    use_verification=False,
    readonly_parallelism=False,
    max_parallel_reads=1,
    thinking_enabled=False,
    compaction_trigger_ratio=0.70,
    compaction_target_ratio=0.45,
    context_window=16384,
    tool_output_max_chars=6000,
    quality_profile="minimal",
)

COMPACT_RUNTIME_POLICY = ModelRuntimePolicy(
    policy_tier="compact",
    target_tier="medium",
    toolset_name="compact-flat",
    tool_limit=10,
    turn_limit=24,
    recovery_limit=2,
    compaction_limit=2,
    verification_mode="targeted",
    use_verification=True,
    readonly_parallelism=True,
    max_parallel_reads=3,
    thinking_enabled=True,
    compaction_trigger_ratio=0.72,
    compaction_target_ratio=0.45,
    context_window=32768,
    tool_output_max_chars=12000,
    quality_profile="minimal",
)

# Turn budget 2026-12-26: 48 assumed 9 s per turn; since FA26-F4 a turn takes under
# 4 s, and two of four runs stopped with 12 of 15 minutes left (FA26-25).
STANDARD_RUNTIME_POLICY = ModelRuntimePolicy(
    policy_tier="standard",
    target_tier="medium",
    toolset_name="standard-flat",
    tool_limit=14,
    turn_limit=120,
    recovery_limit=2,
    compaction_limit=5,  # one per 26 turns was needed (FA26-31)
    verification_mode="targeted",
    use_verification=True,
    readonly_parallelism=True,
    max_parallel_reads=5,
    thinking_enabled=True,
    compaction_trigger_ratio=0.78,
    compaction_target_ratio=0.50,
    context_window=65536,
    tool_output_max_chars=24000,
    quality_profile="standard",
)

FRONTIER_RUNTIME_POLICY = ModelRuntimePolicy(
    policy_tier="frontier",
    target_tier="frontier",
    toolset_name="frontier-flat",
    tool_limit=18,
    turn_limit=150,
    recovery_limit=3,
    compaction_limit=3,
    verification_mode="full",
    use_verification=True,
    readonly_parallelism=True,
    max_parallel_reads=6,
    thinking_enabled=True,
    compaction_trigger_ratio=0.80,
    compaction_target_ratio=0.50,
    context_window=200000,
    tool_output_max_chars=48000,
    quality_profile="strict",
)

TIER_TOOL_OUTPUT_MAX_CHARS: Dict[PolicyTier, int] = {
    "nano": 6_000,
    "compact": 12_000,
    "standard": 24_000,
    "frontier": 48_000,
}

_POLICY_BY_TIER: Dict[PolicyTier, ModelRuntimePolicy] = {
    "nano": NANO_RUNTIME_POLICY,
    "compact": COMPACT_RUNTIME_POLICY,
    "standard": STANDARD_RUNTIME_POLICY,
    "frontier": FRONTIER_RUNTIME_POLICY,
}


def get_runtime_policy_for_tier(policy_tier: PolicyTier) -> ModelRuntimePolicy:
    """Return the baseline ``ModelRuntimePolicy`` for *policy_tier*."""
    return _POLICY_BY_TIER.get(policy_tier, STANDARD_RUNTIME_POLICY)


def resolve_policy_tier(model_name: str, context_window: int = 0) -> PolicyTier:
    """Resolve ``nano`` | ``compact`` | ``standard`` | ``frontier`` for *model_name*."""
    clean_name = (model_name or "").strip()
    if not clean_name or clean_name == "default":
        return "standard"

    tier_enum = classify_model(clean_name, context_window)
    if tier_enum == ModelTier.SMALL:
        return "nano" if is_nano_model(clean_name) else "compact"
    if tier_enum == ModelTier.MEDIUM:
        return "standard"
    return "frontier"


_VALID_POLICY_TIERS: frozenset[str] = frozenset({"nano", "compact", "standard", "frontier"})


def _resolve_provider_policy_tier_override(
    orchestrator: Any,
    provider: Optional[str],
    model: str,
) -> Optional[PolicyTier]:
    """Return an explicit ``policy_tier`` override configured for a provider or model.

    Lookup order:
      1. ``adapter.provider`` dict (``model_policy_tiers[model]`` then ``policy_tier``)
      2. ``UserPrefs`` ``providers.<provider>`` (``model_policy_tiers[model]`` then ``policy_tier``)
      3. Bundled ``src/config/providers.json`` matching *provider*
    """
    adapter = (
        (getattr(orchestrator, "_adapter", None) or getattr(orchestrator, "adapter", None))
        if orchestrator is not None
        else None
    )
    prov_name = (
        provider
        or (getattr(orchestrator, "_provider_name", None) if orchestrator is not None else None)
        or (getattr(adapter, "name", None) if adapter is not None else None)
        or ""
    )
    prov_key = str(prov_name).strip().lower().replace("-", "_").replace(" ", "_")
    model_lower = (model or "").strip().lower()

    def _extract_from_cfg(cfg: Any) -> Optional[PolicyTier]:
        if not isinstance(cfg, dict):
            return None
        mpt = cfg.get("model_policy_tiers")
        if isinstance(mpt, dict) and model_lower:
            for mk, mv in mpt.items():
                if str(mk).strip().lower() == model_lower:
                    cand = str(mv).strip().lower()
                    if cand in _VALID_POLICY_TIERS:
                        return cand  # type: ignore[return-value]
        pt = cfg.get("policy_tier")
        if isinstance(pt, str):
            cand = pt.strip().lower()
            if cand in _VALID_POLICY_TIERS:
                return cand  # type: ignore[return-value]
        return None

    # 1. Adapter provider dict
    if adapter is not None:
        hit = _extract_from_cfg(getattr(adapter, "provider", None))
        if hit:
            return hit

    if not prov_key:
        return None

    # 2. UserPrefs provider override
    try:
        from src.core.user_prefs import UserPrefs

        prefs = UserPrefs.load()
        provs = prefs.data.get("providers")
        if isinstance(provs, dict):
            hit = _extract_from_cfg(provs.get(prov_key))
            if hit:
                return hit
    except Exception:
        pass

    # 3. Bundled providers.json entry
    try:
        import json
        from pathlib import Path

        cfg_path = Path(__file__).parents[3] / "config" / "providers.json"
        if cfg_path.exists():
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            entries = raw if isinstance(raw, list) else [raw]
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                ek = str(entry.get("type") or entry.get("name") or "").strip().lower().replace("-", "_").replace(" ", "_")
                if ek == prov_key:
                    hit = _extract_from_cfg(entry)
                    if hit:
                        return hit
    except Exception:
        pass

    return None


def _resolve_quality_profile_overrides(
    orchestrator: Any,
    provider: Optional[str],
    model: str,
) -> tuple[Any, Any, Any]:
    """Return trusted (model, provider, global) quality-profile overrides.

    Sources are limited to the adapter, ``UserPrefs``, and bundled provider
    config.  Workspace configuration is filtered by ``config_loader`` and is
    never consulted here.
    """
    from src.core.context.quality_profiles import normalize_quality_profile

    adapter = (
        (getattr(orchestrator, "_adapter", None) or getattr(orchestrator, "adapter", None))
        if orchestrator is not None
        else None
    )
    prov_name = (
        provider
        or (getattr(orchestrator, "_provider_name", None) if orchestrator is not None else None)
        or (getattr(adapter, "name", None) if adapter is not None else None)
        or ""
    )
    prov_key = str(prov_name).strip().lower().replace("-", "_").replace(" ", "_")
    model_lower = (model or "").strip().lower()

    def _extract(cfg: Any) -> tuple[Any, Any]:
        if not isinstance(cfg, dict):
            return None, None
        model_value = None
        mapping = cfg.get("model_quality_profiles")
        if isinstance(mapping, dict) and model_lower:
            for key, value in mapping.items():
                if str(key).strip().lower() == model_lower:
                    candidate = normalize_quality_profile(value)
                    if candidate is not None:
                        model_value = candidate
                        break
        provider_value = normalize_quality_profile(cfg.get("quality_profile"))
        return model_value, provider_value

    model_override = None
    provider_override = None
    global_override = None

    if adapter is not None:
        m, p = _extract(getattr(adapter, "provider", None))
        model_override = model_override or m
        provider_override = provider_override or p

    try:
        from src.core.user_prefs import UserPrefs

        prefs = UserPrefs.load()
        global_override = normalize_quality_profile(prefs.data.get("quality_profile"))
        provs = prefs.data.get("providers")
        if isinstance(provs, dict) and prov_key:
            m, p = _extract(provs.get(prov_key))
            model_override = model_override or m
            provider_override = provider_override or p
    except Exception:
        pass

    try:
        import json
        from pathlib import Path

        cfg_path = Path(__file__).parents[3] / "config" / "providers.json"
        if cfg_path.exists():
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            entries = raw if isinstance(raw, list) else [raw]
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                key = str(entry.get("type") or entry.get("name") or "").strip().lower().replace("-", "_").replace(" ", "_")
                if key == prov_key:
                    m, p = _extract(entry)
                    model_override = model_override or m
                    provider_override = provider_override or p
    except Exception:
        pass

    return model_override, provider_override, global_override


def resolve_runtime_policy(
    orchestrator: Any = None,
    *,
    model: Optional[str] = None,
    provider: Optional[str] = None,
    context_window: int = 0,
) -> ModelRuntimePolicy:
    """Resolve the authoritative ``ModelRuntimePolicy`` for an orchestrator or model.

    Honors explicit ``orchestrator.workflow_config`` overrides and per-provider /
    per-model ``policy_tier`` settings when present.
    """
    resolved_model = model or ""
    resolved_provider = provider or ""
    resolved_ctx = int(context_window or 0)

    if orchestrator is not None:
        if not resolved_model or not resolved_provider:
            try:
                from src.core.inference.provider_utils import resolve_provider_and_model

                _prov_name, _prov_model = resolve_provider_and_model(orchestrator)
                resolved_model = resolved_model or _prov_model or ""
                resolved_provider = resolved_provider or _prov_name or ""
            except Exception:
                resolved_model = resolved_model or getattr(orchestrator, "_model", "") or ""
        if resolved_ctx <= 0:
            adapter = getattr(orchestrator, "_adapter", None) or getattr(
                orchestrator, "adapter", None
            )
            try:
                resolved_ctx = int(getattr(adapter, "context_window", 0) or 0)
            except Exception:
                resolved_ctx = 0
    # CTX-PARITY: a live local n_ctx probe (LM Studio/llama-server) is the
    # same hard window the model will enforce.  Prefer it over tier defaults
    # when the caller or adapter has not already supplied a context window.
    # The adapter knows the server's size, the live value how much of it to use.
    if context_window <= 0:
        try:
            from src.core.inference.provider_context import get_live_context_window

            live = get_live_context_window(resolved_provider)
            resolved_ctx = min(live, resolved_ctx) if live > 0 and resolved_ctx > 0 else (live or resolved_ctx)
        except Exception:
            pass

    override_tier = _resolve_provider_policy_tier_override(
        orchestrator, provider, resolved_model
    )
    p_tier = override_tier or resolve_policy_tier(resolved_model, resolved_ctx)
    base = get_runtime_policy_for_tier(p_tier)

    explicit_profile = getattr(orchestrator, "quality_profile", None) if orchestrator else None
    model_profile, provider_profile, global_profile = _resolve_quality_profile_overrides(
        orchestrator, provider, resolved_model
    )
    quality_profile = resolve_quality_profile(
        explicit=explicit_profile,
        model_override=model_profile,
        provider_override=provider_profile,
        global_override=global_profile,
        policy_tier=p_tier,
    )
    base = replace(base, quality_profile=quality_profile)

    if resolved_ctx > 0:
        from src.core.inference.server_context import compaction_ratio

        ratio = compaction_ratio(orchestrator, base.compaction_trigger_ratio, resolved_ctx, p_tier)
        base = replace(base, context_window=resolved_ctx, compaction_trigger_ratio=ratio)

    # Honor explicit WorkflowConfig attached to orchestrator (Finding 48)
    if orchestrator is not None:
        try:
            from src.core.inference.workflow_selector import WorkflowConfig, WorkflowType

            explicit_wf = getattr(orchestrator, "workflow_config", None)
            if isinstance(explicit_wf, WorkflowConfig):
                is_single = explicit_wf.workflow_type == WorkflowType.SINGLE_LOOP
                wf_thinking = (
                    str(
                        getattr(
                            explicit_wf.thinking_mode,
                            "value",
                            explicit_wf.thinking_mode,
                        )
                    ).lower()
                    != "off"
                )
                base = replace(
                    base,
                    policy_tier="nano" if is_single else base.policy_tier,
                    toolset_name="compact-flat" if is_single else base.toolset_name,
                    tool_limit=int(explicit_wf.tool_limit),
                    turn_limit=int(explicit_wf.max_turns),
                    context_window=int(explicit_wf.context_limit),
                    use_verification=bool(explicit_wf.use_verification),
                    readonly_parallelism=False if is_single else base.readonly_parallelism,
                    max_parallel_reads=1 if is_single else base.max_parallel_reads,
                    thinking_enabled=wf_thinking,
                )
        except Exception as exc:
            logger.debug("resolve_runtime_policy: workflow_config check skipped: %s", exc)

    return with_effort(base)


def _is_tool_permitted_for_context(
    tool_name: str,
    reg: Any,
    orchestrator: Any,
    active_role: str,
) -> bool:
    """Enforce read-only, role, explore_mode, and active_agent restrictions."""
    from src.core.orchestration.role_config import (
        is_tool_allowed_for_role,
        normalize_role,
    )

    norm_role = normalize_role(active_role or "operational")
    explore_mode = bool(getattr(orchestrator, "explore_mode", False))

    perm_kind = PermissionKind.NONE
    if hasattr(reg, "get_permission_kind") and callable(reg.get_permission_kind):
        try:
            perm_kind = reg.get_permission_kind(tool_name)
        except Exception:
            return False

    if explore_mode or norm_role in _STRICT_READONLY_ROLES:
        if tool_name in _STRICT_READONLY_BLOCKED_NAMES:
            return False
        if perm_kind in (
            PermissionKind.WRITE_FILE,
            PermissionKind.EXECUTE_BASH,
            PermissionKind.GIT_WRITE,
            PermissionKind.LSP_WRITE,
            PermissionKind.MEMORY,
            PermissionKind.DELEGATE,
        ):
            return False

    if norm_role == "reviewer":
        if tool_name in _REVIEWER_BLOCKED_NAMES:
            return False
        if perm_kind in (
            PermissionKind.WRITE_FILE,
            PermissionKind.GIT_WRITE,
            PermissionKind.LSP_WRITE,
            PermissionKind.DELEGATE,
        ):
            return False

    # Enforce role_config explicit allowed/denied lists for specialized roles
    if norm_role not in ("operational", "general"):
        if not is_tool_allowed_for_role(tool_name, norm_role):
            # Allow flat read primitives (glob, grep, git_read, lsp) on read/review roles
            if not (
                norm_role in ("reviewer", "strategic")
                and tool_name in {"glob", "grep", "git_read", "git_status", "git_diff", "git_log", "lsp", "find_symbol", "read_tool_output"}
            ):
                return False

    active_agent = getattr(orchestrator, "active_agent", None)
    if active_agent is not None and hasattr(active_agent, "is_tool_permitted"):
        try:
            if not active_agent.is_tool_permitted(tool_name):
                return False
        except Exception:
            return False

    return True


def _is_git_workspace(workdir: Any) -> bool:
    """Stat-only check for a ``.git`` entry in *workdir* or any ancestor directory."""
    if not workdir:
        return True
    try:
        cursor = Path(str(workdir)).resolve()
        for parent in (cursor, *cursor.parents):
            if (parent / ".git").exists():
                return True
        return False
    except OSError:
        return True


def _is_lsp_available(workdir: Any = None) -> bool:
    """Return True when a configured LSP server binary exists for a language in *workdir*."""
    try:
        from src.core.indexing.lsp_manager import has_available_server_for_workspace

        return has_available_server_for_workspace(workdir)
    except Exception:
        return False


def _has_active_background_tasks(orchestrator: Any = None) -> bool:
    """Return True when *orchestrator* has spawned a background bash job in this session."""
    return bool(getattr(orchestrator, "_has_background_tasks", False)) if orchestrator is not None else False


def _has_evicted_tool_outputs(orchestrator: Any = None) -> bool:
    """Return True when *orchestrator*'s ``ToolOutputStore`` has at least one evicted handle.

    On lightweight test mocks without ``execute_tool`` or ``_tool_output_store``,
    returns True so unit-test schema assertions stay deterministic.
    """
    if orchestrator is None:
        return True
    store = getattr(orchestrator, "_tool_output_store", None)
    if store is not None and hasattr(store, "stats"):
        try:
            return int(store.stats().get("entries", 0)) > 0
        except Exception:
            return True
    if hasattr(orchestrator, "execute_tool"):
        return False
    return True


def _is_conditionally_active_tool(tool_name: str, orchestrator: Any) -> bool:
    """Gate situational tools (`git_read`, `lsp`, `lsp_rename`, `read_tool_output`, `ask_user`)."""
    if tool_name == "git_read":
        return _is_git_workspace(getattr(orchestrator, "working_dir", None))
    if tool_name in ("lsp", "lsp_rename"):
        # FU23-H1: the mutating rename tool rides the same availability gate as
        # the read-only dispatcher — no language server, no rename candidate.
        return _is_lsp_available(getattr(orchestrator, "working_dir", None))
    if tool_name == "read_tool_output":
        return _has_evicted_tool_outputs(orchestrator)
    if tool_name == "ask_user":
        try:
            from src.tools.tools_config import is_autonomous
            if is_autonomous():
                return False
            bus = getattr(orchestrator, "event_bus", None)
            if bus is None and not hasattr(orchestrator, "execute_tool"):
                return True
            if bus is None:
                from src.core.orchestration.event_bus import get_event_bus
                bus = get_event_bus()
            return bool(bus.has_subscribers("agent.waiting_for_user"))
        except Exception:
            return False
    return True


def resolve_effective_tool_schemas(
    orchestrator: Any,
    runtime_policy: Optional[ModelRuntimePolicy | Mapping[str, Any]] = None,
    active_role: str = "operational",
) -> List[Dict[str, Any]]:
    """Build the exact OpenAI tool schema list for one LLM turn.

    Loads the tier's flat primitive toolset YAML (``compact-flat``,
    ``standard-flat``, or ``frontier-flat``), intersects with role/explore/agent
    permissions, counts live-state extras and explicitly exposed MCP tools in
    the same effective budget, and degrades gracefully on lightweight mock
    registries used in unit tests.
    """
    if orchestrator is None:
        return []
    reg = getattr(orchestrator, "tool_registry", None)
    if reg is None:
        return []

    if isinstance(runtime_policy, ModelRuntimePolicy):
        policy_tier_str = str(runtime_policy.policy_tier)
        toolset_name = runtime_policy.toolset_name
        tool_limit = runtime_policy.tool_limit
    elif isinstance(runtime_policy, Mapping):
        policy_tier_str = str(runtime_policy.get("policy_tier") or "standard")
        toolset_name = str(runtime_policy.get("toolset_name") or "standard-flat")
        tool_limit = int(runtime_policy.get("tool_limit") or 18)
    else:
        resolved = resolve_runtime_policy(orchestrator)
        policy_tier_str = str(resolved.policy_tier)
        toolset_name = resolved.toolset_name
        tool_limit = resolved.tool_limit
    use_compact_schemas = policy_tier_str in ("nano", "compact")

    # Real ToolRegistry path: load curated flat toolset YAML and filter by permissions
    from src.tools._registry import ToolRegistry as _ToolsRegistry

    if isinstance(reg, _ToolsRegistry):
        try:
            from src.config.toolsets.loader import get_tools_for_toolset

            registered = set(reg.list())
            yaml_names = get_tools_for_toolset(toolset_name) or []
            base_names: List[str] = [
                n
                for n in yaml_names
                if n in registered
                and _is_tool_permitted_for_context(n, reg, orchestrator, active_role)
                and _is_conditionally_active_tool(n, orchestrator)
            ]

            # Model-conditional apply_patch (OpenCode pattern) for OpenAI/GPT models.
            dynamic_extras: List[str] = []
            _adp = getattr(orchestrator, "adapter", None)
            _mid = str(getattr(_adp, "default_model", "") or "").lower()
            _pf = str(_adp.provider.get("type") or "").lower() if (_adp is not None and isinstance(getattr(_adp, "provider", None), dict)) else ""
            if (
                policy_tier_str in ("standard", "frontier")
                and (_pf == "openai" or _mid.startswith(("gpt-", "o1", "o3", "o4", "codex")))
                and "apply_patch" in registered
                and "apply_patch" not in base_names
                and _is_tool_permitted_for_context("apply_patch", reg, orchestrator, active_role)
            ):
                dynamic_extras.append("apply_patch")

            if (
                "check_background_task" in registered
                and "check_background_task" not in base_names
                and _has_active_background_tasks(orchestrator)
                and _is_tool_permitted_for_context("check_background_task", reg, orchestrator, active_role)
            ):
                dynamic_extras.append("check_background_task")

            loaded_groups = getattr(orchestrator, "_loaded_tool_groups", None)
            if isinstance(loaded_groups, (set, list, tuple)) and loaded_groups:
                from src.tools.tool_group_tools import get_tools_for_group

                ordered_groups = sorted({str(g) for g in loaded_groups})
                if len(ordered_groups) > 1:
                    logger.info(
                        "Multiple tool groups unlocked (%s); exposing only %s this turn",
                        ", ".join(ordered_groups),
                        ordered_groups[0],
                    )
                for grp in ordered_groups[:1]:
                    for g_tool in get_tools_for_group(grp):
                        if (
                            g_tool in registered
                            and g_tool not in base_names
                            and g_tool not in dynamic_extras
                            and _is_tool_permitted_for_context(g_tool, reg, orchestrator, active_role)
                        ):
                            dynamic_extras.append(g_tool)

            mcp_names: List[str] = []
            if hasattr(reg, "get") and callable(reg.get):
                for n in sorted(registered):
                    if n in base_names or n in dynamic_extras:
                        continue
                    entry = reg.get(n) or {}
                    if (
                        entry.get("origin") == "mcp"
                        and is_model_visible_mcp(entry)
                        and _is_tool_permitted_for_context(n, reg, orchestrator, active_role)
                    ):
                        mcp_names.append(n)

            mcp_cap = mcp_tool_limit(policy_tier_str)
            if len(mcp_names) > mcp_cap:
                logger.info("Visible MCP tools capped at %d for %s (%d registered)", mcp_cap, policy_tier_str, len(mcp_names))
                mcp_names = mcp_names[:mcp_cap]

            # MCP entries cannot crowd the core tools out of the token budget.
            extras = [*dynamic_extras, *mcp_names]
            priority = prioritize_tool_names(base_names, dynamic_extras, remote_names=mcp_names)
            wire_order = [*base_names, *extras]
            schemas = reg.filter_by_names(wire_order).get_openai_functions(
                compact=use_compact_schemas
            )
            schemas = select_bounded_schemas(schemas, priority, policy_tier_str, tool_limit)
            from src.core.orchestration.pipeline.permissions import assert_lethal_trifecta_isolated

            assert_lethal_trifecta_isolated(
                [schema["function"]["name"] for schema in schemas],
                role=active_role,
                explore_mode=bool(getattr(orchestrator, "explore_mode", False)),
            )
            return schemas
        except Exception as exc:
            logger.warning("resolve_effective_tool_schemas: flat toolset resolution error: %s", exc)
            return []  # Never fall back to an unfiltered registry after a policy fault.

    # Fallback path (e.g. SimpleNamespace mock registries in unit tests)
    if hasattr(reg, "get_openai_functions") and callable(reg.get_openai_functions):
        try:
            schemas = list(reg.get_openai_functions() or [])
            return schemas[:effective_tool_limit(policy_tier_str, tool_limit)] if schemas else []
        except Exception:
            return []

    return []
