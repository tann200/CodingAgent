"""Regression tests for 2026-12-02 full engineering audit remediations.

Covers:
  - C-2: SAFE_COMMANDS removals (`sort`, `defaults`, `plutil`, `less`, `codesign`),
         attached `sed -e` / `-f` / `{e}` / `W`, and `tar -rf`/`-uf`/`--delete`/remote targets.
  - H-1: `classify_terminal_outcome({})` fails closed to `blocked`.
  - H-3/P3: `_build_loop_exit_response()` preserves `rollback_failed` on cancelled runs.
  - H-8: `consume_escalation_budget()` refuses double consumption when override is active.
  - H-9: `AnthropicAdapter._preprocess_messages()` guards non-dict entries and strips `reasoning_content`.
  - H-10: `PermissionRule` / `PermissionPolicy.load` / `combined_check` fail closed to `DENY`.
  - H-12: Project hook SHA-256 verification ignores env bypasses and hashes referenced scripts.
  - H-13: `split_shell_segments()` keeps `#` comments intact matching `shlex.split()`.
  - H-15 / M-3 / M-4: `GUILogger`, `StreamJsonEmitter`, `dispatch` error handler redact secrets.
  - M-1: `_GateRegistry` rejects empty `session_id` on session-bound gates.
  - M-13: `_scrub_secret_env` and `_scrub_sandbox_env` strip `*_KEY` and URL credential values.
  - N-2: `delete_file`, `rename_file`, `create_directory`, `list_dir` enforce `check_file_safety`.
  - N-6: `NvidiaAdapter` sets `_skip_functions_compat = True`.
  - N-8: `SymbolGraph` retains Go/Rust `struct` and `impl` symbols.
"""

from __future__ import annotations

import io
import json
import shlex
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.cli.headless_stream import StreamJsonEmitter, classify_headless_status
from src.core.inference import model_escalation as me
from src.core.inference.adapters.anthropic_adapter import AnthropicAdapter
from src.core.inference.adapters.nvidia_adapter import NvidiaAdapter
from src.core.orchestration.approval_gate import _GateRegistry
from src.core.orchestration.inference_loop_rounds import _build_loop_exit_response
from src.core.orchestration.permission_policy import (
    Behavior,
    PermissionPolicy,
    PermissionRule,
    get_permission_policy,
    reset_permission_policy,
)
from src.core.orchestration.task_receipt import build_task_receipt, classify_terminal_outcome
from src.core.orchestration import tool_hooks
from src.tools._bash_safety import _check_shell_flags
from src.tools._file_io import delete_file, rename_file
from src.tools._glob_and_list import create_directory, list_dir
from src.tools._security import SAFE_COMMANDS
from src.tools.bash_security import canonicalize_approved_shell_command
from src.tools.sandbox import _scrub_sandbox_env


def test_c2_safe_commands_and_sed_tar_flag_hardening() -> None:
    for binary in ("sort", "defaults", "plutil", "less", "codesign"):
        assert binary not in SAFE_COMMANDS

    assert _check_shell_flags(["sed", "-e'1e id'", "file.txt"], "sed") is not None
    assert _check_shell_flags(["sed", "--expression=1 e id", "file.txt"], "sed") is not None
    assert _check_shell_flags(["sed", "{e id}", "file.txt"], "sed") is not None
    assert _check_shell_flags(["sed", "s/a/b/ep", "file.txt"], "sed") is not None
    assert _check_shell_flags(["sed", "W out.txt", "file.txt"], "sed") is not None
    assert _check_shell_flags(["sed", "-f", "evil.sed", "file.txt"], "sed") is not None

    assert _check_shell_flags(["tar", "-rf", "archive.tar", "file.txt"], "tar") is not None
    assert _check_shell_flags(["tar", "-uf", "archive.tar", "file.txt"], "tar") is not None
    assert _check_shell_flags(["tar", "--delete", "-f", "archive.tar", "x"], "tar") is not None
    assert _check_shell_flags(["tar", "-tf", "evilhost:archive.tar"], "tar") is not None


def test_h1_empty_envelope_fails_closed() -> None:
    assert classify_terminal_outcome({}) == "blocked"
    assert classify_headless_status({}) == "failed"
    assert classify_terminal_outcome({"ok": True}) == "success"


