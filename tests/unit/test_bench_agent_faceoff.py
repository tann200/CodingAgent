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
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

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
