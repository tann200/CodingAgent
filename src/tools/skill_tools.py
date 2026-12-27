"""Skill tools — progressive-disclosure discovery and on-demand loading (TASK-32).

Backed by ``discover_skills(workdir)``; ``src/core/context/skill_sources.py`` names the
folders.  Skills that do not ship with CodingAgent are wrapped in a per-process
nonce-fenced untrusted envelope; project skills are also ``safe_resolve``-confined.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, Optional

from src.core.context.agent_brain_loading import (
    discover_skills,
    find_skill_meta,
    read_skill_content,
    read_skill_file,
)
from src.core.context.skill_sources import list_skill_files
from src.tools._tool import PermissionKind, tool

logger = logging.getLogger(__name__)

_CONFIG_DIR = Path(__file__).parent.parent / "config"
_SKILLS_DIR = _CONFIG_DIR / "agent-brain" / "skills"
_SKILLS_DIRS = [
    _CONFIG_DIR / "skills",
    _SKILLS_DIR,
]


def _resolve_active_workdir(workdir: Optional[Path] = None) -> Optional[Path]:
    if workdir is not None:
        return Path(workdir)
    try:
        from src.tools.guardrails import _ACTIVE_ORCHESTRATOR_VAR

        orch = _ACTIVE_ORCHESTRATOR_VAR.get(None)
        if orch is not None and getattr(orch, "working_dir", None):
            return Path(orch.working_dir)
    except Exception:
        pass
    return None


def _find_skill_file(name: str, workdir: Optional[Path] = None) -> Path | None:
    """Locate a skill file across unified discovery scopes (compat helper)."""
    catalog = discover_skills(_resolve_active_workdir(workdir))
    meta = find_skill_meta(name, catalog)
    return meta.path if meta is not None else None


def _list_skill_names(workdir: Optional[Path] = None) -> list[str]:
    catalog = discover_skills(_resolve_active_workdir(workdir))
    return sorted(name for name, meta in catalog.items() if not meta.user_only)


@tool(tags=["coding", "planning", "debug", "review"], permission_kind=PermissionKind.READ_FILE)
def load_skill(name: str, file: str | None = None, workdir: Path | None = None) -> Dict[str, Any]:
    """Load a named skill playbook on demand across workspace, user, and bundled scopes.

    Args:
        name: Skill name (e.g. ``debugging``, ``polyglot-verify``). Use ``list_skills``
              or the static skill catalog to see available skill names.
        file: Read this file of the skill instead (e.g. ``references/api.md``).

    Returns:
        status, name, description, provenance, content, path; also base_dir and
        files when the skill comes with more files.
    """
    if not name or not isinstance(name, str):
        return {"status": "error", "error": "name must be a non-empty string"}

    clean = name.strip().lstrip("/\\")
    if ".." in clean or "/" in clean or "\\" in clean:
        return {
            "status": "error",
            "error": f"Invalid skill name: '{name}'. Must be a simple name, not a path.",
        }

    catalog = discover_skills(_resolve_active_workdir(workdir))
    meta = find_skill_meta(clean, catalog)
    if meta is None or not meta.path.exists():
        return {
            "status": "not_found",
            "error": f"Skill '{name}' not found.",
            "available": sorted(catalog.keys()),
        }

    try:
        if file:
            return {"status": "ok", "name": meta.name, "file": file, "content": read_skill_file(meta, file)}
        content = read_skill_content(meta)
        files = list_skill_files(meta.path)
        extra = {"base_dir": str(meta.path.parent), "files": files} if files else {}
        return {
            "status": "ok",
            "name": meta.name,
            "description": meta.description,
            "provenance": meta.provenance,
            "source_scope": meta.source_scope,
            "content": content,
            "path": str(meta.path),
            **extra,
        }
    except Exception as exc:
        return {"status": "error", "error": f"Failed to read skill '{name}': {exc}"}


def list_skills(workdir: Path | None = None) -> Dict[str, Any]:
    """List all available skills across workspace, user, and bundled scopes."""
    catalog = discover_skills(_resolve_active_workdir(workdir))
    return {
        "status": "ok",
        "skills": sorted(catalog.keys()),
        "catalog": [
            {
                "name": m.name,
                "description": m.description,
                "provenance": m.provenance,
                "source_scope": m.source_scope,
            }
            for m in catalog.values()
        ],
    }
