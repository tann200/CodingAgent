"""
Web tools for the coding agent.

Provides web_search (DuckDuckGo) and read_web_page (URL fetching)
so the agent can look up documentation, error messages, and API docs.
"""

import logging
import re
import socket
import ipaddress
from typing import Any, Dict, List, Tuple

from src.tools._tool import tool, PermissionKind

logger = logging.getLogger(__name__)

# Block private/internal IP ranges to prevent SSRF
_BLOCKED_HOSTS = re.compile(
    r"^(127\.\d+\.\d+\.\d+|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|"
    r"192\.168\.\d+\.\d+|0\.0\.0\.0|169\.254\.\d+\.\d+|localhost)$",
    re.IGNORECASE,
)

_MAX_WEB_PAGE_CHARS = 100_000
_MAX_WEB_PAGE_BYTES = 512 * 1024
_MAX_REDIRECTS = 5


def _is_ip_blocked(ip_str: str) -> bool:
    """Return True if ip_str is a loopback, private, link-local, reserved,
    cloud metadata, or IPv6-transition address pointing to internal networks.
    """
    if not ip_str or not isinstance(ip_str, str):
        return False
    clean = ip_str.strip().strip("[]")
    try:
        addr = ipaddress.ip_address(clean)
    except ValueError:
        try:
            if clean.isdigit():
                addr = ipaddress.ip_address(int(clean))
            else:
                addr = ipaddress.IPv4Address(socket.inet_aton(clean))
        except (ValueError, OverflowError, OSError):
            return False

    # Unwrap IPv6 transition addresses
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            return _is_ip_blocked(str(addr.ipv4_mapped))
        if addr.sixtofour is not None:
            return _is_ip_blocked(str(addr.sixtofour))
        if addr.teredo is not None:
            server_ip, client_ip = addr.teredo
            return _is_ip_blocked(str(server_ip)) or _is_ip_blocked(str(client_ip))

    if (
        addr.is_loopback
        or addr.is_private
        or addr.is_link_local
        or addr.is_reserved
        or addr.is_unspecified
        or addr.is_multicast
        or not addr.is_global
        or str(addr) == "169.254.169.254"
    ):
        return True

    return False


def _strip_html(html: str) -> str:
    """Strip HTML tags and normalise whitespace to plain text."""
    content = re.sub(r"<script[^>]*>.*?</script>", "", html, flags=re.DOTALL)
    content = re.sub(r"<style[^>]*>.*?</style>", "", content, flags=re.DOTALL)
    content = re.sub(r"<[^>]+>", " ", content)
    return re.sub(r"\s+", " ", content).strip()


def _is_url_blocked(url: str) -> bool:
    """Check if URL points to a blocked scheme or private/internal address.

    Checks both the raw hostname string and all resolved IP addresses so that
    decimal-encoded IPs (e.g. http://2130706433/), IPv6 loopback (::1), and
    DNS rebinding attacks are all blocked.
    """
    try:
        from urllib.parse import urlparse

        parsed = urlparse(url)
        # Block non-HTTP schemes: file://, ftp://, ssh://, etc.
        if parsed.scheme not in ("http", "https"):
            return True
        host = parsed.hostname or ""
        # Check raw hostname pattern first (fast path)
        if _BLOCKED_HOSTS.match(host) or _is_ip_blocked(host):
            return True
        # Resolve all IP addresses for the hostname and check each one
        try:
            infos = socket.getaddrinfo(host, None)
            for info in infos:
                addr_str = str(info[4][0])
                if _is_ip_blocked(addr_str):
                    return True
        except (socket.gaierror, OSError):
            # Fail closed when DNS resolution fails so unresolvable/poisoned hosts cannot bypass SSRF checks
            return True
        return False
    except Exception:
        return True  # Block on any parse failure


def _load_ssrf_allowlist() -> list[str]:
    """Return the configured ``web.ssrf_allowlist`` entries.

    Configuration is untrusted input, so malformed values are ignored rather
    than raising from the SSRF guard.
    """
    try:
        from src.core.config_loader import load_merged_config

        cfg = load_merged_config() or {}
        raw = (cfg.get("web") or {}).get("ssrf_allowlist") or []
        return [ent.strip() for ent in raw if isinstance(ent, str) and ent.strip()]
    except Exception:
        return []


