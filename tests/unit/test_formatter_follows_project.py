"""FA26-76: an edit does not restyle a file of a project that does not use the formatter."""

import shutil

import pytest

from src.core.orchestration.orchestrator import Orchestrator

UGLY = "x = {'a':1,\n     'b':2}\ndef f( a,b ):\n    return 'q'\ny = 2\n"
CLEAN = 'x = {"a": 1}\ny = 2\n'
pytestmark = pytest.mark.skipif(not shutil.which("ruff"), reason="needs ruff")


def _run(root, tool, keep_endings=False, **args):
    orch = Orchestrator(working_dir=str(root))
    if (root / args["path"]).exists():
        orch.execute_tool({"name": "read_file", "arguments": {"path": args["path"]}})
    assert orch.execute_tool({"name": tool, "arguments": args})["ok"]
    assert not list(root.rglob(".ruff_cache"))
    text = (root / args["path"]).read_bytes().decode()
    return text if keep_endings else text.replace("\r\n", "\n")  # Windows writes CRLF


@pytest.mark.parametrize("config", ["", "[tool.ruff]\nline-length = 100\n"])
def test_a_file_that_was_not_formatted_keeps_its_style(tmp_path, config):
    (tmp_path / "pyproject.toml").write_text(config)
    (tmp_path / "a.py").write_text(UGLY)
    assert _run(tmp_path, "edit_file", path="a.py", old_string="y = 2", new_string="y = 3") == UGLY.replace("y = 2", "y = 3")
    assert _run(tmp_path, "write_file", path="a.py", content=UGLY + "z='1'\n") == UGLY + "z='1'\n"


def test_a_formatted_file_of_a_project_with_ruff_stays_formatted(tmp_path):
    (tmp_path / "ruff.toml").write_text("")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg/a.py").write_bytes(CLEAN.replace("\n", "\r\n").encode())
    text = _run(tmp_path, "edit_file", path="pkg/a.py", old_string="y = 2", new_string="y = 'ü'", keep_endings=True)
    assert text == CLEAN.replace("y = 2", 'y = "ü"').replace("\n", "\r\n")
    assert _run(tmp_path, "write_file", path="pkg/new.py", content="x='1'\n") == 'x = "1"\n'


def test_a_new_file_without_a_formatter_in_the_project(tmp_path):
    assert _run(tmp_path, "write_file", path="new.py", content="x='1'\n") == "x='1'\n"
