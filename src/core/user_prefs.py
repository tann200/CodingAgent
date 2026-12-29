import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
import os
from src.core.io_utils import atomic_write_json
from src.core.paths import get_prefs_path
from src.core.security.key_store import DPAPI_PREFIX, protect, reveal

DEFAULT_FILENAME = os.getenv("CODINGAGENT_PREFS") or str(get_prefs_path())
_INITIAL_DEFAULT_FILENAME = DEFAULT_FILENAME

logger = logging.getLogger(__name__)


def _default_prefs_path() -> Path:
    """Resolve the default prefs path, honoring runtime CODINGAGENT_PREFS / CODINGAGENT_DATA_DIR."""
    env_override = os.getenv("CODINGAGENT_PREFS")
    if env_override:
        return Path(env_override)
    if DEFAULT_FILENAME != _INITIAL_DEFAULT_FILENAME:
        return Path(DEFAULT_FILENAME)
    return get_prefs_path()


class UserPrefs:
    def __init__(
        self, data: Optional[Dict[str, Any]] = None, path: Optional[Path] = None
    ):
        self.path = Path(path) if path else _default_prefs_path()
        self.data = data or {}
        # CODE_QUALITY_AUDIT #8 fix: the three lines below previously assigned
        # instance attributes that shadow the @property descriptors defined later
        # in this class.  Since the properties already read from self.data, the
        # assignments caused a double-write on every construction (setter invoked
        # from __init__, then the property re-reads the same value from self.data).
        # Removing the redundant assignments lets the @property descriptors handle
        # all reads/writes cleanly; self.data is the single source of truth.
        # Defaults that were previously set here are now handled by the property
        # getters (which return self.data.get(..., default)).
        # N3 (TUI-8): stored api_key values that cannot be revealed (such as
        # after a copy to another computer) are kept here as their original
        # stored strings, so the next save keeps them unless a new key was
        # set.  This is instance state, not part of self.data.
        self._unrevealable: Dict[Tuple[str, str], str] = {}

    @classmethod
    def load(cls, path: Optional[str] = None, *, strict: bool = False) -> "UserPrefs":
        p = Path(path) if path else _default_prefs_path()
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(d, dict):
                raise ValueError
        except FileNotFoundError:
            d = {}
        except (OSError, ValueError):
            if strict:
                raise OSError("preferences_read_failed") from None
            d = {}
        prefs = cls(data=d, path=p)
        prefs._reveal_stored_api_keys()
        prefs._reveal_stored_jenkins_token()
        return prefs

    def _reveal_stored_api_keys(self) -> None:
        """Reveal every ``providers.*.api_key`` so memory holds plain text.

        A plain key from before encryption reveals itself and stays plain in
        memory; it is encrypted at the next save.  A ``dpapi:`` value that
        cannot be revealed counts as missing: one log line names the
        provider and never the value, and the stored string is kept for the
        next save.
        """
        providers = self.data.get("providers")
        if not isinstance(providers, dict):
            return
        for provider_name in sorted(providers):
            provider = providers[provider_name]
            if not isinstance(provider, dict):
                continue
            stored = provider.get("api_key")
            if not isinstance(stored, str) or not stored:
                continue
            plain = reveal(stored)
            if plain is None:
                self._unrevealable[(provider_name, "api_key")] = stored
                provider["api_key"] = None
                logger.warning(
                    "api key of provider %s could not be revealed; it counts as missing",
                    provider_name,
                )
            else:
                provider["api_key"] = plain

    def _reveal_stored_jenkins_token(self) -> None:
        """Reveal the stored Jenkins token so memory holds plain text.

        The same rule as the provider api keys (TUI-8): a plain token
        reveals itself and stays plain in memory; it is encrypted at the
        next save.  A ``dpapi:`` token that cannot be revealed counts as
        missing: one log line names the setting and never the value, and
        the stored string is kept for the next save.
        """
        jenkins = self.data.get("jenkins")
        if not isinstance(jenkins, dict):
            return
        stored = jenkins.get("token")
        if not isinstance(stored, str) or not stored:
            return
        plain = reveal(stored)
        if plain is None:
            self._unrevealable[("jenkins", "token")] = stored
            jenkins["token"] = None
            logger.warning("the Jenkins token could not be revealed; it counts as missing")
        else:
            jenkins["token"] = plain

    def _protected_data(self) -> Dict[str, Any]:
        """A copy of ``self.data`` with every secret protected for storage.

        ``self.data`` itself is not changed: in memory the key stays plain.
        A value that cannot be revealed keeps its stored string unless a new
        key was set; an already stored ``dpapi:`` value is not protected
        twice.  The Jenkins token (CI-4) follows the same rule as the
        provider api keys.
        """
        out = dict(self.data)
        providers = self.data.get("providers")
        if isinstance(providers, dict):
            new_providers: Dict[str, Any] = {}
            for provider_name, provider in providers.items():
                if not isinstance(provider, dict) or "api_key" not in provider:
                    new_providers[provider_name] = provider
                    continue
                new_provider = dict(provider)
                value = provider["api_key"]
                stored = self._unrevealable.get((provider_name, "api_key"))
                if value is None and stored is not None:
                    new_provider["api_key"] = stored
                elif isinstance(value, str) and value and not value.startswith(DPAPI_PREFIX):
                    new_provider["api_key"] = protect(value)
                new_providers[provider_name] = new_provider
            out["providers"] = new_providers
        jenkins = self.data.get("jenkins")
        if isinstance(jenkins, dict) and "token" in jenkins:
            new_jenkins = dict(jenkins)
            value = jenkins["token"]
            stored = self._unrevealable.get(("jenkins", "token"))
            if value is None and stored is not None:
                new_jenkins["token"] = stored
            elif isinstance(value, str) and value and not value.startswith(DPAPI_PREFIX):
                new_jenkins["token"] = protect(value)
            out["jenkins"] = new_jenkins
        return out

    def save(self) -> None:
        if not atomic_write_json(self.path, self._protected_data(), logger=logger, mode=0o600):
            raise OSError("preferences_write_failed")

    def get_provider_setting(self, provider_name: str, key: str) -> Optional[Any]:
        providers = self.data.get("providers", {})
        p = providers.get(provider_name.lower(), {})
        return p.get(key)

    def set_provider_setting(self, provider_name: str, key: str, value: Any) -> None:
        providers = self.data.setdefault("providers", {})
        p = providers.setdefault(provider_name.lower(), {})
        p[key] = value
        # also update attributes
        if key == "api_key":
            self.save()

    def has_any_api_keys(self) -> bool:
        providers = self.data.get("providers", {})
        for p in providers.values():
            if p.get("api_key"):
                return True
        return False

    def get_provider_key(self, name: str) -> Optional[str]:
        return self.get_provider_setting(name, "api_key")

    # ---- Jenkins settings of the user (CI-4, day ticket D3) ----

    def get_jenkins_settings(self) -> Dict[str, str]:
        """The saved Jenkins settings: address, user name, token, ca_file."""
        jenkins = self.data.get("jenkins")
        if not isinstance(jenkins, dict):
            return {}
        return {key: value for key, value in jenkins.items() if isinstance(value, str)}

    def set_jenkins_settings(
        self, address: str, user: str, token: str, ca_file: Optional[str] = None
    ) -> None:
        settings: Dict[str, str] = {"address": address, "user": user, "token": token}
        if ca_file:
            settings["ca_file"] = ca_file
        self.data["jenkins"] = settings
        self.save()

    def clear_jenkins_settings(self) -> None:
        self.data.pop("jenkins", None)
        self.save()

    def get_mode_model(self, mode: str) -> Optional[str]:
        modes = self.data.get("modes", {})
        return modes.get(mode)

    def set_mode_model(self, mode: str, model: str) -> None:
        modes = self.data.setdefault("modes", {})
        modes[mode] = model
        self.save()

    def update_provider_config(self, provider_key: str, **kwargs) -> None:
        providers = self.data.setdefault("providers", {})
        p = providers.setdefault(provider_key, {})
        for k, v in kwargs.items():
            p[k] = v
        self.save()

    # legacy compatibility
    @property
    def selected_model_provider(self) -> Optional[str]:
        return self.data.get("selected_model_provider")

    @selected_model_provider.setter
    def selected_model_provider(self, v: Optional[str]) -> None:
        self.data["selected_model_provider"] = v

    @property
    def selected_model_name(self) -> Optional[str]:
        return self.data.get("selected_model_name")

    @selected_model_name.setter
    def selected_model_name(self, v: Optional[str]) -> None:
        self.data["selected_model_name"] = v

    @property
    def active_mode(self) -> str:
        return self.data.get("active_mode", "default")

    @active_mode.setter
    def active_mode(self, v: str) -> None:
        self.data["active_mode"] = v
