"""PK-11: read_file shows a picture of the project, and --image adds one to a task."""

import json
from types import SimpleNamespace

import pytest

from src.cli.arg_parser import parse_args
from src.core.inference import image_messages
from src.core.inference.image_messages import with_pictures
from src.core.mcp.mcp_content import MAX_PICTURE_BYTES, PICTURES, store_pictures
from src.tools._file_io import read_file
from src.tools.picture_files import add_pictures
from tests.unit.test_mcp_pictures import JPEG, WEBP, png


@pytest.fixture(autouse=True)
def sees(monkeypatch):
    async def yes(*_):
        return True

    monkeypatch.setattr(image_messages, "can_see", yes)


@pytest.mark.asyncio
@pytest.mark.parametrize("name,data", [("shot.png", png(1200, 750)), ("shot.jpg", JPEG), ("shot.webp", WEBP), ("odd.txt", png())])
async def test_a_picture_reaches_the_model(tmp_path, name, data):
    (tmp_path / name).write_bytes(data)
    orch = SimpleNamespace(working_dir=str(tmp_path))
    result = store_pictures(orch, read_file(name, workdir=tmp_path))
    assert result["status"] == "ok" and PICTURES not in result and result["images"]
    sent = await with_pictures([{"role": "tool", "content": json.dumps(result)}], orch, "basalt", "qwen4")
    assert "base64," in json.dumps(sent[-1])


def test_a_renamed_text_file_is_text(tmp_path):
    (tmp_path / "fake.png").write_text("hello")
    assert read_file("fake.png", workdir=tmp_path)["content"] == "hello"


def test_a_broken_or_huge_picture_says_why(tmp_path):
    (tmp_path / "broken.png").write_bytes(png()[:14])
    assert "no readable" in read_file("broken.png", workdir=tmp_path)["error"]
    with (tmp_path / "huge.png").open("wb") as handle:
        handle.write(png())
        handle.truncate(MAX_PICTURE_BYTES + 1)
    assert "smaller copy" in read_file("huge.png", workdir=tmp_path)["error"]


def test_other_binary_files_stay_refused(tmp_path):
    (tmp_path / "a.bin").write_bytes(b"\0\1\2")
    assert "Binary" in read_file("a.bin", workdir=tmp_path)["error"]


def test_a_picture_outside_the_project_stays_blocked(tmp_path):
    inside = tmp_path / "project"
    inside.mkdir()
    (tmp_path / "out.png").write_bytes(png())
    try:
        result = read_file("../out.png", workdir=inside)
    except PermissionError:
        return
    assert result["status"] != "ok" and PICTURES not in result


@pytest.mark.asyncio
async def test_image_option_shows_the_picture_with_the_task(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (tmp_path / "wish.png").write_bytes(png(800, 600))
    task = add_pictures("Make it look like this.", [str(tmp_path / "wish.png")], str(project))
    assert task.startswith("Make it look like this.\n\n[picture 1: 800x600 png, .codingAgent/images/")
    sent = await with_pictures([{"role": "user", "content": task}], SimpleNamespace(working_dir=str(project)), "basalt", "qwen4")
    assert "base64," in json.dumps(sent[-1])


def test_image_option_names_the_wrong_file(tmp_path):
    with pytest.raises(ValueError, match="missing.png: there is no such file"):
        add_pictures("x", [str(tmp_path / "missing.png")], str(tmp_path))
    (tmp_path / "text.png").write_text("hello")
    with pytest.raises(ValueError, match="no readable"):
        add_pictures("x", [str(tmp_path / "text.png")], str(tmp_path))


def test_image_needs_a_task(capsys):
    assert parse_args(["--task", "x", "--image", "a.png", "--image", "b.png"]).image == ["a.png", "b.png"]
    with pytest.raises(SystemExit):
        parse_args(["--image", "a.png"])
    assert "--image needs --task" in capsys.readouterr().err
