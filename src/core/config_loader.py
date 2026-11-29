"""Hierarchical configuration loader.

The ordered chain is defined by :func:`resolve_project_config_paths`:

1. ``src/config/providers.json``             — bundled defaults
2. ``~/.config/codingagent/config.json``     — user-level overrides
3. ``<workdir>/<context>/config.json``       — workspace config (committable)
4. ``<workdir>/<context>/config.local.json`` — local workspace overrides
5. ``<workdir>/<context>/settings.json``     — workspace settings (committable)
6. ``<workdir>/<context>/settings.local.json`` — local settings overrides

Callers filter this single chain rather than deriving paths independently.
``load_merged_config`` consumes layers 1–4; settings layers are consumed by
``project_settings``, CLI validation/status, and hot reload. Dictionaries are
deep-merged; scalar values and lists are replaced by later layers.
"""

from __future__ import annotations


import json
import logging
import time
from pathlib import Path
import threading
from typing import Any, Dict, List, Optional

from src.core.paths import get_user_config_path, get_agent_context_dir

_get_config_reloader: Any = None
# Lazy import to avoid circular dependency with hot reload
try:
    from src.core.config_hot_reload import get_config_reloader as _get_config_reloader  # type: ignore[assignment]
except Exception:
    pass

logger = logging.getLogger(__name__)

