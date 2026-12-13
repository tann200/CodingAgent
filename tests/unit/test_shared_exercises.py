"""Validate exercise fixtures/graders without making provider requests."""

from pathlib import Path

import pytest

from tests.exercises.catalog import EXERCISES
from tests.exercises.harness import grade, headless_command, missing_tools, seed, verifier_env


@pytest.mark.parametrize("interface", ["headless", "tui"])
@pytest.mark.parametrize("category", [
    "blocked_approval", "timeout", "missing_toolchain", "verifier_failed", "incomplete_turn", "passed",
])
def test_exercise_report_requires_both_signals(tmp_path, monkeypatch, interface, category):
    import json
    from tests.exercises import harness

    exercise = EXERCISES[2]
    seed(exercise, tmp_path)
    (tmp_path / "page.cjs").write_text(exercise.solutions["page.cjs"])
    (tmp_path / "build").mkdir()
    secret = "sensitive-output" * 1000
    receipt = {"outcome": "success", "reason": secret}
    if category == "missing_toolchain":
        receipt["evidence"] = [{"details": "missing_toolchain"}]
    approval, timeout = category == "blocked_approval", category == "timeout"
    finished = category != "incomplete_turn"
    if interface == "headless":
        payload = {"receipt": receipt, "status": "timeout" if timeout else "completed",
                   "requires_approval": approval, "assistant_message": secret}
        turn = harness.headless_turn(0 if finished else 1, json.dumps(payload))
    else:
        turn = harness.classify_turn(receipt, finished=finished, approval=approval, timed_out=timeout)

    def independent(ex, snapshot):
        assert not (snapshot / "build").exists()
        assert snapshot != tmp_path
        if category == "verifier_failed":
            return harness.Grade(False, "verifier_failed")
        return harness.Grade(True, "verified")

    monkeypatch.setattr(harness, "grade", independent)
    report = harness.assess(exercise, tmp_path, turn)
    assert report["category"] == category
    assert report["verification"] == ("verifier_failed" if category == "verifier_failed" else "verified")
    assert report["final_revision"] == harness.revision(exercise, tmp_path)
    assert len(json.dumps(report)) < 256 and "sensitive-output" not in str(report)


def test_grading_rejects_late_source_change(tmp_path, monkeypatch):
    from tests.exercises import harness

    exercise = EXERCISES[2]
    seed(exercise, tmp_path)

    def change(*args):
        (tmp_path / "page.cjs").write_text("different")
        return harness.Grade(True, "verified")

    monkeypatch.setattr(harness, "grade", change)
    report = harness.assess(exercise, tmp_path, harness.Turn(True, "completed"))
    assert report["verification"] == "revision_changed" and report["category"] == "verifier_failed"


def test_headless_rejects_invalid_or_incomplete_receipts():
    from tests.exercises.harness import headless_turn

    for stdout in ("invalid", "[]", '{"status":"completed"}',
                   '{"status":"completed","receipt":{"outcome":"blocked"}}'):
        assert headless_turn(0, stdout).category == "incomplete_turn"


@pytest.mark.parametrize("exercise", EXERCISES, ids=lambda ex: ex.id)
def test_exercise_starts_broken_and_reference_solution_passes(exercise, tmp_path: Path):
    missing = missing_tools(exercise)
    if missing:
        pytest.skip("Missing toolchain: " + ", ".join(missing))
    seed(exercise, tmp_path)
    before = grade(exercise, tmp_path, require_change=False)
    if before.reason == "verifier_environment_unavailable":
        pytest.skip("Enforced verifier sandbox unavailable")
    assert not before.passed
    assert before.reason == "verifier_failed"
    for name, content in exercise.solutions.items():
        (tmp_path / name).write_text(content, encoding="utf-8")
    after = grade(exercise, tmp_path)
    assert after.passed, after.reason


def test_grader_rejects_test_tampering_and_no_change(tmp_path: Path):
    exercise = EXERCISES[0]
    seed(exercise, tmp_path)
    assert grade(exercise, tmp_path).reason == "no_source_change"
    (tmp_path / "test_greeter.py").write_text("def test_fake(): assert True\n")
    assert grade(exercise, tmp_path).reason == "protected_file_changed_or_missing"


def test_seed_refuses_existing_workspace(tmp_path: Path):
    (tmp_path / "user-file").write_text("keep")
    with pytest.raises(ValueError, match="empty"):
        seed(EXERCISES[0], tmp_path)
    assert (tmp_path / "user-file").read_text() == "keep"


def test_verifier_does_not_inherit_secrets(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "not-a-real-key")
    monkeypatch.setenv("PRIVATE_CREDENTIAL", "not-a-real-value")
    env = verifier_env(tmp_path)
    assert "GEMINI_API_KEY" not in env
    assert "PRIVATE_CREDENTIAL" not in env
    assert env["GOPROXY"] == "off"


def test_same_prompt_is_used_by_headless_driver(tmp_path: Path):
    from src.cli.arg_parser import parse_args

    for exercise in EXERCISES:
        argv = headless_command(exercise, tmp_path, "test-model")
        parsed = parse_args(argv[3:])
        assert parsed.task == exercise.prompt
        assert argv[argv.index("--task") + 1] == exercise.prompt
        assert set(exercise.solutions) <= set(exercise.files)
        assert all(name in exercise.prompt for name in exercise.solutions)


@pytest.mark.parametrize(
    ("enforced", "returncode", "reason"),
    [
        (False, 0, "verifier_environment_unavailable"),
        (True, 1, "verifier_failed"),
        (True, 0, "verified"),
    ],
)
def test_grader_requires_enforcement_and_success(
    tmp_path: Path, monkeypatch, enforced: bool, returncode: int, reason: str,
):
    from types import SimpleNamespace

    exercise = EXERCISES[0]
    seed(exercise, tmp_path)
    for name, content in exercise.solutions.items():
        (tmp_path / name).write_text(content)
    monkeypatch.setattr(
        "src.tools.sandbox.run_sandboxed",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=returncode, sandbox_enforced=enforced,
        ),
    )
    verdict = grade(exercise, tmp_path)
    assert verdict.reason == reason
    assert verdict.passed == (reason == "verified")


def test_grader_rejects_source_symlink(tmp_path: Path):
    exercise = EXERCISES[0]
    seed(exercise, tmp_path)
    source = tmp_path / "greeter.py"
    source.unlink()
    try:
        source.symlink_to(tmp_path / "test_greeter.py")
    except OSError:
        pytest.skip("Symlink creation unavailable")
    assert grade(exercise, tmp_path).reason == "protected_file_changed_or_missing"
