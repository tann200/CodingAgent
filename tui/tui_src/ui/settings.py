import json
import logging
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional


logger = logging.getLogger("settings")


# Cross-platform config directory — prefer core.paths.get_config_dir() when available
def _get_config_dir() -> Path:
    # Use the centralized loader which resolves src/core/paths when available
    from ._core_paths_loader import get_config_dir as _get_config_dir_helper

    return _get_config_dir_helper()


CONFIG_DIR = None  # type: ignore[assignment]
CONFIG_FILE = None  # type: ignore[assignment]

_OLD_ROLES = ("lead_architect_", "full_stack_engineer_", "qa_lead_")
AGENTS = [
    {"id": "operational", "label": "Model"},
    {"id": "strategic", "label": "Model for plan mode (none: the same)"},
]

TEXTUAL_THEMES = [
    "textual-dark",
    "textual-light",
    "nord",
    "gruvbox",
    "catppuccin-mocha",
    "dracula",
    "tokyo-night",
    "monokai",
    "flexoki",
    "solarized-dark",
    "solarized-light",
    "rose-pine",
    "rose-pine-moon",
    "atom-one-dark",
    "atom-one-light",
    "catppuccin-latte",
    "catppuccin-frappe",
    "catppuccin-macchiato",
    "rose-pine-dawn",
    "textual-ansi",
]

DEFAULTS: Dict[str, Any] = {
    "theme": "textual-dark",
    "default_provider": "none",
    "default_model": "none",
    "operational_provider": "none",
    "operational_model": "none",
    "strategic_provider": "none",
    "strategic_model": "none",
    "console_visible": False,
    "sidebar_visible": True,
    "context_window": 32000,
    "active_mode": "operational",
    # GAP-CONFIG-1: diff render style — "side-by-side" or "inline"
    "diff_style": "side-by-side",
    # GAP-CONFIG-2: mouse/keyboard scroll speed (lines per tick, 1–10)
    "scroll_speed": 3,
    # GAP-CONFIG-3: conceal sensitive values (API keys, tokens) in TUI output
    "conceal_sensitive": True,
    # TG-8: autonomy switches. Canonical persistence is the user config.json
    # (the core config chain reads it); these keys mirror the values in
    # settings.json for TUI display/prefill only.
    "autonomous": False,
    "autonomous_permissive": False,
}


