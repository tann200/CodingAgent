"""tests/unit/test_ci_jenkins_reader.py — CI-4 (day ticket D3): read one Jenkins build.

There is no Jenkins here, so the tests run against a small server that plays
Jenkins: a stdlib ``ThreadingHTTPServer`` on loopback that answers in the
shapes the public remote-access API documents.  What was taken from the
public documentation (and must be confirmed on a real server, listed below)
is written down here as the anonymous example the server serves:

* ``GET <build>/api/json`` answers with ``number``, ``result``,
  ``duration`` (ms), ``timestamp``, ``actions`` (a ParametersAction whose
  ``parameters`` carry ``_class``, ``name`` and ``value``), ``changeSets``
  and ``artifacts`` with ``relativePath``.
* ``GET <build>/consoleText`` answers with the plain console log.
* ``GET <build>/artifact/<relativePath>`` answers with the artifact bytes.
* ``GET <build>/wfapi/describe`` answers with ``stages`` (the pipeline API).
* ``GET /whoAmI/api/json`` answers with the signed-in ``name``.
* ``GET /api/json`` answers with the job list; a server that forbids it
  answers 403.
* Basic sign-in: the ``Authorization: Basic ...`` header carries
  ``user:token``; the token is never in the address.

To confirm on a real server (docs/plans/day/REPORT.md, D3):
the exact ``_class`` of a password parameter value, whether ``wfapi`` is
installed, the Allure plugin's report address, and the crumb requirements
of the server in front of us (GET only, so no crumb is expected).
"""

from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pytest

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ci"
JUNIT_BYTES = (FIXTURES / "junit.xml").read_bytes()

#: The anonymous example: one build of one job, as the public API shapes it.
_BUILD_NUMBER = 12
_BUILD_URL = f"http://127.0.0.1:{{port}}/job/shop/job/checkout/{_BUILD_NUMBER}/"

_BUILD_JSON: Dict[str, Any] = {
    "number": _BUILD_NUMBER,
    "result": "FAILURE",
    "duration": 42_000,
    "timestamp": 1_767_000_000_000,
    "url": "http://127.0.0.1/job/shop/job/checkout/12/",
    "actions": [
        {
            "_class": "hudson.model.ParametersAction",
            "parameters": [
                {
                    "_class": "hudson.model.StringParameterValue",
                    "name": "BRANCH",
                    "value": "main",
                },
                {
                    "_class": "hudson.model.PasswordParameterValue",
                    "name": "DEPLOY_TOKEN",
                    "value": "not-a-real-token-value",
                },
                {
                    "_class": "hudson.model.StringParameterValue",
                    "name": "API_KEY",
                    "value": "not-a-real-key",
                },
            ],
        }
    ],
    "changeSets": [
        {
            "items": [
                {
                    "commitId": "abc123def456",
                    "msg": "fix the checkout total",
                    "date": "2026-12-29T10:00:00Z",
                    "author": {"fullName": "Anna Example"},
                }
            ]
        }
    ],
    "artifacts": [
        {"relativePath": "allure-results/junit.xml"},
        {"relativePath": "allure-results/notes.txt"},
    ],
}

_WF_JSON: Dict[str, Any] = {
    "stages": [
        {"name": "build", "status": "SUCCESS", "durationMillis": 10_000},
        {"name": "test", "status": "FAILURE", "durationMillis": 32_000},
    ]
}

_WHOAMI_JSON: Dict[str, Any] = {"name": "anna", "fullName": "Anna Example"}

_ROOT_JSON: Dict[str, Any] = {
    "mode": "NORMAL",
    "jobs": [{"name": "shop", "color": "red", "url": "http://127.0.0.1/job/shop/"}],
}

_CONSOLE_TEXT = "line one\nline two\n" * 40_000  # 480_000 bytes