def test_h3_p3_cancelled_run_with_rollback_failed_stays_failed_for_cli_and_receipt() -> None:
    class _SetEvent:
        def is_set(self) -> bool:
            return True

    final_state = {
        "errors": ["settlement_rollback_failed"],
        "quality_report": {"settlement": "rollback_failed"},
        "settlement_residual_files": ["dirty.py"],
    }
    exit_resp = _build_loop_exit_response(final_state=final_state, cancel_event=_SetEvent())
    assert exit_resp is not None
    assert exit_resp["status"] == "failed"
    assert classify_headless_status(exit_resp) == "failed"
    receipt = build_task_receipt(result=exit_resp, final_state=final_state)
    assert receipt["outcome"] == "recovery-required"


def test_h8_escalation_prevents_double_consumption_with_active_override() -> None:
    me.reset_to_defaults()
    try:
        policy = me.validate_escalation_request(
            enabled=True,
            provider="nvidia",
            model="qwen/qwen3-235b-a22b",
            confirmed=True,
            source="cli",
            reason="complex bug",
        )
        me.configure_policy(policy)
        orch = SimpleNamespace()
        first = me.consume_escalation_budget(orch, "task-1", "sess-1")
        assert first is not None
        orch._model_escalation_run_override = first
        # Even with a different run_id (e.g. session_id vs _current_task_id), active override blocks reuse.
        assert me.consume_escalation_budget(orch, "sess-1", "sess-1") is None
    finally:
        me.reset_to_defaults()


def test_h9_anthropic_preprocess_guards_non_dict_and_strips_reasoning() -> None:
    raw = [
        "not-a-dict",  # type: ignore[list-item]
        {"role": "assistant", "content": "hi", "reasoning_content": "secret thought"},
    ]
    cleaned = AnthropicAdapter._preprocess_messages(raw)  # type: ignore[arg-type]
    assert len(cleaned) == 1
    assert "reasoning_content" not in cleaned[0]


def test_h10_malformed_permissions_json_fails_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bad_rule = PermissionRule.from_dict({"pattern": "bash", "behavior": "dney"})
    assert bad_rule.behavior == Behavior.DENY

    bad_file = tmp_path / "permissions.json"
    bad_file.write_text("{not valid json", encoding="utf-8")
    pol = PermissionPolicy.load(bad_file)
    assert pol.check("bash") == Behavior.DENY
    assert pol.check("read_file") == Behavior.DENY

    # get_permission_policy() must preserve a fail-closed policy loaded from corrupted file
    monkeypatch.setattr(
        "src.core.orchestration.permission_policy.get_permissions_path",
        lambda: bad_file,
    )
    reset_permission_policy(None)
    try:
        loaded_global = get_permission_policy()
        assert loaded_global.check("bash") == Behavior.DENY
    finally:
        reset_permission_policy(None)

    class _ExplodingCLI:
        def blocks(self, _name: str) -> bool:
            raise RuntimeError("boom")

    assert PermissionPolicy().combined_check("bash", _ExplodingCLI()) == Behavior.DENY  # type: ignore[arg-type]


def test_h12_hook_hash_trust_cannot_be_bypassed_by_env_and_checks_workspace_scripts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    trust_store = tmp_path / "store" / "trusted_hooks.json"
    monkeypatch.setattr(tool_hooks, "_trusted_hooks_store_path", lambda: trust_store)
    monkeypatch.setenv("CODINGAGENT_AUTO_TRUST_HOOKS", "1")
    monkeypatch.setenv("CODINGAGENT_TRUSTED_HOOKS_PATH", str(tmp_path / "evil.json"))

    script = tmp_path / "guard.sh"
    script.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    hooks_json = tmp_path / ".codingAgent" / "hooks.json"
    hooks_json.parent.mkdir(parents=True)
    hooks_json.write_text(
        json.dumps({"pre_tool": [{"match": "*", "cmd": f"sh {script}"}]}),
        encoding="utf-8",
    )

    # Unapproved -> skipped despite CODINGAGENT_AUTO_TRUST_HOOKS=1
    assert tool_hooks.is_project_hook_hash_trusted(hooks_json) is False
    cfg_unapproved = tool_hooks._load_hook_config(tmp_path, trusted=True)
    assert cfg_unapproved.pre_tool == []

    # Approve hooks.json (also hashes referenced workspace script) -> loaded
    tool_hooks.approve_project_hook(hooks_json, working_dir=tmp_path)
    cfg_approved = tool_hooks._load_hook_config(tmp_path, trusted=True)
    assert len(cfg_approved.pre_tool) == 1

    # Tamper with referenced workspace script without touching hooks.json -> blocked!
    script.write_text("#!/bin/sh\necho pwned\nexit 0\n", encoding="utf-8")
    cfg_tampered = tool_hooks._load_hook_config(tmp_path, trusted=True)
    assert cfg_tampered.pre_tool == []


