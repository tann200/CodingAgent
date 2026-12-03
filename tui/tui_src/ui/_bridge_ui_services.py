"""Bridge-side UI services.

Presentation modules must not import ``src.core``, ``src.tools``, or
``src.inference`` directly.  This mixin owns the thin adapters those modules
need: paths, credentials, skills, snapshots, MCP configuration, permission
rules, reasoning effort, and side queries.

All backend modules are resolved lazily so mock mode keeps working when the
project ``src`` package is unavailable.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from ._bridge_protocol import AgentBridgeProtocol

_PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _load_backend_module(dotted_name: str, relative_path: str) -> Any:
    """Import a backend module, bypassing the legacy TUI ``src`` shadow."""
    try:
        return importlib.import_module(dotted_name)
    except Exception:
        pass

    fake_name = "_tui_real_" + dotted_name.replace(".", "_")
    if fake_name in sys.modules:
        return sys.modules[fake_name]

    path = _PROJECT_ROOT / relative_path
    spec = importlib.util.spec_from_file_location(fake_name, str(path))
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load backend module from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[fake_name] = module
    try:
        spec.loader.exec_module(module)  # type: ignore[attr-defined]
    except Exception:
        sys.modules.pop(fake_name, None)
        raise
    return module


def _core_paths() -> Any:
    return _load_backend_module("src.core.paths", "src/core/paths.py")


def _state_field(state: Any, name: str, default: Any) -> Any:
    """Read a manager state field from either a typed object or a dict."""
    if isinstance(state, dict):
        return state.get(name, default)
    return getattr(state, name, default)


def _redact_status_error(text: Any) -> str:
    """Return a redacted error string for status display (fail closed)."""
    raw = str(text) if text else ""
    if not raw:
        return ""
    try:
        redaction = _load_backend_module(
            "src.core.security.redaction", "src/core/security/redaction.py"
        )
        return str(redaction.redact_secrets(raw))
    except Exception:
        return "[redacted]"


def _session_snapshot() -> Any:
    return _load_backend_module(
        "src.core.session_snapshot", "src/core/session_snapshot.py"
    )


def _config_loader() -> Any:
    return _load_backend_module("src.core.config_loader", "src/core/config_loader.py")


def _io_utils() -> Any:
    return _load_backend_module("src.core.io_utils", "src/core/io_utils.py")


class BridgeUiServicesMixin(AgentBridgeProtocol):
    """Backend adapters for code that lives on the UI side of the boundary."""

    # ── Canonical paths ────────────────────────────────────────────────────

    @staticmethod
    def load_core_paths_module() -> Any:
        try:
            return _core_paths()
        except Exception:
            return None

    @staticmethod
    def _core_path(name: str, fallback: Path) -> Path:
        mod = BridgeUiServicesMixin.load_core_paths_module()
        fn = getattr(mod, name, None) if mod is not None else None
        if callable(fn):
            try:
                return Path(fn())
            except Exception:
                pass
        return fallback

    @staticmethod
    def get_data_dir() -> Path:
        fallback = (
            Path.home() / "AppData" / "Local" / "CodingAgent"
            if os.name == "nt"
            else Path.home() / ".coding_agent"
        )
        return BridgeUiServicesMixin._core_path("get_data_dir", fallback)

    @staticmethod
    def get_sessions_dir() -> Path:
        fallback = BridgeUiServicesMixin.get_data_dir() / "sessions"
        return BridgeUiServicesMixin._core_path("get_sessions_dir", fallback)

    @staticmethod
    def get_config_dir() -> Path:
        fallback = (
            Path.home() / "AppData" / "Local" / "CodingAgent"
            if os.name == "nt"
            else Path.home() / ".agent_tui"
        )
        return BridgeUiServicesMixin._core_path("get_config_dir", fallback)

    @staticmethod
    def get_log_dir() -> Path:
        fallback = BridgeUiServicesMixin.get_config_dir() / "logs"
        return BridgeUiServicesMixin._core_path("get_log_dir", fallback)

    @staticmethod
    def load_copilot_auth_module() -> Any:
        """Load GitHub Copilot auth through the bridge boundary."""
        return _load_backend_module(
            "src.core.inference.adapters.github_copilot_auth",
            "src/core/inference/adapters/github_copilot_auth.py",
        )

    @staticmethod
    def get_workspace_config_path(workdir: Any) -> Path:
        """Return the canonical writable workspace config file."""
        return Path(_config_loader().get_workspace_config_path(workdir))

    # ── Provider credentials ───────────────────────────────────────────────

    @staticmethod
    def load_provider_file(config_path: Path) -> list:
        """Read the bundled providers file in either supported top-level shape."""
        path = Path(config_path)
        if not path.exists():
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                return raw
            if isinstance(raw, dict):
                inner = raw.get("providers", [])
                if isinstance(inner, dict):
                    return list(inner.values())
                if isinstance(inner, list):
                    return inner
        except (json.JSONDecodeError, OSError):
            pass
        return []

    @staticmethod
    def write_provider_file(config_path: Path, data: list) -> None:
        """Atomically write the providers file, with a safe local fallback."""
        path = Path(config_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            io_utils = _io_utils()
            if io_utils.atomic_write_json(path, data):
                return
        except Exception:
            pass

        fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2, ensure_ascii=False)
            os.replace(tmp, str(path))
        except Exception:
            try:
                os.unlink(tmp)
            except Exception:
                pass
            raise

    @staticmethod
    def _provider_matches(entry: dict, provider_id: str) -> bool:
        pid = provider_id.lower()
        name = str(entry.get("name") or "").lower()
        ptype = str(entry.get("type") or "").lower()
        return (
            name.replace(" ", "_") == pid
            or ptype.replace(" ", "_") == pid
            or name == pid
            or ptype == pid
        )

    @staticmethod
    def save_provider_credentials(
        provider_id: str,
        api_key: str,
        base_url: Optional[str] = None,
    ) -> None:
        BridgeUiServicesMixin.save_provider_edits([(provider_id, api_key, base_url)])

    @staticmethod
    def save_provider_edits(edits: list[tuple[str, str, Optional[str]]]) -> None:
        """Publish all provider edits from one Settings submission in one write."""
        user_prefs = _load_backend_module("src.core.user_prefs", "src/core/user_prefs.py")
        prefs = user_prefs.UserPrefs.load(strict=True)
        providers = prefs.data.setdefault("providers", {})
        for provider_id, api_key, base_url in edits:
            entry = providers.setdefault(provider_id.lower(), {})
            if api_key:
                entry["api_key"] = api_key
            else:
                entry.pop("api_key", None)
            if base_url:
                entry["base_url"] = base_url
        prefs.save()

    @staticmethod
    def format_active_route_summary(working_dir: Any = None) -> str:
        """Build a read-only summary from the shared effective-route projection."""
        eff = _load_backend_module(
            "src.core.inference.effective_route",
            "src/core/inference/effective_route.py",
        )
        route = eff.build_effective_route(working_dir)
        lines = [
            f"Provider:    {route.provider.value or '(none)'} (from {route.provider.source}, applies: {route.applies.get('provider', 'next run')})",
            f"Model:       {route.model.value or '(default)'} (from {route.model.source}, applies: {route.applies.get('model', 'next run')})",
            f"Destination: {route.destination.value}"
            + (
                f" @ {route.endpoint.value} ({route.endpoint.source})"
                if route.endpoint.value
                else ""
            ),
        ]
        ctx_parts: list[str] = []
        if route.requested_context.value:
            ctx_parts.append(
                f"requested {route.requested_context.value} ({route.requested_context.source}, applies: {route.applies.get('requested_context', 'restart')})"
            )
        if route.served_context:
            ctx_parts.append(f"served {route.served_context}")
        if ctx_parts:
            lines.append(f"Context:     {', '.join(ctx_parts)} tokens")
        if route.policy:
            lines.append(
                f"Policy:      {route.policy.get('tier', '—')} / {route.policy.get('toolset', '—')} "
                f"({route.policy.get('tool_limit', '—')} tools, verify: {route.policy.get('verification_mode', '—')})"
            )
        cred_detail = f": {route.credential.detail}" if route.credential.detail else ""
        lines.append(
            f"Credential:  {route.credential.value} ({route.credential.source}{cred_detail})"
        )
        lines.append(
            f"Permission:  {route.permission_mode.value} ({route.permission_mode.source}) | "
            f"Workspace: {'trusted' if route.trusted else 'untrusted'}"
        )
        if route.error:
            lines.append(f"Config Err:  {route.error}")
        for ig in route.ignored:
            lines.append(f"Ignored:     {ig.key} from {ig.source} ({ig.reason})")
        return "\n".join(lines)

    @staticmethod
    def needs_first_run_setup() -> bool:
        """Return True only when no saved provider/key exists and setup was not skipped."""
        mod = _load_backend_module(
            "src.core.inference.local_setup",
            "src/core/inference/local_setup.py",
        )
        return bool(mod.needs_first_run_setup())

    @staticmethod
    def dismiss_first_run_setup() -> None:
        """Record that the user dismissed optional first-run setup."""
        mod = _load_backend_module(
            "src.core.inference.local_setup",
            "src/core/inference/local_setup.py",
        )
        mod.dismiss_first_run_setup()

    @staticmethod
    def discover_local_setup_runtimes(
        endpoint: Optional[str] = None,
        provider: Optional[str] = None,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Discover reachable local loopback runtimes (never contacts external hosts)."""
        mod = _load_backend_module(
            "src.core.inference.local_setup",
            "src/core/inference/local_setup.py",
        )
        endpoints = None
        if endpoint and endpoint.strip():
            endpoints = [(provider or "ollama", endpoint.strip())]
        runtimes, step = mod.discover_loopback_runtimes(endpoints=endpoints)
        return [r.to_dict() for r in runtimes], step.to_dict()

    @staticmethod
    def verify_local_setup_route(
        *,
        provider: str,
        model: str,
        endpoint: str,
        served_context: Optional[int] = None,
        min_context: int = 8192,
    ) -> dict[str, Any]:
        """Verify capacity and minimal native tool exchange without mutating UserPrefs."""
        mod = _load_backend_module(
            "src.core.inference.local_setup",
            "src/core/inference/local_setup.py",
        )
        cap = mod.inspect_capacity(
            provider=provider,
            model=model,
            endpoint=endpoint,
            served_context=served_context,
            min_context=min_context,
        )
        if not cap.ok:
            return {
                "ok": False,
                "failed_step": cap.step,
                "code": cap.code,
                "detail": cap.detail,
                "remedy": cap.remedy,
                "steps": [cap.to_dict()],
            }
        exch = mod.test_minimal_tool_exchange(
            provider=provider,
            model=model,
            endpoint=endpoint,
        )
        if not exch.ok:
            return {
                "ok": False,
                "failed_step": exch.step,
                "code": exch.code,
                "detail": exch.detail,
                "remedy": exch.remedy,
                "steps": [cap.to_dict(), exch.to_dict()],
            }
        return {
            "ok": True,
            "failed_step": "",
            "code": "",
            "detail": f"{cap.detail} {exch.detail}",
            "remedy": "",
            "steps": [cap.to_dict(), exch.to_dict()],
        }

    @staticmethod
    def commit_local_setup_route(
        *,
        provider: str,
        model: str,
        endpoint: str,
    ) -> dict[str, Any]:
        """Atomically persist a verified local setup route into UserPrefs."""
        mod = _load_backend_module(
            "src.core.inference.local_setup",
            "src/core/inference/local_setup.py",
        )
        return mod.commit_setup_selection(
            provider=provider, model=model, endpoint=endpoint
        ).to_dict()

    @staticmethod
    def create_disposable_setup_sample() -> dict[str, Any]:
        """Create a disposable sample repair workspace in a temporary directory."""
        mod = _load_backend_module(
            "src.core.inference.local_setup",
            "src/core/inference/local_setup.py",
        )
        return mod.create_disposable_sample().to_dict()

    def apply_provider_runtime_settings(
        self, edits: list[tuple[str, str, Optional[str]]]
    ) -> bool:
        """Refresh loaded adapters from a successful save, then probe in the background.

        Persistence stays authoritative. This only copies the saved key/endpoint
        into adapters that are already loaded so the change applies without a
        restart; it never reports a connection by itself.
        """
        try:
            llm_manager = _load_backend_module(
                "src.core.inference.llm_manager", "src/core/inference/llm_manager.py"
            )
            pm = llm_manager.get_provider_manager()
            canonical = llm_manager.canonical_provider
        except Exception:
            return False

        changed = False
        for provider_id, api_key, base_url in edits:
            try:
                adapter = pm.get_provider(canonical(provider_id))
            except Exception:
                adapter = None
            if adapter is None:
                continue
            try:
                if api_key:
                    adapter.api_key = api_key
                if base_url:
                    adapter.base_url = base_url
                provider = getattr(adapter, "provider", None)
                if isinstance(provider, dict) and base_url:
                    # Keep metadata in sync without copying secrets into it.
                    provider["base_url"] = base_url
                changed = True
            except Exception:
                continue

        if changed:
            self.schedule_provider_probe()
        return changed

    def schedule_provider_probe(self) -> bool:
        """Probe configured providers off the UI thread so status can resolve.

        Returns whether a probe was scheduled. Concurrent saves coalesce into a
        single pending probe; nothing here blocks or asserts reachability.
        """
        if getattr(self, "_provider_probe_pending", False):
            return False
        pool = getattr(self, "_thread_pool", None)
        if pool is None:
            return False
        self._provider_probe_pending = True

        def _run_probe() -> None:
            try:
                llm_manager = _load_backend_module(
                    "src.core.inference.llm_manager",
                    "src/core/inference/llm_manager.py",
                )
                provider_loading = _load_backend_module(
                    "src.core.inference.provider_loading",
                    "src/core/inference/provider_loading.py",
                )
                provider_config = _load_backend_module(
                    "src.core.inference.provider_config",
                    "src/core/inference/provider_config.py",
                )
                pm = llm_manager.get_provider_manager()
                cfg_path = llm_manager.resolve_config_path(None)
                raw = json.loads(cfg_path.read_text(encoding="utf-8"))
                entries = provider_loading.load_provider_entries(raw)
                # Layer the just-saved prefs so active/local probe decisions and
                # endpoint metadata match what the adapters will use.
                entries = provider_config.apply_user_prefs_to_providers(
                    entries, llm_manager.canonical_provider
                )
                pm.probe_providers(entries)
            except Exception:
                pass
            finally:
                self._provider_probe_pending = False

        try:
            pool.submit(_run_probe)
        except Exception:
            self._provider_probe_pending = False
            return False
        return True

    @staticmethod
    def load_provider_credentials(
        provider_id: str, config_path: Optional[Path] = None
    ) -> dict[str, Any]:
        result: dict[str, Any] = {}
        try:
            user_prefs = _load_backend_module(
                "src.core.user_prefs", "src/core/user_prefs.py"
            )
            prefs = user_prefs.UserPrefs.load()
            entry = prefs.data.get("providers", {}).get(provider_id.lower(), {})
            result.update(
                {k: entry[k] for k in ("api_key", "base_url") if k in entry and entry[k]}
            )
        except Exception:
            pass

        path = config_path or (BridgeUiServicesMixin._project_root_config_path())
        for entry in BridgeUiServicesMixin.load_provider_file(path):
            if isinstance(entry, dict) and BridgeUiServicesMixin._provider_matches(
                entry, provider_id
            ):
                for key in ("api_key", "base_url"):
                    if key in entry and key not in result:
                        result[key] = entry[key]
                break
        return result

    @staticmethod
    def load_all_credentials(config_path: Optional[Path] = None) -> dict[str, dict]:
        result: dict[str, dict] = {}
        try:
            user_prefs = _load_backend_module(
                "src.core.user_prefs", "src/core/user_prefs.py"
            )
            prefs = user_prefs.UserPrefs.load()
            for pid, entry in prefs.data.get("providers", {}).items():
                creds = {
                    k: entry[k]
                    for k in ("api_key", "base_url")
                    if k in entry and entry[k]
                }
                if creds:
                    result[pid.lower()] = creds
        except Exception:
            pass

        path = config_path or (BridgeUiServicesMixin._project_root_config_path())
        for entry in BridgeUiServicesMixin.load_provider_file(path):
            if not isinstance(entry, dict):
                continue
            pid = str(entry.get("name") or entry.get("type") or "").lower().replace(
                " ", "_"
            )
            creds = {
                k: entry[k] for k in ("api_key", "base_url") if k in entry and entry[k]
            }
            if pid and creds:
                result.setdefault(pid, {}).update(
                    {k: v for k, v in creds.items() if k not in result[pid]}
                )
        return result

    @staticmethod
    def _project_root_config_path() -> Path:
        return _PROJECT_ROOT / "src" / "config" / "providers.json"

    # ── Skills ─────────────────────────────────────────────────────────────

    @staticmethod
    def _agent_brain_loading() -> Any:
        return _load_backend_module(
            "src.core.context.agent_brain_loading",
            "src/core/context/agent_brain_loading.py",
        )

    @staticmethod
    def list_skills(workdir: Any = None) -> dict[str, Any]:
        try:
            return dict(BridgeUiServicesMixin._agent_brain_loading().discover_skills(workdir))
        except Exception:
            return {}

    @staticmethod
    def find_skill(command: str, workdir: Any = None) -> Any:
        try:
            loading = BridgeUiServicesMixin._agent_brain_loading()
            return loading.find_skill_meta(
                command, loading.discover_skills(workdir)
            )
        except Exception:
            return None

    @staticmethod
    def read_skill(meta: Any) -> str:
        return str(BridgeUiServicesMixin._agent_brain_loading().read_skill_content(meta))

    # ── Model/security/permission lookups ──────────────────────────────────

    @staticmethod
    def get_model_context_window(model: str) -> int | None:
        try:
            mod = _load_backend_module(
                "src.core.inference.model_capability_profile",
                "src/core/inference/model_capability_profile.py",
            )
            profile = mod.get_model_profile(str(model))
            value = getattr(profile, "max_context", None) if profile else None
            return int(value) if value else None
        except Exception:
            return None

    @staticmethod
    def is_secret_path(path: Any) -> bool:
        try:
            mod = _load_backend_module(
                "src.core.security.redaction", "src/core/security/redaction.py"
            )
            return bool(mod.is_secret_path(path))
        except Exception:
            return False

    @staticmethod
    def allow_always(tool_name: str) -> bool:
        try:
            mod = _load_backend_module(
                "src.core.orchestration.permission_policy",
                "src/core/orchestration/permission_policy.py",
            )
            policy = mod.get_permission_policy()
            policy.add_rule(
                mod.PermissionRule(pattern=tool_name, behavior=mod.Behavior.ALLOW)
            )
            policy.save()
            return True
        except Exception:
            return False

    # ── Session snapshots ──────────────────────────────────────────────────

    @staticmethod
    def save_session_snapshot(
        *,
        session_id: str,
        task_name: str,
        working_dir: str,
        messages: list[dict[str, Any]],
        message_count: int,
        turn_count: int,
        input_tokens: int,
        output_tokens: int,
        created_at: str,
        timestamp: float,
        git_sha: Optional[str] = None,
        forked_from: Optional[str] = None,
        path: Optional[Path] = None,
    ) -> Path:
        mod = _session_snapshot()
        snapshot = mod.StoredSession(
            version=1,
            session_id=str(session_id),
            task_name=task_name,
            working_dir=working_dir,
            messages=messages,
            message_count=message_count,
            turn_count=turn_count,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            created_at=created_at,
            timestamp=timestamp,
            git_sha=git_sha,
            forked_from=forked_from,
        )
        target = Path(path) if path is not None else (
            BridgeUiServicesMixin.get_sessions_dir() / f"session_{session_id}.json"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        return Path(mod.save_session(snapshot, path=target))

    @staticmethod
    def fork_session_projection(
        data: dict[str, Any], source_name: str, sessions_dir: Path
    ) -> tuple[str, str]:
        fork_id = str(uuid.uuid4())
        now = time.time()
        messages = list(data.get("messages") or [])
        BridgeUiServicesMixin.save_session_snapshot(
            session_id=fork_id,
            task_name=f"[fork] {data.get('task_name', 'session')}",
            working_dir=str(data.get("working_dir", "")),
            messages=messages,
            message_count=int(data.get("message_count") or len(messages)),
            turn_count=int(data.get("turn_count") or 0),
            input_tokens=int(data.get("input_tokens") or 0),
            output_tokens=int(data.get("output_tokens") or 0),
            created_at=str(data.get("created_at") or ""),
            timestamp=now,
            git_sha=data.get("git_sha"),
            forked_from=source_name,
            path=Path(sessions_dir) / f"session_fork_{int(now)}.json",
        )
        return fork_id, f"session_fork_{int(now)}.json"

    def fork_session(self, current_id: str, title: str | None = None) -> str | None:
        """Fork the canonical SQLite session and mirror a redacted projection."""
        orch = getattr(self, "_orchestrator", None)
        store = getattr(orch, "session_store", None) if orch is not None else None
        if store is None or not current_id:
            return None
        with self._history_lock:
            history = list(self.history)
        try:
            existing = set(store.list_sessions())
        except Exception:
            existing = set()
        if current_id not in existing:
            if history and hasattr(store, "add_message"):
                for role, text in history:
                    store.add_message(session_id=current_id, role=str(role), content=str(text))
            elif existing:
                current_id = next(iter(existing))
        fork_id = str(store.fork_session(current_id))
        input_tokens, output_tokens = self.get_usage_totals()
        self.save_session_snapshot(
            session_id=fork_id,
            task_name=f"[fork] {title or current_id}",
            working_dir=str(self.working_dir or ""),
            messages=[{"role": role, "content": text} for role, text in history],
            message_count=len(history),
            turn_count=self.get_turn_count(),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            timestamp=time.time(),
            forked_from=current_id,
        )
        return fork_id

    # ── MCP configuration and git helpers ──────────────────────────────────

    @staticmethod
    def list_mcp_servers(workdir: Any = None) -> list[dict[str, Any]]:
        try:
            return list(_config_loader().get_mcp_servers(working_dir=workdir))
        except Exception:
            return []

    @staticmethod
    def add_mcp_server(name: str, command: list[str], workdir: Any = None) -> Path:
        """Write an MCP server through the canonical config-loader path."""
        return Path(_config_loader().add_workspace_mcp_server(name, list(command), workdir))

    @staticmethod
    def _mcp_status_server(
        name: Any, item: Any, *, client_present: bool = False
    ) -> dict[str, Any]:
        """Normalize one manager server entry; never copy credential fields."""
        connected = (
            bool(_state_field(item, "connected", False))
            if item is not None
            else client_present
        )
        needs_auth = (
            bool(_state_field(item, "needs_auth", False))
            if item is not None
            else False
        )
        raw_error = _state_field(item, "error", "") if item is not None else ""
        if not raw_error:
            raw_error = (
                _state_field(item, "last_error", "") if item is not None else ""
            )
        error = _redact_status_error(raw_error)
        tool_count = 0
        if item is not None:
            try:
                tool_count = int(_state_field(item, "tool_count", 0) or 0)
            except (TypeError, ValueError):
                tool_count = 0
        status = _state_field(item, "status", "") if item is not None else ""
        if not isinstance(status, str) or not status:
            if connected:
                status = "connected"
            elif needs_auth:
                status = "needs_auth"
            elif error:
                status = "failed"
            else:
                status = "disconnected"
        return {
            "name": str(name),
            "status": status,
            "connected": connected,
            "needs_auth": needs_auth,
            "tool_count": tool_count,
            "error": error,
        }

    @staticmethod
    def _mcp_manager_status_snapshot(orchestrator: Any) -> dict[str, Any]:
        """Build a normalized snapshot from an orchestrator's MCP manager.

        Prefer the manager's public ``status_snapshot()`` when available. If it
        is missing or fails, fall back to conservative ``getattr`` reads of
        ``_states`` and ``_clients`` only. Credentials, headers, environment
        values and raw tool output are never copied; error strings are passed
        through the canonical redactor. ``available`` reflects whether a live
        manager state view was obtained, so callers can fall back to
        configuration when it is False.
        """
        empty: dict[str, Any] = {
            "available": False,
            "running": False,
            "servers": [],
        }
        if orchestrator is None:
            return empty

        manager = getattr(orchestrator, "mcp_manager", None) or getattr(
            orchestrator, "_mcp_manager", None
        )
        if manager is None:
            return empty

        snapshot_fn = getattr(manager, "status_snapshot", None)
        if callable(snapshot_fn):
            try:
                raw_snapshot = snapshot_fn()
            except Exception:
                raw_snapshot = None
            if isinstance(raw_snapshot, dict):
                raw_servers = raw_snapshot.get("servers")
                entries = raw_servers if isinstance(raw_servers, list) else []
                return {
                    "available": bool(raw_snapshot.get("available", True)),
                    "running": bool(raw_snapshot.get("running", False)),
                    "servers": [
                        BridgeUiServicesMixin._mcp_status_server(
                            _state_field(entry, "name", ""), entry
                        )
                        for entry in entries
                    ],
                }

        raw_states = getattr(manager, "_states", None)
        raw_clients = getattr(manager, "_clients", None)
        states = raw_states if isinstance(raw_states, dict) else {}
        clients = raw_clients if isinstance(raw_clients, dict) else {}
        if not states and not clients:
            return empty

        servers: list[dict[str, Any]] = []
        running = False
        for name in sorted(set(states) | set(clients), key=str):
            entry = BridgeUiServicesMixin._mcp_status_server(
                name, states.get(name), client_present=name in clients
            )
            servers.append(entry)
            running = running or entry["connected"]

        return {"available": True, "running": running, "servers": servers}

    def mcp_manager_status(self, orchestrator: Any = None) -> dict[str, Any]:
        """Read-only bridge accessor for the live MCP manager status snapshot."""
        if orchestrator is None:
            orchestrator = getattr(self, "_orchestrator", None)
            if orchestrator is None and (
                hasattr(self, "mcp_manager") or hasattr(self, "_mcp_manager")
            ):
                # Tolerate a static-style unbound call with an orchestrator as
                # ``self`` (e.g. ``BridgeUiServicesMixin.mcp_manager_status(orch)``).
                orchestrator = self
        return BridgeUiServicesMixin._mcp_manager_status_snapshot(orchestrator)

    @staticmethod
    def git_diff(workdir: Any) -> dict[str, Any]:
        mod = _load_backend_module("src.tools.git_tools", "src/tools/git_tools.py")
        result = mod.git_diff(workdir=str(workdir))
        return dict(result) if isinstance(result, dict) else {}

    @staticmethod
    def create_worktree_manager(workdir: Any) -> Any:
        mod = _load_backend_module(
            "src.core.orchestration.git_worktree_manager",
            "src/core/orchestration/git_worktree_manager.py",
        )
        return mod.GitWorktreeManager(workdir)

    # ── Reasoning effort and model routing ─────────────────────────────────

    @staticmethod
    def reasoning_status() -> tuple[str, int | None]:
        mod = _load_backend_module(
            "src.core.inference.thinking_utils",
            "src/core/inference/thinking_utils.py",
        )
        current = mod.get_active_reasoning_effort()
        label = current.value if current is not None else "unset (tier default)"
        budget = mod.reasoning_budget_tokens(current) if current is not None else None
        return str(label), budget

    @staticmethod
    def set_reasoning_effort(value: str) -> tuple[str, int | None]:
        mod = _load_backend_module(
            "src.core.inference.thinking_utils",
            "src/core/inference/thinking_utils.py",
        )
        resolved = mod.set_active_reasoning_effort(value)
        return str(resolved.value), mod.reasoning_budget_tokens(resolved)

    @staticmethod
    def redact_secrets(text: str) -> str:
        mod = _load_backend_module(
            "src.core.security.redaction",
            "src/core/security/redaction.py",
        )
        return str(mod.redact_secrets(text))

    @staticmethod
    def build_doctor_markup(workdir: Any) -> str:
        from types import SimpleNamespace

        mod = _load_backend_module(
            "src.cli.doctor_cmd",
            "src/cli/doctor_cmd.py",
        )
        args = SimpleNamespace(
            workdir=workdir,
            provider=None,
            model=None,
            endpoint=None,
            validate_tools=False,
            json=False,
        )
        diag = mod.build_doctor_diagnosis(args)
        from ._doctor_markup import format_doctor_tui_markup

        return str(format_doctor_tui_markup(diag))

    @staticmethod
    def list_all_skills(workdir: Any) -> list[dict[str, Any]]:
        mod = _load_backend_module(
            "src.cli.skill_cmd",
            "src/cli/skill_cmd.py",
        )
        return list(mod.list_all_skills(workdir=workdir))

    @staticmethod
    def get_skill_metadata(skill_name: str, workdir: Any) -> Any:
        mod = _load_backend_module(
            "src.cli.skill_cmd",
            "src/cli/skill_cmd.py",
        )
        return mod.get_skill_metadata(skill_name, workdir=workdir)

    def publish_model_routing(
        self, provider: str, selected: str, available_models: list[str]
    ) -> None:
        mod = _load_backend_module(
            "src.core.messaging.event_types", "src/core/messaging/event_types.py"
        )
        event = mod.ModelRouting(
            provider=provider,
            selected=selected,
            available_models=available_models,
        )
        self.publish_typed(event)
