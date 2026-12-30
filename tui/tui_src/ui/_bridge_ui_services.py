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
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from ._bridge_protocol import AgentBridgeProtocol
from ._bridge_provider_services import BridgeProviderServicesMixin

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


class BridgeUiServicesMixin(BridgeProviderServicesMixin, AgentBridgeProtocol):
    """Backend adapters for code that lives on the UI side of the boundary."""

    # ── Canonical paths ────────────────────────────────────────────────────

    def stopped_work(self) -> str:
        """What a run left that was killed in this project; it becomes unfinished work."""
        from src.core.orchestration.stopped_runs import take_up_stopped_runs

        try:
            return take_up_stopped_runs(Path(str(getattr(self, "working_dir", None) or ".")))
        except Exception:  # noqa: BLE001 -- the start of the window comes first
            return ""

    def unfinished_work(self, words: str) -> tuple[Optional[str], str]:
        """The follow-up task that *words* ask for, or ``None`` and a text to show."""
        from src.core.orchestration.unfinished import answer

        self.stopped_work()
        return answer(Path(str(getattr(self, "working_dir", None) or ".")), words)

    @staticmethod
    def load_core_paths_module() -> Any:
        try:
            return _core_paths()
        except Exception:
            return None

    @staticmethod
    def load_redaction_module() -> Any:
        """SEC23-M7: load the redaction module through the bridge boundary.

        Presentation modules (e.g. ``ui/logging.py``'s redacting filter and
        the pre-redacted log call sites) need ``redact_secrets`` but may not
        import ``src.core`` directly — the boundary guard forbids it.
        Returns None on failure so callers can fail closed.
        """
        try:
            return _load_backend_module(
                "src.core.security.redaction", "src/core/security/redaction.py"
            )
        except Exception:
            return None

    @staticmethod
    def recent_projects() -> list[str]:
        return list(_load_backend_module("src.core.recent_projects", "src/core/recent_projects.py").recent_projects())

    @staticmethod
    def nearby_projects() -> list[str]:
        return list(_load_backend_module("src.core.recent_projects", "src/core/recent_projects.py").nearby_projects())

    @staticmethod
    def is_project(folder: Path) -> bool:
        return bool(_load_backend_module("src.core.recent_projects", "src/core/recent_projects.py").is_project(folder))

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
    def get_autonomy_state() -> tuple[bool, bool]:
        """TG-8: effective ``(autonomous, permissive)`` approval-policy state.

        Read from live core state (not a config echo) so env/config
        precedence renders truthfully in the TUI.  Backend access stays
        inside the bridge boundary (TUI boundary guard).
        """
        from src.tools.tools_config import (
            autonomous_permissive_enabled,
            is_autonomous,
        )

        try:
            return bool(is_autonomous()), bool(autonomous_permissive_enabled())
        except Exception:
            return False, False

    @staticmethod
    def apply_autonomy_settings(autonomous: bool, permissive: bool) -> None:
        """TG-8: apply the autonomy switches to core state (best effort)."""
        from src.tools.tools_config import set_autonomous, set_autonomous_permissive

        try:
            set_autonomous(bool(autonomous))
            set_autonomous_permissive(bool(permissive))
        except Exception:
            pass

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

    # Provider credentials, local setup, and runtime probe helpers live in
    # BridgeProviderServicesMixin (_bridge_provider_services.py).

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
    def is_secret_path(path: Any) -> bool:
        try:
            mod = _load_backend_module(
                "src.core.security.redaction", "src/core/security/redaction.py"
            )
            return bool(mod.is_secret_path(path))
        except Exception:
            # Fail closed: treat path as secret if redaction module fails to load.
            return True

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

    @staticmethod
    def redact_secrets(text: str) -> str:
        mod = _load_backend_module(
            "src.core.security.redaction", "src/core/security/redaction.py"
        )
        return str(mod.redact_secrets(text))

    # ── Session snapshots ──────────────────────────────────────────────────

    def export_transcript(self, redacted_text: str) -> Path:
        """Publish a complete mode-0600 file or leave no transcript behind."""
        import tempfile

        if self.private_session():
            raise PermissionError("Export disabled in private mode")
        directory = self.get_data_dir()
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / f"export_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}.md"
        handle = tempfile.NamedTemporaryFile(
            dir=directory, suffix=".md.tmp", mode="w", encoding="utf-8", delete=False
        )
        temp = Path(handle.name)
        try:
            with handle as out:
                out.write(redacted_text)
                out.flush()
                os.fsync(out.fileno())
            os.replace(temp, target)
        finally:
            temp.unlink(missing_ok=True)
        return target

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
            path=Path(sessions_dir) / f"session_fork_{fork_id}.json",
        )
        return fork_id, f"session_fork_{fork_id}.json"

    def saved_messages(self, path: Path, data: dict[str, Any]) -> list[dict]:
        """Check the selected projection against the active workspace and store."""
        sid = _session_snapshot()._validate_session_id(data.get("session_id"))
        if self.private_session() or self._agent_running:
            raise ValueError("Saved sessions unavailable in private mode or during a turn")
        if not data.get("working_dir") or Path(data["working_dir"]).resolve() != Path(self.working_dir).resolve():
            raise ValueError("Open the saved workspace first")
        if path.name != f"session_{sid}.json" or path.is_symlink() or not path.is_file():
            raise ValueError("Missing or invalid session")
        import json
        if json.loads(path.read_text(encoding="utf-8")) != data:
            raise ValueError("Session changed; reopen the list")
        return self._orchestrator.session_store.get_messages(sid)

    def fork_saved(self, path: Path, data: dict[str, Any]) -> str:
        messages = self.saved_messages(path, data)
        return self._fork_messages(data, messages, path.parent)

    def _fork_messages(self, data: dict[str, Any], messages: list[dict], directory: Path) -> str:
        if not messages:
            raise ValueError("Missing session history")
        store = self._orchestrator.session_store
        sid = data["session_id"]
        fork_id = store.fork_session(sid)
        try:
            self.save_session_snapshot(
                session_id=fork_id, task_name=f"[fork] {data.get('task_name', 'session')}",
                working_dir=self.working_dir, messages=messages, message_count=len(messages),
                turn_count=sum(m["role"] == "user" for m in messages),
                input_tokens=int(data.get("input_tokens") or 0), output_tokens=int(data.get("output_tokens") or 0),
                created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                timestamp=time.time(), forked_from=sid, git_sha=data.get("git_sha"),
                path=directory / f"session_{fork_id}.json",
            )
        except Exception:
            store.delete_session(fork_id)
            raise
        return fork_id

    def delete_saved(self, path: Path, data: dict[str, Any]) -> None:
        self.saved_messages(path, data)
        sid = data["session_id"]
        if sid == self.app._session_id:
            raise ValueError("Start a new session before deleting the active session")
        store = self._orchestrator.session_store
        trash = path.parent / "trash"
        if trash.is_symlink():
            raise ValueError("Invalid trash directory")
        trash.mkdir(exist_ok=True)
        target = trash / f"{path.stem}_{uuid.uuid4().hex}.json"
        path.rename(target)
        try:
            store.delete_session(sid)
            if sid in store.list_sessions():
                raise RuntimeError("Session deletion incomplete")
        except Exception:
            target.rename(path)
            raise

    def fork_session(self, current_id: str, title: str | None = None) -> str | None:
        """Fork the canonical SQLite session and mirror a redacted projection."""
        orch = getattr(self, "_orchestrator", None)
        store = getattr(orch, "session_store", None) if orch is not None else None
        if store is None or not current_id or self.private_session() or self._agent_running:
            return None
        with self._history_lock:
            history = list(self.history)
        if current_id not in store.list_sessions():
            if history and hasattr(store, "add_message"):
                for role, text in history:
                    store.add_message(session_id=current_id, role=str(role), content=str(text))
            else:
                return None
        input_tokens, output_tokens = self.get_usage_totals()
        return self._fork_messages(
            {"session_id": current_id, "task_name": title or current_id,
             "input_tokens": input_tokens, "output_tokens": output_tokens},
            store.get_messages(current_id), self.get_sessions_dir(),
        )

    # ── MCP configuration and git helpers ──────────────────────────────────

    @staticmethod
    def list_mcp_servers(workdir: Any = None) -> list[dict[str, Any]]:
        try:
            return list(_config_loader().get_mcp_servers(working_dir=workdir))
        except Exception:
            return []

    @staticmethod
    def approve_project(workdir: Any, yes: bool) -> str:
        """What is new or changed in the project, or, after a yes, that it is allowed."""
        from src.core.security.project_approval import approve, waiting_in_words

        try:
            lines = waiting_in_words(workdir)
            if yes and lines:
                approve(workdir)
                return "Allowed. It is used from the next start on:\n  " + "\n  ".join(lines)
        except (OSError, ValueError) as exc:
            return f"Could not read the approvals: {exc}"
        if not lines:
            return "Nothing in this project waits for an approval."
        return "New or changed in this project, and off:\n  " + "\n  ".join(lines) + "\n\nType /mcp approve yes to allow it."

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
    def test_notes_text(workdir: Any) -> str:
        """The test notes of the last run in a project (S4); "" when there are none."""
        mod = _load_backend_module(
            "src.core.security.change_review.test_notes",
            "src/core/security/change_review/test_notes.py",
        )
        return mod.read_latest(Path(str(workdir))) or ""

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

    @staticmethod
    def run_security_scan(
        workdir: Any,
        *,
        action: str = "all",
        path: str = ".",
        include_external: bool = False,
    ) -> dict[str, Any]:
        mod = _load_backend_module(
            "src.core.security.static_scanner",
            "src/core/security/static_scanner.py",
        )
        result = mod.run_security_scan(
            workdir=Path(workdir or "."),
            action=action,
            path=path,
            include_external=include_external,
        )
        return dict(result) if isinstance(result, dict) else {"status": "error", "error": "scan failed"}

    @staticmethod
    def rollback_snapshot(
        workdir: Any,
        snapshot_id: str,
        *,
        force: bool = False,
        current_revision: int | None = None,
        paths: list[str] | None = None,
    ) -> dict[str, Any]:
        mod = _load_backend_module(
            "src.core.orchestration.rollback_manager",
            "src/core/orchestration/rollback_manager.py",
        )
        mgr = mod.RollbackManager(Path(workdir or "."))
        result = mgr.rollback(snapshot_id, paths=paths, force=force, current_revision=current_revision)
        return dict(result) if isinstance(result, dict) else {"ok": False, "error": "rollback failed"}

    @staticmethod
    def preview_rollback_snapshot(
        workdir: Any,
        snapshot_id: str,
        *,
        current_revision: int | None = None,
        paths: list[str] | None = None,
    ) -> dict[str, Any]:
        mod = _load_backend_module(
            "src.core.orchestration.rollback_manager",
            "src/core/orchestration/rollback_manager.py",
        )
        mgr = mod.RollbackManager(Path(workdir or "."))
        result = mgr.preview_rollback(snapshot_id, paths=paths, current_revision=current_revision)
        return dict(result) if isinstance(result, dict) else {"ok": False, "error": "preview failed"}

    @staticmethod
    def list_snapshots(workdir: Any) -> list[dict[str, Any]]:
        mod = _load_backend_module(
            "src.core.orchestration.rollback_manager",
            "src/core/orchestration/rollback_manager.py",
        )
        mgr = mod.RollbackManager(Path(workdir or "."))
        items = mgr.list_snapshots()
        if not isinstance(items, list):
            return []
        out: list[dict[str, Any]] = []
        for it in items:
            if isinstance(it, dict):
                out.append(dict(it))
        return out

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

    @staticmethod
    def security_project(workdir: Any, entry: dict[str, Any] | str | None = None, *, review: bool = False) -> Any:
        """S7: the project's security entry — or, with *review*, the review text of *entry* as folder."""
        if review:
            mod = _load_backend_module("src.cli.review_cmd", "src/cli/review_cmd.py")
            return str(mod.security_review_text(entry if isinstance(entry, str) else None, workdir))
        mod = _load_backend_module(
            "src.core.security.change_review.profiles", "src/core/security/change_review/profiles.py"
        )
        if entry is not None and not isinstance(entry, str):
            mod.change_project_security(workdir, entry)
        stored = mod.project_entry(workdir)
        return {
            "saved": True,
            "entry": stored if isinstance(stored, dict) else {},
            "suggestion": str(mod.suggest_profile(workdir) or ""),
            "profiles": [str(one.get("id", "")) for one in mod.profiles()],
        }
