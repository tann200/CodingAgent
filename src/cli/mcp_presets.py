"""Reviewed MCP setup presets and redacted dry-run rendering."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Tuple

from src.core.mcp.config import redact_mcp_entry

_CATALOG_PATH = (
    Path(__file__).resolve().parents[1] / "config" / "mcp" / "presets" / "catalog.json"
)
_SECRET_KEY_RE = re.compile(r"(api[_-]?key|password|secret|credential)", re.IGNORECASE)


def load_catalog() -> Dict[str, Any]:
    """Load the bundled preset catalog."""
    try:
        return json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {"format_version": 1, "presets": {}}


def preset_names() -> List[str]:
    return sorted(load_catalog().get("presets", {}))


def resolve_preset(name: str) -> List[Tuple[str, Dict[str, Any]]]:
    """Resolve aliases and aggregate presets into concrete server entries."""
    catalog = load_catalog().get("presets", {})
    resolved: List[Tuple[str, Dict[str, Any]]] = []
    seen: set[str] = set()

    def visit(current: str) -> None:
        if current in seen:
            return
        seen.add(current)
        preset = catalog.get(current)
        if not isinstance(preset, dict):
            return
        if isinstance(preset.get("alias"), str):
            visit(preset["alias"])
            return
        includes = preset.get("includes")
        if isinstance(includes, list):
            for child in includes:
                visit(str(child))
            return
        entry = preset.get("entry")
        if isinstance(entry, dict):
            resolved.append((current, dict(entry)))

    visit(name)
    return resolved


def enforce_no_literal_secrets(entry: Mapping[str, Any]) -> str | None:
    """Reject literal secret keys/values before writing MCP config."""
    for key, value in entry.items():
        lowered = str(key).lower()
        if key == "bearerTokenEnvVar":
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(value)):
                return "bearerTokenEnvVar must be an environment variable name"
            continue
        if _SECRET_KEY_RE.search(lowered):
            return f"literal secret key is not allowed: {key}"
        if lowered == "env" and isinstance(value, dict):
            for env_key, env_value in value.items():
                if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(env_key)):
                    return f"invalid environment variable name: {env_key}"
                if str(env_value) and not re.fullmatch(
                    r"\$\{[A-Za-z_][A-Za-z0-9_]*\}", str(env_value)
                ):
                    return f"env value for {env_key} must reference an environment variable"
    return None


def format_redacted_plan(
    servers: List[Tuple[str, Dict[str, Any]]], *, as_json: bool
) -> str:
    """Render a plan without secret values."""
    payload = [
        {"preset": preset, **redact_mcp_entry({**entry, "name": preset})}
        for preset, entry in servers
    ]
    if as_json:
        return json.dumps({"servers": payload}, indent=2, ensure_ascii=False)
    lines = ["MCP setup plan (dry run; nothing was written or started):"]
    for item in payload:
        lines.append(
            f"  - {item['preset']}: {item['transport']} / {item['scope']} / "
            f"{item['exposure']} / readOnly={item['readOnly']} / "
            f"command={item['command'] or '-'} ({item['arg_count']} args)"
        )
        if item["bearerTokenEnvVar"]:
            lines.append(f"      token env: {item['bearerTokenEnvVar']}")
        if item["env_var_names"]:
            lines.append("      env names: " + ", ".join(item["env_var_names"]))
        if item["tools"]:
            lines.append("      tools: " + ", ".join(item["tools"]))
        if item["toolsets"]:
            lines.append("      toolsets: " + ", ".join(item["toolsets"]))
    return "\n".join(lines)
