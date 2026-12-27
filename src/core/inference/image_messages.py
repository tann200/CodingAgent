"""Show pictures to a model that can see (PK-10).

The history holds only the line that names a stored picture.  Right before a request the
picture itself is added after that line, in a user message: many servers refuse pictures
in tool messages.  So base64 never reaches the history, the notes, the logs or the disk.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from src.core.inference.image_support import can_see, picture_part
from src.core.mcp.mcp_content import MAX_PICTURE_BYTES, read_picture

logger = logging.getLogger(__name__)

#: The line that ``mcp_content.store_pictures`` writes.  Only files of that folder are shown.
_LINE = re.compile(r"\[picture \d+: \d+x\d+ \w+, ([\w.-]+/images/[0-9a-f]{20}\.(?:png|jpeg|webp))\]")
#: At least so many of the newest pictures are shown.  Old ones leave in steps of the same
#: size, because every change of the beginning costs the server its prompt cache.
_NEWEST = 3
_BLIND = "\n[This model cannot see pictures. Use sizes, measurements and other output instead.]"


def picture_tokens(width: int, height: int) -> int:
    return max(100, min(4_000, width * height // 750))


def _shown(paths: Sequence[str]) -> List[str]:
    return list(paths[max(0, (len(paths) - _NEWEST) // _NEWEST * _NEWEST) :])


def _load(root: Path, name: str) -> Optional[Tuple[Dict[str, Any], int]]:
    """``(message part, tokens)`` of a stored picture; ``None`` when it is gone or no picture."""
    from src.tools.tools_config import agent_context_path

    folder = Path(agent_context_path(root)) / "images"
    path = folder / Path(name).name
    try:
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()) or path.stat().st_size > MAX_PICTURE_BYTES:
            return None
        picture = read_picture(path.read_bytes())
    except OSError:
        return None
    if picture is None:
        return None
    return picture_part(picture.data, picture.media_type), picture_tokens(picture.width, picture.height)


async def with_pictures(
    messages: List[Dict[str, Any]], orchestrator: Any, provider: Optional[str], model: Optional[str]
) -> List[Dict[str, Any]]:
    """*messages* with the newest stored pictures; the given list and its messages stay as they are."""
    if orchestrator is None or not isinstance(messages, list):
        return messages
    found: Dict[int, List[str]] = {}
    for index, message in enumerate(messages):
        text = message.get("content") if isinstance(message, Mapping) else None
        if isinstance(text, str) and message.get("role") in ("tool", "user") and "/images/" in text:
            names = list(dict.fromkeys(_LINE.findall(text)))
            if names:
                found[index] = names
    if not found:
        return messages
    if not await can_see(provider, model):
        return [{**m, "content": m["content"] + _BLIND} if i in found else m for i, m in enumerate(messages)]
    keep = set(_shown([f"{index}:{name}" for index, names in found.items() for name in names]))
    root = Path(str(getattr(orchestrator, "working_dir", "") or "."))
    result: List[Dict[str, Any]] = []
    waiting: List[Dict[str, Any]] = []
    tokens = 0
    for index, message in enumerate(messages):
        if waiting and message.get("role") != "tool":  # after the last result of the turn
            result.append({"role": "user", "content": waiting})
            waiting = []
        result.append(message)
        for name in found.get(index, []):
            loaded = _load(root, name) if f"{index}:{name}" in keep else None
            if loaded is not None:
                waiting += [{"type": "text", "text": f"Picture {name}:"}, loaded[0]]
                tokens += loaded[1]
    if waiting:
        result.append({"role": "user", "content": waiting})
    try:
        orchestrator._picture_tokens = tokens  # the budget of the next prompt leaves room for them
    except AttributeError:
        logger.debug("image_messages: no place for the count")
    return result


__all__ = ["picture_tokens", "with_pictures"]
