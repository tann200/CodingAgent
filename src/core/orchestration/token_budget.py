"""
Token budget monitoring for auto-compaction.
Integrates with existing memory_update_node and distill_context.
"""

import logging
import threading
from dataclasses import dataclass
from typing import Optional

from src.core.memory.auto_compactor import estimate_message_tokens
from src.core.memory.session_ids import resolve_session_id

logger = logging.getLogger(__name__)


class _UsageRatioMixin:
    """Mixin providing ``usage_ratio`` for dataclasses with used/max_tokens fields."""

    used_tokens: int
    max_tokens: int

    @property
    def usage_ratio(self) -> float:
        if self.max_tokens <= 0:
            return 0.0
        # C-03: clamp to 1.0 — used_tokens can exceed max_tokens when the
        # provider returns a usage count larger than the advertised context
        # window (e.g. completion tokens push past the limit).
        return min(self.used_tokens / self.max_tokens, 1.0)


@dataclass
class TokenBudget(_UsageRatioMixin):
    """Tracks token usage and compaction history."""

    used_tokens: int
    max_tokens: int
    warning_threshold: float = 0.70
    compact_threshold: float = 0.85
    last_compact_turn: int = 0
    current_turn: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def should_warn(self) -> bool:
        return self.usage_ratio >= self.warning_threshold

    @property
    def should_compact(self) -> bool:
        if self.usage_ratio < self.compact_threshold:
            return False
        if self.current_turn - self.last_compact_turn < 5:
            return False
        return True

    def record_compaction(self):
        self.last_compact_turn = self.current_turn


def _served_window() -> int:
    """What the server reported, so that a new session does not start with the size of a small model."""
    from src.core.inference.provider_context import get_live_context_window

    if size := get_live_context_window():
        return size
    try:
        from src.core.inference.effective_route import build_effective_route

        return int(build_effective_route().context.value or 0)
    except Exception as exc:  # noqa: BLE001 -- a broken settings file must not stop the counting
        logger.debug("token_budget: no size from the route: %s", type(exc).__name__)
        return 0


