"""Focused unit coverage for lower-coverage core modules identified in the test audit.

Covers:
- ``src/core/memory/jsonl_io.py`` (redacted export, corrupt-line resilient import, all 4 record types)
- ``src/core/inference/runtime_profile.py`` (``merge_profiles``, ``get_runtime_profile``, ``preview_runtime``)
- ``src/tools/lint_dispatch.py`` (``quick_lint`` across .py/.js/.ts/.go/.rs/unknown + error parsing)
- ``src/tools/repo_read_tools.py`` (``repo_overview``, ``find_files`` traversal block, ``find_symbol`` AST fallback)
- ``src/core/orchestration/rollback_manager.py`` (snapshot lifecycle, corrupt JSON, private mode)
- ``src/tools/lsp_tools.py`` (unified ``lsp`` validation, explore/plan guards, unavailable fallback)
- ``src/tools/verification_tools.py`` (workdir guards, missing pytest skip, ``syntax_check``)
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from src.core.inference.runtime_profile import (
    get_runtime_profile,
    merge_profiles,
    preview_runtime,
)
from src.core.memory.jsonl_io import export_session_jsonl, import_session_jsonl
from src.core.memory.session_store import SessionStore
from src.tools import lint_dispatch, repo_read_tools


def test_jsonl_io_redacts_secrets_and_imports_resiliently(tmp_path: Path):
    synth = "sk-" + "ant-api03-" + ("M" * 36)
    store = SessionStore(str(tmp_path))
    try:
        store.add_message("s_orig", "user", f"Secret token: {synth}")
        store.add_tool_call("s_orig", "read_file", {"path": "a.py"}, {"content": synth}, True)
        store.add_decision("s_orig", f"Use key {synth}", "rationale")
        store.add_error("s_orig", "RuntimeError", f"Boom {synth}", "ctx")

        out_path = tmp_path / "export" / "session.jsonl"
        written = export_session_jsonl(store, "s_orig", out_path)
        assert written == 4
        raw = out_path.read_text(encoding="utf-8")
        assert synth not in raw

        # Append blank line, malformed JSON, and non-dict JSON -> importer skips cleanly
        out_path.write_text(raw + "\n{not valid json\n[1, 2, 3]\n", encoding="utf-8")
        imported_sid = import_session_jsonl(store, out_path, session_id="s_imp")
        assert imported_sid == "s_imp"
        assert len(store.get_messages("s_imp")) == 1
        assert len(store.get_tool_calls("s_imp")) == 1
        assert len(store.get_decisions("s_imp")) == 1
        assert len(store.get_errors("s_imp")) == 1
    finally:
        store.close()


def test_runtime_profile_merge_preview_and_vram_helpers():
    prof_small = get_runtime_profile("qwen3.5-9b", hardware_name="auto")
    assert prof_small.safe_context_tokens > 0
    assert prof_small.tool_limit > 0
    assert prof_small.max_turns > 0
    assert prof_small.compute_vram_usage(4096) > 0
    assert isinstance(prof_small.will_fit_in_vram(4096), bool)
    assert isinstance(prof_small.is_cloud, bool)
    assert isinstance(prof_small.is_small_model, bool)

    prev_small = preview_runtime("qwen3.5-9b", vram_gb=16.0, quant="q4")
    assert prev_small["model"] == "qwen3.5-9b"
    assert prev_small["safe_context_tokens"] > 0
    assert prev_small["will_fit"] is True

    prev_fallback = preview_runtime("custom-unknown-model", vram_gb=0.0)
    assert prev_fallback["vram_gb"] == 0.0
    assert prev_fallback["will_fit"] is False

    # Direct merge_profiles check with cloud hardware (vram_gb == 0)
    from src.core.inference.hardware_capability_profile import HardwareProfile
    from src.core.inference.model_capability_profile import get_model_profile

    merged = merge_profiles(
        get_model_profile("claude-sonnet-4-6", 200000),
        HardwareProfile(name="cloud", vram_gb=0, ram_gb=0, cpu_cores=0),
    )
    assert merged.is_cloud is True
    assert merged.is_small_model is False


def test_lint_dispatch_python_and_polyglot_error_paths(tmp_path: Path, monkeypatch):
    good_py = tmp_path / "ok.py"
    good_py.write_text("x = 1\n", encoding="utf-8")
    assert lint_dispatch.quick_lint(str(good_py), tmp_path) == {"lint_errors": []}

    bad_py = tmp_path / "bad.py"
    bad_py.write_text("def broken(:\n", encoding="utf-8")
    res_bad = lint_dispatch.quick_lint(str(bad_py), tmp_path)
    assert res_bad is not None and len(res_bad["lint_errors"]) == 1

    # Unknown extension returns None
    txt = tmp_path / "note.txt"
    txt.write_text("hi\n", encoding="utf-8")
    assert lint_dispatch.quick_lint(str(txt), tmp_path) is None

    # Mocked polyglot commands for .js, .ts, .go, .rs
    js = tmp_path / "a.js"
    js.write_text("const x = ;\n", encoding="utf-8")
    ts = tmp_path / "app.ts"
    ts.write_text("const x: number = 'a';\n", encoding="utf-8")
    go = tmp_path / "main.go"
    go.write_text("package main\n", encoding="utf-8")
    rs = tmp_path / "main.rs"
    rs.write_text("fn main() {}\n", encoding="utf-8")

    def _fake_cmd(cmd, cwd, timeout):
        if cmd[0] == "node":
            return subprocess.CompletedProcess(cmd, 1, "", f"{cmd[-1]}:2\nSyntaxError: Unexpected token\n")
        if cmd[0] == "npx":
            return subprocess.CompletedProcess(cmd, 1, f"{cmd[-1]}(3,5): error TS2322: Type mismatch\n", "")
        if cmd[0] == "go":
            return subprocess.CompletedProcess(cmd, 1, "", f"{go}:4:2: unreachable code\n")
        if cmd[0] == "rustc":
            return subprocess.CompletedProcess(cmd, 1, "", f"error[E0425]: cannot find value\n  --> {rs}:5:1\n")
        raise FileNotFoundError(cmd[0])

    monkeypatch.setattr(lint_dispatch, "_run_lint_cmd", _fake_cmd)

    r_js = lint_dispatch.quick_lint(str(js), tmp_path)
    assert r_js is not None and len(r_js["lint_errors"]) >= 1

    r_ts = lint_dispatch.quick_lint(str(ts), tmp_path)
    assert r_ts is not None and len(r_ts["lint_errors"]) >= 1

    r_go = lint_dispatch.quick_lint(str(go), tmp_path)
    assert r_go is not None and len(r_go["lint_errors"]) >= 1

    r_rs = lint_dispatch.quick_lint(str(rs), tmp_path)
    assert r_rs is not None and len(r_rs["lint_errors"]) >= 1


def test_repo_read_tools_overview_find_files_and_ast_symbol_fallback(tmp_path: Path):
    (tmp_path / "pyproject.toml").write_text("[project]\nname='demo'\n", encoding="utf-8")
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "mod.py").write_text("class Widget:\n    pass\n\ndef make_widget():\n    return Widget()\n", encoding="utf-8")

    ov = repo_read_tools.repo_overview(str(tmp_path))
    assert ov["ok"] is True
    assert "pyproject.toml" in ov["manifests"]
    assert any("mod.py" in e["path"] for e in ov["entries"])
    assert repo_read_tools.repo_overview(str(tmp_path / "missing"))["ok"] is False

    ff = repo_read_tools.find_files("*.py", str(tmp_path))
    assert ff["status"] == "ok" and "pkg/mod.py" in ff["files"]
    assert repo_read_tools.find_files("../*.py", str(tmp_path))["status"] == "error"

    sym = repo_read_tools.find_symbol("Widget", str(tmp_path))
    assert sym["status"] == "ok"
    assert sym["source"] == "ast_fallback"
    assert any(r["symbol_name"] == "Widget" and r["file_path"] == "pkg/mod.py" for r in sym["results"])


def test_rollback_manager_lifecycle_corrupted_json_and_private_mode(tmp_path: Path):
    from src.core.orchestration.rollback_manager import RollbackManager

    target = tmp_path / "hello.py"
    target.write_text("x = 1\n", encoding="utf-8")

    mgr = RollbackManager(str(tmp_path))
    snap_id = mgr.snapshot_files(["hello.py"])
    assert snap_id

    snaps = mgr.list_snapshots()
    assert any(s.get("snapshot_id") == snap_id or s.get("id") == snap_id for s in snaps)

    target.write_text("x = 999\n", encoding="utf-8")
    rb = mgr.rollback(snap_id)
    assert rb.get("ok") is True
    assert target.read_text(encoding="utf-8") == "x = 1\n"

    # Missing snapshot fails cleanly
    missing = mgr.rollback("snap_does_not_exist_000")
    assert missing.get("ok") is False

    # Corrupted snapshot file on disk does not crash list_snapshots
    (mgr.snapshot_dir / "corrupt_snap.json").write_text("{not valid json", encoding="utf-8")
    snaps_after_corrupt = mgr.list_snapshots()
    assert isinstance(snaps_after_corrupt, list)

    # Delete existing vs non-existent snapshot
    assert mgr.delete_snapshot(snap_id) is True
    assert mgr.delete_snapshot("snap_does_not_exist_000") is False

    # Private mode must not create snapshot directory on disk
    priv_dir = tmp_path / "private_ws"
    priv_dir.mkdir()
    priv_mgr = RollbackManager(str(priv_dir), private=True)
    assert not priv_mgr.snapshot_dir.exists()


@pytest.mark.asyncio
async def test_lsp_tool_validation_mode_guards_and_unavailable_degradation(tmp_path: Path, monkeypatch):
    from types import SimpleNamespace

    from src.tools import lsp_tools
    from src.tools.guardrails import _ACTIVE_ORCHESTRATOR_VAR

    sample = tmp_path / "mod.py"
    sample.write_text("def foo():\n    return 1\n", encoding="utf-8")

    # Unknown action
    res_bad = await lsp_tools.lsp("bogus", "mod.py", working_dir=str(tmp_path))  # type: ignore[arg-type]
    assert res_bad["ok"] is False and "Unknown lsp action" in res_bad["error"]

    # Missing coordinates for definition/references/hover
    for act in ("definition", "references", "hover"):
        r = await lsp_tools.lsp(act, "mod.py", working_dir=str(tmp_path))  # type: ignore[arg-type]
        assert r["ok"] is False and "requires integer 'line' and 'col'" in r["error"]

    # FU23-H1: rename is no longer reachable through the read-only dispatcher;
    # it fails closed with a redirect to the dedicated lsp_rename tool.
    r_ren = await lsp_tools.lsp("rename", "mod.py", line=0, col=4)  # type: ignore[arg-type]
    assert r_ren["ok"] is False and "lsp_rename" in r_ren["error"]

    # Explore-mode and plan-mode fail-closed guards on lsp_rename itself
    tok = _ACTIVE_ORCHESTRATOR_VAR.set(SimpleNamespace(explore_mode=True, plan_mode=None))
    try:
        r_exp = await lsp_tools.lsp_rename("mod.py", 0, 4, "bar", working_dir=str(tmp_path))
        assert r_exp["ok"] is False and "explore mode" in r_exp["error"]
    finally:
        _ACTIVE_ORCHESTRATOR_VAR.reset(tok)

    tok2 = _ACTIVE_ORCHESTRATOR_VAR.set(SimpleNamespace(explore_mode=False, plan_mode=SimpleNamespace(enabled=True)))
    try:
        r_plan = await lsp_tools.lsp_rename("mod.py", 0, 4, "bar", working_dir=str(tmp_path))
        assert r_plan["ok"] is False and "plan mode" in r_plan["error"]
    finally:
        _ACTIVE_ORCHESTRATOR_VAR.reset(tok2)

    # Missing/invalid rename arguments are rejected before any query runs
    r_empty = await lsp_tools.lsp_rename("mod.py", 0, 4, "   ", working_dir=str(tmp_path))
    assert r_empty["ok"] is False and "new_name" in r_empty["error"]
    r_coords = await lsp_tools.lsp_rename("mod.py", "0", 4, "bar", working_dir=str(tmp_path))  # type: ignore[arg-type]
    assert r_coords["ok"] is False and "integer" in r_coords["error"]

    # Path escape rejected
    r_esc = await lsp_tools.lsp("diagnostics", "../../etc/passwd", working_dir=str(tmp_path))
    assert r_esc["ok"] is False

    # Graceful degradation when no LSP server is available
    async def _no_server(*_a, **_kw):
        return None

    monkeypatch.setattr(lsp_tools, "_query", _no_server)
    r_diag = await lsp_tools.lsp("diagnostics", "mod.py", working_dir=str(tmp_path))
    assert r_diag["ok"] is True and "LSP unavailable" in r_diag["output"]
    r_sym = await lsp_tools.lsp("symbols", "mod.py", working_dir=str(tmp_path))
    assert r_sym["ok"] is True and "LSP unavailable" in r_sym["output"]


def test_verification_tools_workdir_guards_missing_pytest_and_syntax_check(tmp_path: Path, monkeypatch):
    from src.tools import verification_tools

    # Relative path and blocked system dir rejected
    with pytest.raises(ValueError):
        verification_tools._safe_resolve_workdir("relative/path")
    with pytest.raises(ValueError):
        verification_tools._safe_resolve_workdir("/etc")

    # run_tests returns skipped when pytest is unavailable
    monkeypatch.setattr(verification_tools, "_resolve_pytest_command_and_env", lambda _wd: (None, {}))
    skipped = verification_tools.run_tests(str(tmp_path))
    assert skipped["status"] == "skipped"

    # syntax_check catches broken Python and passes valid Python
    good = tmp_path / "good.py"
    good.write_text("def ok():\n    return 42\n", encoding="utf-8")
    res_ok = verification_tools.syntax_check(str(tmp_path))
    assert res_ok["status"] == "ok" and res_ok["checked_files"] >= 1

    bad = tmp_path / "bad.py"
    bad.write_text("def broken(:\n    pass\n", encoding="utf-8")
    res_bad = verification_tools.syntax_check(str(tmp_path))
    assert res_bad["status"] == "fail" and res_bad["error_count"] >= 1

