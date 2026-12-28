"""Prompt section assembly helpers mixin for ContextBuilder.

Extracted from ``src/core/context/context_builder.py`` (TASK-43).
"""

from __future__ import annotations

import logging
from datetime import date as _date
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from src.core.context.message_assembly import (
    append_task_message,
    sanitize_conversation_messages,
    truncate_conversation_to_quota,
)
from src.core.context.prompt_blocks import (
    build_repository_intelligence_block,
    build_session_context_blocks,
    build_task_prompt_content,
)
from src.core.context.token_truncation import shorten_task
from src.core.context.static_prompt_parts import (
    MODEL_ID_PARTIAL_MAP,
    build_instruction_files_block as _build_instruction_files_block_helper,
    build_model_constraints_block as _build_model_constraints_block_helper,
    build_output_format_block as _build_output_format_block_helper,
    build_project_instructions_block as _build_project_instructions_block_helper,
    build_thinking_guidance_block as _build_thinking_guidance_block_helper,
    load_prompt_partial as _load_prompt_partial_helper,
    prune_tools as _prune_tools_helper,
    render_tools_for_tier as _render_tools_for_tier_helper,
    select_prompt_partial as _select_prompt_partial_helper,
)

_ModelTier: Any = None
try:
    from src.core.inference.model_tiers import (
        ModelTier,
        get_plan_step_limit as _get_plan_step_limit,
        get_tool_limit as _get_tool_limit,
    )

    _ModelTier = ModelTier
except Exception:
    _get_tool_limit = None  # type: ignore[assignment]
    _get_plan_step_limit = None  # type: ignore[assignment]

try:
    from src.core.context.instruction_files import (
        discover_instruction_files as _discover_instruction_files,
        render_instruction_files as _render_instruction_files,
    )
except Exception:
    _discover_instruction_files = None  # type: ignore[assignment]
    _render_instruction_files = None  # type: ignore[assignment]

try:
    from src.core.orchestration.instruction_loader import (
        load_project_instructions as _load_project_instructions,
    )
except Exception:
    _load_project_instructions = None  # type: ignore[assignment]

try:
    from src.core.inference.provider_context import (
        get_context_budget as _get_context_budget,
    )
except Exception:
    _get_context_budget = None  # type: ignore[assignment]

# CTX-PARITY: only run stale tool-output pruning when the conversation is
# consuming a meaningful share of the quota.  Below this pressure threshold the
# truncation pass is sufficient and preserving raw tool output is more useful.
_PRUNE_PRESSURE_THRESHOLD = 0.5

try:
    from src.core.inference.thinking_utils import (
        is_reasoning_model as _is_reasoning_model,
    )
except Exception:
    _is_reasoning_model = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

_CORE_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "read_file",
        "write_file",
        "edit_file",
        "edit_file_atomic",
        "edit_by_line_range",
        "bash",
        "bash_readonly",
        "grep",
        "glob",
        "search_code",
        "list_directory",
    }
)
_MIN_TASK_STATE_CHARS: int = 60
_MIN_TODO_CHARS: int = 20
_MIN_PREFS_CHARS: int = 10


def _today_iso() -> str:
    """Return today's date as YYYY-MM-DD (local time)."""
    return _date.today().isoformat()


