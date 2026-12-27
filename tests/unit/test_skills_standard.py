"""Skills made for other agents work here unchanged (TG-24, TG-25, TG-26, TG-29)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.context.agent_brain_loading import (
    discover_skills,
    parse_skill_frontmatter,
    render_skill_catalog,
)
from src.core.context.skill_sources import MAX_SKILL_BYTES, USER_SKILL_DIRS, find_skill_files
from src.core.context.token_truncation import estimate_text_tokens
from src.core.context.tool_output_pruning import prune_stale_tool_outputs
from src.core.orchestration.graph.nodes.tool_output_truncation import prune_tool_outputs
from src.tools._registry import build_registry
from src.tools.skill_tools import load_skill


def _skill(folder: Path, name: str, description: str = "Does things.", body: str = "BODY") -> Path:
    path = folder / name / "SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_text(f"---\nname: {name}\ndescription: {description}\n---\n{body}\n", encoding="utf-8")
    return path


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "home"
    path.mkdir()
    monkeypatch.setattr("src.core.context.agent_brain_loading.USER_SKILL_DIRS", USER_SKILL_DIRS)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: path))
    monkeypatch.setattr("src.core.config_loader._resolve_user_config_path", lambda: path / "config.json")
    return path


@pytest.fixture
def project(tmp_path: Path) -> Path:
    path = tmp_path / "project"
    path.mkdir()
    return path


def _configure(home: Path, **skills: object) -> None:
    (home / "config.json").write_text(json.dumps({"skills": skills}), encoding="utf-8")


@pytest.mark.parametrize(
    "folder", [".agents/skills", ".claude/skills", ".config/opencode/skills", ".codingagent/skills"]
)
def test_the_users_skills_for_other_agents_are_found(home: Path, project: Path, folder: str) -> None:
    _skill(home / folder, "shared")
    assert discover_skills(project)["shared"].provenance == "user"


def test_opencode_project_skills_are_found_and_the_project_wins(home: Path, project: Path) -> None:
    _skill(project / ".opencode/skills", "same", "From the project.")
    _skill(home / ".claude/skills", "same", "From home.")
    assert discover_skills(project)["same"].description == "From the project."


def test_a_folder_from_the_configuration_is_searched_deeply(home: Path, project: Path) -> None:
    _skill(home / "packs/repo/skills", "deep-one")
    (home / "packs/repo/README.md").write_text("Not a skill.", encoding="utf-8")
    _configure(home, paths=["~/packs"])
    found = discover_skills(project)
    assert "deep-one" in found
    assert not any(name.lower() == "readme" for name in found)


def test_disabled_skills_cannot_be_seen_or_loaded(home: Path, project: Path) -> None:
    _skill(home / ".agents/skills", "marketing-mail")
    _configure(home, disabled=["marketing-*", "dry"])
    found = discover_skills(project)
    assert "marketing-mail" not in found and "dry" not in found
    assert load_skill("marketing-mail", workdir=project)["status"] == "not_found"


def test_an_untrusted_project_cannot_add_folders(home: Path, project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.core.config_loader._workspace_config_is_trusted", lambda: False)
    _skill(home / "private", "hidden-one")
    config = project / ".codingAgent/config.json"
    config.parent.mkdir()
    config.write_text(json.dumps({"skills": {"paths": [str(home / "private")]}}), encoding="utf-8")
    assert "hidden-one" not in discover_skills(project)


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("description: >-\n  Fills forms.\n  Use for PDFs.", "Fills forms. Use for PDFs."),
        ("description: |\n  Fills forms.\n  Use for PDFs.", "Fills forms. Use for PDFs."),
        ("description: Use when: the user asks", "Use when: the user asks"),
    ],
)
def test_descriptions_are_read_as_other_agents_read_them(header: str, expected: str) -> None:
    assert parse_skill_frontmatter(f"---\nname: x\n{header}\n---\nB", fallback_name="f")[1] == expected


def test_the_list_says_when_to_use_a_skill_but_stays_bounded(home: Path, project: Path) -> None:
    _skill(project / ".agents/skills", "forms", "Fills in forms. " + "Many details. " * 8 + "Use when a PDF is named.")
    assert "Use when a PDF is named." in render_skill_catalog(discover_skills(project))
    for number in range(80):
        _skill(home / ".agents/skills", f"many-{number:02}", "Long text. " * 80)
    found = discover_skills(project)
    for compact, limit in ((False, 9_000), (True, 4_500)):
        text = render_skill_catalog(found, compact_bundled=compact)
        assert len(text) < limit
        assert "many-79" in text, "every skill stays reachable by its name"
        assert "- forms: Fills in forms." in text, "the project's own skill comes first"


def test_a_skill_that_only_the_user_may_start_is_not_offered(home: Path, project: Path) -> None:
    _skill(project / ".claude/skills", "deploy", "Deploys.\ndisable-model-invocation: true")
    found = discover_skills(project)
    assert "deploy" in found
    assert "deploy" not in render_skill_catalog(found)


def test_an_oversized_skill_is_left_out(home: Path, project: Path) -> None:
    _skill(project / ".agents/skills", "huge", body="x" * (MAX_SKILL_BYTES + 1))
    assert "huge" not in discover_skills(project)


def test_the_files_of_a_skill_can_be_read_but_nothing_else(home: Path, project: Path) -> None:
    base = _skill(home / ".claude/skills", "cloud", body="See references/aws.md").parent
    (base / "references").mkdir()
    (base / "references/aws.md").write_text("AWS-TEXT", encoding="utf-8")
    (home / "secret.txt").write_text("TOP", encoding="utf-8")

    loaded = load_skill("cloud", workdir=project)
    assert loaded["files"] == ["references/aws.md"]
    assert Path(loaded["base_dir"]) == base
    assert "<user_skill" in loaded["content"]

    part = load_skill("cloud", file="references/aws.md", workdir=project)
    assert part["status"] == "ok" and "AWS-TEXT" in part["content"]
    (base / ".env").write_text("KEY=TOP", encoding="utf-8")
    for bad in (".env", "../../../secret.txt", str(home / "secret.txt"), "references/none.md"):
        refused = load_skill("cloud", file=bad, workdir=project)
        assert refused["status"] == "error" and "TOP" not in str(refused.get("content"))


def test_the_model_may_call_a_skill_of_the_project_it_works_on(home: Path, project: Path) -> None:
    """With ``--workdir`` the skill was listed, but its name was refused."""
    _skill(project / ".agents/skills", "proj-skill")
    registry = build_registry()
    registry.set_orchestrator(SimpleNamespace(working_dir=str(project)))
    schema = next(f for f in registry.get_openai_functions() if f["function"]["name"] == "load_skill")
    assert "proj-skill" in schema["function"]["parameters"]["properties"]["name"]["enum"]
    assert registry.get("load_skill")["fn"].__tool_meta__.validate_args({"name": "proj-skill"}) == []


def test_a_loaded_skill_survives_the_clearing_of_old_outputs() -> None:
    history = [{"role": "user", "content": "task"}]
    for number in range(12):
        name = "load_skill" if number == 0 else "read_file"
        history.append({"role": "tool", "tool_call_id": f"c{number}", "name": name, "content": "word " * 900})
    for cleared in (prune_tool_outputs(history, protect_tokens=6_000), prune_stale_tool_outputs(history)):
        assert cleared[1]["content"] == history[1]["content"]
        assert cleared[2]["content"] != history[2]["content"]


@pytest.mark.parametrize("context", [32_768, 100_000, 128_000])
def test_loaded_skills_stay_only_within_a_share_of_the_context(context: int) -> None:
    history = [
        {"role": "tool", "tool_call_id": f"c{n}", "name": "load_skill", "content": f"skill {n} " + "word " * 1_000}
        for n in range(20)
    ]
    cleared = prune_stale_tool_outputs(history, token_budget=context, stale_after_turns=0)
    kept = [n for n, message in enumerate(cleared) if message["content"] == history[n]["content"]]
    assert kept == list(range(20 - len(kept), 20)), "the newest ones stay"
    size = estimate_text_tokens(history[0]["content"])
    assert context // 10 - size < len(kept) * size <= context // 10


def test_a_skill_loaded_twice_takes_its_room_once() -> None:
    skill = {"role": "tool", "name": "load_skill", "content": "word " * 1_000}
    history = [{**skill, "tool_call_id": f"c{n}"} for n in range(5)]
    cleared = prune_stale_tool_outputs(history, token_budget=100_000, stale_after_turns=0)
    assert [m["content"] == skill["content"] for m in cleared] == [False] * 4 + [True]


def test_the_search_is_bounded(tmp_path: Path) -> None:
    _skill(tmp_path / "node_modules", "packaged")
    _skill(tmp_path / "a/b/c/d/e/f/g", "too-deep")
    _skill(tmp_path / "a", "near")
    assert [path.parent.name for path in find_skill_files(tmp_path)] == ["near"]
