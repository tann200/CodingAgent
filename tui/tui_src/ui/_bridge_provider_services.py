"""Bridge-side provider credential, setup, and runtime-probe services.

Extracted from ``_bridge_ui_services.py`` so every TUI bridge module stays
cohesive and well below the module-size ceiling while ``BridgeUiServicesMixin``
preserves its full public static/instance API.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Optional, Sequence

from ._bridge_protocol import AgentBridgeProtocol
from .logging import get_logger


def _services_mod() -> Any:
    from . import _bridge_ui_services as _mod

    return _mod


logger = get_logger("bridge")

class BridgeProviderServicesMixin(AgentBridgeProtocol):
    """Provider credentials, local setup workflow, and runtime probe helpers."""

    @staticmethod
    def load_provider_file(config_path: Path) -> list:
        """Read the providers file and normalize to flat snake_case entries.

        The canonical on-disk shape is the nested
        ``{"providers": {<id>: {"options": {...}, "models": {...}}}}`` form;
        ``provider_schema`` converts it to the flat internal list.  A bare
        single-provider dict is accepted as a one-entry list.  Unreadable or
        legacy flat-array payloads fail closed to an empty list.
        """
        path = Path(config_path)
        if not path.exists():
            return []
        try:
            from src.core.inference.provider_schema import load_providers_file

            data = load_providers_file(path)
            if isinstance(data, list):
                return data
            return []
        except Exception:
            return []

    @staticmethod
    def write_provider_file(config_path: Path, data: list) -> None:
        """Serialize flat entries into the canonical nested shape and write.

        Atomic write is preferred; falls back to a direct overwrite.
        """
        path = Path(config_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload: Any
        try:
            from src.core.inference.provider_schema import serialize_providers_payload

            entries = data if isinstance(data, list) else [data]
            payload = serialize_providers_payload(entries)
        except Exception:
            payload = data
        try:
            io_utils = _services_mod()._io_utils()
            if io_utils.atomic_write_json(path, payload):
                return
        except Exception:
            pass

        fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2, ensure_ascii=False)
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
        BridgeProviderServicesMixin.save_provider_edits([(provider_id, api_key, base_url)])

    @staticmethod
    def save_provider_edits(
        edits: list[tuple[str, str, Optional[str]]], *, route: tuple[str, str] | None = None,
    ) -> None:
        """Publish all provider edits from one Settings submission in one write.
        S8 review, point 2: through the one locked read-modify-write — the
        edits and the route are applied to the file's fresh content, so a
        concurrent save of another part of the file is not overwritten."""
        user_prefs = _services_mod()._load_backend_module(
            "src.core.user_prefs", "src/core/user_prefs.py"
        )

        def _apply(data: dict) -> dict:
            if route:
                data["selected_model_provider"], data["selected_model_name"] = route
            providers = data.setdefault("providers", {})
            for provider_id, api_key, base_url in edits:
                entry = providers.setdefault(provider_id.lower(), {})
                if api_key:
                    entry["api_key"] = api_key
                elif not base_url:
                    entry.pop("api_key", None)
                if base_url:
                    entry["base_url"] = base_url
            return data

        user_prefs.update_prefs(_apply, strict=True)

    @staticmethod
    def format_active_route_summary(working_dir: Any = None) -> str:
        """Build a read-only summary from the shared effective-route projection."""
        eff = _services_mod()._load_backend_module(
            "src.core.inference.effective_route",
            "src/core/inference/effective_route.py",
        )
        from src.core.inference.context_in_use import in_words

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
        if context := in_words(route.to_dict()["context"]):
            lines.append(f"Context:     {context}")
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
        mod = _services_mod()._load_backend_module(
            "src.core.inference.local_setup",
            "src/core/inference/local_setup.py",
        )
        return bool(mod.needs_first_run_setup())

    @staticmethod
    def dismiss_first_run_setup() -> None:
        """Record that the user dismissed optional first-run setup."""
        mod = _services_mod()._load_backend_module(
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
        mod = _services_mod()._load_backend_module(
            "src.core.inference.local_setup",
            "src/core/inference/local_setup.py",
        )
        endpoints = None
        if endpoint and endpoint.strip():
            endpoints = [(provider or "llama_server", endpoint.strip())]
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
        mod = _services_mod()._load_backend_module(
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
        mod = _services_mod()._load_backend_module(
            "src.core.inference.local_setup",
            "src/core/inference/local_setup.py",
        )
        return mod.commit_setup_selection(
            provider=provider, model=model, endpoint=endpoint
        ).to_dict()

    @staticmethod
    def create_disposable_setup_sample() -> dict[str, Any]:
        """Create a disposable sample repair workspace in a temporary directory."""
        mod = _services_mod()._load_backend_module(
            "src.core.inference.local_setup",
            "src/core/inference/local_setup.py",
        )
        return mod.create_disposable_sample().to_dict()

    def apply_provider_runtime_settings(
        self, edits: list[tuple[str, str, Optional[str]]]
    ) -> bool:
        """Refresh loaded adapters from a successful save, then probe in the background."""
        try:
            llm_manager = _services_mod()._load_backend_module(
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
                    provider["base_url"] = base_url
                changed = True
            except Exception:
                continue

        if changed:
            self.schedule_provider_probe([canonical(edit[0]) for edit in edits])
        return changed

    def schedule_provider_probe(self, also: Sequence[str] = ()) -> bool:
        """Probe configured providers off the UI thread so status can resolve."""
        if getattr(self, "_provider_probe_pending", False):
            return False
        pool = getattr(self, "_thread_pool", None)
        if pool is None:
            return False
        self._provider_probe_pending = True

        def _run_probe() -> None:
            try:
                svc = _services_mod()
                llm_manager = svc._load_backend_module(
                    "src.core.inference.llm_manager",
                    "src/core/inference/llm_manager.py",
                )
                provider_loading = svc._load_backend_module(
                    "src.core.inference.provider_loading",
                    "src/core/inference/provider_loading.py",
                )
                provider_config = svc._load_backend_module(
                    "src.core.inference.provider_config",
                    "src/core/inference/provider_config.py",
                )
                pm = llm_manager.get_provider_manager()
                cfg_path = llm_manager.resolve_config_path(None)
                raw = json.loads(cfg_path.read_text(encoding="utf-8"))
                entries = provider_loading.load_provider_entries(raw)
                entries = provider_config.apply_user_prefs_to_providers(
                    entries, llm_manager.canonical_provider
                )
                pm.probe_providers(entries, also)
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
        path = config_path or BridgeProviderServicesMixin._project_root_config_path()
        try:
            pc = _services_mod()._load_backend_module(
                "src.core.inference.provider_config",
                "src/core/inference/provider_config.py",
            )
            return dict(pc.load_provider_credentials(provider_id, config_path=path))
        except Exception:
            return {}

    @staticmethod
    def load_all_credentials(config_path: Optional[Path] = None) -> dict[str, dict]:
        path = config_path or BridgeProviderServicesMixin._project_root_config_path()
        try:
            pc = _services_mod()._load_backend_module(
                "src.core.inference.provider_config",
                "src/core/inference/provider_config.py",
            )
            return dict(pc.load_all_credentials(config_path=path))
        except Exception:
            return {}

    @staticmethod
    def _project_root_config_path() -> Path:
        return _services_mod()._PROJECT_ROOT / "src" / "config" / "providers.json"

    # ── TUI-7: one list of models, and servers that the user adds ──────────

    @staticmethod
    def active_provider_name() -> str:
        from src.core.inference.llm_manager import get_provider_manager

        return str(get_provider_manager().get_active_provider_name() or "")

    @staticmethod
    def model_choices(current: str = "", *, online: bool) -> list[Any]:
        """Rows for the list of models. With *online* the servers are asked, so not on the thread of the window."""
        from src.core.inference.model_choices import model_choices

        return model_choices(current) if online else model_choices(current, ask=None)

    @staticmethod
    def is_local_address(address: str) -> bool:
        """A server on this computer or in the own network needs no key, whatever its name is."""
        from src.core.inference.server_context import is_local_server

        return bool(address) and is_local_server(address)

    def context_in_use(self, provider: str = "", model: str = "") -> tuple[int, str]:
        """The size that a run has now, and where it comes from. Every part of the window shows this one."""
        from src.core.inference.effective_route import build_effective_route

        field = build_effective_route(getattr(self, "_working_dir", None), provider=provider or None, model=model or None).context
        return (int(field.value) if field.value.isdigit() else 0), field.detail

    @staticmethod
    def context_limit(provider: str, model: str) -> int:
        from src.core.inference.own_providers import context_limits

        return context_limits(provider).get(model, 0)

    @staticmethod
    def save_context_limit(provider: str, model: str, limit: int) -> dict[str, int]:
        from src.core.inference.llm_manager import get_provider_manager
        from src.core.inference.own_providers import context_limits, save_context_limit

        save_context_limit(provider, model, limit)
        limits = context_limits(provider)
        entry = getattr(get_provider_manager().get_provider(provider), "provider", None)
        if isinstance(entry, dict):
            entry["model_context_limits"] = limits
        return limits

    def refresh_context_size(self, limits: dict[str, int] | None = None) -> None:
        """Ask the server, in the background, how much context the model in use has, and show it."""
        adapter = getattr(getattr(self, "_orchestrator", None), "adapter", None)
        pool, ask = getattr(self, "_thread_pool", None), getattr(adapter, "get_loaded_context_length", None)
        entry = getattr(adapter, "provider", None)
        if limits is not None and isinstance(entry, dict):  # the agent may hold another copy than the list of providers
            entry["model_context_limits"] = limits
        if pool is None or not callable(ask):
            return

        def work() -> None:
            try:
                provider = BridgeProviderServicesMixin.active_provider_name()
                size = ask()
                if isinstance(size, int) and size > 0:
                    self._schedule_callback(self._on_provider_context_window, {"context_window": size, "provider": provider})
                else:  # the size of the model before must not stay
                    self._schedule_callback(self._on_no_context_size)
            except Exception as exc:
                logger.debug("no context size: %s", type(exc).__name__)

        pool.submit(work)

    def _on_no_context_size(self) -> None:
        from src.core.inference.provider_context import set_active_context_length

        set_active_context_length(0)
        self._seed_context_window_from_config()

    @staticmethod
    def own_server(key: str) -> dict[str, Any]:
        from src.core.inference.own_providers import own_server

        return own_server(key)

    @staticmethod
    def ask_server(address: str, api_key: str = "", key: str = "") -> Any:
        """Ask for the models. Without a typed key the stored one of the server *key* is used, at its own address only."""
        from src.core.inference.own_providers import ask_server, same_server

        if key and not api_key:
            saved = BridgeProviderServicesMixin.load_provider_credentials(key)
            if same_server(address, str(saved.get("base_url") or "")):
                api_key = str(saved.get("api_key") or "")
        return ask_server(address, api_key)

    @staticmethod
    def save_own_server(name: str, address: str, api_key: str, models: list[str], replaces: str = "") -> str:
        """Store the server and make it usable at once. Raises ValueError with words for the user, or OSError."""
        from src.core.inference.llm_manager import get_provider_manager
        from src.core.inference.own_providers import save_own

        key = save_own(name, address, api_key, models, replaces=replaces)
        for changed in {key, replaces} - {""}:
            get_provider_manager().reload_provider(changed)
        return key

    @staticmethod
    def remove_own_server(key: str) -> None:
        from src.core.inference.llm_manager import get_provider_manager
        from src.core.inference.own_providers import remove_own

        remove_own(key)
        get_provider_manager().reload_provider(key)

    # ── TUI-3: start with a model that the server has ──────────────────────

    def prepare_first_message(self) -> None:
        """Do now, in the background, what the first message would wait for: the index and the parts of the agent."""
        import os
        import threading

        folder = self.working_dir or os.getcwd()
        if os.getenv("CODINGAGENT_DISABLE_BACKGROUND_PROBES") == "1":
            return

        def work() -> None:
            try:
                import src.core.orchestration.graph.builder  # noqa: F401
                from src.core.orchestration.graph.nodes.repo_context import prepare_repo_index

                prepare_repo_index(folder)
            except Exception as exc:
                logger.debug("nothing was prepared: %s", exc)

        threading.Thread(target=work, name="prepare", daemon=True).start()

    def schedule_served_model_check(self) -> bool:
        """After the start, ask the active local server for its models.

        The question runs on the thread pool, so the window appears before
        the server answers.  ``setup_subscriptions`` calls it once per app.
        """
        if getattr(self, "_served_model_check_pending", False):
            return False
        pool = getattr(self, "_thread_pool", None)
        if pool is None:
            return False
        self._served_model_check_pending = True

        def _run_check() -> None:
            try:
                from ._bridge_find_server import look_for_a_server

                self._check_served_model()
                look_for_a_server(self)
            except Exception as exc:
                logger.debug("no server was looked for: %s", type(exc).__name__)
            finally:
                self._served_model_check_pending = False

        try:
            pool.submit(_run_check)
        except Exception:
            self._served_model_check_pending = False
            return False
        return True

    def _check_served_model(self) -> None:
        """The worker half of TUI-3: ask, decide with ``choose``, hand over.

        The saved model on the server means nothing happens.  No answer, an
        empty list or a server on the internet means nothing happens too.
        The decision is made with ``served_model.choose`` — one set of rules.
        """
        try:
            svc = _services_mod()
            llm_manager = svc._load_backend_module(
                "src.core.inference.llm_manager", "src/core/inference/llm_manager.py"
            )
            served_model = svc._load_backend_module(
                "src.core.inference.served_model", "src/core/inference/served_model.py"
            )
            manager = llm_manager.get_provider_manager()
            adapter = manager.get_active_adapter()
            if adapter is None:
                return
            wanted = str(getattr(adapter, "default_model", None) or "").strip()
            if not wanted:
                return
            served = served_model.served_names(adapter)
            if not served:
                return
            chosen, note = served_model.choose(wanted, served, False)
            if not note:
                return  # the saved model is on the server
            provider = str(manager.get_active_provider_name() or "")
            self._schedule_callback(
                self._apply_served_model, chosen, wanted, note, served, provider
            )
        except Exception:
            pass

    def _apply_served_model(
        self, chosen: str, wanted: str, note: str, served: list, provider: str
    ) -> None:
        """The UI half of TUI-3: re-check the traps, then use or only tell.

        A task that runs already keeps its model, and a model the user chose
        while the question ran throws the answer away.
        """
        try:
            if getattr(self, "_agent_running", False):
                return
            svc = _services_mod()
            llm_manager = svc._load_backend_module(
                "src.core.inference.llm_manager", "src/core/inference/llm_manager.py"
            )
            adapter = llm_manager.get_provider_manager().get_active_adapter()
            if adapter is None:
                return
            if str(getattr(adapter, "default_model", None) or "").strip() != wanted:
                return  # the user chose a model while the question ran
            if chosen != wanted:
                # Use it for this session; the saved choice stays as it is.
                event_types = svc._load_backend_module(
                    "src.core.messaging.event_types", "src/core/messaging/event_types.py"
                )
                self.publish_typed(
                    event_types.ModelRouting(
                        provider=provider,
                        selected=chosen,
                        available_models=list(served),
                        persist=False,
                    )
                )
            from tui.tui_src.ui.bus import NotificationEvent

            self._post(
                NotificationEvent(
                    level="warning" if chosen == wanted else "info",
                    message=note.replace("Choose one with --model:", "Choose one with /model:"),
                )
            )
        except Exception:
            pass
