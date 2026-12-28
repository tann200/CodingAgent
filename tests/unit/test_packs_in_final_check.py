"""PK-5: exercise the graph, including mixed workspaces and command scope."""
import json
import sys
from types import SimpleNamespace

import pytest

from src.core.orchestration.graph.nodes.verification_node import verification_node
from src.core.packs.run_checks import run_pack_checks


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()
    user = tmp_path / "user"
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(user))
    for name in ("GO", "CARGO", "DEMO"):
        monkeypatch.setenv(name + "_BIN", sys.executable)
    monkeypatch.setattr("src.tools.sandbox.sandbox_enforces_fs_and_network", lambda: True)
    calls = []

    def run(argv, **kwargs):
        calls.append(argv[1:])
        return SimpleNamespace(returncode=0, sandbox_enforced=True, stdout="", stderr="")

    monkeypatch.setattr("src.tools.verification_tools._run_subprocess", run)
    return root, user, SimpleNamespace(working_dir=root, trusted=True), calls


@pytest.mark.asyncio
async def test_user_pack_and_python(workspace, monkeypatch):
    root, user, orch, calls = workspace
    folder = user / "packs/demo"
    folder.mkdir(parents=True)
    (folder / "pack.json").write_text(json.dumps(dict(name="demo", description="demo", detect=["demo.ini"],
        checks=[dict(name="check", command=["demo", "verify"])])))
    (root / "demo.ini").touch()
    (root / "module.py").write_text("print('ok')")
    monkeypatch.setattr("src.tools.verification_tools.run_linter", lambda *a, **k: {"status": "ok"})
    state = dict(working_dir=str(root), modified_files=["module.py"],
                 runtime={"policy": {"verification_mode": "targeted"}})
    result = (await verification_node(state, {"orchestrator": orch}))["verification_result"]
    assert result["custom_cmd_demo_check"]["status"] == result["syntax"]["status"] == "ok"
    assert ["verify"] in calls


def test_targeted_go_and_full_scope(workspace):
    root, _, orch, calls = workspace
    (root / "go.mod").touch()
    (root / "pkg").mkdir()
    for small, target in [(True, "./pkg"), (False, "./...")]:
        run_pack_checks(orch, root, ["pkg/a.go"], small, lambda: False)
        assert calls[-2:] == [["vet", "./..."], ["test", target]]


def test_nested_cargo_no_root_receipt(workspace):
    root, _, orch, calls = workspace
    (root / "app").mkdir()
    (root / "app/Cargo.toml").write_text('[package]\nname = "app"')
    results = run_pack_checks(orch, root, ["app/lib.rs"], True, lambda: False)
    assert calls == [["check", "--quiet"], ["test", "--quiet"]]
    assert all("command" not in entry for entry in results.values())


def test_the_report_names_the_checks_of_a_pack():
    from src.core.orchestration.graph.quality_report import build_quality_report

    results = {"custom_cmd_go_vet": {"status": "ok"}, "custom_cmd_go_test": {"status": "fail"}, "custom_cmd_1": {"status": "ok"},
               "custom_cmd_dotnet_build": {"status": "skipped"}, "custom_cmd_../x y": {"status": "ok"}}
    checks = build_quality_report({"verification_result": results}, "commit_requested")["checks"]
    assert checks == {"custom_cmd_1": "passed", "go_vet": "passed", "go_test": "failed", "dotnet_build": "skipped"}
