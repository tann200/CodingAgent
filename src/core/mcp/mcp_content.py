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


#: MCP-4 item 3: a server result longer than this is shortened in the answer;
#: the whole result is kept in a file that ``read_file`` can open.  The value
#: is the pipeline's default tool-result limit (``RESULT_MAX_CHARS``).  The
#: pipeline then applies its own per-tier ceiling on the shortened text; the
#: inline budget below keeps the marker inside even the smallest ceiling, so
#: the generic reducer does not cut the same text twice.
MCP_OUTPUT_MAX_CHARS = 8_000

#: The inline head+tail budget after shortening.  With the marker it stays
#: under the smallest per-tier ceiling (6,000 characters), so no tier trims
#: the marker away.
_OUTPUT_INLINE_BUDGET = 5_700

_OUTPUT_FOLDER = "tool-output"


def _slice_head_tail(text: str, budget: int) -> Tuple[str, int]:
    """Slice *text* into head + tail within *budget* chars; return (body, omitted)."""
    if len(text) <= budget:
        return text, 0
    safe_budget = max(80, budget)
    head_len = max(32, int(safe_budget * 0.40))
    tail_len = max(32, safe_budget - head_len)
    if head_len + tail_len >= len(text):
        return text, 0
    omitted = len(text) - head_len - tail_len
    return text[:head_len] + "\n...\n" + text[-tail_len:], omitted


def store_long_output(working_dir: Any, tool_name: str, result: Any) -> Any:
    """MCP-4 item 3: shorten a long MCP result; the whole result goes to a file.

    The file is kept below the project's agent-context folder, where
    ``read_file`` can open it (and redacts it on the way); the shortened
    answer says the path and what to do now.  Pictures and structured
    (non-text) output are left alone; without a working directory or when the
    file cannot be written, the result travels unchanged and the pipeline's
    generic reduction still applies.
    """
    if not isinstance(result, dict) or result.get("ok") is not True:
        return result
    output = result.get("output")
    if not isinstance(output, str) or len(output) <= MCP_OUTPUT_MAX_CHARS:
        return result
    if not working_dir:
        return result
    try:
        workdir = Path(str(working_dir))
        from src.tools.tools_config import agent_context_path

        folder = Path(agent_context_path(workdir)) / _OUTPUT_FOLDER
        folder.mkdir(parents=True, exist_ok=True)
        if not folder.resolve().is_relative_to(workdir.resolve()):
            return result
        encoded = output.encode("utf-8")
        path = folder / f"{hashlib.sha256(encoded).hexdigest()[:20]}.txt"
        if path.is_file():
            path.touch()
        else:
            _make_room(folder, len(encoded))
            path.write_bytes(encoded)
        relative = path.relative_to(workdir).as_posix()
    except (OSError, ValueError) as exc:
        logger.warning("mcp_content: long result not stored: %s", type(exc).__name__)
        return result
    body, omitted = _slice_head_tail(output, _OUTPUT_INLINE_BUDGET)
    answer = dict(result)
    answer["output"] = (
        body
        + f"\n[... {omitted} characters omitted; the whole result of {tool_name} "
        + f"is kept in {relative} - open it with read_file "
        + "(start_line and end_line choose lines) ...]"
    )
    return answer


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


__all__ = [
    "MAX_PICTURE_BYTES",
    "MCP_OUTPUT_MAX_CHARS",
    "PICTURES",
    "Picture",
    "read_picture",
    "split_content",
    "store_long_output",
    "store_pictures",
    "with_pictures",
]
