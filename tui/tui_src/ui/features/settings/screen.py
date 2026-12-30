"""
Settings screen — TUI System Specification v2.0 compliant.

Improvements over the original:
  1. Reactive model filtering: when a provider Select changes for an agent,
     the corresponding model Select is immediately rebuilt to show only that
     provider's models (uses Select.set_options()).
  2. API Keys section: one row per provider with a status dot (● connected /
     ○ not configured), a masked input field, and a Test button.
  3. Connection dot colours: green = key present, dim = not configured.
   4. GitHub Copilot: shows "Login with GitHub Copilot" OAuth button instead
      of a generic API key input.  Opens DeploymentSelectScreen (deployment
      type + optional GHE URL), which then fires StartGithubDeviceFlow.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from textual.screen import ModalScreen
from textual.widgets import Input, Label, Button, Select, Static
from textual.containers import Vertical, Horizontal, VerticalScroll
from textual import on

from ...settings import AGENTS, TEXTUAL_THEMES, SettingsStore
from ...events import (
    SlashCommand,
    UpdateSettings,
    SaveProviderCredentials,
    UpdateRoleModel,
)
from ...logging import get_logger
from ..._bridge_ui_services import BridgeUiServicesMixin
from ...config_writer import save_user_config_updates
from .autonomy import apply_autonomy_runtime, build_autonomy_section
from .context_size import build_context_section, save_context_limit
from .security import build_security_section, save_security

logger = get_logger("settings")

_NO_PROVIDER = "none"
_GITHUB_COPILOT_PID = "github_copilot"

# Provider types that run locally and do not require an API key.
# For these we show a base URL field instead of an API key input.
_LOCAL_PROVIDER_TYPES = {
    "llama_server",
    "mlx",
    "mlx_lm",
    "openai_compat",
    "local",
    "strata",
    "basalt",
}


def _is_local_provider(p: dict) -> bool:
    """Return True if *p* is a local/self-hosted provider that needs no API key."""
    ptype = (p.get("type") or "").lower().replace("-", "_")
    return ptype in _LOCAL_PROVIDER_TYPES or BridgeUiServicesMixin.is_local_address(str(p.get("base_url") or ""))


def _valid_endpoint(value: str) -> bool:
    try:
        url = urlsplit(value)
        return bool(
            url.scheme in ("http", "https") and url.hostname and url.port != 0
            and url.username is None and not url.query and not url.fragment
            and not re.search(r"[\s\\\x00-\x1f]", value)
        )
    except ValueError:
        return False


def _dot(has_key: bool) -> str:
    return "[bold #22c55e]●[/]" if has_key else "[dim]○[/]"


def _safe_dom_id(raw: str) -> str:
    """Sanitize a provider identifier so it is always a valid Textual CSS/DOM ID."""
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", str(raw or "")).strip("_")
    return cleaned or "provider"


class SettingsScreen(ModalScreen):
    BINDINGS = [("escape", "cancel", "Close")]

    def __init__(self, settings_store, working_dir=None, *, focus_security: bool = False) -> None:
        super().__init__()
        self.settings = settings_store
        self._initial_roles: dict[str, tuple[str, str]] = {}
        self._working_dir = working_dir
        self._focus_security = focus_security  # S8 item 1: F6 lands on the profile
        # Build providers lookup: {provider_id: {name, models, ...}}
        # Filter out any entries with empty/missing names to avoid silent key errors.
        raw_providers = settings_store.available_providers or []
        self._providers: list[dict] = [
            p for p in raw_providers if isinstance(p, dict) and p.get("name")
        ]
        self._prov_models: dict[str, list[str]] = {}
        self._pid_to_dom: dict[str, str] = {}
        self._dom_to_pid: dict[str, str] = {}
        for idx, p in enumerate(self._providers):
            pid = SettingsStore._normalize_provider_id(p)
            dom_id = _safe_dom_id(pid)
            if dom_id in self._dom_to_pid and self._dom_to_pid[dom_id] != pid:
                dom_id = f"{dom_id}_{idx}"
            self._pid_to_dom[pid] = dom_id
            self._dom_to_pid[dom_id] = pid
            models = p.get("models") or []
            if not isinstance(models, list):
                models = []
            self._prov_models[pid] = list(models)
        # Check Copilot auth state once at construction time (cheap — no network call)
        self._copilot_authenticated: bool = self._check_copilot_auth()

    def on_mount(self) -> None:
        """S8 item 1: F6 opens this screen at the security section."""
        if self._focus_security:
            self.call_after_refresh(self._focus_security_field)

    def _focus_security_field(self) -> None:
        try:
            self.query_one("#field_security_profile").focus()
        except Exception:
            pass

    # ── Compose ──────────────────────────────────────────────────────────────

    def compose(self):
        self._original_theme = self.app.theme
        logger.debug(
            f"SettingsScreen.compose() start  providers={[p['name'] for p in self._providers]}"
            f"  copilot_auth={self._copilot_authenticated}"
        )
        try:
            yield from self._compose_inner()
        except Exception as exc:
            # Preserve ERROR-level stack trace information using logger.exception
            logger.exception("SettingsScreen.compose() raised: %s", exc)
            from textual.widgets import Label as _Label

            yield _Label(f"[bold red]Settings error:[/] {exc}", markup=True)

    def _format_active_route_summary(self) -> str:
        """Build a read-only summary via the UI bridge service boundary."""
        return BridgeUiServicesMixin.format_active_route_summary(self._working_dir)

    def _compose_inner(self):
        prov_options = [(_NO_PROVIDER, _NO_PROVIDER)]
        for p in self._providers:
            name = str(p.get("name") or "").strip()
            if not name:
                continue
            prov_options.append((name, SettingsStore._normalize_provider_id(p)))

        with Vertical(id="settings_box"):
            yield Label("Settings", classes="settings_title")
            with VerticalScroll(id="settings_scroll"):
                # ── Active Route (read-only shared projection) ────────────
                yield Label("Active Route", classes="section_title")
                try:
                    route_summary = self._format_active_route_summary()
                except Exception as exc:
                    route_summary = f"Active route unavailable: {exc}"
                yield Static(
                    route_summary,
                    id="active_route_summary",
                    classes="route_summary",
                    markup=False,
                )

                # ── General ───────────────────────────────────────────────
                yield Label("General", classes="section_title")
                yield Label("Theme", classes="field_label")
                current_theme = self.settings.get("theme", "textual-dark")
                theme_options = [(t, t) for t in TEXTUAL_THEMES]
                yield Select(
                    theme_options,
                    value=current_theme
                    if current_theme in TEXTUAL_THEMES
                    else "textual-dark",
                    id="field_theme",
                    allow_blank=False,
                )

                # ── Display — GAP-CONFIG-1/2/3 ────────────────────────────
                yield Label("Display", classes="section_title")

                # GAP-CONFIG-1: diff style
                yield Label("Diff style", classes="field_label")
                current_diff_style = self.settings.get("diff_style", "side-by-side")
                yield Select(
                    [("Side by side", "side-by-side"), ("Inline", "inline")],
                    value=current_diff_style
                    if current_diff_style in ("side-by-side", "inline")
                    else "side-by-side",
                    id="field_diff_style",
                    allow_blank=False,
                )

                # GAP-CONFIG-2: scroll speed
                yield Label("Scroll speed (1–10)", classes="field_label")
                yield Input(
                    value=str(self.settings.get("scroll_speed", 3)),
                    id="field_scroll_speed",
                    placeholder="3",
                )

                # TG-8: autonomy switches (unattended runs)
                yield from build_autonomy_section(self.settings)

                # S7: the security review profile of this project
                yield from build_security_section(self._working_dir)

                # ── Agent role configuration ───────────────────────────────
                for agent in AGENTS:
                    aid = agent["id"]
                    yield Label(agent["label"], classes="section_title")

                    current_prov = self.settings.get_agent_provider(aid) or _NO_PROVIDER
                    if current_prov not in [v for _, v in prov_options]:
                        current_prov = _NO_PROVIDER

                    yield Label("Provider", classes="field_label")
                    yield Select(
                        list(prov_options),
                        value=current_prov,
                        id=f"field_{aid}_provider",
                        allow_blank=False,
                    )

                    yield Label("Model", classes="field_label")
                    model_options = self._build_model_options(current_prov)
                    current_model = self.settings.get_agent_model(aid) or _NO_PROVIDER
                    if current_model not in [v for _, v in model_options]:
                        current_model = _NO_PROVIDER
                    self._initial_roles[aid] = (current_prov, current_model)
                    yield Select(
                        model_options,
                        value=current_model,
                        id=f"field_{aid}_model",
                        allow_blank=False,
                    )

                yield from build_context_section(
                    getattr(self.app, "_model_in_use", tuple)(), getattr(self.app, "context_window", 0), getattr(self.app, "_context_source", ""))

                # ── API Keys / Provider Auth ───────────────────────────────
                yield Label("Servers and keys", classes="section_title")
                yield Button("Add a server, or choose a model (F2)", id="settings_models")
                if self._providers:
                    for p in self._providers:
                        pid = SettingsStore._normalize_provider_id(p)
                        dom_id = self._pid_to_dom.get(pid, _safe_dom_id(pid))
                        if pid == _GITHUB_COPILOT_PID:
                            # GitHub Copilot uses OAuth device flow, not an API key
                            authenticated = self._copilot_authenticated
                            with Horizontal(classes="apikey_row"):
                                yield Static(
                                    _dot(authenticated),
                                    id=f"dot_{dom_id}",
                                    classes="apikey_dot",
                                    markup=True,
                                )
                                yield Label(
                                    str(p.get("name") or pid), classes="apikey_name"
                                )
                                if authenticated:
                                    yield Static(
                                        "[bold #22c55e]Connected[/]",
                                        id="copilot_status",
                                        classes="apikey_status",
                                        markup=True,
                                    )
                                    yield Button(
                                        "Disconnect",
                                        id="copilot_logout_btn",
                                        classes="apikey_logout_btn",
                                        variant="warning",
                                    )
                                else:
                                    yield Button(
                                        "Login with GitHub Copilot",
                                        id="copilot_login_btn",
                                        classes="apikey_login_btn",
                                        variant="primary",
                                    )
                        elif _is_local_provider(p):
                            # Local providers (llama-server, MLX, …) need no API key —
                            # just show the base URL so the user can change the endpoint.
                            current_url = p.get("base_url") or ""
                            with Horizontal(classes="apikey_row"):
                                yield Static(
                                    "[bold #22c55e]●[/]",
                                    id=f"dot_{dom_id}",
                                    classes="apikey_dot",
                                    markup=True,
                                )
                                yield Label(
                                    str(p.get("name") or pid), classes="apikey_name"
                                )
                                yield Input(
                                    value=current_url,
                                    placeholder="http://127.0.0.1:8080/v1",
                                    id=f"baseurl_{dom_id}",
                                    classes="apikey_input",
                                )
                        else:
                            has_key = bool(self.settings.get_api_key(pid))
                            with Horizontal(classes="apikey_row"):
                                yield Static(
                                    _dot(has_key),
                                    id=f"dot_{dom_id}",
                                    classes="apikey_dot",
                                    markup=True,
                                )
                                yield Label(
                                    str(p.get("name") or pid), classes="apikey_name"
                                )
                                yield Input(
                                    password=True,
                                    placeholder="sk-… (leave blank to keep current)",
                                    id=f"apikey_{dom_id}",
                                    classes="apikey_input",
                                )
                                yield Button(
                                    "Save key",
                                    id=f"test_{dom_id}",
                                    classes="apikey_test_btn",
                                )

            error = Label("", id="settings_save_error", markup=False)
            error.display = False
            yield error
            with Horizontal(id="settings_actions"):
                yield Button("Save", variant="primary", id="save_btn")
                yield Button("Cancel", id="cancel_btn")

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _load_copilot_auth_module(self):
        """Load github_copilot_auth through the AgentBridge boundary."""
        return BridgeUiServicesMixin.load_copilot_auth_module()

    def _check_copilot_auth(self) -> bool:
        """Return True if a GitHub Copilot token is already stored. No network call."""
        try:
            mod = self._load_copilot_auth_module()
            return bool(mod.is_authenticated())
        except Exception:
            logger.warning("Copilot authentication status unavailable")
            return False

    def _build_model_options(self, provider_id: str) -> list[tuple[str, str]]:
        """Return model options for the given provider_id (or all if 'none')."""
        opts = [(_NO_PROVIDER, _NO_PROVIDER)]
        if provider_id and provider_id != _NO_PROVIDER:
            for m in self._prov_models.get(provider_id, []):
                if not m:
                    continue
                opts.append((str(m), str(m)))
        else:
            # No provider selected → show all models across all providers
            for p in self._providers:
                for m in p.get("models", []):
                    if not m:
                        continue
                    prov_name = str(p.get("name") or "").strip() or "provider"
                    model_name = str(m)
                    opts.append((f"{prov_name}: {model_name}", model_name))
        return opts

    def _update_model_select(self, aid: str, provider_id: str) -> None:
        """Rebuild the model Select for the given agent to match the chosen provider.

        A model that is still valid for the new provider is preserved: the
        provider Select also fires ``Changed`` while it mounts, and resetting
        the model unconditionally would discard a persisted per-role model
        every time Settings was reopened.
        """
        try:
            sel = self.query_one(f"#field_{aid}_model", Select)
        except Exception:
            return
        opts = self._build_model_options(provider_id)
        current = sel.value
        keep = current if any(value == current for _, value in opts) else _NO_PROVIDER
        sel.set_options(opts)
        sel.value = keep

    # ── Reactive model filtering ──────────────────────────────────────────────

    @on(Select.Changed)
    def on_any_select_changed(self, event: Select.Changed) -> None:
        # Theme preview
        if event.select.id == "field_theme":
            if event.value and event.value != Select.BLANK:
                try:
                    self.app.theme = str(event.value)
                except Exception as exc:
                    logger.error(f"Theme preview error: {exc}")
            return

        # Provider changed for an agent → rebuild model options
        for agent in AGENTS:
            aid = agent["id"]
            if event.select.id == f"field_{aid}_provider":
                prov_val = (
                    str(event.value) if event.value != Select.BLANK else _NO_PROVIDER
                )
                self._update_model_select(aid, prov_val)
                return

    # ── API Key Test button ───────────────────────────────────────────────────

    @on(Button.Pressed)
    def on_button_pressed(self, event: Button.Pressed) -> None:
        btn_id = event.button.id or ""

        if btn_id == "save_btn":
            self._do_save()
            return

        if btn_id == "cancel_btn":
            self.action_cancel()
            return

        if btn_id == "settings_models":
            self.action_cancel()
            self.app.post_message(SlashCommand("model", ""))
            return

        if btn_id == "copilot_login_btn":
            # Push DeploymentSelectScreen on top of settings — matching OpenCode's flow
            # where the connect dialog is shown without dismissing the parent first.
            from ..oauth.screen import DeploymentSelectScreen

            self.app.push_screen(DeploymentSelectScreen())
            return

        if btn_id == "copilot_logout_btn":
            self._do_copilot_logout()
            return

        if btn_id.startswith("test_"):
            dom_id = btn_id[len("test_") :]
            pid = self._dom_to_pid.get(dom_id, dom_id)
            self._save_key(pid)
            return

    def _apply_runtime_edits(
        self, edits: list[tuple[str, str, str | None]]
    ) -> None:
        """Best-effort refresh of loaded adapters; persistence already succeeded."""
        bridge = getattr(self.app, "_bridge", None)
        apply_edits = getattr(bridge, "apply_provider_runtime_settings", None)
        if callable(apply_edits):
            try:
                apply_edits(edits)
            except Exception:
                pass

    def _save_key(self, provider_id: str) -> None:
        """Store the entered key without switching providers or claiming a probe."""
        dom_id = self._pid_to_dom.get(provider_id, _safe_dom_id(provider_id))
        try:
            inp = self.query_one(f"#apikey_{dom_id}", Input)
            key = inp.value.strip()
        except Exception:
            key = ""

        if key:
            try:
                BridgeUiServicesMixin.save_provider_credentials(provider_id, key)
            except Exception:
                self._show_save_error("Could not save provider settings. Check the user preferences file and retry.")
                return
            self._apply_runtime_edits([(provider_id, key, None)])
            inp.value = ""
            self.query_one(f"#dot_{dom_id}", Static).update(_dot(True))
            self.app.notify(f"Key saved for {provider_id}.")
        else:
            self.app.notify(
                f"{provider_id}: enter a key first",
                severity="warning",
                timeout=3,
            )

    def _do_copilot_logout(self) -> None:
        """Clear the stored GitHub Copilot OAuth token."""
        try:
            mod = self._load_copilot_auth_module()
            mod.clear_token()
            # Update dot + swap button text
            try:
                dot = self.query_one(f"#dot_{_GITHUB_COPILOT_PID}", Static)
                dot.update(_dot(False))
            except Exception:
                pass
            self.app.notify(
                "GitHub Copilot disconnected. Restart to apply.",
                severity="warning",
                timeout=6,
            )
            self.dismiss()
        except Exception:
            logger.error("Copilot logout failed")
            self._show_save_error("Could not disconnect GitHub Copilot. Retry.")

    # ── Save ──────────────────────────────────────────────────────────────────

    def _show_save_error(self, message: str) -> None:
        """Keep a failed save visible instead of dismissing with a draft lost."""
        try:
            error = self.query_one("#settings_save_error", Label)
            error.update(message)
            error.display = True
            # The message lives at the end of a long form: bring it into view
            # so the user does not have to scroll to discover the failure.
            error.scroll_visible(animate=False)
        except Exception:
            pass
        self.app.notify(message, severity="error")

    def _validated_scroll_speed(self) -> int | None:
        """Return the edited scroll speed, or None after reporting invalid input."""
        try:
            raw = self.query_one("#field_scroll_speed", Input).value.strip()
        except Exception:
            self._show_save_error("Could not read display settings. Reopen Settings and retry.")
            return None
        if not raw:
            return 3
        try:
            value = int(raw)
        except ValueError:
            self._show_save_error("Scroll speed must be a whole number from 1 to 10.")
            return None
        if not 1 <= value <= 10:
            self._show_save_error("Scroll speed must be between 1 and 10.")
            return None
        return value

    def _do_save(self) -> None:
        # Validate every free-text field before writing anything so a rejected
        # draft cannot leave provider credentials saved but display edits lost.
        scroll_speed = self._validated_scroll_speed()
        if scroll_speed is None:
            return

        updates: dict = {}
        role_changes: list[UpdateRoleModel] = []

        if len(self._initial_roles) != len(AGENTS):
            self._show_save_error("Settings were not loaded completely. Reopen Settings and retry.")
            return
        updates["theme"] = str(self.query_one("#field_theme", Select).value)

        # Agent providers / models
        for agent in AGENTS:
            aid = agent["id"]
            provider = str(self.query_one(f"#field_{aid}_provider", Select).value)
            model = str(self.query_one(f"#field_{aid}_model", Select).value)
            if (provider, model) == self._initial_roles[aid]:
                continue
            # Keep the pair consistent even when a provider change clears the model.
            updates[f"{aid}_provider"] = provider
            updates[f"{aid}_model"] = model
            if model != _NO_PROVIDER:
                role_changes.append(UpdateRoleModel(
                    role=aid, model_id=model, provider_id=provider if provider != _NO_PROVIDER else "",
                ))

        updates["diff_style"] = str(self.query_one("#field_diff_style", Select).value)
        updates["scroll_speed"] = scroll_speed
        # TG-8: autonomy switches — canonical persistence is the user
        # config.json (the core config chain reads it before each run);
        # settings.json keeps the display mirror.
        autonomous_on = self.query_one("#field_autonomous", Select).value == "true"
        permissive_on = (
            self.query_one("#field_autonomous_permissive", Select).value == "true"
        )
        updates["autonomous"] = autonomous_on
        updates["autonomous_permissive"] = permissive_on

        # API keys for cloud providers + base URLs for local providers
        edits: list[tuple[str, str, str | None]] = []
        for p in self._providers:
            pid = SettingsStore._normalize_provider_id(p)
            dom_id = self._pid_to_dom.get(pid, _safe_dom_id(pid))
            if _is_local_provider(p):
                url = self.query_one(f"#baseurl_{dom_id}", Input).value.strip()
                if url != (p.get("base_url") or ""):
                    if not _valid_endpoint(url):
                        self._show_save_error("Enter an HTTP or HTTPS base URL without credentials, query or fragment.")
                        return
                    edits.append((pid, "", url))
            elif pid != _GITHUB_COPILOT_PID:
                key = self.query_one(f"#apikey_{dom_id}", Input).value.strip()
                if key:
                    edits.append((pid, key, None))

        # A display-only save must never replay all previously configured routes.
        route = next(
            (r for r in role_changes if r.role == getattr(self.app, "active_role", "")),
            role_changes[-1] if role_changes else None,
        )
        selection = (route.provider_id, route.model_id) if route and route.provider_id else None
        provider_error = False
        providers_saved = False

        def save_providers() -> bool:
            nonlocal provider_error, providers_saved
            try:
                BridgeUiServicesMixin.save_provider_edits(edits, route=selection)
            except Exception:
                provider_error = True
                return False
            providers_saved = True
            return True

        # TG-8: write the canonical user config first so a failed persistence
        # cannot leave the display mirror ahead of the runtime source.
        if not save_user_config_updates(
            {"autonomous": autonomous_on, "autonomous_permissive": permissive_on}
        ):
            self._show_save_error(
                "Could not persist autonomy settings to the user config file. "
                "Check the directory and retry."
            )
            return

        if not save_context_limit(self):
            self._show_save_error("Could not save the context size. Check the user preferences file and retry.")
            return

        # S7: the security profile and the off switch live in the preferences.
        if not save_security(self):
            self._show_save_error("Could not save the security settings. Check the user preferences file and retry.")
            return

        if not self.settings.save(updates, save_providers=save_providers if edits or selection else None):
            if provider_error:
                self._show_save_error("Could not save provider settings. Check the user preferences file and retry.")
            else:
                prefix = "Provider preferences were saved. " if providers_saved else ""
                self._show_save_error(prefix + "Could not save display settings. Check the directory and retry.")
            return
        if edits:
            for pid, _, new_url in edits:
                self.settings.remember_endpoint(pid, new_url)
            self._apply_runtime_edits(edits)
        if route:
            self.post_message(route)
        apply_autonomy_runtime(autonomous_on, permissive_on)
        self.post_message(UpdateSettings(updates=updates))
        self.dismiss()

    # ── Key / cancel ──────────────────────────────────────────────────────────

    def action_cancel(self) -> None:
        self.app.theme = self._original_theme
        self.dismiss()


class ProviderConfigScreen(ModalScreen):
    """Generic provider config dialog.

    For local providers (llama-server, MLX, …) shows a base-URL field
    pre-filled from the existing providers.json value; no API key is required.
    For cloud providers (OpenAI, Anthropic, …) shows the standard API key input.
    """

    BINDINGS = [("escape", "cancel", "Close")]

    # Provider id strings that are local / self-hosted.
    _LOCAL_IDS = {
        "llama_server",
        "mlx",
        "mlx_lm",
        "openai_compat",
        "local",
        "strata",
        "basalt",
        "litellm",
    }

    # Default base URLs keyed by canonical provider id.
    _DEFAULT_URLS: dict = {
        "llama_server": "http://127.0.0.1:8080/v1",
        "mlx": "http://127.0.0.1:8080/v1",
        "strata": "http://127.0.0.1:8080/v1",
        "basalt": "http://127.0.0.1:8080/v1",
        "litellm": "http://127.0.0.1:4000",
    }

    def __init__(
        self,
        provider_id: str,
        provider_name: str,
        existing_base_url: str = "",
    ) -> None:
        super().__init__()
        self.provider_id = provider_id
        self.provider_name = provider_name
        norm = provider_id.lower().replace("-", "_")
        self._is_local = norm in self._LOCAL_IDS or BridgeUiServicesMixin.is_local_address(existing_base_url)
        # Pre-fill with saved value, fallback to known default, then empty.
        self._initial_base_url = existing_base_url or self._DEFAULT_URLS.get(norm, "")

    def compose(self):
        with Vertical(id="config_box"):
            yield Label(f"Connect {self.provider_name}", classes="settings_title")
            if self._is_local:
                yield Label("Base URL", classes="field_label")
                yield Input(
                    value=self._initial_base_url,
                    id="base_url_input",
                    placeholder="http://127.0.0.1:8080/v1",
                )
                yield Label(
                    "[dim]No API key required for local providers.[/dim]",
                    id="local_hint",
                )
            else:
                yield Label("Enter API Key", classes="field_label")
                yield Input(password=True, id="api_key_input", placeholder="sk-...")
            yield Label("", id="validation_msg")
            with Horizontal(id="config_actions"):
                yield Button("Save", variant="primary", id="save_btn")
                yield Button("Cancel", id="cancel_btn")

    @on(Button.Pressed, "#save_btn")
    def save_config(self) -> None:
        base_url = None
        key = ""
        if self._is_local:
            base_url = self.query_one("#base_url_input", Input).value.strip()
            # Fall back to provider-specific default when left blank.
            if not base_url:
                norm = self.provider_id.lower().replace("-", "_")
                base_url = self._DEFAULT_URLS.get(norm, "http://127.0.0.1:8080/v1")
            if not _valid_endpoint(base_url):
                self.query_one("#validation_msg", Label).update("Enter a valid HTTP or HTTPS base URL.")
                return
        else:
            key = self.query_one("#api_key_input", Input).value.strip()
            if not key:
                self.query_one("#validation_msg", Label).update(
                    "[red]API key cannot be empty[/red]"
                )
                return
        self.query_one("#save_btn", Button).disabled = True
        self.post_message(SaveProviderCredentials(
            self.provider_id, key, base_url, on_saved=self._save_finished,
        ))

    def _save_finished(self, saved: bool) -> None:
        if self.is_current:
            if saved:
                self.dismiss()
            else:
                self.query_one("#save_btn", Button).disabled = False

    @on(Button.Pressed, "#cancel_btn")
    def action_cancel(self) -> None:
        self.dismiss()
