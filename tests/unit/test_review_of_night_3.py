"""The review of the third night (N1 to N7): what broke when it was used as a user uses it."""
from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.core.orchestration.graph.nodes.preexisting_failures import _verdict_fingerprint
from src.core.quality.coverage_files import uncovered_request
from src.core.quality.new_packages import packages_request
from src.tools.git_tools import git_commit


# --- git_commit(add_all) ---


@pytest.mark.parametrize("ignored", [True, False])
@pytest.mark.parametrize("kept_before", [True, False])
def test_add_all_works_where_git_ignores_the_agent_folder(tmp_path: Path, ignored: bool, kept_before: bool) -> None:
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True, text=True).stdout

    git("init", "-q")
    git("config", "user.name", "a")
    git("config", "user.email", "a@example.com")
    state = tmp_path / ".codingAgent" / "state.json"
    state.parent.mkdir()
    state.write_text("1")
    if kept_before:
        git("add", "-f", ".codingAgent/state.json")
        git("commit", "-qm", "before")
        state.write_text("2")
    (tmp_path / ".gitignore").write_text(".codingAgent/\n" if ignored else "x\n")
    (tmp_path / "a.py").write_text("1")
    assert git_commit(message="m", add_all=True, workdir=tmp_path)["status"] == "ok"
    assert git("show", "--name-only", "--format=", "HEAD").split() == [".gitignore", "a.py"]
    assert git("ls-files", ".codingAgent").split() == ([".codingAgent/state.json"] if kept_before else [])


# --- the cache of the check after a run ---


def test_a_command_ends_what_is_remembered_of_the_tests(tmp_path: Path) -> None:
    """``pip install x`` changes no file of the project, and the tests that failed for want of x pass."""
    (tmp_path / "a.py").write_text("1")
    orch = SimpleNamespace(_execution_trace_buffer=[{"tool": "read_file"}], _lifecycle_run_seq=1)

    def key() -> Any:
        return _verdict_fingerprint(orch, tmp_path, ["test_a.py"], ["a.py"], "task")

    first = key()
    assert first and key() == first
    orch._execution_trace_buffer.append({"tool": "read_file"})
    assert key() == first
    orch._execution_trace_buffer.append({"tool": "bash"})
    after = key()
    assert after != first
    orch._lifecycle_run_seq = 2
    assert key() != after


# --- new packages: nothing is said about what is usual ---


@pytest.mark.parametrize(("name", "before", "after"), [
    ("requirements.txt", "requests==2\n", "requests==2\npython_dateutil==2.9\n"),
    ("requirements.txt", "sqlalchemy==2\n", "sqlalchemy==2\npsycopg2==2.9\n"),
    ("Cargo.toml", "[dependencies]\n", "[dependencies]\nserde = {workspace = true}\n"),
    ("pyproject.toml", "[project]\nname='me'\n", "[project]\nname='me'\n[project.optional-dependencies]\nall=['me[dev]']\n"),
    ("pyproject.toml", "", "[build-system]\nrequires=['setuptools']\n"),
    ("package.json", '{"dependencies":{"jest":"1"}}', '{"dependencies":{"jest":"1","playwright":"^1"}}'),
    ("package.json", '{"workspaces":["p/*"]}', '{"workspaces":["p/*"],"dependencies":{"@me/shared":"*"}}'),
])
def test_what_is_usual_is_no_finding(tmp_path: Path, name: str, before: str, after: str) -> None:
    (tmp_path / name).write_text(after)
    assert packages_request(tmp_path, [(name, before)]) is None