class _FakeJenkins(BaseHTTPRequestHandler):
    """One server that plays Jenkins and records every request it sees."""

    server_version = "FakeJenkins/2.0"

    # ---- the recorded state lives on the server object ----

    def log_message(self, *_args: Any) -> None:  # silence the stderr noise
        pass

    def _record(self, body: Optional[bytes] = None) -> None:
        server: "_JenkinsServer" = self.server  # type: ignore[assignment]
        server.requests.append(
            (
                self.command,
                self.path,
                self.headers.get("Authorization", ""),
            )
        )

    def _send(self, code: int, body: bytes, content_type: str = "application/json",
              extra: Optional[Dict[str, str]] = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _route(self) -> None:
        server: "_JenkinsServer" = self.server  # type: ignore[assignment]
        auth = self.headers.get("Authorization", "")
        self._record()
        if server.require_auth and auth != server.require_auth:
            self._send(401, b'{"error":"not authenticated"}')
            return
        path = self.path
        build_prefix = f"/job/shop/job/checkout/{_BUILD_NUMBER}/"

        if server.redirect_to and path == server.redirect_at:
            self._send(302, b"", "text/plain", {"Location": server.redirect_to})
            return
        if path == "/whoAmI/api/json":
            self._send(200, json.dumps(_WHOAMI_JSON).encode("utf-8"))
            return
        if path == "/api/json":
            if server.root_forbidden:
                self._send(403, b'{"error":"forbidden"}')
                return
            self._send(200, json.dumps(_ROOT_JSON).encode("utf-8"))
            return
        if path == build_prefix + "api/json":
            self._send(200, json.dumps(server.build_json or _BUILD_JSON).encode("utf-8"))
            return
        if path == build_prefix + "wfapi/describe":
            if server.wf_missing:
                self._send(404, b'{"error":"not found"}')
            else:
                self._send(200, json.dumps(_WF_JSON).encode("utf-8"))
            return
        if path == build_prefix + "consoleText":
            text = server.console_text
            if text is None:
                text = _CONSOLE_TEXT
            data = text.encode("utf-8")
            self._send(200, data, "text/plain")
            return
        if path.startswith(build_prefix + "artifact/"):
            name = path[len(build_prefix + "artifact/"):]
            if name == "allure-results/junit.xml":
                self._send(200, JUNIT_BYTES, "application/xml")
                return
            if name == "allure-results/notes.txt":
                self._send(200, b"a note\n", "text/plain")
                return
            if name == "allure-results/big.bin":
                self._send(200, b"x" * server.big_artifact_bytes, "application/octet-stream")
                return
            self._send(404, b'{"error":"no such artifact"}')
            return
        if path == "/elsewhere/build.json":
            self._send(200, json.dumps(server.build_json or _BUILD_JSON).encode("utf-8"))
            return
        self._send(404, b'{"error":"not found"}')

    def do_GET(self) -> None:  # noqa: N802
        self._route()

    def do_POST(self) -> None:  # noqa: N802
        self._record()
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length:
            self.rfile.read(length)
        self._send(405, b'{"error":"method not allowed"}')

    def do_PUT(self) -> None:  # noqa: N802
        self._record()
        self._send(405, b'{"error":"method not allowed"}')

    def do_DELETE(self) -> None:  # noqa: N802
        self._record()
        self._send(405, b'{"error":"method not allowed"}')


class _JenkinsServer(ThreadingHTTPServer):
    daemon_threads = True
    requests: List[Tuple[str, str, str]]
    redirect_to: Optional[str] = None
    redirect_at: str = ""
    require_auth: Optional[str] = None
    root_forbidden: bool = False
    wf_missing: bool = False
    console_text: Optional[str] = None
    build_json: Optional[Dict[str, Any]] = None
    big_artifact_bytes: int = 300_000

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _FakeJenkins)
        self.requests = []


@pytest.fixture
def jenkins_server():
    server = _JenkinsServer()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.fixture
def server_url(jenkins_server) -> str:
    return f"http://127.0.0.1:{jenkins_server.server_address[1]}"


