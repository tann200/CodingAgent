"""S7: profiles and required points, read from the user's preferences.

The profile data is in ``src/config/quality/profiles.json``: the points
(short names of the places a change touches — the areas of S1 by their OWASP
category and, when it names one, the reason) and the seven profiles, each
naming the areas of S1 that always count and those that are required.
Required everywhere, without a profile: rights on an address with an id,
sign-in, payment.

The choice is the user's, stored in the preferences of the user
(``"security": {"projects": {"<folder>": {"profile": …, "required": […],
"off": …}}}``) and never read from the project: a file there could switch it
off, and the model cannot write the preferences.  Paths on Windows are one
project however they are spelled — ``C:\\work\\Shop`` and ``c:/work/shop/``
are the same project — and a folder below a project is the same project: the
nearest stored folder at or above the working directory wins.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from src.core.security.change_review.areas import Area

logger = logging.getLogger(__name__)

#: The data of the points and the profiles, beside the other quality data.
_DATA = Path(__file__).resolve().parents[3] / "config" / "quality" / "profiles.json"


def _data() -> Dict[str, Any]:
    """The profile data; ``{}`` when it cannot be read (the defaults stand)."""
    try:
        data = json.loads(_DATA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def points() -> Dict[str, Dict[str, Any]]:
    """The points of the data, by their short name."""
    found = _data().get("points")
    return found if isinstance(found, dict) else {}


def default_required() -> List[str]:
    """The required points that apply everywhere, without a profile."""
    found = _data().get("default_required")
    return [str(name) for name in found] if isinstance(found, list) else []


def profiles() -> List[Dict[str, Any]]:
    """The profiles of the data."""
    found = _data().get("profiles")
    return [one for one in found if isinstance(one, dict)] if isinstance(found, list) else []


def profile(profile_id: str) -> Optional[Dict[str, Any]]:
    """The profile of that id, or ``None``."""
    for one in profiles():
        if str(one.get("id", "")) == str(profile_id):
            return one
    return None


def _matches(point: Dict[str, Any], area: Area) -> bool:
    """Whether the point of the data fits the area: its categories and, when
    it names one, the reason — the same reading as the scenarios of S3."""
    when = point.get("when") or {}
    categories = when.get("categories") or []
    if categories and not any(str(area.category).startswith(str(category)) for category in categories):
        return False
    reason = when.get("reason")
    return reason is None or str(reason).lower() in area.reason.lower()


def project_key(folder: Any) -> str:
    """One project however its path is spelled: resolved, one case, no
    trailing slash, forward slashes.  ``C:\\work\\Shop`` and ``c:/work/shop/``
    are the same key."""
    text = str(folder).replace("\\", "/").strip()
    try:
        text = str(Path(text).resolve()).replace("\\", "/")
    except (OSError, ValueError):
        pass
    text = text.rstrip("/")
    return text.lower() or "/"


def _security_section() -> Dict[str, Any]:
    """The ``security`` section of the user's preferences."""
    try:
        from src.core.user_prefs import UserPrefs

        prefs = UserPrefs.load()
    except Exception as exc:  # a missing preference is no failure of the check
        logger.debug("profiles: the preferences could not be read: %s", type(exc).__name__)
        return {}
    section = prefs.data.get("security") if prefs is not None else None
    return section if isinstance(section, dict) else {}


def project_entry(root: Any) -> Dict[str, Any]:
    """The stored entry for *root*: the nearest stored folder at or above it.
    A folder below a project is the same project."""
    projects = _security_section().get("projects")
    if not isinstance(projects, dict):
        return {}
    normalized: Dict[str, Dict[str, Any]] = {}
    for key, value in projects.items():
        if isinstance(value, dict):
            normalized[project_key(key)] = value
    try:
        path = Path(str(root)).resolve()
    except (OSError, ValueError):
        path = Path(str(root))
    for candidate in (path, *path.parents):
        entry = normalized.get(project_key(candidate))
        if entry is not None:
            return entry
    return {}


def is_off(root: Any) -> bool:
    """Whether the user turned the security review off for this project."""
    return project_entry(root).get("off") is True