def _ip_allowed_by_allowlist(addr: Any) -> bool:
    """Return True when *addr* is explicitly permitted by an IP/CIDR allowlist entry."""
    for ent in _load_ssrf_allowlist():
        try:
            if "/" in ent:
                if addr in ipaddress.ip_network(ent, strict=False):
                    return True
            elif addr == ipaddress.ip_address(ent):
                return True
        except (ValueError, TypeError):
            continue
    return False


def _is_ssrf_blocked(url: str) -> None:
    """Raise PermissionError when *url* points to a blocked/internal address.

    This is the preferred SSRF protection entrypoint. It consults the optional
    configuration key ``web.ssrf_allowlist`` (list) first; any matching
    hostname, domain suffix, IP, or CIDR in the allowlist permits the URL.

    Parse failures, DNS failures and empty DNS answers raise PermissionError.
    """
    try:
        from urllib.parse import urlparse
        from urllib3.util import parse_url as _urllib3_parse_url

        if not url or not isinstance(url, str):
            raise PermissionError("Blocked empty or invalid URL")
        raw_url = url.strip()
        # M-C1: Reject backslashes, userinfo (@), and control chars to eliminate
        # urlparse vs urllib3.util.parse_url authority parser differentials.
        if "\\" in raw_url or any(ord(c) < 0x20 or ord(c) == 0x7F for c in raw_url):
            raise PermissionError(f"Blocked URL with forbidden characters: {url}")

        parsed = urlparse(raw_url)
        u3 = _urllib3_parse_url(raw_url)
        scheme = (parsed.scheme or "").lower()
        u3_scheme = (u3.scheme or "").lower()
        if scheme not in ("http", "https") or u3_scheme != scheme:
            raise PermissionError(f"Blocked URL scheme: {parsed.scheme}")
        if parsed.username or parsed.password or u3.auth:
            raise PermissionError(f"Blocked URL containing userinfo credentials: {url}")

        host = (parsed.hostname or "").strip()
        u3_host = (u3.host or "").strip()
        if not host or not u3_host or host.lower() != u3_host.lower():
            raise PermissionError(f"Blocked URL with ambiguous or missing hostname: {url}")

        allowlist = _load_ssrf_allowlist()

        def _host_allowed_by_allowlist(h: str) -> bool:
            if not allowlist:
                return False
            h_low = h.lower().rstrip(".")
            for ent in allowlist:
                ent_clean = ent.strip().lower().rstrip(".")
                if not ent_clean or ent_clean == "*" or "/" in ent_clean:
                    continue
                # Strip optional leading dot suffix syntax (e.g. ".example.local")
                suffix = ent_clean.lstrip(".")
                if not suffix:
                    continue
                if h_low == suffix:
                    return True
                # Only allow suffix matching when entry explicitly starts with "."
                if ent_clean.startswith(".") and "." in suffix and h_low.endswith("." + suffix):
                    return True
            return False

        if _host_allowed_by_allowlist(host):
            return

        # Fast-path textual checks. A literal internal address may still be
        # allowed by an entry in web.ssrf_allowlist — the same way a resolved
        # address is — so the setting named in a refusal really does allow
        # the address (MCP-3 item 3).
        if _BLOCKED_HOSTS.match(host) or _is_ip_blocked(host):
            allowed = _host_allowed_by_allowlist(host)
            if not allowed:
                try:
                    allowed = _ip_allowed_by_allowlist(ipaddress.ip_address(host))
                except ValueError:
                    allowed = False
            if not allowed:
                raise PermissionError(
                    f"URL '{url}' points to a blocked host: {host}. "
                    f"To allow this address, add \"{host}\" or its network "
                    "(for example \"192.168.0.0/16\") to web.ssrf_allowlist "
                    "in your settings."
                )

        # Resolve addresses and check each one. Fail closed on DNS resolution
        # errors so invalid/unresolvable hosts cannot bypass SSRF validation.
        try:
            infos = socket.getaddrinfo(host, None)
        except socket.gaierror as exc:
            raise PermissionError(
                f"DNS resolution failed for host '{host}' (SSRF guard fail-closed): {exc}"
            ) from exc
        if not infos:
            raise PermissionError(f"DNS resolution returned no addresses for host '{host}'")

        for info in infos:
            addr_str = str(info[4][0])
            try:
                addr = ipaddress.ip_address(addr_str)
                if _ip_allowed_by_allowlist(addr):
                    continue
                if _is_ip_blocked(addr_str):
                    raise PermissionError(
                        f"URL '{url}' resolved to internal address {addr_str}. "
                        f"To allow this address, add \"{addr_str}\" or its "
                        "network (for example \"192.168.0.0/16\") to "
                        "web.ssrf_allowlist in your settings."
                    )
            except ValueError as addr_exc:
                # Unparseable address — block conservatively
                raise PermissionError(
                    f"URL '{url}' resolved to unparseable address: {addr_str}"
                ) from addr_exc
        return
    except PermissionError:
        raise
    except Exception as exc:
        # On unexpected errors, block conservatively
        raise PermissionError(f"URL '{url}' blocked due to parse/resolve error") from exc


