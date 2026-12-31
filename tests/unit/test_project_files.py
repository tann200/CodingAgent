"""TUI-35: the list for ``@`` has the files of the project, the best ones first, and not what git ignores."""
from __future__ import annotations

import subprocess

import pytest

from src.core.indexing import project_files as files
from src.core.indexing.project_files import best_matches, project_files
from tui.tui_src.ui.components.file_mentions import MENTION, as_mention, being_typed, candidates


def _make(root, *names):
    for name in names:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("x", encoding="utf-8")


@pytest.mark.parametrize("git", [True, False])
def test_files_folders_and_nothing_that_is_made(tmp_path, git):
    _make(tmp_path, "src/hello.py", "docs/my notes.md", "docs/süß.md", "node_modules/x/hello.js", ".ruff_cache/a", "out/hello.log", ".github/ci.yml")
    if git:
        (tmp_path / ".gitignore").write_text("out/\n")
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
        _make(tmp_path, "deleted.py")
        subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
        (tmp_path / "deleted.py").unlink()
        _make(tmp_path, "new.py")
    found = project_files(tmp_path)
    assert {"src/", "src/hello.py", "docs/my notes.md", "docs/süß.md", ".github/ci.yml"} <= set(found)
    assert not any(name.startswith(("node_modules", ".ruff_cache", ".git/")) for name in found)
    assert ("out/hello.log" in found) is not git and ("new.py" in found) is git and "deleted.py" not in found


def test_a_folder_in_a_repository_has_names_from_itself(tmp_path):
    _make(tmp_path, "top.py", "app/in.py")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    assert project_files(tmp_path / "app") == ["in.py"]


def test_no_git_program_means_the_disk(tmp_path, monkeypatch):
    _make(tmp_path, "a.py", ".git/config")
    monkeypatch.setattr(files, "_from_git", lambda root: [])
    assert project_files(tmp_path) == ["a.py"]


def test_the_best_comes_first():
    names = ["src/other/hello.py", "tests/test_hello.py", "hello/", "hello/readme.md", "src/hello.py", "x.py"]
    assert best_matches(names, "HEL") == ["hello/", "src/hello.py", "src/other/hello.py", "tests/test_hello.py", "hello/readme.md"]
    assert best_matches(names, "src\\hel")[0] == "src/hello.py"
    assert best_matches(names, "")[:2] == ["hello/", "x.py"] and best_matches(names, "zzz") == []


def test_mentions_in_a_text():
    assert being_typed("look at @src/he") == (8, "src/he") and being_typed('see @"my no') == (4, "my no")
    assert being_typed("mail me@example.com") is None and being_typed("@a.py ") is None and being_typed("@") == (0, "")
    assert as_mention("my notes.md") == '@"my notes.md"' and as_mention("a.py") == "@a.py"
    assert [m.group(1) or m.group(2) for m in MENTION.finditer('@"my notes.md" and @a.py, x@y.z')] == ["my notes.md", "a.py,"]
    assert candidates("a.py,") == ["a.py,", "a.py"] and candidates("a.py") == ["a.py"]
