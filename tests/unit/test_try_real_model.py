"""The small real tasks are fair: wrong at the start, right with the solution, and not to be cheated."""

import shutil

import pytest

from scripts.try_real_model import TASKS, grade, main, prepare


@pytest.mark.parametrize("task", TASKS, ids=lambda task: task.name)
def test_a_task_is_wrong_first_and_right_when_solved(task, tmp_path):
    if task.needs and not shutil.which(task.needs):
        pytest.skip(f"needs {task.needs}")
    folder = tmp_path / "project"
    folder.mkdir()
    attached = prepare(task, folder)
    assert (attached is not None and attached.is_file()) == task.attached
    assert grade(task, folder)
    for name, text in task.solution.items():
        (folder / name).write_text(text)
    assert grade(task, folder) == ""
    for name in task.keep:
        (folder / name).write_text("changed")
        assert "was changed" in grade(task, folder)


def test_the_result_counts_and_not_the_word_of_the_program(capsys):
    assert main([], program=lambda *_: "complete, commit_requested") == 1
    assert "right: 0 of" in capsys.readouterr().out
