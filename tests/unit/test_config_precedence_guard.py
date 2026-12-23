"""Guards for the single workspace config path/precedence chain."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.config_hot_reload import ConfigReloader
from src.core.config_loader import (
    add_workspace_mcp_server,
    get_workspace_config_path,
    resolve_project_config_paths,
)
from src.core.orchestration import project_settings


@pytest.fixture
def custom_context(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "src.tools.tools_config.get_context_dir_name", lambda: ".agent-test"
    )


def test_resolver_returns_canonical_order_including_settings(
    tmp_path: Path, custom_context: None
) -> None:
    paths = resolve_project_config_paths(tmp_path)

    assert paths[2:] == [
        tmp_path / ".agent-test" / "config.json",
        tmp_path / ".agent-test" / "config.local.json",
        tmp_path / ".agent-test" / "settings.json",
        tmp_path / ".agent-test" / "settings.local.json",
    ]


def test_resolver_supports_filtered_layers_and_legacy_context(
    tmp_path: Path, custom_context: None
) -> None:
    workspace_only = resolve_project_config_paths(
        tmp_path,
        include_bundled=False,
        include_user=False,
        include_settings=False,
    )
    assert workspace_only == [
        tmp_path / ".agent-test" / "config.json",
        tmp_path / ".agent-test" / "config.local.json",
    ]

    with_legacy = resolve_project_config_paths(
        tmp_path,
        include_bundled=False,
        include_user=False,
        include_legacy=True,
    )
    assert with_legacy[-1] == tmp_path / ".codingAgent" / "settings.local.json"


def test_project_settings_uses_resolver_and_settings_win(
    tmp_path: Path, custom_context: None
) -> None:
    context_dir = tmp_path / ".agent-test"
    context_dir.mkdir()
    (context_dir / "config.json").write_text(
        json.dumps({"model": "from-config", "maxTurns": 10}), encoding="utf-8"
    )
    (context_dir / "settings.json").write_text(
        json.dumps({"model": "from-settings"}), encoding="utf-8"
    )

    settings = project_settings.load_project_settings(tmp_path, trusted=True)

    assert settings.model == "from-settings"
    assert settings.max_turns == 10


def test_reloader_watches_settings_from_canonical_chain(tmp_path: Path) -> None:
    settings_file = tmp_path / ".codingAgent" / "settings.json"
    settings_file.parent.mkdir()
    settings_file.write_text(json.dumps({"model": "watched"}), encoding="utf-8")

    watched = ConfigReloader._get_watched_paths(SimpleNamespace(_workdir=tmp_path))

    assert settings_file in watched


def test_cli_status_uses_canonical_chain(
    tmp_path: Path, custom_context: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.cli.status_cmd import _route

    monkeypatch.setenv("CODINGAGENT_PREFS", str(tmp_path / "prefs.json"))
    context_dir = tmp_path / ".agent-test"
    context_dir.mkdir()
    settings_path = context_dir / "settings.json"
    settings_path.write_text(
        json.dumps({"default_provider": "custom", "model": "status-model"}),
        encoding="utf-8",
    )

    route = _route(str(tmp_path), trusted=True)
    ignored_by_key = {item.key: item for item in route.ignored}

    assert "default_provider" in ignored_by_key
    assert "model" in ignored_by_key
    assert ignored_by_key["default_provider"].source == str(settings_path)
    assert ignored_by_key["model"].source == str(settings_path)


def test_workspace_writer_and_mcp_reader_share_resolver(
    tmp_path: Path, custom_context: None
) -> None:
    from src.core.config_loader import get_mcp_servers

    expected = tmp_path / ".agent-test" / "config.json"
    assert get_workspace_config_path(tmp_path) == expected

    written = add_workspace_mcp_server("shared", ["npx", "srv"], tmp_path)
    assert written == expected

    servers = {s["name"]: s for s in get_mcp_servers(working_dir=tmp_path)}
    assert servers["shared"]["cmd"] == ["npx", "srv"]
    assert servers["shared"]["source"] == "workspace"


def test_cli_init_and_validate_follow_canonical_context(
    tmp_path: Path, custom_context: None, capsys: pytest.CaptureFixture[str]
) -> None:
    from src.cli.init_cmd import run_init, run_validate_config

    assert run_init(str(tmp_path), False) == 0
    assert (tmp_path / ".agent-test" / "config.json").exists()
    assert not (tmp_path / ".codingAgent").exists()

    capsys.readouterr()
    assert run_validate_config(str(tmp_path)) == 0
    # The CLI prints platform-native path separators (backslashes on
    # Windows); normalize before asserting on the canonical relative path.
    assert ".agent-test/config.json" in capsys.readouterr().out.replace("\\", "/")
