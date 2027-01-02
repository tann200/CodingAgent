"""Tests for the ticket-loop outer driver (Phase D, long-horizon autonomy)."""

import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from src.cli.ticket_loop import (
    _default_spawn,
    _ensure_utf8_stdio,
    _repo_root,
    build_planning_prompt,
    build_ticket_prompt,
    derive_bash_allowlist,
    run_ticket_loop,
)
from src.tools._todo_tickets import (
    TODO_ARTIFACT_CORRUPT,
    TODO_ARTIFACT_MISSING,
    TODO_ARTIFACT_OK,
    TODO_ARTIFACT_UNREADABLE,
    load_todo_json_strict,
)
from src.tools.todo_tools import _load_todo_json, manage_todo


@pytest.fixture(autouse=True)
def ticketing_plugin_enabled(monkeypatch):
    """AU-3 seam: the driver's world is ticket dicts — ``manage_todo``'s
    create accepts them only when the ticketing plugin is named in
    ``plugin_tools``, so enable it file-wide.  Plain-string behavior is
    identical in both modes.  The real ``get`` is wrapped so other config
    keys keep their real values.
    """
    from src.core import config_loader

    real_get = config_loader.get

    def fake_get(key, default=None, *args, **kwargs):
        if key == "plugin_tools":
            return ["src.plugins.ticketing"]
        return real_get(key, default, *args, **kwargs)

    monkeypatch.setattr(config_loader, "get", fake_get)


