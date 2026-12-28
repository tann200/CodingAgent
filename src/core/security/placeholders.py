"""The placeholder of the secrets filter must not get into files (FA26-64).

The model reads ``[REDACTED]`` where a secret stands.  When it writes that text back, a real
password in a file would be lost.  And what the model itself wrote is no secret for it: a
local model gets its own earlier words unchanged, or it copies the placeholder.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from src.core.security.redaction import REDACTED_PLACEHOLDER, redact_data

_NEW_TEXT = ("content", "new_string", "patch", "new_text", "text")


def talks_to_local_server() -> bool:
    """The requests of this run stay on this computer or in the private network."""
    from src.core.inference import llm_manager
    from src.core.inference.server_context import is_local_server

    try:
        provider = (llm_manager.get_active_runtime_context() or {}).get("provider")
        adapter = llm_manager._provider_manager.get_provider(str(provider)) if provider else None
        endpoints = adapter._models_endpoints() if adapter is not None else []
        return bool(endpoints) and all(is_local_server(url) for url in endpoints)
    except Exception:
        return False


def redact_for_model(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """*messages* without secrets; a local model keeps its own words."""
    if not talks_to_local_server():
        return redact_data(messages)
    return [message if message.get("role") == "assistant" else redact_data(message) for message in messages]


def placeholder_error(arguments: Mapping[str, Any], target: Optional[Path], messages: Any = None) -> Optional[Dict[str, Any]]:
    """Refuse to write the placeholder into a file that does not have it, unless the user talks about it."""
    asked = next((str(m.get("content")) for m in messages if isinstance(m, Mapping) and m.get("role") == "user"), "") if isinstance(messages, list) else ""
    text = "\n".join(str(arguments.get(key) or "") for key in _NEW_TEXT)
    if REDACTED_PLACEHOLDER not in text or REDACTED_PLACEHOLDER in asked:
        return None
    try:
        if target is not None and target.is_file() and REDACTED_PLACEHOLDER in target.read_text(encoding="utf-8", errors="replace"):
            return None
    except OSError:
        pass
    return {
        "ok": False,
        "error": (
            f"Not written: your text holds {REDACTED_PLACEHOLDER}. That is not the real text. It stands where a filter hides "
            "a secret from you. In an existing file, change only other lines, with a small edit, so that the real "
            "value stays. For test data, write an own value instead of the placeholder."
        ),
    }


__all__ = ["placeholder_error", "redact_for_model", "talks_to_local_server"]
