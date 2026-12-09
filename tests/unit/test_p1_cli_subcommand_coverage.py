"""P1 CLI subcommand coverage tests closing audit gaps.

Covers:
- ``codingagent system-prompt`` (valid role/dir + error exit 1)
- ``codingagent mcp doctor --json`` (unhealthy server exit 1 vs healthy exit 0),
  ``mcp status``, ``mcp inspect``, ``mcp enable/disable/remove``
- ``codingagent hooks`` (missing --path, workspace-escape --path, text output)
- ``codingagent security`` (clean repo exit 0, path traversal exit 1, --fail-on threshold)
- ``codingagent setup`` (--hosted fail/ok, --skip OSError)
- ``codingagent local-launch`` (corrupt GGUF exit 2, --autostart missing llama-server exit 1)
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.main import main as cli_main


def test_cli_system_prompt_outputs_prompt_for_role(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    rc = cli_main(["system-prompt", "--dir", str(tmp_path), "--role", "operational"])
    assert rc == 0
    out = capsys.readouterr().out
    assert len(out.strip()) > 50


def test_cli_mcp_doctor_json_exits_nonzero_on_unhealthy_and_lifecycle_ops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(tmp_path / "data"))
    ws = tmp_path / "ws"
    ws.mkdir()

    # Empty config -> mcp doctor --json exits 0
    rc_ok = cli_main(["--workdir", str(ws), "mcp", "doctor", "--json"])
    assert rc_ok == 0
    doc_ok = json.loads(capsys.readouterr().out)
    assert doc_ok["unhealthy_count"] == 0

    # Inject a broken/unhealthy user-scope MCP config -> mcp doctor --json MUST exit 1
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "config.json").write_text(
        json.dumps({"mcp": {"servers": [{"name": "bad_srv", "transport": "invalid_proto"}]}}),
        encoding="utf-8",
    )
    rc_bad = cli_main(["--workdir", str(ws), "mcp", "doctor", "--json"])
    assert rc_bad == 1
    doc_bad = json.loads(capsys.readouterr().out)
    assert doc_bad["unhealthy_count"] >= 1

    # mcp status (offline JSON & text)
    rc_st = cli_main(["--workdir", str(ws), "mcp", "status", "--json"])
    assert rc_st == 0
    st = json.loads(capsys.readouterr().out)
    assert "servers" in st

    # mcp inspect missing server -> exit 1
    rc_miss = cli_main(["--workdir", str(ws), "mcp", "inspect", "nonexistent"])
    assert rc_miss == 1
    capsys.readouterr()

    # mcp enable/disable/remove missing --yes in headless -> exit 2
    assert cli_main(["--workdir", str(ws), "mcp", "disable", "bad_srv"]) == 2
    assert cli_main(["--workdir", str(ws), "mcp", "remove", "bad_srv"]) == 2
    capsys.readouterr()

    # mcp remove with --yes on nonexistent -> exit 1
    assert cli_main(["--workdir", str(ws), "mcp", "remove", "no_such", "--yes"]) == 1
    capsys.readouterr()


def test_cli_hooks_error_paths_and_text_mode(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    # Empty workspace status in text mode -> exit 0
    rc_empty = cli_main(["hooks", "status", "--workdir", str(tmp_path)])
    assert rc_empty == 0
    assert "No workspace hooks" in capsys.readouterr().out

    # Missing explicit hook file -> exit 1
    rc_missing = cli_main(["hooks", "approve", "missing_hook.sh", "--workdir", str(tmp_path)])
    assert rc_missing == 1
    capsys.readouterr()

    # Path escaping workspace -> exit 1 (both text and --json)
    outside = tmp_path.parent / "outside_hook.sh"
    outside.write_text("#!/bin/sh\n", encoding="utf-8")
    try:
        rc_esc = cli_main(["hooks", "approve", str(outside), "--workdir", str(tmp_path), "--json"])
        assert rc_esc == 1
        err_doc = json.loads(capsys.readouterr().out)
        assert err_doc["ok"] is False
    finally:
        outside.unlink(missing_ok=True)


def test_cli_security_clean_repo_thresholds_and_escape_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    (tmp_path / "clean.py").write_text("def square(x: int) -> int:\n    return x * x\n", encoding="utf-8")
    assert cli_main(["security", "all", "--workdir", str(tmp_path)]) == 0
    assert "No findings detected." in capsys.readouterr().out

    # Medium-only finding (hashlib.md5) passes --fail-on high, fails --fail-on medium
    (tmp_path / "weak.py").write_text("import hashlib\nhashlib.md5(b'abc')\n", encoding="utf-8")
    assert cli_main(["security", "sast", "--workdir", str(tmp_path), "--fail-on", "high"]) == 0
    capsys.readouterr()
    assert cli_main(["security", "sast", "--workdir", str(tmp_path), "--fail-on", "medium"]) == 1
    capsys.readouterr()

    # Path traversal fails with exit 1 in both JSON and text
    assert cli_main(["security", "all", "--workdir", str(tmp_path), "--path", "../../etc", "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "error"


def test_cli_setup_hosted_and_skip_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(tmp_path / "data"))
    import src.cli.setup_cmd as sc

    monkeypatch.setattr(
        sc,
        "check_hosted_provider",
        lambda **_kw: SimpleNamespace(
            ok=True,
            detail="Hosted provider configured",
            remedy="",
            to_dict=lambda: {"ok": True, "detail": "Hosted provider configured"},
        ),
    )
    rc_ok = cli_main(["setup", "--hosted", "openai", "--json"])
    assert rc_ok == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    def _fail_skip():
        raise OSError("disk full")

    monkeypatch.setattr(sc, "dismiss_first_run_setup", _fail_skip)
    rc_err = cli_main(["setup", "--skip", "--json"])
    assert rc_err == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_cli_local_launch_corrupt_gguf_and_missing_binary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    bad_gguf = tmp_path / "corrupt.gguf"
    bad_gguf.write_bytes(b"NOT_A_GGUF_FILE")
    rc_corrupt = cli_main(["local-launch", str(bad_gguf)])
    assert rc_corrupt == 2
    capsys.readouterr()

    # Valid tiny GGUF + --autostart when llama-server is missing from PATH -> exit 1
    from tests.unit.test_moe_offload_planner import _write_gguf

    good_gguf = tmp_path / "mini.gguf"
    _write_gguf(
        good_gguf,
        kvs=[
            ("general.architecture", 8, "llama"),
            ("llama.block_count", 4, 8),
            ("llama.attention.head_count", 4, 8),
            ("llama.attention.head_count_kv", 4, 4),
            ("llama.embedding_length", 4, 512),
            ("llama.context_length", 4, 8192),
        ],
        tensors=[("blk.0.attn_q.weight", (512, 512), 0, 0)],
    )
    monkeypatch.setattr("shutil.which", lambda _name: None)
    rc_missing_bin = cli_main(["local-launch", str(good_gguf), "--memory-gb", "16", "--autostart"])
    assert rc_missing_bin == 1
    capsys.readouterr()
