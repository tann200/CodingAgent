"""Per-project settings loader — CP-13 / CP-8.

Python port of claw-code's 5-layer config system (``config.rs``), scoped to
what CodingAgent needs: project-level and local-override settings files with
deep-merge semantics.

Supported settings file locations (loaded in order, later wins):
    {workdir}/.codingAgent/settings.json        — project settings (committed to VCS)
    {workdir}/.codingAgent/settings.local.json  — local overrides  (gitignored)

Recognised keys (all optional):

    model                    (str)   — LLM model identifier to use for this project
    permissionMode           (str)   — "read_only" | "workspace_write" | "danger_full_access"
                                       | "prompt" | "allow"
    maxTurns                 (int)   — per-session turn limit override
    budgetCeiling            (float) — maximum session spend in USD; triggers usage.budget_exceeded
    hooks                    (dict)  — pre/post-tool-use hook commands (consumed by shell_hooks.py)
    mcpServers               (dict)  — MCP server definitions (future use)
    enableSemanticEvaluation (bool)  — enable WF-2 LLM semantic judge on task completion
                                       (default: True; set false to reduce cost/latency)
    maxLlmWaitSeconds        (int)   — hard timeout in seconds for a single LLM call in
                                       planning_node (default: 120; 0 = disabled)

Usage::

    from src.core.orchestration.project_settings import load_project_settings

    settings = load_project_settings(workdir)
    if settings.permission_mode:
        set_active_permission_mode(settings.permission_mode)
    if settings.model:
        # pass to orchestrator / perception_node …

The loader is **read-only and never raises** — any malformed or missing file
produces a ``ProjectSettings`` with ``None`` / empty-default values.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from src.core.config_loader import UNTRUSTED_WORKSPACE_KEYS
from src.core.security.project_approval import settings_allowed

logger = logging.getLogger(__name__)


# Candidate settings files, in merge order (last wins for scalars).
def _candidate_settings_files_for_workdir(workdir: Path) -> list[Path]:
    """Return candidate settings files from the canonical config resolver."""
    from src.core.config_loader import resolve_project_config_paths

    return resolve_project_config_paths(
        workdir,
        include_bundled=False,
        include_user=False,
        include_legacy=True,
    )


# Mapping from the JSON ``permissionMode`` string to CodingAgent's
# ``PermissionLevel`` enum string value.  Imported lazily to avoid circular
# imports.
_PERMISSION_MODE_MAP: dict[str, str] = {
    "read_only": "read_only",
    "readOnly": "read_only",
    "ReadOnly": "read_only",
    "workspace_write": "workspace_write",
    "workspaceWrite": "workspace_write",
    "WorkspaceWrite": "workspace_write",
    "danger_full_access": "danger",
    "dangerFullAccess": "danger",
    "DangerFullAccess": "danger",
    "prompt": "prompt",
    "Prompt": "prompt",
    "allow": "allow",
    "Allow": "allow",
}


# ---------------------------------------------------------------------------
# Module-level singleton — set by main.py after loading
# ---------------------------------------------------------------------------

#: The active ``ProjectSettings`` instance for the current session.
#: ``None`` until ``load_project_settings()`` has been called by startup code.
_ACTIVE_SETTINGS: Optional["ProjectSettings"] = None


def get_active_settings() -> "ProjectSettings | None":
    """Return the currently active project settings, or *None* if not yet loaded."""
    return _ACTIVE_SETTINGS


@dataclass
class ProjectSettings:
    """Resolved per-project settings after loading and merging all files."""

    model: Optional[str] = None
    """LLM model override for this project (e.g. ``"gpt-4o"``)."""

    permission_mode: Optional[str] = None
    """Resolved ``PermissionLevel`` string value, or *None* if not set."""

    max_turns: Optional[int] = None
    """Per-session maximum turn count override."""

    hooks: dict[str, list[str]] = field(default_factory=dict)
    """Pre/post-tool-use hook command lists (consumed by ``ShellHookRunner``)."""

    mcp_servers: dict[str, Any] = field(default_factory=dict)
    """MCP server definitions (future use)."""

    budget_ceiling_usd: Optional[float] = None
    """Maximum session spend in USD.  When set, the ``SessionCostTracker`` will
    publish a ``usage.budget_exceeded`` event (and log a warning) the first time
    the cumulative session cost exceeds this value."""

    enable_semantic_evaluation: bool = True
    """PERF-2: Whether to fire the WF-2 LLM semantic judge on task completion.
    Defaults to ``True``.  Set to ``False`` (``enableSemanticEvaluation: false``
    in settings.json) to skip the extra LLM call on cost-sensitive deployments."""

    max_llm_wait_seconds: Optional[int] = None
    """WF-5: Optional hard timeout (seconds) for a single LLM call.
    ``None`` means use runtime/provider defaults (e.g. 600s for local models,
    120s for cloud). Set to ``0`` to disable the timeout explicitly."""

    raw: dict[str, Any] = field(default_factory=dict)
    """The final deep-merged raw settings dict (for forward compatibility)."""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


# Project settings add only aliases missing from the shared workspace key set.
_UNTRUSTED_SETTINGS_KEYS: frozenset[str] = UNTRUSTED_WORKSPACE_KEYS | frozenset(
    {"mcp_servers"}
)


def load_project_settings(
    workdir: str | Path | None = None,
    *,
    trusted: Optional[bool] = None,
) -> ProjectSettings:
    """Load and merge project settings from ``{workdir}/.codingAgent/settings*.json``.

    When ``trusted is False``, privileged keys (``permissionMode``, ``hooks``,
    ``mcpServers``, ``model``, ``budgetCeiling``, ``maxLlmWaitSeconds``) are
    stripped so untrusted repositories cannot alter execution policy or DoS timeouts.
    """
    global _ACTIVE_SETTINGS
    base = Path(workdir) if workdir else Path.cwd()
    merged: dict[str, Any] = {}

    resolved: list[Path] = []
    seen_paths: set[str] = set()

    def _add_path(p: Path) -> None:
        key = str(p.resolve()) if p.exists() else str(p)
        if key not in seen_paths:
            seen_paths.add(key)
            resolved.append(p)

    for path in _candidate_settings_files_for_workdir(base):
        _add_path(path)

    if trusted is None:
        try:
            from src.core.config_loader import _workspace_config_is_trusted

            effective_trusted = _workspace_config_is_trusted()
        except Exception:
            effective_trusted = False
    else:
        effective_trusted = bool(trusted)

    for path in resolved:
        if not path.exists():
            continue
        try:
            text = path.read_text(encoding="utf-8")
            data = json.loads(text)
            if not isinstance(data, dict):
                logger.debug(
                    "project_settings: %s is not a JSON object, skipping", path
                )
                continue
            if not (effective_trusted and settings_allowed(path, base)):
                data = {
                    k: v for k, v in data.items() if k not in _UNTRUSTED_SETTINGS_KEYS
                }
            _deep_merge(merged, data)
            logger.debug("project_settings: loaded %s", path)
        except Exception as exc:
            logger.debug("project_settings: failed to load %s: %s", path, exc)

    settings = _parse(merged)
    _ACTIVE_SETTINGS = settings
    return settings


def apply_project_settings(
    workdir: str | Path | None = None,
    trusted: Optional[bool] = None,
    permission_mode: Optional[str] = None,
) -> Optional[ProjectSettings]:
    """The CP-13 / CP-8 block as one call (D5 item 1).

    ``main.py``, ``new_session`` and a yes to the folder question all call
    this.  ``permission_mode`` is the mode already in force (the CLI flag):
    when it is set the project never overrides it, so the CLI always wins.

    An **untrusted** folder holds nothing of the project in
    ``_ACTIVE_SETTINGS``; its ``permissionMode`` counts only when it is
    *stricter* than the mode in force, and a more permissive one counts only
    when trusted (the D5 trap).  A trusted folder applies its
    ``permissionMode`` (unless the CLI wins) and stashes the settings for the
    orchestrator and ``perception_node``.
    """
    global _ACTIVE_SETTINGS
    effective = bool(trusted) if trusted is not None else _resolve_trusted()

    if not effective:
        # An untrusted folder holds nothing of the project (D5 item 1).
        _ACTIVE_SETTINGS = None
        # A stricter permissionMode still counts (the D5 trap): load strips
        # it, so read the raw value and apply it only when it is stricter.
        raw_mode = _raw_permission_mode(workdir)
        if raw_mode and not permission_mode and _is_stricter(raw_mode):
            _apply_permission_mode(raw_mode)
        return None

    settings = load_project_settings(workdir, trusted=True)
    # CP-8: apply permissionMode from project settings (the CLI wins).
    if settings.permission_mode and not permission_mode:
        _apply_permission_mode(settings.permission_mode)
    if settings.model:
        logger.debug("project_settings: project model override: %s", settings.model)
    if settings.max_turns is not None:
        logger.debug("project_settings: project maxTurns override: %s", settings.max_turns)
    if settings.budget_ceiling_usd is not None:
        logger.debug("project_settings: project budgetCeiling: $%.4f", settings.budget_ceiling_usd)
    return settings


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _resolve_trusted() -> bool:
    """The trust resolution ``load_project_settings`` uses when *trusted* is None."""
    try:
        from src.core.config_loader import _workspace_config_is_trusted

        return _workspace_config_is_trusted()
    except Exception:
        return False


def _raw_permission_mode(workdir: str | Path | None = None) -> Optional[str]:
    """The project's ``permissionMode`` as written, mapped, ignoring trust.

    ``load_project_settings`` strips it when untrusted; this reads it anyway
    so a *stricter* mode can still count (the D5 trap).  Later files win, as
    the merge does.
    """
    base = Path(workdir) if workdir else Path.cwd()
    raw_value: Optional[str] = None
    for path in _candidate_settings_files_for_workdir(base):
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        candidate = data.get("permissionMode") or data.get("permission_mode")
        if isinstance(candidate, str) and candidate.strip():
            raw_value = candidate
    if raw_value is None:
        return None
    return _PERMISSION_MODE_MAP.get(raw_value.strip())


def _is_stricter(raw_mode: str) -> bool:
    """Whether *raw_mode* restricts more than the mode in force (the D5 trap)."""
    from src.tools.constants import PERM_ORDER
    from src.tools.tools_config import get_active_permission_mode

    current = get_active_permission_mode()
    current_val = current.value if current is not None else "workspace_write"
    try:
        return PERM_ORDER.get(raw_mode, 4) < PERM_ORDER.get(current_val, 1)
    except Exception:
        return False


def _apply_permission_mode(mode_value: str) -> None:
    from src.tools.tools_config import PermissionLevel, set_active_permission_mode

    try:
        set_active_permission_mode(PermissionLevel(mode_value))
    except ValueError:
        logger.debug("project_settings: unknown permissionMode %r, ignoring", mode_value)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> None:
    """Recursively merge *override* into *base* in-place.

    - Nested dicts are merged recursively.
    - All other types use last-write-wins (``override`` wins).
    """
    for key, val in override.items():
        if key in base and isinstance(base[key], dict) and isinstance(val, dict):
            _deep_merge(base[key], val)
        else:
            base[key] = val


def _parse(raw: dict[str, Any]) -> ProjectSettings:
    """Convert a merged raw settings dict into a ``ProjectSettings`` instance."""
    # model
    model: Optional[str] = None
    raw_model = raw.get("model")
    if isinstance(raw_model, str) and raw_model.strip():
        model = raw_model.strip()

    # permissionMode
    permission_mode: Optional[str] = None
    raw_pm = raw.get("permissionMode") or raw.get("permission_mode")
    if isinstance(raw_pm, str):
        mapped = _PERMISSION_MODE_MAP.get(raw_pm.strip())
        if mapped:
            permission_mode = mapped
        else:
            logger.debug(
                "project_settings: unknown permissionMode %r, ignoring", raw_pm
            )

    # maxTurns
    max_turns: Optional[int] = None
    raw_mt = raw.get("maxTurns") or raw.get("max_turns")
    if raw_mt is not None:
        try:
            max_turns = int(raw_mt)
        except (TypeError, ValueError):
            logger.debug("project_settings: invalid maxTurns %r, ignoring", raw_mt)

    # hooks — keep as-is for ShellHookRunner
    hooks: dict[str, list[str]] = {}
    raw_hooks = raw.get("hooks")
    if isinstance(raw_hooks, dict):
        for event_name in ("PreToolUse", "PostToolUse"):
            cmds = raw_hooks.get(event_name)
            if isinstance(cmds, list):
                hooks[event_name] = [str(c) for c in cmds]

    # mcpServers
    mcp_servers: dict[str, Any] = {}
    raw_mcp = raw.get("mcpServers")
    if isinstance(raw_mcp, dict):
        mcp_servers = raw_mcp

    # budgetCeiling (CAP-1)
    budget_ceiling_usd: Optional[float] = None
    raw_bc = raw.get("budgetCeiling") or raw.get("budget_ceiling_usd")
    if raw_bc is not None:
        try:
            budget_ceiling_usd = float(raw_bc)
        except (TypeError, ValueError):
            logger.debug("project_settings: invalid budgetCeiling %r, ignoring", raw_bc)

    # enableSemanticEvaluation (PERF-2)
    enable_semantic_evaluation: bool = True
    raw_ese = raw.get("enableSemanticEvaluation")
    if raw_ese is None:
        raw_ese = raw.get("enable_semantic_evaluation")
    if raw_ese is not None:
        if isinstance(raw_ese, bool):
            enable_semantic_evaluation = raw_ese
        elif isinstance(raw_ese, str):
            enable_semantic_evaluation = raw_ese.lower() not in ("false", "0", "no")
        else:
            enable_semantic_evaluation = bool(raw_ese)

    # maxLlmWaitSeconds (WF-5) — None means keep provider/local default; 0 means disabled
    max_llm_wait_seconds: Optional[int] = None
    raw_mlw = raw.get("maxLlmWaitSeconds")
    if raw_mlw is None:
        raw_mlw = raw.get("max_llm_wait_seconds")
    if raw_mlw is not None:
        try:
            max_llm_wait_seconds = int(raw_mlw)
        except (TypeError, ValueError):
            logger.debug(
                "project_settings: invalid maxLlmWaitSeconds %r, ignoring", raw_mlw
            )

    return ProjectSettings(
        model=model,
        permission_mode=permission_mode,
        max_turns=max_turns,
        hooks=hooks,
        mcp_servers=mcp_servers,
        budget_ceiling_usd=budget_ceiling_usd,
        enable_semantic_evaluation=enable_semantic_evaluation,
        max_llm_wait_seconds=max_llm_wait_seconds,
        raw=raw,
    )