def _args(tmp_path, **overrides):
    base = dict(
        workdir=str(tmp_path),
        goal_file=None,
        approve=None,
        approve_bash=None,
        retries=2,
        max_blocks=1,
        max_tickets=0,
        timeout=5,
        provider=None,
        model=None,
        dry_run=False,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


# ---------------------------------------------------------------------------
# Prompt builders
# ---------------------------------------------------------------------------


def test_planning_prompt_contains_goal_and_schema():
    prompt = build_planning_prompt("Ship feature X", "/w")
    assert "Ship feature X" in prompt
    assert "manage_todo" in prompt
    assert "acceptance_criteria" in prompt
    assert "verify" in prompt


def test_ticket_prompt_includes_ticket_fields_and_rules():
    step = {
        "ticket_id": "T-002",
        "description": "Implement thing",
        "acceptance_criteria": ["tests pass"],
        "verify": ["python -m pytest -q"],
        "deliverables": ["src/thing.py"],
        "assumptions": ["py3.11"],
        "research_mode": "repo",
    }
    prompt = build_ticket_prompt("Goal G", step, 1, 3, attempt=1, retries=2)
    assert "TICKET T-002 (step 2 of 3, attempt 1 of 2)" in prompt
    assert "Implement thing" in prompt
    assert "- tests pass" in prompt
    assert "`python -m pytest -q`" in prompt
    assert "src/thing.py" in prompt
    assert 'manage_todo(action="check", step_id=1)' in prompt
    assert "Never fabricate evidence" in prompt


def test_ticket_prompt_retry_note():
    step = {"ticket_id": "T-001", "description": "d"}
    prompt = build_ticket_prompt("", step, 0, 1, attempt=2, retries=2)
    assert "previous attempt did not complete" in prompt


# ---------------------------------------------------------------------------
# Allowlist derivation
# ---------------------------------------------------------------------------


def test_derive_allowlist_canonicalizes_and_rejects_unsafe():
    step = {"verify": ["python -m pytest -q", "rm -rf . && echo pwned", 42]}
    commands, rejected = derive_bash_allowlist(step)
    assert any("pytest" in c for c in commands)
    assert len(rejected) == 2  # shell-operator command + non-string


def test_derive_allowlist_empty():
    assert derive_bash_allowlist({}) == ([], [])


# ---------------------------------------------------------------------------
# run_ticket_loop
# ---------------------------------------------------------------------------


def test_loop_without_artifact_or_goal_file_errors(tmp_path):
    assert run_ticket_loop(_args(tmp_path)) == 1


def test_loop_dry_run_prints_without_spawning(tmp_path, capsys):
    manage_todo(
        "create",
        str(tmp_path),
        steps=[{"description": "a", "verify": ["python -c print(1)"]}],
    )
    spawned = []
    rc = run_ticket_loop(_args(tmp_path, dry_run=True), spawn_fn=lambda *a: spawned.append(a) or 0)
    assert rc == 0
    assert spawned == []
    assert "[dry-run]" in capsys.readouterr().out


def test_loop_planning_then_executes_tickets(tmp_path):
    manage_todo  # noqa: B018 — ensure import used
    goal = tmp_path / "goal.md"
    goal.write_text("Ship the widget", encoding="utf-8")

    def fake_spawn(cmd, cwd, timeout):
        prompt = cmd[cmd.index("--task") + 1]
        if prompt.startswith("[TICKET-LOOP PLANNING]"):
            manage_todo(
                "create",
                cwd,
                goal="Ship the widget",
                steps=[
                    {
                        "description": "Step A",
                        "acceptance_criteria": ["A ok"],
                        "verify": ["python -c print(1)"],
                    },
                    {
                        "description": "Step B",
                        "acceptance_criteria": ["B ok"],
                        "verify": ["python -m pytest -q"],
                    },
                ],
                depends_on=[None, [0]],
            )
            return 0
        # Ticket run: mark the pending step done, like the agent would.
        steps = _load_todo_json(cwd)
        for i, s in enumerate(steps):
            status = s.get("status") or ("done" if s.get("done") else "pending")
            if status not in ("done", "verified", "blocked"):
                manage_todo("check", cwd, step_id=i)
                break
        # Child command must carry the exact-match allowlist and autonomous flag.
        assert "--autonomous" in cmd
        if "python -m pytest -q" in prompt:
            assert "--autonomous-approve-bash" in cmd
        return 0

    rc = run_ticket_loop(_args(tmp_path, goal_file=str(goal)), spawn_fn=fake_spawn)
    assert rc == 0
    steps = _load_todo_json(str(tmp_path))
    assert all(s.get("status") in ("done", "verified") for s in steps)
    md = (tmp_path / ".codingAgent" / "TODO.md").read_text(encoding="utf-8")
    assert "Goal: Ship the widget" in md


def test_loop_planning_flattened_tickets_retry_with_rejection(tmp_path):
    """A plan whose steps are plain strings is rejected once, then repaired."""
    goal = tmp_path / "goal.md"
    goal.write_text("Ship the widget", encoding="utf-8")
    prompts: list = []

    def fake_spawn(cmd, cwd, timeout):
        prompt = cmd[cmd.index("--task") + 1]
        prompts.append(prompt)
        if "[TICKET-LOOP PLANNING]" not in prompt:
            manage_todo("check", cwd, step_id=0)  # ticket run completes the step
            return 0
        if len(prompts) == 1:
            # Flatten: pass bare strings instead of ticket dicts.
            manage_todo("create", cwd, goal="Ship the widget", steps=["just do A", "just do B"])
            return 0
        # Correction attempt writes a valid plan.
        manage_todo(
            "create",
            cwd,
            goal="Ship the widget",
            steps=[
                {
                    "description": "Do A",
                    "acceptance_criteria": ["A ok"],
                    "verify": ["python -c print(1)"],
                },
            ],
        )
        return 0

    rc = run_ticket_loop(_args(tmp_path, goal_file=str(goal)), spawn_fn=fake_spawn)
    assert rc == 0
    planning_prompts = [p for p in prompts if "[TICKET-LOOP PLANNING]" in p]
    assert len(planning_prompts) == 2
    # The retry prompt must carry the exact validation violations.
    assert "REJECTED by schema validation" in planning_prompts[1]
    assert "acceptance_criteria" in planning_prompts[1]
    assert "verify" in planning_prompts[1]


def test_loop_planning_invalid_twice_aborts(tmp_path):
    goal = tmp_path / "goal.md"
    goal.write_text("Ship the widget", encoding="utf-8")
    planning_calls = []

    def fake_spawn(cmd, cwd, timeout):
        prompt = cmd[cmd.index("--task") + 1]
        if "[TICKET-LOOP PLANNING]" in prompt:
            planning_calls.append(prompt)
            manage_todo("create", cwd, steps=["flat one", "flat two"])
            return 0
        return 0

    rc = run_ticket_loop(_args(tmp_path, goal_file=str(goal)), spawn_fn=fake_spawn)
    assert rc == 1
    assert len(planning_calls) == 2  # exactly one retry, no more


def test_loop_planning_rc1_but_valid_artifact_continues(tmp_path):
    """E2E bug: settlement can fail while todo writes persist; artifact wins."""
    goal = tmp_path / "goal.md"
    goal.write_text("Ship the widget", encoding="utf-8")

    def fake_spawn(cmd, cwd, timeout):
        prompt = cmd[cmd.index("--task") + 1]
        if "[TICKET-LOOP PLANNING]" in prompt:
            manage_todo(
                "create",
                cwd,
                steps=[
                    {
                        "description": "Do A",
                        "acceptance_criteria": ["A ok"],
                        "verify": ["python -c print(1)"],
                    },
                ],
            )
            return 1  # child reports failure despite valid artifact
        # Ticket run completes the step.
        manage_todo("check", cwd, step_id=0)
        return 0

    rc = run_ticket_loop(_args(tmp_path, goal_file=str(goal)), spawn_fn=fake_spawn)
    assert rc == 0
    assert all(s.get("status") in ("done", "verified") for s in _load_todo_json(str(tmp_path)))


def test_validate_ticket_schema_flags_missing_fields():
    from src.plugins.ticketing.schema import validate_ticket_schema

    assert validate_ticket_schema(
        [
            {
                "ticket_id": "T-001",
                "description": "d",
                "acceptance_criteria": ["c"],
                "verify": ["python -m pytest -q"],
            }
        ]
    ) == []
    errors = validate_ticket_schema(
        [
            "flat string step",
            {"description": "d"},
            {"description": "d", "acceptance_criteria": ["c"], "verify": ["a && b"]},
            {"description": "d", "acceptance_criteria": [], "verify": []},
        ]
    )
    assert len(errors) >= 4
    assert any("ticket dict" in e for e in errors)
    assert any("acceptance_criteria" in e for e in errors)
    assert any("verify" in e for e in errors)
    assert any("&&" in e for e in errors)


def test_loop_attempt_exhaustion_blocks_and_stops(tmp_path):
    manage_todo(
        "create",
        str(tmp_path),
        steps=[{"description": "stuck", "verify": ["python -c print(1)"]}],
    )
    ledger_path = tmp_path / ".codingAgent" / "ticket_loop_ledger.json"

    def fake_spawn(cmd, cwd, timeout):
        return 1  # child never completes the ticket

    rc = run_ticket_loop(_args(tmp_path, retries=2, max_blocks=1), spawn_fn=fake_spawn)
    assert rc == 1
    steps = _load_todo_json(str(tmp_path))
    assert steps[0].get("status") == "blocked"
    assert "attempt budget exhausted" in str(steps[0].get("blocked_reason", ""))
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    assert ledger["attempts"] == {"T-001": 2}
    assert ledger["blocked"] == ["T-001"]


def test_loop_unsafe_verify_command_blocks_without_spawn(tmp_path):
    manage_todo(
        "create",
        str(tmp_path),
        steps=[{"description": "bad", "verify": ["echo hi && rm x"]}],
    )
    spawned = []
    rc = run_ticket_loop(_args(tmp_path), spawn_fn=lambda *a: spawned.append(a) or 0)
    assert rc == 1
    assert spawned == []
    steps = _load_todo_json(str(tmp_path))
    assert steps[0].get("status") == "blocked"
    assert "non-exact shell" in str(steps[0].get("blocked_reason", ""))


def test_loop_max_tickets_cap(tmp_path):
    manage_todo(
        "create",
        str(tmp_path),
        steps=[{"description": "a"}, {"description": "b"}],
    )
    calls = []

    def fake_spawn(cmd, cwd, timeout):
        calls.append(cmd)
        return 1  # never completes

    rc = run_ticket_loop(_args(tmp_path, max_tickets=1, retries=5), spawn_fn=fake_spawn)
    assert rc == 1
    assert len(calls) == 1


def test_loop_ledger_persists_attempts_across_invocations(tmp_path):
    manage_todo(
        "create",
        str(tmp_path),
        steps=[{"description": "slow"}],
    )

    def failing_spawn(cmd, cwd, timeout):
        return 1

    # First invocation: one attempt, then the cap stops it via max_tickets.
    rc = run_ticket_loop(_args(tmp_path, retries=2, max_tickets=1), spawn_fn=failing_spawn)
    assert rc == 1
    ledger_path = tmp_path / ".codingAgent" / "ticket_loop_ledger.json"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    assert ledger["attempts"] == {"T-001": 1}

    # Second invocation resumes from the ledger: attempt 2 happens, then block.
    rc = run_ticket_loop(_args(tmp_path, retries=2), spawn_fn=failing_spawn)
    assert rc == 1
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    assert ledger["attempts"] == {"T-001": 2}
    steps = _load_todo_json(str(tmp_path))
    assert steps[0].get("status") == "blocked"


# ---------------------------------------------------------------------------
# AU-5: spawn environment and driver stdio encoding
# ---------------------------------------------------------------------------


def test_default_spawn_sets_utf8_env(tmp_path):
    """The child must never inherit a legacy console codepage."""
    marker = tmp_path / "env-probe.txt"
    probe = (
        "import os, pathlib, sys; "
        "pathlib.Path(sys.argv[1]).write_text("
        "repr([os.environ.get('PYTHONIOENCODING'), os.environ.get('PYTHONUTF8')]))"
    )
    rc = _default_spawn([sys.executable, "-c", probe, str(marker)], str(tmp_path), 60)
    assert rc == 0
    assert marker.read_text(encoding="utf-8") == "['utf-8', '1']"


def test_default_spawn_cwd_is_workspace_and_pythonpath_has_repo_root(tmp_path):
    marker = tmp_path / "cwd-probe.txt"
    probe = (
        "import os, pathlib, sys; "
        "pathlib.Path(sys.argv[1]).write_text("
        "os.getcwd() + chr(10) + os.environ.get('PYTHONPATH', ''))"
    )
    rc = _default_spawn([sys.executable, "-c", probe, str(marker)], str(tmp_path), 60)
    assert rc == 0
    cwd_line, _, pythonpath = marker.read_text(encoding="utf-8").partition("\n")
    assert os.path.normcase(cwd_line) == os.path.normcase(str(tmp_path))
    assert _repo_root() in pythonpath.split(os.pathsep)


def test_ensure_utf8_stdio_reconfigures_both_streams(monkeypatch):
    calls = []

    class RecordingStream:
        def reconfigure(self, **kwargs):
            calls.append(kwargs)

    monkeypatch.setattr(sys, "stdout", RecordingStream())
    monkeypatch.setattr(sys, "stderr", RecordingStream())
    _ensure_utf8_stdio()
    assert calls == [
        {"encoding": "utf-8", "errors": "replace"},
        {"encoding": "utf-8", "errors": "replace"},
    ]


def test_ensure_utf8_stdio_tolerates_streams_without_reconfigure(monkeypatch):
    class PlainStream:
        pass

    monkeypatch.setattr(sys, "stdout", PlainStream())
    monkeypatch.setattr(sys, "stderr", PlainStream())
    _ensure_utf8_stdio()  # must not raise


def test_ensure_utf8_stdio_swallows_reconfigure_errors(monkeypatch):
    class BrokenStream:
        def reconfigure(self, **kwargs):
            raise ValueError("stream is closed")

    monkeypatch.setattr(sys, "stdout", BrokenStream())
    monkeypatch.setattr(sys, "stderr", BrokenStream())
    _ensure_utf8_stdio()  # must not raise


# ---------------------------------------------------------------------------
# FU23-M8: strict artifact reads — the exit code must never lie
# ---------------------------------------------------------------------------


def _artifact_path(tmp_path):
    return tmp_path / ".codingAgent" / "todo.json"


def test_strict_loader_reports_missing(tmp_path):
    steps, status, detail = load_todo_json_strict(str(tmp_path))
    assert steps is None
    assert status == TODO_ARTIFACT_MISSING
    assert "todo.json" in detail


def test_strict_loader_reports_corrupt_json(tmp_path):
    _artifact_path(tmp_path).parent.mkdir(parents=True, exist_ok=True)
    _artifact_path(tmp_path).write_text("{not json", encoding="utf-8")
    steps, status, detail = load_todo_json_strict(str(tmp_path))
    assert steps is None
    assert status == TODO_ARTIFACT_CORRUPT
    assert detail


def test_strict_loader_reports_non_list_json(tmp_path):
    _artifact_path(tmp_path).parent.mkdir(parents=True, exist_ok=True)
    _artifact_path(tmp_path).write_text('{"steps": []}', encoding="utf-8")
    steps, status, detail = load_todo_json_strict(str(tmp_path))
    assert steps is None
    assert status == TODO_ARTIFACT_CORRUPT


def test_strict_loader_reports_unreadable(tmp_path):
    # A directory at the artifact path exists but cannot be read as text.
    _artifact_path(tmp_path).parent.mkdir(parents=True, exist_ok=True)
    _artifact_path(tmp_path).mkdir()
    steps, status, detail = load_todo_json_strict(str(tmp_path))
    assert steps is None
    assert status == TODO_ARTIFACT_UNREADABLE


def test_strict_loader_ok_returns_steps(tmp_path):
    manage_todo(
        "create",
        str(tmp_path),
        steps=[{"description": "a", "verify": ["python -c print(1)"]}],
    )
    steps, status, detail = load_todo_json_strict(str(tmp_path))
    assert status == TODO_ARTIFACT_OK
    assert detail == ""
    assert len(steps) == 1


def test_loop_entry_corrupt_artifact_aborts_without_planning(tmp_path, capsys):
    goal = tmp_path / "goal.md"
    goal.write_text("Ship the widget", encoding="utf-8")
    _artifact_path(tmp_path).parent.mkdir(parents=True, exist_ok=True)
    _artifact_path(tmp_path).write_text("[corrupt", encoding="utf-8")

    spawned = []
    rc = run_ticket_loop(
        _args(tmp_path, goal_file=str(goal)),
        spawn_fn=lambda *a: spawned.append(a) or 0,
    )
    assert rc == 1
    assert spawned == []  # must NOT plan over a corrupt artifact
    # The evidence stays untouched.
    assert _artifact_path(tmp_path).read_text(encoding="utf-8") == "[corrupt"
    assert "corrupt" in capsys.readouterr().out


def test_loop_entry_unreadable_artifact_aborts(tmp_path, capsys):
    _artifact_path(tmp_path).parent.mkdir(parents=True, exist_ok=True)
    _artifact_path(tmp_path).mkdir()
    rc = run_ticket_loop(_args(tmp_path))
    assert rc == 1
    assert "unreadable" in capsys.readouterr().out


def test_loop_midloop_corrupt_artifact_never_claims_completion(tmp_path, capsys):
    manage_todo(
        "create",
        str(tmp_path),
        steps=[{"description": "a", "verify": ["python -c print(1)"]}],
    )

    def corrupting_spawn(cmd, cwd, timeout):
        # The child wrecks the durable artifact mid-run.
        _artifact_path(tmp_path).write_text("{oops", encoding="utf-8")
        return 0

    rc = run_ticket_loop(_args(tmp_path), spawn_fn=corrupting_spawn)
    assert rc == 1  # NOT "all tickets completed"
    out = capsys.readouterr().out
    assert "corrupt" in out
    assert "all tickets completed" not in out


def test_loop_artifact_vanishes_midloop_never_claims_completion(tmp_path, capsys):
    manage_todo(
        "create",
        str(tmp_path),
        steps=[{"description": "a", "verify": ["python -c print(1)"]}],
    )

    def vanishing_spawn(cmd, cwd, timeout):
        _artifact_path(tmp_path).unlink()
        return 0

    rc = run_ticket_loop(_args(tmp_path), spawn_fn=vanishing_spawn)
    assert rc == 1
    out = capsys.readouterr().out
    assert "missing" in out
    assert "all tickets completed" not in out


def test_loop_manage_todo_next_error_exits_1(tmp_path, monkeypatch, capsys):
    manage_todo(
        "create",
        str(tmp_path),
        steps=[{"description": "a", "verify": ["python -c print(1)"]}],
    )
    import src.plugins.ticketing.driver as driver_module

    def broken_next(action, workdir, **kwargs):
        return {"status": "error", "error": "simulated todo failure"}

    # AU-4: the driver lives in the plugin; patch where the code runs.
    monkeypatch.setattr(driver_module, "manage_todo", broken_next)
    rc = run_ticket_loop(_args(tmp_path), spawn_fn=lambda *a: 0)
    assert rc == 1
    assert "simulated todo failure" in capsys.readouterr().out


def test_planning_corrupt_artifact_aborts(tmp_path, capsys):
    goal = tmp_path / "goal.md"
    goal.write_text("Ship the widget", encoding="utf-8")

    def corrupting_planning_spawn(cmd, cwd, timeout):
        _artifact_path(tmp_path).parent.mkdir(parents=True, exist_ok=True)
        _artifact_path(tmp_path).write_text("{garbage", encoding="utf-8")
        return 0

    rc = run_ticket_loop(
        _args(tmp_path, goal_file=str(goal)), spawn_fn=corrupting_planning_spawn
    )
    assert rc == 1
    assert "corrupt" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# FU23-M9: spawn timeouts are failed attempts, never driver crashes
# ---------------------------------------------------------------------------


def test_loop_ticket_spawn_timeout_counts_as_failed_attempt(tmp_path):
    manage_todo(
        "create",
        str(tmp_path),
        steps=[{"description": "slow", "verify": ["python -c print(1)"]}],
    )
    calls = []

    def flaky_spawn(cmd, cwd, timeout):
        calls.append(cmd)
        if len(calls) == 1:
            raise subprocess.TimeoutExpired(cmd=cmd, timeout=timeout)
        manage_todo("check", cwd, step_id=0)
        return 0

    rc = run_ticket_loop(_args(tmp_path, retries=2), spawn_fn=flaky_spawn)
    assert rc == 0
    assert len(calls) == 2  # timeout consumed attempt 1; the retry succeeded
    ledger = json.loads(
        (tmp_path / ".codingAgent" / "ticket_loop_ledger.json").read_text(encoding="utf-8")
    )
    assert ledger["attempts"] == {"T-001": 2}


def test_loop_ticket_spawn_timeout_exhausts_budget_and_blocks(tmp_path):
    manage_todo(
        "create",
        str(tmp_path),
        steps=[{"description": "slow", "verify": ["python -c print(1)"]}],
    )

    def timing_out_spawn(cmd, cwd, timeout):
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=timeout)

    rc = run_ticket_loop(
        _args(tmp_path, retries=1, max_blocks=1), spawn_fn=timing_out_spawn
    )
    assert rc == 1
    steps = _load_todo_json(str(tmp_path))
    assert steps[0].get("status") == "blocked"
    assert "attempt budget exhausted" in str(steps[0].get("blocked_reason", ""))


