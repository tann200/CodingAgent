"""N7 item 2: the end-of-run receipt over the protocol.

The receipt as short text after the answer, in the words of the terminal:
``Changed``, ``Checked``, ``Not run``, ``Not finished`` — the terminal's own
``short_receipt`` (``tui/tui_src/ui/components/task_receipt.py``) renders
them, so the words cannot drift.  The same data rides in the ``PromptResponse``'s
``_meta`` under ``codingagent/receipt``: no secrets and no absolute paths
outside the project — a path inside the project becomes relative to it, a
path outside keeps its name only.

``src/core`` does not import this module; only ``agent.py`` does, and only
at the end of a run.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict

#: A string that is itself an absolute path (a drive letter or a root).
_ABSOLUTE = re.compile(r"^(?:[A-Za-z]:[\\/]|[/\\])")


def receipt_text(receipt: Any) -> str:
    """The short receipt in the words of the terminal; empty when it cannot be read."""
    try:
        from tui.tui_src.ui.components.task_receipt import short_receipt

        text = short_receipt(receipt if isinstance(receipt, dict) else {})
        return text if isinstance(text, str) else ""
    except Exception:
        return ""


def _normalized_root(project: str) -> str:
    root = str(project).replace("\\", "/").rstrip("/")
    return root.lower() if os.name == "nt" else root


def _scrub_string(text: str, root: str) -> str:
    """Secrets out; an absolute path relative (inside) or its name (outside)."""
    from src.core.security.redaction import redact_secrets

    scrubbed = redact_secrets(text)
    candidate = scrubbed.strip()
    if not candidate or not _ABSOLUTE.match(candidate):
        return scrubbed
    normalized = candidate.replace("\\", "/")
    comparable = normalized.lower() if os.name == "nt" else normalized
    if comparable == root or comparable.startswith(root + "/"):
        return normalized[len(root) :].lstrip("/")
    return Path(normalized).name


def _scrub(value: Any, root: str) -> Any:
    if isinstance(value, str):
        return _scrub_string(value, root)
    if isinstance(value, (list, tuple)):
        return [_scrub(item, root) for item in value]
    if isinstance(value, dict):
        return {str(key): _scrub(item, root) for key, item in value.items()}
    return value


def receipt_data(receipt: Any, project: str) -> Dict[str, Any]:
    """The receipt as data for ``_meta``: no secrets, no absolute paths
    outside the project.  Never raises: a broken receipt is an empty one."""
    try:
        return _scrub(receipt if isinstance(receipt, dict) else {}, _normalized_root(project))
    except Exception:
        return {}


__all__ = ["receipt_data", "receipt_text"]
