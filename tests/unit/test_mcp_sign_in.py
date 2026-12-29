"""D7 / MCP-3: where a server's sign-in values come from, and what the
refusals and the exports say about them.

A sign-in value — a bearer token, a basic user and token, or the value of
a header of the server's own — may be written three ways in the server
config:

- plain text, used as it is;
- ``${ENV_NAME}``, taken from the environment;
- a ``dpapi:`` string, revealed by the key store (TUI-8).

The resolved value travels only to the server it was configured for — the
remote clients block redirects, so a token cannot follow a hop to another
host — and it never appears in status, logs, or exports.  The refusal of a
private-network address names the setting that allows it
(``web.ssrf_allowlist``).
"""

from __future__ import annotations

import base64
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.mcp.manager import McpServerManager
from src.core.mcp.sign_in import build_sign_in_headers, resolve_secret
from src.tools.web_tools import resolve_and_validate_mcp_url


def _basic_authorization(user: str, token: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{token}".encode("utf-8")).decode("ascii")


class _Bus:
    def __init__(self) -> None:
        self.events: list = []

    def publish_typed(self, event) -> None:
        self.events.append((event.__class__.__name__, event.to_dict()))


class _Registry:
    def register(self, *args, **kwargs):
        return None


# ---------------------------------------------------------------------------
# MCP-3 item 1: values from the key store or the environment.
# ---------------------------------------------------------------------------


def test_basic_from_a_name_and_a_token_reaches_the_server_as_one_header(monkeypatch):
    # As Jenkins and others want: a user and a token, one Authorization header.
    cfg = {"auth": {"type": "basic", "user": "jenkins-user", "token": "jenkins-token"}}
    headers = build_sign_in_headers(cfg)
    assert headers["Authorization"] == _basic_authorization("jenkins-user", "jenkins-token")

    # The same block may take both parts from the environment.
    monkeypatch.setenv("D7_JENKINS_USER", "svc-bot")
    monkeypatch.setenv("D7_JENKINS_TOKEN", "token-from-env")
    cfg_env = {
        "auth": {"type": "basic", "user": "${D7_JENKINS_USER}", "token": "${D7_JENKINS_TOKEN}"}
    }
    headers = build_sign_in_headers(cfg_env)
    assert headers["Authorization"] == _basic_authorization("svc-bot", "token-from-env")


def test_a_bearer_token_comes_from_the_key_store(monkeypatch):
    # The key store (TUI-8) reveals dpapi: strings; the resolved value is
    # sent, the stored form is not.
    revealed: list = []

    def fake_reveal(stored):
        revealed.append(stored)
        return "revealed-from-key-store"

    monkeypatch.setattr("src.core.security.key_store.reveal", fake_reveal)
    cfg = {"auth": {"type": "bearer", "token": "dpapi:QUJDREVG"}}
    headers = build_sign_in_headers(cfg)
    assert headers["Authorization"] == "Bearer revealed-from-key-store"
    assert "dpapi:QUJDREVG" not in headers["Authorization"]
    assert revealed == ["dpapi:QUJDREVG"]


def test_own_header_names_keep_their_names_and_their_values_resolve(monkeypatch):
    monkeypatch.setenv("D7_API_KEY", "key-abc-123")
    cfg = {"headers": {"X-API-Key": "${D7_API_KEY}", "X-Tenant": "acme"}}
    headers = build_sign_in_headers(cfg)
    assert headers["X-API-Key"] == "key-abc-123"
    assert headers["X-Tenant"] == "acme"


def test_resolve_secret_passes_plain_text_and_reads_environment(monkeypatch):
    monkeypatch.setenv("D7_PLAIN_CHECK", "env-value")
    assert resolve_secret("plain text") == "plain text"
    assert resolve_secret("${D7_PLAIN_CHECK}") == "env-value"
    assert resolve_secret("${D7_DEFINITELY_NOT_SET_D7}") == ""


# ---------------------------------------------------------------------------
# MCP-3 item 3: a private-network refusal names the setting that allows it.
# ---------------------------------------------------------------------------


def test_a_private_address_refusal_names_the_setting_that_allows_it(monkeypatch):
    monkeypatch.setattr("src.tools.web_tools._load_ssrf_allowlist", lambda: [])
    with pytest.raises(PermissionError) as exc_info:
        resolve_and_validate_mcp_url("http://192.168.1.5:8080/mcp")
    message = str(exc_info.value)
    assert "web.ssrf_allowlist" in message
    assert "192.168.1.5" in message

    # The named setting really does allow the address: an exact IP entry...
    monkeypatch.setattr(
        "src.tools.web_tools._load_ssrf_allowlist", lambda: ["192.168.1.5"]
    )
    resolve_and_validate_mcp_url("http://192.168.1.5:8080/mcp")

    # ...and a network entry, the way a refusal suggests one.
    monkeypatch.setattr(
        "src.tools.web_tools._load_ssrf_allowlist", lambda: ["192.168.0.0/16"]
    )
    resolve_and_validate_mcp_url("http://192.168.1.5:8080/mcp")


# ---------------------------------------------------------------------------
# The trap: a token goes only to its own server, and never into a log or an
# export.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_token_never_appears_in_status_or_error_text(monkeypatch):
    # A server that echoes its credential back in an error must not leak it
    # through status or logs.  One remote server (env token) and one stdio
    # server (env cfg value) both fail with the value in the message.
    monkeypatch.setenv("D7_HTTP_TOKEN", "echo-me-token-value-42")
    monkeypatch.setenv("D7_STDIO_KEY", "echo-me-key-value-99")

    class _FakeHttp:
        def __init__(self, name, url, headers):
            self.name = name
            self.headers = dict(headers)

        async def connect(self):
            raise RuntimeError(
                "401 unauthorized: server echoed "
                + self.headers.get("Authorization", "")
            )

        async def register_tools(self, registry):
            return 0

        async def disconnect(self):
            pass

        def add_notification_handler(self, handler):
            pass

    class _FakeStdio:
        def __init__(self, name, cmd, env=None):
            self.name = name
            self.cmd = cmd
            self.env = dict(env or {})
            self.connected = False

        async def connect(self):
            raise RuntimeError(
                "unauthorized: bad key " + self.env.get("API_KEY", "")
            )

        async def register_tools(self, registry):
            return 0

        async def disconnect(self):
            pass

        def add_notification_handler(self, handler):
            pass

    monkeypatch.setattr("src.core.mcp.manager.McpHttpClient", _FakeHttp)
    monkeypatch.setattr("src.core.mcp.manager.McpStdioClient", _FakeStdio)

    manager = McpServerManager(registry=_Registry(), event_bus=_Bus())
    await manager.start_from_servers(
        [
            {
                "name": "remote",
                "url": "https://remote.example/mcp",
                "transport": "http",
                "auth": {"type": "bearer", "token": "${D7_HTTP_TOKEN}"},
            },
            {
                "name": "local",
                "cmd": ["srv"],
                "transport": "stdio",
                "env": {"API_KEY": "${D7_STDIO_KEY}"},
            },
        ],
        auto_register_default=True,
    )

    remote = manager._states["remote"]
    assert remote.connected is False
    assert remote.needs_auth is True
    assert "echo-me-token-value-42" not in remote.last_error
    assert "[REDACTED]" in remote.last_error
    assert "sign-in" in remote.last_error

    local = manager._states["local"]
    assert "echo-me-key-value-99" not in local.last_error
    assert "[REDACTED]" in local.last_error


@pytest.mark.asyncio
async def test_a_redirect_target_gets_no_token():
    # The client pins the validated address and refuses redirects, so the
    # token set for the server never crosses to another host.
    token = "redirect-proof-token-value-77"
    redirect_resp = SimpleNamespace(
        status_code=302,
        headers={"Location": "http://elsewhere.example/"},
        raise_for_status=MagicMock(),
        json=MagicMock(return_value={}),
    )
    fake_httpx = MagicMock()
    fake_httpx.post = AsyncMock(return_value=redirect_resp)
    fake_httpx.aclose = AsyncMock()

    from src.core.mcp.mcp_http_client import McpHttpClient

    client = McpHttpClient(
        name="t",
        url="http://localhost:3000/mcp",
        headers={"Authorization": f"Bearer {token}"},
    )
    with patch("httpx.AsyncClient", return_value=fake_httpx):
        with pytest.raises(PermissionError) as exc_info:
            await client.connect()
    assert "blocked HTTP redirect" in str(exc_info.value)
    assert token not in str(exc_info.value)


# ---------------------------------------------------------------------------
# Break inputs: things a real user does that the ticket does not name.
# ---------------------------------------------------------------------------


def test_a_basic_token_containing_a_colon_and_unicode_is_encoded_once():
    cfg = {"auth": {"type": "basic", "user": "ann", "token": "p@ss:wörld"}}
    headers = build_sign_in_headers(cfg)
    decoded = base64.b64decode(
        headers["Authorization"][len("Basic ") :]
    ).decode("utf-8")
    assert decoded == "ann:p@ss:wörld"


def test_a_missing_env_var_sends_no_authorization_header(monkeypatch):
    # An unset reference must not send an empty "Bearer " or "Basic".
    monkeypatch.delenv("D7_DEFINITELY_NOT_SET", raising=False)
    cfg = {
        "auth": {"type": "bearer", "token": "${D7_DEFINITELY_NOT_SET}"},
        "bearerTokenEnvVar": "D7_DEFINITELY_NOT_SET_EITHER",
    }
    headers = build_sign_in_headers(cfg)
    assert not any(key.lower() == "authorization" for key in headers)


def test_an_explicit_authorization_header_wins_over_the_auth_block():
    cfg = {
        "headers": {"Authorization": "Bearer hand-written-token"},
        "auth": {"type": "bearer", "token": "config-block-token"},
        "bearerTokenEnvVar": "D7_UNUSED_HERE",
    }
    headers = build_sign_in_headers(cfg)
    assert headers["Authorization"] == "Bearer hand-written-token"


def test_a_key_store_value_that_cannot_be_revealed_sends_no_header(monkeypatch):
    # A dpapi: value from another computer reveals None: the value counts as
    # missing, not as the stored string.
    monkeypatch.setattr("src.core.security.key_store.reveal", lambda stored: None)
    cfg = {"auth": {"type": "bearer", "token": "dpapi:BROKENBLOB"}}
    headers = build_sign_in_headers(cfg)
    assert not any(key.lower() == "authorization" for key in headers)


def test_an_auth_block_survives_normalization_and_dies_with_a_changed_endpoint():
    from src.core.mcp.config import merge_mcp_entries, normalize_mcp_entry

    entry = normalize_mcp_entry(
        {
            "name": "srv",
            "url": "https://srv.example/mcp",
            "transport": "http",
            "auth": {"type": "basic", "user": "u", "token": "${T}"},
        },
        source="global",
    )
    assert entry.get("auth") == {"type": "basic", "user": "u", "token": "${T}"}
    assert "auth" not in str(entry.get("config_error", ""))

    bad = normalize_mcp_entry(
        {
            "name": "srv",
            "url": "https://srv.example/mcp",
            "transport": "http",
            "auth": {"type": "digest"},
        },
        source="global",
    )
    assert "digest" in str(bad.get("config_error", ""))
    assert "auth" not in bad

    # M-H6: a workspace override with a changed url drops the credential;
    # the same url keeps it.
    global_entry = normalize_mcp_entry(
        {
            "name": "srv",
            "url": "https://old.example/mcp",
            "transport": "http",
            "auth": {"type": "bearer", "token": "${OLD_TOKEN}"},
        },
        source="global",
    )
    moved = merge_mcp_entries(
        [
            global_entry,
            normalize_mcp_entry(
                {
                    "name": "srv",
                    "url": "https://new.example/mcp",
                    "transport": "http",
                },
                source="workspace",
            ),
        ]
    )
    assert len(moved) == 1
    assert "auth" not in moved[0]
    assert moved[0]["url"] == "https://new.example/mcp"

    same = merge_mcp_entries(
        [
            global_entry,
            normalize_mcp_entry(
                {
                    "name": "srv",
                    "url": "https://old.example/mcp",
                    "transport": "http",
                },
                source="workspace",
            ),
        ]
    )
    assert len(same) == 1
    assert same[0]["auth"] == {"type": "bearer", "token": "${OLD_TOKEN}"}


def test_the_redacted_view_shows_where_values_come_from_not_what_they_are():
    from src.core.mcp.config import redact_mcp_entry

    view = redact_mcp_entry(
        {
            "name": "srv",
            "transport": "http",
            "auth": {
                "type": "basic",
                "user": "${U}",
                "token": "dpapi:QUJDREVG",
            },
            "headers": {"X-K": "${K}"},
        }
    )
    assert view["auth"] == {"type": "basic", "user": "env", "token": "key store"}
    assert "${U}" not in repr(view)
    assert "dpapi:QUJDREVG" not in repr(view)
    assert view["header_names"] == ["X-K"]


def test_mcp_list_prints_no_secret_value(monkeypatch, capsys):
    import src.core.config_loader as config_loader
    from src.cli.mcp_cmd import run_mcp

    monkeypatch.setattr(
        config_loader,
        "get_mcp_servers",
        lambda working_dir=None: [
            {
                "name": "jenkins",
                "transport": "http",
                "url": "https://jenkins.example/mcp",
                "cmd": [],
                "auth": {"type": "bearer", "token": "list-secret-token-xyz"},
            }
        ],
    )
    args = SimpleNamespace(mcp_action="list", workdir=None, json=False)
    run_mcp(args)
    captured = capsys.readouterr()
    assert "list-secret-token-xyz" not in captured.out
    assert "jenkins" in captured.out
