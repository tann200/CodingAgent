"""Where skills come from, following the Agent Skills standard (agentskills.io).

A skill is a folder with a ``SKILL.md``.  The folders searched are the ones other
agents use too, so a skill made for Claude Code, OpenCode or Codex can be copied
over unchanged.  Extra folders and switched-off skills come from ``config.json``::

    "skills": {"paths": ["~/my-skills"], "disabled": ["marketing-*"]}
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

logger = logging.getLogger(__name__)

#: (folder, label) below the project, the first one wins.
PROJECT_SKILL_DIRS: Tuple[Tuple[str, str], ...] = (
    (".codingagent/skills", ".codingagent"),
    (".codingAgent/skills", ".codingagent"),
    (".agents/skills", ".agents"),
    (".claude/skills", ".claude"),
    (".opencode/skills", ".opencode"),
    (".opencode/skill", ".opencode"),
)
#: (folder, label) below the home folder, the first one wins.
USER_SKILL_DIRS: Tuple[Tuple[str, str], ...] = (
    (".codingagent/skills", "~/.codingagent"),
    (".agents/skills", "~/.agents"),
    (".claude/skills", "~/.claude"),
    (".config/opencode/skills", "~/.config/opencode"),
    (".config/opencode/skill", "~/.config/opencode"),
)

MAX_SKILL_BYTES = 256 * 1024
MAX_DESCRIPTION_CHARS = 1024
MAX_LISTED_FILES = 20
_MAX_DEPTH = 5
_MAX_DIRS = 2_000
_SKIP_DIRS = frozenset({".git", "node_modules", "__pycache__", ".venv", "venv"})

_KEY_VALUE_RE = re.compile(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$")


@dataclass(frozen=True)
class SkillSettings:
    """The ``skills`` part of the configuration."""

    paths: Tuple[Path, ...] = ()
    disabled: Tuple[str, ...] = ()

    def is_disabled(self, name: str) -> bool:
        wanted = _canonical(name)
        return any(fnmatchcase(wanted, _canonical(pattern)) for pattern in self.disabled)


def _canonical(name: str) -> str:
    return name.strip().lower().replace("_", "-")


def _strings(value: Any) -> List[str]:
    if isinstance(value, str):
        value = [value]
    return [v.strip() for v in value if isinstance(v, str) and v.strip()] if isinstance(value, list) else []


def load_skill_settings(workdir: Optional[Path], home: Path) -> SkillSettings:
    """Read the ``skills`` settings; a problem there never stops a run."""
    try:
        from src.core.config_loader import load_merged_config

        section = load_merged_config(working_dir=workdir).get("skills")
    except Exception as exc:
        logger.warning("skills: the configuration could not be read: %s", exc)
        return SkillSettings()
    if not isinstance(section, dict):
        return SkillSettings()
    paths: List[Path] = []
    for item in _strings(section.get("paths")):
        path = home / item[2:] if item.startswith(("~/", "~\\")) else Path(item)
        if not path.is_absolute():
            path = (workdir or Path.cwd()) / path
        if path.is_dir():
            paths.append(path)
        else:
            logger.warning("skills: folder from the configuration not found: %s", path)
    return SkillSettings(tuple(paths), tuple(_strings(section.get("disabled"))))


def parse_frontmatter(block: str) -> Dict[str, Any]:
    """Parse the YAML header; accept the slightly wrong YAML that others accept."""
    try:
        data = yaml.safe_load(block)
        if isinstance(data, dict):
            return {str(key).strip().lower(): value for key, value in data.items()}
    except (yaml.YAMLError, ValueError, RecursionError):
        pass  # Most often an unquoted colon: "description: Use when: ...".
    found: Dict[str, Any] = {}
    for line in block.splitlines():
        match = _KEY_VALUE_RE.match(line)
        if match:
            found[match.group(1).lower()] = match.group(2).strip().strip("\"'").strip()
    return found


def find_skill_files(root: Path) -> List[Path]:
    """Return every ``SKILL.md`` below *root*, also in nested folders, within bounds."""
    found: List[Path] = []
    visited = 0
    for current, dirs, files in os.walk(root):
        visited += 1
        if visited > _MAX_DIRS:
            logger.warning("skills: %s has too many folders; the rest is not searched", root)
            break
        name = next((n for n in ("SKILL.md", "skill.md") if n in files), None)
        if name is not None:
            found.append(Path(current) / name)
            dirs[:] = []  # What lies below belongs to this skill.
            continue
        depth = len(Path(current).relative_to(root).parts)
        dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS) if depth < _MAX_DEPTH else []
    return found


def list_skill_files(skill_file: Path) -> List[str]:
    """Name the files that come with a skill, relative to its folder."""
    if skill_file.name.lower() != "skill.md":
        return []  # A single .md file has no folder of its own.
    base = skill_file.parent
    names: List[str] = []
    for current, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS)
        for name in sorted(files):
            path = Path(current) / name
            if path != skill_file and not path.is_symlink():
                names.append(path.relative_to(base).as_posix())
                if len(names) >= MAX_LISTED_FILES:
                    return names
    return names


def resolve_skill_file(skill_file: Path, relative: str) -> Path:
    """Return the path of a file that comes with a skill.

    Raises ``ValueError`` when it lies outside the skill's folder, is secret, is
    not a file or is too large.
    """
    from src.core.security.redaction import is_secret_path

    if skill_file.name.lower() != "skill.md":
        raise ValueError("this skill is a single file and has no other files")
    base = skill_file.parent.resolve()
    path = (base / relative).resolve()
    if not path.is_relative_to(base):
        raise ValueError(f"'{relative}' is outside the folder of the skill")
    # Only the part inside the skill counts: all of ``~/.claude`` is guarded.
    if is_secret_path(path.relative_to(base)):
        raise ValueError(f"'{relative}' may hold secrets")
    if not path.is_file():
        raise ValueError(f"'{relative}' does not exist in this skill")
    if path.stat().st_size > MAX_SKILL_BYTES:
        raise ValueError(f"'{relative}' is larger than {MAX_SKILL_BYTES // 1024} KB")
    return path


__all__ = [
    "MAX_DESCRIPTION_CHARS",
    "MAX_SKILL_BYTES",
    "PROJECT_SKILL_DIRS",
    "USER_SKILL_DIRS",
    "SkillSettings",
    "find_skill_files",
    "list_skill_files",
    "load_skill_settings",
    "parse_frontmatter",
    "resolve_skill_file",
]
