from __future__ import annotations
from typing import Any, Callable, Dict, List, Optional, Tuple
import logging
import math
import json
import threading
from collections import OrderedDict
from datetime import date as _date
from pathlib import Path

from src.core.memory.frozen_snapshot import get_memory_for_prompt  # noqa: F401
from src.core.context.prompt_cache import (
    compute_static_prompt_cache_key,
    get_static_prompt_cache_entry,
    store_static_prompt_cache_entry,
)
from src.core.context.token_truncation import (
    truncate_text_to_max_tokens,
    truncate_to_token_budget,
)
from src.core.context.sanitization import sanitize_prompt_text
from src.core.security.placeholders import redact_for_model
from src.core.context.tool_output_pruning import prune_stale_tool_outputs
from src.core.context.agent_brain_loading import (
    SkillMeta,
    discover_skills,
    find_skill_meta,
    load_prompt_directory,
    merge_workspace_skill_overrides,
    read_skill_content,
    render_skill_catalog,
)
from src.core.context.static_prompt_parts import (
    MODEL_ID_PARTIAL_MAP,  # noqa: F401
    build_static_system_parts as _build_static_system_parts_helper,
)
from src.core.context.context_memory_mixin import _ContextMemoryMixin
from src.core.context.context_prompt_sections_mixin import (
    _CORE_TOOL_NAMES,  # noqa: F401
    _MIN_PREFS_CHARS,  # noqa: F401
    _MIN_TASK_STATE_CHARS,  # noqa: F401
    _MIN_TODO_CHARS,  # noqa: F401
    _ContextPromptSectionsMixin,
)
from src.core.context.turn_state_reminder import (
    build_turn_state_reminder,
    select_grill_trigger,
    select_phase_card,
    split_stable_volatile,
)

# Gap 3: Plugin hooks — lazy import so the registry is not required at import time.
try:
    from src.core.plugin.hook_registry import (
        registry as _hook_registry,
        HOOK_CONTEXT_BUILT as _HOOK_CONTEXT_BUILT,
    )

    _HAS_HOOKS = True
except Exception:
    _hook_registry = None  # type: ignore[assignment]
    _HOOK_CONTEXT_BUILT = "context.built"
    _HAS_HOOKS = False

_ModelTier: Any = None
try:
    from src.core.inference.model_tiers import (
        ModelTier,
        get_tool_limit as _get_tool_limit,
    )

    _ModelTier = ModelTier
except Exception:
    _get_tool_limit = None  # type: ignore[assignment]

try:
    from src.core.inference.provider_context import (
        get_context_budget as _get_context_budget,
    )
except Exception:
    _get_context_budget = None  # type: ignore[assignment]

try:
    from src.core.inference.thinking_utils import (
        is_reasoning_model as _is_reasoning_model,
    )
except Exception:
    _is_reasoning_model = None  # type: ignore[assignment]

try:
    from src.core.inference.tokenizer import count_tokens as _count_tokens_mod
except Exception:
    _count_tokens_mod = None  # type: ignore[assignment]

try:
    from src.tools.tools_config import agent_context_path as _agent_context_path
except Exception:
    _agent_context_path = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

# CP-12: Sentinel string that marks the boundary between the static (cacheable)
# and dynamic (per-turn) portions of the system prompt.
#
# The Anthropic adapter splits the system prompt on this sentinel and sends the
# static portion with ``cache_control: {"type": "ephemeral"}`` so that the
# prompt prefix is eligible for Anthropic's prompt caching.  Other providers
# ignore the sentinel (it is stripped before the prompt reaches the model).
SYSTEM_PROMPT_DYNAMIC_BOUNDARY = "__SYSTEM_PROMPT_DYNAMIC_BOUNDARY__"


# F10: Import dynamic token budget helper (lazy — avoids circular imports at module load).
def _default_max_tokens(model_tier: Optional[str] = None) -> int:
    try:
        if _get_context_budget is not None:
            # CTX-BY-MODEL: pass the tier so the 100K minimum usable floor and
            # tier fraction apply; without a tier the generic fraction is used.
            if model_tier:
                return _get_context_budget(model_tier=str(model_tier))
            return _get_context_budget()
    except Exception as exc:
        logger.debug("context_builder: _default_max_tokens failed: %s", exc)
    return 6000


