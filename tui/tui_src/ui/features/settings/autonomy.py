"""TG-8: autonomy switches section for the settings screen.

Extracted from ``screen.py`` (module-size ceiling) so the autonomy UI and
its runtime application live in one place.  Backend access goes through
``BridgeUiServicesMixin`` — the sanctioned bridge boundary — never direct
``src.*`` imports (TUI boundary guard).
"""

from __future__ import annotations

from typing import Any, Dict, List

from textual.widgets import Label, Select

from ..._bridge_ui_services import BridgeUiServicesMixin


def build_autonomy_section(settings: Dict[str, Any]) -> List[Any]:
    """Return the widgets for the settings screen's Autonomy section."""
    autonomous_on = bool(settings.get("autonomous", False))
    permissive_on = bool(settings.get("autonomous_permissive", False))
    return [
        Label("Autonomy", classes="section_title"),
        Label("Autonomous mode", classes="field_label"),
        Select(
            [("Off", "false"), ("On", "true")],
            value="true" if autonomous_on else "false",
            id="field_autonomous",
            allow_blank=False,
        ),
        Label("Permissive unattended policy", classes="field_label"),
        Select(
            [("Off", "false"), ("On", "true")],
            value="true" if permissive_on else "false",
            id="field_autonomous_permissive",
            allow_blank=False,
        ),
        Label(
            "Permissive auto-approves every gated tool and shell command "
            "in autonomous mode (safety layers unchanged). Persisted to "
            "the user config; effective from the next message."
        ),
    ]


def apply_autonomy_runtime(autonomous_on: bool, permissive_on: bool) -> None:
    """Best-effort immediate application of the autonomy switches.

    The bridge re-applies both values from the config chain before every
    run (AUTO-02), so this only removes the wait for the next message.
    """
    try:
        BridgeUiServicesMixin.apply_autonomy_settings(autonomous_on, permissive_on)
    except Exception:
        pass
