"""DP-5a: drive the graph with the same files and commands as the live matrix."""
import shlex
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.orchestration.graph.nodes.verification_node import verification_node
from src.core.orchestration.graph.validation_authority import ValidationDebtTracker
from tests.exercises.catalog import EXERCISES
from tests.exercises.harness import missing_tools, seed


STACKS = [ex for ex in EXERCISES if ex.stack != "python"]


def setup_case(exercise, root):
    seed(exercise, root)
    debt = ValidationDebtTracker()
    for command in exercise.verify:
        debt.record_command(shlex.join(command), passed=False, exit_code=1)
    assert len(debt.unpaid_debt()) == len(exercise.verify)
    debt.record_mutation()
    orch = SimpleNamespace(trusted=True, _validation_debt_tracker=debt, working_dir=root)
    state = dict(working_dir=str(root), modified_files=list(exercise.solutions),
                 runtime={"policy": {"verification_mode": "targeted"}})
    return debt, state, {"orchestrator": orch}


@pytest.mark.asyncio
@pytest.mark.parametrize("exercise", STACKS, ids=lambda ex: ex.id)
@pytest.mark.parametrize("case", ["green", "red", "missing", "unenforced", "race", "disk_change"])
async def test_required_stack_checks(exercise, case, tmp_path, monkeypatch):
    debt, state, config = setup_case(exercise, tmp_path)
    calls = []
    monkeypatch.setattr("src.tools.sandbox.sandbox_enforces_fs_and_network", lambda: True)
    monkeypatch.setattr("src.tools.verification_tools.shutil.which",
                        lambda tool: None if case == "missing" else tool)

    def run(argv, **kwargs):
        assert kwargs["sandbox_level"] == "full"
        assert kwargs["env"]["GOPROXY"] == "off"
        assert "GEMINI_API_KEY" not in kwargs["env"]
        calls.append(tuple(argv))
        if case == "race":
            debt.record_mutation()
        if case == "disk_change":
            (tmp_path / next(iter(exercise.solutions))).write_text("changed")
        if argv[0] == "tsc":
            assert Path(kwargs["cwd"]) != tmp_path
        failed = case == "red" and tuple(argv) == exercise.verify[-1]
        return SimpleNamespace(returncode=int(failed), sandbox_enforced=case != "unenforced")

    monkeypatch.setattr("src.tools.verification_tools._run_subprocess", run)
    result = await verification_node(state, config)
    assert result["verification_passed"] is (case == "green"), result
    if case == "missing":
        assert not calls and "missing_toolchain" in str(result["verification_result"])
    if case == "green":
        assert calls[-len(exercise.verify):] == list(exercise.verify)
        assert not debt.unpaid_debt()
        debt.record_mutation()
    assert len(debt.unpaid_debt()) == len(exercise.verify)


@pytest.mark.asyncio
@pytest.mark.parametrize("exercise", STACKS, ids=lambda ex: ex.id)
async def test_real_stack_red_then_green(exercise, tmp_path):
    if missing_tools(exercise):
        pytest.skip("Missing local toolchain")
    debt, state, config = setup_case(exercise, tmp_path)
    red = await verification_node(state, config)
    if "verifier_unavailable" in str(red["verification_result"]):
        pytest.skip("Enforced verifier unavailable")
    assert not red["verification_passed"] and "verifier_failed" in str(red)
    for name, source in exercise.solutions.items():
        (tmp_path / name).write_text(source)
    debt.record_mutation()
    green = await verification_node(state, config)
    assert green["verification_passed"] and not debt.unpaid_debt(), green


def test_standalone_command_must_be_exact():
    debt = ValidationDebtTracker()
    debt.record_command("node test.cjs", passed=False, exit_code=1)
    debt.record_mutation()
    for cmd in ("echo node test.cjs", "node test.cjs || true", "node test.cjs --version",
                "node --unhandled-rejections=strict test.cjs", "node test.cjs; true"):
        debt.record_command(cmd, passed=True, exit_code=0, sandbox_enforced=True)
        assert debt.unpaid_debt() == ["node test.cjs"]


def test_shell_receipt_from_another_workdir_cannot_clear_root_debt(tmp_path, monkeypatch):
    from src.core.orchestration.graph.validation_authority import record_tool_validation_outcome

    # AU-13/SEC23-H1: debt clearing requires an actually-enforcing host; simulate one
    # so this test keeps exercising the workdir-boundary rule it was written for.
    monkeypatch.setattr("src.tools.sandbox.sandbox_enforces_fs_and_network", lambda: True)

    debt = ValidationDebtTracker()
    debt.record_command("node test.cjs", passed=False, exit_code=1)
    debt.record_mutation()
    receipt = {"command": "node test.cjs", "returncode": 0, "sandbox_enforced": True}
    for location in ("nested", "."):
        record_tool_validation_outcome(
            debt, "bash", {"workdir": location}, receipt, started_at=1, workdir=tmp_path
        )
        assert bool(debt.unpaid_debt()) == (location == "nested")


@pytest.mark.asyncio
async def test_untrusted_or_linked_script_never_runs(tmp_path, monkeypatch):
    exercise = STACKS[0]
    debt, state, config = setup_case(exercise, tmp_path)
    monkeypatch.setattr("src.tools.verification_tools._run_subprocess",
                        lambda *a, **k: pytest.fail("unexpected execution"))
    config["orchestrator"].trusted = False
    result = await verification_node(state, config)
    assert not result["verification_passed"] and "blocked_approval" in str(result)
    config["orchestrator"].trusted = True
    script = tmp_path / "test.cjs"
    script.unlink()
    try:
        script.symlink_to(tmp_path / "page.cjs")
    except OSError:
        pytest.skip("Symlinks unavailable")
    result = await verification_node(state, config)
    assert not result["verification_passed"] and debt.unpaid_debt()


@pytest.mark.parametrize("extra", [{"skipped": True}, {"error": "timeout"}, {"status": "failed"},
                                   {"returncode": False}, {"sandbox_enforced": False}])
def test_invalid_receipts_never_clear_debt(extra):
    from src.core.orchestration.graph.validation_authority import record_tool_validation_outcome

    debt = ValidationDebtTracker()
    debt.record_command("node test.cjs", passed=False, exit_code=1)
    debt.record_mutation()
    raw = {"status": "ok", "command": "node test.cjs", "returncode": 0, "sandbox_enforced": True, **extra}
    record_tool_validation_outcome(debt, "bash", {}, raw, started_at=1)
    debt.mark_debt_paid_by_verifier({"js_tests": raw}, started_at=1)
    assert debt.unpaid_debt()
