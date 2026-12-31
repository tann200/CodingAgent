"""Holding back the tail of a stream so a secret cut in two by chunks cannot arrive.

N1 moved this out of ``run_headless``: a key can be cut in two by chunks, so the
last characters of every flush are held back until the next chunk decides whether
they were the start of a secret or ordinary text. The headless stream format and
the ACP agent both use this class; the behaviour is unchanged for headless.
"""
from __future__ import annotations

import re
from typing import Callable

_STREAM_OVERLAP = 96
_SECRET_HOLD_RE = re.compile(
    r"(?:sk-|gh[pousr]_|github_pat_|AKIA|ASIA|AIza|xox[a-zA-Z]-|nvapi-|gsk_|hf_|glpat-|npm_|pypi-|pplx-|eyJ|Bearer\s|Basic\s|-----BEGIN|\b(?:password|passwd|secret|api[_-]?key|token)\s*[:=])\S*$",
    re.IGNORECASE,
)


class StreamRedactor:
    """Redact streamed text; hold back a tail that might be the start of a secret.

    ``feed`` adds one chunk and returns the redacted text that is safe to emit
    now (possibly empty — a held tail waits for the next chunk). ``flush`` ends
    the stream and returns whatever the held tail was, redacted. ``had_output``
    says whether anything was emitted, so a caller can decide on a fallback.
    """

    def __init__(self, redact: Callable[[str], str]) -> None:
        self._redact = redact
        self._buffer = ""
        self._had_output = False

    @property
    def had_output(self) -> bool:
        return self._had_output

    def feed(self, text: str) -> str:
        """Add one chunk; return the redacted text that is safe to emit now."""
        if not text:
            return ""
        self._buffer += str(text)
        return self._drain(final=False)

    def flush(self) -> str:
        """End of stream: return the held tail, redacted (possibly empty)."""
        return self._drain(final=True)

    def _drain(self, *, final: bool) -> str:
        if not self._buffer:
            return ""
        redacted = self._redact(self._buffer)
        if final:
            self._buffer = ""
            self._had_output = True
            return redacted
        m = _SECRET_HOLD_RE.search(redacted)
        if m is not None and len(redacted) - m.start() < _STREAM_OVERLAP:
            emit, self._buffer = redacted[: m.start()], redacted[m.start() :]
            if emit:
                self._had_output = True
            return emit
        self._buffer = ""
        self._had_output = True
        return redacted


__all__ = ["StreamRedactor"]