class _ContextPromptSectionsMixin:
    """Provides prompt partial selection, tool rendering, and dynamic/message section assembly."""

    _agent_context_dir: Path
    working_dir: Path
    token_estimator: Callable[[str], int]

    def _read_text_cached(self, path: Path) -> Optional[str]:  # pragma: no cover
        raise NotImplementedError

    def _sanitize_text(self, text: str) -> str:  # pragma: no cover
        raise NotImplementedError

    def _truncate_text(self, text: str, max_tokens: int) -> str:  # pragma: no cover
        raise NotImplementedError

    def _truncate_to_token_budget(self, text: str, max_tokens: int) -> str:  # pragma: no cover
        raise NotImplementedError

    def _get_task_state_content(self) -> Optional[str]:  # pragma: no cover
        raise NotImplementedError

    def _get_todo_content(self) -> Optional[str]:  # pragma: no cover
        raise NotImplementedError

    def _get_preferences_content(self) -> Optional[str]:  # pragma: no cover
        raise NotImplementedError

    def _get_past_mistakes(self, task_description: str, limit: int = 4) -> Optional[str]:  # pragma: no cover
        raise NotImplementedError

    def _get_summary_cache(self) -> Dict[str, Any]:  # pragma: no cover
        raise NotImplementedError

    @staticmethod
    def _get_provider_variant(model_name: str) -> Optional[str]:  # pragma: no cover
        raise NotImplementedError

    def _prune_stale_tool_outputs(
        self,
        conversation: List[Dict],
        current_step_hint: Optional[str] = None,
        stale_after_turns: int = 3,
        token_budget: Optional[int] = None,
    ) -> List[Dict]:  # pragma: no cover
        raise NotImplementedError

    def inject_prior_session_memories(self, task: str, limit: int = 3) -> str:  # pragma: no cover
        raise NotImplementedError

    # ------------------------------------------------------------------
    # S1-B / S1-C helpers
    # ------------------------------------------------------------------

    _TEMPLATES_DIR: Path = Path(__file__).parent.parent / "prompts" / "templates"

    def _load_prompt_partial(self, filename: str) -> str:
        """Return the content of a prompt partial from the templates directory.

        S1-B: Used to inject provider/tier-specific guidance into the system prompt.
        Returns empty string when the file does not exist (silent no-op).
        """
        return _load_prompt_partial_helper(
            filename,
            self._TEMPLATES_DIR,
            self._read_text_cached,
        )

    # GAP-FRONTIER-1: model-ID → partial file mapping (checked before provider family).
    # Keys are regex patterns matched against the active model ID string.
    _MODEL_ID_PARTIAL_MAP: List[Tuple[str, str]] = MODEL_ID_PARTIAL_MAP

    def _select_prompt_partial(
        self,
        model_tier: Optional[str],
        provider_capabilities: Optional[Dict],
        is_reasoning: bool = False,
    ) -> str:
        """S1-B + GAP-FRONTIER-1: Choose the right prompt partial for the active model.

        Selection priority:
        1. Reasoning model (o1/o3/o4/qwen3/deepseek-r1) → beast.txt (unchanged)
        2. Model ID match → model-specific partial (GAP-FRONTIER-1)
        3. Provider family: anthropic → anthropic.txt
        4. Provider family: gemini   → gemini.txt
        5. Provider family: openai / openrouter → openai.txt
        6. Tier: NANO/SMALL → local-small.md, MEDIUM → local-medium.md
        7. Default → default.txt
        """
        return _select_prompt_partial_helper(
            model_tier=model_tier,
            provider_capabilities=provider_capabilities,
            is_reasoning=is_reasoning,
            load_partial=self._load_prompt_partial,
            model_id_partial_map=self._MODEL_ID_PARTIAL_MAP,
        )

    @staticmethod
    def _prune_tools(tools: List[Dict], model_tier: Optional[str]) -> List[Dict]:
        """S1-C: Limit the tool list based on model tier.

        Core tools (read/write/edit/bash/grep/glob/search) are always kept first.
        Non-core tools are appended up to the tier limit, then dropped from the tail.
        """
        return _prune_tools_helper(
            tools=tools,
            model_tier=model_tier,
            model_tier_enum=_ModelTier,
            get_tool_limit=_get_tool_limit,
            core_tool_names=tuple(_CORE_TOOL_NAMES),
        )

    def _render_tools_for_tier(
        self, tools: List[Dict], model_tier: Optional[str]
    ) -> str:
        """S8-A: Render tools list with verbosity appropriate to the model tier.

        NANO/SMALL: name + first-sentence description only (minimal tokens).
        MEDIUM+:    full description (unchanged behaviour).
        """
        return _render_tools_for_tier_helper(
            tools=tools,
            model_tier=model_tier,
            sanitize_text=self._sanitize_text,
            model_tier_enum=_ModelTier,
        )

    def _build_model_constraints_block(
        self, model_tier: Optional[str], tools: Any
    ) -> str:
        """Return the <model_constraints> block for NANO/SMALL tiers, or ''."""
        return _build_model_constraints_block_helper(
            model_tier=model_tier,
            tools=tools,
            model_tier_enum=_ModelTier,
            get_plan_step_limit=_get_plan_step_limit,
            get_context_budget=_get_context_budget,
        )

    def _build_instruction_files_block(self, model_tier: Optional[str] = None) -> str:
        """Return <project_instructions> block from ancestor .md files, or ''."""
        return _build_instruction_files_block_helper(
            workdir=self._agent_context_dir.parent,
            discover_instruction_files=_discover_instruction_files,  # type: ignore[arg-type]
            render_instruction_files=_render_instruction_files,  # type: ignore[arg-type]
            model_tier=model_tier,
        )

    def _build_project_instructions_block(self) -> str:
        """Return <project_config_instructions> block, skipping duplicate AGENTS.md loading.

        ``_build_instruction_files_block`` is the canonical, nonce-fenced loader for
        ``AGENTS.md`` / ``CLAUDE.md`` / ``ARCHITECTURE.md``. Only fall back to
        ``instruction_loader.load_project_instructions`` when ``instruction_files``
        discovery is unavailable so ``AGENTS.md`` is never injected twice.
        """
        if _discover_instruction_files is not None and _render_instruction_files is not None:
            return ""
        return _build_project_instructions_block_helper(
            workdir=self._agent_context_dir.parent,
            load_project_instructions=_load_project_instructions,
        )

    def _build_output_format_block(
        self, use_native_tools: bool, is_simple_mode: bool, tier_str: str
    ) -> str:
        """Return the <output_format> block appropriate to the model tier."""
        return _build_output_format_block_helper(
            use_native_tools=use_native_tools,
            is_simple_mode=is_simple_mode,
            tier_str=tier_str,
        )

    def _build_thinking_guidance_block(
        self,
        model_tier: Optional[str],
        provider_capabilities: Optional[Dict],
        model_name: str,
    ) -> str:
        """Return the <model_guidance> block for reasoning models, or ''."""
        return _build_thinking_guidance_block_helper(
            model_tier=model_tier,
            provider_capabilities=provider_capabilities,
            is_reasoning_model_fn=_is_reasoning_model,
            select_prompt_partial_fn=lambda mt, pc, ir: self._select_prompt_partial(
                mt, pc, ir  # type: ignore[arg-type]
            ),
            model_name=model_name,
        )

    def _prepare_repository_context_block(
        self,
        *,
        retrieved_snippets: Optional[List[Dict]],
    ) -> Tuple[Optional[List[Dict]], str]:
        """Return retrieved snippets and the rendered repository intelligence block."""
        if not retrieved_snippets:
            return retrieved_snippets, ""

        try:
            summary_cache = self._get_summary_cache()
            repo_block = build_repository_intelligence_block(
                retrieved_snippets=retrieved_snippets,
                summary_cache=summary_cache,
                sanitize_text=self._sanitize_text,
            )
            return retrieved_snippets, repo_block or ""
        except Exception as exc:
            logger.debug("context_builder: repository context block failed: %s", exc)
            return retrieved_snippets, ""

    def _build_dynamic_prompt_parts(
        self,
        *,
        conversation: List[Dict],
        task_description: str,
        retrieved_snippets: Optional[List[Dict]],
        include_prior_context: bool,
    ) -> List[str]:
        """Assemble the dynamic, per-turn sections appended after the static prefix."""
        safe_task_description = self._sanitize_text(task_description)
        dynamic_parts: List[str] = []

        dynamic_parts.extend(
            build_session_context_blocks(
                conversation=conversation,
                task_description=safe_task_description,
                get_task_state_content=self._get_task_state_content,
                get_todo_content=self._get_todo_content,
                get_preferences_content=self._get_preferences_content,
                get_past_mistakes=self._get_past_mistakes,
                min_task_state_chars=_MIN_TASK_STATE_CHARS,
                min_todo_chars=_MIN_TODO_CHARS,
                min_prefs_chars=_MIN_PREFS_CHARS,
            )
        )

        if include_prior_context:
            try:
                prior_context_block = self.inject_prior_session_memories(
                    task=task_description,
                    limit=3,
                )
                if prior_context_block:
                    dynamic_parts.insert(0, prior_context_block)
            except Exception as exc:
                logger.debug("context_builder: prior session memory injection failed: %s", exc)

        _, repo_block = self._prepare_repository_context_block(
            retrieved_snippets=retrieved_snippets,
        )
        if repo_block:
            dynamic_parts.append(repo_block)

        # CP-10: LSP context injection — append workspace symbol context when
        # the feature is enabled (config: lsp_context.enabled or env var
        # CODINGAGENT_LSP_CONTEXT=1).  Returns an empty string when disabled
        # or when the symbol index is absent, so this is always a no-op by
        # default and never blocks prompt assembly.
        try:
            from src.core.indexing.lsp_context import (  # type: ignore[import]
                get_lsp_context_block,
            )

            _lsp_block = get_lsp_context_block(workdir=self._agent_context_dir.parent)
            if _lsp_block:
                dynamic_parts.append(_lsp_block)

            try:
                from src.core.indexing.lsp_context import (  # type: ignore[import]
                    get_lsp_diagnostics_block,
                )

                _lsp_diag_block = get_lsp_diagnostics_block(
                    workdir=self._agent_context_dir.parent
                )
                if _lsp_diag_block:
                    dynamic_parts.append(_lsp_diag_block)
            except ImportError:
                pass
        except Exception as exc:
            logger.debug("context_builder: LSP context block failed: %s", exc)  # never fail prompt build due to LSP errors

        return dynamic_parts

    def _append_conversation_and_task_messages(
        self,
        *,
        built_messages: List[Dict[str, str]],
        conversation: List[Dict],
        task_description: str,
        conversation_quota: int,
        use_native_tools: bool = False,
        clear_at: Optional[float] = None,
    ) -> List[Dict[str, str]]:
        """Append filtered conversation history and the final task user message."""
        pruned_conversation = list(conversation)
        conversation_tokens = 0
        for message in conversation:
            if not isinstance(message, dict):
                continue
            content = str(message.get("content") or "")
            try:
                conversation_tokens += int(self.token_estimator(content) or 0)
            except Exception:
                conversation_tokens += len(content) // 4

        pressure = (
            conversation_tokens / conversation_quota
            if conversation_quota > 0
            else 1.0
        )
        if pressure >= (clear_at or _PRUNE_PRESSURE_THRESHOLD):
            pruned_conversation = self._prune_stale_tool_outputs(
                list(conversation),
                current_step_hint=task_description[:120] if task_description else None,
                token_budget=conversation_quota,
            )

        filtered_conv = sanitize_conversation_messages(
            conversation=pruned_conversation,
            sanitize_text=self._sanitize_text,
        )

        task = self._sanitize_text(task_description)
        today = _today_iso()
        prompt_content = build_task_prompt_content(task, today, use_native_tools=use_native_tools)
        if conversation_quota > 0:
            overhead = build_task_prompt_content("", today, use_native_tools=use_native_tools)
            task_budget = conversation_quota - self.token_estimator(overhead)
            if task_budget > 0 and self.token_estimator(prompt_content) > conversation_quota:
                logger.warning("the task does not fit the context and is shortened (%d characters)", len(task))
                task = shorten_task(task, task_budget, token_estimator=self.token_estimator)
                prompt_content = build_task_prompt_content(task, today, use_native_tools=use_native_tools)
            if self.token_estimator(prompt_content) > conversation_quota:
                prompt_content = self._truncate_to_token_budget(prompt_content, conversation_quota)

        truncated_conversation = truncate_conversation_to_quota(
            conversation=filtered_conv,
            conversation_quota=conversation_quota,
            token_estimator=self.token_estimator,
        )

        # Only reserve a separate task when assembly will insert it.
        if truncated_conversation and (
            truncated_conversation[0].get("role") == "assistant"
            or truncated_conversation[-1].get("role") == "assistant"
        ):
            truncated_conversation = truncate_conversation_to_quota(
                conversation=filtered_conv,
                conversation_quota=max(0, conversation_quota - self.token_estimator(prompt_content)),
                token_estimator=self.token_estimator,
            )
        return append_task_message(
            built_messages=built_messages,
            truncated_conversation=truncated_conversation,
            task_prompt_content=prompt_content,
            use_native_tools=use_native_tools,
        )