class SettingsStore:
    def __init__(self, path: Optional[Path] = None):
        # Compute config file lazily via the TUI loader to avoid import-time
        # package-relative imports when conftest aliases tui modules to src.ui.
        if path:
            self._path = path
        else:
            try:
                cfg_dir = _get_config_dir()
            except Exception:
                # Fall back to legacy location
                cfg_dir = Path.home() / ".agent_tui"
            cfg_dir.mkdir(parents=True, exist_ok=True)
            self._path = Path(cfg_dir) / "settings.json"
        self._data: Dict[str, Any] = {}
        self._available_providers: List[Dict[str, Any]] = []
        self.load()

    def load(self) -> None:
        self._data = dict(DEFAULTS)
        self.saved_context_window: int | None = None
        if self._path.exists():
            try:
                with open(self._path, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                if isinstance(saved, dict):
                    # The model of the old role "Lead Architect" was the one the tasks ran with.
                    for key in ("provider", "model"):
                        if f"lead_architect_{key}" in saved:
                            saved.setdefault(f"operational_{key}", saved[f"lead_architect_{key}"])
                    self._data.update({k: v for k, v in saved.items() if not k.startswith(_OLD_ROLES)})
                    window = saved.get("context_window")
                    if isinstance(window, int) and window > 0:
                        self.saved_context_window = window
                else:
                    logger.warning(
                        "settings.json: expected dict, got %s — ignoring",
                        type(saved).__name__,
                    )
            except json.JSONDecodeError as e:
                logger.warning("settings.json: invalid JSON — ignoring: %s", e)
            except OSError as e:
                logger.warning("settings.json: read error — ignoring: %s", e)

    def save(
        self, updates: Optional[Dict[str, Any]] = None, *,
        save_providers: Callable[[], bool] | None = None,
    ) -> bool:
        """Stage display edits before committing separate provider preferences."""
        candidate = {**self._data, **(updates or {})}
        pending: Path | None = None
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            if self._path.exists() and not self._path.is_file():
                return False
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self._path.parent, delete=False,
            ) as f:
                pending = Path(f.name)
                json.dump(candidate, f, indent=2)
            if save_providers and not save_providers():
                return False
            pending.replace(self._path)
            pending = None
            self._data.update(candidate)
            if updates and "context_window" in updates:
                self.saved_context_window = updates["context_window"]
            return True
        except (OSError, TypeError, ValueError) as exc:
            logger.error("Failed to save settings: %s", type(exc).__name__)
            return False
        finally:
            if pending is not None:
                with suppress(OSError):
                    pending.unlink(missing_ok=True)

    def apply_system_settings(
        self, settings_dict: Dict[str, Any], providers: List[Dict[str, Any]]
    ) -> None:
        for k, v in settings_dict.items():
            if k == "context_window" and self.saved_context_window:
                continue
            if k not in self._data or self._data[k] == DEFAULTS.get(k):
                self._data[k] = v
        self._available_providers = [
            self._normalize_provider_entry(p) for p in providers if isinstance(p, dict)
        ]

    @staticmethod
    def _normalize_provider_id(value: str | Dict[str, Any]) -> str:
        # Name-first, matching the backend provider key derivation
        # (canonical_provider(name or type) in provider_loading/provider_config).
        # Consolidated engines share type "openai_compat", so type would no
        # longer be a unique provider identity (strata/basalt/llama_server/…).
        if isinstance(value, dict):
            value = str(value.get("name") or value.get("type") or "")
        return value.lower().strip().replace("-", "_").replace(" ", "_")

    @classmethod
    def _normalize_provider_entry(cls, provider: Dict[str, Any]) -> Dict[str, Any]:
        entry = dict(provider)
        entry["id"] = cls._normalize_provider_id(
            str(entry.get("name") or entry.get("type") or "")
        )
        return entry

    @classmethod
    def _provider_matches(cls, provider: Dict[str, Any], provider_id: str) -> bool:
        pid = cls._normalize_provider_id(provider_id)
        return pid in {
            cls._normalize_provider_id(str(provider.get("id") or "")),
            cls._normalize_provider_id(str(provider.get("name") or "")),
            cls._normalize_provider_id(str(provider.get("type") or "")),
        }

    @property
    def available_providers(self) -> List[Dict[str, Any]]:
        return self._available_providers

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value

    def update(self, updates: Dict[str, Any]) -> None:
        self._data.update(updates)

    def get_agent_provider(self, agent_id: str) -> str:
        return self._data.get(
            f"{agent_id}_provider", self._data.get("default_provider", "none")
        )

    def get_agent_model(self, agent_id: str) -> str:
        return self._data.get(f"{agent_id}_model", self._data.get("default_model", ""))

    def get_provider_by_id(self, provider_id: str) -> Optional[Dict[str, Any]]:
        for p in self._available_providers:
            if self._provider_matches(p, provider_id):
                return p
        return None

    def remember_endpoint(self, provider_id: str, url: str | None) -> None:
        """Keep the next Settings modal in sync with a successful provider save."""
        if url and (provider := self.get_provider_by_id(provider_id)) is not None:
            provider["base_url"] = url

    def get_models_for_provider(self, provider_name: str) -> List[str]:
        for p in self._available_providers:
            if self._provider_matches(p, provider_name):
                return p.get("models", [])
        return []

    def update_provider_models(self, provider_id: str, models: List[str]) -> None:
        """Replace a provider's model list in memory from a live probe.

        In-memory only: this never writes providers.json (the bundled catalog
        stays read-only) and never persists to user settings.
        """
        for p in self._available_providers:
            if self._provider_matches(p, provider_id):
                p["models"] = [str(m) for m in models]
                return

    def get_api_key(self, provider_id: str) -> str:
        """Return stored API key for provider_id from providers.json, or empty string."""
        try:
            from tui.tui_src.ui.config_writer import load_provider_credentials

            return load_provider_credentials(provider_id).get("api_key", "")
        except Exception:
            return self._data.get(f"{provider_id}_api_key", "")

    def get_all_models_flat(self) -> List[Dict[str, str]]:
        results = []
        for prov in self._available_providers:
            prov_name = prov["name"]
            prov_id = prov.get("id") or self._normalize_provider_id(prov_name)
            for model in prov.get("models", []):
                results.append(
                    {
                        "provider_name": prov_name,
                        "provider_id": prov_id,
                        "model": model,
                    }
                )
        return results

    @property
    def data(self) -> Dict[str, Any]:
        return self._data

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        if name in self._data:
            return self._data[name]
        raise AttributeError(f"No setting: {name}")
