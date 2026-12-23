"""Shared DNS-rebinding IP pinning transports and content flattening for remote MCP clients.

Prevents TOCTOU DNS rebinding (`M-H1`) by binding outbound `httpx` and `aiohttp`
TCP connections strictly to the IP addresses validated by
:func:`src.tools.web_tools.resolve_and_validate_mcp_url` while preserving the
original hostname for HTTP ``Host`` headers and TLS SNI verification.
"""

from __future__ import annotations

import ipaddress
import socket
from typing import Any, Dict, List, Optional, Sequence


def _normalize_host(host: str) -> str:
    return (host or "").strip().strip("[]").lower().rstrip(".")


def flatten_mcp_content(raw_content: Any) -> Any:
    """Flatten MCP ``tools/call`` content block lists into newline-joined text."""
    if isinstance(raw_content, list):
        parts: List[str] = []
        for block in raw_content:
            if isinstance(block, dict):
                parts.append(str(block.get("text") or block.get("data") or ""))
            else:
                parts.append(str(block))
        return "\n".join(parts)
    return raw_content


class _PinnedAsyncNetworkBackend:
    """httpcore AsyncNetworkBackend wrapper that pins TCP connections to validated IPs."""

    def __init__(self, inner: Any, pinned_host: str, pinned_ips: Sequence[str]) -> None:
        self._inner = inner
        self._pinned_host = _normalize_host(pinned_host)
        self._pinned_ips = list(pinned_ips)

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: Optional[float] = None,  # noqa: ASYNC109 -- mirrors anyio NetworkBackend.connect_tcp signature
        local_address: Optional[str] = None,
        socket_options: Any = None,
    ) -> Any:
        norm = _normalize_host(host)
        if norm != self._pinned_host and norm not in self._pinned_ips:
            raise PermissionError(
                f"MCP pinned transport blocked unexpected host {host!r} "
                f"(expected {self._pinned_host!r})"
            )
        if not self._pinned_ips:
            raise PermissionError(
                f"MCP pinned transport has no validated IPs for {self._pinned_host!r}"
            )
        last_exc: Optional[BaseException] = None
        for ip_str in self._pinned_ips:
            try:
                return await self._inner.connect_tcp(
                    host=ip_str,
                    port=port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except OSError as exc:
                last_exc = exc
        if last_exc is not None:
            raise last_exc
        raise PermissionError(
            f"MCP pinned transport failed to connect to validated IPs for {self._pinned_host!r}"
        )

    async def connect_unix_socket(
        self,
        path: str,
        timeout: Optional[float] = None,  # noqa: ASYNC109 -- mirrors anyio NetworkBackend signature; body always blocks
        socket_options: Any = None,
    ) -> Any:
        raise PermissionError("MCP pinned transport blocks Unix domain sockets")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


def build_pinned_httpx_transport(host: str, pinned_ips: Sequence[str]) -> Any:
    """Create an ``httpx.AsyncHTTPTransport`` pinned to *pinned_ips* for *host*."""
    import httpx

    transport = httpx.AsyncHTTPTransport(trust_env=False)
    pool = getattr(transport, "_pool", None)
    inner_backend = getattr(pool, "_network_backend", None)
    if pool is None or inner_backend is None:
        raise RuntimeError(
            "Unable to install IP-pinned network backend on httpx.AsyncHTTPTransport"
        )
    pool._network_backend = _PinnedAsyncNetworkBackend(inner_backend, host, pinned_ips)
    return transport


def build_pinned_aiohttp_connector(
    aiohttp_mod: Any, host: str, pinned_ips: Sequence[str]
) -> Any:
    """Create an ``aiohttp.TCPConnector`` whose resolver only returns *pinned_ips* for *host*.

    Never fall back to an unpinned connector.
    """
    tcp_connector_cls = getattr(aiohttp_mod, "TCPConnector", None)
    abc_mod = getattr(aiohttp_mod, "abc", None)
    abstract_resolver_cls = getattr(abc_mod, "AbstractResolver", None) if abc_mod else None
    if tcp_connector_cls is None or abstract_resolver_cls is None or not pinned_ips:
        raise RuntimeError("Unable to install IP-pinned aiohttp connector")

    pinned_host = _normalize_host(host)
    validated_ips = list(pinned_ips)

    class _PinnedAiohttpResolver(abstract_resolver_cls):  # type: ignore[misc,valid-type]
        async def resolve(
            self,
            target_host: str,
            port: int = 0,
            family: int = socket.AF_UNSPEC,
        ) -> List[Dict[str, Any]]:
            norm = _normalize_host(target_host)
            if norm != pinned_host and norm not in validated_ips:
                raise PermissionError(
                    f"MCP pinned resolver blocked unexpected host {target_host!r} "
                    f"(expected {pinned_host!r})"
                )
            records: List[Dict[str, Any]] = []
            for ip_str in validated_ips:
                addr = ipaddress.ip_address(ip_str)
                addr_family = (
                    socket.AF_INET6 if isinstance(addr, ipaddress.IPv6Address) else socket.AF_INET
                )
                if family != socket.AF_UNSPEC and family != addr_family:
                    continue
                records.append(
                    {
                        "hostname": target_host,
                        "host": ip_str,
                        "port": port,
                        "family": addr_family,
                        "proto": 0,
                        "flags": socket.AI_NUMERICHOST,
                    }
                )
            if not records:
                raise PermissionError(
                    f"MCP pinned resolver has no validated IP matching family={family} for {target_host!r}"
                )
            return records

        async def close(self) -> None:
            return None

    return tcp_connector_cls(resolver=_PinnedAiohttpResolver())