@pytest.mark.parametrize(("name", "before", "after", "said"), [
    ("pyproject.toml", "", "[tool.poetry.dependencies]\nfoo = {git = 'https://x/y'}\n", "names an address (`https://x/y`)"),
    ("pyproject.toml", "", "[tool.poetry.group.dev.dependencies]\nreqests = '^2'\n", "one letter from `requests`"),
    ("package.json", "{}", '{"dependencies":{"left":"someone/left"}}', "names an address (`someone/left`)"),
    ("requirements.txt", "httpx==1\n", "httpx==1\nrequests==2\n", "same purpose: `httpx`"),
])
def test_what_is_not_usual_is_named(tmp_path: Path, name: str, before: str, after: str, said: str) -> None:
    (tmp_path / name).write_text(after)
    assert said in str(packages_request(tmp_path, [(name, before)]))


# --- coverage: one hit is enough, and one name is one file ---


def _covered(root: Path, files: dict[str, str], report: str, text: str) -> str:
    for name, content in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(content)
        os.utime(root / name, (1_000, 1_000))
    (root / report).write_text(text)
    return str(uncovered_request(root, [(name, "") for name in files]))


def test_a_line_that_any_block_or_test_reached_was_reached(tmp_path: Path) -> None:
    go = "package m\nfunc F(x int) int {\n\tif x > 1 {\n\t\treturn 2\n\t}\n\treturn 1\n}\n"
    said = _covered(tmp_path, {"m.go": go}, "coverage.out", (
        "mode: set\nex.com/m/m.go:2.19,3.11 1 1\nex.com/m/m.go:3.11,5.3 1 0\nex.com/m/m.go:6.2,6.10 1 1\nex.com/m/m.go:2.19,3.11 1 0\n"
    ))
    assert "m.go:4" in said and "m.go:2" not in said and "m.go:3" not in said and "m.go:6" not in said


def test_two_tests_in_one_lcov_file(tmp_path: Path) -> None:
    text = "TN:one\nSF:a.js\nDA:1,0\nDA:2,0\nend_of_record\nTN:two\nSF:a.js\nDA:1,5\nend_of_record\n"
    said = _covered(tmp_path, {"a.js": "let a = 1\nlet b = 2\n"}, "lcov.info", text)
    assert "a.js:2" in said and "a.js:1" not in said


@pytest.mark.parametrize("others", [0, 1])
def test_a_short_name_in_a_report_is_an_answer_for_one_file_only(tmp_path: Path, others: int) -> None:
    files = {"web/app.py": "a = 1\nb = 2\n"} | ({"api/app.py": "a = 1\nb = 2\n"} if others else {})
    report = '<coverage><class filename="app.py"><lines><line number="1" hits="0"/></lines></class></coverage>'
    said = _covered(tmp_path, files, "coverage.xml", report)
    assert ("web/app.py:1" in said) is not bool(others)


# --- the app: through a real client ---

acp = pytest.importorskip("acp")

from tests.unit.test_acp_approvals import (  # noqa: E402
    _agent,
    _chat_response,
    _tool_call,
    _wait_until,
)


def _push(server: Any, *replies: dict) -> None:
    server._script.extend({"json": reply} for reply in replies)


@pytest.mark.asyncio
async def test_a_long_command_is_shown_whole_before_the_yes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    command = "echo " + "a" * 230 + " && rm important.txt"
    # The question is only reached when the operator survives preflight.  On a
    # machine without an enforced OS sandbox (always on Windows) that needs
    # command chains on (FA26-19): otherwise preflight refuses the command
    # before any question, and the run ends with a tool error.  On an enforced
    # machine "&&" is safe inside the sandbox (SAFE_SANDBOX_OPERATORS) and
    # this setting changes nothing.  The question shows the whole command
    # either way — that is what this test is about.
    monkeypatch.setenv("CODINGAGENT_COMMAND_CHAINS", "1")
    async with _agent(tmp_path, trusted=True) as harness:
        (harness.repo / "important.txt").write_text("x")
        await harness.start_session()
        _push(harness.server, _chat_response(None, [_tool_call("bash", {"command": command}, "c1")]), _chat_response("Left it."))
        await harness.say("clean up")
        questions = harness.app.permissions
        assert questions, "it was not asked"
        for _session, call, options in questions:
            assert call.raw_input["command"] == command
            assert command in "".join(part.content.text for part in call.content)
            assert "`rm`" in " ".join(option.name for option in options)
        assert (harness.repo / "important.txt").exists()


