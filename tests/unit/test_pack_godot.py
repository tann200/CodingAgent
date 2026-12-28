"""PK-7: the Godot pack imports a project and runs its main scene headless.

Godot can exit 0 although a script failed, so the pack script scans the
output; these tests drive the script with fake programs and, where Godot is
installed, with the real one on a temporary project.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.packs.detect import packs_for
from src.core.packs.run_checks import run_pack_checks

PACK = Path(__file__).resolve().parents[2] / "src" / "config" / "packs" / "godot"
SCRIPT = PACK / "scripts" / "godot_check.py"

CLEAN_PROJECT = {
    "project.godot": 'config_version=5\n\n[application]\n\nconfig/name="PackCheck"\n'
                    'run/main_scene="res://main.tscn"\n',
    "main.tscn": '[gd_scene load_steps=2 format=3]\n\n'
                 '[ext_resource type="Script" path="res://main.gd" id="1"]\n\n'
                 '[node name="Main" type="Node"]\nscript = ExtResource("1")\n',
    "main.gd": 'extends Node\n\n\nfunc _ready() -> void:\n\tprint("pack check scene ok")\n',
}
BROKEN_SCRIPT = 'extends Node\n\n\nfunc _ready() -> void:\n\tif true\n'


def _load_script():
    spec = importlib.util.spec_from_file_location("godot_check_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _clean_project(tmp_path: Path) -> Path:
    project = tmp_path / "game"
    project.mkdir(parents=True, exist_ok=True)
    for name, text in CLEAN_PROJECT.items():
        (project / name).write_text(text, encoding="utf-8")
    return project


def _fake_program(folder: Path, name: str, output: list[str] | str, rc: int = 0) -> Path:
    """A stand-in program that prints *output* lines and exits *rc*."""
    lines = output.splitlines() if isinstance(output, str) else list(output)
    lines = [line for line in lines if line.strip()]
    if os.name == "nt":
        path = folder / f"{name}.cmd"
        body = "@echo off\r\n" + "".join(f"echo {line}\r\n" for line in lines) + f"exit /b {rc}\r\n"
    else:
        path = folder / name
        quoted = "".join(f"printf '%s\\n' '{line}'\n" for line in lines)
        body = f"#!/bin/sh\n{quoted}exit {rc}\n"
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


def test_manifest_and_assets():
    data = json.loads((PACK / "pack.json").read_text(encoding="utf-8"))
    assert data["name"] == "godot" and data["detect"] == ["project.godot"]
    assert data["visual"] is False
    check, = data["checks"]
    assert check["needs"] == "godot" and check["when"] == "always"
    assert check["command"][:3] == ["{python}", "{pack}/scripts/godot_check.py", "{needs}"]
    assert check["timeout_s"] >= 300
    assert (PACK / "scripts" / "allowed.txt").is_file()
    skill = (PACK / "skills" / "godot-checks" / "SKILL.md").read_text(encoding="utf-8")
    assert len(skill.splitlines()) <= 60
    for word in ("headless", "import", "quit-after", "SCRIPT ERROR"):
        assert word.lower() in skill.lower()


def test_skill_starts_with_frontmatter():
    """The 2026-12-28 decision: SKILL.md begins with name and description
    between --- lines, as in src/config/packs/dotnet/skills/dotnet-checks/SKILL.md."""
    skill = (PACK / "skills" / "godot-checks" / "SKILL.md").read_text(encoding="utf-8")
    lines = skill.splitlines()
    assert lines[0] == "---"
    end = lines.index("---", 1)
    front = dict(line.split(":", 1) for line in lines[1:end] if ":" in line)
    assert front.get("name", "").strip() == "godot-checks"
    assert front.get("description", "").strip()


def test_script_error_fails_despite_exit_zero(tmp_path):
    mod = _load_script()
    project = _clean_project(tmp_path)
    bin_folder = tmp_path / "bin"
    bin_folder.mkdir()
    godot = _fake_program(bin_folder, "godot", ["SCRIPT ERROR: fake node failed", "hello"])
    assert mod.main([str(godot), str(project)]) == 1


def test_clean_run_passes(tmp_path, capsys):
    mod = _load_script()
    project = _clean_project(tmp_path)
    bin_folder = tmp_path / "bin"
    bin_folder.mkdir()
    godot = _fake_program(bin_folder, "godot", ["everything fine"])
    assert mod.main([str(godot), str(project)]) == 0
    assert "ok" in capsys.readouterr().out


def test_allowed_messages_are_ignored(tmp_path, monkeypatch):
    mod = _load_script()
    project = _clean_project(tmp_path)
    allowed = tmp_path / "allowed.txt"
    allowed.write_text("# known benign\n\nharmless old thing\n", encoding="utf-8")
    monkeypatch.setattr(mod, "ALLOWED_FILE", allowed)
    bin_folder = tmp_path / "bin"
    bin_folder.mkdir()
    godot = _fake_program(bin_folder, "godot", ["SCRIPT ERROR: harmless old thing"])
    assert mod.main([str(godot), str(project)]) == 0
    godot = _fake_program(bin_folder, "godot", ["SCRIPT ERROR: harmless old thing", "SCRIPT ERROR: real trouble"])
    assert mod.main([str(godot), str(project)]) == 1


def test_dotnet_build_runs_before_godot(tmp_path, monkeypatch):
    mod = _load_script()
    project = _clean_project(tmp_path)
    (project / "Game.csproj").write_text("<Project/>", encoding="utf-8")
    bin_folder = tmp_path / "bin"
    bin_folder.mkdir()
    marker = tmp_path / "order.txt"
    if os.name == "nt":
        dotnet = bin_folder / "dotnet.cmd"
        dotnet.write_text(f"@echo off\r\necho built>>{marker}\r\nexit /b 0\r\n", encoding="utf-8")
        godot = _fake_program(bin_folder, "godot", ["scene ran"])
    else:
        dotnet = bin_folder / "dotnet"
        dotnet.write_text(f"#!/bin/sh\necho built>>{marker}\nexit 0\n", encoding="utf-8")
        dotnet.chmod(0o755)
        godot = _fake_program(bin_folder, "godot", ["scene ran"])
    monkeypatch.setenv("PATH", str(bin_folder))
    assert mod.main([str(godot), str(project)]) == 0
    assert marker.read_text(encoding="utf-8").count("built") == 1
    # A failing build stops before Godot ever runs.
    marker.unlink()
    (bin_folder / ("dotnet.cmd" if os.name == "nt" else "dotnet")).write_text(
        "@echo off\r\nexit /b 1\r\n" if os.name == "nt" else "#!/bin/sh\nexit 1\n", encoding="utf-8")
    assert mod.main([str(godot), str(project)]) == 1
    assert not marker.exists()
    # Without dotnet at all, nothing could be checked; that is not the fault of the change.
    monkeypatch.setenv("PATH", str(tmp_path / "empty-bin"))
    (tmp_path / "empty-bin").mkdir()
    assert mod.main([str(godot), str(project)]) == mod.NOT_CHECKED


def test_runner_skips_without_godot(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    project = _clean_project(tmp_path)
    for item in project.iterdir():
        shutil.copy(item, root / item.name)
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("GODOT_BIN", raising=False)
    monkeypatch.setattr("src.tools.sandbox.sandbox_enforces_fs_and_network", lambda: False)
    monkeypatch.setattr("src.core.packs.run_checks.trusted_program", lambda name: name)
    results = run_pack_checks(SimpleNamespace(trusted=True), root, ["main.gd"], True, lambda: False)
    entry = results["custom_cmd_godot_check"]
    assert entry["status"] == "skipped" and entry["reason"] == "godot is not installed"
    assert entry["unchecked"]


def test_runner_reports_script_errors(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    project = _clean_project(tmp_path)
    for item in project.iterdir():
        shutil.copy(item, root / item.name)
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(tmp_path / "data"))
    bin_folder = tmp_path / "bin"
    bin_folder.mkdir()
    godot = _fake_program(bin_folder, "godot", ["SCRIPT ERROR: fake node failed"])
    monkeypatch.setenv("GODOT_BIN", str(godot))
    monkeypatch.setattr("src.tools.sandbox.sandbox_enforces_fs_and_network", lambda: False)
    monkeypatch.setattr("src.tools.sandbox_setting.counts_without_sandbox", lambda: True)

    def real(argv, **kwargs):
        proc = subprocess.run(argv, capture_output=True, text=True, check=False,
                              timeout=kwargs.get("timeout"), cwd=kwargs.get("cwd"))
        return SimpleNamespace(returncode=proc.returncode, stdout=proc.stdout, stderr=proc.stderr,
                               sandbox_enforced=True)

    monkeypatch.setattr("src.tools.verification_tools._run_subprocess", real)
    results = run_pack_checks(SimpleNamespace(trusted=True), root, ["main.gd"], True, lambda: False)
    entry = results["custom_cmd_godot_check"]
    assert entry["status"] == "fail" and "SCRIPT ERROR" in entry.get("output", "")


def test_nested_project_folder_is_found(tmp_path):
    project = _clean_project(tmp_path)
    found = packs_for(tmp_path, [str(project.relative_to(tmp_path) / "main.gd")])
    assert [(pack.name, folder.name) for pack, folder in found] == [("godot", "game")]


GODOT = os.environ.get("GODOT_BIN") or shutil.which("godot")


@pytest.mark.skipif(GODOT is None, reason="Godot is not installed")
def test_real_godot_clean_then_broken(tmp_path):
    mod = _load_script()
    godot = GODOT
    assert godot is not None
    project = _clean_project(tmp_path / "real")
    assert mod.main([str(godot), str(project)]) == 0, "a clean project must pass"
    (project / "main.gd").write_text(BROKEN_SCRIPT, encoding="utf-8")
    assert mod.main([str(godot), str(project)]) == 1, "a parse error must fail even when Godot exits 0"


@pytest.mark.skipif(GODOT is None, reason="Godot is not installed")
def test_real_godot_finds_a_broken_script_every_time(tmp_path, capsys):
    """Godot names an unused broken script only at the first import; a second check would pass."""
    mod = _load_script()
    project = _clean_project(tmp_path / "real")
    (project / "enemy.gd").write_text(BROKEN_SCRIPT, encoding="utf-8")
    for _ in range(3):
        assert mod.main([str(GODOT), str(project), "enemy.gd"]) == 1
    (project / "globals.gd").write_text("extends Node\nvar score := 1\n", encoding="utf-8")
    with (project / "project.godot").open("a", encoding="utf-8") as file:
        file.write('\n[autoload]\n\nGlobals="*res://globals.gd"\n')
    (project / "enemy.gd").write_text("extends Node\nfunc x():\n\tprint(Globals.score)\n", encoding="utf-8")
    assert mod.main([str(GODOT), str(project), "enemy.gd", "gone.gd", "../x.gd"]) == 0, capsys.readouterr().out


def test_what_counts_as_an_error():
    mod = _load_script()
    text = "\n".join([
        "my game: ERROR: none", "ERROR: save file missing", "   at: push_error (variant.cpp:1)", "ERROR: 2 resources still in use at exit.",
        "SCRIPT ERROR: Invalid call.", "   at: _ready (res://main.gd:4)", 'ERROR: Failed to load script "res://a.gd" with error "Parse error".',
    ])
    bad, others = mod.scan_errors(text, [])
    assert [line[:12] for line in bad] == ["SCRIPT ERROR", "ERROR: Faile"] and "main.gd:4" in bad[0]
    assert len(others) == 2


def test_a_project_without_a_main_scene_and_text_of_any_language(tmp_path, capsys):
    mod = _load_script()
    project = _clean_project(tmp_path)
    (project / "project.godot").write_text("config_version=5\n", encoding="utf-8")
    (tmp_path / "bin").mkdir()
    program = tmp_path / "bin" / "fake.py"
    program.write_text("import sys; sys.stdout.buffer.write('\u00d5un \U0001F600\\n'.encode() + b'\\x81\\xff')", encoding="utf-8")
    assert mod._run([sys.executable, str(program)], 20)[1].startswith("\u00d5un \U0001F600")
    godot = _fake_program(tmp_path / "bin", "godot", ["fine"])
    assert mod.main([str(godot), str(project)]) == 0 and "no main scene" in capsys.readouterr().out


def test_the_script_can_say_that_nothing_was_checked(tmp_path, monkeypatch):
    root = _clean_project(tmp_path)
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("GODOT_BIN", sys.executable)
    monkeypatch.setattr("src.tools.sandbox.sandbox_enforces_fs_and_network", lambda: True)
    monkeypatch.setattr("src.tools.verification_tools._run_subprocess", lambda *_, **__: SimpleNamespace(
        returncode=77, stdout="godot import timed out after 300s\n", stderr="", sandbox_enforced=True))
    entry = run_pack_checks(SimpleNamespace(trusted=True), root, ["main.gd"], True, lambda: False)["custom_cmd_godot_check"]
    assert (entry["status"], entry["unchecked"], entry["reason"]) == ("skipped", True, "godot import timed out after 300s")


def test_group_names_ignore_capitals(tmp_path, monkeypatch):
    from src.tools import tool_group_tools as groups

    group = SimpleNamespace(name="Blender-Model", server="blender", tools=("t",))
    monkeypatch.setattr("src.core.packs.detect.packs_for", lambda *_: [(SimpleNamespace(groups=[group]), tmp_path)])
    groups.reset_pack_group_state()
    assert groups.get_tools_for_group("Blender-Model") == ("mcp__blender__t",)
    groups.reset_pack_group_state()