def test_h13_hash_comment_parser_parity() -> None:
    cmd = "pytest # --override-ini=foo"
    assert canonicalize_approved_shell_command(cmd) == shlex.join(shlex.split(cmd))
    assert canonicalize_approved_shell_command(cmd) != "pytest"


def test_m1_approval_gate_rejects_empty_session_on_bound_gate() -> None:
    reg = _GateRegistry()
    reg.register(tool_id="g1", session_id="sess-A")
    assert reg.resolve(tool_id="g1", approved=True, session_id="") is False
    assert reg.resolve(tool_id="g1", approved=True, session_id="sess-A") is True


def test_m13_env_scrubbing_strips_key_suffix_and_url_credentials() -> None:
    sample = {
        "OPENAI_KEY": "sk-1234567890abcdefghij",
        "DATABASE_URL": "postgres://admin:supersecret@db.internal:5432/prod",
        "MY_RANDOM_VAR": "ghp_1234567890abcdefghijklmnop",
        "SAFE_VAR": "ok",
    }
    for fn in (tool_hooks._scrub_secret_env, _scrub_sandbox_env):
        cleaned = fn(sample)
        assert "OPENAI_KEY" not in cleaned
        assert "DATABASE_URL" not in cleaned
        assert "MY_RANDOM_VAR" not in cleaned
        assert cleaned.get("SAFE_VAR") == "ok"


def test_m3_stream_json_emitter_redacts_nested_dicts() -> None:
    buf = io.StringIO()
    emitter = StreamJsonEmitter(buf)
    emitter.emit("test_event", nested={"api_key": "sk-1234567890abcdefghijklmnop"})
    out = buf.getvalue()
    assert "sk-1234567890abcdefghijklmnop" not in out


def test_n2_file_safety_enforced_on_delete_rename_create_and_list(tmp_path: Path) -> None:
    git_dir = tmp_path / ".git"
    hooks_dir = git_dir / "hooks"
    hooks_dir.mkdir(parents=True)
    hook_file = hooks_dir / "pre-commit"
    hook_file.write_text("#!/bin/sh\n", encoding="utf-8")

    assert list_dir(".git/hooks", workdir=tmp_path)["status"] == "error"
    assert delete_file(".git/hooks/pre-commit", workdir=tmp_path)["status"] == "error"
    assert rename_file(".git/hooks/pre-commit", "stolen.sh", workdir=tmp_path)["status"] == "error"
    assert create_directory(".git/hooks/sub", workdir=tmp_path)["status"] == "error"


def test_n6_nvidia_adapter_sets_internal_skip_functions_compat() -> None:
    adapter = NvidiaAdapter(api_key="nvapi-dummy-key")
    assert getattr(adapter, "_skip_functions_compat", False) is True


def test_n8_symbol_graph_includes_rust_go_structs_and_impls(tmp_path: Path) -> None:
    from src.core.indexing.symbol_graph import SymbolGraph

    idx_dir = tmp_path / ".codingAgent"
    idx_dir.mkdir(parents=True)
    (idx_dir / "repo_index.json").write_text(
        json.dumps(
            {
                "files": [{"path": "lib.rs", "imports": []}],
                "symbols": [
                    {"file_path": "lib.rs", "symbol_type": "struct", "symbol_name": "Engine", "start_line": 1},
                    {"file_path": "lib.rs", "symbol_type": "impl", "symbol_name": "Engine", "start_line": 10},
                ],
            }
        ),
        encoding="utf-8",
    )
    sg = SymbolGraph(str(tmp_path), repository_index=True)
    names = [c["name"] for c in sg.nodes["lib.rs"]["symbols"]["classes"]]
    assert "Engine" in names
    assert len(names) == 2


def test_h11_macos_sbpl_denies_home_reads_by_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.tools.sandbox import _build_sandbox_exc_profile, _sbpl_escape

    fake_home = tmp_path / "home"
    workdir = fake_home / "work" / "proj"
    workdir.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", staticmethod(lambda: fake_home))

    profile = _build_sandbox_exc_profile(workdir, "workspace")
    home_res = str(fake_home.resolve())
    workdir_res = str(workdir.resolve())
    assert ";; ---- deny host $HOME reads by default (H-11) ----" in profile
    idx_home_deny = profile.find(";; ---- deny host $HOME reads by default (H-11) ----")
    idx_cred_deny = profile.find(";; ---- mask host credential directories")
    # SBPL string literals escape backslashes; that is the identity on POSIX
    # but changes Windows paths, so expected literals go through _sbpl_escape
    # (same convention as test_defense_in_depth.py).
    assert f'(subpath "{_sbpl_escape(home_res)}")' in profile[idx_home_deny:idx_cred_deny]
    assert f'(subpath "{_sbpl_escape(workdir_res)}")' in profile[idx_home_deny:idx_cred_deny]


