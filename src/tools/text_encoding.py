"""Text files that are not UTF-8 are read, changed, and keep their encoding (FE30-9).

Old projects and some Windows programs still write Latin-1, the code page of Windows, or UTF-16.  The bytes
that nobody changed stay the same, whatever the code page really was: each byte is read as one letter and
written back as the same byte.
"""

from __future__ import annotations

import codecs
from pathlib import Path
from typing import Optional

_BOMS = ((codecs.BOM_UTF16_LE, "utf-16-le"), (codecs.BOM_UTF16_BE, "utf-16-be"))
#: Control characters that no text has; a file with one of them is no text.
_NEVER = frozenset(range(32)) - {7, 8, 9, 10, 11, 12, 13, 27}
_MOST = 8 * 1024 * 1024


def encoding_of(raw: bytes, cut: bool = False) -> Optional[str]:
    """The encoding of a text, or ``None`` for something else; *cut*: the last letter may be half."""
    for mark, name in _BOMS:
        if raw.startswith(mark) and not raw.startswith(codecs.BOM_UTF32_LE):
            try:
                codecs.getincrementaldecoder(name)().decode(raw, final=not cut)
                return name
            except UnicodeDecodeError:
                return None
    try:
        codecs.getincrementaldecoder("utf-8")().decode(raw, final=not cut)
        return None if b"\0" in raw else "utf-8"
    except UnicodeDecodeError:
        pass
    if _NEVER & set(raw):
        return None
    try:
        raw.decode("cp1252")
        return "cp1252"
    except UnicodeDecodeError:
        return "latin-1"


def encoding_for(path: Path) -> str:
    """The encoding in which *path* has to be written; UTF-8 for a new file."""
    try:
        with path.open("rb") as stream:
            raw = stream.read(_MOST)
    except OSError:
        return "utf-8"
    return encoding_of(raw, cut=len(raw) == _MOST) or "utf-8"


def text_of(path: Path) -> str:
    """The text with ``\\n``; what cannot be read is shown as well as it can be."""
    try:
        raw = path.read_bytes()
    except OSError:
        return ""
    return raw.decode(encoding_of(raw) or "utf-8", errors="replace").replace("\r\n", "\n")


def check_letters(text: str, encoding: str, name: str) -> None:
    """Raises ValueError with words for the model when *text* does not fit."""
    try:
        text.encode(encoding)
    except UnicodeEncodeError as exc:
        raise ValueError(
            f"{name} is a {encoding} file, and {text[exc.start]!r} cannot be written in it. Use another letter, or ask the user to convert the file to UTF-8."
        ) from exc


__all__ = ["check_letters", "encoding_for", "encoding_of", "text_of"]
