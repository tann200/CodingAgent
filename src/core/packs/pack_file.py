"""Read bounded pack manifests from the installation and user data only."""

from __future__ import annotations

import json
import logging
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.core import config_loader
from src.core.context.skill_sources import SkillSettings
from src.core.security.redaction import redact_secrets

logger = logging.getLogger(__name__)
_BUNDLED = Path(__file__).resolve().parents[2] / "config" / "packs"
_MAX_BYTES = 64 * 1024
_MAX_PACKS = 50
_MAX_CHECKS = 10
_MAX_GROUP_TOOLS = 8
_PLACEHOLDER = re.compile(r"\{(?:project|project_file|pack|needs|python)\}")
_LIST_ARGS = {"{changed}", "{related_tests}", "{go_packages}", "{crates}"}


@dataclass(frozen=True)
class Check:
    name: str
    command: list[str]
    when: str
    timeout_s: int
    needs: str


@dataclass(frozen=True)
class ToolGroup:
    """PK-13: a named set of at most eight tools of one MCP server."""

    name: str
    description: str
    server: str
    tools: tuple[str, ...]


@dataclass(frozen=True)
class Pack:
    name: str
    description: str
    detect: tuple[str, ...]
    sources: tuple[str, ...]
    checks: tuple[Check, ...]
    tools: tuple[str, ...]
    visual: bool
    folder: Path
    groups: tuple[ToolGroup, ...] = ()


def _fields(value: Any, needed: set[str], defaults: dict[str, Any], field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(field)
    value = {**defaults, **value}
    difference = (needed | set(defaults)).symmetric_difference(value)
    if difference:
        raise ValueError(f"{field}.{redact_secrets(min(difference))[:100]!r}")
    return value


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError(field)
    return value


def _strings(value: Any, field: str) -> list[str]:
    if not isinstance(value, list):
        raise ValueError(field)
    return [_text(item, field) for item in value]


def _check(value: Any, index: int) -> Check:
    field = f"checks[{index}]"
    data = _fields(value, {"name", "command"}, {"when": "always", "timeout_s": 300, "needs": None}, field)
    command = _strings(data["command"], f"{field}.command")
    if not command or command[0] in _LIST_ARGS or any(
        re.search(r"[{}]", _PLACEHOLDER.sub("", arg)) for arg in command if arg not in _LIST_ARGS
    ):
        raise ValueError(f"{field}.command")
    if data["when"] not in ("always", "small"):
        raise ValueError(f"{field}.when")
    timeout = data["timeout_s"]
    if type(timeout) is not int or timeout <= 0:
        raise ValueError(f"{field}.timeout_s")
    return Check(_text(data["name"], f"{field}.name"), command, data["when"], timeout,
                 _text(command[0] if data["needs"] is None else data["needs"], f"{field}.needs"))


def _group(value: Any, index: int) -> ToolGroup:
    """PK-13: one ``tools`` entry — a group with a name, one line of
    description, an MCP server name and between one and eight tools."""
    field = f"tools[{index}]"
    data = _fields(value, {"name", "description", "server", "tools"}, {}, field)
    description = _text(data["description"], f"{field}.description")
    if "\n" in description or "\r" in description:
        raise ValueError(f"{field}.description")
    tools = _strings(data["tools"], f"{field}.tools")
    if not 1 <= len(tools) <= _MAX_GROUP_TOOLS:
        raise ValueError(f"{field}.tools")
    return ToolGroup(
        _text(data["name"], f"{field}.name"),
        description,
        _text(data["server"], f"{field}.server"),
        tuple(tools),
    )


def _read(path: Path) -> Pack:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or path.resolve(strict=True) != path:
        raise ValueError("file")
    with path.open("rb") as stream:
        raw = stream.read(_MAX_BYTES + 1)
    if len(raw) > _MAX_BYTES:
        raise ValueError("size")
    try:
        value = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError) as exc:
        raise ValueError("json") from exc
    data = _fields(
        value, {"name", "description", "detect"}, {"sources": [], "checks": [], "tools": [], "visual": False}, "pack")
    name = _text(data["name"], "name")
    if name != path.parent.name:
        raise ValueError("name")
    if not isinstance(data["visual"], bool):
        raise ValueError("visual")
    checks = data["checks"]
    if not isinstance(checks, list) or len(checks) > _MAX_CHECKS:
        raise ValueError("checks")
    tools_raw = data["tools"]
    if not isinstance(tools_raw, list):
        raise ValueError("tools")
    groups = tuple(_group(item, i) for i, item in enumerate(tools_raw))
    group_names = [group.name for group in groups]
    if len(set(group_names)) != len(group_names):
        raise ValueError("tools")
    flat_tools: list[str] = []
    for group in groups:
        for tool_name in group.tools:
            if tool_name not in flat_tools:
                flat_tools.append(tool_name)
    return Pack(
        name=name, description=_text(data["description"], "description"),
        detect=tuple(_strings(data["detect"], "detect")),
        sources=tuple(_strings(data["sources"], "sources")),
        checks=tuple(_check(item, i) for i, item in enumerate(checks)),
        tools=tuple(flat_tools), visual=data["visual"], folder=path.parent,
        groups=groups,
    )


def user_settings(project: Path) -> dict[str, Any]:
    path = config_loader._resolve_user_config_path()
    if not path.is_absolute() or path.is_relative_to(project) or path.resolve().is_relative_to(project):
        return {}
    config = config_loader._load_config_file(path)
    section = config.get("packs") if isinstance(config, dict) else None
    return section if isinstance(section, dict) else {}


def _disabled(project: Path) -> SkillSettings:
    names = user_settings(project).get("disabled")
    if isinstance(names, str):
        names = [names]
    if not isinstance(names, list):
        return SkillSettings()
    return SkillSettings(disabled=tuple(name for name in names if isinstance(name, str) and name.strip()))


def load_packs(workdir: str | Path | None = None) -> list[Pack]:
    """Prefer user packs, including when the combined inventory exceeds the limit."""
    try:
        project = Path(workdir or ".").resolve()
        disabled = _disabled(project)
        override = os.environ.get("CODINGAGENT_DATA_DIR", "").strip()
        user = Path(override).expanduser() if override else Path.home() / ".coding_agent"
    except (OSError, RuntimeError, ValueError):
        logger.warning("Cannot resolve pack configuration path")
        return []

    packs: dict[str, Pack] = {}
    for root in (user / "packs", _BUNDLED):
        try:
            if root.is_relative_to(project):
                continue
            root = root.resolve(strict=True)  # the home folder may be a link
            if root.is_relative_to(project):
                logger.warning("%s: packs inside the project are not used", root)
                continue
            folders = sorted(root.iterdir())
        except FileNotFoundError:
            continue
        except (OSError, RuntimeError, ValueError) as exc:
            logger.warning("%s: pack folder unavailable (%s)", root, type(exc).__name__)
            continue
        for folder in folders:
            if len(packs) >= _MAX_PACKS:
                break
            if folder.name in packs or disabled.is_disabled(folder.name):
                continue
            path = folder / "pack.json"
            try:
                if folder.resolve(strict=True) != folder or not folder.is_dir():
                    continue
                pack = _read(path)
            except ValueError as exc:
                logger.warning("%s: invalid field %s", path, exc)
            except (OSError, RuntimeError) as exc:
                logger.warning("%s: invalid file (%s)", path, type(exc).__name__)
            else:
                packs[pack.name] = pack
    return sorted(packs.values(), key=lambda pack: pack.name)
