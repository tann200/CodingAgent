"""N4 (PK-22, first part): knowledge of a pack is found for the project.

``pack_skill_dirs(workdir)`` returns the ``skills`` folders of the packs
whose ``detect`` pattern matches a file of the project.  The scan looks at
the top folder and two levels below it, without the folders that
``src/core/packs/detect.py`` skips and without ``bin`` and ``obj``; at most
2,000 entries are looked at.  A pack never comes from the project folder.
The order is by pack name, so the list does not change from call to call.

``discover_skills`` puts these folders after the user's folders and before
the bundled ones, as ``bundled``.  A skill of the user or the project with
the same name wins, and ``skills.disabled`` works.  A project without a
matching pack sees exactly the skills it saw before.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict

import pytest

from src.core.context.agent_brain_loading import discover_skills
from src.core.context.skill_sources import USER_SKILL_DIRS
from src.core.packs.pack_skills import pack_skill_dirs

#: The packs that ship with the installation (src/config/packs).
_PACKS_ROOT = Path(__file__).resolve().parents[2] / "src" / "config" / "packs"


def _skill(folder: Path, name: str, description: str = "Does things.") -> Path:
    path = folder / name / "SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_text(
        f"---\nname: {name}\ndescription: {description}\n---\nBODY\n", encoding="utf-8"
    )
    return path


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "home"
    path.mkdir()
    monkeypatch.setattr("src.core.context.agent_brain_loading.USER_SKILL_DIRS", USER_SKILL_DIRS)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: path))
    monkeypatch.setattr(
        "src.core.config_loader._resolve_user_config_path", lambda: path / "config.json"
    )
    return path


def _discover(project: Path, home: Path) -> Dict[str, object]:
    """Discovery with an isolated home and no bundled skill folders."""
    return discover_skills(project, home_dir=home, bundled_dirs=[])


def _configure(home: Path, **skills: object) -> None:
    (home / "config.json").write_text(json.dumps({"skills": skills}), encoding="utf-8")


def test_a_godot_project_offers_godot_checks(home: Path, tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "project.godot").write_text("[application]\n", encoding="utf-8")
    assert pack_skill_dirs(project) == [_PACKS_ROOT / "godot" / "skills"]
    found = _discover(project, home)
    assert "godot-checks" in found
    meta = found["godot-checks"]
    assert meta.provenance == "bundled"
    assert meta.source_scope == "bundled"
    assert meta.description == (
        "Import a Godot project headless and run its main scene briefly, "
        "failing on script errors."
    )


def test_a_dotnet_project_offers_dotnet_checks(home: Path, tmp_path: Path) -> None:
    project = tmp_path / "project"
    (project / "src" / "Game").mkdir(parents=True)
    (project / "src" / "Game" / "Game.csproj").write_text("<Project/>", encoding="utf-8")
    assert pack_skill_dirs(project) == [_PACKS_ROOT / "dotnet" / "skills"]
    found = _discover(project, home)
    assert "dotnet-checks" in found
    meta = found["dotnet-checks"]
    assert meta.provenance == "bundled"
    assert meta.description == "Build a C# project, run one test, read compiler errors."


def test_an_empty_project_offers_neither(home: Path, tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    assert pack_skill_dirs(project) == []
    assert _discover(project, home) == {}


@pytest.mark.parametrize(
    ("relpath", "pack"),
    [
        ("game/project.godot", "godot"),
        ("MyApp.sln", "dotnet"),
        ("MyApp.slnx", "dotnet"),
        ("src/Game/Game.csproj", "dotnet"),
    ],
)
def test_a_detect_pattern_matches_at_the_top_and_two_levels_below(
    home: Path, tmp_path: Path, relpath: str, pack: str
) -> None:
    project = tmp_path / "project"
    marker = project / relpath
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("x", encoding="utf-8")
    assert pack_skill_dirs(project) == [_PACKS_ROOT / pack / "skills"]


@pytest.mark.parametrize(
    "relpath",
    [
        "node_modules/game/project.godot",
        ".git/game/project.godot",
        "bin/app/project.godot",
        "obj/Debug/project.godot",
        ".venv/game/project.godot",
        "target/release/project.godot",
        "dist/app/project.godot",
        "build/app/project.godot",
    ],
)
def test_the_folders_that_are_skipped_are_not_searched(
    home: Path, tmp_path: Path, relpath: str
) -> None:
    project = tmp_path / "project"
    marker = project / relpath
    marker.parent.mkdir(parents=True)
    marker.write_text("x", encoding="utf-8")
    assert pack_skill_dirs(project) == []


def test_the_scan_does_not_go_below_two_levels(home: Path, tmp_path: Path) -> None:
    project = tmp_path / "project"
    (project / "src" / "game").mkdir(parents=True)
    (project / "src" / "game" / "project.godot").write_text("x", encoding="utf-8")
    assert pack_skill_dirs(project) == [_PACKS_ROOT / "godot" / "skills"]
    deep = tmp_path / "deep"
    (deep / "src" / "one" / "two").mkdir(parents=True)
    (deep / "src" / "one" / "two" / "project.godot").write_text("x", encoding="utf-8")
    assert pack_skill_dirs(deep) == []


def test_at_most_2000_entries_are_looked_at(home: Path, tmp_path: Path) -> None:
    # The marker sorts after the fillers, so the cap stops the scan before it.
    full = tmp_path / "full"
    full.mkdir()
    for i in range(1, 2501):
        (full / f"aaa_{i:04d}.txt").write_text("x", encoding="utf-8")
    (full / "project.godot").write_text("x", encoding="utf-8")
    assert pack_skill_dirs(full) == []
    # The control: the same marker with few fillers is found.
    few = tmp_path / "few"
    few.mkdir()
    for i in range(1, 11):
        (few / f"aaa_{i:04d}.txt").write_text("x", encoding="utf-8")
    (few / "project.godot").write_text("x", encoding="utf-8")
    assert pack_skill_dirs(few) == [_PACKS_ROOT / "godot" / "skills"]


def test_a_user_or_project_skill_of_the_same_name_wins(home: Path, tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "project.godot").write_text("x", encoding="utf-8")
    _skill(home / ".agents/skills", "godot-checks", "From home.")
    _skill(project / ".codingagent/skills", "godot-checks", "From the project.")
    found = _discover(project, home)
    assert found["godot-checks"].description == "From the project."
    assert found["godot-checks"].provenance == "project"
    # With only the user's skill, the user's wins over the pack's.
    other = tmp_path / "other"
    other.mkdir()
    (other / "project.godot").write_text("x", encoding="utf-8")
    found = _discover(other, home)
    assert found["godot-checks"].description == "From home."
    assert found["godot-checks"].provenance == "user"


def test_disabled_pack_skills_are_left_out(home: Path, tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "project.godot").write_text("x", encoding="utf-8")
    assert "godot-checks" in _discover(project, home)
    _configure(home, disabled=["godot-checks"])
    assert "godot-checks" not in _discover(project, home)


def test_a_project_without_a_matching_pack_is_exactly_as_before(
    home: Path, tmp_path: Path
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    _skill(project / ".codingagent/skills", "mine", "Only mine.")
    (project / "go.mod").write_text("module example.com/x\n", encoding="utf-8")
    # The go pack matches go.mod but has no skills folder of its own.
    assert pack_skill_dirs(project) == []
    found = _discover(project, home)
    assert set(found) == {"mine"}


def test_a_pack_inside_the_project_is_not_used(home: Path, tmp_path: Path) -> None:
    project = tmp_path / "project"
    pack = project / "packs" / "fake"
    _skill(pack / "skills", "fake-checks", "Not really a pack.")
    (pack / "pack.json").write_text(
        json.dumps({"name": "fake", "description": "Inside the project.", "detect": ["*.zzz"]}),
        encoding="utf-8",
    )
    (project / "x.zzz").write_text("x", encoding="utf-8")
    assert pack_skill_dirs(project) == []
    assert "fake-checks" not in _discover(project, home)


def test_the_order_is_stable_and_by_pack_name(home: Path, tmp_path: Path) -> None:
    project = tmp_path / "project"
    (project / "src" / "Game").mkdir(parents=True)
    (project / "project.godot").write_text("x", encoding="utf-8")
    (project / "src" / "Game" / "Game.csproj").write_text("x", encoding="utf-8")
    expected = [_PACKS_ROOT / "dotnet" / "skills", _PACKS_ROOT / "godot" / "skills"]
    assert pack_skill_dirs(project) == expected
    assert pack_skill_dirs(project) == expected  # the same on the next call
    first = _discover(project, home)
    second = _discover(project, home)
    assert first == second
    assert {"dotnet-checks", "godot-checks"} <= set(first)
