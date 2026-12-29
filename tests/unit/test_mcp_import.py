"""MCP-2 (day D9): paste or import a configuration.

The JSON that the makers of servers publish (`mcpServers`), or the servers
of Claude Code, Claude Desktop, OpenCode, VS Code and Cursor, can be read —
the other tools' files are read, never changed. Comments and trailing
commas are common in those files. A list is shown, the user picks, and
nothing is taken over without the choice. Secret values in the text go to
the key store and are replaced by their names.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import List

import pytest

from src.core.mcp.import_config import (
    discover_config_files,
    import_candidates,
    parse_jsonc,
    protect_secrets,
    take_over,
)

# Fabricated values; none of them is a real key.
_FAKE_TOKEN = "tok_abc123notreal0123456789"
_FAKE_OTHER = "another_not_real_value"


@pytest.fixture(autouse=True)
def _isolated_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No real user config leaks into the test; as in the phase-3 tests."""
    user_cfg = tmp_path / "user-config.json"
    monkeypatch.setattr("src.core.config_loader._USER_CONFIG", user_cfg)
    monkeypatch.setattr(
        "src.core.config_loader.get_user_config_path", lambda: user_cfg
    )
    monkeypatch.setattr(
        "src.core.config_loader._BUNDLED_DEFAULTS", tmp_path / "none.json"
    )

_CLAUDE_TEXT = json.dumps(
    {
        "mcpServers": {
            "fs": {
                "command": "npx",
                "args": ["-y", "@modelcontextprotocol/server-filesystem", "/tmp"],
            },
            "api": {
                "type": "http",
                "url": "https://example.com/mcp",
                "headers": {"Authorization": f"Bearer {_FAKE_TOKEN}"},
            },
        }
    }
)

_OPENCODE_TEXT = json.dumps(
    {
        "mcp": {
            "local-one": {
                "type": "local",
                "command": ["npx", "-y", "some-server"],
                "environment": {"GITHUB_TOKEN": _FAKE_TOKEN},
            },
            "remote-one": {"type": "remote", "url": "https://example.org/mcp"},
        }
    }
)

_VSCODE_TEXT = json.dumps(
    {
        "inputs": [{"id": "tok", "type": "promptString"}],
        "servers": {
            "vs-srv": {
                "type": "stdio",
                "command": "node",
                "args": ["server.js"],
                "env": {"API_TOKEN": "${input:tok}"},
            }
        },
    }
)


def _desktop_config_name() -> str:
    return "claude_desktop_config.json"


def _desktop_dir(home: Path) -> Path:
    if sys.platform == "win32":  # type: ignore[attr-defined]
        return home / "AppData" / "Roaming" / "Claude"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "Claude"
    return home / ".config" / "Claude"


# ── JSONC: comments and trailing commas ─────────────────────────────────────


def test_pasted_json_with_comments_and_trailing_commas_parses() -> None:
    text = """{
  // a line comment
  "mcpServers": {
    /* a block
       comment */
    "srv": {"command": "npx", "args": ["x"],},
  }
}"""
    doc = parse_jsonc(text)
    assert doc["mcpServers"]["srv"]["command"] == "npx"
    assert doc["mcpServers"]["srv"]["args"] == ["x"]


def test_comment_like_text_inside_strings_survives() -> None:
    value = "https://example.com/#anchor // not a comment"
    text = json.dumps({"mcpServers": {"srv": {"url": value, "args": ["}]", "a,b"]}}})
    doc = parse_jsonc(text)
    assert doc["mcpServers"]["srv"]["url"] == value
    assert doc["mcpServers"]["srv"]["args"] == ["}]", "a,b"]


def test_escaped_quotes_and_braces_inside_strings_survive() -> None:
    text = '{"mcpServers": {"srv": {"command": "echo \\"hi} {bye\\""}}}'
    doc = parse_jsonc(text)
    assert doc["mcpServers"]["srv"]["command"] == 'echo "hi} {bye"'


def test_broken_text_says_what_is_wrong() -> None:
    with pytest.raises(ValueError) as excinfo:
        parse_jsonc('{"mcpServers": {oops}}')
    message = str(excinfo.value)
    assert "JSON" in message
    assert "line 1" in message or "line" in message


# ── the shapes the makers publish ───────────────────────────────────────────


