"""The form in which a tool result is sent to the model (FA26-38)."""

from __future__ import annotations

from typing import Any, Dict, Mapping


def for_model(tool_name: str, result: Mapping[str, Any]) -> Dict[str, Any]:
    """*result* without what only repeats itself.

    A search lists each match twice, for the model as text and for other readers
    as records.  A success carried ``"error_code": "unknown"``.
    """
    view = dict(result)
    inner = view.get("result")
    if not isinstance(inner, Mapping):
        return view
    inner = dict(inner)
    if inner.get("ok") is True and not inner.get("error"):
        inner.pop("error", None)
        inner.pop("error_code", None)
    output = inner.get("output")
    if tool_name == "grep" and isinstance(output, Mapping) and output.get("output"):
        inner["output"] = {k: v for k, v in output.items() if k != "matches"}
    view["result"] = inner
    return view


__all__ = ["for_model"]