@pytest.fixture
def settings(tmp_path, monkeypatch, server_url):
    from src.core.ci.jenkins_reader import JenkinsSettings

    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("CODINGAGENT_JENKINS_TOKEN", raising=False)
    return JenkinsSettings(address=server_url, user="anna", token="not-a-real-token")


def _auth(user: str, token: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{token}".encode("utf-8")).decode("ascii")


# ------------------------------------------------- the done-when of CI-4


def test_the_build_address_gives_the_same_overview_as_the_downloaded_report(
    jenkins_server, settings
) -> None:
    from src.core.ci.jenkins_reader import read_build
    from src.tools.ci_tools import test_report

    url = _BUILD_URL.format(port=jenkins_server.server_address[1])
    result = read_build(url, settings)
    assert result["status"] == "ok", result

    # The same report, downloaded by hand, read by the tool.
    import shutil

    cache = Path(result["cache_dir"]) / "allure-results"
    downloaded = cache / "junit.xml"
    assert downloaded.exists()
    from_reference = test_report(str(downloaded))
    assert from_reference["status"] == "ok", from_reference

    assert result["overview"]["totals"] == from_reference["totals"]
    assert [g["cause"] for g in result["overview"]["groups"]] == [
        g["cause"] for g in from_reference["groups"]
    ]
    assert result["overview"]["totals"]["tests"] == 7


def test_the_build_answers_what_a_person_needs(jenkins_server, settings) -> None:
    from src.core.ci.jenkins_reader import read_build

    url = _BUILD_URL.format(port=jenkins_server.server_address[1])
    result = read_build(url, settings)
    assert result["status"] == "ok", result
    build = result["build"]
    assert build["number"] == _BUILD_NUMBER
    assert build["result"] == "FAILURE"
    assert build["duration_ms"] == 42_000
    # Parameters without secrets: BRANCH stays, the secret values are gone.
    names = [p["name"] for p in build["parameters"]]
    assert "BRANCH" in names
    assert "DEPLOY_TOKEN" not in names
    assert "API_KEY" not in names
    blob = json.dumps(result)
    assert "not-a-real-token-value" not in blob
    assert "not-a-real-key" not in blob
    # The change and the stages are there.
    assert build["changes"][0]["msg"] == "fix the checkout total"
    assert [s["name"] for s in build["stages"]] == ["build", "test"]
    # The artifacts are listed, and the log tail says what was left out.
    assert "allure-results/junit.xml" in build["artifacts"]
    assert result["log_tail"]
    assert result["omitted"]


# ------------------------------------------- the token never travels (D3)


def test_the_token_never_reaches_a_second_server_on_another_host(
    jenkins_server, settings, tmp_path, monkeypatch
) -> None:
    from src.core.ci.jenkins_reader import read_build

    # A second server on loopback, named by its other host string.
    second = _JenkinsServer()
    thread = threading.Thread(target=second.serve_forever, daemon=True)
    thread.start()
    try:
        second_port = second.server_address[1]
        jenkins_server.redirect_at = f"/job/shop/job/checkout/{_BUILD_NUMBER}/api/json"
        jenkins_server.redirect_to = f"http://localhost:{second_port}/elsewhere/api/json"
        # The saved address uses 127.0.0.1; the redirect goes to localhost.
        settings.address = f"http://127.0.0.1:{jenkins_server.server_address[1]}"
        url = f"http://127.0.0.1:{jenkins_server.server_address[1]}/job/shop/job/checkout/{_BUILD_NUMBER}/"
        result = read_build(url, settings)
        assert result["status"] in ("ok", "error"), result
        # Server one saw the token; server two never did.
        first_auth = [auth for _m, _p, auth in jenkins_server.requests if auth]
        assert first_auth, "the first server should have seen the token"
        assert first_auth[0] == _auth("anna", "not-a-real-token")
        second_auth = [auth for _m, _p, auth in second.requests]
        assert second_auth == [""], "the token must not reach the second server"
    finally:
        second.shutdown()
        second.server_close()
        thread.join(timeout=5)


def test_the_token_never_reaches_a_second_server_on_another_port(
    jenkins_server, settings
) -> None:
    from src.core.ci.jenkins_reader import read_build

    second = _JenkinsServer()
    thread = threading.Thread(target=second.serve_forever, daemon=True)
    thread.start()
    try:
        second_port = second.server_address[1]
        jenkins_server.redirect_at = f"/job/shop/job/checkout/{_BUILD_NUMBER}/api/json"
        jenkins_server.redirect_to = f"http://127.0.0.1:{second_port}/elsewhere/api/json"
        port = jenkins_server.server_address[1]
        url = f"http://127.0.0.1:{port}/job/shop/job/checkout/{_BUILD_NUMBER}/"
        read_build(url, settings)
        second_auth = [auth for _m, _p, auth in second.requests]
        assert second_auth == [""], "the token must not reach the second server"
    finally:
        second.shutdown()
        second.server_close()
        thread.join(timeout=5)


def test_the_scheme_rule_keeps_the_token_off_an_http_hop(
    jenkins_server, settings
) -> None:
    from src.core.ci.jenkins_reader import _hop_carries_token

    saved = "https://jenkins.internal.example.com:8443"
    assert _hop_carries_token(saved, f"{saved}/job/x/") is True
    # http instead of https on the same host and port: no token.
    assert _hop_carries_token(saved, "http://jenkins.internal.example.com:8443/job/x/") is False
    assert _hop_carries_token(saved, "https://other.example.com:8443/job/x/") is False
    assert _hop_carries_token(saved, "https://jenkins.internal.example.com:9443/job/x/") is False


def test_no_method_other_than_get_leaves_the_program(
    jenkins_server, settings, monkeypatch
) -> None:
    from src.core.ci.jenkins_reader import read_build, test_connection

    url = _BUILD_URL.format(port=jenkins_server.server_address[1])
    read_build(url, settings)
    test_connection(settings)
    methods = {method for method, _path, _auth in jenkins_server.requests}
    assert methods == {"GET"}, methods


# ------------------------------------------------ limits and the cache


def test_the_log_end_is_capped_and_names_what_was_left_out(
    jenkins_server, settings
) -> None:
    from src.core.ci.jenkins_reader import read_build

    jenkins_server.console_text = "log line\n" * 60_000  # 540_000 bytes
    url = _BUILD_URL.format(port=jenkins_server.server_address[1])
    result = read_build(url, settings, max_log_bytes=20_000)
    assert result["status"] == "ok", result
    assert len(result["log_tail"].encode("utf-8")) <= 20_000 + 200
    assert any("log" in message.lower() for message in result["omitted"])


def test_a_oversized_artifact_is_named_as_left_out(
    jenkins_server, settings, monkeypatch
) -> None:
    from src.core.ci.jenkins_reader import read_build

    jenkins_server.big_artifact_bytes = 300_000
    build = json.loads(json.dumps(_BUILD_JSON))
    build["artifacts"].append({"relativePath": "allure-results/big.bin"})
    jenkins_server.build_json = build
    url = _BUILD_URL.format(port=jenkins_server.server_address[1])
    result = read_build(url, settings, max_artifact_bytes=100_000)
    assert result["status"] == "ok", result
    assert any("big.bin" in message for message in result["omitted"])


def test_a_finished_build_is_loaded_once(jenkins_server, settings) -> None:
    from src.core.ci.jenkins_reader import read_build

    url = _BUILD_URL.format(port=jenkins_server.server_address[1])
    first = read_build(url, settings)
    assert first["status"] == "ok", first
    hits_after_first = len(jenkins_server.requests)
    second = read_build(url, settings)
    assert second["status"] == "ok", second
    assert second["overview"]["totals"] == first["overview"]["totals"]
    # The second read answers from the user's data folder, not the server.
    assert len(jenkins_server.requests) == hits_after_first


# ------------------------------------------- the settings of the user


def test_the_test_command_says_who_is_signed_in_and_whether_jobs_can_be_read(
    jenkins_server, settings
) -> None:
    from src.core.ci.jenkins_reader import test_connection

    answer = test_connection(settings)
    assert answer["status"] == "ok", answer
    assert answer["signed_in_as"] == "anna"
    assert answer["jobs_readable"] is True

    jenkins_server.root_forbidden = True
    blocked = test_connection(settings)
    assert blocked["status"] == "ok", blocked
    assert blocked["signed_in_as"] == "anna"
    assert blocked["jobs_readable"] is False
    assert blocked["jobs_message"]


def test_a_wrong_token_is_named_as_such(jenkins_server, settings) -> None:
    from src.core.ci.jenkins_reader import test_connection

    # The server demands the saved token; a wrong one is a 401, and the
    # answer must name the token as the wrong thing.
    jenkins_server.require_auth = _auth("anna", "not-a-real-token")
    settings.token = "wrong"
    answer = test_connection(settings)
    assert answer["status"] == "error"
    assert "token" in answer["message"].lower()


def test_a_server_without_the_pipeline_plugin_still_answers(
    jenkins_server, settings
) -> None:
    # A Jenkins without the pipeline plugin answers 404 for wfapi: the
    # stages are unknown, and that is said — it is not an error.
    from src.core.ci.jenkins_reader import read_build

    jenkins_server.wf_missing = True
    url = _BUILD_URL.format(port=jenkins_server.server_address[1])
    result = read_build(url, settings)
    assert result["status"] == "ok", result
    assert result["build"]["stages"] == []
    assert any("stage" in message.lower() for message in result["omitted"])


def test_a_redirect_back_to_the_saved_server_keeps_the_token(
    jenkins_server, settings
) -> None:
    # The rule is not too strict: a redirect to the same server (same
    # scheme, host and port) still carries the token.
    from src.core.ci.jenkins_reader import read_build

    port = jenkins_server.server_address[1]
    base = f"http://127.0.0.1:{port}"
    jenkins_server.redirect_at = f"/job/shop/job/checkout/{_BUILD_NUMBER}/api/json"
    jenkins_server.redirect_to = f"{base}/elsewhere/build.json"
    result = read_build(f"{base}/job/shop/job/checkout/{_BUILD_NUMBER}/", settings)
    assert result["status"] == "ok", result
    auths = [
        auth for _method, path, auth in jenkins_server.requests
        if path == "/elsewhere/build.json"
    ]
    assert auths == [_auth("anna", "not-a-real-token")]


def test_the_certificate_check_is_never_turned_off(settings, monkeypatch) -> None:
    # A company server may have its own certificate: a certificate file
    # can be set, and checking is never turned off (never verify=False).
    from src.core.ci import jenkins_reader

    seen: List[Any] = []

    def fake_get(url, **kwargs):
        seen.append(kwargs.get("verify"))
        raise jenkins_reader.requests.RequestException("stopped here on purpose")

    monkeypatch.setattr(jenkins_reader.requests, "get", fake_get)
    settings.ca_file = None
    failure = jenkins_reader._fetch("http://127.0.0.1:1/job/x/", settings)
    assert failure[2] is not None  # the request failed, as planted
    settings.ca_file = "/some/ca-bundle.pem"
    jenkins_reader._fetch("http://127.0.0.1:1/job/x/", settings)
    assert seen == [True, "/some/ca-bundle.pem"]
    assert False not in seen


def test_a_jenkins_build_url_works_through_the_tool_and_the_command(
    jenkins_server, settings, monkeypatch
) -> None:
    # The address of a build is the same evidence through the agent tool
    # and through the command for people.
    from src.cli.ci_cmd import run_ci
    from src.tools.ci_tools import test_report

    monkeypatch.setenv("CODINGAGENT_JENKINS_ADDRESS", settings.address)
    monkeypatch.setenv("CODINGAGENT_JENKINS_USER", "anna")
    monkeypatch.setenv("CODINGAGENT_JENKINS_TOKEN", "not-a-real-token")

    url = (
        f"http://127.0.0.1:{jenkins_server.server_address[1]}"
        f"/job/shop/job/checkout/{_BUILD_NUMBER}/"
    )
    result = test_report(url)
    assert result["status"] == "ok", result
    assert result["totals"]["tests"] == 7
    assert result["jenkins"]["number"] == _BUILD_NUMBER
    assert result["jenkins"]["result"] == "FAILURE"

    assert run_ci(_args(ci_action="report", path=url)) == 0


# ------------------------------- D9b item 1: the filters on a build address


def _jenkins_env(monkeypatch, settings) -> None:
    monkeypatch.setenv("CODINGAGENT_JENKINS_ADDRESS", settings.address)
    monkeypatch.setenv("CODINGAGENT_JENKINS_USER", "anna")
    monkeypatch.setenv("CODINGAGENT_JENKINS_TOKEN", "not-a-real-token")


def test_one_test_of_a_build_is_asked_for_and_names_the_team_and_build(
    jenkins_server, settings, monkeypatch, tmp_path
) -> None:
    """The main use of the tool: one test of a Jenkins build (D9b item 1).

    The address branch used to return the overview before ``group``,
    ``test``, ``status`` and ``team`` were looked at, and said nothing
    about it.  Now ``test=<name>`` gives the full message and trace of
    that one test, the answer names the team and the build, and the
    rerun says so when the project of the test is not on this computer.
    """
    from src.tools import tools_config
    from src.tools.ci_tools import test_report

    _jenkins_env(monkeypatch, settings)
    monkeypatch.setattr(tools_config, "_DEFAULT_WORKDIR", tmp_path)
    url = _BUILD_URL.format(port=jenkins_server.server_address[1])

    result = test_report(url, test="total is right")
    assert result["status"] == "ok", result
    assert result["test"] == "total is right"
    case = result["cases"][0]
    # The answer names the team (the job) and the build the test came from.
    assert case["team"] == "checkout"
    assert str(_BUILD_NUMBER) in str(case["build"])
    # The full message and trace are there, as for a folder.
    assert case["message"]
    assert "trace" in case
    # The project of the test is not on this computer: no command, and it says so.
    rerun = case["rerun"]
    assert rerun["command"] == []
    assert "not on this computer" in rerun["message"]


def test_a_group_of_a_build_is_asked_for(jenkins_server, settings, monkeypatch) -> None:
    """``group=<number>`` gives the cases of one group for an address too."""
    from src.tools.ci_tools import test_report

    _jenkins_env(monkeypatch, settings)
    url = _BUILD_URL.format(port=jenkins_server.server_address[1])

    result = test_report(url, group=1)
    assert result["status"] == "ok", result
    assert result["group"] == 1
    assert result["cases"]
    assert all(entry["status"] in ("failed", "broken") for entry in result["cases"])


def test_status_and_team_narrow_a_build(jenkins_server, settings, monkeypatch) -> None:
    """``status`` and ``team`` narrow the view of a build, as for a folder."""
    from src.tools.ci_tools import test_report

    _jenkins_env(monkeypatch, settings)
    url = _BUILD_URL.format(port=jenkins_server.server_address[1])

    whole = test_report(url)
    assert any("ECONNREFUSED" in group["cause"] for group in whole["groups"])

    failed_only = test_report(url, status="failed")
    assert failed_only["filter"] == {"status": "failed"}
    # The broken-only group is gone when the status filter says "failed".
    assert not any("ECONNREFUSED" in group["cause"] for group in failed_only["groups"])

    account = test_report(url, team="Account")
    assert account["filter"] == {"team": "Account"}
    assert len(account["groups"]) == 1
    assert "address is saved" in str(account["groups"][0]["examples"])


def test_a_bad_filter_on_a_build_says_the_same_words(
    jenkins_server, settings, monkeypatch
) -> None:
    """A bad ``status`` or ``group`` on an address is answered with the
    same words as for a folder (D9b item 1)."""
    from src.tools.ci_tools import test_report

    _jenkins_env(monkeypatch, settings)
    url = _BUILD_URL.format(port=jenkins_server.server_address[1])

    bad_status = test_report(url, status="nonsense")
    assert bad_status["status"] == "error"
    assert "status must be 'failed', 'broken', 'passed' or 'skipped'" in bad_status["error"]

    bad_group = test_report(url, group=0)
    assert bad_group["status"] == "error"
    assert "group must be a number from 1" in bad_group["error"]


def test_a_build_test_reruns_when_the_project_is_here(
    jenkins_server, settings, monkeypatch, tmp_path
) -> None:
    """When the project of the test IS on this computer, the rerun names
    the command that runs it there (D9b item 1)."""
    from src.tools import tools_config
    from src.tools.ci_tools import test_report

    _jenkins_env(monkeypatch, settings)
    (tmp_path / "package.json").write_text('{"name": "shop"}', encoding="utf-8")
    (tmp_path / "a.spec.ts").write_text("// the test file\n", encoding="utf-8")
    monkeypatch.setattr(tools_config, "_DEFAULT_WORKDIR", tmp_path)
    url = _BUILD_URL.format(port=jenkins_server.server_address[1])

    result = test_report(url, test="total is right")
    assert result["status"] == "ok", result
    rerun = result["cases"][0]["rerun"]
    assert rerun["framework"] == "playwright"
    assert rerun["command"]
    assert rerun["cwd"] == str(tmp_path)


def test_the_token_comes_from_the_environment(tmp_path, monkeypatch, jenkins_server) -> None:
    from src.core.ci.jenkins_reader import load_jenkins_settings

    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CODINGAGENT_PREFS", str(tmp_path / "prefs.json"))
    monkeypatch.setenv("CODINGAGENT_JENKINS_TOKEN", "env-not-a-real-token")
    monkeypatch.setenv("CODINGAGENT_JENKINS_ADDRESS", jenkins_server_url(jenkins_server))
    monkeypatch.setenv("CODINGAGENT_JENKINS_USER", "anna")
    loaded = load_jenkins_settings()
    assert loaded.token == "env-not-a-real-token"


def jenkins_server_url(server: _JenkinsServer) -> str:
    return f"http://127.0.0.1:{server.server_address[1]}"


def test_add_test_remove_round_trip(tmp_path, monkeypatch, jenkins_server) -> None:
    from src.cli.ci_cmd import run_ci
    from src.core.ci.jenkins_reader import load_jenkins_settings

    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(tmp_path / "data"))
    prefs_path = tmp_path / "prefs.json"
    monkeypatch.setenv("CODINGAGENT_PREFS", str(prefs_path))
    monkeypatch.setenv("CODINGAGENT_JENKINS_TOKEN", "")
    import builtins
    import getpass

    monkeypatch.setattr(builtins, "input", lambda _prompt="": "anna")
    monkeypatch.setattr(getpass, "getpass", lambda _prompt="": "not-a-real-token")
    url = jenkins_server_url(jenkins_server)

    add = run_ci(_args(ci_action="add", path=url))
    assert add == 0
    assert prefs_path.exists()
    stored = json.loads(prefs_path.read_text(encoding="utf-8"))
    jenkins = stored.get("jenkins") or {}
    assert jenkins.get("address") == url
    assert jenkins.get("user") == "anna"
    # The token is stored through the key store, never plainly in the address.
    assert url not in json.dumps(jenkins.get("token", ""))

    tested = run_ci(_args(ci_action="test", path=None))
    assert tested == 0

    removed = run_ci(_args(ci_action="remove", path=None))
    assert removed == 0
    after = json.loads(prefs_path.read_text(encoding="utf-8"))
    assert not (after.get("jenkins") or {}).get("address")

    loaded = load_jenkins_settings()
    assert loaded.address == ""


def _args(**kwargs: Any):
    import argparse

    defaults = {"ci_action": None, "path": None, "json": False}
    defaults.update(kwargs)
    return argparse.Namespace(**defaults)