def test_planning_spawn_timeout_fails_attempt_and_retries(tmp_path):
    goal = tmp_path / "goal.md"
    goal.write_text("Ship the widget", encoding="utf-8")
    planning_calls = []

    def flaky_planning_spawn(cmd, cwd, timeout):
        prompt = cmd[cmd.index("--task") + 1]
        if "[TICKET-LOOP PLANNING]" in prompt:
            planning_calls.append(prompt)
            if len(planning_calls) == 1:
                raise subprocess.TimeoutExpired(cmd=cmd, timeout=timeout)
            manage_todo(
                "create",
                cwd,
                steps=[
                    {
                        "description": "Do A",
                        "acceptance_criteria": ["A ok"],
                        "verify": ["python -c print(1)"],
                    },
                ],
            )
            return 0
        manage_todo("check", cwd, step_id=0)
        return 0

    rc = run_ticket_loop(_args(tmp_path, goal_file=str(goal)), spawn_fn=flaky_planning_spawn)
    assert rc == 0
    assert len(planning_calls) == 2  # the timeout did not crash the driver


def test_planning_spawn_timeout_twice_aborts(tmp_path):
    goal = tmp_path / "goal.md"
    goal.write_text("Ship the widget", encoding="utf-8")
    calls = []

    def always_timeout(cmd, cwd, timeout):
        calls.append(cmd)
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=timeout)

    rc = run_ticket_loop(_args(tmp_path, goal_file=str(goal)), spawn_fn=always_timeout)
    assert rc == 1
    assert len(calls) == 2  # exactly one retry, then abort