def effective_required(root: Any) -> List[str]:
    """The required points of this project: the user's explicit list, else
    the profile's, else the default that applies everywhere.  Empty when off."""
    entry = project_entry(root)
    if entry.get("off") is True:
        return []
    known = points()
    explicit = entry.get("required")
    if isinstance(explicit, list) and explicit:
        picked = [str(name) for name in explicit if str(name) in known]
        if picked:
            return picked
    chosen = profile(str(entry.get("profile") or ""))
    if chosen is not None:
        found = chosen.get("required")
        if isinstance(found, list):
            return [str(name) for name in found if str(name) in known]
    return default_required()


def always_categories(root: Any) -> Set[str]:
    """The OWASP categories that always count for this project: the areas of
    the profile's ``always`` list, as category prefixes (``A01``)."""
    entry = project_entry(root)
    chosen = profile(str(entry.get("profile") or ""))
    if chosen is None:
        return set()
    known = points()
    categories: Set[str] = set()
    found = chosen.get("always")
    if isinstance(found, list):
        for name in found:
            point = known.get(str(name))
            if isinstance(point, dict):
                for category in (point.get("when") or {}).get("categories") or []:
                    categories.add(str(category))
    return categories


def required_point_of(area: Area, root: Any) -> str:
    """The required point of this project that *area* belongs to, or ``""``.
    A required point that does not apply (no area) costs nothing."""
    for name in effective_required(root):
        point = points().get(name)
        if isinstance(point, dict) and _matches(point, area):
            return name
    return ""


def set_project_security(root: Any, entry: Dict[str, Any]) -> None:
    """Store the security entry for *root* in the preferences of the user.
    The model cannot do this: its tools write inside the workspace only."""
    from src.core.user_prefs import UserPrefs

    prefs = UserPrefs.load()
    security = prefs.data.setdefault("security", {})
    projects = security.setdefault("projects", {})
    key = project_key(root)
    if entry:
        projects[key] = entry
    else:
        projects.pop(key, None)
    prefs.save()


def security_state_note(root: Any) -> str:
    """What the receipt says about this project's security review: empty
    while it is on, a line when the user turned it off."""
    if is_off(root):
        return "Security review is off for this project (the user turned it off; a file in the project cannot)."
    return ""


# --- the suggestion from the packs and the files of the project -------------

#: The pack names that suggest a profile.
_PACK_HINTS = {
    "web": "web-page",
    "playwright": "web-page",
    "godot": "game",
    "rust": "library",
    "go": "library",
    "java": "library",
    "dotnet": "desktop",
}

#: Dependency names that suggest a profile, strongest signal first.
_FILE_HINTS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("stripe", "paypal", "braintree", "django-oscar"), "payment"),
    (("react", "vue", "nuxt", "svelte", "@angular"), "web-page"),
    (("express", "fastify", "koa", "fastapi", "django", "flask", "spring-boot", "gin-gonic"), "web-api"),
    (("pyqt", "pyside", "tkinter", "kivy", "wxpython", "wpf", "winui"), "desktop"),
    (("click", "typer", "docopt", "commander", "cobra", "clap"), "command-line"),
)


def suggest_profile(root: Any) -> str:
    """The profile the packs and the files of the project suggest, or ``""``.
    The suggestion is advice for the settings screen; the user chooses."""
    path = Path(str(root))
    texts: List[str] = []
    for name in ("package.json", "requirements.txt", "pyproject.toml", "setup.py", "Cargo.toml", "go.mod"):
        try:
            texts.append((path / name).read_text(encoding="utf-8", errors="replace").lower())
        except OSError:
            continue
    blob = "\n".join(texts)
    for needles, suggestion in _FILE_HINTS:
        if any(needle in blob for needle in needles):
            return suggestion
    try:
        from src.core.packs.detect import packs_for

        names = {str(pack.name).lower() for pack, _folder in packs_for(path, [])}
    except Exception:
        names = set()
    for name, suggestion in _PACK_HINTS.items():
        if name in names:
            return suggestion
    return ""


__all__ = [
    "always_categories",
    "default_required",
    "effective_required",
    "is_off",
    "points",
    "profile",
    "profiles",
    "project_entry",
    "project_key",
    "required_point_of",
    "security_state_note",
    "set_project_security",
    "suggest_profile",
]