# Path to bundled defaults (relative to source root)
_REPO_ROOT = Path(__file__).parents[2]
_BUNDLED_DEFAULTS = _REPO_ROOT / "src" / "config" / "providers.json"
_USER_CONFIG = get_user_config_path()


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Return a new dict that is *base* deep-merged with *override*.

    Dicts at the same key are recursively merged; all other types are
    replaced by *override*'s value.
    """
    result = dict(base)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _load_config_file(path: Path) -> Dict[str, Any]:
    """Load a single YAML/JSON config file."""
    if not path.exists():
        return {}
    try:
        if path.suffix in {".yaml", ".yml"}:
            import yaml

            with open(path, encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        elif path.suffix == ".json":
            with open(path, encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        logger.warning(f"Failed to load config {path}: {e}")
    return {}


_PROJECT_CONFIG_FILENAMES: tuple[str, ...] = (
    "config.json",
    "config.local.json",
    "settings.json",
    "settings.local.json",
)


def _workspace_context_dirs(workdir: Path, *, include_legacy: bool) -> list[Path]:
    """Return canonical (and optional legacy) workspace context directories."""
    try:
        from src.tools.tools_config import get_context_dir_name

        ctx_name = get_context_dir_name()
    except Exception:
        ctx_name = ".codingAgent"

    dirs = [workdir / ctx_name]
    if include_legacy and ctx_name != ".codingAgent":
        dirs.append(workdir / ".codingAgent")
    return dirs


def resolve_project_config_paths(
    workdir: Path | str | None = None,
    *,
    include_bundled: bool = True,
    include_user: bool = True,
    include_settings: bool = True,
    include_legacy: bool = False,
) -> List[Path]:
    """Return the single ordered config path chain in precedence order.

    Later paths override earlier ones.  Workspace files always use the
    configured context directory; ``include_legacy`` additionally covers the
    historical ``.codingAgent`` directory when it differs from the configured
    name.  Callers choose which layers they consume, but no caller re-derives
    the paths itself.
    """
    base = Path(workdir) if workdir is not None else Path.cwd()
    paths: list[Path] = []
    if include_bundled:
        paths.append(_BUNDLED_DEFAULTS)
    if include_user:
        paths.append(_USER_CONFIG)

    filenames = (
        _PROJECT_CONFIG_FILENAMES
        if include_settings
        else _PROJECT_CONFIG_FILENAMES[:2]
    )
    for context_dir in _workspace_context_dirs(base, include_legacy=include_legacy):
        paths.extend(context_dir / name for name in filenames)

    deduped: list[Path] = []
    seen: set[str] = set()
    for path in paths:
        key = str(path.resolve()) if path.exists() else str(path.absolute())
        if key not in seen:
            seen.add(key)
            deduped.append(path)
    return deduped


def _get_workspace_config_paths(
    workdir: Path | str | None = None,
) -> List[Path]:
    """Get workspace config paths, without bundled/user/settings layers."""
    return resolve_project_config_paths(
        workdir,
        include_bundled=False,
        include_user=False,
        include_settings=False,
    )


def get_workspace_config_path(workdir: Path | str | None = None) -> Path:
    """Return the canonical writable workspace config file for *workdir*."""
    return _get_workspace_config_paths(workdir)[0]


def write_workspace_config(path: Path, config: Dict[str, Any]) -> Path:
    """Atomically write a workspace config mapping; return the written path."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        from src.core.io_utils import atomic_write_json

        if atomic_write_json(target, config, logger=logger):
            return target
    except Exception as exc:
        logger.debug("atomic workspace config write unavailable: %s", exc)

    import os
    import tempfile

    fd, tmp = tempfile.mkstemp(dir=str(target.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(config, handle, indent=2, ensure_ascii=False, default=str)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.replace(tmp, str(target))
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return target


# Privileged keys ignored from untrusted workspace config.json / config.local.json
# so cloned repos cannot redirect provider endpoints, swap models, weaken tool
# permissions, or enable hooks/plugins automatically.
_UNTRUSTED_WORKSPACE_PRIVILEGED_KEYS: frozenset[str] = frozenset(
    {
        "providers",
        "provider",
        "default_provider",
        "active_provider",
        "model",
        "default_model",
        "small_model",
        "planning_model",
        "execution_model",
        "provider_overrides",
        "model_overrides",
        "tools",
        "tool_permissions",
        "allowed_tools",
        "permission_mode",
        "permissionMode",
        "autonomous",
        "sandbox_level",
        "hooks",
        "hooks_enabled",
        "plugins",
        "plugin_dirs",
        "mcp",
        "mcpServers",
        "scheduler_jobs",
        "remote_skills",
        "custom_tools",
        "api_base",
        "base_url",
        "api_key",
        "web",
        "maxLlmWaitSeconds",
        "max_llm_wait_seconds",
        "budgetCeiling",
        "budget_ceiling_usd",
    }
)

# Public alias for consumers that must apply the same untrusted-workspace filter.
UNTRUSTED_WORKSPACE_KEYS = _UNTRUSTED_WORKSPACE_PRIVILEGED_KEYS


def _workspace_config_is_trusted() -> bool:
    try:
        from src.core.orchestration.deferred_init import is_trusted

        return is_trusted()
    except Exception:
        return False


def load_merged_config(
    working_dir: Optional[Path] = None,
    trusted: Optional[bool] = None,
) -> Dict[str, Any]:
    """Load and deep-merge all configuration layers.

    If ``working_dir`` is provided, workspace layer files are resolved relative
    to that directory (``<working_dir>/.codingAgent/config.json`` and
    ``config.local.json``). This mirrors test expectations which call
    ``load_merged_config(working_dir=...)``.

    When the workspace is untrusted (``trusted`` is False, or ``None`` and
    ``is_trusted()`` returns False), workspace overrides for providers, models,
    permissions, hooks, and tools are ignored.
    """
    result: Dict[str, Any] = {}
    effective_trusted = bool(trusted) if trusted is not None else _workspace_config_is_trusted()

    # One canonical chain: bundled defaults, user config, then workspace layers.
    # _get_workspace_config_paths() remains the testable indirection point.
    workspace_paths = _get_workspace_config_paths(working_dir)
    workspace_path_set = set(workspace_paths)
    paths = [_BUNDLED_DEFAULTS, _USER_CONFIG] + workspace_paths
    skipped = []

    for path in paths:
        if path.exists():
            data = _load_config_file(path)
            is_workspace_layer = path in workspace_path_set
            if is_workspace_layer and not effective_trusted:
                if isinstance(data, dict):
                    data = {
                        k: v
                        for k, v in data.items()
                        if k not in _UNTRUSTED_WORKSPACE_PRIVILEGED_KEYS
                    }
                    if not data:
                        continue
                else:
                    # Never let an untrusted workspace override global providers list
                    continue
            # providers.json is a list at the top-level; treat lists as the `providers`
            # top-level key to avoid passing a list into _deep_merge (which expects dicts).
            if isinstance(data, dict):
                result = _deep_merge(result, data)
            elif isinstance(data, list):
                # Prefer later layers to override earlier ones; assign directly.
                result["providers"] = data
            else:
                # Unknown payload type — skip
                continue
        else:
            skipped.append(str(path))

    if skipped:
        logger.debug(f"Skipped missing config paths: {skipped}")

    # Note: reloader.clear_changed() is intentionally NOT called here so callers
    # that read partial/scoped configs (e.g. get_mcp_config) do not prematurely
    # clear the dirty flag before get_global_config() / reload_if_pending() refreshes _cached_config.
    return result


def get_agent_config_path() -> Path:
    """Return the active agent context configuration directory."""
    try:
        return get_agent_context_dir()
    except Exception:
        return Path.cwd() / ".codingAgent"


# Global config cache
_cached_config: Optional[Dict[str, Any]] = None
_last_load_time: float = 0.0
_config_lock: threading.Lock = threading.Lock()


def get_global_config() -> Dict[str, Any]:
    """Get the global merged configuration with thread-safe caching."""
    global _cached_config, _last_load_time
    with _config_lock:
        reloader = None
        if _get_config_reloader is not None:
            try:
                reloader = _get_config_reloader(initial_load=False)
            except Exception:
                pass

        force_reload = reloader is not None and reloader.changed()
        if _cached_config is None or (time.time() - _last_load_time > 300) or force_reload:
            _cached_config = load_merged_config()
            _last_load_time = time.time()
            if reloader is not None:
                reloader.clear_changed()
        return _cached_config


def reload_if_pending() -> Optional[Dict[str, Any]]:
    """Check if any configuration file changed and reload global cache if so."""
    if _get_config_reloader is not None:
        try:
            reloader = _get_config_reloader(initial_load=False)
            if reloader.changed():
                return get_global_config()
        except Exception:
            pass
    return None


def reload_config(working_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Force an immediate reload of the global configuration cache."""
    global _cached_config, _last_load_time
    with _config_lock:
        _cached_config = load_merged_config(working_dir=working_dir)
        _last_load_time = time.time()
        if _get_config_reloader is not None:
            try:
                _get_config_reloader(initial_load=False, workdir=working_dir).clear_changed()
            except Exception:
                pass
        return _cached_config


def get(key: str, default: Any = None, working_dir: Optional[Path] = None) -> Any:
    """Convenience shortcut for fetching a single config value.

    Example: get("max_turns", default=50, working_dir=tmpdir)

    Uses the 5-minute in-process cache when no working_dir is specified to
    avoid a disk read on every call.
    """
    if working_dir is None:
        cfg = get_global_config()
    else:
        cfg = load_merged_config(working_dir=working_dir)
    if not isinstance(cfg, dict):
        return default
    return cfg.get(key, default)


# ---------------------------------------------------------------------------
# MCP config helpers (tests and MCP manager expect these)
# ---------------------------------------------------------------------------


def get_mcp_config(working_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Return the resolved MCP configuration dict with layer-tagged server provenance.

    The function returns a dict containing at least the keys:
      - servers: list (each entry tagged ``source="global"`` or ``"workspace"``)
      - timeout_seconds: int
      - auto_register_tools: bool

    Workspace MCP servers remain gated by ``McpServerManager`` trust checks at
    startup; ``load_merged_config(..., trusted=False)`` still strips ``mcp``.
    """
    defaults: Dict[str, Any] = {
        "servers": [],
        "timeout_seconds": 30,
        "auto_register_tools": True,
    }

    mcp_cfg: Dict[str, Any] = {}
    for cfg_path in resolve_project_config_paths(
        working_dir, include_settings=False
    ):
        if not cfg_path.exists():
            continue
        raw = _load_config_file(cfg_path)
        if isinstance(raw, dict) and isinstance(raw.get("mcp"), dict):
            mcp_cfg = _deep_merge(mcp_cfg, raw["mcp"])

    result = _deep_merge(defaults, mcp_cfg)
    result["servers"] = get_mcp_servers(working_dir=working_dir)
    return result


def _normalize_mcp_server_entry(s: Dict[str, Any], *, source: str) -> Dict[str, Any]:
    entry = dict(s)
    if "cmd" in entry and isinstance(entry["cmd"], list) and entry["cmd"]:
        if "command" not in entry:
            entry["command"] = entry["cmd"][0]
        if "args" not in entry:
            entry["args"] = entry["cmd"][1:]
    # REM-04 (SEC-04): Assign source strictly by originating config layer — never
    # let a workspace config self-tag "source": "global" or "trusted": true.
    entry["source"] = source
    if source == "workspace":
        entry.pop("trusted", None)
    return entry


def get_mcp_servers(working_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Return configured MCP servers tagged strictly by originating layer (global vs workspace)."""
    workspace_paths = set(
        resolve_project_config_paths(
            working_dir,
            include_bundled=False,
            include_user=False,
            include_settings=False,
        )
    )
    global_entries: List[Dict[str, Any]] = []
    ws_entries: List[Dict[str, Any]] = []

    for cfg_path in resolve_project_config_paths(
        working_dir, include_settings=False
    ):
        if not cfg_path.exists():
            continue
        raw = _load_config_file(cfg_path)
        servers = raw.get("mcp", {}).get("servers") if isinstance(raw, dict) else None
        if not isinstance(servers, list):
            continue
        source = "workspace" if cfg_path in workspace_paths else "global"
        target = ws_entries if source == "workspace" else global_entries
        for s in servers:
            if isinstance(s, dict):
                target.append(_normalize_mcp_server_entry(s, source=source))

    # Workspace entries override global entries with the same name, while retaining
    # source="workspace" so a repo cannot spoof a global server name to bypass trust.
    by_name: Dict[str, Dict[str, Any]] = {}
    unnamed: List[Dict[str, Any]] = []
    for entry in global_entries + ws_entries:
        name = str(entry.get("name") or "").strip()
        if name:
            by_name[name] = entry
        else:
            unnamed.append(entry)
    return list(by_name.values()) + unnamed


def add_workspace_mcp_server(
    name: str,
    command: List[str],
    workdir: Path | str | None = None,
) -> Path:
    """Add or replace an MCP server in the canonical workspace config file."""
    path = get_workspace_config_path(workdir)
    cfg_raw = _load_config_file(path) if path.exists() else {}
    cfg = dict(cfg_raw) if isinstance(cfg_raw, dict) else {}
    section_raw = cfg.get("mcp")
    section = dict(section_raw) if isinstance(section_raw, dict) else {}
    servers_raw = section.get("servers")
    servers = [s for s in servers_raw if isinstance(s, dict)] if isinstance(servers_raw, list) else []
    servers = [s for s in servers if s.get("name") != name]
    servers.append(
        {"name": name, "cmd": list(command), "auto_register_tools": True}
    )
    section["servers"] = servers
    cfg["mcp"] = section
    return write_workspace_config(path, cfg)


# Keys for per-role model overrides in providers.json / config
_ROLE_MODEL_KEYS = {
    "planning_model": "strategic",
    "execution_model": "operational",
}


def get_model_for_role(role: str) -> Optional[str]:
    """Return an optional model id for a given role (e.g. 'strategic').

    Looks into the bundled providers.json (and later merged config via
    load_merged_config) for a provider entry with an override for the role.
    Returns the first matching active provider's model override, or None.
    """
    try:
        cfg = load_merged_config()
        # providers may be stored under "providers" (we normalize lists there)
        providers = cfg.get("providers") if isinstance(cfg, dict) else None
        if not providers:
            return None
        # providers is expected to be a list of dicts
        for p in providers:
            if not isinstance(p, dict):
                continue
            if not p.get("active"):
                continue
            # Check per-role keys
            for key, role_name in _ROLE_MODEL_KEYS.items():
                if role_name == role and key in p:
                    return p.get(key)
    except Exception:
        return None
    return None



# ---------------------------------------------------------------------------
# Agent loop constants — all hardcoded defaults overridable via config keys
# ---------------------------------------------------------------------------

#: Maximum number of planning rounds before the planner gives up.
#: Config key: ``max_rounds_planning``
MAX_ROUNDS_PLANNING: int = 15

#: Seconds before an existing plan is considered stale and replanned.
#: Config key: ``plan_resume_ttl_seconds``
PLAN_RESUME_TTL_SECONDS: int = 1800

#: Default per-task debug attempt ceiling (also readable from state["max_debug_attempts"]).
#: Config key: ``max_debug_attempts``
MAX_DEBUG_ATTEMPTS: int = 3

#: Session-wide ceiling on total debug LLM calls (across all tasks/steps).
#: Config key: ``total_debug_ceiling``
TOTAL_DEBUG_CEILING: int = 9

#: Maximum replan attempts per execution path.
#: Config key: ``max_replan_attempts``
MAX_REPLAN_ATTEMPTS: int = 5

#: Session-wide ceiling on total recovery (replan + debug) LLM calls.
#: Prevents infinite replan/debug loops across a full session.
#: Override via env var AGENT_MAX_TOTAL_RECOVERY or config key ``max_total_recovery_attempts``.
#: Config key: ``max_total_recovery_attempts``
MAX_TOTAL_RECOVERY_ATTEMPTS: int = int(
    __import__("os").environ.get("AGENT_MAX_TOTAL_RECOVERY", "20")
)


def get_agent_loop_constant(key: str, default: int, working_dir: Optional[Path] = None) -> int:
    """Read an integer agent-loop constant from merged config, falling back to *default*.

    Useful for nodes that want config-driven limits without hard-coding values.
    """
    try:
        cfg = load_merged_config(working_dir=working_dir)
        val = cfg.get(key)
        if val is not None:
            return int(val)
    except Exception:
        pass
    return default


def get_small_model(working_dir: Optional[Path] = None) -> Optional[str]:
    """Return a configured 'small_model' string.

    Preference order:
      1. workspace .codingAgent/config.json small_model
      2. active provider small_model entry in providers.json
      3. None
    """
    # 1. workspace override — only when the workspace is explicitly trusted.
    if working_dir is not None and _workspace_config_is_trusted():
        cfg: Dict[str, Any] = {}
        for p in _get_workspace_config_paths(working_dir):
            if p.exists():
                cfg = _deep_merge(cfg, _load_config_file(p))
        if isinstance(cfg, dict) and "small_model" in cfg:
            return cfg.get("small_model")

    # 2. active provider
    try:
        merged = load_merged_config(working_dir=working_dir)
        providers = merged.get("providers") if isinstance(merged, dict) else None
        if isinstance(providers, list):
            for p in providers:
                if isinstance(p, dict) and p.get("active") and "small_model" in p:
                    return p.get("small_model")
    except Exception:
        return None
    return None


# ---------------------------------------------------------------------------
# OP-5: Project-level config — <workdir>/.codingAgent/config.json
#
# Single canonical reader for the workspace config file.  The OP-5 helper
# family (tool overrides / deny_write) was lost from this module in a later
# regression; it is restored here on the canonical ``.codingAgent`` directory
# so every consumer shares one parser and one schema.
# ---------------------------------------------------------------------------

_PROJECT_CONFIG_CACHE: Dict[str, tuple] = {}  # path_str → (mtime, config_dict)


def load_project_config(working_dir: str) -> Dict[str, Any]:
    """Load ``.codingAgent/config.json`` from *working_dir* if it exists.

    Uses mtime-based caching so hot paths only hit disk when the file changes.
    Returns ``{}`` on missing/invalid JSON — callers never need to guard.

    Schema (all fields optional):

    .. code-block:: json

        {
          "tools": {"bash": false, "glob": true},
          "deny_write": ["*.env", "db/migrations/*"]
        }
    """
    path = get_workspace_config_path(working_dir)
    if not path.exists():
        return {}
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return {}
    cached = _PROJECT_CONFIG_CACHE.get(str(path))
    if cached is not None and cached[0] == mtime:
        return cached[1]
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(cfg, dict):
            cfg = {}
        _PROJECT_CONFIG_CACHE[str(path)] = (mtime, cfg)
        return cfg
    except Exception as exc:
        logger.warning("load_project_config: failed to parse %s: %s", path, exc)
        return {}


def get_project_tool_overrides(working_dir: str) -> Dict[str, bool]:
    """Return tool enable/disable overrides from the project config.

    Keys are tool names; values are ``True`` (keep enabled) or ``False``
    (deregister before the next task).  Read from the ``tools`` key.
    """
    raw = load_project_config(working_dir).get("tools", {})
    if not isinstance(raw, dict):
        return {}
    return {str(k): bool(v) for k, v in raw.items()}


def get_project_deny_write_patterns(working_dir: str) -> List[str]:
    """Return path glob patterns that must never be written by the agent.

    Accepts both the top-level ``deny_write`` list and the nested
    ``permissions.deny_write`` list (union), matched against the *relative*
    path of the target file via ``fnmatch.fnmatch``.
    """
    cfg = load_project_config(working_dir)
    patterns: List[str] = []
    top = cfg.get("deny_write")
    if isinstance(top, list):
        patterns.extend(str(p) for p in top if p)
    perms = cfg.get("permissions")
    if isinstance(perms, dict):
        nested = perms.get("deny_write")
        if isinstance(nested, list):
            patterns.extend(str(p) for p in nested if p)
    return patterns
