"""FA26-74/75: a changed file costs a read only when a write could lose work; long tasks keep their end."""

import os

import pytest

from src.core.context.token_truncation import shorten_task
from src.core.orchestration.orchestrator import Orchestrator


@pytest.fixture
def run(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\ny = 2\n")
    orch = Orchestrator(working_dir=str(tmp_path))

    def call(name, **args):
        return orch.execute_tool({"name": name, "arguments": {"path": "a.py", **args}})

    assert call("read_file")["ok"]
    return call


def test_the_same_content_stays_known(run, tmp_path):
    os.utime(tmp_path / "a.py", (1, 1))
    assert run("write_file", content="x = 2\n")["ok"]
    assert (tmp_path / "a.py").read_text() == "x = 2\n"


def test_an_exact_edit_of_a_changed_file_works_but_does_not_make_it_known(run, tmp_path):
    (tmp_path / "a.py").write_text("x = 1\nmine = 1\ny = 2\n")
    assert run("edit_file", old_string="y = 2", new_string="y = 3")["ok"]
    assert (tmp_path / "a.py").read_text() == "x = 1\nmine = 1\ny = 3\n"
    refused = run("write_file", content="x = 5\n")
    assert not refused["ok"] and "must read 'a.py' again" in refused["error"]
    assert "mine" in (tmp_path / "a.py").read_text()
    assert run("read_file")["ok"]
    assert run("write_file", content="x = 5\n")["ok"]
    assert (tmp_path / "a.py").read_text() == "x = 5\n"


def test_an_edit_of_text_that_is_gone_is_refused(run, tmp_path):
    (tmp_path / "a.py").write_text("x = 1\ny = 9\n")
    assert "old_string not found" in str(run("edit_file", old_string="y = 2", new_string="y = 3"))
    assert (tmp_path / "a.py").read_text() == "x = 1\ny = 9\n"


def test_a_long_task_keeps_its_start_and_end():
    text = "START " + "log line\n" * 5000 + " Now fix the END"
    short = shorten_task(text, 4000, token_estimator=len)
    assert len(short) <= 4000 and short.startswith("START") and short.endswith("fix the END")
    assert "TASK SHORTENED" in short
    assert shorten_task("short", 4000, token_estimator=len) == "short"