def test_claude_mcp_servers_shape_is_read(tmp_path: Path) -> None:
    candidates = import_candidates(tmp_path, text=_CLAUDE_TEXT)
    names = {c["name"] for c in candidates}
    assert names == {"fs", "api"}
    by_name = {c["name"]: c for c in candidates}
    assert by_name["fs"]["entry"]["cmd"][0] == "npx"
    assert by_name["api"]["entry"]["transport"] == "http"
    assert by_name["api"]["entry"]["url"] == "https://example.com/mcp"
    assert all(c["origin"] == "pasted" for c in candidates)


def test_opencode_shape_is_adapted(tmp_path: Path) -> None:
    candidates = import_candidates(tmp_path, text=_OPENCODE_TEXT)
    by_name = {c["name"]: c for c in candidates}
    local = by_name["local-one"]["entry"]
    assert local["cmd"] == ["npx", "-y", "some-server"]
    assert local["env"]["GITHUB_TOKEN"]  # the value travels (protected at write)
    assert by_name["remote-one"]["entry"]["url"] == "https://example.org/mcp"


def test_vscode_bare_servers_shape_is_read(tmp_path: Path) -> None:
    candidates = import_candidates(tmp_path, text=_VSCODE_TEXT)
    by_name = {c["name"]: c for c in candidates}
    entry = by_name["vs-srv"]["entry"]
    assert entry["cmd"] == ["node", "server.js"]
    # An ${input:...} reference is a name, not a secret; it stays.
    assert entry["env"]["API_TOKEN"] == "${input:tok}"


def test_workspace_folder_placeholder_is_interpolated(tmp_path: Path) -> None:
    text = json.dumps(
        {
            "mcpServers": {
                "srv": {
                    "command": "npx",
                    "args": ["server", "${workspaceFolder}/data"],
                }
            }
        }
    )
    candidates = import_candidates(tmp_path, text=text)
    entry = candidates[0]["entry"]
    resolved = str(tmp_path.resolve())
    assert entry["args"] and entry["args"][-1].endswith("data")
    assert resolved in entry["args"][-1]


def test_claude_json_global_and_project_servers(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    claude_json = {
        "mcpServers": {"global-srv": {"command": "npx", "args": ["g"]}},
        "projects": {
            str(project.resolve()): {
                "mcpServers": {"project-srv": {"command": "npx", "args": ["p"]}}
            },
            str((tmp_path / "other").resolve()): {
                "mcpServers": {"other-srv": {"command": "npx", "args": ["o"]}}
            },
        },
        "unrelated": True,
    }
    (home / ".claude.json").write_text(json.dumps(claude_json), encoding="utf-8")
    candidates = import_candidates(project, home=home)
    by_name = {c["name"]: c for c in candidates}
    assert "global-srv" in by_name
    assert "project-srv" in by_name
    assert "other-srv" not in by_name
    assert by_name["global-srv"]["origin"] == "claude-code"
    assert by_name["global-srv"]["entry"]["scope"] == "user"
    assert by_name["project-srv"]["entry"]["scope"] == "workspace"


# ── discovery: read the other tools' files, never change them ───────────────


def test_discovery_finds_each_products_file_and_never_writes(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    project = tmp_path / "project"
    (home / ".cursor").mkdir(parents=True)
    (home / ".claude.json").write_text(
        json.dumps({"mcpServers": {"c-srv": {"command": "c"}}}), encoding="utf-8"
    )
    (home / ".cursor" / "mcp.json").write_text(
        json.dumps({"mcpServers": {"cur-srv": {"command": "cur"}}}), encoding="utf-8"
    )
    desktop = _desktop_dir(home)
    desktop.mkdir(parents=True)
    (desktop / _desktop_config_name()).write_text(
        json.dumps({"mcpServers": {"d-srv": {"command": "d"}}}), encoding="utf-8"
    )
    (project / ".vscode").mkdir(parents=True)
    (project / ".vscode" / "mcp.json").write_text(
        json.dumps({"servers": {"v-srv": {"command": "v"}}}), encoding="utf-8"
    )
    opencode_dir = home / ".config" / "opencode"
    opencode_dir.mkdir(parents=True)
    (opencode_dir / "opencode.json").write_text(
        json.dumps({"mcp": {"o-srv": {"type": "local", "command": ["o"]}}}),
        encoding="utf-8",
    )

    found = discover_config_files(project, home=home)
    products = {product for product, _path in found}
    assert {"claude-code", "claude-desktop", "opencode", "vscode", "cursor"} <= products

    # The trap: read, never change. Content and mtime survive the import.
    before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for _p, path in found}
    time.sleep(0.01)
    candidates = import_candidates(project, home=home)
    after = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in before}
    assert before == after
    names = {c["name"] for c in candidates}
    assert {"c-srv", "cur-srv", "d-srv", "v-srv", "o-srv"} <= names