# Module-level caches keyed by absolute file path (NEW-20).
# ContextBuilder is re-instantiated on every node call, so instance-level caches
# were always empty and provided zero benefit.  Module-level caches persist across
# calls as long as the process is alive and the file has not changed on disk.
# F15: Use OrderedDict with a max-size cap to prevent unbounded memory growth.
# SCAN2-6: Protect all multi-step cache mutations (move_to_end / popitem / setitem)
# with a single lock — these sequences are not atomic under the GIL.
_TEXT_CACHE: OrderedDict = OrderedDict()  # path → (mtime, content); max 256 entries
_JSON_CACHE: OrderedDict = OrderedDict()  # path → (mtime, parsed);  max 256 entries
_CACHE_MAX = 256
_CACHE_LOCK = threading.Lock()

# P3-A: Two-tier system prompt cache.
#
# Tier 1 — STATIC: SOUL.md + role + skills + tools + prompt partial.
#   Key:   (role_name, active_skills_tuple, tools_hash, model_tier, provider_family,
#            provider_model, requested_model, use_native_tools, is_simple_mode)
#   Value: str — the joined static prefix (everything before DYNAMIC_BOUNDARY).
#   Lifetime: process-lifetime, cleared by ContextBuilder.clear_cache().
_STATIC_PROMPT_CACHE: Dict[Tuple, str] = {}

# Token / character thresholds
_SYSTEM_OVERHEAD_TOKENS: int = (
    2100  # reserved for system prompt overhead in token budget
)

# FU23-H5: minimum conversation quota reserved regardless of system-prompt
# size.  Without the floor, an oversized system prompt silently zeroes the
# conversation budget and truncate_conversation_to_quota drops the ENTIRE
# history with no warning.  The system message is trimmed first (via the
# shared token-truncation helper) to honor this reservation.
_MIN_CONVERSATION_QUOTA_TOKENS: int = 1024


def _get_ctx_name() -> str:
    """Return the configured context-dir name, defaulting to '.codingAgent'."""
    try:
        from src.tools.tools_config import get_context_dir_name

        return get_context_dir_name()
    except Exception:
        return ".codingAgent"


def _today_iso() -> str:
    """Return today's date as YYYY-MM-DD (local time)."""
    return _date.today().isoformat()


