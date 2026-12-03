"""Default-off, confirmed, one-shot model escalation policy.

Escalation is a run-boundary decision, not a graph node or a model-callable
tool.  It is never inferred from available credentials or fallback candidates.
The policy is process-local and must come from a trusted operator source.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from src.core.orchestration.graph.policy import compute_action_digest
from src.core.security.redaction import redact_secrets

MAX_ESCALATIONS_PER_RUN = 1
_TRUSTED_SOURCES = frozenset({"cli", "tui", "user_config"})


@dataclass(frozen=True)
class ModelEscalationPolicy:
    enabled: bool
    provider: str
    model: str
    confirmed: bool
    source: str
    reason: str = ""
    max_uses: int = MAX_ESCALATIONS_PER_RUN

    @property
    def valid(self) -> bool:
        return bool(
            self.enabled
            and self.confirmed
            and self.source in _TRUSTED_SOURCES
            and self.provider.strip()
            and self.model.strip()
            and self.max_uses == MAX_ESCALATIONS_PER_RUN
        )


@dataclass
class ModelEscalationState:
    run_id: str
    used: int = 0


_CURRENT_POLICY: Optional[ModelEscalationPolicy] = None


def redact_escalation_reason(reason: Any) -> str:
    """Return a short redacted reason string for events and diagnostics."""
    text = str(reason or "").strip()
    if not text:
        return ""
    return str(redact_secrets(text[:300]))


def build_escalation_digest(
    *,
    run_id: str,
    session_id: str,
    provider: str,
    model: str,
    reason: Any = "",
) -> str:
    """Bind an escalation grant to run, session, target, and redacted reason."""
    return compute_action_digest(
        "model_escalation",
        {
            "run_id": str(run_id or ""),
            "session_id": str(session_id or ""),
            "provider": str(provider or ""),
            "model": str(model or ""),
            "reason": redact_escalation_reason(reason),
        },
    )


def validate_escalation_request(
    *,
    enabled: bool,
    provider: Any,
    model: Any,
    confirmed: bool,
    source: str,
    reason: Any = "",
) -> Optional[ModelEscalationPolicy]:
    """Return a valid policy or None; invalid requests fail closed."""
    policy = ModelEscalationPolicy(
        enabled=bool(enabled),
        provider=str(provider or "").strip(),
        model=str(model or "").strip(),
        confirmed=bool(confirmed),
        source=str(source or "").strip().lower(),
        reason=redact_escalation_reason(reason),
    )
    return policy if policy.valid else None


def configure_policy(policy: Optional[ModelEscalationPolicy]) -> None:
    """Install a validated process-level escalation policy, or clear it."""
    global _CURRENT_POLICY
    if policy is not None and not policy.valid:
        _CURRENT_POLICY = None
        return
    _CURRENT_POLICY = policy


def get_configured_policy() -> Optional[ModelEscalationPolicy]:
    """Return the installed escalation policy, if any."""
    return _CURRENT_POLICY


def consume_escalation_budget(
    orchestrator: Any, run_id: str, session_id: str = ""
) -> Optional[dict[str, str]]:
    """Consume the single allowed escalation for this run.

    Returns a run-scoped override mapping, or None when disabled, unconfirmed,
    from an untrusted source, or already used in this run.
    """
    policy = get_configured_policy()
    if policy is None or not policy.valid:
        return None
    if orchestrator is None or not run_id:
        return None
    # Prevent double consumption when an active run override is already installed
    # on this orchestrator (even if a downstream caller supplies a different id).
    if getattr(orchestrator, "_model_escalation_run_override", None):
        return None

    state = getattr(orchestrator, "_model_escalation_state", None)
    if not isinstance(state, ModelEscalationState) or state.run_id != run_id:
        state = ModelEscalationState(run_id=str(run_id))
    if state.used >= MAX_ESCALATIONS_PER_RUN:
        setattr(orchestrator, "_model_escalation_state", state)
        return None

    state.used += 1
    setattr(orchestrator, "_model_escalation_state", state)
    return {
        "provider": policy.provider,
        "model": policy.model,
        "reason": policy.reason,
        "digest": build_escalation_digest(
            run_id=str(run_id),
            session_id=str(session_id),
            provider=policy.provider,
            model=policy.model,
            reason=policy.reason,
        ),
    }


def reset_to_defaults() -> None:
    """Clear escalation policy state (used at startup and in tests)."""
    global _CURRENT_POLICY
    _CURRENT_POLICY = None
