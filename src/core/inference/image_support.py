"""Whether a model can see pictures (PK-9).

Nobody has to configure it: the first time a run has a picture, the model is asked for
the colors of a small generated one.  ``"imageModels"`` in a provider entry (names and
patterns such as ``qwen4-*``) decides without asking; an empty list means none.
"""

from __future__ import annotations

import base64
import fnmatch
import logging
import random
import re
import struct
import threading
import zlib
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

_COLORS: Dict[str, Tuple[int, int, int]] = {
    "red": (220, 20, 20), "green": (20, 170, 40), "blue": (30, 60, 220), "yellow": (240, 220, 20),
}
_WIDTH, _HEIGHT = 192, 96
_TIMEOUT_S = 120.0
_known: Dict[Tuple[str, str], bool] = {}
_lock = threading.Lock()


def _png(rows: Sequence[bytes], width: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    head = struct.pack(">IIBBBBB", width, len(rows), 8, 2, 0, 0, 0)
    pixels = zlib.compress(b"".join(b"\0" + row for row in rows))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")


def picture_part(data: bytes, media_type: str) -> Dict[str, Any]:
    """One picture in the form of OpenAI-compatible servers."""
    return {"type": "image_url", "image_url": {"url": f"data:{media_type};base64,{base64.b64encode(data).decode()}"}}


def eye_test() -> Tuple[List[Dict[str, Any]], List[str]]:
    """A request with three colored stripes, and the right answer (one of 24)."""
    colors = random.sample(sorted(_COLORS), 3)
    row = b"".join(bytes(_COLORS[color]) * (_WIDTH // 3) for color in colors)
    question = (
        "The picture has three vertical stripes. Name their colors from left to right. Choose from red, green, "
        "blue and yellow. Answer with three words only. If you cannot see a picture, answer: no picture."
    )
    content = [picture_part(_png([row] * _HEIGHT, _WIDTH), "image/png"), {"type": "text", "text": question}]
    return [{"role": "user", "content": content}], colors


def passed(answer: str, colors: Sequence[str]) -> bool:
    return re.findall(r"\b(red|green|blue|yellow)\b", answer.lower())[-3:] == list(colors)


def configured(provider: Optional[Mapping[str, Any]], model: str) -> Optional[bool]:
    """What the provider entry says; ``None`` when it says nothing."""
    names = provider.get("image_models") if isinstance(provider, Mapping) else None
    if not isinstance(names, (list, tuple)):
        return None
    return any(fnmatch.fnmatchcase(model.lower(), str(name).lower()) for name in names)


def _entry(provider: str) -> Optional[Mapping[str, Any]]:
    from src.core.inference.llm_manager import get_provider_manager

    adapter = get_provider_manager().get_provider(provider)
    entry = getattr(adapter, "provider", None)
    return entry if isinstance(entry, Mapping) else None


async def can_see(provider: Optional[str], model: Optional[str]) -> bool:
    """Whether *model* of *provider* reads pictures; asked at most once per process."""
    from src.core.inference import llm_manager
    from src.core.inference.thinking_utils import strip_thinking
    from src.core.orchestration.graph.nodes.frontier_messages import _extract_content_text

    if not provider or not model:
        return False
    try:
        said = configured(_entry(provider), model)
    except Exception as exc:
        logger.debug("image_support: no provider entry: %s", type(exc).__name__)
        said = None
    if said is not None:
        return said
    key = (provider.lower(), model.lower())
    with _lock:
        if key in _known:
            return _known[key]
    messages, colors = eye_test()
    try:
        response = await llm_manager.call_model(
            messages=messages, provider=provider, model=model, max_tokens=2_000, disable_thinking=True, timeout=_TIMEOUT_S
        )
        failed = isinstance(response, Mapping) and response.get("ok") is False
        sees = not failed and passed(strip_thinking(_extract_content_text(response)), colors)
    except Exception as exc:  # a server that refuses pictures
        logger.info("image_support: the server refused a picture: %s", type(exc).__name__)
        sees = False
    logger.info("image_support: %s can%s see pictures", model, "" if sees else "not")
    with _lock:
        _known[key] = sees
    return sees


def forget() -> None:
    """Ask again; for tests and after a change of the server."""
    with _lock:
        _known.clear()


__all__ = ["can_see", "configured", "eye_test", "forget", "passed", "picture_part"]
