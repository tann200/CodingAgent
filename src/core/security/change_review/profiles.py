"""S7: profiles and required points, read from the user's preferences.
S8: the harness finds the profile itself and stores what it finds.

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

S8 adds the detection.  ``detect_and_store`` finds the profile(s) of a
project from the packs, the packages and the areas in the code, and stores
them additively in a ``profiles`` list — each with its source (``found`` or
``chosen``) and the day it was found.  A project with several parts has
several profiles and the points add up; points are never removed by the
harness or the model.  An area is a signal for a profile only when that
profile is the only one that cares about the point besides the defaults —
otherwise the area says nothing about which profile the project is.  An
unclear project gets no profile and the defaults count (the safe setting
for a user who never reads the line).  ``choose_profile`` records a profile
the user chose (``--profile``); ``profile_assumption_note`` and
``provenance`` say what was assumed and where each point comes from.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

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


def _entry_from_data(data: Dict[str, Any], root: Any) -> Dict[str, Any]:
    """The stored entry for *root* inside loaded preferences *data*: the
    nearest stored folder at or above it.  A folder below a project is the
    same project.  The locked writers use it on the fresh data (S8 review,
    point 2), so their change is applied to what the file holds now."""
    section = data.get("security") if isinstance(data, dict) else None
    projects = section.get("projects") if isinstance(section, dict) else None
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


def _put_entry_in_data(data: Dict[str, Any], root: Any, entry: Dict[str, Any]) -> None:
    """Store *entry* for *root* inside loaded preferences *data* — the
    locked writers use it (S8 review, point 2)."""
    security = data.get("security")
    if not isinstance(security, dict):
        security = {}
        data["security"] = security
    projects = security.get("projects")
    if not isinstance(projects, dict):
        projects = {}
        security["projects"] = projects
    key = project_key(root)
    if entry:
        projects[key] = entry
    else:
        projects.pop(key, None)


def project_entry(root: Any) -> Dict[str, Any]:
    """The stored entry for *root*: the nearest stored folder at or above it.
    A folder below a project is the same project."""
    try:
        from src.core.user_prefs import UserPrefs

        prefs = UserPrefs.load()
        return _entry_from_data(prefs.data if prefs is not None else {}, root)
    except Exception as exc:  # a missing preference is no failure of the check
        logger.debug("profiles: the preferences could not be read: %s", type(exc).__name__)
        return {}


def is_off(root: Any) -> bool:
    """Whether the user turned the security review off for this project."""
    return project_entry(root).get("off") is True


def _stored_profile_ids(entry: Dict[str, Any]) -> List[str]:
    """The profile ids that count for this project (S8): the one the user
    chose — the legacy single ``profile`` key of S7 — and every entry of the
    ``profiles`` list the detection stored, deduplicated, the chosen one
    first.  A project with several parts has several profiles."""
    ids: List[str] = []
    legacy = str(entry.get("profile") or "").strip()
    if legacy:
        ids.append(legacy)
    stored = entry.get("profiles")
    if isinstance(stored, list):
        for one in stored:
            if isinstance(one, dict):
                pid = str(one.get("id") or "").strip()
                if pid and pid not in ids:
                    ids.append(pid)
    return ids


def effective_required(root: Any) -> List[str]:
    """The required points of this project: the user's explicit list, else
    the points of every profile that counts added together, else the default
    that applies everywhere.  Empty when off.  The harness and the model add
    points and never remove them (S8): detection grows the explicit list
    when one stands, and the profiles list when it does not."""
    return _effective_required_entry(project_entry(root))


def _effective_required_entry(entry: Dict[str, Any]) -> List[str]:
    """The required points of a stored *entry* — the same read, on the entry
    itself.  S8 item 2 seeds the explicit list with it, so the answered
    points never remove what already counts."""
    if entry.get("off") is True:
        return []
    known = points()
    explicit = entry.get("required")
    if isinstance(explicit, list) and explicit:
        picked = [str(name) for name in explicit if str(name) in known]
        if picked:
            return picked
    picked = []
    for pid in _stored_profile_ids(entry):
        chosen = profile(pid)
        if chosen is None:
            continue
        found = chosen.get("required")
        if isinstance(found, list):
            for name in found:
                name = str(name)
                if name in known and name not in picked:
                    picked.append(name)
    if picked:
        return picked
    return default_required()


def always_categories(root: Any) -> Set[str]:
    """The OWASP categories that always count for this project: the areas of
    the ``always`` lists of every profile that counts, as category prefixes
    (``A01``).  With several profiles the areas add up (S8)."""
    entry = project_entry(root)
    known = points()
    categories: Set[str] = set()
    for pid in _stored_profile_ids(entry):
        chosen = profile(pid)
        if chosen is None:
            continue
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
    The model cannot do this: its tools write inside the workspace only.
    S8 review, point 2: through the one locked read-modify-write — the
    entry is put into the file's fresh content, so a concurrent save of
    another part of the file is not written back over."""
    from src.core.user_prefs import update_prefs

    def _apply(data: Dict[str, Any]) -> Dict[str, Any]:
        _put_entry_in_data(data, root, entry)
        return data

    update_prefs(_apply)


