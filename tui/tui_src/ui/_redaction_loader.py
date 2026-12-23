"""Compatibility wrapper around the bridge-owned redaction module loader.

The real import and shadow handling live in ``_bridge_ui_services``; this
module exposes the ``redact_secrets`` entry point that TUI presentation
modules need for fail-closed log redaction (SEC23-M7).  The boundary guard
forbids presentation code from importing ``src.core`` directly, so every
call site goes through the bridge mixin instead.
"""

from __future__ import annotations

from types import ModuleType
from typing import Optional

from ._bridge_ui_services import BridgeUiServicesMixin


def load_redaction_module() -> Optional[ModuleType]:
    """Load and return the real src.core.security.redaction module.

    Returns None when the module cannot be loaded (mock mode, missing
    ``src`` package, or a shadow-import failure).
    """
    try:
        return BridgeUiServicesMixin.load_redaction_module()
    except Exception:
        return None


def redact_secrets(text: str) -> str:
    """Redact secrets from *text* via the bridge-owned redaction module.

    Raises ``ImportError``/``RuntimeError`` when the module is unavailable or
    the underlying redaction fails — callers MUST fail closed (replace the
    text with a placeholder) rather than log the original.  This mirrors the
    behaviour the pre-redaction call sites already implement around their
    direct imports.
    """
    mod = load_redaction_module()
    if mod is None:
        raise ImportError("redaction module unavailable via bridge boundary")
    fn = getattr(mod, "redact_secrets", None)
    if not callable(fn):
        raise ImportError("redaction module exposes no redact_secrets()")
    return str(fn(text))
