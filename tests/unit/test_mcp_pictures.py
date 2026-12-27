"""A picture from an MCP tool becomes a file and one line of text (PK-8)."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import struct
import zlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest

from src.core.mcp import mcp_content
from src.core.mcp.mcp_client import McpStdioClient
from src.core.mcp.mcp_content import PICTURES, read_picture, split_content, store_pictures
from src.core.mcp.mcp_http_client import McpHttpClient
from src.core.mcp.mcp_sse_client import McpSseClient
from src.core.mcp.mcp_ws_client import McpWsClient


def png(width: int = 4, height: int = 3, seed: int = 0) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = b"".join(b"\0" + bytes([seed % 256]) * width * 3 for _ in range(height))
    head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


JPEG = b"\xff\xd8\xff\xe0\x00\x04ab\xff\xc0\x00\x11\x08" + struct.pack(">HH", 30, 40) + b"\x03" + b"\0" * 12
WEBP = b"RIFF\0\0\0\0WEBPVP8X\x0a\0\0\0\0\0\0\0" + (639).to_bytes(3, "little") + (479).to_bytes(3, "little")


def block(data: bytes, kind: str = "image/png") -> Dict[str, Any]:
    return {"type": "image", "data": base64.b64encode(data).decode(), "mimeType": kind}


ANSWER = {"content": [{"type": "text", "text": "Rendered."}, block(png(1280, 720)), {"type": "text", "text": "Done."}]}


def _client(kind: str, monkeypatch: pytest.MonkeyPatch) -> Any:
    async def answer(*_args: Any, **_kwargs: Any) -> Dict[str, Any]:
        return ANSWER

    if kind == "stdio":
        client: Any = McpStdioClient("blender", ["x"])
        monkeypatch.setattr(client, "_request", answer)
    elif kind == "http":
        client = McpHttpClient(name="blender", url="http://127.0.0.1:1/mcp")
        client._connected = True
        monkeypatch.setattr(client, "_request", answer)
    else:
        maker = McpSseClient if kind == "sse" else McpWsClient
        client = maker(name="blender", url=f"{'http' if kind == 'sse' else 'ws'}://127.0.0.1:1/x")
        monkeypatch.setattr(client, "_send", answer)
    return client


@pytest.mark.parametrize("kind", ["stdio", "http", "sse", "ws"])
def test_no_transport_gives_picture_data_as_text(kind: str, monkeypatch: pytest.MonkeyPatch) -> None:
    result = asyncio.run(_client(kind, monkeypatch).call_tool("render", {}))
    assert result.content == "Rendered.\n[picture 1: 1280x720 png]\nDone."
    assert [p.data for p in result.pictures] == [png(1280, 720)]
    assert len(repr(result)) < 400, "a log line must not hold the picture"


@pytest.mark.parametrize("kind", ["stdio", "http", "sse", "ws"])
def test_the_registered_tool_hands_the_picture_on(kind: str, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(kind, monkeypatch)

    async def tools() -> List[Any]:
        found = [SimpleNamespace(name="render", description="", input_schema={}, parameters={})]
        client.tools = found
        return found

    monkeypatch.setattr(client, "list_tools", tools)
    entries: Dict[str, Any] = {}
    registry = SimpleNamespace(register=lambda name, fn, **_: entries.__setitem__(name, fn))
    asyncio.run(client.register_tools(registry))
    result = asyncio.run(next(iter(entries.values()))())
    assert result["ok"] and len(result[PICTURES]) == 1


def test_the_file_has_the_same_bytes_and_the_text_names_it(tmp_path: Path) -> None:
    text, pictures = split_content(ANSWER["content"])
    result = store_pictures(SimpleNamespace(working_dir=str(tmp_path)), {"ok": True, "output": text, PICTURES: pictures})
    image = result["images"][0]
    assert (tmp_path / image["path"]).read_bytes() == png(1280, 720)
    assert image["path"].startswith(".codingAgent/images/") and f"[picture 1: 1280x720 png, {image['path']}]" in result["output"]
    assert (image["width"], image["height"], image["media_type"]) == (1280, 720, "image/png")
    assert PICTURES not in result and len(json.dumps(result)) < 500


def test_a_wrapped_result_works_too(tmp_path: Path) -> None:
    text, pictures = split_content([block(png())])
    result = store_pictures(SimpleNamespace(working_dir=str(tmp_path)),
                            {"ok": True, "result": {"ok": True, "output": text, PICTURES: pictures}})
    assert result["result"]["images"] and PICTURES not in result["result"]


@pytest.mark.parametrize(("data", "size", "kind"), [
    (png(5, 6), (5, 6), "image/png"), (JPEG, (40, 30), "image/jpeg"), (WEBP, (640, 480), "image/webp"),
])
def test_size_and_type_come_from_the_bytes(data: bytes, size: Any, kind: str) -> None:
    picture = read_picture(data)
    assert picture and (picture.width, picture.height) == size and picture.media_type == kind
    _text, pictures = split_content([block(data, "text/html")])
    assert pictures[0].media_type == kind, "what the server says does not count"


@pytest.mark.parametrize("data", [b"MZ\x90\0" * 50, b"<svg onload=x>" * 9, b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"RIFF1234WEBP", b""])
def test_what_is_no_picture_is_not_kept(data: bytes) -> None:
    assert read_picture(data) is None
    text, pictures = split_content([block(data)])
    assert not pictures and (not data or base64.b64encode(data).decode()[:12] not in text)


def test_other_blocks_become_one_line(monkeypatch: pytest.MonkeyPatch) -> None:
    sound = {"type": "audio", "data": base64.b64encode(b"x" * 999).decode(), "mimeType": "audio/wav"}
    file = {"type": "resource", "resource": {"uri": "a", "blob": base64.b64encode(png()).decode()}}
    note = {"type": "resource", "resource": {"uri": "a", "text": "a note"}}
    link = {"type": "resource_link", "uri": "file:///a.blend"}
    text, pictures = split_content([sound, file, note, link, {"type": "image", "data": "%%%", "mimeType": "image/png"}])
    assert text.split("\n") == ["[audio/wav, 999 bytes: no picture, left out]", "[picture 1: 4x3 png]", "a note",
                                "[link: file:///a.blend]", "[image/png: not readable, left out]"]
    assert len(pictures) == 1
    monkeypatch.setattr(mcp_content, "MAX_PICTURE_BYTES", 20)
    text, pictures = split_content([block(png())])
    assert "too large" in text and not pictures


def test_the_folder_does_not_grow_for_ever(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_content, "_MOST_FILES", 3)
    run = SimpleNamespace(working_dir=str(tmp_path))
    paths = []
    for seed in range(5):
        text, pictures = split_content([block(png(seed=seed))])
        paths.append(tmp_path / store_pictures(run, {"output": text, PICTURES: pictures})["images"][0]["path"])
        os.utime(paths[-1], (seed + 1, seed + 1))
    assert [path.is_file() for path in paths] == [False, False, True, True, True]


def test_a_folder_that_leads_out_of_the_project_is_not_used(tmp_path: Path) -> None:
    project, outside = tmp_path / "project", tmp_path / "outside"
    (project / ".codingAgent").mkdir(parents=True)
    outside.mkdir()
    try:
        (project / ".codingAgent/images").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("links are not allowed here")
    text, pictures = split_content([block(png())])
    result = store_pictures(SimpleNamespace(working_dir=str(project)), {"output": text, PICTURES: pictures})
    assert not list(outside.iterdir()) and "images" not in result and "could not be stored" in result["output"]


def test_the_whole_tool_pipeline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.core.orchestration.orchestrator import Orchestrator

    orchestrator = Orchestrator(working_dir=str(tmp_path), deterministic=True)
    try:
        async def render(**_: Any) -> Dict[str, Any]:
            return mcp_content.with_pictures(await _client("stdio", monkeypatch).call_tool("render", {}))

        orchestrator.tool_registry.register(name="mcp__blender__render", fn=render, description="", origin="mcp",
                                            schema={"type": "object", "properties": {}})
        orchestrator.tool_registry.get("mcp__blender__render")["readOnly"] = True
        monkeypatch.setattr("src.core.orchestration.tool_execution_pipeline._run_permission_gate", lambda *_a, **_k: None)
        result = orchestrator.execute_tool({"name": "mcp__blender__render", "arguments": {}})
    finally:
        orchestrator.close()
    shown = json.dumps(result, default=str)
    assert result["ok"], shown
    assert ".codingAgent/images/" in shown and "1280x720" in shown and len(shown) < 1_500
    assert "iVBOR" not in shown and "_pictures" not in shown
    assert len(list((tmp_path / ".codingAgent/images").glob("*.png"))) == 1