_EXPLICIT_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def validate_mcp_url(
    url: str,
    *,
    allowed_schemes: Tuple[str, ...] = ("http", "https"),
    allow_localhost: bool = True,
) -> None:
    """Validate an outbound MCP server URL against SSRF targets.

    - Enforces *allowed_schemes* and a non-empty hostname.
    - Always rejects obfuscated numeric/octal/hex IPv4 encodings (e.g.
      ``0177.0.0.1``, ``0x7f.0.0.1``, ``2130706433``), ``0.0.0.0``, cloud
      metadata endpoints (``169.254.169.254``), private LAN ranges, and
      DNS-rebound hostnames resolving to internal/loopback addresses.
    - Permits explicit literal loopback (``localhost``, ``127.0.0.1``, ``::1``)
      only when *allow_localhost* is True (for local dev MCP servers; always
      pass ``allow_localhost=False`` when validating redirect targets).
    """
    from urllib.parse import urlparse

    if not url or not isinstance(url, str):
        raise PermissionError("Blocked empty or invalid MCP URL")
    if "\\" in url or any(ord(c) < 0x20 or ord(c) == 0x7F for c in url):
        raise PermissionError("Blocked MCP URL containing forbidden characters")
    try:
        parsed = urlparse(url)
        if parsed.username is not None or parsed.password is not None:
            raise PermissionError("Blocked MCP URL containing userinfo")
        if parsed.port == 0:
            raise PermissionError("Blocked MCP URL containing invalid port")
    except ValueError as exc:
        raise PermissionError("Blocked malformed MCP URL") from exc
    scheme = (parsed.scheme or "").lower()
    if scheme not in allowed_schemes:
        raise PermissionError(f"Blocked MCP URL scheme: {parsed.scheme!r}")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise PermissionError(f"Blocked MCP URL with missing hostname: {url}")

    # Permit only explicit literal loopback strings when explicitly allowed.
    # Obfuscated forms (0177.0.0.1, 0x7f.0.0.1, 2130706433, 0.0.0.0, ::ffff:...)
    # are NOT in _EXPLICIT_LOOPBACK_HOSTS and will be blocked by _is_ssrf_blocked.
    if allow_localhost and host in _EXPLICIT_LOOPBACK_HOSTS:
        return
    if host in _EXPLICIT_LOOPBACK_HOSTS:
        raise PermissionError(
            f"Blocked MCP URL '{url}': this check refuses loopback "
            "addresses; loopback is allowed only where localhost is "
            "permitted"
        )

    norm_scheme = {"ws": "http", "wss": "https"}.get(scheme, scheme)
    norm_url = f"{norm_scheme}://{parsed.netloc}{parsed.path or ''}"
    _is_ssrf_blocked(norm_url)


