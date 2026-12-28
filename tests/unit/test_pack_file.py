"""PK-2: only bundled and user manifests can supply pack commands."""

import json
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest.mock import patch

import pytest

from src.core import config_loader
from src.core.packs import pack_file


@pytest.fixture
def roots(tmp_path, monkeypatch):
    bundled, user, project = (tmp_path / name for name in ("bundled", "user", "project"))
    project.mkdir()
    monkeypatch.chdir(project)
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(user))
    monkeypatch.setattr(pack_file, "_BUNDLED", bundled)
    return bundled, user / "packs", project


def manifest(root, name="dotnet", **fields):
    path = root / name / "pack.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = dict(name=name, description="C#", detect=["*.csproj"], sources=[".cs"], visual=False, tools=[],
                checks=[dict(name="build", command=["dotnet", "build", "{project}"], when="always",
                             timeout_s=300, needs="dotnet")])
    data.update(fields)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.fixture
def warnings():
    # The offline gate runs pytest with its logging plugin disabled.
    with patch.object(pack_file.logger, "warning") as log:
        yield log


def test_default_user_folder(roots, monkeypatch):
    _, user, project = roots
    home = user.parent
    monkeypatch.delenv("CODINGAGENT_DATA_DIR", raising=False)
    monkeypatch.setattr(Path, "home", lambda: home)
    manifest(home / ".coding_agent/packs")
    assert [p.name for p in pack_file.load_packs(project)] == ["dotnet"]


def test_user_replaces_bundled_and_project_is_ignored(roots):
    bundled, user, project = roots
    manifest(bundled)
    manifest(bundled, "other")
    own = manifest(user, description="mine", visual=True)
    for folder in (project / "packs", project / ".codingAgent/packs", project / "src/config/packs"):
        manifest(folder, "local")
    (project / ".codingAgent/config.json").write_text('{"packs":{"disabled":["*"]}}')
    assert "packs" in config_loader.UNTRUSTED_WORKSPACE_KEYS
    assert "packs" not in config_loader.load_merged_config(working_dir=project, trusted=False)
    pack, other = pack_file.load_packs(project)
    assert other.name == "other"
    assert (pack.name, pack.description, pack.folder, pack.visual) == ("dotnet", "mine", own.parent, True)
    assert list(pack.detect) == ["*.csproj"] and list(pack.sources) == [".cs"] and not pack.tools
    check, = pack.checks
    assert (check.name, check.when, check.timeout_s, check.needs) == ("build", "always", 300, "dotnet")
    assert check.command == ["dotnet", "build", "{project}"]
    with pytest.raises(FrozenInstanceError):
        pack.name = "local"
    with pytest.raises(FrozenInstanceError):
        check.when = "small"


def test_disabled_and_placeholders(roots):
    bundled, user, project = roots
    manifest(bundled, "other")
    manifest(user, "web-app")
    args = ["run", "{pack}/check", "{changed}", "{related_tests}", "{project}"]
    manifest(user, checks=[dict(name="test", when="small", command=args, timeout_s=10, needs="run")])
    (user.parent / "config.json").write_text('{"packs":{"disabled":["other","WEB_*"]}}')
    pack, = pack_file.load_packs(project)
    assert pack.checks[0].command == args


@pytest.mark.parametrize("field,value", [
    ("visual", 1), ("extra", True), ("sources", ".cs"), ("detect", [42]), ("tools", {}),
    ("checks", [{}] * 11), ("checks.unknown", True), ("checks.timeout_s", True),
    ("checks.timeout_s", 0), ("checks.when", "sometimes"), ("checks.command", "dotnet build"),
    ("checks.command", []), ("checks.command", ["run", 2]), ("checks.command", ["run", "x={unknown}"]),
    ("checks.command", ["run", "{project.name}"]), ("checks.command", ["run", "{pack"]),
])
def test_invalid_manifest_is_skipped_once(roots, warnings, field, value):
    bundled, _, project = roots
    manifest(bundled, "valid")
    path = manifest(bundled)
    data = json.loads(path.read_text())
    target = data["checks"][0] if "." in field else data
    key = field.split(".")[-1]
    target[key] = value
    path.write_text(json.dumps(data))
    assert [p.name for p in pack_file.load_packs(project)] == ["valid"]
    warnings.assert_called_once()
    fmt, *args = warnings.call_args.args
    assert str(path) in fmt % tuple(args) and key in fmt % tuple(args)


@pytest.mark.parametrize("raw", [b"{", b"\xff", b"[" * 2000, b" " * 65537],
                         ids=["syntax", "encoding", "nesting", "too-large"])
def test_bad_files(roots, warnings, raw):
    bundled, _, project = roots
    path = manifest(bundled)
    path.write_bytes(raw)
    assert pack_file.load_packs(project) == []
    warnings.assert_called_once()
    fmt, *args = warnings.call_args.args
    warning = fmt % tuple(args)
    assert str(path) in warning
    assert ("size" if len(raw) > 65536 else "json") in warning.lower().split("pack.json")[-1]


def test_limits(roots):
    bundled, user, project = roots
    for i in range(50):
        manifest(bundled, f"pack{i:02}")
    path = manifest(user, "mine")
    data = json.loads(path.read_text())
    data["checks"] *= 10
    path.write_bytes(json.dumps(data).encode().ljust(65536))
    packs = pack_file.load_packs(project)
    assert len(packs) == 50
    assert len(next(p for p in packs if p.name == "mine").checks) == 10


def test_project_cannot_supply_user_packs(roots, monkeypatch):
    _, _, project = roots
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(project / "data"))
    manifest(project / "data/packs")
    assert pack_file.load_packs(project) == []


def test_a_link_into_the_project_is_ignored(roots):
    _, user, project = roots
    path = manifest(project)
    (user / "dotnet").mkdir(parents=True)
    try:
        (user / "dotnet/pack.json").symlink_to(path)
    except OSError:
        pytest.skip("File symlinks unavailable")
    assert pack_file.load_packs(project) == []


def test_files_installed_by_uv_are_read(roots):
    """uv installs a package as hard links to its cache."""
    bundled, _, project = roots
    (project.parent / "cache.json").hardlink_to(manifest(bundled))
    assert [p.name for p in pack_file.load_packs(project)] == ["dotnet"]


def test_a_short_pack_with_a_bom_is_enough(roots):
    """A pack that somebody writes by hand, saved by Notepad."""
    _, user, project = roots
    data = {"name": "mine", "description": "x", "detect": ["a.b"], "checks": [{"name": "c", "command": ["tool", "{project}"]}]}
    path = manifest(user, "mine")
    path.write_text(json.dumps(data), encoding="utf-8-sig")
    pack = pack_file.load_packs(project)[0]
    check = pack.checks[0]
    assert (pack.sources, pack.tools, pack.visual) == ((), (), False)
    assert (check.when, check.timeout_s, check.needs) == ("always", 300, "tool")


def test_a_linked_home_folder_works_but_not_into_the_project(roots, monkeypatch):
    _, user, project = roots
    manifest(user)
    manifest(project / "data/packs", "bad")
    for target, names in ((user.parent, ["dotnet"]), (project / "data", [])):
        link = project.parent / f"home-{len(names)}"
        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError:
            pytest.skip("Directory symlinks unavailable")
        monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(link))
        assert [p.name for p in pack_file.load_packs(project)] == names
