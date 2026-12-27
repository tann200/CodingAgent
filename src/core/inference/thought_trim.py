"""Earlier thinking in a form that is safe to send back to the model (FA26-45).

pytest-440, 2026-12-27: a thought went in circles until the 8,192-token limit.  It
was sent back whole, the next thought did the same, and about twenty in a row
filled the context again and again until the run timed out.
"""

from __future__ import annotations

import logging
import zlib
from typing import Optional

logger = logging.getLogger(__name__)

_LONG = 12_000  # characters, about 3,000 tokens
_HEAD, _TAIL = 2_000, 6_000
_WINDOW, _STEP = 4_000, 500
#: Prose and code shrink 2 to 4 times; a thought in a loop shrinks far more.
_LOOP_RATIO = 8.0


def _loop_start(text: str) -> Optional[int]:
    """Where *text* starts to repeat itself, or None."""
    for start in range(0, len(text) - _WINDOW + 1, _STEP):
        window = text[start : start + _WINDOW].encode("utf-8", "replace")
        if len(window) / len(zlib.compress(window)) >= _LOOP_RATIO:
            return start
    return None


def trim_thought(text: Optional[str]) -> Optional[str]:
    """*text* without a loop, and with the middle of a very long thought left out."""
    if not text or len(text) < _WINDOW:
        return text
    start = _loop_start(text)
    if start is not None:
        kept = text[: start + _STEP].rstrip()
        logger.warning("thought_trim: a thought repeated itself; %d of %d characters left out", len(text) - len(kept), len(text))
        text = kept + "\n[This thought went in circles; the repeats are left out. Decide and act.]"
    if len(text) <= _LONG:
        return text
    return f"{text[:_HEAD].rstrip()}\n[... middle of this thought left out ...]\n{text[-_TAIL:].lstrip()}"


__all__ = ["trim_thought"]