@pytest.mark.asyncio
async def test_the_receipt_is_a_paragraph_of_its_own(tmp_path: Path) -> None:
    async with _agent(tmp_path, trusted=True) as harness:
        await harness.start_session()
        _push(harness.server, _chat_response("Forty two."))
        await harness.say("what is it")
        assert "Forty two.\n\n✓ Done" in harness.app.answer()


@pytest.mark.asyncio
async def test_a_stop_during_the_question_about_the_folder_stops(tmp_path: Path) -> None:
    async with _agent(tmp_path) as harness:
        await harness.start_session()
        harness.app.script_answer("hold")
        run = asyncio.create_task(harness.say("do it"))
        assert await _wait_until(lambda: bool(harness.app.permissions))
        await harness.conn.cancel(session_id=harness.session_id)
        assert (await asyncio.wait_for(run, 15)).stop_reason == "cancelled"
        assert not harness.server.requests


@pytest.mark.asyncio
async def test_a_new_session_stops_the_run_before_and_a_late_stop_does_not_hit_it(tmp_path: Path) -> None:
    async with _agent(tmp_path, trusted=True) as harness:
        first = (await harness.start_session()).session_id
        harness.server.release.clear()
        run = asyncio.create_task(harness.say("a long one"))
        assert await _wait_until(lambda: len(harness.server.requests) == 1)
        started = asyncio.create_task(harness.start_session())
        await asyncio.sleep(0.3)
        harness.server.release.set()
        await asyncio.wait_for(started, 30)
        assert (await asyncio.wait_for(run, 15)).stop_reason == "cancelled"
        harness.server.release.clear()
        second = asyncio.create_task(harness.say("the next one"))
        assert await _wait_until(lambda: len(harness.server.requests) >= 2)
        await harness.conn.cancel(session_id=first)
        harness.server.release.set()
        assert (await asyncio.wait_for(second, 30)).stop_reason == "end_turn"
        assert "a long one" not in str(harness.server.requests[-1])


def test_a_yes_after_the_time_is_over_is_a_no(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.acp_server import approvals, tool_events

    recorded: list[Any] = []
    published: list[str] = []
    monkeypatch.setattr(approvals, "record_session", lambda *a: recorded.append(a))
    server = SimpleNamespace(
        _session_id="s", _tool_calls={}, _emit=lambda *a: None,
        _orchestrator=SimpleNamespace(event_bus=SimpleNamespace(publish=lambda name, data: published.append(name))),
    )
    info = {"tool": "bash", "call_id": "gone", "gate": ("bash", "gone", "digest", "s"), "args": {"command": "npm test"}}
    tool_events.resolve_gate(server, info, granted=True, option_id=approvals.SESSION)
    assert not recorded and published == ["bash.approval_denied"]


@pytest.mark.asyncio
async def test_an_answer_that_was_sent_back_says_why(tmp_path: Path) -> None:
    async with _agent(tmp_path, trusted=True) as harness:
        (harness.repo / "calc.py").write_text("def add(a, b):\n    return a - b\n")
        (harness.repo / "test_calc.py").write_text("from calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n")
        await harness.start_session()
        edit = {"path": "calc.py", "old_string": "a - b", "new_string": "a * b"}
        _push(
            harness.server,
            _chat_response(None, [_tool_call("read_file", {"path": "calc.py"}, "c1")]),
            _chat_response(None, [_tool_call("edit_file_atomic", edit, "c2")]),
            *[_chat_response(f"All done, {n}.") for n in range(1, 9)],
        )
        await harness.say("fix add in calc.py")
        answer = harness.app.answer()
        assert "\n\n↻ Goes on: " in answer and "✗ Not finished" in answer and "status=" not in answer, answer
