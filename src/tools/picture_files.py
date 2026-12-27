"""Pictures that are files (PK-11): ``read_file`` shows them, ``--image`` adds them to a task."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from src.core.mcp.mcp_content import MAX_PICTURE_BYTES, PICTURES, Picture, read_picture, store_pictures

_STARTS = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")


def _starts_like_a_picture(header: bytes) -> bool:
    return header.startswith(_STARTS) or (header[:4] == b"RIFF" and header[8:12] == b"WEBP")


def _load(path: Path) -> Picture:
    """The picture in *path*; ``ValueError`` says in plain words why there is none."""
    size = path.stat().st_size
    if size > MAX_PICTURE_BYTES:
        raise ValueError(f"The picture has {size // 1_000_000} MB; the limit is {MAX_PICTURE_BYTES // 1_000_000} MB. Make a smaller copy.")
    picture = read_picture(path.read_bytes())
    if picture is None:
        raise ValueError("This is no readable png, jpeg or webp picture.")
    return picture


def picture_result(path: Path, header: bytes) -> Optional[Dict[str, Any]]:
    """The ``read_file`` result for a picture; ``None`` when *header* starts another kind of file.

    The tool pipeline stores the picture and names it in the text; the model sees it from there.
    """
    if not _starts_like_a_picture(header):
        return None
    try:
        picture = _load(path)
    except (OSError, ValueError) as exc:
        return {"path": str(path), "status": "error", "error": str(exc)}
    text = f"[picture 1: {picture.width}x{picture.height} {picture.suffix}]"
    return {"path": str(path), "status": "ok", "output": text, PICTURES: [picture]}


def add_pictures(task: str, files: Sequence[str], workdir: Optional[str]) -> str:
    """*task* with one line for every picture in *files*; ``ValueError`` names the file that fails."""
    pictures: List[Picture] = []
    for name in files:
        try:
            pictures.append(_load(Path(name).expanduser()))
        except (OSError, ValueError) as exc:
            reason = "there is no such file" if isinstance(exc, FileNotFoundError) else str(exc)
            raise ValueError(f"--image {name}: {reason}") from exc
    lines = "\n".join(f"[picture {n}: {p.width}x{p.height} {p.suffix}]" for n, p in enumerate(pictures, 1))

    class _Project:
        working_dir = str(Path(workdir or ".").resolve())

    stored = store_pictures(_Project, {"output": lines, PICTURES: pictures})
    if len(stored.get("images") or []) != len(pictures):
        raise ValueError("--image: the picture could not be stored in the project")
    return f"{task}\n\n{stored['output']}"


__all__ = ["add_pictures", "picture_result"]
