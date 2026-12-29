"""The attachments of a failing test as evidence (CI-7, day ticket D13).

The details of one test list its attachments: a text comes with its end
and the lines around its error, a picture is collected for a model that
can see (PK-10, PK-11 — it travels under the tool result's ``PICTURES``
key so the pipeline stores it below the project), and a video, a trace
or anything else is only named, with its address.  Addresses are
confined to the report folder: an absolute or escaping path is named,
not opened.

Split out of ``src/tools/ci_tools.py`` so that module stays within its
size limit; the tool module calls ``attachment_entries`` and puts the
result into the answer of ``test=<name>``.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.core.ci.report_files import TestCase

#: At most this many attachments of one test are listed.
_MAX_ATTACHMENTS_LISTED = 10
#: At most this many pictures of one answer are shown to a seeing model.
_MAX_IMAGES_SHOWN = 4
#: A text attachment is read up to this many bytes, and its excerpt up to
#: this many characters.
_ATTACHMENT_MAX_BYTES = 2 * 1024 * 1024
_ATTACHMENT_MAX_CHARS = 4000
#: The end of a text attachment that is kept, and the lines around an
#: error that are kept with it.
_ATTACHMENT_TAIL_LINES = 30
_ATTACHMENT_CONTEXT_LINES = 3

_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")
_VIDEO_EXTS = (".mp4", ".webm", ".avi", ".mov", ".mkv")
_TEXT_EXTS = (
    ".txt", ".log", ".md", ".json", ".xml", ".csv", ".out", ".err",
    ".html", ".htm", ".yaml", ".yml",
)
#: A line of a text attachment that reads as an error.
_ERROR_HINT = re.compile(
    r"error|exception|fail|assert|traceback|refused|timeout|fatal|panic",
    re.IGNORECASE,
)


def _attachment_kind(attachment: Any) -> str:
    """text, image, video, trace or other — by the type and the name."""
    type_text = str(getattr(attachment, "type", "") or "").lower()
    name = str(getattr(attachment, "name", "") or "").lower()
    path = str(getattr(attachment, "path", "") or "").lower()
    if type_text.startswith("image/") or name.endswith(_IMAGE_EXTS) or path.endswith(_IMAGE_EXTS):
        return "image"
    if type_text.startswith("video/") or name.endswith(_VIDEO_EXTS) or path.endswith(_VIDEO_EXTS):
        return "video"
    if "trace" in name or path.endswith(".trace"):
        return "trace"
    if type_text.startswith("text/") or name.endswith(_TEXT_EXTS) or path.endswith(_TEXT_EXTS):
        return "text"
    return "other"


def _resolve_attachment(base: Optional[Path], path: str) -> Optional[Path]:
    """The attachment file under *base*, or None when it is not there.

    An absolute address or one that leads out of the report folder is
    named but not opened; a file that is not in the folder is named too.
    """
    if base is None or not path:
        return None
    candidate = Path(path)
    if candidate.is_absolute():
        return None
    full = base / candidate
    try:
        if not full.resolve().is_relative_to(base.resolve()):
            return None
    except OSError:
        return None
    if not full.is_file():
        return None
    return full


def _text_excerpt(text: str) -> str:
    """The end of a text and the lines around its error (CI-7).

    A text that fits is given whole.  A longer one keeps its end and the
    lines around the first error, and says what was left out.
    """
    if len(text) <= _ATTACHMENT_MAX_CHARS:
        return text
    lines = text.splitlines()
    if len(lines) <= _ATTACHMENT_TAIL_LINES + 2 * _ATTACHMENT_CONTEXT_LINES:
        return text[:_ATTACHMENT_MAX_CHARS] + "\n… (cut)"
    error_index = next(
        (index for index, line in enumerate(lines) if _ERROR_HINT.search(line)), None
    )
    tail_start = len(lines) - _ATTACHMENT_TAIL_LINES
    keep = set(range(tail_start, len(lines)))
    if error_index is not None and error_index < tail_start:
        low = max(0, error_index - _ATTACHMENT_CONTEXT_LINES)
        high = min(tail_start, error_index + _ATTACHMENT_CONTEXT_LINES + 1)
        keep.update(range(low, high))
    kept = sorted(keep)
    out: List[str] = []
    previous = None
    if kept and kept[0] > 0:
        out.append(f"… ({kept[0]} lines left out) …")
    for index in kept:
        if previous is not None and index > previous + 1:
            out.append(f"… ({index - previous - 1} lines left out) …")
        out.append(lines[index])
        previous = index
    excerpt = "\n".join(out)
    if len(excerpt) > _ATTACHMENT_MAX_CHARS:
        excerpt = excerpt[-_ATTACHMENT_MAX_CHARS:]
    return excerpt


def attachment_entries(
    case: TestCase, base: Optional[Path]
) -> Tuple[List[Dict[str, Any]], List[Any], int]:
    """The attachments of one case as evidence (CI-7).

    Returns ``(entries, pictures, more)``.  A text attachment comes with
    its end and the lines around its error; a picture is collected for a
    seeing model (PK-10, PK-11); a video, a trace and anything else is
    only named, with its address.
    """
    from src.core.mcp.mcp_content import MAX_PICTURE_BYTES, read_picture

    entries: List[Dict[str, Any]] = []
    pictures: List[Any] = []
    shown = 0
    for attachment in case.attachments[:_MAX_ATTACHMENTS_LISTED]:
        kind = _attachment_kind(attachment)
        entry: Dict[str, Any] = {
            "name": attachment.name,
            "kind": kind,
            "type": attachment.type,
            "address": attachment.path,
        }
        full = _resolve_attachment(base, attachment.path)
        if kind == "text":
            content: Optional[str] = None
            if full is not None:
                try:
                    raw = full.read_bytes()[:_ATTACHMENT_MAX_BYTES]
                    content = _text_excerpt(raw.decode("utf-8", errors="replace"))
                except OSError:
                    content = None
            entry["content"] = content
            if content is None:
                entry["note"] = "the file is not in the report folder; only its name is known"
        elif kind == "image":
            picture = None
            if full is not None and shown < _MAX_IMAGES_SHOWN:
                try:
                    data = full.read_bytes()
                    if len(data) <= MAX_PICTURE_BYTES:
                        picture = read_picture(data)
                except OSError:
                    picture = None
            if picture is not None:
                pictures.append(picture)
                entry["media_type"] = picture.media_type
                entry["width"] = picture.width
                entry["height"] = picture.height
                entry["shown"] = True
                shown += 1
            else:
                entry["shown"] = False
                entry["note"] = "the picture is not in the report folder; only its name is known"
        # video, trace and other: only the name and the address above.
        entries.append(entry)
    more = max(len(case.attachments) - _MAX_ATTACHMENTS_LISTED, 0)
    return entries, pictures, more