def test_missing_files_are_not_an_error(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    assert discover_config_files(project, home=home) == []
    assert import_candidates(project, home=home) == []


def test_desktop_config_is_found_where_the_platform_keeps_it(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    desktop = _desktop_dir(home)
    desktop.mkdir(parents=True)
    (desktop / _desktop_config_name()).write_text(
        json.dumps({"mcpServers": {"d-srv": {"command": "d"}}}), encoding="utf-8"
    )
    found = discover_config_files(tmp_path / "wd", home=home)
    assert ("claude-desktop", desktop / _desktop_config_name()) in found


# ── secrets go to the key store ─────────────────────────────────────────────


def test_secret_env_values_go_to_the_key_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.core.mcp import import_config

    monkeypatch.setattr(
        import_config, "_protect", lambda text: "dpapi:MARK-" + text[:4]
    )
    entry = {
        "name": "srv",
        "env": {
            "GITHUB_TOKEN": _FAKE_TOKEN,
            "HOME_PATH": "/tmp",
            "OTHER_KEY": "${SOME_ENV}",
            "ALREADY": "dpapi:existing",
        },
    }
    out = protect_secrets(entry)
    assert out["env"]["GITHUB_TOKEN"] == "dpapi:MARK-tok_"
    assert out["env"]["HOME_PATH"] == "/tmp"
    assert out["env"]["OTHER_KEY"] == "${SOME_ENV}"
    assert out["env"]["ALREADY"] == "dpapi:existing"
    # The input entry is not mutated.
    assert entry["env"]["GITHUB_TOKEN"] == _FAKE_TOKEN


def test_secret_env_key_names_are_protected_whatever_the_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.core.mcp import import_config

    monkeypatch.setattr(import_config, "_protect", lambda text: "dpapi:MARK")
    out = protect_secrets(
        {"name": "srv", "env": {"CLIENT_SECRET": "plain-looking value"}}
    )
    assert out["env"]["CLIENT_SECRET"] == "dpapi:MARK"


def test_auth_token_is_protected_and_the_user_is_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.core.mcp import import_config

    monkeypatch.setattr(import_config, "_protect", lambda text: "dpapi:MARK")
    out = protect_secrets(
        {
            "name": "srv",
            "auth": {"type": "basic", "user": "jenkins-user", "token": _FAKE_TOKEN},
        }
    )
    assert out["auth"]["token"] == "dpapi:MARK"
    assert out["auth"]["user"] == "jenkins-user"


def test_authorization_header_value_is_protected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.core.mcp import import_config

    monkeypatch.setattr(import_config, "_protect", lambda text: "dpapi:MARK")
    out = protect_secrets(
        {
            "name": "srv",
            "headers": {
                "Authorization": f"Bearer {_FAKE_TOKEN}",
                "X-Trace-Id": "abc123",
            },
        }
    )
    assert out["headers"]["Authorization"] == "dpapi:MARK"
    assert out["headers"]["X-Trace-Id"] == "abc123"


def test_imported_candidates_carry_protected_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.core.mcp import import_config

    monkeypatch.setattr(
        import_config, "_protect", lambda text: "dpapi:MARK-" + text[:4]
    )
    text = json.dumps(
        {
            "mcpServers": {
                "srv": {
                    "command": "npx",
                    "args": ["x"],
                    "env": {"API_TOKEN": _FAKE_TOKEN},
                }
            }
        }
    )
    candidates = import_candidates(tmp_path, text=text)
    entry = candidates[0]["entry"]
    assert entry["env"]["API_TOKEN"] == "dpapi:MARK-tok_"


# ── the user picks; nothing arrives without the choice ──────────────────────


def _configured_names(project: Path) -> List[str]:
    from src.core.config_loader import get_mcp_servers

    servers = get_mcp_servers(working_dir=project)
    return sorted(str(s.get("name")) for s in servers if isinstance(s, dict))


def test_no_selection_takes_nothing_over(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    candidates = import_candidates(project, text=_CLAUDE_TEXT)
    result = take_over(candidates, [], workdir=project)
    assert result["taken_over"] == []
    assert _configured_names(project) == []


def test_only_the_selected_names_are_written(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    candidates = import_candidates(project, text=_CLAUDE_TEXT)
    result = take_over(candidates, ["fs"], scope="workspace", workdir=project)
    assert result["taken_over"] == ["fs"]
    assert result["unknown"] == []
    assert _configured_names(project) == ["fs"]


def test_unknown_selection_names_are_reported(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    candidates = import_candidates(project, text=_CLAUDE_TEXT)
    result = take_over(candidates, ["fs", "nosuch"], workdir=project)
    assert result["taken_over"] == ["fs"]
    assert result["unknown"] == ["nosuch"]
    assert _configured_names(project) == ["fs"]


def test_already_configured_is_marked(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    from src.core.config_loader import upsert_mcp_server

    upsert_mcp_server(
        "fs", {"cmd": ["old"], "scope": "workspace"}, scope="workspace", workdir=project
    )
    candidates = import_candidates(project, text=_CLAUDE_TEXT)
    by_name = {c["name"]: c for c in candidates}
    assert by_name["fs"]["already_configured"] is True
    assert by_name["api"]["already_configured"] is False


def test_config_errors_are_shown_not_swallowed(tmp_path: Path) -> None:
    text = json.dumps(
        {"mcpServers": {"srv": {"command": "npx", "args": ["x"], "mystery": 1}}}
    )
    candidates = import_candidates(tmp_path, text=text)
    assert candidates[0]["entry"]["config_error"]


# ── the CLI shows the list; the user picks; headless needs --yes ────────────


def _run_cli(argv: List[str]) -> int:
    from src.main import main

    return main(argv)


def test_cli_import_lists_candidates_and_writes_the_selected(
    tmp_path: Path, capsys
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    rc = _run_cli(
        [
            "mcp", "--workdir", str(project), "import",
            "--text", _CLAUDE_TEXT,
            "--select", "fs",
            "--scope", "workspace",
            "--yes",
        ]
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert "fs" in out and "api" in out  # the list shows both
    assert _configured_names(project) == ["fs"]
    assert _FAKE_TOKEN not in out  # values never print


def test_cli_import_from_file_reads_the_file(tmp_path: Path, capsys) -> None:
    project = tmp_path / "project"
    project.mkdir()
    source = tmp_path / "imported.json"
    source.write_text(_CLAUDE_TEXT, encoding="utf-8")
    rc = _run_cli(
        [
            "mcp", "--workdir", str(project), "import",
            "--from", str(source),
            "--select", "api",
            "--scope", "workspace",
            "--yes",
        ]
    )
    assert rc == 0
    assert _configured_names(project) == ["api"]
    assert source.read_text(encoding="utf-8") == _CLAUDE_TEXT


def test_cli_import_dry_run_writes_nothing(tmp_path: Path, capsys) -> None:
    project = tmp_path / "project"
    project.mkdir()
    rc = _run_cli(
        [
            "mcp", "--workdir", str(project), "import",
            "--text", _CLAUDE_TEXT,
            "--select", "fs",
            "--scope", "workspace",
            "--dry-run",
        ]
    )
    assert rc == 0
    assert _configured_names(project) == []


def test_cli_import_headless_without_yes_fails(tmp_path: Path, capsys) -> None:
    project = tmp_path / "project"
    project.mkdir()
    rc = _run_cli(
        [
            "mcp", "--workdir", str(project), "import",
            "--text", _CLAUDE_TEXT,
            "--select", "fs",
            "--scope", "workspace",
        ]
    )
    assert rc != 0
    assert _configured_names(project) == []


def test_cli_import_without_selection_writes_nothing(
    tmp_path: Path, capsys
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    rc = _run_cli(
        [
            "mcp", "--workdir", str(project), "import",
            "--text", _CLAUDE_TEXT,
        ]
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert "fs" in out  # the list is shown
    assert _configured_names(project) == []
