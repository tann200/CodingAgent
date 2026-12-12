"""Validate exercise fixtures/graders without making provider requests."""

from pathlib import Path

import pytest

from tests.exercises.catalog import EXERCISES
from tests.exercises.harness import grade, headless_command, missing_tools, seed, verifier_env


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
