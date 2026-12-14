"""Tests for Deliverable 3: guided loopback-first local setup (core, CLI, and TUI Pilot)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from textual.widgets import Button, Input, Static

from src.cli import setup_cmd
from src.core.inference.local_setup import (
    check_hosted_provider,
    create_disposable_sample,
    discover_loopback_runtimes,
    dismiss_first_run_setup,
    is_loopback_url,
    needs_first_run_setup,
    run_local_setup_pipeline,
)
from src.core.user_prefs import UserPrefs
from src.main import _parse_args


def test_needs_first_run_setup_is_optional_for_existing_and_skipping_users(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prefs_path = tmp_path / "prefs.json"
    monkeypatch.setenv("CODINGAGENT_PREFS", str(prefs_path))

    # Fresh HOME -> setup is offered
    assert needs_first_run_setup(prefs_path) is True

    # Dismissing skips setup without writing a provider
    dismiss_first_run_setup(prefs_path)
    assert needs_first_run_setup(prefs_path) is False

    # Existing user with a saved provider -> setup is optional (not prompted)
    prefs_existing = tmp_path / "existing.json"
    UserPrefs({"selected_model_provider": "lm_studio"}, path=prefs_existing).save()
    assert needs_first_run_setup(prefs_existing) is False


def test_fresh_home_ollama_setup_succeeds_and_creates_disposable_sample(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prefs_path = tmp_path / "prefs.json"
    monkeypatch.setenv("CODINGAGENT_PREFS", str(prefs_path))

    def fake_probe(provider: str, url: str, timeout: float):
        assert is_loopback_url(url)
        if provider == "ollama":
            return True, ["qwen3.5:9b", "llama-4-scout"], 32768, 4.2
        return False, [], None, None

    def fake_exchange(url: str, ptype: str, model: str, schemas: list, timeout: float):
        assert is_loopback_url(url)
        assert ptype == "ollama"
        assert model == "qwen3.5:9b"
        assert len(schemas) == 1
        return True, None

    outcome = run_local_setup_pipeline(
        commit=True,
        create_sample=True,
        sample_base_dir=tmp_path / "samples",
        probe_fn=fake_probe,
        exchange_fn=fake_exchange,
        prefs_path=prefs_path,
    )

    assert outcome["ok"] is True
    assert outcome["selected"] == {
        "provider": "ollama",
        "model": "qwen3.5:9b",
        "endpoint": "http://127.0.0.1:11434",
    }
    assert [s["step"] for s in outcome["steps"]] == [
        "discover",
        "model",
        "capacity",
        "tool_exchange",
    ]
    assert outcome["route"]["provider"]["value"] == "ollama"
    assert outcome["route"]["model"]["value"] == "qwen3.5:9b"
    assert outcome["route"]["destination"]["value"] == "local"

    # Saved prefs match and setup is no longer marked needed
    assert needs_first_run_setup(prefs_path) is False
    saved = json.loads(prefs_path.read_text(encoding="utf-8"))
    assert saved["selected_model_provider"] == "ollama"
    assert saved["selected_model_name"] == "qwen3.5:9b"
    assert saved["providers"]["ollama"]["base_url"] == "http://127.0.0.1:11434"

    # Disposable sample workspace exists outside user's repo with real files
    sample = outcome["sample"]
    assert sample is not None
    sample_dir = Path(sample["workdir"])
    assert (sample_dir / "calculator.py").is_file()
    assert (sample_dir / "test_calculator.py").is_file()


def test_wrong_port_and_too_small_context_fail_clearly_and_preserve_prior_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prefs_path = tmp_path / "prefs.json"
    monkeypatch.setenv("CODINGAGENT_PREFS", str(prefs_path))
    UserPrefs(
        {
            "selected_model_provider": "lm_studio",
            "selected_model_name": "qwen/qwen3.5-9b",
            "providers": {"lm_studio": {"base_url": "http://127.0.0.1:1234/v1"}},
        },
        path=prefs_path,
    ).save()
    prior_bytes = prefs_path.read_bytes()

    # Case 1: wrong port -> fails at discover with server_stopped remedy
    wrong_port = run_local_setup_pipeline(
        provider="ollama",
        endpoint="http://127.0.0.1:19999",
        probe_fn=lambda p, u, t: (False, [], None, None),
        prefs_path=prefs_path,
    )
    assert wrong_port["ok"] is False
    assert wrong_port["failed_step"] == "discover"
    assert wrong_port["code"] == "server_stopped"
    assert "ollama serve" in wrong_port["remedy"]
    assert prefs_path.read_bytes() == prior_bytes

    # Case 2: reachable server with no installed models -> fails at model
    no_models = run_local_setup_pipeline(
        provider="ollama",
        endpoint="http://127.0.0.1:11434",
        probe_fn=lambda p, u, t: (True, [], None, 2.0),
        prefs_path=prefs_path,
    )
    assert no_models["ok"] is False
    assert no_models["failed_step"] == "model"
    assert no_models["code"] == "missing_model"
    assert "ollama pull" in no_models["remedy"]
    assert prefs_path.read_bytes() == prior_bytes

    # Case 3: too-small context (2048 < 8192) -> fails at capacity, preserves prior route
    tiny_ctx = run_local_setup_pipeline(
        provider="ollama",
        endpoint="http://127.0.0.1:11434",
        min_context=8192,
        probe_fn=lambda p, u, t: (True, ["qwen3.5:9b"], 2048, 2.5),
        prefs_path=prefs_path,
    )
    assert tiny_ctx["ok"] is False
    assert tiny_ctx["failed_step"] == "capacity"
    assert tiny_ctx["code"] == "insufficient_context"
    assert "8,192" in tiny_ctx["remedy"]
    assert prefs_path.read_bytes() == prior_bytes

    # Case 4: retry with healthy context -> succeeds and updates prefs
    healthy = run_local_setup_pipeline(
        provider="ollama",
        endpoint="http://127.0.0.1:11434",
        min_context=8192,
        probe_fn=lambda p, u, t: (True, ["qwen3.5:9b"], 16384, 2.5),
        exchange_fn=lambda *a: (True, None),
        prefs_path=prefs_path,
    )
    assert healthy["ok"] is True
    assert json.loads(prefs_path.read_text(encoding="utf-8"))["selected_model_provider"] == "ollama"


def test_local_only_path_makes_zero_external_requests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prefs_path = tmp_path / "prefs.json"
    monkeypatch.setenv("CODINGAGENT_PREFS", str(prefs_path))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    external_calls: list[str] = []

    def guarded_request(url: str, *args, **kwargs):
        if not is_loopback_url(url):
            external_calls.append(url)
            raise AssertionError(f"Unexpected external request from local setup: {url}")
        raise ConnectionError("offline loopback")

    with (
        patch("requests.get", side_effect=guarded_request),
        patch("requests.post", side_effect=guarded_request),
    ):
        # Default loopback discovery never touches external hosts
        _, disc = discover_loopback_runtimes(timeout=0.05)
        assert disc.ok is False
        assert disc.code == "server_stopped"

        # Passing an external URL to local discovery is blocked without calling requests
        _, blocked = discover_loopback_runtimes(
            endpoints=[("ollama", "https://remote.example.com:11434")],
            timeout=0.05,
        )
        assert blocked.ok is False
        assert blocked.code == "non_loopback_blocked"

        # Hosted check with missing credential gives remedy and makes ZERO network calls
        missing_hosted = check_hosted_provider(
            provider="gemini", test_connection=True, workdir=tmp_path
        )
        assert missing_hosted.ok is False
        assert missing_hosted.code == "missing_hosted_credential"
        assert missing_hosted.remedy

        # Hosted check with credential but test_connection=False also makes ZERO calls
        UserPrefs(
            {"providers": {"gemini": {"api_key": "sk-test-only"}}}, path=prefs_path
        ).save()
        untested_hosted = check_hosted_provider(
            provider="gemini", test_connection=False, workdir=tmp_path
        )
        assert untested_hosted.ok is True
        assert untested_hosted.data["tested"] is False

    assert external_calls == []

    # Opt-in hosted connectivity test runs ONLY when explicitly requested with credential
    tested_urls: list[str] = []
    tested_hosted = check_hosted_provider(
        provider="gemini",
        test_connection=True,
        probe_fn=lambda p, u: (tested_urls.append(u) or True, None),
        workdir=tmp_path,
    )
    assert tested_hosted.ok is True
    assert tested_hosted.data["tested"] is True
    assert len(tested_urls) == 1


def test_setup_cli_subcommand_json_and_skip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    prefs_path = tmp_path / "prefs.json"
    monkeypatch.setenv("CODINGAGENT_PREFS", str(prefs_path))

    args = _parse_args(["setup", "--skip", "--json"])
    assert args.subcommand == "setup"
    assert setup_cmd.run_setup(args) == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {"ok": True, "skipped": True}
    assert needs_first_run_setup(prefs_path) is False


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [(80, 24), (120, 40)])
async def test_tui_setup_screen_keyboard_retry_and_start_sample(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, size: tuple[int, int]
) -> None:
    from src.core.inference.provider_manager import ProviderManager as _PM
    from tui.tui_src.ui._bridge_ui_services import BridgeUiServicesMixin
    from tui.tui_src.ui.app import AgentApp
    from tui.tui_src.ui.features.setup.screen import SetupScreen

    prefs_path = tmp_path / "prefs.json"
    monkeypatch.setenv("CODINGAGENT_PREFS", str(prefs_path))
    monkeypatch.setattr(_PM, "probe_providers", lambda self, providers=None: None)

    UserPrefs(
        {
            "selected_model_provider": "lm_studio",
            "selected_model_name": "qwen/qwen3.5-9b",
        },
        path=prefs_path,
    ).save()
    prior_bytes = prefs_path.read_bytes()

    verify_calls: list[dict] = []
    sample_started: list[dict] = []

    class FakeSetupServices:
        @staticmethod
        def format_active_route_summary(wdir=None) -> str:
            return BridgeUiServicesMixin.format_active_route_summary(wdir)

        @staticmethod
        def discover_local_setup_runtimes(endpoint=None, provider=None):
            if endpoint == "http://127.0.0.1:19999":
                return (
                    [
                        {
                            "provider": "ollama",
                            "endpoint": endpoint,
                            "online": False,
                            "models": [],
                            "served_context": None,
                        }
                    ],
                    {
                        "step": "discover",
                        "ok": False,
                        "code": "server_stopped",
                        "detail": "No reachable local runtime found.",
                        "remedy": "Start Ollama with `ollama serve`, then retry.",
                    },
                )
            if endpoint == "http://127.0.0.1:11435":
                return (
                    [
                        {
                            "provider": "ollama",
                            "endpoint": endpoint,
                            "online": True,
                            "models": ["qwen3.5:9b"],
                            "served_context": 2048,
                        }
                    ],
                    {"step": "discover", "ok": True, "detail": "Found ollama (tiny ctx)"},
                )
            return (
                [
                    {
                        "provider": "ollama",
                        "endpoint": "http://127.0.0.1:11434",
                        "online": True,
                        "models": ["qwen3.5:9b"],
                        "served_context": 32768,
                    }
                ],
                {"step": "discover", "ok": True, "detail": "Found ollama (http://127.0.0.1:11434)"},
            )

        @staticmethod
        def verify_local_setup_route(**kwargs):
            verify_calls.append(kwargs)
            if (kwargs.get("served_context") or 0) < 8192:
                return {
                    "ok": False,
                    "failed_step": "capacity",
                    "code": "insufficient_context",
                    "detail": "Served context 2,048 is below 8,192.",
                    "remedy": "Increase context window to at least 8,192 tokens, then retry.",
                }
            return {
                "ok": True,
                "failed_step": "",
                "code": "",
                "detail": "Capacity OK (32,768 tokens) and minimal tool exchange passed.",
                "remedy": "",
            }

        @staticmethod
        def commit_local_setup_route(**kwargs):
            return BridgeUiServicesMixin.commit_local_setup_route(**kwargs)

        @staticmethod
        def create_disposable_setup_sample():
            return create_disposable_sample(base_dir=tmp_path / "samples").to_dict()

        @staticmethod
        def dismiss_first_run_setup():
            return BridgeUiServicesMixin.dismiss_first_run_setup()

    app = AgentApp(working_dir=tmp_path)
    async with app.run_test(size=size) as pilot:
        modal = SetupScreen(
            working_dir=tmp_path,
            services=FakeSetupServices,
            on_start_sample=sample_started.append,
        )
        await app.push_screen(modal)
        await pilot.pause()

        # 1. Wrong port fails clearly at discover and keeps prior route intact
        modal.query_one("#setup_endpoint_input", Input).value = "http://127.0.0.1:19999"
        await pilot.pause()  # Deliver Input.Changed before requesting discovery.
        modal.query_one("#setup_discover_btn", Button).press()
        await pilot.pause()
        status_text = str(modal.query_one("#setup_status", Static).render())
        assert "discover" in status_text
        assert "ollama serve" in status_text
        assert modal.query_one("#setup_save_btn", Button).disabled is True
        assert prefs_path.read_bytes() == prior_bytes

        # 2. Too-small context fails clearly at capacity and keeps prior route intact
        modal.query_one("#setup_endpoint_input", Input).value = "http://127.0.0.1:11435"
        await pilot.pause()
        modal.query_one("#setup_discover_btn", Button).press()
        await pilot.pause()
        modal.query_one("#setup_verify_btn", Button).press()
        await pilot.pause()
        status_text = str(modal.query_one("#setup_status", Static).render())
        assert "capacity" in status_text
        assert "8,192" in status_text
        assert modal.query_one("#setup_save_btn", Button).disabled is True
        assert prefs_path.read_bytes() == prior_bytes

        # 3. Retry with healthy loopback Ollama -> verify -> Save & Start Sample
        modal.query_one("#setup_endpoint_input", Input).value = ""
        await pilot.pause()
        modal.query_one("#setup_discover_btn", Button).press()
        await pilot.pause()
        modal.query_one("#setup_verify_btn", Button).press()
        await pilot.pause()
        assert modal.query_one("#setup_sample_btn", Button).disabled is False

        modal.query_one("#setup_sample_btn", Button).press()
        await pilot.pause()

        assert app.screen is not modal
        saved = json.loads(prefs_path.read_text(encoding="utf-8"))
        assert saved["selected_model_provider"] == "ollama"
        assert saved["selected_model_name"] == "qwen3.5:9b"
        assert len(sample_started) == 1
        assert Path(sample_started[0]["workdir"]).is_dir()


def test_ollama_tool_exchange_passes_num_ctx_to_avoid_4096_warm_load(monkeypatch):
    """Setup's Ollama tool-exchange probe passes num_ctx so Ollama does not load at 4096."""
    from src.cli import doctor_cmd
    from src.core.inference import local_setup

    captured: list[dict] = []

    class _FakeResp:
        status_code = 200
        text = "{}"

        def json(self):
            return {"message": {"content": "READY"}}

    def _fake_post(url, json=None, timeout=None, **kwargs):
        captured.append({"url": url, "json": json, "timeout": timeout})
        return _FakeResp()

    monkeypatch.setattr(doctor_cmd.requests, "post", _fake_post)

    res = local_setup.test_minimal_tool_exchange(
        provider="ollama",
        model="qwen3.5:9b",
        endpoint="http://127.0.0.1:11434",
        num_ctx=16384,
    )
    assert res.ok is True
    assert len(captured) == 1
    assert captured[0]["url"].endswith("/api/chat")
    assert captured[0]["json"]["options"]["num_ctx"] == 16384