def resolve_and_validate_mcp_url(
    url: str,
    *,
    allowed_schemes: Tuple[str, ...] = ("http", "https"),
    allow_localhost: bool = True,
) -> Tuple[str, List[str]]:
    """Validate *url* via :func:`validate_mcp_url` and return ``(host, validated_ips)``.

    The returned IP list can be passed directly to IP-pinned HTTP/SSE/WebSocket
    transports so subsequent TCP connections cannot be redirected by TTL=0 DNS
    rebinding attacks (M-H1).
    """
    from urllib.parse import urlparse

    validate_mcp_url(
        url, allowed_schemes=allowed_schemes, allow_localhost=allow_localhost
    )
    parsed = urlparse(url)
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise PermissionError(f"Blocked MCP URL with missing hostname: {url}")

    if allow_localhost and host in _EXPLICIT_LOOPBACK_HOSTS:
        if host in ("127.0.0.1", "::1"):
            return host, [host]
        loopback_ips: List[str] = []
        try:
            for info in socket.getaddrinfo(host, None):
                ip_str = str(info[4][0])
                try:
                    if ipaddress.ip_address(ip_str).is_loopback and ip_str not in loopback_ips:
                        loopback_ips.append(ip_str)
                except ValueError:
                    continue
        except OSError as exc:
            raise PermissionError("Could not resolve MCP localhost") from exc
        if not loopback_ips:
            raise PermissionError("MCP localhost has no validated loopback addresses")
        return host, loopback_ips

    # Direct IP literal (already validated by validate_mcp_url)
    try:
        ip_obj = ipaddress.ip_address(host.strip("[]"))
        return host, [str(ip_obj)]
    except ValueError:
        pass

    try:
        infos = socket.getaddrinfo(host, None)
    except OSError as exc:
        raise PermissionError(
            f"DNS resolution failed for MCP host '{host}' (SSRF fail-closed): {exc}"
        ) from exc

    validated_ips: List[str] = []
    for info in infos:
        addr_str = str(info[4][0])
        try:
            addr = ipaddress.ip_address(addr_str)
        except ValueError as exc:
            raise PermissionError(
                f"MCP URL '{url}' resolved to unparseable address: {addr_str}"
            ) from exc
        if _is_ip_blocked(addr_str) and not _ip_allowed_by_allowlist(addr):
            raise PermissionError(
                f"MCP URL '{url}' resolved to internal address {addr_str}. "
                f"To allow this address, add \"{addr_str}\" or its network "
                "(for example \"192.168.0.0/16\") to web.ssrf_allowlist in "
                "your settings."
            )
        if addr_str not in validated_ips:
            validated_ips.append(addr_str)

    if not validated_ips:
        raise PermissionError(
            f"MCP URL '{url}' resolved to no usable addresses (fail-closed)"
        )
    return host, validated_ips


@tool(tags=["coding", "planning", "debug"], permission_kind=PermissionKind.NETWORK)
def web_search(query: str, max_results: int = 5) -> Dict[str, Any]:
    """Search the web for documentation, error messages, or package information.

    Use for: looking up API docs, searching for error message solutions,
    checking PyPI/npm package availability, finding GitHub issues.
    Returns titles, URLs, and short snippets.

    Args:
        query: Search query string.
        max_results: Maximum number of results (default 5, max 10).

    Returns:
        status, results (list of {title, url, snippet}).
    """
    if not query or not query.strip():
        return {"status": "error", "error": "query must be non-empty"}

    max_results = min(max(max_results, 1), 10)

    # Try duckduckgo-search package first
    try:
        from duckduckgo_search import DDGS  # type: ignore[import]

        from src.core.security.untrusted_envelopes import wrap_untrusted

        results: List[Dict[str, str]] = []
        with DDGS() as ddgs:
            for r in ddgs.text(query, max_results=max_results):
                url_val = str(r.get("href", r.get("link", "")) or "")
                results.append(
                    {
                        "title": wrap_untrusted("web_content", str(r.get("title", "") or ""), attrs={"source": url_val or "web_search"}),
                        "url": url_val,
                        "snippet": wrap_untrusted("web_content", str(r.get("body", "") or "")[:300], attrs={"source": url_val or "web_search"}),
                    }
                )
        return {"status": "ok", "query": query, "results": results}
    except ImportError:
        pass
    except Exception as e:
        logger.warning(f"web_search: duckduckgo-search failed: {e}")

    # Fallback: direct DuckDuckGo HTML scraping
    try:
        import requests

        resp = requests.get(
            "https://html.duckduckgo.com/html/",
            params={"q": query},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=15,
        )
        resp.raise_for_status()
        # Very simple extraction — not production-grade but works as fallback
        snippets = re.findall(
            r'class="result__snippet"[^>]*>(.*?)</a>',
            resp.text,
            re.DOTALL,
        )
        urls = re.findall(
            r'class="result__url"[^>]*>(.*?)</a>',
            resp.text,
            re.DOTALL,
        )
        from src.core.security.untrusted_envelopes import wrap_untrusted

        results = []
        for i in range(min(max_results, len(snippets))):
            url_val = re.sub(r"<[^>]+>", "", urls[i]).strip() if i < len(urls) else ""
            raw_snip = re.sub(r"<[^>]+>", "", snippets[i]).strip()[:300]
            results.append(
                {
                    "title": "",
                    "url": url_val,
                    "snippet": wrap_untrusted("web_content", raw_snip, attrs={"source": url_val or "web_search"}),
                }
            )
        return {"status": "ok", "query": query, "results": results}
    except Exception as e:
        return {"status": "error", "error": f"web_search failed: {e}"}