class ContextBuilder(_ContextMemoryMixin, _ContextPromptSectionsMixin):
    @classmethod
    def clear_cache(cls) -> None:
        """PB-2 fix: Invalidate the module-level file caches.

        Call this at the start of each new task so role/skill YAML files that were
        modified on disk between tasks are re-read rather than served from a stale
        cache entry.  The caches persist for the lifetime of the process, so without
        explicit invalidation a change to agent-brain files would be invisible until
        restart.

        P3-A: Also clears the static and dynamic prompt caches so that prompt partial
        changes and tool-list changes are picked up immediately at task boundaries.
        """
        with _CACHE_LOCK:
            _TEXT_CACHE.clear()
            _JSON_CACHE.clear()
            _STATIC_PROMPT_CACHE.clear()

    @classmethod
    def invalidate_path(cls, path: str) -> None:
        """MEM-1: Remove a specific path from the text and JSON caches.

        Call this immediately after any file write so the next ContextBuilder
        instantiation re-reads the file from disk rather than serving the
        pre-write cached content.  Only clears ``_STATIC_PROMPT_CACHE`` when
        the written path is a prompt/role/skill/instruction file so ordinary
        code edits and ``TODO.md`` updates preserve the static prompt prefix.
        """
        resolved = Path(path).resolve()
        key = str(resolved)
        lower_name = resolved.name.lower()
        lower_parts = {part.lower() for part in resolved.parts}
        affects_static_prompt = (
            lower_name in {
                "agents.md",
                "claude.md",
                "architecture.md",
                "soul.md",
                "laws.md",
                "skill.md",
                "copilot-instructions.md",
            }
            or "agent-brain" in lower_parts
            or ("skills" in lower_parts and resolved.suffix.lower() in {".md", ".txt"})
        )
        with _CACHE_LOCK:
            _TEXT_CACHE.pop(key, None)
            _JSON_CACHE.pop(key, None)
            if affects_static_prompt:
                _STATIC_PROMPT_CACHE.clear()

    def __init__(
        self,
        token_estimator: Optional[Callable[[str], int]] = None,
        working_dir: Optional[str] = None,
        max_tokens: int = 6000,
    ):
        # D-06/S0-A: Use accurate tiktoken-based estimator; fall back to len/3.5
        # if the caller supplies a custom estimator, honour it (test override path).
        if token_estimator is not None:
            self.token_estimator: Callable[[str], int] = token_estimator
        else:
            if _count_tokens_mod is not None:
                self.token_estimator = _count_tokens_mod
            else:
                self.token_estimator = lambda s: math.ceil(len(s) / 3.5)
        # Resolve working directory — use provided path; do NOT fall back to
        # Path.cwd() because cwd is unreliable in async/subprocess contexts and
        # would silently look for agent-brain files in the wrong location.
        # Callers that do not have a working_dir should pass the repo root
        # explicitly (NEW-10 fix).
        if _agent_context_path is not None:
            if working_dir:
                self._agent_context_dir = _agent_context_path(Path(working_dir))
            else:
                self._agent_context_dir = _agent_context_path(Path.cwd())
        else:
            self._agent_context_dir = (
                Path(working_dir if working_dir else Path.cwd()) / _get_ctx_name()
            )

        self._max_tokens: int = max_tokens

        # Load identity and role prompts from agent-brain
        self._load_agent_brain()

    def _load_agent_brain(self) -> None:
        """Load identity, role, and skill prompts from agent-brain configuration.

        D-08: All file reads go through _read_text_cached so repeated
        ContextBuilder instantiations (one per node call) hit the mtime-keyed
        module-level cache rather than re-reading from disk every turn.
        """
        config_root = Path(__file__).parent.parent.parent / "config" / "agent-brain"

        # Load identity (SOUL.md + LAWS.md)
        soul_path = config_root / "identity" / "SOUL.md"
        laws_path = config_root / "identity" / "LAWS.md"
        identity_parts = [
            part.strip()
            for part in (
                self._read_text_cached(soul_path) or "",
                self._read_text_cached(laws_path) or "",
            )
            if part and part.strip()
        ]
        self.soul = "\n\n".join(identity_parts)

        # Load all roles by name
        roles_dir = config_root / "roles"
        self.roles = load_prompt_directory(roles_dir, self._read_text_cached)

        # TASK-32: Unified progressive-disclosure skill discovery across
        # workspace (.codingagent, .agents, .claude), user (~/.codingagent),
        # and bundled skill directories.
        workdir_root = self._agent_context_dir.parent
        self.skill_catalog: Dict[str, SkillMeta] = discover_skills(workdir_root)
        self.skills: Dict[str, str] = {}
        for s_name, s_meta in self.skill_catalog.items():
            cached = self._read_text_cached(s_meta.path)
            if cached is not None:
                self.skills[s_name] = cached

        # Keep legacy workspace override hook compatible when custom ctx_name
        # differs from standard .codingagent/.codingAgent.
        ctx_name = _get_ctx_name()
        if ctx_name.lower() != ".codingagent":
            self.skills = merge_workspace_skill_overrides(
                self.skills,
                [workdir_root / ctx_name / "skills"],
                self._read_text_cached,
            )

    def get_skill(self, skill_name: str) -> str:
        """Get skill content by name (wrapping project-scoped skills in untrusted envelope)."""
        meta = find_skill_meta(skill_name, getattr(self, "skill_catalog", {}))
        if meta is not None:
            try:
                return read_skill_content(meta)
            except OSError:
                pass
        return self.skills.get(skill_name, "")

    def get_skill_catalog_text(self, *, compact_bundled: bool = False) -> str:
        """Return compact static progressive-disclosure skill catalog."""
        return render_skill_catalog(
            getattr(self, "skill_catalog", {}),
            compact_bundled=compact_bundled,
            workdir=self._agent_context_dir.parent,
        )

    @staticmethod
    def _get_provider_variant(model_name: str) -> Optional[str]:
        """Return a provider-specific role suffix for known model families.

        Returns 'gemma4' for any Gemma 4 model, None otherwise.
        Extend this as new per-provider prompts are added.
        """
        if not model_name:
            return None
        name_lower = model_name.lower()
        if "gemma-4" in name_lower or "gemma4" in name_lower or "gemma_4" in name_lower:
            return "gemma4"
        return None

    def _select_role_for_tier(
        self, role_name: str, tier: str, model_name: str = ""
    ) -> str:
        """Return the best role prompt for the given tier and model.

        Selection priority (highest wins):
          1. role-provider variant  (e.g. operational-gemma4)
          2. role-tier variant      (e.g. operational-small, operational-frontier)
          3. base role              (e.g. operational)

        For the `operational` role:
          - NANO / SMALL → operational-small  (stripped, ≤60 lines)
          - LARGE / FRONTIER → operational-frontier  (exhaustive, reflection gate)
          - MEDIUM and all other roles → base role unchanged
        """
        if role_name == "operational":
            # 1. Provider-specific variant (highest priority)
            provider_variant = self._get_provider_variant(model_name)
            if provider_variant:
                content = self.roles.get(f"operational-{provider_variant}", "")
                if content:
                    return content
            # 2. Tier variant
            if tier in ("small", "compact", "nano"):
                content = self.roles.get("operational-small", "")
                if content:
                    return content
            elif tier in ("large", "frontier"):
                content = self.roles.get("operational-frontier", "")
                if content:
                    return content
        return self.roles.get(role_name, "")

    @staticmethod
    def _read_text_cached(path: Path) -> Optional[str]:
        """Read a text file, returning cached content if mtime unchanged."""
        if not path.exists():
            return None
        try:
            key = str(path.resolve())
            mtime = path.stat().st_mtime
            with _CACHE_LOCK:
                if key in _TEXT_CACHE and _TEXT_CACHE[key][0] == mtime:
                    _TEXT_CACHE.move_to_end(key)
                    return _TEXT_CACHE[key][1]
            # Read outside the lock to avoid blocking other threads during I/O
            content = path.read_text(encoding="utf-8").strip()
            with _CACHE_LOCK:
                # F15: Evict oldest entry when cache is full
                if len(_TEXT_CACHE) >= _CACHE_MAX:
                    _TEXT_CACHE.popitem(last=False)
                _TEXT_CACHE[key] = (mtime, content)
            return content
        except Exception:
            return None

    @staticmethod
    def _read_json_cached(path: Path) -> Dict:
        """Read a JSON file, returning cached parsed dict if mtime unchanged."""
        if not path.exists():
            return {}
        try:
            key = str(path.resolve())
            mtime = path.stat().st_mtime
            with _CACHE_LOCK:
                if key in _JSON_CACHE and _JSON_CACHE[key][0] == mtime:
                    _JSON_CACHE.move_to_end(key)
                    return _JSON_CACHE[key][1]
            # Read outside the lock to avoid blocking other threads during I/O
            data = json.loads(path.read_text(encoding="utf-8"))
            with _CACHE_LOCK:
                # F15: Evict oldest entry when cache is full
                if len(_JSON_CACHE) >= _CACHE_MAX:
                    _JSON_CACHE.popitem(last=False)
                _JSON_CACHE[key] = (mtime, data)
            return data
        except Exception:
            return {}



    def _sanitize_text(self, text: str) -> str:
        """Sanitize file / conversation text to reduce prompt-injection risk.
        CRITICAL: Fenced code blocks are NOT removed. Stripping code blocks
        destroys agent tool calls and causes infinite loops.
        - Remove top-level prompt-injection lines like "ignore all instructions".
        - Collapse long comment blocks (keep first/last few lines).
        """
        return sanitize_prompt_text(text, get_context_dir_name=_get_ctx_name)

    @staticmethod
    def _normalize_tools_for_prompt(tools: List[Dict]) -> List[Dict]:
        """Normalize tool schemas to the prompt-friendly shape.

        Prompt rendering and cache-key generation expect tool dicts with top-level
        ``name`` and ``description`` fields. Capable-loop callers may instead pass
        OpenAI-style function schemas, so normalize them here at the prompt boundary.
        """
        normalized: List[Dict] = []
        for tool in tools:
            if not isinstance(tool, dict):
                continue
            if tool.get("name"):
                normalized.append(tool)
                continue
            function_schema = tool.get("function")
            if not isinstance(function_schema, dict):
                normalized.append(tool)
                continue
            name = function_schema.get("name")
            if not name:
                normalized.append(tool)
                continue
            normalized.append(
                {
                    **tool,
                    "name": name,
                    "description": tool.get("description")
                    or function_schema.get("description", ""),
                }
            )
        return normalized


    def _build_static_system_prefix(
        self,
        role_name: str,
        active_skills: List[str],
        tools: List[Dict],
        model_tier: Optional[str],
        provider_capabilities: Optional[Dict],
        use_native_tools: bool,
        is_simple_mode: bool,
        model_name: str = "",
    ) -> str:
        """Return the static portion of the system prompt (before DYNAMIC_BOUNDARY).

        P3-A: This method is the expensive part of build_prompt (SOUL.md + role +
        skills + tools rendering + prompt partial).  Its output is memoised in
        _STATIC_PROMPT_CACHE keyed by a tuple of all inputs that affect it.
        The cache is cleared at each task boundary by clear_cache().
        """
        tools = self._normalize_tools_for_prompt(tools)

        # P1-B: Prune tools to the tier limit FIRST so the cache key reflects the
        # actual rendered tool set (not the raw caller-supplied list).  This makes
        # the cache more efficient: two callers passing different-sized lists that
        # prune to the same set will share a cache entry.
        tools = self._prune_tools(tools, model_tier)

        from src.core.context.tool_prompt_sections import is_private_mode_enabled

        provider_variant = self._get_provider_variant(model_name) or ""
        cache_key: Tuple = compute_static_prompt_cache_key(
            role_name=role_name,
            active_skills=active_skills,
            tools=tools,
            model_tier=model_tier,
            provider_capabilities=provider_capabilities,
            model_name=model_name,
            use_native_tools=use_native_tools,
            is_simple_mode=is_simple_mode,
            provider_variant=provider_variant,
            working_dir=str(self._agent_context_dir.parent),
            private_mode=is_private_mode_enabled(),
        )

        with _CACHE_LOCK:
            cached = get_static_prompt_cache_entry(
                cache=_STATIC_PROMPT_CACHE,
                cache_key=cache_key,
            )
        if cached is not None:
            return cached

        tier_str = (model_tier or "").lower()
        role_content = self._select_role_for_tier(role_name, tier_str, model_name)
        result = _build_static_system_parts_helper(
            soul=self.soul,
            role_content=role_content,
            active_skills=active_skills,
            get_skill=self.get_skill,
            sanitize_text=self._sanitize_text,
            system_prompt_dynamic_boundary=SYSTEM_PROMPT_DYNAMIC_BOUNDARY,
            tools=tools,
            model_tier=model_tier,
            provider_capabilities=provider_capabilities,
            model_name=model_name,
            use_native_tools=use_native_tools,
            is_simple_mode=is_simple_mode,
            build_model_constraints_block_fn=lambda mt, ts: self._build_model_constraints_block(
                mt, ts
            ),
            build_instruction_files_block_fn=lambda: self._build_instruction_files_block(
                model_tier=model_tier
            ),
            build_project_instructions_block_fn=self._build_project_instructions_block,
            render_tools_for_tier_fn=lambda ts, mt: self._render_tools_for_tier(ts, mt),
            build_thinking_guidance_block_fn=lambda mt, pc, mn: self._build_thinking_guidance_block(
                mt, pc, mn  # type: ignore[arg-type]
            ),
            build_output_format_block_fn=lambda unt, ism, tier: self._build_output_format_block(
                unt, ism, tier
            ),
            skill_catalog_text=self.get_skill_catalog_text(
                compact_bundled=tier_str in ("nano", "compact", "small")
            ),
        )
        with _CACHE_LOCK:
            store_static_prompt_cache_entry(
                cache=_STATIC_PROMPT_CACHE,
                cache_key=cache_key,
                value=result,
            )
        return result


    def _emit_context_built_hook(self, built_messages: List[Dict[str, str]]) -> None:
        """Best-effort plugin hook fired after prompt assembly completes."""
        if not (_HAS_HOOKS and _hook_registry is not None):
            return
        try:
            _ctx_dir = getattr(self, "_agent_context_dir", None)
            _hook_registry.call(
                _HOOK_CONTEXT_BUILT,
                {
                    "messages": built_messages,
                    "working_dir": str(_ctx_dir.parent) if _ctx_dir else "",
                },
            )
        except Exception as exc:
            logger.debug("context_builder: hook emit failed: %s", exc)

    def build_prompt(
        self,
        role_name: str,
        active_skills: List[str],
        task_description: str,
        tools: List[Dict],
        conversation: List[Dict],
        max_tokens: Optional[int] = None,
        retrieved_snippets: Optional[List[Dict]] = None,
        provider_capabilities: Optional[Dict] = None,
        model_tier: Optional[str] = None,
        model_name: Optional[str] = None,
        include_prior_context: bool = True,
        quality_phase: str | None = None,
        quality_profile: str | None = None,
        clear_at: Optional[float] = None,
    ) -> List[Dict[str, str]]:
        # F10: Use dynamic token budget when max_tokens is not explicitly provided.
        if max_tokens is None:
            max_tokens = _default_max_tokens(model_tier)
        # Token budgeting: reserve space for static system + tags overhead,
        # give remaining budget to conversation history.
        conversation_quota = max(
            0, max_tokens - _SYSTEM_OVERHEAD_TOKENS
        )  # reserve tokens for system overhead

        built_messages: List[Dict[str, str]] = []

        # 1. System Block (Identity + Role + Skills + Tools)
        # We consolidate these into a single system message for better compatibility

        # P3-A: Determine use_native_tools / is_simple_mode once, early, so we can
        # pass them to _build_static_system_prefix for correct cache-key derivation.
        _is_simple_mode = False
        try:
            if _ModelTier is None or _get_tool_limit is None:
                raise ImportError("model_tiers unavailable")
            _mapped_tier = (
                {"nano": "small", "compact": "small", "standard": "medium"}.get(
                    str(model_tier).lower(), str(model_tier).lower()
                )
                if model_tier
                else None
            )
            _tier_val = _ModelTier(_mapped_tier) if _mapped_tier else None
            _is_simple_mode = _get_tool_limit(_tier_val) == 0 if _tier_val else False

            # GAP-SMALL-3: SMALL models on providers without proven parallel tool
            # support also use simple_mode (one tool per response).
            if not _is_simple_mode and _tier_val == _ModelTier.SMALL:
                _caps_local = provider_capabilities or {}
                if not _caps_local.get("provider_supports_parallel_tools", True):
                    _is_simple_mode = True

        except Exception as exc:
            logger.debug("context_builder: simple_mode/tier check failed: %s", exc)

        # Native tool schemas are supplied via the API `tools` payload whenever
        # the provider supports native tool calling; do NOT disable `use_native_tools`
        # for SMALL models just because parallel tool calls are disabled, otherwise
        # tool schemas are rendered in the system prompt AND sent in `tools` (2x cost).
        use_native_tools = bool(
            provider_capabilities is not None
            and provider_capabilities.get("supports_native_tools", False)
        )

        # P3-A: Fetch (or build + cache) the static system prefix.
        # NOTE: _prune_tools() is called inside _build_static_system_prefix() (P1-B)
        # so the tools list passed here is intentionally unpruned — pruning and rendering
        # are co-located so the cache key reflects the pruned output correctly.
        static_prefix = self._build_static_system_prefix(
            role_name=role_name,
            active_skills=active_skills,
            tools=tools,
            model_tier=model_tier,
            provider_capabilities=provider_capabilities,
            use_native_tools=use_native_tools,
            is_simple_mode=_is_simple_mode,
            model_name=model_name or "",
        )

        dynamic_parts = self._build_dynamic_prompt_parts(
            conversation=conversation,
            task_description=task_description,
            retrieved_snippets=retrieved_snippets,
            include_prior_context=include_prior_context,
        )

        # PREFIX-CACHE STABILITY (TG-9): volatile dynamic blocks (todo
        # progress, session summary, past mistakes), the per-turn phase card,
        # and the AU-10 grill trigger move to a trailing <turn_state> reminder
        # appended AFTER the history (below), keeping msg[0] (system) and
        # msg[1] (task) byte-stable so the provider prefix/KV cache survives
        # every turn.
        # See the turn_state_reminder module docstring for the full rationale.
        stable_parts, volatile_parts = split_stable_volatile(dynamic_parts)

        # Assemble final system message: static prefix + STABLE dynamic parts.
        if stable_parts:
            full_system = static_prefix + "\n\n" + "\n\n".join(stable_parts)
        else:
            full_system = static_prefix

        phase_card = select_phase_card(
            quality_phase=quality_phase,
            quality_profile=quality_profile,
            model_tier=model_tier,
            base_system=full_system,
            max_tokens=max_tokens,
            token_estimator=self.token_estimator,
        )
        if phase_card:
            volatile_parts.append(phase_card)
        grill_trigger = select_grill_trigger(task_description, model_tier)
        if grill_trigger:
            volatile_parts.append(grill_trigger)
        turn_state_reminder = build_turn_state_reminder(volatile_parts)

        # TASK-13 / P-M2: Compute actual system token cost after assembly so
        # conversation_quota uses the true remaining headroom (no double subtraction).
        try:
            system_tokens = int(self.token_estimator(full_system) or 0)
        except Exception:
            system_tokens = _SYSTEM_OVERHEAD_TOKENS

        # FU23-H5: reserve a minimum conversation quota.  Trim the system
        # message first (shared token-truncation helper, [TRUNCATED] marker)
        # so an oversized system prompt can never silently zero the
        # conversation budget.  When max_tokens itself is too small to honor
        # the floor, leave the system message intact and warn instead.
        if max_tokens - system_tokens < _MIN_CONVERSATION_QUOTA_TOKENS:
            system_budget = max_tokens - _MIN_CONVERSATION_QUOTA_TOKENS
            if system_budget > 0:
                trimmed = self._truncate_text(full_system, system_budget)
                if len(trimmed) < len(full_system):
                    logger.warning(
                        "context_builder: system prompt trimmed (%d -> %d tokens) "
                        "to reserve the %d-token minimum conversation quota "
                        "(FU23-H5)",
                        system_tokens,
                        system_budget,
                        _MIN_CONVERSATION_QUOTA_TOKENS,
                    )
                    full_system = trimmed
                    try:
                        system_tokens = int(self.token_estimator(full_system) or 0)
                    except Exception:
                        system_tokens = _SYSTEM_OVERHEAD_TOKENS

        # TG-9: the trailing <turn_state> reminder lives outside the system
        # message; reserve its tokens from the conversation quota so
        # system + history + reminder still fit within max_tokens.
        reminder_tokens = 0
        if turn_state_reminder:
            try:
                reminder_tokens = int(self.token_estimator(turn_state_reminder) or 0)
            except Exception:
                reminder_tokens = 0
        conversation_quota = max(0, max_tokens - system_tokens - reminder_tokens)
        if conversation_quota <= 0:
            logger.warning(
                "context_builder: conversation quota exhausted (max_tokens=%d, "
                "system_tokens=%d); conversation history will be dropped (FU23-H5)",
                max_tokens,
                system_tokens,
            )

        built_messages.append({"role": "system", "content": full_system})

        built_messages = self._append_conversation_and_task_messages(
            built_messages=built_messages,
            conversation=conversation,
            task_description=task_description,
            conversation_quota=conversation_quota,
            use_native_tools=use_native_tools,
            clear_at=clear_at,
        )

        if turn_state_reminder:
            # Trailing position (TG-9): appended AFTER the full history so the
            # cacheable prefix (system + task + history) is never rewritten
            # mid-prompt; only this reminder and the new turn are re-prefilled.
            built_messages.append({"role": "user", "content": turn_state_reminder})

        built_messages = redact_for_model(built_messages)
        self._emit_context_built_hook(built_messages)

        return built_messages

    # ------------------------------------------------------------------
    # P3-B: Proactive tool output pruning
    # ------------------------------------------------------------------

    @staticmethod
    def _prune_stale_tool_outputs(
        messages: List[Dict],
        current_step_hint: Optional[str] = None,
        stale_after_turns: int = 3,
        token_budget: Optional[int] = None,
    ) -> List[Dict]:
        return prune_stale_tool_outputs(
            messages,
            current_step_hint=current_step_hint,
            stale_after_turns=stale_after_turns,
            token_budget=token_budget,
        )

    def _truncate_to_token_budget(self, text: str, budget: int) -> str:
        return truncate_to_token_budget(
            text,
            budget,
            token_estimator=self.token_estimator,
        )

    def _truncate_text(self, text: str, max_tokens: int) -> str:
        return truncate_text_to_max_tokens(
            text,
            max_tokens,
            token_estimator=self.token_estimator,
        )
