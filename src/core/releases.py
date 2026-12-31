"""Which version is the newest, and how this one was installed (TUI-19).

One question to ``github.com``: where ``releases/latest`` leads. No data about the user, the
project or the computer is sent with it, and an answer is only used when it looks like a version.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
from pathlib import Path
from typing import Tuple

logger = logging.getLogger(__name__)

REPOSITORY = "https://github.com/tann200/CodingAgent"
MAIN = f"{REPOSITORY}/archive/refs/heads/main.zip"
_TAG = re.compile(r"/releases/tag/v(\d{1,5}(?:\.\d{1,5}){1,3})$")
_ONCE_A_DAY_S = 24 * 3600


def installed_version() -> str:
    """The version of the installed package; empty for source files without one."""
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("codingagent")
    except PackageNotFoundError:
        return ""


def how_installed() -> str:
    """``"uv"`` (as the guide says), ``"source"`` (a copy of the repository) or ``"other"``."""
    from importlib.metadata import PackageNotFoundError, distribution

    try:
        origin = json.loads(distribution("codingagent").read_text("direct_url.json") or "{}")
    except (PackageNotFoundError, ValueError):
        return "source"
    if isinstance(origin, dict) and (origin.get("dir_info") or {}).get("editable"):
        return "source"
    return "uv" if (Path(sys.prefix) / "uv-receipt.toml").is_file() else "other"


def newest_version(timeout: float = 5.0) -> str:
    """The version of the newest release; empty when there is none yet. Raises when nobody answers."""
    import httpx

    answer = httpx.head(f"{REPOSITORY}/releases/latest", timeout=timeout, follow_redirects=False)
    if answer.status_code not in (301, 302, 303, 307, 308):
        raise OSError(f"github.com answered {answer.status_code}")
    found = _TAG.search(answer.headers.get("location", ""))
    return found.group(1) if found else ""


def is_newer(one: str, other: str) -> bool:
    def parts(text: str) -> Tuple[int, ...]:
        return tuple(int(number) for number in re.findall(r"\d+", text)[:4])

    return bool(one) and bool(other) and parts(one) > parts(other)


def _allowed() -> bool:
    from src.core import config_loader
    from src.core.io_utils import is_private_mode

    if is_private_mode() or os.environ.get("CODINGAGENT_OFFLINE_TEST_ISOLATION") or os.environ.get("CODINGAGENT_NO_UPDATE_CHECK"):
        return False
    return config_loader.get("update_check", True) is not False


def update_words() -> str:
    """One line when a newer release exists. Asks at most once a day; never raises. Call it on a thread."""
    from src.core.io_utils import atomic_write_json
    from src.core.paths import get_data_dir

    try:
        installed = installed_version()
        if not installed or not _allowed() or how_installed() == "source":
            return ""
        kept = get_data_dir() / "update_check.json"
        try:
            said = json.loads(kept.read_text(encoding="utf-8"))
            asked, newest = float(said["asked"]), str(said["newest"])
        except (OSError, ValueError, KeyError, TypeError):
            asked, newest = 0.0, ""
        if not 0 <= time.time() - asked < _ONCE_A_DAY_S:
            try:
                newest = newest_version()
            except Exception as exc:  # no internet: the next try is tomorrow too
                logger.debug("update check: %s", type(exc).__name__)
            atomic_write_json(kept, {"asked": time.time(), "newest": newest})
        if not re.fullmatch(r"[\d.]{1,30}", newest) or not is_newer(newest, installed):
            return ""
        return f"CodingAgent {newest} is out (this is {installed}): codingagent upgrade"
    except Exception as exc:
        logger.debug("update check: %s", type(exc).__name__)
        return ""


__all__ = ["MAIN", "REPOSITORY", "how_installed", "installed_version", "is_newer", "newest_version", "update_words"]
