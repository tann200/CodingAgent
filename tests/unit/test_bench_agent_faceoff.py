"""Unit tests for the schema-3 faceoff bench forensics helpers.

Named regression tests for scripts/bench_agent_faceoff.py forensics:
- `_oc_db_forensics` reads the v1 `session` table (what `opencode run` CLI
  writes), extracts per-call tokens from assistant message data JSON, and
  falls back to v2 `session_v2` (desktop app) with typed count columns.
  It honors the creation-time window, the case-insensitive directory
  fallback, and never raises on a missing or corrupt database.
- `_parse_ca_result_envelope` extracts CodingAgent's headless JSON result
  line (TG-16 usage envelope) from captured stdout.

The 2026-12-25 schema-3 re-run exposed the v1/v2 split: the first capture
implementation queried `session_v2` only and recorded `session: None` for
every CLI bench run while the data sat in the legacy `session` table.

Schema-4 (2026-12-25 gemma re-run tooling) adds named regression tests for:
- `_run_process_tree`: file redirection + tree-aware timeout kills (the
  5.4 h pipe-EOF hang: the timeout killed only the direct child while an
  orphaned process held the inherited pipe write ends open).
- `_oc_minimal_config` / `_oc_bench_home` / `_oc_bench_env`: fake-home
  isolation (OPENCODE_CONFIG_DIR merges with the global config, so the
  minimal config must live in a home the global config cannot reach).
- `_dump_results`: atomic per-cell results persistence.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
from pathlib import Path

import pytest

import scripts.bench_agent_faceoff as bench

_START_MS = 1_000_000_000_000
_WS = Path("C:/bench/ws")


def _build_v1(db: Path, *, directory: str = "C:/bench/ws", tc: int | None = None) -> None:
    con = sqlite3.connect(db)
    cur = con.cursor()
    cur.execute(
        "CREATE TABLE session (id TEXT, directory TEXT, model TEXT,"
        " tokens_input INT, tokens_output INT, tokens_reasoning INT,"
        " tokens_cache_read INT, tokens_cache_write INT, cost REAL, time_created INT)"
    )
    cur.execute("CREATE TABLE message (id TEXT, session_id TEXT, data TEXT)")
    cur.execute("CREATE TABLE part (id TEXT, message_id TEXT, session_id TEXT, data TEXT)")
    cur.execute(
        "INSERT INTO session VALUES (?,?,?,?,?,?,?,?,?,?)",
        ("ses_v1", directory, json.dumps({"id": "m1", "providerID": "basalt"}),
         68315, 1752, 700, 630219, 0, 0.0, tc if tc is not None else _START_MS - 1000),
    )
    # One user message, three assistant messages with per-call tokens.
    cur.execute(
        "INSERT INTO message VALUES (?,?,?)",
        ("m0", "ses_v1", json.dumps({"role": "user"})),
    )
    per_call = [
        {"input": 67050, "output": 36, "reasoning": 17, "cache": {"write": 0, "read": 0}, "total": 67103},
        {"input": 187, "output": 37, "reasoning": 13, "cache": {"write": 0, "read": 67102}, "total": 67339},
        {"input": 42, "output": 350, "reasoning": 1, "cache": {"write": 0, "read": 67338}, "total": 67731},
    ]
    for i, toks in enumerate(per_call, start=1):
        cur.execute(
            "INSERT INTO message VALUES (?,?,?)",
            (f"m{i}", "ses_v1", json.dumps({"role": "assistant", "tokens": toks})),
        )
    # Two tool parts and one text part.
    cur.execute("INSERT INTO part VALUES (?,?,?,?)", ("p0", "m1", "ses_v1", json.dumps({"type": "text"})))
    cur.execute("INSERT INTO part VALUES (?,?,?,?)", ("p1", "m1", "ses_v1", json.dumps({"type": "tool"})))
    cur.execute("INSERT INTO part VALUES (?,?,?,?)", ("p2", "m2", "ses_v1", json.dumps({"type": "tool"})))
    con.commit()
    con.close()


def _build_v2(db: Path, *, directory: str = "C:/bench/ws") -> None:
    con = sqlite3.connect(db)
    cur = con.cursor()
    cur.execute(
        "CREATE TABLE session_v2 (id TEXT, directory TEXT, model TEXT,"
        " tokens_input INT, tokens_output INT, tokens_reasoning INT,"
        " tokens_cache_read INT, tokens_cache_write INT, cost REAL, time_created INT)"
    )
    cur.execute("CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, data TEXT)")
    cur.execute("CREATE TABLE session_part (id TEXT, session_id TEXT, type TEXT, data TEXT)")
    cur.execute(
        "INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?,?,?,?)",
        ("ses_v2", directory, "{}", 100, 50, 10, 20, 0, 0.0, _START_MS - 1000),
    )
    for i, t in enumerate(("user", "assistant", "assistant", "compaction")):
        cur.execute("INSERT INTO session_message VALUES (?,?,?,?)", (f"s{i}", "ses_v2", t, "{}"))
    for i, t in enumerate(("text", "tool", "tool")):
        cur.execute("INSERT INTO session_part VALUES (?,?,?,?)", (f"t{i}", "ses_v2", t, "{}"))
    con.commit()
    con.close()


class TestOcDbForensics:
    def test_v1_session_extraction_with_per_call_tokens(self, tmp_path: Path) -> None:
        db = tmp_path / "opencode.db"
        _build_v1(db)
        f = bench._oc_db_forensics(_WS, _START_MS, db_path=db)
        assert f["available"] is True
        assert f["table"] == "session"
        assert f["session"] == "ses_v1"
        assert f["model"] == "m1"
        assert f["tokens_input"] == 68315
        assert f["tokens_output"] == 1752
        assert f["tokens_cache_read"] == 630219
        assert f["llm_calls"] == 3
        assert f["tool_calls"] == 2
        assert f["compactions"] == 0
        assert len(f["per_call"]) == 3
        assert f["per_call"][0] == {
            "input": 67050, "output": 36, "reasoning": 17,
            "cache_read": 0, "cache_write": 0, "total": 67103,
        }
        assert f["per_call"][1]["cache_read"] == 67102

    def test_v2_fallback_uses_typed_counts(self, tmp_path: Path) -> None:
        db = tmp_path / "opencode.db"
        _build_v2(db)
        f = bench._oc_db_forensics(_WS, _START_MS, db_path=db)
        assert f["available"] is True
        assert f["table"] == "session_v2"
        assert f["session"] == "ses_v2"
        assert f["llm_calls"] == 2  # assistant rows only
        assert f["tool_calls"] == 2
        assert f["compactions"] == 1
        assert f["per_call"] == []  # v2 carries no per-call tokens

    def test_v1_preferred_over_v2_when_both_match(self, tmp_path: Path) -> None:
        db = tmp_path / "opencode.db"
        _build_v1(db)
        # graft a v2 table onto the same DB
        con = sqlite3.connect(db)
        con.close()
        _build_v2_into(db)
        f = bench._oc_db_forensics(_WS, _START_MS, db_path=db)
        assert f["table"] == "session"

    def test_time_window_excludes_old_sessions(self, tmp_path: Path) -> None:
        db = tmp_path / "opencode.db"
        _build_v1(db, tc=_START_MS - 10_000)  # older than the 5s margin
        f = bench._oc_db_forensics(_WS, _START_MS, db_path=db)
        assert f == {"available": True, "session": None}

    def test_case_insensitive_directory_fallback(self, tmp_path: Path) -> None:
        db = tmp_path / "opencode.db"
        _build_v1(db, directory="c:/BENCH/WS")
        f = bench._oc_db_forensics(_WS, _START_MS, db_path=db)
        assert f["session"] == "ses_v1"

    def test_missing_db_file(self, tmp_path: Path) -> None:
        f = bench._oc_db_forensics(_WS, _START_MS, db_path=tmp_path / "nope.db")
        assert f["available"] is False
        assert "no opencode.db" in f["reason"]

    def test_corrupt_db_never_raises(self, tmp_path: Path) -> None:
        db = tmp_path / "opencode.db"
        db.write_bytes(b"this is not a sqlite database")
        f = bench._oc_db_forensics(_WS, _START_MS, db_path=db)
        assert f["available"] is False
        assert f["reason"]


def _build_v2_into(db: Path) -> None:
    """Append v2 tables/rows to an existing DB (for preference tests)."""
    con = sqlite3.connect(db)
    cur = con.cursor()
    cur.execute(
        "CREATE TABLE session_v2 (id TEXT, directory TEXT, model TEXT,"
        " tokens_input INT, tokens_output INT, tokens_reasoning INT,"
        " tokens_cache_read INT, tokens_cache_write INT, cost REAL, time_created INT)"
    )
    cur.execute("CREATE TABLE session_message (id TEXT, session_id TEXT, type TEXT, data TEXT)")
    cur.execute("CREATE TABLE session_part (id TEXT, session_id TEXT, type TEXT, data TEXT)")
    cur.execute(
        "INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?,?,?,?)",
        ("ses_v2", "C:/bench/ws", "{}", 1, 2, 3, 4, 0, 0.0, _START_MS - 1000),
    )
    con.commit()
    con.close()


class TestCaResultEnvelopeParser:
    def test_extracts_result_line(self) -> None:
        out = (
            "noise\n"
            + json.dumps({"type": "progress", "x": 1})
            + "\n"
            + json.dumps({
                "type": "result", "status": "completed", "outcome": "success",
                "usage": {"input_tokens": 10, "cached_tokens": 8,
                          "cache_hit_rate": 0.8, "llm_calls": 2,
                          "turns": 2, "tool_calls": 3,
                          "per_call_cache": [
                              {"prompt_tokens": 6, "cache_read_tokens": 0},
                              {"prompt_tokens": 4, "cache_read_tokens": 8},
                          ]},
            })
        )
        env = bench._parse_ca_result_envelope(out)
        assert env["result_status"] == "completed"
        assert env["result_outcome"] == "success"
        assert env["usage"]["cached_tokens"] == 8
        # TG-32: the per-call cache series survives the envelope parse.
        assert env["usage"]["per_call_cache"][1]["cache_read_tokens"] == 8

    def test_last_result_line_wins(self) -> None:
        first = json.dumps({"type": "result", "status": "failed", "usage": {}})
        last = json.dumps({"type": "result", "status": "completed", "usage": {"llm_calls": 1}})
        env = bench._parse_ca_result_envelope(f"{first}\n{last}")
        assert env["result_status"] == "completed"
        assert env["usage"]["llm_calls"] == 1

    def test_no_result_line(self) -> None:
        assert bench._parse_ca_result_envelope("plain text\nno json") == {}
        assert bench._parse_ca_result_envelope("") == {}

    def test_malformed_json_lines_skipped(self) -> None:
        out = "{bad json\n" + json.dumps({"type": "result", "status": "ok"})
        env = bench._parse_ca_result_envelope(out)
        assert env["result_status"] == "ok"
        assert env["usage"] == {}  # missing usage -> empty dict


class TestProcessTreeRunner:
    """Schema-4: file redirection + tree-aware timeout kills.

    The 2026-12-25 gemma faceoff hung 5.4 h on a cell timeout: the direct
    child (CMD wrapper) died but an orphaned opencode.exe kept the inherited
    pipe write ends open, so communicate() blocked forever on pipe EOF.
    """

    def test_clean_exit_persists_output_and_rc(self, tmp_path: Path) -> None:
        out = tmp_path / "stdout.log"
        err = tmp_path / "stderr.log"
        script = (
            "import sys\n"
            "sys.stdout.write('hello-cell\\n')\n"
            "sys.stderr.write('warn\\n')\n"
            "sys.exit(0)\n"
        )
        rc, timed_out = bench._run_process_tree(
            [sys.executable, "-c", script], cwd=tmp_path,
            env=dict(os.environ), timeout=60,
            stdout_path=out, stderr_path=err,
        )
        assert rc == 0
        assert timed_out is False
        assert out.read_text(encoding="utf-8") == "hello-cell\n"
        assert err.read_text(encoding="utf-8") == "warn\n"

    def test_timeout_kills_tree_and_persists_partial(self, tmp_path: Path) -> None:
        hb = tmp_path / "heartbeat.txt"
        grandchild = (
            "import pathlib, sys, time\n"
            "p = pathlib.Path(sys.argv[1])\n"
            "while True:\n"
            "    p.write_text(str(time.time()))\n"
            "    time.sleep(0.2)\n"
        )
        child = (
            "import subprocess, sys, time\n"
            f"subprocess.Popen([sys.executable, '-c', {grandchild!r},"
            f" {str(hb)!r}])\n"
            "print('partial-output', flush=True)\n"
            "time.sleep(300)\n"
        )
        t0 = time.monotonic()
        _rc, timed_out = bench._run_process_tree(
            [sys.executable, "-c", child], cwd=tmp_path,
            env=dict(os.environ), timeout=3,
            stdout_path=tmp_path / "stdout.log",
            stderr_path=tmp_path / "stderr.log",
        )
        wall = time.monotonic() - t0
        assert timed_out is True
        # The hang regression: the timeout path blocked for HOURS on pipe
        # EOF; file redirection + tree kill must return promptly.
        assert wall < 45, f"timeout path took {wall:.1f}s -- hang regression"
        # Partial stdout persisted despite the kill.
        stdout_log = (tmp_path / "stdout.log").read_text(encoding="utf-8")
        assert "partial-output" in stdout_log
        # The grandchild is dead: its heartbeat stopped growing.
        deadline = time.monotonic() + 3.0
        while not hb.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        assert hb.exists(), "grandchild never started -- test inconclusive"
        first = hb.read_text(encoding="utf-8")
        time.sleep(1.0)
        second = hb.read_text(encoding="utf-8")
        assert first == second, "grandchild still writing -- tree kill failed"


class TestOcBenchHome:
    """Schema-4: fake-home isolation for OpenCode bench cells.

    OPENCODE_CONFIG_DIR was probed and MERGES with the user's global config
    (mcp/skills/compaction.buffer survive), keeping the ~62k-token MCP-bloated
    prompt that death-spirals OC into build<->compaction loops.  The fake
    home keeps the global config out of OC's resolution entirely.
    """

    def _read_cfg(self, home: Path) -> dict:
        return json.loads(
            (home / ".config" / "opencode" / "opencode.json")
            .read_text(encoding="utf-8")
        )

    def test_minimal_config_shape(self, tmp_path: Path) -> None:
        home = bench._oc_bench_home(tmp_path, "basalt/gemma-4-12b",
                                    "http://127.0.0.1:8080/v1")
        cfg = self._read_cfg(home)
        assert "mcp" not in cfg
        assert "skills" not in cfg
        assert cfg["share"] == "disabled"
        assert cfg["model"] == "basalt/gemma-4-12b"
        assert cfg["compaction"] == {
            "auto": True, "buffer": bench.OC_COMPACTION_BUFFER,
        }
        provider = cfg["provider"]["basalt"]
        assert provider["options"]["baseURL"] == "http://127.0.0.1:8080/v1"
        model = provider["models"]["gemma-4-12b"]
        assert model["tool_call"] is True
        assert model["limit"]["context"] == \
            bench.OC_MODEL_CONTEXT_LIMITS["gemma-4-12b"]

    def test_unknown_model_omits_limit_block(self, tmp_path: Path) -> None:
        home = bench._oc_bench_home(tmp_path, "basalt/mystery-model")
        cfg = self._read_cfg(home)
        model = cfg["provider"]["basalt"]["models"]["mystery-model"]
        assert "limit" not in model

    def test_bench_home_is_wiped_and_recreated(self, tmp_path: Path) -> None:
        home = bench._oc_bench_home(tmp_path, "basalt/gemma-4-12b")
        stale = home / ".local" / "share" / "opencode" / "opencode.db"
        stale.parent.mkdir(parents=True, exist_ok=True)
        stale.write_bytes(b"stale-db")
        home2 = bench._oc_bench_home(tmp_path, "basalt/gemma-4-12b")
        assert home2 == home
        assert not stale.exists()  # fresh evidence per suite run
        assert (home / ".config" / "opencode" / "opencode.json").exists()

    def test_env_override_points_at_fake_home(self, tmp_path: Path) -> None:
        home = tmp_path / "fh"
        env = bench._oc_bench_env(home)
        assert env["HOME"] == str(home)
        assert env["USERPROFILE"] == str(home)
        assert env["APPDATA"] == str(home / "AppData" / "Roaming")
        assert env["LOCALAPPDATA"] == str(home / "AppData" / "Local")


class TestNetBlockAllowlist:
    """The GLM-flash bench (owner, 2027-01-01): the model API is remote, and
    FA26-12's dead-end proxy blocks the harnesses' own calls to it -- the
    preflight proved it (ECONNREFUSED at minute zero).  The allowlist
    extends NO_PROXY with the model endpoint's host only: the agent's shell
    stays blocked everywhere else, so the leak surface (web answers) is
    unchanged; only the inference endpoint opens.  A basalt run derives an
    empty allowlist -- the 127.0.0.1 default already covers it, and the
    rerun's condition is untouched.
    """

    def test_default_no_proxy_is_unchanged(self) -> None:
        env = bench._net_block_vars()
        assert env["NO_PROXY"] == "127.0.0.1,localhost"
        assert env["HTTP_PROXY"] == bench.NET_BLOCK_PROXY

    def test_allow_hosts_extend_no_proxy_without_duplicates(self) -> None:
        env = bench._net_block_vars(
            allow_hosts=["integrate.api.nvidia.com", "127.0.0.1"])
        assert env["NO_PROXY"] == "127.0.0.1,localhost,integrate.api.nvidia.com"

    def test_bench_env_carries_the_allowlist(self, tmp_path: Path) -> None:
        env = bench._oc_bench_env(
            tmp_path / "fh", allow_hosts=["integrate.api.nvidia.com"])
        assert "integrate.api.nvidia.com" in env["NO_PROXY"].split(",")
        # The block itself is untouched.
        assert env["HTTPS_PROXY"] == bench.NET_BLOCK_PROXY

    def test_allow_hosts_derive_from_the_server_url(self) -> None:
        assert bench.model_api_allow_hosts("http://127.0.0.1:8081/v1") == []
        assert bench.model_api_allow_hosts("http://localhost:8081/v1") == []
        assert bench.model_api_allow_hosts("") == []
        assert bench.model_api_allow_hosts("not a url") == []
        assert bench.model_api_allow_hosts(
            "https://integrate.api.nvidia.com/v1") == ["integrate.api.nvidia.com"]


class TestDumpResults:
    """Schema-4: atomic per-cell results persistence."""

    def test_atomic_dump_readable_and_no_tmp_left(self, tmp_path: Path) -> None:
        out = tmp_path / "results.json"
        results = {"metadata": {"x": 1}, "cells": [{"task": "creation"}]}
        bench._dump_results(out, results)
        assert json.loads(out.read_text(encoding="utf-8")) == results
        assert not (tmp_path / "results.json.tmp").exists()

    def test_dump_overwrites_existing(self, tmp_path: Path) -> None:
        out = tmp_path / "results.json"
        bench._dump_results(out, {"cells": []})
        bench._dump_results(out, {"cells": [{"task": "analysis"}]})
        assert json.loads(out.read_text(encoding="utf-8")) == \
            {"cells": [{"task": "analysis"}]}


class TestOcPromptDelivery:
    """Named regression tests: OC prompt delivery via the --file attachment.

    Windows argv truncation (2026-12-25 s2 evidence, session-DB verified):
    ``opencode run``'s message positional silently truncates a
    newline-bearing message AT THE FIRST NEWLINE -- multi-paragraph bench
    prompts arrived as their first line only, and the model rationally
    "asked for the bug report" that never arrived.  The fix delivers the
    prompt byte-exact as a ``--file`` attachment with a one-line
    instruction BEFORE it (yargs array options consume trailing
    positionals as file arguments).
    """

    @pytest.fixture(autouse=True)
    def _opencode_is_found(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # The command's shape does not depend on an installed OpenCode (FA26-9).
        monkeypatch.setattr(bench.shutil, "which", lambda name: f"{name}-bin")

    def test_build_cmd_attachment_shape(self, tmp_path: Path) -> None:
        task_md = tmp_path / "TASK.md"
        task_md.write_text("body\n\nsecond para", encoding="utf-8")
        cmd = bench.build_opencode_cmd(tmp_path, "body\n\nsecond para", "m/x",
                                       task_file=task_md)
        assert cmd is not None
        assert "--file" in cmd
        assert cmd[cmd.index("--file") + 1] == str(task_md)
        # The instruction must precede --file (yargs arrays eat trailing
        # positionals as file arguments -- proven 2026-12-25).
        assert cmd.index(bench._OC_ATTACHMENT_INSTRUCTION) < cmd.index("--file")
        # Prompt content must not ride argv (the newline-truncation vector).
        assert "body\n\nsecond para" not in cmd

    def test_build_cmd_inline_default_unchanged(self, tmp_path: Path) -> None:
        cmd = bench.build_opencode_cmd(tmp_path, "single line prompt", "m/x")
        assert cmd is not None
        assert cmd[-1] == "single line prompt"
        assert "--file" not in cmd

    def test_run_opencode_writes_byte_exact_task_md(self, tmp_path: Path,
                                                    monkeypatch) -> None:
        captured: dict = {}

        def fake_run(cmd, *, cwd, env, timeout, stdout_path, stderr_path):
            captured["cmd"] = cmd
            Path(stdout_path).write_text("", encoding="utf-8")
            Path(stderr_path).write_text("", encoding="utf-8")
            return 0, False

        monkeypatch.setattr(bench.shutil, "which",
                            lambda name: "opencode-bin")
        monkeypatch.setattr(bench, "_run_process_tree", fake_run)
        monkeypatch.setattr(bench, "_oc_db_forensics",
                            lambda ws, ms, db_path=None: {"available": False})
        ws = tmp_path / "ws"
        ws.mkdir()
        art = tmp_path / "art"
        prompt = "Line one.\n\nLine two.\nMARKER_TAIL"
        res = bench.run_opencode(ws, prompt, model="m/x", timeout=5,
                                 artifacts_dir=art)
        assert res.get("prompt_delivery") == "file-attachment"
        task_md = art / "TASK.md"
        assert task_md.read_text(encoding="utf-8") == prompt  # byte-exact
        joined = " ".join(str(c) for c in captured["cmd"])
        assert "MARKER_TAIL" not in joined  # content rides the attachment
        assert "--file" in captured["cmd"]
        assert captured["cmd"][captured["cmd"].index("--file") + 1] == str(task_md)
