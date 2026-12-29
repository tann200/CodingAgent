#!/usr/bin/env python3
"""Check that the MCP preset catalog's packages still exist and are maintained.

Asks the npm registry and PyPI about every package the catalog starts with
``npx`` or ``uvx``, and checks remote (http) entries by URL reachability.
Prints one line per catalog entry.  This script is not part of the tests —
the tests use no network — so run it by hand or from CI when the catalog
changes.

Usage:
    python scripts/check_mcp_catalog.py

Exit codes: 0 = every package exists and is maintained, 1 = something is
missing, deprecated, stale, or unreachable, 2 = catalog unreadable.
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

CATALOG_PATH = (
    Path(__file__).resolve().parents[1] / "src" / "config" / "mcp" / "presets" / "catalog.json"
)

TIMEOUT_SECONDS = 20
#: A package whose newest release is older than this is called stale.
STALE_DAYS = 545  # about 18 months


def _get_json(url: str) -> Tuple[Optional[Any], Optional[int]]:
    """Fetch a URL as JSON.  Returns (data, http_status); (None, status) on error."""
    request = urllib.request.Request(url, headers={"User-Agent": "codingagent-catalog-check"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            payload: Any = json.loads(response.read().decode("utf-8"))
            return payload, int(response.status)
    except urllib.error.HTTPError as exc:
        return None, int(exc.code)
    except Exception:
        return None, None


def _parse_iso(value: str) -> Optional[datetime]:
    """Parse an ISO-8601 date with or without a trailing Z as UTC."""
    try:
        cleaned = value.strip().replace("Z", "")
        parsed = datetime.fromisoformat(cleaned)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except ValueError:
        return None


def _days_since(iso_date: str) -> Optional[int]:
    """Whole days between an ISO date and now, or None when unparseable."""
    parsed = _parse_iso(iso_date) if iso_date else None
    if parsed is None:
        return None
    return (datetime.now(timezone.utc) - parsed).days


def _check_npm(package: str) -> str:
    """One-line maintenance verdict for an npm package."""
    url = "https://registry.npmjs.org/" + package.replace("/", "%2F")
    data, status = _get_json(url)
    if status == 404:
        return "MISSING (npm registry 404)"
    if data is None:
        return "UNREACHABLE (npm registry error)"
    versions: Dict[str, Any] = data.get("versions") or {}
    dist_tags: Dict[str, Any] = data.get("dist-tags") or {}
    latest = str(dist_tags.get("latest") or "")
    if not latest or latest not in versions:
        return "UNUSUAL (registry has no dist-tags.latest)"
    deprecated = versions[latest].get("deprecated")
    if isinstance(deprecated, str) and deprecated.strip():
        return f"DEPRECATED (npm latest {latest}): {deprecated.strip()}"
    release_date = str((data.get("time") or {}).get(latest) or "")
    age = _days_since(release_date)
    if age is not None and age > STALE_DAYS:
        return f"STALE (npm latest {latest}, {age} days old)"
    return f"ok (npm latest {latest}, {age if age is not None else '?'} days old)"


def _check_pypi(package: str) -> str:
    """One-line maintenance verdict for a PyPI package."""
    url = f"https://pypi.org/pypi/{package}/json"
    data, status = _get_json(url)
    if status == 404:
        return "MISSING (PyPI 404)"
    if data is None:
        return "UNREACHABLE (PyPI error)"
    info: Dict[str, Any] = data.get("info") or {}
    latest = str(info.get("version") or "")
    releases: Dict[str, List[Dict[str, Any]]] = data.get("releases") or {}
    files = releases.get(latest) or []
    upload_times = [
        str(item.get("upload_time_iso_8601") or item.get("upload_time") or "")
        for item in files
        if isinstance(item, dict)
    ]
    newest = max(upload_times) if upload_times else ""
    age = _days_since(newest)
    if not latest:
        return "UNUSUAL (PyPI returned no version)"
    if age is not None and age > STALE_DAYS:
        return f"STALE (PyPI latest {latest}, {age} days old)"
    return f"ok (PyPI latest {latest}, {age if age is not None else '?'} days old)"


def _check_url(url: str) -> str:
    """One-line reachability verdict for a remote (http) entry."""
    request = urllib.request.Request(url, headers={"User-Agent": "codingagent-catalog-check"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return f"ok (remote server answered HTTP {int(response.status)})"
    except urllib.error.HTTPError as exc:
        # A 4xx still proves the server is there and speaking; the remote
        # GitHub MCP server answers 401/405 without a token or a GET.
        if 400 <= int(exc.code) < 500:
            return f"ok (remote server answered HTTP {int(exc.code)}; auth or method expected)"
        return f"UNREACHABLE (remote server answered HTTP {int(exc.code)})"
    except Exception:
        return "UNREACHABLE (remote server error)"


def _check_entry(name: str, entry: Dict[str, Any]) -> Tuple[str, bool]:
    """One line and an ok-flag for one catalog entry."""
    cmd = entry.get("cmd")
    if isinstance(cmd, list) and cmd:
        program = str(cmd[0])
        if program == "npx":
            package = str(cmd[2]) if len(cmd) > 2 else ""
            if not package:
                return f"{name}: npx without a package name", False
            verdict = _check_npm(package)
            return f"{name}: npm {package}: {verdict}", verdict.startswith("ok")
        if program == "uvx":
            package = str(cmd[1]) if len(cmd) > 1 else ""
            if not package:
                return f"{name}: uvx without a package name", False
            verdict = _check_pypi(package)
            return f"{name}: pypi {package}: {verdict}", verdict.startswith("ok")
        return f"{name}: UNKNOWN PROGRAM {program!r} (expected npx or uvx)", False
    url = entry.get("url") or entry.get("endpoint")
    if url:
        verdict = _check_url(str(url))
        return f"{name}: remote {url}: {verdict}", verdict.startswith("ok")
    return f"{name}: NO COMMAND AND NO URL", False


def main() -> int:
    """Check every catalog entry; print one line per entry."""
    try:
        catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"cannot read {CATALOG_PATH}: {exc}", file=sys.stderr)
        return 2
    presets = catalog.get("presets") or {}
    if not isinstance(presets, dict) or not presets:
        print(f"no presets in {CATALOG_PATH}", file=sys.stderr)
        return 2

    problems = 0
    for name in sorted(presets):
        preset = presets[name]
        if not isinstance(preset, dict):
            continue
        entry = preset.get("entry")
        if not isinstance(entry, dict):
            continue  # aliases and aggregates have no entry of their own
        line, ok = _check_entry(str(name), entry)
        print(line)
        if not ok:
            problems += 1
    if problems:
        print(f"{problems} catalog entr{'y' if problems == 1 else 'ies'} need{'s' if problems == 1 else ''} attention")
        return 1
    print("all catalog packages exist and are maintained")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
