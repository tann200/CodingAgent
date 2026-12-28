"""FA26-77: a script on the input of python runs as ``python -c``; everything else stays refused."""

import shlex

import pytest

from src.core.orchestration.orchestrator import Orchestrator
from src.tools import _bash_exec
from src.tools._script_input import script_as_argument
from src.tools.bash_security import BashRiskLevel, analyze_bash_command

BODY = 'import sys\nprint("it\'s $HOME", 1 < 2)\n\nprint("ERROR service: x")'


@pytest.mark.parametrize("head,start,end", [
    ("python - <<'EOF'", "python -c", ""), ('python3 <<"PY"', "python3 -c", ""), ("node - <<'EOF'", "node -e", ""),
    ("cd sub && python - <<'EOF' 2>&1 | tail -5", "cd sub && python -c", " 2>&1 | tail -5"),
])
def test_the_script_becomes_an_argument(head, start, end):
    tag = "PY" if "PY" in head else "EOF"
    assert script_as_argument(f"{head}\n{BODY}\n{tag}\n") == f"{start} {shlex.quote(BODY)}{end}"


@pytest.mark.parametrize("command", [
    "cat > a.txt <<'EOF'\nx\nEOF", "bash <<'EOF'\nls\nEOF", "python - <<EOF\nprint('$HOME')\nEOF",
    "python - <<'EOF'\nx\nEOF\nrm -r a", "python - <<'EOF' > out.txt <in\nx\nEOF", "python - <<'EOF'\nx", "ls",
])
def test_anything_else_is_left_as_it_is(command):
    assert script_as_argument(command) == command


def test_it_runs_and_the_checks_see_the_script(tmp_path, monkeypatch, real_sandbox_setting):
    monkeypatch.setattr(_bash_exec, "_is_os_sandbox_enforced", lambda: False)
    monkeypatch.setattr("src.tools.sandbox._ALLOW_UNENFORCED", True)
    (tmp_path / "home.json").write_text('{"sandbox": "optional"}')
    monkeypatch.setattr("src.core.config_loader._resolve_user_config_path", lambda: tmp_path / "home.json")
    (tmp_path / "a.py").write_text("value = 7\n")
    result = _bash_exec.bash(script_as_argument("python - <<'EOF'\nimport a\n\nprint(a.value * 6)\nEOF"), workdir=tmp_path)
    assert result["status"] == "ok" and result["stdout"].split() == ["42"], result
    seen = []
    orch = Orchestrator(working_dir=str(tmp_path))
    monkeypatch.setattr("src.core.orchestration.tool_execution_pipeline._run_preflight_and_lookup",
                        lambda o, name, args, call, i: (seen.append((args["command"], call["arguments"]["command"])) or {"ok": False}, None))
    orch.execute_tool({"name": "bash", "arguments": {"command": "python - <<'EOF'\nprint(1)\nEOF"}})
    assert seen == [("python -c 'print(1)'",) * 2]


@pytest.mark.parametrize("command", [
    "service nginx stop", "sudo service nginx reload", "/usr/sbin/service x custom", "ls && service x y", "sh -c 'service nginx stop'",
    "service --status-all", "echo a | xargs service x",
])
def test_the_service_program_is_still_blocked(command):
    assert analyze_bash_command(command)[0] is BashRiskLevel.DANGEROUS


@pytest.mark.parametrize("command", ["pytest tests/service/test_a.py", "grep -rn service src", "npm test -- user.service.spec.ts"])
def test_the_word_service_is_no_reason(command):
    assert analyze_bash_command(command)[0] is not BashRiskLevel.DANGEROUS
