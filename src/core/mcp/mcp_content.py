"""Text and pictures in the answer of an MCP tool (PK-8).

Every client once put the base64 data of a picture into the text for the model, so one
screenshot could fill the context.  Here an answer is split: text stays text, a picture
is carried as bytes and later stored as a file, and other data becomes one line.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import logging
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

logger = logging.getLogger(__name__)

#: Key under which pictures travel from the client to the tool pipeline.
PICTURES = "_pictures"
MAX_PICTURE_BYTES = 10_000_000
_MOST_FILES = 200
_MOST_BYTES = 200_000_000
_FOLDER = "images"


@dataclass(frozen=True)
class Picture:
    media_type: str
    width: int
    height: int
    data: bytes = field(repr=False)

    @property
    def suffix(self) -> str:
        return self.media_type.rsplit("/", 1)[-1]


def _jpeg_size(data: bytes) -> Optional[Tuple[int, int]]:
    at = 2
    while at + 9 < len(data):
        if data[at] != 0xFF:
            return None
        kind = data[at + 1]
        if kind == 0xFF:  # filling
            at += 1
            continue
        if 0xC0 <= kind <= 0xCF and kind not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", data[at + 5 : at + 9])
            return width, height
        at += 2 + int(struct.unpack(">H", data[at + 2 : at + 4])[0])
    return None


def _webp_size(data: bytes) -> Optional[Tuple[int, int]]:
    kind = data[12:16]
    if kind == b"VP8X" and len(data) >= 30:
        return int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
    if kind == b"VP8L" and len(data) >= 25:
        bits = int.from_bytes(data[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if kind == b"VP8 " and len(data) >= 30:
        width, height = struct.unpack("<HH", data[26:30])
        return width & 0x3FFF, height & 0x3FFF
    return None


def read_picture(data: bytes) -> Optional[Picture]:
    """The picture in *data*, judged by its bytes; ``None`` when it is none."""
    size: Optional[Tuple[int, int]] = None
    media_type = ""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR" and len(data) >= 24:
        media_type, size = "image/png", struct.unpack(">II", data[16:24])
    elif data[:3] == b"\xff\xd8\xff":
        media_type, size = "image/jpeg", _jpeg_size(data)
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        media_type, size = "image/webp", _webp_size(data)
    if size is None or not (0 < size[0] <= 65_535 and 0 < size[1] <= 65_535):
        return None
    return Picture(media_type, size[0], size[1], data)


def _binary(encoded: Any, said: Any, pictures: List[Picture]) -> str:
    """One line for base64 data; a picture is added to *pictures*."""
    text = encoded if isinstance(encoded, str) else ""
    kind = str(said or "data")[:60].replace("\n", " ")
    size = len(text) * 3 // 4
    if size > MAX_PICTURE_BYTES:
        return f"[{kind}, {size // 1_000_000} MB: too large, left out]"
    try:
        data = base64.b64decode("".join(text.split()), validate=True)
    except (binascii.Error, ValueError):
        return f"[{kind}: not readable, left out]"
    picture = read_picture(data)
    if picture is None:
        return f"[{kind}, {len(data)} bytes: no picture, left out]"
    pictures.append(picture)
    return f"[picture {len(pictures)}: {picture.width}x{picture.height} {picture.suffix}]"


def split_content(raw: Any) -> Tuple[Any, List[Picture]]:
    """``(text, pictures)`` of the ``content`` of a ``tools/call`` answer."""
    if not isinstance(raw, list):
        return raw, []
    parts: List[str] = []
    pictures: List[Picture] = []
    for block in raw:
        if not isinstance(block, Mapping):
            parts.append(str(block))
            continue
        inner = block.get("resource")
        source: Mapping[str, Any] = inner if isinstance(inner, Mapping) else block
        encoded = source.get("blob") if source is inner else source.get("data")
        if source.get("text"):
            parts.append(str(source["text"]))
        elif encoded and not (block.get("type") or source.get("mimeType")) and len(str(encoded)) < 200:
            parts.append(str(encoded))  # a server that does not keep to the format: short plain text
        elif encoded:
            parts.append(_binary(encoded, source.get("mimeType") or block.get("type"), pictures))
        elif block.get("uri"):
            parts.append(f"[link: {str(block['uri'])[:500]}]")
    return "\n".join(part for part in parts if part), pictures


def with_pictures(result: Any) -> Dict[str, Any]:
    """The tool result for an :class:`McpToolResult`; pictures travel next to the text."""
    if not result.ok:
        return {"ok": False, "error": result.error}
    answer: Dict[str, Any] = {"ok": True, "output": result.content}
    if result.pictures:
        answer[PICTURES] = list(result.pictures)
    return answer


def _make_room(folder: Path, needed: int) -> None:
    files = sorted((f for f in folder.iterdir() if f.is_file()), key=lambda f: f.stat().st_mtime)
    total = sum(f.stat().st_size for f in files) + needed
    while files and (len(files) >= _MOST_FILES or total > _MOST_BYTES):
        oldest = files.pop(0)
        total -= oldest.stat().st_size
        oldest.unlink(missing_ok=True)


def _store(picture: Picture, workdir: Path) -> str:
    """Write *picture* below the project; returns its path from there."""
    from src.tools.tools_config import agent_context_path

    folder = Path(agent_context_path(workdir)) / _FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    if not folder.resolve().is_relative_to(workdir.resolve()):
        raise PermissionError("the folder for pictures leads out of the project")
    path = folder / f"{hashlib.sha256(picture.data).hexdigest()[:20]}.{picture.suffix}"
    if path.is_file():
        path.touch()
    else:
        _make_room(folder, len(picture.data))
        path.write_bytes(picture.data)
    return path.relative_to(workdir).as_posix()


def store_pictures(orchestrator: Any, result: Any) -> Any:
    """Replace the bytes in *result* by files: ``images`` lists them, the text names them."""
    if not isinstance(result, dict):
        return result
    if isinstance(result.get("result"), dict) and PICTURES in result["result"]:
        return {**result, "result": store_pictures(orchestrator, result["result"])}
    if PICTURES not in result:
        return result
    result = dict(result)
    pictures: List[Picture] = result.pop(PICTURES)
    text, images = str(result.get("output") or ""), []
    for number, picture in enumerate(pictures, 1):
        label = f"[picture {number}: {picture.width}x{picture.height} {picture.suffix}"
        try:
            path = _store(picture, Path(str(orchestrator.working_dir)))
        except (OSError, AttributeError) as exc:
            logger.warning("mcp_content: picture not stored: %s", type(exc).__name__)
            text = text.replace(f"{label}]", f"{label}, could not be stored]", 1)
            continue
        text = text.replace(f"{label}]", f"{label}, {path}]", 1)
        images.append({"path": path, "media_type": picture.media_type, "width": picture.width, "height": picture.height})
    result["output"] = text
    if images:
        result["images"] = images
    return result


__all__ = ["MAX_PICTURE_BYTES", "PICTURES", "Picture", "read_picture", "split_content", "store_pictures", "with_pictures"]