def test_default_spawn_timeout_terminates_tree_and_reraises(tmp_path, monkeypatch):
    killed = []
    run_calls = []

    class FakePopen:
        def __init__(self, cmd, cwd=None, env=None, creationflags=0):
            # HL-1: Windows spawns in a fresh process group so the targeted
            # stop request cannot reach the driver — the stub mirrors Popen.
            self.pid = 4321
            self._timed_out = False

        def wait(self, timeout=None):
            if not self._timed_out:
                self._timed_out = True
                raise subprocess.TimeoutExpired(cmd=["fake"], timeout=timeout)
            return 0  # the reap after the kill succeeds

        def kill(self):
            killed.append(self.pid)

    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    # HL-1: a timed-out run is first *asked* to stop (the child pid gets a
    # stop signal before any kill); record nothing here — never fire a real
    # signal at the fake pid.
    monkeypatch.setattr(os, "kill", lambda pid, sig: None)

    def fake_run(cmd, **kwargs):
        run_calls.append(cmd)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(subprocess.TimeoutExpired):
        _default_spawn([sys.executable, "-c", "pass"], str(tmp_path), 0.01)

    assert killed == [4321]  # the direct child is always killed
    if os.name == "nt":
        # Windows: the whole tree is walked first via taskkill.
        assert run_calls and run_calls[0][:3] == ["taskkill", "/PID", "4321"]
        assert "/T" in run_calls[0] and "/F" in run_calls[0]
    else:
        # POSIX: deliberately no session tricks; a plain kill only.
        assert run_calls == []


