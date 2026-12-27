"""How files that hold no code begin, by file ending.

The security scan reads text.  A picture, a sound, a font, a document or a 3D model has none, so
it is left out and named in the report, but only when its first bytes fit its ending.
"""

from __future__ import annotations

from typing import Dict, Tuple

_ZIP = (b"PK\x03\x04", b"PK\x05\x06")
ASSET_SIGNATURES: Dict[str, Tuple[bytes, ...]] = {
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".gif": (b"GIF87a", b"GIF89a"),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".ico": (b"\x00\x00\x01\x00",),
    ".webp": (b"RIFF",),
    ".wav": (b"RIFF",),
    ".ogg": (b"OggS",),
    ".mp3": (b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"),
    ".flac": (b"fLaC",),
    ".ttf": (b"\x00\x01\x00\x00", b"true"),
    ".otf": (b"OTTO",),
    ".woff": (b"wOFF",),
    ".woff2": (b"wOF2",),
    ".pdf": (b"%PDF-",),
    ".xlsx": _ZIP,
    ".docx": _ZIP,
    ".pptx": _ZIP,
    ".sqlite": (b"SQLite f",),
    ".sqlite3": (b"SQLite f",),
    ".db": (b"SQLite f",),
    ".glb": (b"glTF",),
    ".blend": (b"BLENDER", b"\x28\xb5\x2f\xfd", b"\x1f\x8b"),
}

__all__ = ["ASSET_SIGNATURES"]