def _fetch_with_validated_redirects(url: str, timeout: int = 15) -> Tuple[Any, str]:
    """GET *url*, following redirects manually and validating every hop.

    ``requests`` follows redirects by default, so a public URL could redirect
    to a loopback/metadata/private address and bypass the SSRF check that only
    inspects the initial URL.  Automatic redirects are disabled here and each
    ``Location`` target is validated (scheme plus all resolved peer addresses,
    via :func:`_is_ssrf_blocked`) before it is followed.

    Returns ``(response, final_url)``.  Raises ``PermissionError`` when a hop is
    blocked or the redirect chain exceeds ``_MAX_REDIRECTS``.
    """
    import requests
    from urllib.parse import urljoin, urlparse

    current = url
    for _ in range(_MAX_REDIRECTS + 1):
        # Validate this hop before connecting (hostname + resolved peer IPs).
        _is_ssrf_blocked(current)
        resp = requests.get(
            current,
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=timeout,
            allow_redirects=False,
            stream=True,
        )

        # Inspect connected socket peer address immediately to prevent DNS rebinding TOCTOU.
        # M-C1: Fail closed if socket is already detached/None on a real requests.Response
        # (e.g. HTTP/1.0 or Connection: close), unless response is an in-memory test mock.
        raw = getattr(resp, "raw", None)
        underlying_conn = getattr(raw, "_connection", None) or getattr(raw, "connection", None)
        sock = getattr(underlying_conn, "sock", None) if underlying_conn else None
        is_real_http_resp = raw is not None and type(raw).__module__.startswith("urllib3")
        if sock and hasattr(sock, "getpeername"):
            try:
                peer = sock.getpeername()
            except (socket.error, OSError) as peer_exc:
                if hasattr(resp, "close"):
                    resp.close()
                raise PermissionError(
                    f"Could not verify connected peer IP for URL '{current}' (fail-closed): {peer_exc}"
                ) from peer_exc
            if peer and isinstance(peer, (tuple, list)) and len(peer) > 0:
                peer_ip = str(peer[0])
                peer_allowed = False
                try:
                    peer_allowed = _ip_allowed_by_allowlist(ipaddress.ip_address(peer_ip))
                except ValueError:
                    pass
                if _is_ip_blocked(peer_ip) and not peer_allowed:
                    if hasattr(resp, "close"):
                        resp.close()
                    raise PermissionError(
                        f"Connected peer IP '{peer_ip}' for URL '{current}' is blocked (SSRF DNS rebinding protection)"
                    )
        elif is_real_http_resp:
            # Literal IPs (e.g. allowlisted 127.0.0.1) do not perform DNS lookup,
            # so DNS rebinding cannot occur on HTTP/1.0 Connection: close responses.
            # Any hostname whose socket closed before peer-IP verification fails closed.
            _cur_host = (urlparse(current).hostname or "").strip()
            _is_literal_ip = False
            try:
                ipaddress.ip_address(_cur_host)
                _is_literal_ip = True
            except ValueError:
                _is_literal_ip = False
            if not _is_literal_ip:
                if hasattr(resp, "close"):
                    resp.close()
                raise PermissionError(
                    f"Could not verify connected peer IP for URL '{current}' (socket closed/missing; fail-closed)"
                )

        if resp.status_code in (301, 302, 303, 307, 308):
            location = resp.headers.get("Location")
            if not location or not location.strip() or "\\" in location or any(
                ord(c) < 0x20 or ord(c) == 0x7F for c in location
            ):
                resp.close()
                raise PermissionError("Blocked malformed redirect location")
            next_url = urljoin(current, location)
            # Block HTTPS -> HTTP downgrade across redirect hops
            parsed_current = urlparse(current)
            parsed_next = urlparse(next_url)
            if parsed_current.scheme == "https" and parsed_next.scheme == "http":
                if hasattr(resp, "close"):
                    resp.close()
                raise PermissionError(
                    f"Insecure redirect downgrade from HTTPS to HTTP blocked: {current} -> {next_url}"
                )
            if hasattr(resp, "close"):
                resp.close()
            current = next_url
            continue
        if 300 <= resp.status_code < 400:
            resp.close()
            raise PermissionError("Blocked unsupported redirect response")
        return resp, current
    raise PermissionError(
        f"Too many redirects (>{_MAX_REDIRECTS}) for URL '{url}'"
    )


