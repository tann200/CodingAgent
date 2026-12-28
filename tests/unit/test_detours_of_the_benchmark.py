"""FA26-78/79: detours seen in the benchmark of 0e4a7f8."""

import pytest

from src.core.orchestration.orchestrator import Orchestrator
from src.tools._bash_steps import parse_steps
from src.tools._script_input import deletion_hint

LINES = ["ok 1", "a", "not ok 2", "b", "c", "d", "not ok 3", "e"]


@pytest.mark.parametrize("options,shown", [
    ("-A 1", ["not ok 2", "b", "--", "not ok 3", "e"]), ("-B1", ["a", "not ok 2", "--", "d", "not ok 3"]),
    ("-C 2", LINES), ("-n -A1", ["3:not ok 2", "4-b", "--", "7:not ok 3", "8-e"]), ("-A 0", ["not ok 2", "not ok 3"]),
    ("-B 1 -A 1", ["a", "not ok 2", "b", "--", "d", "not ok 3", "e"]),
])
def test_grep_shows_lines_around_a_match(options, shown):
    steps = parse_steps(f'node test.js 2>&1 | grep {options} "not ok"')
    assert steps is not None and steps[0].filters[0](LINES) == shown


@pytest.mark.parametrize("options", ["-A x", "-A -1", "-A", "-f 3", "-r"])
def test_other_options_stay_refused(options):
    assert parse_steps(f'node test.js | grep {options} "not ok"') is None


def test_a_refused_deletion_names_the_tool():
    assert all("delete_file" in deletion_hint(c) for c in ("rm -rf probe && ls", "ls; rmdir a", "rm -f x.js"))
    assert deletion_hint("npm run rm-cache") == "" == deletion_hint("ls ; grep rm x")


@pytest.fixture
def call(tmp_path):
    orch = Orchestrator(working_dir=str(tmp_path))
    return lambda name, **args: orch.execute_tool({"name": name, "arguments": args})


def test_a_folder_of_the_session_can_be_deleted(call, tmp_path, monkeypatch):
    # The user says yes to the deletion.
    monkeypatch.setattr("src.core.orchestration.pipeline.interactive_gate._run_interactive_gate", lambda *_a, **_k: None)
    for name in ("probe/a.js", "probe/sub/b.js"):
        assert call("write_file", path=name, content="1\n")["ok"]
    call("delete_file", path="probe")
    assert not (tmp_path / "probe").exists()


@pytest.mark.parametrize("change", ["other file", "changed file", "empty folder"])
def test_a_folder_with_anything_else_still_needs_a_look(call, tmp_path, change):
    (tmp_path / "probe").mkdir()
    if change != "empty folder":
        assert call("write_file", path="probe/a.js", content="1\n")["ok"]
    if change == "other file":
        (tmp_path / "probe/mine.txt").write_text("mine")
    if change == "changed file":
        (tmp_path / "probe/a.js").write_text("mine")
    refused = call("delete_file", path="probe")
    assert not refused["ok"] and "must read" in refused["error"]
    assert (tmp_path / "probe").exists()
