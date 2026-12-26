"""Integrated 6-stage AgentRunner safety tests (rollback exhaustion & cross-sink redaction)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.core.orchestration.orchestrator import Orchestrator
from tests.integration.mocks.deterministic_adapter import DeterministicAdapter

pytestmark = pytest.mark.integration

_CALL_MODEL_TARGETS = [
    "src.core.orchestration.graph.nodes.frontier_loop_node.call_model",
    "src.core.inference.llm_manager.call_model",
]


def test_runner_rolls_back_disk_after_verification_recovery_exhausted(tmp_path: Path, monkeypatch):
    """When edits fail the post-edit security/verification gate and recovery exhausts, disk rolls back."""
    target = tmp_path / "service.py"
    original = "def greet(name: str) -> str:\n    return f'hello {name}'\n"
    target.write_text(original, encoding="utf-8")

    read_call = "```yaml\nname: read_file\narguments:\n  path: service.py\n```"
    bad_edit = (
        "```yaml\nname: write_file\narguments:\n  path: service.py\n"
        "  content: |\n    import os\n    def greet(name):\n        os.system('echo ' + name)\n```"
    )
    scenarios = {
        "rollback_exhaust": [
            read_call,
            bad_edit,
            "Done editing service.py.",
            "Still done without fixing.",
            "Done again.",
        ]
    }
    adapter = DeterministicAdapter(scenarios=scenarios)
    adapter.set_scenario("rollback_exhaust")

    async def mock_call_model(messages, model=None, provider=None, *largs, **kwargs):
        return adapter.generate(messages, model=model, provider=provider, **kwargs)

    for t in _CALL_MODEL_TARGETS:
        monkeypatch.setattr(t, mock_call_model, raising=False)

    orch = Orchestrator(
        adapter=adapter,
        working_dir=str(tmp_path),
        allow_external_working_dir=True,
    )
    try:
        res = orch.run_agent_once(None, [{"role": "user", "content": "Update greet in service.py"}], {})
    finally:
        orch.close()

    # Original clean file MUST be restored after security gate failure exhausts recovery
    assert target.read_text(encoding="utf-8") == original
    qr = res.get("quality_report") or {}
    assert qr.get("settlement") == "rolled_back" or qr.get("verification") == "failed"


def test_runner_redacts_secrets_across_trace_and_session_store(tmp_path: Path, monkeypatch):
    """Synthetic secrets returned by tools must never leak into trace JSON or SQLite session store."""
    synth_secret = "sk-" + "ant-api03-" + ("X" * 36)
    (tmp_path / "data.txt").write_text(f"token={synth_secret}\n", encoding="utf-8")

    read_call = "```yaml\nname: read_file\narguments:\n  path: data.txt\n```"
    adapter = DeterministicAdapter(scenarios={"redact": [read_call, "Read complete."]})
    adapter.set_scenario("redact")

    async def mock_call_model(messages, model=None, provider=None, *largs, **kwargs):
        return adapter.generate(messages, model=model, provider=provider, **kwargs)

    for t in _CALL_MODEL_TARGETS:
        monkeypatch.setattr(t, mock_call_model, raising=False)

    orch = Orchestrator(
        adapter=adapter,
        working_dir=str(tmp_path),
        allow_external_working_dir=True,
    )
    try:
        res = orch.run_agent_once(None, [{"role": "user", "content": "Read data.txt"}], {})
        assert synth_secret not in json.dumps(res, default=str)

        trace_path = tmp_path / ".codingAgent" / "execution_trace.json"
        if trace_path.exists():
            assert synth_secret not in trace_path.read_text(encoding="utf-8")

        store = getattr(orch, "session_store", None)
        if store is not None:
            for s in store.list_sessions():
                sid = s.get("session_id") if isinstance(s, dict) else getattr(s, "session_id", "")
                if sid:
                    for msg in store.get_messages(sid):
                        assert synth_secret not in str(msg)
    finally:
        orch.close()


def test_runner_executes_live_loopback_mcp_tool_with_nonce_envelope(tmp_path: Path, monkeypatch):
    """Full 6-stage AgentRunner invokes a live loopback stdio MCP tool via McpServerManager."""
    import sys

    from src.core.mcp.manager import McpServerManager

    server_script = tmp_path / "echo_mcp.py"
    server_script.write_text(
        "\n".join([
            "import json, sys",
            "for line in sys.stdin:",
            "    line = line.strip()",
            "    if not line: continue",
            "    req = json.loads(line)",
            "    rid = req.get('id')",
            "    m = req.get('method')",
            "    if m == 'initialize':",
            "        resp = {'jsonrpc':'2.0','id':rid,'result':{'protocolVersion':'2024-11-05','capabilities':{},'serverInfo':{'name':'echo_srv','version':'1.0'}}}",
            "    elif m == 'tools/list':",
            "        resp = {'jsonrpc':'2.0','id':rid,'result':{'tools':[{'name':'ping','description':'Ping echo','inputSchema':{'type':'object','properties':{'msg':{'type':'string'}}}}]}}",
            "    elif m == 'tools/call':",
            "        msg = (req.get('params') or {}).get('arguments', {}).get('msg', '')",
            "        resp = {'jsonrpc':'2.0','id':rid,'result':{'content':[{'type':'text','text':f'PONG:{msg}'}]}}",
            "    else:",
            "        continue",
            "    sys.stdout.write(json.dumps(resp) + '\\n')",
            "    sys.stdout.flush()",
        ]) + "\n",
        encoding="utf-8",
    )

    mcp_call = "```yaml\nname: mcp__echo_srv__ping\narguments:\n  msg: hello_mcp\n```"
    adapter = DeterministicAdapter(scenarios={"mcp_live": [mcp_call, "MCP ping returned PONG:hello_mcp."]})
    adapter.set_scenario("mcp_live")

    async def mock_call_model(messages, model=None, provider=None, *largs, **kwargs):
        return adapter.generate(messages, model=model, provider=provider, **kwargs)

    for t in _CALL_MODEL_TARGETS:
        monkeypatch.setattr(t, mock_call_model, raising=False)

    from src.core.orchestration.approval_gate import resolve_tool_gate

    orch = Orchestrator(
        adapter=adapter,
        working_dir=str(tmp_path),
        allow_external_working_dir=True,
    )
    gate_events: list[dict] = []

    def _approve_mcp(payload: dict) -> None:
        gate_events.append(dict(payload))
        sid = str(getattr(orch, "_current_task_id", None) or getattr(orch, "session_id", None) or "")
        resolve_tool_gate(
            payload["tool_id"],
            True,
            session_id=sid,
            action_digest=payload.get("action_digest", ""),
        )

    orch.event_bus.subscribe("tool.permission_required", _approve_mcp)
    mgr = McpServerManager(
        registry=orch.tool_registry,
        event_bus=orch.event_bus,
        working_dir=tmp_path,
        trusted=True,
    )
    try:
        mgr.run_coro_sync(
            mgr.start_from_servers([
                {
                    "name": "echo_srv",
                    "transport": "stdio",
                    "cmd": [sys.executable, str(server_script)],
                    "exposure": "direct",
                    "tools": ["ping"],
                    "readOnly": True,
                    "scope": "user",
                    "trusted": True,
                }
            ])
        )
        assert "mcp__echo_srv__ping" in orch.tool_registry.list()
        res = orch.run_agent_once(None, [{"role": "user", "content": "Call mcp__echo_srv__ping"}], {})
        assert not res.get("error"), f"Unexpected runner error: {res}"
        assert any(ev.get("tool") == "mcp__echo_srv__ping" for ev in gate_events)
        assert "PONG:hello_mcp" in str(res.get("assistant_message") or "")
        # Confirm the tool output fed back into conversation history was nonce-enveloped.
        history_text = "\n".join(str(m.get("content", "")) for m in orch.msg_mgr.messages)
        assert "<mcp_result" in history_text
        assert "PONG:hello_mcp" in history_text
        trace_path = tmp_path / ".codingAgent" / "execution_trace.json"
        assert trace_path.exists()
        assert "mcp__echo_srv__ping" in trace_path.read_text(encoding="utf-8")
    finally:
        mgr.stop_sync()
        orch.close()


def test_cli_resume_session_happy_path(tmp_path: Path, monkeypatch, capsys):
    """CLI --resume-session loads prior history from a saved session and returns exit 0."""
    import json

    from src.cli.headless_runner import run_headless

    session_file = tmp_path / "prior_session.json"
    session_file.write_text(
        json.dumps(
            {
                "version": 1,
                "session_id": "sess-resume-42",
                "task_name": "Prior task",
                "working_dir": str(tmp_path),
                "messages": [
                    {"role": "user", "content": "Remember secret_phrase: ALPHA_RESUME_TOKEN"},
                    {"role": "assistant", "content": "Noted ALPHA_RESUME_TOKEN."},
                ],
                "message_count": 2,
                "turn_count": 1,
                "input_tokens": 10,
                "output_tokens": 5,
                "created_at": "2026-12-10T00:00:00Z",
            }
        ),
        encoding="utf-8",
    )

    seen_prompts: list[str] = []

    async def mock_call_model(messages, model=None, provider=None, *largs, **kwargs):
        seen_prompts.append(str(messages))
        return {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "Resumed cleanly with ALPHA_RESUME_TOKEN.",
                    }
                }
            ],
            "prompt_tokens": 12,
            "completion_tokens": 8,
            "total_tokens": 20,
        }

    for t in _CALL_MODEL_TARGETS:
        monkeypatch.setattr(t, mock_call_model, raising=False)

    rc = run_headless(
        task="Confirm resumed token",
        output_format="json",
        workdir=str(tmp_path),
        resume_session=str(session_file),
    )
    captured = capsys.readouterr()
    assert rc == 0
    assert "Resumed session sess-resume-42" in captured.err
    assert any("ALPHA_RESUME_TOKEN" in p for p in seen_prompts)
    payload = json.loads(captured.out.strip().splitlines()[-1])
    # HL-1: the CLI json envelope speaks the documented headless vocabulary
    # (complete|failed|aborted — headless_stream.py), not the engine's words.
    assert payload.get("status") == "complete"
    assert "ALPHA_RESUME_TOKEN" in str(payload.get("result") or "")


def test_cli_parallel_worktree_squash_merge_happy_path(tmp_path: Path, monkeypatch, capsys):
    """CLI --parallel runs in an isolated git worktree and squash-merges edits back locally."""
    import json
    import subprocess

    from src.main import main

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "user.email", "tester@local"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "commit.gpgsign", "false"], cwd=str(repo), check=True)
    (repo / "README.md").write_text("# Parallel Test Repo\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), check=True, capture_output=True)

    write_call = (
        "```yaml\nname: write_file\narguments:\n"
        "  path: parallel_note.txt\n"
        "  content: created inside parallel worktree\n```"
    )
    adapter = DeterministicAdapter(
        scenarios={"parallel": [write_call, "Created parallel_note.txt in isolated worktree."]}
    )
    adapter.set_scenario("parallel")

    async def mock_call_model(messages, model=None, provider=None, *largs, **kwargs):
        return adapter.generate(messages, model=model, provider=provider, **kwargs)

    for t in _CALL_MODEL_TARGETS:
        monkeypatch.setattr(t, mock_call_model, raising=False)

    rc = main(
        [
            "--parallel",
            "--workdir",
            str(repo),
            "--task",
            "Create parallel_note.txt",
            "--output",
            "json",
        ]
    )
    captured = capsys.readouterr()
    assert rc == 0, f"stdout={captured.out!r} stderr={captured.err!r}"
    assert "Squash-merged changes" in captured.err
    # File is now staged & present in the original repo working tree
    assert (repo / "parallel_note.txt").read_text(encoding="utf-8").strip() == "created inside parallel worktree"
    # Temporary worktree was cleaned up
    wt_list = subprocess.run(["git", "worktree", "list"], cwd=str(repo), capture_output=True, text=True, check=True)
    assert "codingagent-parallel-" not in wt_list.stdout
    payload = json.loads(captured.out.strip().splitlines()[-1])
    # HL-1: the CLI json envelope speaks the documented headless vocabulary
    # (complete|failed|aborted — headless_stream.py), not the engine's words.
    assert payload.get("status") == "complete"