def change_project_security(root: Any, changed: Dict[str, Any]) -> None:
    """The choice of the user in the settings: only the *changed* fields.  What
    the harness found and the answers of the setup stay.  A file that cannot be
    read raises: a choice that was not stored is not called saved."""
    from src.core.user_prefs import update_prefs

    def _apply(data: Dict[str, Any]) -> Dict[str, Any]:
        entry = dict(_entry_from_data(data, root))
        entry.update(changed)
        _put_entry_in_data(data, root, entry)
        return data

    update_prefs(_apply, strict=True)


def _grow_required(entry: Dict[str, Any], pids: List[str]) -> None:
    """S8: grow the explicit required list with the required points of the
    profiles *pids*, when an explicit list stands.  Points are added and
    never removed; when no list stands the profiles' points are read from
    the list at read time, so there is nothing to grow."""
    known = points()
    explicit = entry.get("required")
    if not isinstance(explicit, list):
        return
    merged = [str(name) for name in explicit]
    for pid in pids:
        chosen = profile(pid)
        if chosen is None:
            continue
        found = chosen.get("required")
        if isinstance(found, list):
            for name in found:
                name = str(name)
                if name in known and name not in merged:
                    merged.append(name)
    entry["required"] = merged


def choose_profile(root: Any, profile_id: str, now: Optional[date] = None) -> None:
    """S8: record that the user chose *profile_id* for this project
    (``--profile`` or the settings screen).  Additive: the profile joins the
    ones that count, with the source ``chosen``, and grows the explicit
    required list when one stands.  Nothing is removed.  S8 review, point 2:
    the merge runs on the file's fresh content inside the lock."""
    from src.core.user_prefs import update_prefs

    pid = str(profile_id)
    since = (now or date.today()).isoformat()

    def _apply(data: Dict[str, Any]) -> Dict[str, Any]:
        entry = dict(_entry_from_data(data, root))
        if pid not in _stored_profile_ids(entry):
            stored = entry.get("profiles")
            plist = (
                [dict(one) for one in stored if isinstance(one, dict)]
                if isinstance(stored, list)
                else []
            )
            plist.append({"id": pid, "source": "chosen", "since": since})
            entry["profiles"] = plist
        entry["profile"] = pid
        _grow_required(entry, [pid])
        _put_entry_in_data(data, root, entry)
        return data

    update_prefs(_apply)


def detect_and_store(root: Any, now: Optional[date] = None) -> Dict[str, Any]:
    """S8 items 1 and 3: find the profile(s) of this project from the packs,
    the packages and the areas in the code, and store them additively.

    Returns what is new and what now counts, for the one line above the
    input and the receipt: ``first_open`` (no entry stood before), ``new``
    (the profile ids this detection added), ``profiles`` (the ids that count
    now) and ``required`` (the points that apply now).  The line goes away
    with the first message and does not come back: an entry that stands —
    even one that found nothing — ends the first open.  Points are never
    removed by the harness or the model.  S8 review, point 2: the entry is
    read, merged and stored on the file's fresh content inside the lock, so
    a concurrent save of another part of the file survives."""
    from src.core.io_utils import is_private_mode
    from src.core.user_prefs import UserPrefs, update_prefs

    found_ids = found_profiles(root)
    today = (now or date.today()).isoformat()
    outcome: Dict[str, Any] = {}

    def _apply(data: Dict[str, Any]) -> Dict[str, Any]:
        entry = dict(_entry_from_data(data, root))
        first_open = not entry
        stored_ids = _stored_profile_ids(entry)
        new_ids = [pid for pid in found_ids if pid not in stored_ids]
        if first_open or new_ids:
            stored = entry.get("profiles")
            plist = (
                [dict(one) for one in stored if isinstance(one, dict)]
                if isinstance(stored, list)
                else []
            )
            for pid in new_ids:
                plist.append({"id": pid, "source": "found", "since": today})
            entry["profiles"] = plist
            entry["detected"] = today
            if not str(entry.get("profile") or "").strip() and plist:
                entry["profile"] = str(plist[0].get("id") or "")
            _grow_required(entry, new_ids)
            _put_entry_in_data(data, root, entry)
        outcome["first_open"] = first_open
        outcome["new"] = new_ids
        outcome["profiles"] = _stored_profile_ids(entry)
        outcome["required"] = _effective_required_entry(entry)
        return data

    if is_private_mode():
        _apply(UserPrefs.load().data)  # what counts now; a private run stores no project
    else:
        update_prefs(_apply)
    return outcome


