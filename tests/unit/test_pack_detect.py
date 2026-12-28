"""PK-3: find the closest project for each changed file."""

import json
import os

import pytest

from src.core.orchestration.whole_suite import _SKIP
from src.core.packs import pack_file
from src.core.packs.detect import packs_for


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    user = tmp_path / "user"
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(user))
    monkeypatch.setattr(pack_file, "_BUNDLED", tmp_path / "empty")
    for name, pattern in [("go", "go.mod"), ("ts", "tsconfig.json"), ("godot", "project.godot"), ("dotnet", "*.csproj")]:
        path = user / "packs" / name / "pack.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(dict(name=name, description=name, detect=[pattern], sources=[],
                                        checks=[], tools=[], visual=False)))
    return root.resolve()


def files(root, *names):
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()


def found(root, *changed):
    return [(pack.name, folder.relative_to(root).as_posix()) for pack, folder in packs_for(root, changed)]


def test_nearest_project_per_change(repo):
    files(repo, "project.godot", "api/go.mod", "api/src/main.go", "web/tsconfig.json", "web/src/app.ts")
    assert found(repo, "api/src/main.go", repo / "web/src/app.ts") == [("go", "api"), ("ts", "web")]
    assert found(repo, "api/src/deleted.go") == [("go", "api")]
    assert found(repo, "readme.md") == [("godot", ".")]


def test_two_packs_in_one_folder(repo):
    files(repo, "game/Game.csproj", "game/project.godot", "game/src/Scene.cs")
    assert found(repo, "game/src/Scene.cs") == [("dotnet", "game"), ("godot", "game")]


def test_no_changes_only_root_and_children(repo):
    files(repo, "go.mod", "web/tsconfig.json", "other/game/project.godot")
    assert found(repo) == [("go", "."), ("ts", "web")]


def test_rank_distinct_files_then_name_then_folder(repo):
    files(repo, "a/go.mod", "b/go.mod", "c/project.godot", "z/tsconfig.json")
    changed = ["z/a.ts", "z/b.ts", "b/x.go", repo / "b/x.go", "a/x.go", "c/Game.cs"]
    expected = [("ts", "z"), ("go", "a"), ("go", "b")]
    assert found(repo, *changed) == found(repo, *reversed(changed)) == expected


def test_unknown_and_outside_changes_do_not_trigger_fallback(repo):
    files(repo, "other.txt", "../go.mod")
    assert found(repo) == found(repo, "other.txt") == []
    files(repo, "go.mod")
    assert found(repo, "../bad.go", repo.parent / "bad.go", "dir/../../bad.go") == []


@pytest.mark.parametrize("folder", sorted(_SKIP))
def test_skipped_folders(repo, folder):
    files(repo, f"{folder}/go.mod")
    assert found(repo) == []
    files(repo, "tsconfig.json")
    assert found(repo, f"{folder}/nested/a.go") == []


@pytest.mark.skipif(os.name != "nt", reason="Windows path aliases")
def test_windows_aliases_cannot_bypass_skipped_folders(repo):
    files(repo, "BUILD/go.mod")
    assert found(repo) == []
    files(repo, "tsconfig.json")
    assert found(repo, "BUILD/main.go", "build./main.go", "build /main.go") == []


def test_no_directory_links_even_with_parent_traversal(repo):
    outside = repo.parent / "outside"
    files(outside, "go.mod", "nested/a.go")
    link = repo / "linked"
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(outside), str(link))
    else:
        link.symlink_to(outside, target_is_directory=True)
    assert found(repo) == []
    files(repo, "tsconfig.json")
    assert found(repo, "linked/nested/a.go", "linked/../x.ts") == []


def test_marker_must_be_a_regular_file(repo):
    (repo / "folder.csproj").mkdir()
    assert found(repo) == []


def test_linked_marker_is_ignored(repo):
    files(repo.parent, "go.mod")
    try:
        (repo / "go.mod").symlink_to(repo.parent / "go.mod")
    except OSError:
        pytest.skip("File symlinks unavailable")
    assert found(repo, "main.go") == found(repo) == []


def test_a_workspace_that_is_given_through_a_link(repo):
    files(repo, "api/go.mod", "api/main.go")
    link = repo.parent / "link"
    try:
        link.symlink_to(repo, target_is_directory=True)
    except OSError:
        pytest.skip("Directory symlinks unavailable")
    assert [(p.name, f) for p, f in packs_for(link, [link / "api/main.go"])] == [("go", repo / "api")]


def test_cloud_files_are_files_and_links_are_not():
    """OneDrive marks its files as reparse points."""
    from types import SimpleNamespace

    from src.core.packs import detect

    for tag, kind in ((0x9000001A, 0o100000), (0xA000000C, -1), (0xA0000003, -1)):
        info = SimpleNamespace(st_mode=0o100644, st_reparse_tag=tag, st_file_attributes=0x400)
        assert detect._kind(SimpleNamespace(lstat=lambda info=info: info)) == kind
