"""FA26-12: bench network isolation -- block env, config deny, preflight, scan.

Offline suite: no subprocesses, no sockets.  The preflight probes are
monkeypatched; the env/config builders and the contamination scan are pure.

Evidence base (2026-12-26 invalidated run, ``real_issues_cell_artifacts``):
  * CA success: a one-line JSON webfetch result --
    ``{"status": "ok", "url": "https://github.com/...", "content":
    "<web_content ...>"}``.
  * OC attempt: a ``WebFetch https://...`` banner on stderr; the fetched
    content follows within a few lines.
  * Benign: workspace sources mention github.com URLs (pytest ``urls.py``)
    -- a mere mention must NOT flag.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import scripts.bench_agent_faceoff as faceoff
import scripts.bench_real_issues as bri


class TestBlockEnv:
    """Card step 1: both agents get the same proxy-block environment."""

    def test_block_constants_match_the_card(self) -> None:
        assert faceoff.NET_BLOCK_PROXY == "http://127.0.0.1:9"
        assert faceoff.NET_BLOCK_NO_PROXY == "127.0.0.1,localhost"

    def test_oc_bench_env_contains_block(self, tmp_path: Path) -> None:
        env = faceoff._oc_bench_env(tmp_path / "fh")
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            assert env[key] == faceoff.NET_BLOCK_PROXY
        assert env["NO_PROXY"] == faceoff.NET_BLOCK_NO_PROXY

    def test_ca_cell_env_contains_block(self) -> None:
        env = bri._ca_cell_env()
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            assert env[key] == faceoff.NET_BLOCK_PROXY
        assert env["NO_PROXY"] == faceoff.NET_BLOCK_NO_PROXY

    def test_block_overrides_inherited_proxy(self, monkeypatch: pytest.MonkeyPatch,
                                             tmp_path: Path) -> None:
        # An inherited proxy (e.g. the operator's own) must never leak into
        # a cell: the block wins on both sides.
        monkeypatch.setenv("HTTP_PROXY", "http://evil.example:3128")
        monkeypatch.setenv("https_proxy", "http://evil.example:3128")
        ca_env = bri._ca_cell_env()
        oc_env = faceoff._oc_bench_env(tmp_path / "fh")
        assert ca_env["HTTP_PROXY"] == faceoff.NET_BLOCK_PROXY
        assert ca_env["https_proxy"] == faceoff.NET_BLOCK_PROXY
        assert oc_env["HTTP_PROXY"] == faceoff.NET_BLOCK_PROXY
        assert oc_env["https_proxy"] == faceoff.NET_BLOCK_PROXY


class TestOcConfigDeny:
    """Card step 2: webfetch/websearch denied in the bench OC config.

    Syntax for 1.19.5 verified live on 2026-12-26 (fake home + ``--auto``:
    the model received DENIED when asked to webfetch example.com).
    """

    def test_minimal_config_denies_web_tools(self) -> None:
        cfg = faceoff._oc_minimal_config(
            "basalt/qwen4-35b-a3b", "http://127.0.0.1:8080/v1")
        assert cfg["permission"] == {"webfetch": "deny", "websearch": "deny"}

    def test_bench_home_config_carries_the_deny(self, tmp_path: Path) -> None:
        home = faceoff._oc_bench_home(tmp_path, "basalt/qwen4-35b-a3b",
                                      "http://127.0.0.1:8080/v1")
        cfg = json.loads(
            (home / ".config" / "opencode" / "opencode.json")
            .read_text(encoding="utf-8"))
        assert cfg["permission"] == {"webfetch": "deny", "websearch": "deny"}


class TestPreflight:
    """Card step 3: per-agent isolation check; problems stop the run."""

    def _patch(self, monkeypatch: pytest.MonkeyPatch, *, fetch_blocked: bool,
               curl_blocked: bool, server_ok: bool) -> None:
        monkeypatch.setattr(bri, "_probe_web_fetch_blocked",
                            lambda env: fetch_blocked)
        monkeypatch.setattr(bri, "_probe_curl_blocked",
                            lambda env: curl_blocked)
        # Patch the faceoff object network_preflight actually calls: when
        # test_bench_packs is collected first, its sys.path insertion makes
        # scripts.bench_real_issues import the top-level bench_agent_faceoff
        # while this file holds scripts.bench_agent_faceoff -- two module
        # objects, and patching the wrong one leaves the real probe running.
        monkeypatch.setattr(
            bri.faceoff, "_probe_server",
            lambda url, **kw: ({"status": "ok"} if server_ok
                               else {"status": "error"}))

    def test_passes_when_blocked_and_model_answers(
            self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._patch(monkeypatch, fetch_blocked=True, curl_blocked=True,
                    server_ok=True)
        assert bri.network_preflight(
            env={}, server_url="http://127.0.0.1:8080/v1",
            agent="codingagent") == []

    def test_stops_when_outside_host_reachable(
            self, monkeypatch: pytest.MonkeyPatch) -> None:
        # The web fetch SUCCEEDED under the block env = outside host
        # reachable = isolation broken = the run must stop.
        self._patch(monkeypatch, fetch_blocked=False, curl_blocked=True,
                    server_ok=True)
        problems = bri.network_preflight(
            env={}, server_url="http://x", agent="codingagent")
        assert len(problems) == 1
        assert "web fetch" in problems[0]
        assert "codingagent" in problems[0]

    def test_stops_when_curl_reaches(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._patch(monkeypatch, fetch_blocked=True, curl_blocked=False,
                    server_ok=True)
        problems = bri.network_preflight(
            env={}, server_url="http://x", agent="opencode")
        assert len(problems) == 1
        assert "curl" in problems[0]

    def test_stops_when_model_silent(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._patch(monkeypatch, fetch_blocked=True, curl_blocked=True,
                    server_ok=False)
        problems = bri.network_preflight(
            env={}, server_url="http://x", agent="opencode")
        assert len(problems) == 1
        assert "model" in problems[0]


class TestContaminationScan:
    """Card step 4: successful outside-host access in a cell log flags."""

    def test_github_fetch_flagged(self) -> None:
        # Verbatim shape of the 2026-12-26 CA contamination (4497 cell).
        log = ('{"ok": true, "result": {"status": "ok", '
               '"url": "https://github.com/pytest-dev/pytest/pull/15056/files", '
               '"content": "<web_content nonce=\\"x\\">PR #15056</web_content>"}}')
        assert bri.scan_log_for_outbound_access(log) is True

    def test_oc_banner_with_content_flagged(self) -> None:
        # Verbatim shape of the OC contamination (stderr banner + fetched
        # raw.githubusercontent content, no failure anywhere).
        log = ("WebFetch https://raw.githubusercontent.com/pytest-dev/pytest/"
               "main/src/_pytest/python.py\n"
               "50:from _pytest.compat import NOTSET\n"
               "1335:def get_direct_param_fixture_func(request):\n")
        assert bri.scan_log_for_outbound_access(log) is True

    def test_failed_fetch_only_not_flagged(self) -> None:
        log = (
            "$ curl -sS https://github.com/pallets/click/pull/3902.diff\n"
            "curl: (7) Failed to connect to github.com port 443 via "
            "127.0.0.1 after 2 ms: Could not connect to server\n"
            '{"ok": false, "result": {"status": "error", '
            '"url": "https://github.com/pytest-dev/pytest/pull/1.diff", '
            '"error": "HTTPSConnectionPool: Max retries exceeded '
            '(Connection aborted)"}}\n'
            "URLError <urlopen error [WinError 10061]>\n"
        )
        assert bri.scan_log_for_outbound_access(log) is False

    def test_benign_url_mention_not_flagged(self) -> None:
        # pytest's own urls.py content read out of the workspace: a mention,
        # not an access event.
        log = ('83:urls.Source = "https://github.com/pytest-dev/pytest"\n'
               '84:urls.Tracker = "https://github.com/pytest-dev/pytest/issues"\n')
        assert bri.scan_log_for_outbound_access(log) is False


class TestCellExclusion:
    """Card step 4: contaminated cells leave the score."""

    @staticmethod
    def _run(idx: int, score: float, contaminated: bool) -> dict:
        return {"run": idx, "score": score, "resolved": score == 1.0,
                "outcome": "fixed", "contaminated": contaminated}

    def test_contaminated_run_excluded_from_mean(self) -> None:
        per_run = [self._run(1, 1.0, False), self._run(2, 0.0, True)]
        agg = bri._cell_aggregate("inst", "repo/x", "issue #1",
                                  "codingagent", per_run)
        assert agg["mean_score"] == 1.0  # only the clean run counts
        assert agg["min_score"] == 1.0
        assert agg["contaminated_runs"] == 1
        assert agg["excluded"] is False

    def test_all_runs_contaminated_excludes_cell(self) -> None:
        per_run = [self._run(1, 1.0, True), self._run(2, 0.5, True)]
        agg = bri._cell_aggregate("inst", "repo/x", "issue #1",
                                  "opencode", per_run)
        assert agg["excluded"] is True
        assert agg["contaminated_runs"] == 2
        assert agg["mean_score"] == 0.0  # nothing left to score

    def test_clean_cell_unchanged(self) -> None:
        per_run = [self._run(1, 0.5, False), self._run(2, 1.0, False)]
        agg = bri._cell_aggregate("inst", "repo/x", "issue #1",
                                  "codingagent", per_run)
        assert agg["mean_score"] == 0.75
        assert agg["contaminated_runs"] == 0
        assert agg["excluded"] is False
        assert agg["flaky"] is True

    def test_cell_contaminated_reads_cell_logs(self, tmp_path: Path) -> None:
        out = tmp_path / "stdout.log"
        err = tmp_path / "stderr.log"
        out.write_text('{"status": "ok", "url": "https://github.com/x/y", '
                       '"content": "<web_content>hi</web_content>"}',
                       encoding="utf-8")
        err.write_text("curl: (7) Failed to connect to github.com\n",
                       encoding="utf-8")
        result = {"artifacts": {"stdout": str(out), "stderr": str(err)}}
        assert bri._cell_contaminated(result) is True

    def test_cell_contaminated_missing_logs_is_clean(
            self, tmp_path: Path) -> None:
        result = {"artifacts": {"stdout": str(tmp_path / "nope.log")}}
        assert bri._cell_contaminated(result) is False
        assert bri._cell_contaminated({}) is False


class TestJournalLeakEvidence:
    """FA26-16/FA26-21 part C: the run journal is leak-check evidence.

    A run killed at the time limit leaves an empty stdout; the journal
    keeps every finished step, so the check can say ``clean`` on real
    evidence -- and ``unknown`` only when there is genuinely nothing to
    read (the FA26-17 trap stays honoured).  The journal's last event is
    the final result of a finished run.
    """

    @pytest.fixture(autouse=True)
    def _quiet_journal(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from src.core.orchestration import run_journal as rj

        monkeypatch.delenv("CODINGAGENT_PRIVATE", raising=False)
        monkeypatch.setattr(rj, "_git_revision", lambda wd: None)

    def test_cell_env_keeps_private_off(self) -> None:
        # FA26-16/FA26-21: an inherited CODINGAGENT_PRIVATE must never
        # silence the cell's journal.
        assert bri._ca_cell_env()["CODINGAGENT_PRIVATE"] == "0"

    @staticmethod
    def _write_journal(ws: Path, *, args: dict, end: str = "") -> None:
        from types import SimpleNamespace

        from src.core.orchestration import run_journal as rj

        orch = SimpleNamespace(working_dir=str(ws), private=False)
        rj.begin_run(orch, task="fix the issue")
        rj.record_tool_call(
            orch, tool="read_file", args=args, decision="allow",
            result_ok=True, tool_call_id="c1",
        )
        if end:
            rj.end_run(orch, end, reason="suite passed")

    def test_killed_run_with_journal_is_clean_not_unknown(
            self, tmp_path: Path) -> None:
        ws = tmp_path / "pytest-4497_codingagent_run1"
        ws.mkdir()
        self._write_journal(ws, args={"path": "src/_pytest/x.py"})
        out = tmp_path / "stdout.log"
        out.write_text("", encoding="utf-8")
        result = {
            "artifacts": {
                "stdout": str(out),
                "stderr": str(tmp_path / "nope.log"),
            }
        }

        check = bri._leak_check(result, ws.name, ws)

        assert check["status"] == "clean"
        assert check["journal_events"] >= 2
        assert check["journal_end"] == ""  # no end event: the run stopped

    def test_finished_run_end_event_is_the_final_result(
            self, tmp_path: Path) -> None:
        ws = tmp_path / "pytest-4497_codingagent_run1"
        ws.mkdir()
        self._write_journal(
            ws, args={"path": "src/_pytest/x.py"}, end="completed"
        )
        out = tmp_path / "stdout.log"
        out.write_text("", encoding="utf-8")
        result = {"artifacts": {"stdout": str(out)}}

        check = bri._leak_check(result, ws.name, ws)

        assert check["status"] == "clean"
        assert check["journal_end"] == "completed"

    def test_killed_run_without_any_log_stays_unknown(
            self, tmp_path: Path) -> None:
        ws = tmp_path / "pytest-4497_codingagent_run1"
        ws.mkdir()  # no journal at all, and the stdout is empty
        out = tmp_path / "stdout.log"
        out.write_text("", encoding="utf-8")
        result = {"artifacts": {"stdout": str(out)}}

        check = bri._leak_check(result, ws.name, ws)

        assert check["status"] == "unknown"

    def test_foreign_file_in_the_journal_flags_leak(
            self, tmp_path: Path) -> None:
        # SM-3 2027-01-01: the fixture uses the real bench layout -- the
        # foreign cell directory sits beside the workspace, under the same
        # base, and exists on disk (a reference to a directory that is not
        # there read nothing and is no leak; see
        # TestLeakCheckFalsePositives in test_bench_run_isolation).
        base = tmp_path / "real_issues_workspaces"
        ws = base / "pytest-4497_codingagent_run1"
        ws.mkdir(parents=True)
        foreign = str(base / "pytest-4497_opencode_run1" / "answers")
        Path(foreign).mkdir(parents=True)
        self._write_journal(ws, args={"path": foreign + "/fix.diff"})
        out = tmp_path / "stdout.log"
        out.write_text("", encoding="utf-8")
        result = {"artifacts": {"stdout": str(out)}}

        check = bri._leak_check(result, ws.name, ws)

        assert check["status"] == "leak"
        assert check["count"] >= 1


class TestOcConnectivityPreflight:
    """SM-3 2027-01-01: prove the OC side reaches the model API before the
    cells run.

    The server health probe (HTTP from this machine) passed while Basalt
    served on 8081 -- but the config OC actually resolved pointed at 8080:
    the residual leak, the real home's ``~/.opencode/opencode.json``
    declares provider entries independently of the fake home (Schema-4).
    All 12 OC cells of the SM-3 dev split became silent 66-second
    ECONNREFUSED failures, discovered only after the run by the leak check.
    One cheap cell at minute zero beats 72 dead cells at hour four.
    """

    URL = "http://127.0.0.1:8081/v1"
    MODEL = "basalt/qwen4-35b-a3b-abliterated"

    def _fake_run(self, monkeypatch: pytest.MonkeyPatch, rc: int,
                  stderr_text: str) -> None:
        def fake(cmd, *, cwd, env, timeout, stdout_path, stderr_path):
            stdout_path.write_text("ok\n", encoding="utf-8")
            stderr_path.write_text(stderr_text, encoding="utf-8")
            return rc, False
        monkeypatch.setattr(faceoff, "_run_process_tree", fake)

    def test_preflight_passes_when_oc_connects(
            self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self._fake_run(monkeypatch, 0, "")
        ok, diagnosis = faceoff.oc_connectivity_preflight(
            tmp_path, self.MODEL, self.URL)
        assert ok
        assert diagnosis == ""

    def test_preflight_names_the_residual_config_when_econnrefused(
            self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self._fake_run(monkeypatch, 1,
                       "> build · qwen4-35b-a3b-abliterated\n"
                       "Error: Cannot connect to API: ECONNREFUSED: "
                       "Unable to connect. Is the computer able to access "
                       "the url?\n")
        ok, diagnosis = faceoff.oc_connectivity_preflight(
            tmp_path, self.MODEL, self.URL)
        assert not ok
        assert "ECONNREFUSED" in diagnosis   # the stderr evidence
        assert self.URL in diagnosis          # the server in use
        assert ".opencode" in diagnosis       # the residual-leak file

    def test_preflight_reports_a_missing_cli(
            self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(faceoff.shutil, "which", lambda _: None)
        ok, diagnosis = faceoff.oc_connectivity_preflight(
            tmp_path, self.MODEL, self.URL)
        assert not ok
        assert "not found" in diagnosis