def security_state_note(root: Any) -> str:
    """What the receipt says about this project's security review: empty
    while it is on, a line when the user turned it off."""
    if is_off(root):
        return "Security review is off for this project (the user turned it off; a file in the project cannot)."
    return ""


def _profile_source(entry: Dict[str, Any], pid: str) -> str:
    """Where the profile *pid* comes from: ``found`` (the detection stored
    it) or ``chosen`` (the user picked it — the legacy single key)."""
    stored = entry.get("profiles")
    if isinstance(stored, list):
        for one in stored:
            if isinstance(one, dict) and str(one.get("id") or "") == pid:
                return str(one.get("source") or "found")
    return "chosen"


def profile_assumption_note(root: Any) -> str:
    """S8 item 2: what the harness assumed about this project's security,
    for the receipt of a headless run where nothing is asked.  It names the
    profiles that count and where each comes from, or says that the project
    is unclear and the defaults apply — the safe setting.  Empty when the
    review is off (the security note already says so)."""
    entry = project_entry(root)
    if entry.get("off") is True:
        return ""
    ids = _stored_profile_ids(entry)
    required = effective_required(root)
    if not ids:
        note = "No security profile was found for this project — the defaults apply: " + ", ".join(required) + "."
    else:
        parts = [f"{pid} ({_profile_source(entry, pid)})" for pid in ids]
        note = "Security profile: " + ", ".join(parts) + ". Required: " + ", ".join(required) + "."
    audience = str(entry.get("audience") or "")
    if audience:
        note += f" The user said it is for {audience}."
    return note


def provenance(root: Any) -> Dict[str, Any]:
    """S8 item 4: where each required point of this project comes from and
    since when, for ``/project``.  A point is *found* (a profile the harness
    found), *chosen* (the user picked the profile or the point), or *always*
    (required everywhere, no profile).  Each profile names its source and
    the day it was found."""
    entry = project_entry(root)
    ids = _stored_profile_ids(entry)
    required = effective_required(root)
    known = points()
    src_of: Dict[str, Tuple[str, str]] = {}
    stored = entry.get("profiles")
    if isinstance(stored, list):
        for one in stored:
            if isinstance(one, dict):
                pid = str(one.get("id") or "")
                if pid:
                    src_of[pid] = (str(one.get("source") or "found"), str(one.get("since") or ""))
    legacy = str(entry.get("profile") or "").strip()
    if legacy and legacy not in src_of:
        src_of[legacy] = ("chosen", "")
    point_from: Dict[str, str] = {}
    point_since: Dict[str, str] = {}
    for pid in ids:
        source, since = src_of.get(pid, ("found", ""))
        chosen = profile(pid)
        if chosen is None:
            continue
        found = chosen.get("required")
        if isinstance(found, list):
            for name in found:
                name = str(name)
                if name in known and name not in point_from:
                    point_from[name] = source
                    point_since[name] = since
    explicit = entry.get("required")
    if isinstance(explicit, list):
        for name in explicit:
            name = str(name)
            if name in known and name not in point_from:
                point_from[name] = "chosen"
                point_since[name] = ""
    return {
        "off": entry.get("off") is True,
        "profiles": [
            {"id": pid, "from": src_of.get(pid, ("found", ""))[0], "since": src_of.get(pid, ("found", ""))[1]}
            for pid in ids
        ],
        "points": [
            {"point": name, "from": point_from.get(name, "always"), "since": point_since.get(name, "")}
            for name in required
        ],
    }


# --- detection: the packs, the packages and the areas in the code -----------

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

#: Dependency names that suggest a profile.  S7 took the strongest match
#: only (``suggest_profile`` returns the first); S8 detection lets every
#: matching row count — a project with react and express has a web-page and a
#: web-api part, and the points add up.
_FILE_HINTS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("stripe", "paypal", "braintree", "django-oscar"), "payment"),
    (("react", "vue", "nuxt", "svelte", "@angular"), "web-page"),
    (("express", "fastify", "koa", "fastapi", "django", "flask", "spring-boot", "gin-gonic"), "web-api"),
    (("pyqt", "pyside", "tkinter", "kivy", "wxpython", "wpf", "winui"), "desktop"),
    (("click", "typer", "docopt", "commander", "cobra", "clap"), "command-line"),
)