@tool(tags=["coding", "planning"], permission_kind=PermissionKind.NETWORK)
def read_web_page(url: str, format: str = "markdown") -> Dict[str, Any]:
    """Fetch and return the text content of a web page.

    Use after web_search to read full documentation or a specific page.
    Returns up to 100,000 characters of extracted text.

    Args:
        url: The URL to fetch. HTTP URLs are upgraded to HTTPS automatically.
        format: Output format — "markdown" (default, uses html2text) or "text" (plain text).

    Returns:
        status, url, content (extracted text), truncated (bool).
    """
    if not url or not url.strip():
        return {"status": "error", "error": "url must be non-empty"}

    # Upgrade HTTP to HTTPS (case-insensitive & whitespace-stripped)
    url = url.strip()
    if url.lower().startswith("http://"):
        url = "https://" + url[len("http://") :]

    try:
        _is_ssrf_blocked(url)
    except PermissionError as pe:
        return {"status": "error", "error": str(pe)}

    if format not in ("markdown", "text"):
        return {"status": "error", "error": "format must be 'markdown' or 'text'"}

    resp = None
    try:
        resp, final_url = _fetch_with_validated_redirects(url)
        resp.raise_for_status()

        # Read response body in chunks up to _MAX_WEB_PAGE_BYTES
        chunks: List[str] = []
        total_bytes = 0
        stream_capped = False
        if hasattr(resp, "iter_content"):
            for raw_chunk in resp.iter_content(chunk_size=8192, decode_unicode=False):
                if not raw_chunk:
                    continue
                if isinstance(raw_chunk, bytes):
                    total_bytes += len(raw_chunk)
                    encoding = getattr(resp, "encoding", None) or "utf-8"
                    chunk_str = raw_chunk.decode(encoding, errors="replace")
                else:
                    chunk_str = str(raw_chunk)
                    total_bytes += len(chunk_str.encode("utf-8", errors="replace"))
                chunks.append(chunk_str)
                if total_bytes >= _MAX_WEB_PAGE_BYTES:
                    stream_capped = True
                    break
            content = "".join(chunks)
        else:
            content = getattr(resp, "text", "")

        if format == "markdown":
            try:
                import html2text  # type: ignore[import]

                h = html2text.HTML2Text()
                h.ignore_links = False
                h.ignore_images = True
                content = h.handle(content)
            except ImportError:
                content = _strip_html(content)
        else:
            content = _strip_html(content)

        truncated = len(content) > _MAX_WEB_PAGE_CHARS or stream_capped
        from src.core.security.untrusted_envelopes import wrap_untrusted

        wrapped_content = wrap_untrusted(
            "web_content",
            content[:_MAX_WEB_PAGE_CHARS],
            attrs={"url": final_url},
        )
        return {
            "status": "ok",
            "url": final_url,
            "content": wrapped_content,
            "truncated": truncated,
        }
    except PermissionError as pe:
        return {"status": "error", "error": str(pe)}
    except Exception as e:
        return {"status": "error", "error": f"read_web_page failed: {e}"}
    finally:
        if resp is not None and hasattr(resp, "close"):
            try:
                resp.close()
            except Exception:
                pass
