"""S7: the security review section of the settings screen.

The profile of the project, its required points and the off switch live in
the user's preferences (the ``security`` section of prefs.json), never in
the project: a file there cannot switch the review off, and the model cannot
write the preferences.  Backend access goes through
``BridgeUiServicesMixin`` — the sanctioned bridge boundary — never direct
``src.*`` imports (TUI boundary guard).
"""

from __future__ import annotations

from typing import Any, List

from textual.widgets import Input, Label, Select

from ..._bridge_ui_services import BridgeUiServicesMixin

_NO_PROFILE = "none"
_ON = "on"
_OFF = "off"


def _parse_points(text: str) -> List[str]:
    """The comma-separated point names of *text*, in order, without doubles."""
    found: List[str] = []
    for name in str(text).split(","):
        name = name.strip()
        if name and name not in found:
            found.append(name)
    return found


def _set_input_text(field: Input, text: str) -> None:
    """Set an Input's text.  The value watcher needs a running app; the text
    lands in the reactive storage either way, and reads back from *value*."""
    try:
        field.value = text
    except Exception:
        pass


def build_security_section(working_dir: Any) -> List[Any]:
    """Return the widgets for the settings screen's Security section."""
    try:
        state = BridgeUiServicesMixin.security_project(working_dir or ".")
    except Exception:
        return []
    entry = state.get("entry") or {}
    profiles = [str(name) for name in (state.get("profiles") or []) if str(name)]
    options: List[tuple] = [("(Default — required everywhere)", _NO_PROFILE)]
    options += [(name, name) for name in profiles]
    chosen = str(entry.get("profile") or "") or _NO_PROFILE
    if chosen not in {value for _label, value in options}:
        chosen = _NO_PROFILE
    off_value = _OFF if entry.get("off") is True else _ON
    stored_required = entry.get("required")
    required_text = ", ".join(str(name) for name in stored_required) if isinstance(stored_required, list) else ""
    profile_field: Select = Select(options, value=chosen, id="field_security_profile", allow_blank=False)
    off_field: Select = Select([("On", _ON), ("Off", _OFF)], value=off_value, id="field_security_off", allow_blank=False)
    required_field: Input = Input(id="field_security_required", placeholder="empty: the profile decides")
    _set_input_text(required_field, required_text)
    profile_field.before = chosen  # type: ignore[attr-defined]
    off_field.before = off_value  # type: ignore[attr-defined]
    required_field.before = required_text  # type: ignore[attr-defined]
    widgets: List[Any] = [
        Label("Security review", classes="section_title"),
        Label("Profile of this project", classes="field_label"),
        profile_field,
        Label("Required points of this project (comma separated)", classes="field_label"),
        required_field,
        Label("Review off for this project", classes="field_label"),
        off_field,
        Label(
            "The profile, the required points and the switch live in the user's "
            "preferences: a file in the project cannot change them, and the "
            "model cannot write them.  Leave the required points empty and the "
            "profile decides them.  A required point still open when a run ends "
            "keeps the work and is asked about twice; after that the run ends "
            "Not finished."
        ),
    ]
    suggestion = str(state.get("suggestion") or "")
    if suggestion and suggestion != chosen:
        widgets.append(
            Label(
                f"This project looks like a {suggestion} project — the files suggest it; you choose.",
                classes="field_label",
            )
        )
    return widgets


def save_security(screen: Any) -> bool:
    """Store a changed profile, required points or off switch in the user's preferences."""
    working_dir = getattr(screen, "_working_dir", None) or "."
    changed = False
    entry: dict = {}
    for field in screen.query("#field_security_profile"):
        entry["profile"] = str(field.value) if str(field.value) != _NO_PROFILE else ""
        changed = changed or str(field.value) != str(getattr(field, "before", ""))
    for field in screen.query("#field_security_off"):
        entry["off"] = str(field.value) == _OFF
        changed = changed or str(field.value) != str(getattr(field, "before", _ON))
    for field in screen.query("#field_security_required"):
        before = _parse_points(str(getattr(field, "before", "")))
        picked = _parse_points(str(field.value))
        changed = changed or picked != before
        # An explicit list is kept even when only the profile changed; an
        # empty one is stored only to clear a list that stood before.
        if picked or before:
            entry["required"] = picked
    if not changed:
        return True
    try:
        result = BridgeUiServicesMixin.security_project(working_dir, entry)
    except Exception:
        return False
    return bool(result.get("saved"))