# ---------------------------------------------------------------------------
# SEC23-M5: driver stdout is a redaction chokepoint
# ---------------------------------------------------------------------------


def _secret() -> str:
    # Matches the nvidia NIM provider pattern (nvapi- + 20+ chars).
    return "nvapi-AAAA1111BBBB2222CCCC3333"


def test_planning_rejection_echo_redacts_secret(tmp_path, capsys):
    """A schema rejection quoting a model-written verify command must not
    leak the secret embedded in it to terminal/CI stdout (audit M4+M5 chain:
    the artifact is written raw here so the driver really echoes it)."""
    secret = _secret()
    goal = tmp_path / "goal.md"
    goal.write_text("Ship the widget", encoding="utf-8")

    def fake_spawn(cmd, cwd, timeout):
        prompt = cmd[cmd.index("--task") + 1]
        if "[TICKET-LOOP PLANNING]" in prompt:
            ctx = os.path.join(cwd, ".codingAgent")
            os.makedirs(ctx, exist_ok=True)
            with open(os.path.join(ctx, "todo.json"), "w", encoding="utf-8") as f:
                f.write(
                    json.dumps(
                        [
                            {
                                "ticket_id": "T-001",
                                "description": "d",
                                "acceptance_criteria": ["ok"],
                                # Non-canonicalizable (&& chain) so the
                                # validator quotes the raw command back.
                                "verify": [f"curl https://x && echo {secret}"],
                            }
                        ]
                    )
                )
            return 0
        return 0

    rc = run_ticket_loop(_args(tmp_path, goal_file=str(goal)), spawn_fn=fake_spawn)
    assert rc == 1  # both planning attempts invalid -> abort
    out = capsys.readouterr().out
    assert "failed schema validation" in out
    assert secret not in out
    assert "[REDACTED]" in out


def test_blocking_reason_echo_and_disk_redaction(tmp_path, capsys):
    """The blocking echo quotes a model-written verify command and the reason
    is persisted: stdout must redact it (log chokepoint) and the artifact
    must never retain it (M4 redaction on the block path)."""
    secret = _secret()
    ctx = tmp_path / ".codingAgent"
    ctx.mkdir(parents=True, exist_ok=True)
    with open(ctx / "todo.json", "w", encoding="utf-8") as f:
        f.write(
            json.dumps(
                [
                    {
                        "ticket_id": "T-001",
                        "description": "d",
                        "acceptance_criteria": ["ok"],
                        "verify": [f"rm -rf . && echo {secret}"],
                    }
                ]
            )
        )

    rc = run_ticket_loop(_args(tmp_path), spawn_fn=lambda *a: 0)
    assert rc == 1  # blocked-step budget (max_blocks=1) reached

    out = capsys.readouterr().out
    assert "blocking" in out
    assert secret not in out
    assert "[REDACTED]" in out
    raw = (ctx / "todo.json").read_text(encoding="utf-8")
    assert secret not in raw  # blocked_reason persisted redacted