class TokenBudgetMonitor:
    """
    Monitors token budget and triggers compaction via existing distillation.

    Usage:
        monitor = TokenBudgetMonitor()
        monitor.update(used=5000, max=6000, turn=10)

        if monitor.should_compact:
            state["_should_distill"] = True
    """

    _instance = None
    _instance_lock = threading.Lock()

    def __init__(
        self,
        warning_threshold: float = 0.70,
        compact_threshold: float = 0.85,
        min_turns_between_compact: int = 5,
    ):
        self.warning_threshold = warning_threshold
        self.compact_threshold = compact_threshold
        self.min_turns = min_turns_between_compact
        self._budgets: dict[str, TokenBudget] = {}

    @classmethod
    def get_instance(cls) -> "TokenBudgetMonitor":
        if cls._instance is None:
            with cls._instance_lock:
                if cls._instance is None:
                    cls._instance = cls()
                    # F-82: mark singleton so callers can detect re-use.
                    cls._instance._is_singleton = True  # type: ignore[attr-defined]
        return cls._instance

    def get_budget(self, session_id: str) -> TokenBudget:
        if session_id not in self._budgets:
            # CF-6 fix: use a realistic default (32,768) rather than 6,000.
            # 6,000 caused max_tokens to be overwritten with the current token
            # count on the first update(), making usage_ratio always 1.0.
            self._budgets[session_id] = TokenBudget(
                used_tokens=0,
                max_tokens=_served_window() or 32_768,
                warning_threshold=self.warning_threshold,
                compact_threshold=self.compact_threshold,
            )
        return self._budgets[session_id]

    def update(
        self,
        session_id: str,
        used_tokens: int,
        max_tokens: Optional[int] = None,
        turn: Optional[int] = None,
    ):
        """Update budget for a session."""
        budget = self.get_budget(session_id)
        budget.used_tokens = used_tokens
        # LOW-7 fix: `if max_tokens:` evaluates to False when max_tokens=0,
        # silently ignoring an explicit caller-supplied zero limit.  Use an
        # explicit None check so 0 is treated as a valid (if unusual) limit.
        if max_tokens is not None:
            budget.max_tokens = max_tokens
        if turn is not None:
            budget.current_turn = turn

    def check_budget(self, state, orchestrator=None) -> str:
        """
        Check if compaction should trigger.

        Evaluates AgentState.history BEFORE ContextBuilder truncates it.
        """
        history = state.get("history", [])

        total_raw = sum(self._estimate_tokens(m) for m in history)

        session_id = resolve_session_id(state.get("session_id"), context="token-budget")

        # CF-6 fix: do NOT grow max_tokens to match current usage — that makes
        # usage_ratio always ≈ 1.0 and triggers compaction on every turn.
        # Instead use a fixed default (32,768 tokens — typical for modern local
        # models) unless the orchestrator has provided a provider-specific value.
        # The provider context window can be supplied via state["_context_budget"]
        # (set by provider_context.get_context_budget()) or as an explicit update()
        # call from llm_manager after the first call.
        existing_budget = self.get_budget(session_id)
        # Prefer the provider-supplied context budget when available (set by
        # provider_context.get_context_budget() or llm_manager after first call).
        # Fall back to the current cached value so we never reset an explicitly
        # tuned value (e.g. a small model with a 4096-token window).
        context_budget = state.get("_context_budget")
        # BUG-4: use `is not None` not truthiness — `0` is falsy but a valid value
        # meaning "context window fully consumed", which should trigger compaction
        # rather than silently falling back to a stale 32 768-token default.
        if context_budget is not None and int(context_budget) > 0:
            max_tokens = int(context_budget)
        else:
            # CTX-PARITY: use the live local n_ctx when a runtime probe has
            # reported one.  This avoids compacting against a stale 32K default
            # when the loaded model actually has a smaller (or larger) window.
            live_window = 0
            provider_id = str(
                state.get("provider") or state.get("_provider") or ""
            )
            if not provider_id and orchestrator is not None:
                try:
                    from src.core.inference.provider_utils import (
                        resolve_provider_and_model,
                    )

                    provider_id = str(resolve_provider_and_model(orchestrator)[0] or "")
                except Exception:
                    provider_id = ""
            # Never apply a process-global live window to an unknown provider:
            # another session may have reported its own n_ctx.
            if provider_id:
                try:
                    from src.core.inference.provider_context import (
                        get_live_context_window,
                    )

                    live_window = get_live_context_window(provider_id)
                except Exception:
                    live_window = 0
            max_tokens = (
                live_window if live_window > 0 else existing_budget.max_tokens
            )

        self.update(
            session_id=session_id,
            used_tokens=total_raw,
            max_tokens=max_tokens,
            turn=state.get("rounds", 0),
        )

        logger.info(
            f"TokenBudget: raw={total_raw}/{max_tokens} "
            f"({total_raw / max_tokens:.1%}), "
            f"history={len(history)} msgs"
        )

        budget = self.get_budget(session_id)
        if budget.should_compact:
            logger.warning(
                f"TokenBudget: {total_raw / max_tokens:.1%} raw usage, "
                "triggering pre-truncation compaction"
            )
            return "compact"

        return "ok"

    def check_and_prepare_compaction(self, session_id: str) -> bool:
        """Check if compaction should trigger."""
        budget = self.get_budget(session_id)

        if budget.should_compact:
            logger.info(
                f"TokenBudget: {budget.usage_ratio:.0%} usage, "
                f"triggering auto-compact at turn {budget.current_turn}"
            )
            budget.record_compaction()
            return True

        return False

    def get_status_message(self, session_id: str) -> str:
        """Get human-readable status."""
        budget = self.get_budget(session_id)

        if budget.should_compact:
            return f"Token budget at {budget.usage_ratio:.0%} - will compact"
        elif budget.should_warn:
            return f"Token budget at {budget.usage_ratio:.0%}"
        else:
            return f"Token budget: {budget.usage_ratio:.0%}"

    def record_usage(
        self,
        session_id: str,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
    ) -> None:
        """Record LLM token usage for budget tracking."""
        budget = self.get_budget(session_id)
        budget.used_tokens = max(budget.used_tokens, total_tokens)
        budget.prompt_tokens = prompt_tokens
        budget.completion_tokens = completion_tokens
        logger.debug(
            f"TokenBudget: recorded usage for {session_id}: "
            f"prompt={prompt_tokens}, completion={completion_tokens}, total={total_tokens}"
        )

    def _estimate_tokens(self, message: dict) -> int:
        """Estimate tokens for a single message.

        DE26-4: delegate to the shared char-based estimator so the
        compaction trigger counts serialized ``tool_calls``/``function_call``
        payloads -- assistant tool-call turns carry JSON arguments (file
        diffs, shell commands) that can dwarf content, and the old
        role+content-only count under-counted tool-heavy turns, firing
        compaction late.  It also crashed on ``content=None`` (tool-call
        turns commonly omit content) and mishandled multipart content.
        Counting scope mirrors ``MessageManager._message_tokens`` (the
        00e88c1 fix); units stay budget-appropriate (~4 chars/token -- no
        per-message tokenizer load in the graph hot path).
        """
        return estimate_message_tokens(message)


def get_token_budget_monitor() -> TokenBudgetMonitor:
    """Get the global token budget monitor instance."""
    return TokenBudgetMonitor.get_instance()