#: The S8 detection bounds, like the review's walk: at most this many files
#: are read and at most this many seconds are spent, so finding never delays
#: the first answer.
_DETECT_FILES = 200
_DETECT_SECONDS = 2.0

#: Heavy directories the detection walk does not enter (the review's list).
_DETECT_SKIP = frozenset(
    {"node_modules", "dist", "build", "target", "vendor", "__pycache__", ".venv", "venv",
     ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox", "site-packages", ".git"}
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


def _distinctive_points() -> Dict[str, str]:
    """S8: the points that exactly one profile cares about, besides the
    points required everywhere.  An area that matches such a point is a
    signal for that profile alone; an area that matches a point several
    profiles share — or a default — says nothing about which profile the
    project is, so it suggests none.  With the shipped data this leaves
    misconfiguration (web-api), and logging (payment)."""
    defaults = set(default_required())
    holders: Dict[str, Set[str]] = {}
    for prof in profiles():
        pid = str(prof.get("id", ""))
        for key in ("required", "always"):
            found = prof.get(key)
            if isinstance(found, list):
                for name in found:
                    holders.setdefault(str(name), set()).add(pid)
    return {name: next(iter(pids)) for name, pids in holders.items() if len(pids) == 1 and name not in defaults}


def _area_profile_ids(root: Path) -> List[str]:
    """The profiles the areas in the code suggest: a profile when the code
    holds an area that matches one of its distinctive points.  The whole
    files are read as the change — the review's reading — bounded like its
    walk, so this never delays the first answer."""
    from src.core.security.change_review.areas import _is_area_file, areas_of, Change

    distinct = _distinctive_points()
    if not distinct:
        return []
    known = points()
    deadline = time.monotonic() + _DETECT_SECONDS
    ids: List[str] = []
    stack: List[Path] = [root]
    seen = 0
    while stack and seen < _DETECT_FILES and time.monotonic() < deadline:
        current = stack.pop()
        try:
            children = sorted(current.iterdir())
        except OSError:
            continue
        for child in children:
            try:
                if child.is_dir():
                    if child.name not in _DETECT_SKIP and not child.name.startswith("."):
                        stack.append(child)
                    continue
                seen += 1
                if seen > _DETECT_FILES:
                    break
                if not _is_area_file(child.name, child.suffix.lower()):
                    continue
                text = child.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            try:
                rel = child.relative_to(root).as_posix()
                found_areas = areas_of([Change(rel, None, text)])
            except (OSError, ValueError):
                continue
            for area in found_areas:
                for point_name, pid in distinct.items():
                    point = known.get(point_name)
                    if isinstance(point, dict) and _matches(point, area) and pid not in ids:
                        ids.append(pid)
    return ids


def found_profiles(root: Any) -> List[str]:
    """S8: the profiles the packs, the packages and the areas in the code
    suggest — all of them.  A project with several parts has several
    profiles and the points add up.  Empty when the project is unclear: then
    only what is required everywhere counts, and the line says so."""
    path = Path(str(root))
    found: List[str] = []

    def add(pid: str) -> None:
        if pid and pid not in found:
            found.append(pid)

    texts: List[str] = []
    for name in ("package.json", "requirements.txt", "pyproject.toml", "setup.py", "Cargo.toml", "go.mod"):
        try:
            texts.append((path / name).read_text(encoding="utf-8", errors="replace").lower())
        except OSError:
            continue
    blob = "\n".join(texts)
    for needles, pid in _FILE_HINTS:
        if any(needle in blob for needle in needles):
            add(pid)
    try:
        from src.core.packs.detect import packs_for

        names = {str(pack.name).lower() for pack, _folder in packs_for(path, [])}
    except Exception:
        names = set()
    for name, pid in _PACK_HINTS.items():
        if name in names:
            add(pid)
    for pid in _area_profile_ids(path):
        add(pid)
    return found


__all__ = [
    "always_categories",
    "choose_profile",
    "default_required",
    "detect_and_store",
    "effective_required",
    "found_profiles",
    "is_off",
    "points",
    "profile",
    "profile_assumption_note",
    "profiles",
    "project_entry",
    "project_key",
    "provenance",
    "required_point_of",
    "security_state_note",
    "set_project_security",
    "suggest_profile",
]