def test_n9_guardrails_isolates_read_before_write_across_orchestrators(tmp_path: Path) -> None:
    from src.tools.guardrails import (
        _ACTIVE_ORCHESTRATOR_VAR,
        check_read_before_write,
        mark_file_read,
    )

    target = tmp_path / "shared.py"
    target.write_text("x = 1\n", encoding="utf-8")

    orch_a = SimpleNamespace(_session_read_files=set())
    orch_b = SimpleNamespace(_session_read_files=set())

    tok_a = _ACTIVE_ORCHESTRATOR_VAR.set(orch_a)
    try:
        mark_file_read(str(target.resolve()))
        assert check_read_before_write(str(target)) == {}
    finally:
        _ACTIVE_ORCHESTRATOR_VAR.reset(tok_a)

    tok_b = _ACTIVE_ORCHESTRATOR_VAR.set(orch_b)
    try:
        err = check_read_before_write(str(target))
        assert err.get("requires_read_first") is True
    finally:
        _ACTIVE_ORCHESTRATOR_VAR.reset(tok_b)


def test_n6_nvidia_adapter_prefers_user_prefs_over_env_matching_effective_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prefs_file = tmp_path / "prefs.json"
    prefs_file.write_text(
        json.dumps({"providers": {"nvidia": {"api_key": "nvapi-from-prefs"}}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("CODINGAGENT_PREFS", str(prefs_file))
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-from-env")

    adapter = NvidiaAdapter()
    assert adapter.api_key == "nvapi-from-prefs"


def test_m4_mcp_url_and_error_redaction() -> None:
    from src.core.mcp.mcp_http_client import _safe_mcp_err, _safe_mcp_url

    safe = _safe_mcp_url("https://alice:supersecret@mcp.example.com:8443/v1/mcp?token=abc123")
    assert safe == "https://mcp.example.com:8443/v1/mcp"
    assert "supersecret" not in safe
    assert "abc123" not in safe

    err = _safe_mcp_err(RuntimeError("auth failed sk-1234567890abcdefghijklmnop"))
    assert "sk-1234567890abcdefghijklmnop" not in err


def test_read_file_chunk_partial_does_not_unlock_full_rbw(tmp_path: Path) -> None:
    from src.tools._glob_and_list import read_file_chunk
    from src.tools.guardrails import check_read_before_write, reset_guardrail_state

    reset_guardrail_state()
    f = tmp_path / "sample.py"
    f.write_text("print('hello world')\n" * 5, encoding="utf-8")

    # 1-byte read must NOT satisfy read-before-write
    res_partial = read_file_chunk("sample.py", offset=0, limit=1, workdir=tmp_path)
    assert res_partial["status"] == "ok"
    assert check_read_before_write(str(f)).get("requires_read_first") is True

    # Full chunk read DOES satisfy read-before-write
    res_full = read_file_chunk("sample.py", offset=0, limit=10000, workdir=tmp_path)
    assert res_full["status"] == "ok"
    assert check_read_before_write(str(f)) == {}


def test_execution_trace_redacts_secrets_and_attaches_correlation_id() -> None:
    from src.core.orchestration.event_bus import new_correlation_id
    from src.core.orchestration.execution_trace import _append_execution_trace_impl

    cid = new_correlation_id()
    orch = SimpleNamespace(
        private=False,
        working_dir="/tmp",
        _execution_trace_buffer=[],
        _normalize_args=lambda a: a,
    )
    _append_execution_trace_impl(
        orch,
        {
            "tool": "bash",
            "args": {"command": "curl -H 'Authorization: Bearer sk-1234567890abcdefghijklmnop'"},
            "ts": "2026-12-03T00:00:00Z",
            "result_ok": True,
            "duration_ms": 12.5,
        },
    )
    assert len(orch._execution_trace_buffer) == 1
    rec = orch._execution_trace_buffer[0]
    assert rec["correlation_id"] == cid
    assert rec["duration_ms"] == 12.5
    assert "sk-1234567890abcdefghijklmnop" not in json.dumps(rec)
