"""Comprehensive tests for CodingAgent Quality Engineering & Security Testing stack.

Covers:
1. Unified ``security_scan`` tool via live ``Orchestrator.execute_tool()`` (secrets +
   strict redaction, Python AST SAST, polyglot SAST, dependency hygiene, path confinement).
2. On-demand ``load_tool_group(group="security")`` unlocking in non-git & read-only workspaces.
3. Fast post-edit ``verification_node`` security gate + ``quality_report["checks"]["security"]``.
4. ``security-testing`` & ``quality-engineering`` skills and ``## Security`` lifecycle phase card.
5. ``codingagent security`` CLI subcommand (``--json``, ``--fail-on`` exit codes).
6. TUI ``/security`` slash command & ``BridgeUiServicesMixin.run_security_scan`` boundary.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict

import pytest

from src.core.context.quality_cards import PHASES, quality_card
from src.core.orchestration.graph import runtime_policy as rp
from src.core.orchestration.graph.nodes.verification_helpers import _ALLOWED_VERIFY_BINARIES
from src.core.orchestration.graph.nodes.verification_node import verification_node
from src.core.orchestration.graph.quality_phase import ordinary_phase
from src.core.orchestration.graph.quality_report import build_quality_report
from src.core.orchestration.orchestrator import Orchestrator
from src.main import main as cli_main
from src.tools._registry import build_registry
from src.tools.guardrails import _ACTIVE_ORCHESTRATOR_VAR
from src.tools.skill_tools import load_skill
from src.tools.tool_group_tools import load_tool_group


def _synthetic_provider_token() -> str:
    """Build a synthetic provider-shaped token at runtime (never a raw literal)."""
    return "sk-" + "ant-api03-" + ("A" * 36)


def _synthetic_private_key() -> str:
    return "-----BEGIN " + "RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\n-----END " + "RSA PRIVATE KEY-----\n"


def test_security_scan_tool_through_orchestrator_detects_and_redacts(tmp_path: Path):
    token = _synthetic_provider_token()
    vuln_py = tmp_path / "app.py"
    vuln_py.write_text(
        "\n".join([
            "import hashlib, os, pickle, subprocess, tempfile, yaml, requests",
            f'API_SECRET = "{token}"',
            'subprocess.run("echo hi", shell=True)',
            'eval("1+1")',
            'pickle.loads(b"data")',
            'yaml.load("a: 1")',
            'cursor.execute(f"SELECT * FROM users WHERE id = {uid}")',
            'requests.get("https://example.com", verify=False)',
            'tempfile.mktemp()',
            'tar.extractall("/tmp/out")',
            'hashlib.md5(b"pw")',
        ]) + "\n",
        encoding="utf-8",
    )
    js_file = tmp_path / "ui.ts"
    js_file.write_text(
        "el.innerHTML = userHtml;\nconst agent = { rejectUnauthorized: false };\n",
        encoding="utf-8",
    )
    go_file = tmp_path / "client.go"
    go_file.write_text(
        "cfg := &tls.Config{InsecureSkipVerify: true}\n",
        encoding="utf-8",
    )
    req_file = tmp_path / "requirements.txt"
    req_file.write_text("requests\n--extra-index-url http://insecure.example/simple\n", encoding="utf-8")
    pkg_file = tmp_path / "package.json"
    pkg_file.write_text('{"dependencies": {"left-pad": "latest"}}\n', encoding="utf-8")

    orch = Orchestrator(working_dir=str(tmp_path), allow_external_working_dir=True)
    try:
        res = orch.execute_tool({"name": "security_scan", "arguments": {"action": "all"}})
        assert res["ok"] is True
        payload = res["result"]
        assert payload["status"] == "ok"
        rules = {f["rule_id"] for f in payload["findings"]}

        assert "SEC-SECRET-002" in rules
        assert {"SEC-PY-001", "SEC-PY-002", "SEC-PY-003", "SEC-PY-004", "SEC-PY-005", "SEC-PY-006", "SEC-PY-007", "SEC-PY-008", "SEC-PY-009"}.issubset(rules)
        assert {"SEC-JS-001", "SEC-JS-004", "SEC-GO-001"}.issubset(rules)
        assert {"SEC-DEP-001", "SEC-DEP-002"}.issubset(rules)

        # Fail-closed secret redaction: raw synthetic token must NEVER appear anywhere in output
        serialized = json.dumps(res)
        assert token not in serialized

        # Workspace confinement rejects escaping path traversal
        esc = orch.execute_tool({"name": "security_scan", "arguments": {"action": "all", "path": "../../etc"}})
        assert esc["ok"] is False or esc["result"]["status"] == "error"
    finally:
        orch.close()


def test_security_scan_clean_python_code_has_zero_findings(tmp_path: Path):
    clean = tmp_path / "safe_mod.py"
    clean.write_text(
        "\n".join([
            "import hashlib, subprocess, yaml",
            'def run_safe(cursor, uid: int, raw: str) -> bytes:',
            '    subprocess.run(["echo", "ok"], shell=False, check=True)',
            '    data = yaml.safe_load(raw)',
            '    cursor.execute("SELECT id FROM users WHERE id = ?", (uid,))',
            '    return hashlib.md5(str(data).encode(), usedforsecurity=False).digest()',
        ]) + "\n",
        encoding="utf-8",
    )
    orch = Orchestrator(working_dir=str(tmp_path), allow_external_working_dir=True)
    try:
        res = orch.execute_tool({"name": "security_scan", "arguments": {"action": "all"}})
        assert res["ok"] is True
        assert res["result"]["total_findings"] == 0
    finally:
        orch.close()


def test_load_tool_group_security_unlocks_in_non_git_and_readonly_explore(tmp_path: Path, monkeypatch):
    reg = build_registry(working_dir=str(tmp_path))
    monkeypatch.setattr(rp, "_is_lsp_available", lambda _wd=None: False)

    orch = SimpleNamespace(
        tool_registry=reg,
        working_dir=str(tmp_path),  # intentionally non-git directory
        explore_mode=False,
        execute_tool=lambda _a: {"ok": True},
    )

    # load_tool_group is available even outside git repos so security group can be unlocked
    base_names = {
        s["function"]["name"]
        for s in rp.resolve_effective_tool_schemas(orch, rp.FRONTIER_RUNTIME_POLICY)
    }
    assert "load_tool_group" in base_names
    assert "security_scan" not in base_names

    tok = _ACTIVE_ORCHESTRATOR_VAR.set(orch)
    try:
        res = load_tool_group(group="security")
        assert res["status"] == "ok"
        assert res["tools"] == ["security_scan"]

        unlocked = {
            s["function"]["name"]
            for s in rp.resolve_effective_tool_schemas(orch, rp.FRONTIER_RUNTIME_POLICY)
        }
        assert "security_scan" in unlocked

        # Read-only explore_mode still permits security_scan!
        orch.explore_mode = True
        explore_names = {
            s["function"]["name"]
            for s in rp.resolve_effective_tool_schemas(orch, rp.FRONTIER_RUNTIME_POLICY)
        }
        assert "security_scan" in explore_names
    finally:
        _ACTIVE_ORCHESTRATOR_VAR.reset(tok)


def test_verification_node_security_gate_blocks_leaks_and_sinks_and_allows_test_fixtures(tmp_path: Path):
    # 1. Production file with shell=True triggers blocking security failure & deferred rollback
    prod_file = tmp_path / "runner.py"
    prod_file.write_text('import subprocess\nsubprocess.run("ls", shell=True)\n', encoding="utf-8")

    state_bad: Dict[str, Any] = {
        "working_dir": str(tmp_path),
        "modified_files": [str(prod_file)],
        "session_modified_files": [str(prod_file)],
        "last_result": {"ok": True, "tool": "write_file", "result": {"status": "ok", "path": str(prod_file)}},
        "runtime": {"policy": {"verification_mode": "targeted", "recovery_limit": 2}},
        "run": {"recoveries": 0},
        "history": [],
    }
    out_bad = asyncio.run(verification_node(state_bad, {}))
    assert out_bad["verification_passed"] is False
    assert out_bad["verification_result"]["security"]["status"] == "fail"
    assert "SEC-PY-001" in out_bad["verification_result"]["security"]["error"]
    report_bad = build_quality_report(out_bad, out_bad["verification"]["settlement"])
    assert report_bad["checks"]["security"] == "failed"
    assert report_bad["verification"] == "failed"

    # 2. Test file exercising eval() fixture does NOT false-block SAST
    test_dir = tmp_path / "tests"
    test_dir.mkdir()
    test_file = test_dir / "test_security_fixtures.py"
    test_file.write_text('def test_example():\n    assert eval("1 + 1") == 2\n', encoding="utf-8")
    state_test: Dict[str, Any] = {
        "working_dir": str(tmp_path),
        "modified_files": [str(test_file)],
        "session_modified_files": [str(test_file)],
        "last_result": {"ok": True, "tool": "write_file", "result": {"status": "ok", "path": str(test_file)}},
        "runtime": {"policy": {"verification_mode": "targeted", "recovery_limit": 2}},
        "run": {"recoveries": 0},
        "history": [],
    }
    out_test = asyncio.run(verification_node(state_test, {}))
    assert out_test["verification_result"]["security"]["status"] == "ok"

    # 3. Even a non-code or test file leaking a critical private key MUST fail verification
    key_doc = tmp_path / "notes.md"
    key_doc.write_text("Leaked:\n" + _synthetic_private_key(), encoding="utf-8")
    state_key: Dict[str, Any] = {
        "working_dir": str(tmp_path),
        "modified_files": [str(key_doc)],
        "session_modified_files": [str(key_doc)],
        "last_result": {"ok": True, "tool": "write_file", "result": {"status": "ok", "path": str(key_doc)}},
        "runtime": {"policy": {"verification_mode": "targeted", "recovery_limit": 2}},
        "run": {"recoveries": 0},
        "history": [],
    }
    out_key = asyncio.run(verification_node(state_key, {}))
    assert out_key["verification_passed"] is False
    assert out_key["verification_result"]["security"]["status"] == "fail"
    assert "SEC-SECRET-001" in out_key["verification_result"]["security"]["error"]

    # 4. External security scanner binaries are allowed in .codingagent/verify.yaml
    assert {"bandit", "semgrep", "pip-audit", "gitleaks", "trivy"}.issubset(_ALLOWED_VERIFY_BINARIES)


def test_qe_and_security_skills_and_security_phase_card(tmp_path: Path):
    sec_skill = load_skill("security-testing", workdir=tmp_path)
    assert sec_skill["status"] == "ok"
    assert "security_scan" in sec_skill["content"]
    assert "CWE-918" in sec_skill["content"]

    qe_skill = load_skill("quality-engineering", workdir=tmp_path)
    assert qe_skill["status"] == "ok"
    assert "Mutation-Testing" in qe_skill["content"]
    assert "Property-Based" in qe_skill["content"]

    assert "security" in PHASES
    assert ordinary_phase("operational", "Run a security audit on auth middleware") == "security"
    assert ordinary_phase("operational", "Check for SSRF vulnerabilities in MCP client") == "security"
    assert ordinary_phase("operational", "Write unit tests for retries") == "review"

    brief = quality_card("security", brief=True)
    full = quality_card("security", brief=False)
    assert '<engineering_phase name="security">' in brief
    assert 80 < len(brief) < len(full) < 1000


def test_cli_security_subcommand_exit_codes_and_json_redaction(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    token = _synthetic_provider_token()
    (tmp_path / "bad.py").write_text(f'TOKEN = "{token}"\n', encoding="utf-8")

    # Fails with exit 1 under default --fail-on high
    rc_fail = cli_main(["security", "all", "--workdir", str(tmp_path), "--json"])
    assert rc_fail == 1
    out_raw = capsys.readouterr().out
    assert token not in out_raw
    parsed = json.loads(out_raw)
    assert parsed["passed"] is False
    assert parsed["counts"]["critical"] >= 1

    # Passes with exit 0 when --fail-on none
    rc_none = cli_main(["security", "all", "--workdir", str(tmp_path), "--fail-on", "none"])
    assert rc_none == 0
    txt = capsys.readouterr().out
    assert "SEC-SECRET-002" in txt
    assert token not in txt


def test_tui_security_bridge_service_and_slash_help(tmp_path: Path):
    from tui.tui_src.ui._app_slash_commands_mixin import AppSlashCommandsMixin, SLASH_HELP
    from tui.tui_src.ui._bridge_ui_services import BridgeUiServicesMixin

    assert "/security" in SLASH_HELP

    (tmp_path / "danger.py").write_text('import os\nos.system("whoami")\n', encoding="utf-8")
    res = BridgeUiServicesMixin.run_security_scan(tmp_path, action="sast")
    assert res["status"] == "ok"
    assert any(f["rule_id"] == "SEC-PY-001" for f in res["findings"])

    # Exercise live _slash_security handler mounting a Rich Static report widget
    mounted: list[Any] = []

    class _FakeApp(AppSlashCommandsMixin):
        _bridge = SimpleNamespace(working_dir=str(tmp_path), _orchestrator=None)

        async def _mount_chat_widget(self, widget: Any) -> None:
            mounted.append(widget)

    asyncio.run(_FakeApp()._slash_security("sast danger.py"))
    assert len(mounted) == 1
    rendered = str(mounted[0].render())
    assert "SEC-PY-001" in rendered


def test_security_scan_diff_scopes_to_path(tmp_path: Path, monkeypatch):
    from src.core.security import static_scanner as ss

    sub_a = tmp_path / "pkg_a"
    sub_b = tmp_path / "pkg_b"
    sub_a.mkdir()
    sub_b.mkdir()
    file_a = sub_a / "a.py"
    file_b = sub_b / "b.py"
    file_a.write_text('eval("1")\n', encoding="utf-8")
    file_b.write_text('eval("2")\n', encoding="utf-8")

    monkeypatch.setattr(ss, "_git_changed_files", lambda _root: [file_a.resolve(), file_b.resolve()])
    scoped = ss.run_security_scan(workdir=tmp_path, action="diff", path="pkg_a")
    assert scoped["status"] == "ok"
    assert scoped["files_scanned"] == 1
    assert [f["file"].replace("\\", "/") for f in scoped["findings"]] == ["pkg_a/a.py"]
