"""``codingagent doctor`` reports the server's context size (FA26-32).

The whole report is built from the shipped settings file against a small local
server: the first version was only tested below the command, which did not find
the Basalt entry at all.
"""

from __future__ import annotations

import http.server
import json
import threading
from types import SimpleNamespace
from typing import Any, Dict, Iterator

import pytest

from src.cli import doctor_cmd


@pytest.fixture
def server_url() -> Iterator[str]:
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

        def do_GET(self) -> None:
            # The bundled conf has two Basalt models; the simulated server
            # serves both, as the two Basalt servers do (ports 8080 and 8081).
            rows = [
                {"id": "qwen4-35b-a3b", "context_length": 300_000, "meta": {"n_ctx": 300_000}},
                {"id": "qwen4-35b-a3b-abliterated", "context_length": 300_000, "meta": {"n_ctx": 300_000}},
            ]
            body = json.dumps({"object": "list", "data": rows}).encode()
            self.send_response(200)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    server.shutdown()
    server.server_close()


def test_the_shipped_settings_are_understood() -> None:
    entries = {str(e.get("name")).lower(): e for e in doctor_cmd.load_providers_config()}
    assert entries["basalt"]["type"] == "openai_compat"
    assert "8080" in entries["basalt"]["base_url"]
    abliterated = entries["basalt qwen4 abliterated (local)"]
    assert abliterated["type"] == "openai_compat"
    assert "8081" in abliterated["base_url"]


def test_report_shows_working_and_server_size(server_url: str, capsys: pytest.CaptureFixture[str]) -> None:
    args = SimpleNamespace(provider="basalt", model=None, endpoint=server_url, json=False,
                           workdir=None, validate_tools=False, trusted=None)
    payload: Dict[str, Any] = doctor_cmd.build_doctor_diagnosis(args)
    policy = payload["providers"][0]["policy"]
    assert (policy["context_window"], policy["served_context"]) == (300_000, 300_000)
    route = payload["effective_route"]
    assert route["requested_context"]["value"] == "300000"
    assert route["served_context"] == 300_000

    doctor_cmd.run_doctor(args)
    out = capsys.readouterr().out
    assert "300,000 tokens" in out and "server: 300,000" in out
    assert "65536" not in out and "65,536" not in out
    assert "NO CREDENTIALS" not in out


def test_an_offline_server_does_not_invent_a_size() -> None:
    args = SimpleNamespace(provider="basalt", model=None, endpoint="http://127.0.0.1:9/v1", json=False,
                           workdir=None, validate_tools=False, trusted=None)
    payload = doctor_cmd.build_doctor_diagnosis(args)
    assert payload["providers"][0]["status"] == "offline"
    assert not payload["effective_route"]["served_context"]
