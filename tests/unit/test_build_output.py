"""FA26-59: what a build leaves behind does not undo correct work."""

import shutil
import subprocess
from pathlib import Path

import pytest

from src.core.orchestration.graph.build_output import without_build_output
from src.core.orchestration.graph.nodes.frontier_dispatch import capture_workspace_file_state, detect_workspace_mutations
from src.core.security.static_scanner import scan_files_for_verification

ELF = b"\x7fELF\x02\x01\x01" + b"\0" * 20


def _write(root: Path, name: str, data: bytes = b"x\0") -> str:
    path = root.resolve() / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return str(path)


def test_dotnet_output_is_left_out_and_the_source_stays(tmp_path):
    source = _write(tmp_path, "src/Unit.cs", b"class Unit {}")
    _write(tmp_path, "Game.csproj", b"<Project/>")
    made = [_write(tmp_path, name) for name in ("bin/Debug/net10.0/Game.dll", "obj/Debug/Game.AssemblyInfo.cs", "obj/project.assets.json")]
    assert without_build_output(str(tmp_path), [source, *made]) == [source]
    # also when the files are gone again
    shutil.rmtree(tmp_path / "bin")
    assert without_build_output(str(tmp_path), [source, *made]) == [source]


def test_bin_without_a_dotnet_project_counts(tmp_path):
    script = _write(tmp_path, "bin/deploy.sh", b"#!/bin/sh\n")
    assert without_build_output(str(tmp_path), [script]) == [script]


@pytest.mark.parametrize("name", [".next/server/a.js", ".gradle/x.lock", "app.egg-info/PKG-INFO", "game/.godot/imported/a.ctex"])
def test_folders_of_tools(tmp_path, name):
    assert without_build_output(str(tmp_path), [_write(tmp_path, name)]) == []


def test_any_cmake_folder(tmp_path):
    _write(tmp_path, "out/CMakeCache.txt")
    assert without_build_output(str(tmp_path), [_write(tmp_path, "out/sub/Makefile", b"all:")]) == []


def test_compiled_files_beside_the_source(tmp_path):
    source = _write(tmp_path, "main.c", b"int main(void) { return 0; }")
    assert without_build_output(str(tmp_path), [source, _write(tmp_path, "main", ELF), _write(tmp_path, "main.o")]) == [source]


@pytest.mark.parametrize("name,data", [("evil.o", b"import os\n"), ("MZ.py", b"MZ = 1\nprint(MZ)\n"), ("data.bin", b"\0\1\2"), (".env", b"TOKEN=x")])
def test_nothing_else_is_hidden(tmp_path, name, data):
    path = _write(tmp_path, name, data)
    assert without_build_output(str(tmp_path), [path]) == [path]


def test_what_git_tracks_always_counts(tmp_path):
    _write(tmp_path, "Game.csproj", b"<Project/>")
    kept, made = _write(tmp_path, "bin/tool.dll"), _write(tmp_path, "bin/new.dll")
    for words in (["init", "-q"], ["add", "bin/tool.dll", "Game.csproj"]):
        subprocess.run(["git", *words], cwd=tmp_path, check=True)
    assert without_build_output(str(tmp_path), [kept, made]) == [kept]


@pytest.mark.skipif(not shutil.which("gcc"), reason="needs gcc")
def test_a_real_build(tmp_path):
    _write(tmp_path, "main.c", b"int main(void) { return 0; }\n")
    before = capture_workspace_file_state(str(tmp_path))
    subprocess.run(["gcc", "main.c", "-o", "main"], cwd=tmp_path, check=True)
    changed = detect_workspace_mutations(str(tmp_path), before)
    assert changed and without_build_output(str(tmp_path), changed) == []


@pytest.mark.parametrize("name,start", [("a.webp", b"RIFF\0\0\0\0WEBP"), ("a.xlsx", b"PK\x03\x04\0\0"), ("a.pdf", b"%PDF-1.7\n\0"), ("a.glb", b"glTF\2\0"), ("a.db", b"SQLite format 3\0")])
def test_documents_and_media_do_not_fail_the_scan(tmp_path, name, start):
    _write(tmp_path, name, start + b"\0" * 20)
    result = scan_files_for_verification([name], tmp_path, require_complete=True)
    assert result["status"] in ("ok", "skipped") and result["excluded"] == {"asset": 1}, result
    _write(tmp_path, name, b"other\0" + b"\0" * 20)
    assert scan_files_for_verification([name], tmp_path, require_complete=True)["status"] not in ("ok", "skipped")
