"""FA26-63: work that is not finished stays, and becomes a task of its own."""

import json
from types import SimpleNamespace

import pytest

from src.core.orchestration import unfinished
from src.core.orchestration.unfinished import close, closing_words, keep_unfinished, overview, set_aside_unchecked, task_of

FAILED = {"tests": {"status": "fail", "output": "test_b failed: 3 != 4"}, "security": {"status": "ok", "checked_files": 1}}


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setattr("src.core.config_loader._USER_CONFIG", tmp_path / "home.json")
    monkeypatch.delenv("CODINGAGENT_ON_FAILURE", raising=False)
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.py").write_text("x = 2\n")
    committed = []
    orch = SimpleNamespace(working_dir=str(root), _current_task_id="t1", committed=committed, commit_step_transaction=lambda: committed.append(1) or True)
    before = [SimpleNamespace(path="a.py", content="x = 1\n", exists=True, encoding="utf-8"), SimpleNamespace(path="same.py", content="", exists=False, encoding="utf-8")]
    orch._step_snapshot_id = "step_1"
    orch.rollback_manager = SimpleNamespace(_load_snapshot_data=lambda _: (before, {}), workdir=root)
    return orch, root


def test_the_note_is_a_complete_task(run):
    orch, root = run
    assert keep_unfinished(orch, {"task": "Make x two and b right."}, FAILED) and orch.committed
    text = (root / ".codingAgent/unfinished/1.md").read_text()
    for part in ("Continue unfinished work 1 of this project.", "Make x two and b right.", "- a.py", "3 != 4", "Do not start over"):
        assert part in text
    assert "+x = 2" in (root / ".codingAgent/unfinished/1.patch").read_text()
    assert task_of(root, "1") == text and task_of(root, "2") is None
    assert "1  " in overview(root) and "wrong: tests" in overview(root)
    words = closing_words(orch, {}, False)
    assert "Not finished" in words and "/unfinished 1" in words and "a.py" in words


def test_a_second_attempt_keeps_number_and_task(run):
    orch, root = run
    keep_unfinished(orch, {"task": "First."}, FAILED)
    keep_unfinished(orch, {"task": task_of(root, "1")}, {"linter": {"status": "error", "error": "timeout"}})
    item = json.loads((root / ".codingAgent/unfinished/1.json").read_text())
    assert (item["task"], item["attempts"], [entry["check"] for entry in item["failures"]]) == ("First.", 2, ["linter"])
    keep_unfinished(orch, {"task": "Other."}, FAILED)
    assert task_of(root, "2") and "First." in overview(root) and "Other." in overview(root)


def test_a_finished_follow_up_closes_the_note(run):
    orch, root = run
    keep_unfinished(orch, {"task": "First."}, FAILED)
    task = task_of(root, "1")
    orch._current_task_id = "t2"
    checked = {"task": task, "verification_passed": True, "verification_result": {"tests": {"status": "ok"}}}
    assert "is done" not in closing_words(orch, checked, False)
    assert "Unfinished work 1 is done" in closing_words(orch, checked, True)
    assert "no unfinished work" in overview(root) and not close(root, 1)
    keep_unfinished(orch, {"task": "Next."}, FAILED)
    assert task_of(root, "2")  # numbers are not used twice


@pytest.mark.parametrize("security", [{"status": "fail"}, {"status": "error", "unverified": {"protected": 1}}, {"status": "error", "unverified": {"out_of_scope": 1}}])
def test_dangerous_changes_are_undone_as_before(run, security):
    orch, root = run
    assert not keep_unfinished(orch, {"task": "x"}, {**FAILED, "security": security}, scanned=True)
    assert not orch.committed and not (root / ".codingAgent").exists()


def test_a_run_that_ends_before_the_scan_is_scanned(run):
    orch, root = run
    (root / "a.py").write_text('KEY = "AKIA' + "ABCDEFGHIJKLMNOP" + '"\n')
    assert not keep_unfinished(orch, {"task": "x"}, {})


@pytest.mark.parametrize("env,config,kept", [("undo", None, False), ("", "undo", False), ("keep", "undo", True), ("", "keep", True), ("", None, True)])
def test_the_user_can_choose(run, tmp_path, monkeypatch, env, config, kept):
    monkeypatch.setenv("CODINGAGENT_ON_FAILURE", env)
    if config:
        (tmp_path / "home.json").write_text(json.dumps({"on_failure": config}))
    assert keep_unfinished(run[0], {"task": "x"}, FAILED) is kept


def test_secrets_do_not_get_into_the_note(run):
    orch, root = run
    secret = "ghp_" + "a1B2" * 9
    keep_unfinished(orch, {"task": f"Use {secret}"}, {"tests": {"status": "fail", "output": f"token {secret}"}})
    assert all(secret not in path.read_text() for path in (root / ".codingAgent/unfinished").iterdir())


@pytest.mark.parametrize(
    "name,result,status",
    [
        ("eslint", {"status": "error", "error": "sandbox: Windows Job Object backend failed: [WinError 2] x"}, "skipped"),
        ("go_test", {"status": "error", "error": "verifier_unavailable", "hint": "needs a sandbox"}, "skipped"),
        ("security", {"status": "error", "checked_files": 2, "unverified": {"non_text": 3}}, "incomplete"),
        ("security", {"status": "error", "checked_files": 2, "unverified": {"non_text": 3, "protected": 1}}, "error"),
        ("security", {"status": "error", "checked_files": 2, "unverified": {"invalid_python": 1}}, "error"),
        ("tests", {"status": "error", "error": "tests timed out after 120 seconds"}, "error"),
        ("tests", {"status": "fail", "error": "[Errno 2] No such file"}, "fail"),
    ],
)
def test_only_a_check_that_could_not_run_is_set_aside(run, name, result, status):
    results = {name: result}
    set_aside_unchecked(results)
    assert results[name]["status"] == status and bool(results[name].get("unchecked")) == (status not in ("error", "fail"))
    if status == "skipped":
        assert name in closing_words(run[0], {"verification_result": results}, True)


def test_a_project_cannot_choose():
    from src.core import config_loader

    assert "on_failure" in config_loader.UNTRUSTED_WORKSPACE_KEYS


def test_without_a_note_the_work_still_stays(run, monkeypatch):
    monkeypatch.setattr(unfinished, "_write", lambda *_: 1 / 0)
    assert keep_unfinished(run[0], {"task": "x"}, FAILED) and run[0].committed
    assert "There is no note" in closing_words(run[0], {}, False)


def test_an_error_before_it_is_kept_means_undo(run, monkeypatch):
    monkeypatch.setattr(unfinished, "_changes", lambda *_: 1 / 0)
    assert not keep_unfinished(run[0], {"task": "x"}, FAILED) and not run[0].committed


def test_old_failures_are_named(run):
    results = {"tests": {"status": "skipped", "preexisting_failures": ["tests/test_x.py::test_old"]}}
    assert "still fail: tests/test_x.py::test_old" in closing_words(run[0], {"verification_result": results}, True)


@pytest.mark.parametrize("task,counts", [("Repair add so that the tests pass", True), ("Fix the failing tests in calc", True), ("Fix the rounding in add", False), ("Add a test for add", False)])
def test_a_task_about_tests_accepts_no_old_failures(task, counts):
    from src.core.orchestration.graph.nodes.preexisting_failures import _must_count

    assert _must_count("tests/test_x.py::test_old", {}, task) is counts
