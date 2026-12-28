"""FA26-66: with ``"sandbox": "optional"`` chains and plain inline code run; no shell is started.

Evidence: refused ``node -e``, ``python -c``, ``2>&1`` and ``;`` cost several turns per benchmark task.
"""

import json
import shutil

import pytest

from src.core.context.workspace_bootstrap import _shell_line
from src.tools import _bash_exec
from src.tools._bash_exec import bash, bash_readonly
from src.tools._bash_gate1 import _check_gate1_dangerous_patterns as gate1


@pytest.fixture
def choose(monkeypatch, tmp_path, real_sandbox_setting):
    monkeypatch.setattr("src.tools.sandbox._ALLOW_UNENFORCED", True)
    monkeypatch.delenv("CODINGAGENT_COMMAND_CHAINS", raising=False)
    monkeypatch.setattr("src.core.config_loader._USER_CONFIG", tmp_path / "home.json")
    monkeypatch.setattr("src.core.config_loader._resolve_user_config_path", lambda: tmp_path / "home.json")
    (tmp_path / "p").mkdir()

    def write(value):
        (tmp_path / "home.json").write_text(json.dumps({"sandbox": value}))
        return tmp_path / "p"

    return write


CODE = 'python -c "import sys; print(1 if 2 > 1 else 0, \'format x\') if 0 else print(sys.argv[1:])" a -c'


def test_inline_code_runs_as_it_is(choose):
    result = bash(CODE, workdir=choose("optional"))
    assert result["status"] == "ok" and "['a', '-c']" in result["stdout"], result


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_node_too_and_in_a_chain(choose):
    command = """node -e "console.log('x ' + (1 + 1))" 2>&1 && node -p "3 > 2" | head -1"""
    result = bash(command, workdir=choose("optional"))
    assert result["status"] == "ok" and "x 2" in result["stdout"] and "true" in result["stdout"], result


@pytest.mark.parametrize("command", [
    CODE + " > out.txt", 'python -Bc "print(1)"', "python -", 'env python -c "print(1)"', 'php -r "echo 1;"', 'ruby -e "puts 1"',
    'xargs python -c "print(1)"', 'python -c "import os; os.system(\'sudo ls\')"', 'bash -c "ls"', 'python -c "print(1)" || ls',
    'python -m pdb a.py', "rm -rf x", "shutdown now", "ls ; shutdown now",
])
def test_the_rest_stays_refused(choose, command):
    assert bash(command, workdir=choose("optional"))["status"] == "error"


@pytest.mark.parametrize("choice", ["required", "wsl", "nonsense"])
def test_only_the_choice_of_the_user_allows_it(choose, choice, monkeypatch):
    monkeypatch.setattr(_bash_exec, "_is_os_sandbox_enforced", lambda: False)
    folder = choose(choice)
    (folder / "config.json").write_text('{"sandbox": "optional"}')  # a project has no say
    assert bash(CODE, workdir=folder)["status"] == bash("ls && ls", workdir=folder)["status"] == "error"


def test_read_only_agents_run_no_code(choose):
    assert bash_readonly(CODE, workdir=choose("optional"))["status"] == "error"


def test_the_variable_still_decides(choose, monkeypatch):
    monkeypatch.setenv("CODINGAGENT_COMMAND_CHAINS", "0")
    assert bash("ls && ls", workdir=choose("optional"))["status"] == "error"


def test_words_inside_other_words_are_harmless():
    for command in ('grep -rn "model x" .', "ruff check --output-format json .", "ls asphalt", "git log --format %h"):
        assert gate1(command) is None, command
    for command in ("del x", "format c:", "shutdown /s", "'del' x"):
        assert gate1(command), command


def test_the_prompt_says_what_works(choose):
    choose("optional")
    assert "a && b" in _shell_line()
    choose("required")
    assert "one command per call" in _shell_line()


def test_parts_of_cmd_get_a_name_that_works(choose):
    assert bash("dir", workdir=choose("optional"))["error"] == "There is no program 'dir' here. Use ls."
