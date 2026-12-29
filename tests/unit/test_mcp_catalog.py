"""N6 (part of MCP-1): MCP server suggestions are right.

The form checks need no network: they pin the shape of the catalog
(src/config/mcp/presets/catalog.json).  Whether a package still exists
and is maintained is asked by scripts/check_mcp_catalog.py, which is not
part of the tests.

Facts pinned here, measured on 2026-12-29:
- npm has no package "@modelcontextprotocol/server-time" (registry 404);
  the time server is PyPI "mcp-server-time", run with uvx like git and
  fetch.
- npm "@modelcontextprotocol/server-github" says "Archived and
  unmaintained; no security guarantees".  The official way is the
  remote server at https://api.githubcopilot.com/mcp/ with the
  X-MCP-Toolsets and X-MCP-Readonly headers (the README and
  docs/remote-server.md of github/github-mcp-server).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Tuple

import pytest

from src.cli.mcp_presets import enforce_no_literal_secrets, load_catalog

CATALOG_PATH = (
    Path(__file__).resolve().parents[2] / "src" / "config" / "mcp" / "presets" / "catalog.json"
)

#: The programs a catalog entry may start with.
KNOWN_PROGRAMS = frozenset({"npx", "uvx"})


def _entries() -> List[Tuple[str, Dict[str, object]]]:
    """Every preset with its own entry (aliases and aggregates excluded)."""
    presets = load_catalog().get("presets", {})
    out: List[Tuple[str, Dict[str, object]]] = []
    for name, preset in presets.items():
        entry = preset.get("entry") if isinstance(preset, dict) else None
        if isinstance(entry, dict):
            out.append((name, entry))
    return out


def test_the_catalog_is_valid_json_with_format_version_one() -> None:
    data = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    assert data["format_version"] == 1
    presets = data["presets"]
    assert isinstance(presets, dict) and presets


def test_every_stdio_entry_starts_with_a_known_program_and_package() -> None:
    checked = 0
    for name, entry in _entries():
        cmd = entry.get("cmd")
        if not cmd:
            continue
        checked += 1
        assert isinstance(cmd, list) and cmd, name
        assert cmd[0] in KNOWN_PROGRAMS, f"{name}: {cmd[0]}"
        if cmd[0] == "npx":
            assert cmd[1] == "-y", name
            package = cmd[2] if len(cmd) > 2 else ""
        else:
            package = cmd[1] if len(cmd) > 1 else ""
        assert package and not package.startswith("-"), f"{name}: no package name in {cmd}"
    assert checked >= 5, "the catalog has stdio entries to check"


def test_every_entry_declares_read_only() -> None:
    for name, entry in _entries():
        assert isinstance(entry.get("readOnly"), bool), name


def test_no_secret_value_is_stored_in_the_catalog() -> None:
    for name, entry in _entries():
        assert enforce_no_literal_secrets(entry) is None, name
    # The raw file holds no secret-looking value either.
    raw = CATALOG_PATH.read_text(encoding="utf-8").lower()
    for needle in ("ghp_", "github_pat_", "sk-", '"secret"'):
        assert needle not in raw, needle


def test_the_time_preset_uses_uvx_mcp_server_time() -> None:
    # npm has no @modelcontextprotocol/server-time (registry 404, measured
    # 2026-12-29); the server is PyPI mcp-server-time, run with uvx like
    # git and fetch.
    preset = load_catalog()["presets"]["time"]
    entry = preset["entry"]
    assert entry["cmd"][:2] == ["uvx", "mcp-server-time"]
    assert "@modelcontextprotocol/server-time" not in json.dumps(preset)


def test_the_github_read_preset_is_the_official_remote_read_only_server() -> None:
    # npm @modelcontextprotocol/server-github is "Archived and unmaintained"
    # (measured 2026-12-29).  The official way is the remote server with
    # the X-MCP-Toolsets and X-MCP-Readonly headers (the README and
    # docs/remote-server.md of github/github-mcp-server).
    preset = load_catalog()["presets"]["github-read"]
    entry = preset["entry"]
    assert entry["transport"] == "http"
    assert entry["url"] == "https://api.githubcopilot.com/mcp/"
    assert entry["readOnly"] is True
    headers = entry.get("headers") or {}
    assert headers.get("X-MCP-Readonly") == "true"
    assert headers.get("X-MCP-Toolsets") == "repos,issues,pull_requests"
    assert entry.get("bearerTokenEnvVar") == "GITHUB_PERSONAL_ACCESS_TOKEN"
    assert not entry.get("cmd"), "the archived npm package is gone"
    assert "@modelcontextprotocol/server-github" not in json.dumps(preset)


def test_nothing_is_enabled_on_a_fresh_installation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The catalog is a suggestion list; a fresh installation starts with no
    # MCP servers at all, enabled or otherwise.
    from src.core.config_loader import get_mcp_servers

    data = tmp_path / "data"
    home = tmp_path / "home"
    project = tmp_path / "project"
    for folder in (data, home, project):
        folder.mkdir()
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(data))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    assert get_mcp_servers(working_dir=project) == []


def test_the_common_preset_only_includes_read_only_presets() -> None:
    presets = load_catalog()["presets"]
    common = presets["common"]
    includes = common.get("includes")
    assert isinstance(includes, list) and includes
    for child in includes:
        entry = presets[child].get("entry") or {}
        assert entry.get("readOnly") is True, child
