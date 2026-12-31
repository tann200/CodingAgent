"""tests/unit/test_mcp_registry_search.py — MCP-5: search the official registry.

``registry.modelcontextprotocol.io`` is searched by name, only when the user
searches.  A result fills the MCP-1 form — the maker, the source and the
command of every server the registry lists.  Being listed says nothing about
safety, so nothing is hidden.  No connection to the registry is an ordinary
message, not an exception.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import pytest


def _server(
    name: str,
    *,
    repository: Dict[str, Any] | None = None,
    packages: List[Dict[str, Any]] | None = None,
    remotes: List[Dict[str, Any]] | None = None,
    version: str = "1.0.0",
    status: str = "active",
) -> Dict[str, Any]:
    """One registry record, in the shape of ``GET /v0.1/servers``."""
    server: Dict[str, Any] = {
        "name": name,
        "description": f"the {name} server",
        "version": version,
    }
    if repository is not None:
        server["repository"] = repository
    if packages is not None:
        server["packages"] = packages
    if remotes is not None:
        server["remotes"] = remotes
    return {
        "server": server,
        "_meta": {
            "io.modelcontextprotocol.registry/official": {
                "status": status,
                "isLatest": True,
            }
        },
    }


def _npm(identifier: str, **kwargs: Any) -> Dict[str, Any]:
    package: Dict[str, Any] = {
        "registryType": "npm",
        "identifier": identifier,
        "version": "1.0.0",
        "transport": {"type": "stdio"},
    }
    package.update(kwargs)
    return package


class _FakeFetch:
    """Stands in for ``_fetch_json``: canned pages, recorded URLs."""

    def __init__(self, pages: List[Dict[str, Any]]) -> None:
        self.pages = pages
        self.urls: List[str] = []

    def __call__(self, url: str, timeout: int = 15) -> Dict[str, Any]:
        self.urls.append(url)
        index = min(len(self.urls) - 1, len(self.pages) - 1)
        return self.pages[index]


def _page(records: List[Dict[str, Any]], next_cursor: str | None = None) -> Dict[str, Any]:
    metadata: Dict[str, Any] = {"count": len(records)}
    if next_cursor is not None:
        metadata["nextCursor"] = next_cursor
    return {"servers": records, "metadata": metadata}


@pytest.fixture
def fake_fetch(monkeypatch: pytest.MonkeyPatch):
    """Replace the fetch seam; the helper returns the recorder."""
    import src.core.mcp.registry_search as registry_search

    holder: Dict[str, _FakeFetch] = {}

    def install(pages: List[Dict[str, Any]]) -> _FakeFetch:
        fake = _FakeFetch(pages)
        monkeypatch.setattr(registry_search, "_fetch_json", fake)
        holder["fake"] = fake
        return fake

    return install


# --------------------------------------------------------------------------
# The search itself: the URL, the filters, the pagination.
# --------------------------------------------------------------------------


def test_the_search_goes_to_the_official_registry_with_the_latest_filter(
    fake_fetch,
) -> None:
    from src.core.mcp.registry_search import search_registry

    fake = fake_fetch([_page([_server("io.github.alice/filesystem", packages=[_npm("fs-mcp")])])])
    result = search_registry("filesystem")
    assert result["status"] == "ok"
    assert len(fake.urls) == 1
    url = fake.urls[0]
    assert url.startswith("https://registry.modelcontextprotocol.io/v0.1/servers")
    assert "search=filesystem" in url
    assert "version=latest" in url


def test_a_result_carries_the_maker_the_source_and_the_command(
    fake_fetch,
) -> None:
    from src.core.mcp.registry_search import search_registry

    fake_fetch(
        [
            _page(
                [
                    _server(
                        "com.pulsemcp/remote-filesystem",
                        repository={
                            "url": "https://github.com/pulsemcp/mcp-servers",
                            "source": "github",
                        },
                        packages=[_npm("remote-filesystem-mcp-server")],
                    )
                ]
            )
        ]
    )
    result = search_registry("filesystem")
    entry = result["results"][0]
    assert entry["name"] == "com.pulsemcp/remote-filesystem"
    assert entry["maker"] == "https://github.com/pulsemcp/mcp-servers"
    assert entry["source"] == "github"
    assert entry["command"] == "npx -y remote-filesystem-mcp-server"
    assert "mcp add" in entry["add"]
    assert "remote-filesystem-mcp-server" in entry["add"]


def test_a_pypi_server_becomes_a_uvx_command(fake_fetch) -> None:
    from src.core.mcp.registry_search import search_registry

    fake_fetch(
        [
            _page(
                [
                    _server(
                        "io.github.alice/py-server",
                        packages=[
                            {
                                "registryType": "pypi",
                                "identifier": "alice-mcp-server",
                                "version": "1.0.0",
                                "transport": {"type": "stdio"},
                            }
                        ],
                    )
                ]
            )
        ]
    )
    result = search_registry("alice")
    entry = result["results"][0]
    assert entry["command"] == "uvx alice-mcp-server"


def test_a_remote_server_fills_the_address_form(fake_fetch) -> None:
    from src.core.mcp.registry_search import search_registry

    fake_fetch(
        [
            _page(
                [
                    _server(
                        "io.github.alice/remote",
                        remotes=[
                            {
                                "type": "streamable-http",
                                "url": "https://remote.example.com/mcp",
                            }
                        ],
                    )
                ]
            )
        ]
    )
    result = search_registry("alice")
    entry = result["results"][0]
    assert entry["transport"] == "http"
    assert entry["command"] == "https://remote.example.com/mcp"
    assert "--url https://remote.example.com/mcp" in entry["add"]


def test_pages_are_followed_with_the_same_filters(fake_fetch) -> None:
    from src.core.mcp.registry_search import search_registry

    fake = fake_fetch(
        [
            _page(
                [
                    _server(
                        "io.github.alice/one",
                        packages=[_npm("one-mcp")],
                    )
                ],
                next_cursor="io.github.alice/one:1.0.0",
            ),
            _page([_server("io.github.bob/two", packages=[_npm("two-mcp")])]),
        ]
    )
    result = search_registry("one")
    assert len(fake.urls) == 2
    # The cursor is opaque and URL-encoded; the filters stay the same.
    assert "cursor=" in fake.urls[1]
    assert "version=latest" in fake.urls[1]
    assert "search=one" in fake.urls[1]
    names = [entry["name"] for entry in result["results"]]
    assert names == ["io.github.alice/one", "io.github.bob/two"]


def test_required_environment_names_are_listed(fake_fetch) -> None:
    from src.core.mcp.registry_search import search_registry

    fake_fetch(
        [
            _page(
                [
                    _server(
                        "com.example/gcp-fs",
                        packages=[
                            _npm(
                                "gcp-fs-mcp",
                                environmentVariables=[
                                    {"name": "GCS_BUCKET", "isRequired": True},
                                    {"name": "GCS_PROJECT_ID"},
                                    {"name": "GCS_KEY", "isRequired": True},
                                ],
                            )
                        ],
                    )
                ]
            )
        ]
    )
    result = search_registry("gcp")
    entry = result["results"][0]
    assert entry["env"] == ["GCS_BUCKET", "GCS_KEY"]


# --------------------------------------------------------------------------
# The ordinary answers: a short query, no connection, a deprecated listing.
# --------------------------------------------------------------------------


def test_a_short_query_is_answered_without_a_connection(
    fake_fetch,
) -> None:
    from src.core.mcp.registry_search import search_registry

    fake = fake_fetch([_page([])])
    result = search_registry("ab")
    assert result["status"] == "short-query"
    assert "3" in result["message"]
    assert fake.urls == []


def test_no_connection_to_the_registry_is_an_ordinary_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import src.core.mcp.registry_search as registry_search

    def boom(url: str, timeout: int = 15) -> Dict[str, Any]:
        raise ConnectionError("no route to host")

    monkeypatch.setattr(registry_search, "_fetch_json", boom)
    result = registry_search.search_registry("filesystem")
    assert result["status"] == "unreachable"
    assert "registry" in result["message"].lower()
    assert result["results"] == []


def test_a_deprecated_server_is_marked(fake_fetch) -> None:
    from src.core.mcp.registry_search import search_registry

    fake_fetch(
        [
            _page(
                [
                    _server(
                        "io.github.alice/old",
                        packages=[_npm("old-mcp")],
                        status="deprecated",
                    )
                ]
            )
        ]
    )
    result = search_registry("alice")
    entry = result["results"][0]
    assert entry["status"] == "deprecated"


def test_the_final_address_must_stay_https(monkeypatch: pytest.MonkeyPatch) -> None:
    import src.tools.web_tools as web_tools
    from src.core.mcp.registry_search import search_registry

    class _Response:
        status_code = 200

        def json(self) -> Dict[str, Any]:
            return _page([])

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        web_tools,
        "_fetch_with_validated_redirects",
        lambda url, timeout=15: (_Response(), "http://registry.modelcontextprotocol.io/v0.1/servers"),
    )
    result = search_registry("filesystem")
    assert result["status"] == "unreachable"
    assert "https" in result["message"].lower()


# --------------------------------------------------------------------------
# The CLI: codingagent mcp search NAME.
# --------------------------------------------------------------------------


def _run_mcp(capsys: pytest.CaptureFixture, **overrides: Any) -> int:
    from types import SimpleNamespace

    from src.cli.mcp_cmd import run_mcp

    fields: Dict[str, Any] = {
        "mcp_action": "search",
        "query": "filesystem",
        "workdir": None,
        "json": False,
    }
    fields.update(overrides)
    return run_mcp(SimpleNamespace(**fields))


def test_the_cli_prints_the_maker_the_source_and_the_command(
    fake_fetch, capsys: pytest.CaptureFixture
) -> None:
    fake_fetch(
        [
            _page(
                [
                    _server(
                        "io.github.alice/filesystem",
                        repository={"url": "https://github.com/alice/fs", "source": "github"},
                        packages=[_npm("alice-fs-mcp")],
                    )
                ]
            )
        ]
    )
    code = _run_mcp(capsys)
    out = capsys.readouterr().out
    assert code == 0
    assert "io.github.alice/filesystem" in out
    assert "https://github.com/alice/fs" in out
    assert "npx -y alice-fs-mcp" in out


def test_the_cli_of_an_unreachable_registry_says_so_plainly(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    import src.core.mcp.registry_search as registry_search

    def boom(url: str, timeout: int = 15) -> Dict[str, Any]:
        raise ConnectionError("no route to host")

    monkeypatch.setattr(registry_search, "_fetch_json", boom)
    code = _run_mcp(capsys)
    combined = capsys.readouterr()
    assert code == 0
    assert "registry" in (combined.out + combined.err).lower()


def test_the_cli_json_flag_returns_the_structured_result(
    fake_fetch, capsys: pytest.CaptureFixture
) -> None:
    import json

    fake_fetch(
        [
            _page(
                [
                    _server(
                        "io.github.alice/filesystem",
                        packages=[_npm("alice-fs-mcp")],
                    )
                ]
            )
        ]
    )
    code = _run_mcp(capsys, json=True)
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["status"] == "ok"
    assert payload["results"][0]["name"] == "io.github.alice/filesystem"


def test_the_parser_accepts_mcp_search() -> None:
    from src.main import _parse_args

    args = _parse_args(["mcp", "search", "filesystem"])
    assert args.mcp_action == "search"
    assert args.query == "filesystem"


def test_the_search_module_is_reachable_from_the_cli() -> None:
    # The dead-code gate: a production importer keeps the module live.
    import src.cli.mcp_cmd as mcp_cmd
    import src.core.mcp.registry_search as registry_search

    source = Path(mcp_cmd.__file__).read_text(encoding="utf-8")
    assert "registry_search" in source
