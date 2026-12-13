"""Keyboard-only guided first-run local setup modal (Deliverable 3).

Strict presentation boundary: all backend calls go through
:class:`BridgeUiServicesMixin` (or an injected test double). Zero direct
``src.*`` imports live in this module.
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from textual import on
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.events import Key
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Select, Static

from ..._bridge_ui_services import BridgeUiServicesMixin

_NONE_OPTION = "none"


class SetupScreen(ModalScreen):
    """Guided loopback-first setup screen usable with keyboard only."""

    BINDINGS = [("escape", "cancel", "Close")]

    def __init__(
        self,
        working_dir: Any = None,
        *,
        services: Any = None,
        on_start_sample: Optional[Callable[[dict[str, Any]], None]] = None,
    ) -> None:
        super().__init__()
        self._working_dir = working_dir
        self._services = services or BridgeUiServicesMixin
        self._on_start_sample = on_start_sample
        self._runtimes: dict[str, dict[str, Any]] = {}
        self._verified_route: Optional[tuple[str, str, str]] = None

    def compose(self):
        with Vertical(id="setup_box"):
            yield Label("Guided Local Setup (Loopback Only)", classes="settings_title")
            with VerticalScroll(id="setup_scroll"):
                yield Label("Current Active Route", classes="section_title")
                try:
                    summary = self._services.format_active_route_summary(self._working_dir)
                except Exception as exc:
                    summary = f"Active route unavailable: {exc}"
                yield Static(
                    summary,
                    id="setup_current_route",
                    classes="route_summary",
                    markup=False,
                )

                yield Label("1. Discover Loopback Runtime", classes="section_title")
                yield Label(
                    "Optional loopback URL override (leave blank to scan Ollama, LM Studio, llama-server, MLX)",
                    classes="field_label",
                )
                yield Input(
                    value="",
                    placeholder="http://127.0.0.1:11434",
                    id="setup_endpoint_input",
                )
                yield Button(
                    "Discover Local Runtimes",
                    id="setup_discover_btn",
                    variant="primary",
                )
                yield Label("Detected Runtime", classes="field_label")
                yield Select(
                    [("(run discovery first)", _NONE_OPTION)],
                    value=_NONE_OPTION,
                    id="setup_runtime_select",
                    allow_blank=False,
                )

                yield Label("2. Select Installed Model", classes="section_title")
                yield Select(
                    [("(select a runtime first)", _NONE_OPTION)],
                    value=_NONE_OPTION,
                    id="setup_model_select",
                    allow_blank=False,
                )

                yield Label("3 & 4. Inspect Capacity & Test Tool Exchange", classes="section_title")
                yield Button(
                    "Verify Capacity & Tools",
                    id="setup_verify_btn",
                    disabled=True,
                )
                yield Static(
                    "Press 'Discover Local Runtimes' to probe loopback runtimes. No external requests are made.",
                    id="setup_status",
                    markup=False,
                )

            with Horizontal(id="setup_actions"):
                yield Button(
                    "Save Route",
                    id="setup_save_btn",
                    variant="primary",
                    disabled=True,
                )
                yield Button(
                    "Save & Start Sample",
                    id="setup_sample_btn",
                    variant="success",
                    disabled=True,
                )
                yield Button("Skip / Close", id="setup_skip_btn")

    def _set_status(self, text: str) -> None:
        try:
            self.query_one("#setup_status", Static).update(text)
        except Exception:
            pass

    def _set_save_enabled(self, enabled: bool) -> None:
        for btn_id in ("#setup_save_btn", "#setup_sample_btn"):
            try:
                self.query_one(btn_id, Button).disabled = not enabled
            except Exception:
                pass

    def _populate_models_for_runtime(self, runtime_key: str) -> None:
        rt = self._runtimes.get(runtime_key)
        model_select = self.query_one("#setup_model_select", Select)
        verify_btn = self.query_one("#setup_verify_btn", Button)
        self._verified_route = None
        self._set_save_enabled(False)

        if not rt or not rt.get("online"):
            model_select.set_options([("(runtime offline)", _NONE_OPTION)])
            model_select.value = _NONE_OPTION
            verify_btn.disabled = True
            return

        models = [str(m) for m in (rt.get("models") or []) if m]
        if not models:
            model_select.set_options([("(no installed models)", _NONE_OPTION)])
            model_select.value = _NONE_OPTION
            verify_btn.disabled = True
            self._set_status(
                f"Step failed: model\n"
                f"{rt.get('provider')} at {rt.get('endpoint')} has no installed models.\n"
                f"Remedy: Download a model (for Ollama: `ollama pull qwen3.5:9b`), then retry."
            )
            return

        model_select.set_options([(m, m) for m in models])
        model_select.value = models[0]
        verify_btn.disabled = False

    @on(Button.Pressed, "#setup_discover_btn")
    def _handle_discover(self) -> None:
        endpoint = self.query_one("#setup_endpoint_input", Input).value.strip() or None
        self._verified_route = None
        self._set_save_enabled(False)
        runtimes, step = self._services.discover_local_setup_runtimes(endpoint=endpoint)
        self._runtimes = {}
        options: list[tuple[str, str]] = []
        first_online: Optional[str] = None
        for rt in runtimes:
            key = f"{rt.get('provider', 'local')}@{rt.get('endpoint', '')}"
            self._runtimes[key] = rt
            if rt.get("online"):
                label = f"{rt['provider']} ({rt['endpoint']}) — {len(rt.get('models') or [])} model(s)"
                options.append((label, key))
                if first_online is None:
                    first_online = key

        rt_select = self.query_one("#setup_runtime_select", Select)
        if not step.get("ok") or not options:
            rt_select.set_options([("(no reachable loopback runtime)", _NONE_OPTION)])
            rt_select.value = _NONE_OPTION
            self._populate_models_for_runtime(_NONE_OPTION)
            remedy = step.get("remedy") or ""
            self._set_status(
                f"Step failed: {step.get('step', 'discover')}\n"
                f"{step.get('detail', 'No local runtime reachable.')}\n"
                f"Remedy: {remedy}\n"
                f"Your previous route was left unchanged."
            )
            return

        rt_select.set_options(options)
        rt_select.value = first_online or options[0][1]
        self._populate_models_for_runtime(str(rt_select.value))
        self._set_status(
            f"Discovered: {step.get('detail', '')}\n"
            "Select a model and press 'Verify Capacity & Tools'."
        )

    @on(Input.Changed, "#setup_endpoint_input")
    def _handle_endpoint_changed(self) -> None:
        if self._runtimes:
            self._runtimes.clear()
            self._populate_models_for_runtime(_NONE_OPTION)
            self.query_one("#setup_runtime_select", Select).set_options(
                [("(run discovery first)", _NONE_OPTION)]
            )
            self._set_status("Endpoint changed. Discover local runtimes again.")

    @on(Select.Changed, "#setup_runtime_select")
    def _handle_runtime_changed(self, event: Select.Changed) -> None:
        if event.value is None or event.value == Select.BLANK:
            return
        self._populate_models_for_runtime(str(event.value))

    @on(Select.Changed, "#setup_model_select")
    def _handle_model_changed(self, _event: Select.Changed) -> None:
        self._verified_route = None
        self._set_save_enabled(False)

    @on(Button.Pressed, "#setup_verify_btn")
    def _handle_verify(self) -> None:
        rt_key = str(self.query_one("#setup_runtime_select", Select).value or "")
        model = str(self.query_one("#setup_model_select", Select).value or "")
        rt = self._runtimes.get(rt_key)
        if not rt or not model or model == _NONE_OPTION:
            self._set_status("Select a reachable runtime and installed model first.")
            return

        result = self._services.verify_local_setup_route(
            provider=str(rt.get("provider") or ""),
            model=model,
            endpoint=str(rt.get("endpoint") or ""),
            served_context=rt.get("served_context"),
        )
        if not result.get("ok"):
            self._verified_route = None
            self._set_save_enabled(False)
            self._set_status(
                f"Step failed: {result.get('failed_step', 'verify')}\n"
                f"{result.get('detail', '')}\n"
                f"Remedy: {result.get('remedy', '')}\n"
                "Your previous route was left unchanged."
            )
            return

        self._verified_route = (
            str(rt.get("provider") or ""),
            model,
            str(rt.get("endpoint") or ""),
        )
        self._set_save_enabled(True)
        self._set_status(
            f"Verified: {result.get('detail', 'Capacity and minimal tool exchange passed.')}\n"
            "Press 'Save Route' or 'Save & Start Sample' to apply."
        )

    def _commit_verified(self) -> Optional[dict[str, Any]]:
        if self._verified_route is None:
            return None
        provider, model, endpoint = self._verified_route
        try:
            route = self._services.commit_local_setup_route(
                provider=provider, model=model, endpoint=endpoint
            )
        except Exception:
            self._set_status(
                "Could not save preferences. Check the preferences file and retry."
            )
            return None

        # Refresh live adapters & schedule a coalesced background probe if bridge exists.
        settings = getattr(self.app, "_settings", None)
        if settings is not None:
            settings.remember_endpoint(provider, endpoint)
        bridge = getattr(self.app, "_bridge", None)
        if bridge is not None:
            apply_fn = getattr(bridge, "apply_provider_runtime_settings", None)
            if callable(apply_fn):
                try:
                    apply_fn([(provider, "", endpoint)])
                except Exception:
                    pass
            update = getattr(bridge, "update_role_model", None)
            if callable(update):
                update(model, provider_id=provider)
        return route

    @on(Button.Pressed, "#setup_save_btn")
    def _handle_save(self) -> None:
        route = self._commit_verified()
        if route is None:
            return
        prov = (route.get("provider") or {}).get("value") or ""
        model = (route.get("model") or {}).get("value") or ""
        self.app.notify(f"Saved local route: {prov} / {model}", severity="information")
        self.dismiss(route)

    @on(Button.Pressed, "#setup_sample_btn")
    def _handle_save_and_sample(self) -> None:
        route = self._commit_verified()
        if route is None:
            return
        sample = self._services.create_disposable_setup_sample()
        if callable(self._on_start_sample):
            self._on_start_sample(sample)
        self.app.notify(
            f"Disposable sample ready at {sample.get('workdir')}",
            severity="information",
        )
        self.dismiss({"route": route, "sample": sample})

    @on(Button.Pressed, "#setup_skip_btn")
    def _handle_skip(self) -> None:
        try:
            self._services.dismiss_first_run_setup()
        except Exception:
            pass
        self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)

    def on_key(self, event: Key) -> None:
        if event.key == "escape":
            self.action_cancel()
