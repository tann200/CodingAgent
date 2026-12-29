"""Helpers for loading identity, role, and progressive-disclosure SKILL.md catalogs (TASK-32)."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from src.core.context.skill_sources import (
    MAX_DESCRIPTION_CHARS,
    MAX_SKILL_BYTES,
    PROJECT_SKILL_DIRS,
    USER_SKILL_DIRS,
    find_skill_files,
    load_skill_settings,
    parse_frontmatter,
    resolve_skill_file,
)
from src.core.security.redaction import redact_secrets
from src.core.security.untrusted_envelopes import wrap_untrusted
from src.tools._path_utils import safe_resolve

logger = logging.getLogger(__name__)

_CONFIG_ROOT = Path(__file__).resolve().parents[2] / "config"
_BUNDLED_SKILL_DIRS: Tuple[Path, ...] = (
    _CONFIG_ROOT / "skills",
    _CONFIG_ROOT / "agent-brain" / "skills",
)

_FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---(?:\n|$)", re.DOTALL)


@dataclass(frozen=True)
class SkillMeta:
    """Compact metadata for a discovered skill (progressive-disclosure catalog entry)."""

    name: str
    description: str
    path: Path
    provenance: str  # "project" | "user" | "bundled"
    source_scope: str  # A label from skill_sources, "config" or "bundled"
    user_only: bool = False  # The author does not want the model to start it.


def load_prompt_directory(directory: Path, read_text_cached: Callable[[Path], str | None]) -> dict[str, str]:
    """Load all `*.md` files in a directory into a stem->content map."""
    loaded: dict[str, str] = {}
    if not directory.exists():
        return loaded
    for file_path in directory.glob("*.md"):
        loaded[file_path.stem] = read_text_cached(file_path) or ""
    return loaded


def merge_workspace_skill_overrides(
    base_skills: dict[str, str],
    workspace_skill_dirs: list[Path],
    read_text_cached: Callable[[Path], str | None],
) -> dict[str, str]:
    """Overlay workspace skills on top of built-in skills."""
    merged = dict(base_skills)
    for skill_dir in workspace_skill_dirs:
        if not skill_dir.exists():
            continue
        for skill_file in skill_dir.glob("*.md"):
            content = read_text_cached(skill_file)
            if content:
                merged[skill_file.stem] = content
        for child in skill_dir.iterdir():
            if child.is_dir():
                for fname in ("SKILL.md", "skill.md"):
                    cand = child / fname
                    if cand.is_file():
                        content = read_text_cached(cand)
                        if content:
                            merged[child.name] = content
                        break
    return merged


def parse_skill_frontmatter(raw: str, *, fallback_name: str) -> Tuple[str, str, str]:
    """Parse optional YAML frontmatter (CRLF-safe) returning ``(name, description, body)``."""
    normalized = (raw or "").replace("\r\n", "\n").replace("\r", "\n")
    name = fallback_name.strip()
    description = ""
    body = normalized

    m = _FRONTMATTER_RE.match(normalized)
    if m:
        fm_block = m.group(1)
        body = normalized[m.end() :]
        header = parse_frontmatter(fm_block)
        name = str(header.get("name") or "").strip() or name
        description = " ".join(str(header.get("description") or "").split())[:MAX_DESCRIPTION_CHARS]

    if not description:
        for line in body.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or stripped.startswith("```") or stripped.startswith("---"):
                continue
            # Take first sentence up to 160 chars
            sentence = stripped.split(". ")[0].strip()
            description = (sentence[:157] + "...") if len(sentence) > 160 else sentence
            break
    if not description:
        description = f"Skill instructions for {name}."

    return name, description, body.strip()


def _is_user_only(raw: str) -> bool:
    match = _FRONTMATTER_RE.match(raw.replace("\r\n", "\n").replace("\r", "\n"))
    value = parse_frontmatter(match.group(1)).get("disable-model-invocation") if match else None
    return value is True or str(value).strip().lower() == "true"


def _scan_skill_dir(
    skill_dir: Path,
    *,
    provenance: str,
    source_scope: str,
    confine_root: Optional[Path] = None,
    flat_files: bool = True,
) -> List[SkillMeta]:
    """Scan a skill directory for ``SKILL.md`` folders, also nested, and flat ``<name>.md`` files."""
    found: List[SkillMeta] = []
    if not skill_dir.exists() or not skill_dir.is_dir():
        return found

    candidates: List[Tuple[str, Path]] = []
    try:
        entries = sorted(skill_dir.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return found

    candidates.extend((path.parent.name, path) for path in find_skill_files(skill_dir))
    for child in entries if flat_files else ():
        if (child.is_file() or child.is_symlink()) and child.suffix.lower() == ".md":
            if child.name.lower() in ("readme.md", "index.md", "skill.md"):
                continue
            candidates.append((child.stem, child))

    for fallback_name, cand_path in candidates:
        resolved_path = cand_path
        if confine_root is not None:
            try:
                resolved_path = safe_resolve(str(cand_path), confine_root)
            except (PermissionError, ValueError, OSError) as exc:
                logger.warning(
                    "discover_skills: rejecting out-of-workspace skill symlink %s: %s",
                    cand_path,
                    exc,
                )
                continue
        try:
            if not resolved_path.is_file():
                continue
            if resolved_path.stat().st_size > MAX_SKILL_BYTES:
                logger.warning("discover_skills: %s is larger than %d KB; left out", resolved_path, MAX_SKILL_BYTES // 1024)
                continue
            raw = resolved_path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            logger.debug("discover_skills: unreadable skill %s: %s", resolved_path, exc)
            continue

        parsed_name, desc, _ = parse_skill_frontmatter(raw, fallback_name=fallback_name)
        safe_name = parsed_name.strip() or fallback_name
        if "/" in safe_name or "\\" in safe_name or ".." in safe_name:
            safe_name = fallback_name
        found.append(
            SkillMeta(
                name=safe_name,
                description=redact_secrets(desc),
                path=resolved_path,
                provenance=provenance,
                source_scope=source_scope,
                user_only=_is_user_only(raw),
            )
        )
    return found


def discover_skills(
    workdir: Optional[str | Path] = None,
    *,
    home_dir: Optional[Path] = None,
    bundled_dirs: Optional[Sequence[Path]] = None,
) -> Dict[str, SkillMeta]:
    """Discover skills across workspace, user, and bundled scopes with deterministic precedence.

    Precedence (highest wins on name collision):
      1. Project: ``.codingagent``, ``.agents``, ``.claude``, ``.opencode`` (each ``/skills/``)
      2. User: ``~/.codingagent``, ``~/.agents``, ``~/.claude``, ``~/.config/opencode``
      3. Folders from ``skills.paths`` in ``config.json``
      4. The ``skills`` folders of the packs that match the project (N4, PK-22)
      5. Bundled ``src/config/skills/`` and ``src/config/agent-brain/skills/``

    Skills named in ``skills.disabled`` are left out.
    """
    home = home_dir if home_dir is not None else Path.home()
    wd = Path(workdir).resolve() if workdir is not None else None
    b_dirs = list(bundled_dirs) if bundled_dirs is not None else list(_BUNDLED_SKILL_DIRS)

    scopes: List[Tuple[Path, str, str, Optional[Path]]] = []
    if wd is not None:
        seen_ws_dirs: set[Path] = set()
        for rel, label in PROJECT_SKILL_DIRS:
            d = wd / rel
            try:
                key = d.resolve() if d.exists() else d
            except OSError:
                key = d
            if key not in seen_ws_dirs:
                seen_ws_dirs.add(key)
                scopes.append((d, "project", label, wd))

    settings = load_skill_settings(wd, home)
    for rel, label in USER_SKILL_DIRS:
        scopes.append((home / rel, "user", label, None))
    for path in settings.paths:
        scopes.append((path, "user", "config", None))
    # N4 (PK-22): the skills folders of the packs that match the project,
    # after the user's folders and before the bundled ones, as bundled.
    if wd is not None:
        from src.core.packs.pack_skills import pack_skill_dirs

        for pdir in pack_skill_dirs(wd):
            scopes.append((pdir, "bundled", "bundled", None))
    for bdir in b_dirs:
        scopes.append((bdir, "bundled", "bundled", None))

    discovered: Dict[str, SkillMeta] = {}
    seen_canonical: set[str] = set()
    for sdir, prov, scope_label, confine in scopes:
        for meta in _scan_skill_dir(
            sdir,
            provenance=prov,
            source_scope=scope_label,
            confine_root=confine,
            flat_files=scope_label != "config",
        ):
            canon = meta.name.lower().replace("_", "-")
            if settings.is_disabled(meta.name):
                continue
            if canon in seen_canonical:
                if prov != "bundled":
                    logger.info("discover_skills: %s is hidden by a skill of the same name", meta.path)
                continue
            seen_canonical.add(canon)
            discovered[meta.name] = meta

    return dict(sorted(discovered.items(), key=lambda kv: kv[0].lower()))


def find_skill_meta(
    name: str,
    catalog: Mapping[str, SkillMeta],
) -> Optional[SkillMeta]:
    """Resolve *name* against *catalog* tolerating kebab-case/snake_case/case variants."""
    if not name:
        return None
    clean = name.strip()
    if clean in catalog:
        return catalog[clean]
    target = clean.lower().replace("_", "-")
    for key, meta in catalog.items():
        if key.lower().replace("_", "-") == target:
            return meta
    return None


def _wrap_skill_text(meta: SkillMeta, raw: str) -> str:
    """Redact secrets; mark everything that does not ship with CodingAgent as foreign text."""
    redacted = redact_secrets(raw.replace("\r\n", "\n").replace("\r", "\n"))
    if meta.provenance == "bundled":
        return redacted
    return wrap_untrusted(
        f"{meta.provenance}_skill",
        redacted,
        attrs={"name": meta.name, "scope": meta.source_scope},
    )


def read_skill_content(meta: SkillMeta) -> str:
    """Read skill text, redact secrets, and wrap non-bundled skills in a nonce envelope."""
    return _wrap_skill_text(meta, meta.path.read_text(encoding="utf-8", errors="replace"))


def read_skill_file(meta: SkillMeta, relative: str) -> str:
    """Read a file that comes with a skill, under the same rules as the skill itself."""
    path = resolve_skill_file(meta.path, relative)
    return _wrap_skill_text(meta, path.read_text(encoding="utf-8", errors="replace"))


# For the added skills, by ``compact_bundled``: one description, and all of them.
_ADDED_DESC_CHARS = {False: 400, True: 200}
_ADDED_ROOM_CHARS = {False: 6_000, True: 2_000}

_OWN_CODE_SKILLS = frozenset({"agent-runner-workflow", "tool-authoring-safety"})


def render_skill_catalog(
    skills: Mapping[str, SkillMeta],
    *,
    max_desc_chars: int = 80,
    compact_bundled: bool = False,
    workdir: Optional[str | Path] = None,
) -> str:
    """Render compact progressive-disclosure skill index (~15 tokens/skill, KV-cache static).

    When *compact_bundled* is True (``nano`` / ``compact`` tiers), workspace and user
    skills keep their full ``- name: description`` entries while bundled skills collapse
    onto a single comma-separated line to save ~250 prompt tokens per turn.

    The description of an added skill says when to use it, so it gets more room than
    the bundled ones.  Many added skills share a fixed room; the rest are named only.
    """
    if workdir is not None and not (Path(workdir) / "src/config/skills/agent-runner-workflow").is_dir():
        # About CodingAgent's own code; load_skill still finds them elsewhere.
        skills = {n: m for n, m in skills.items() if m.provenance != "bundled" or m.name not in _OWN_CODE_SKILLS}
    skills = {n: m for n, m in skills.items() if not m.user_only}
    if not skills:
        return ""
    added_desc_chars = max(max_desc_chars, _ADDED_DESC_CHARS[compact_bundled])
    # The skills of the project get their room first.
    room = _ADDED_ROOM_CHARS[compact_bundled]
    described: set[str] = set()
    for name, meta in sorted(skills.items(), key=lambda kv: (kv[1].provenance != "project", kv[0].lower())):
        if meta.provenance != "bundled":
            room -= len(name) + min(len(meta.description), added_desc_chars) + 5
            if room >= 0:
                described.add(name)
    more_names: list[str] = []
    lines = ["Available skills (call load_skill(name) when relevant):"]
    bundled_names: list[str] = []
    for name in sorted(skills.keys(), key=str.lower):
        meta = skills[name]
        if compact_bundled and meta.provenance == "bundled":
            bundled_names.append(meta.name)
            continue
        desc = " ".join((meta.description or "").split())
        limit = max_desc_chars if meta.provenance == "bundled" else added_desc_chars
        if len(desc) > limit:
            desc = desc[: limit - 3].rstrip() + "..."
        safe_name = meta.name
        if meta.provenance != "bundled":
            # M-H3: Escape XML/control tags in untrusted workspace/user skill frontmatter
            from src.core.security.untrusted_envelopes import escape_envelope_closers

            safe_name = escape_envelope_closers(safe_name[:64]).replace("<", "&lt;").replace(">", "&gt;")
            desc = escape_envelope_closers(desc).replace("<", "&lt;").replace(">", "&gt;")
            if name not in described:
                more_names.append(safe_name)
                continue
        lines.append(f"- {safe_name}: {desc}")
    if more_names:
        lines.append(f"More: {', '.join(more_names)}")
    if bundled_names:
        lines.append(f"Bundled: {', '.join(bundled_names)}")
    return "\n".join(lines)
