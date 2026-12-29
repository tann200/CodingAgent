"""tests/unit/test_ci_attachments.py — CI-7 (day ticket D13): the evidence.

The details of one failing test list its attachments as evidence: a text
comes with its end and the lines around its error, a picture is shown to
a model that can see (PK-10, PK-11), and a video, a trace and anything
else are only named, with their address.  Nothing here needs a network,
a browser or a real CI server: the reports are JUnit and Allure files in
a temporary folder, and the pictures are made from their bytes.
"""

from __future__ import annotations

import struct
from pathlib import Path
from types import SimpleNamespace

from src.tools.ci_tools import test_report

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ci"


# --------------------------------------------------------------------------
# Building a report with attachments in a temporary folder.
# --------------------------------------------------------------------------


def _junit_with_attachments(folder: Path, name: str, paths, classname: str = "s.spec.ts") -> Path:
    """A JUnit report whose one test carries the named attachments."""
    folder.mkdir(parents=True, exist_ok=True)
    sysout = "".join(f"[[ATTACHMENT|{p}]]\n" for p in paths)
    xml = (
        '<testsuites><testsuite name="s">'
        f'<testcase name="{name}" classname="{classname}" time="0.1">'
        '<failure message="boom">the trace</failure>'
        f"<system-out>{sysout}</system-out>"
        "</testcase></testsuite></testsuites>"
    )
    path = folder / "junit.xml"
    path.write_text(xml, encoding="utf-8")
    return path


def _png(width: int = 2, height: int = 3) -> bytes:
    """A small readable png: the signature, an IHDR, and nothing else needed."""
    return (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", 13)
        + b"IHDR"
        + struct.pack(">II", width, height)
        + b"\x00" * 13
    )


def _one_attachment(result, index: int = 0):
    return result["cases"][0]["attachments"][index]


# --------------------------------------------------------------------------
# Text attachments come with their end and the lines around the error.
# --------------------------------------------------------------------------


def test_a_text_attachment_comes_with_its_content(tmp_path: Path) -> None:
    folder = tmp_path / "report"
    _junit_with_attachments(folder, "login works", ["server.log"])
    (folder / "server.log").write_text("GET /price\nERROR price service answered 500\n", encoding="utf-8")
    result = test_report(str(folder), test="login works")
    assert result["status"] == "ok"
    attachment = _one_attachment(result)
    assert attachment["kind"] == "text"
    assert attachment["name"] == "server.log"
    assert attachment["address"] == "server.log"
    assert "ERROR price service answered 500" in attachment["content"]


def test_a_long_text_keeps_its_end_and_the_lines_around_its_error(tmp_path: Path) -> None:
    folder = tmp_path / "report"
    _junit_with_attachments(folder, "login works", ["big.log"])
    lines = [f"entry {i} of the run log " + "." * 30 for i in range(120)]
    lines[10] = "ERROR boom the payment was refused"
    (folder / "big.log").write_text("\n".join(lines), encoding="utf-8")
    result = test_report(str(folder), test="login works")
    content = _one_attachment(result)["content"]
    # The error and the end are both there; what is between says it is gone.
    assert "ERROR boom the payment was refused" in content
    assert "entry 119 of the run log" in content
    assert content.count("lines left out") == 2
    assert len(content) < len("\n".join(lines))


def test_a_missing_text_attachment_is_only_named(tmp_path: Path) -> None:
    folder = tmp_path / "report"
    _junit_with_attachments(folder, "login works", ["gone.log"])  # the file is not made
    result = test_report(str(folder), test="login works")
    attachment = _one_attachment(result)
    assert attachment["kind"] == "text"
    assert attachment["content"] is None
    assert "only its name is known" in attachment["note"]


def test_the_real_allure_fixture_attachments_carry_their_text() -> None:
    # The finished Allure 2 report in the fixtures keeps a server log and
    # an error context; the details of a failing test carry their text.
    result = test_report(str(FIXTURES / "allure2-report"), test="total is right")
    assert result["status"] == "ok"
    by_name = {item["name"]: item for item in result["cases"][0]["attachments"]}
    assert by_name["server log"]["kind"] == "text"
    assert "ERROR price service answered 500" in by_name["server log"]["content"]
    assert by_name["error-context"]["kind"] == "text"
    assert by_name["error-context"]["content"]


# --------------------------------------------------------------------------
# Pictures are shown to a model that can see (PK-10, PK-11).
# --------------------------------------------------------------------------


def test_a_picture_is_shown_to_a_seeing_model(tmp_path: Path) -> None:
    folder = tmp_path / "report"
    _junit_with_attachments(folder, "login works", ["screens/shot.png"])
    (folder / "screens").mkdir()
    (folder / "screens" / "shot.png").write_bytes(_png(4, 5))
    result = test_report(str(folder), test="login works")
    attachment = _one_attachment(result)
    assert attachment["kind"] == "image"
    assert attachment["shown"] is True
    assert attachment["media_type"] == "image/png"
    assert attachment["width"] == 4
    assert attachment["height"] == 5
    # The picture travels next to the text for the pipeline to store.
    assert len(result["_pictures"]) == 1
    assert result["_pictures"][0].media_type == "image/png"


def test_the_pipeline_stores_the_picture_as_an_images_list(tmp_path: Path) -> None:
    from src.core.mcp.mcp_content import store_pictures

    folder = tmp_path / "report"
    _junit_with_attachments(folder, "login works", ["shot.png"])
    (folder / "shot.png").write_bytes(_png(2, 3))
    result = test_report(str(folder), test="login works")
    stored = store_pictures(SimpleNamespace(working_dir=str(tmp_path)), result)
    assert stored.get("images"), stored
    image = stored["images"][0]
    assert image["media_type"] == "image/png"
    assert image["path"].endswith(".png")
    assert (tmp_path / image["path"]).is_file()


def test_a_picture_that_is_not_in_the_folder_is_only_named(tmp_path: Path) -> None:
    folder = tmp_path / "report"
    _junit_with_attachments(folder, "login works", ["screens/shot.png"])  # not made
    result = test_report(str(folder), test="login works")
    attachment = _one_attachment(result)
    assert attachment["kind"] == "image"
    assert attachment["shown"] is False
    assert "only its name is known" in attachment["note"]
    assert "_pictures" not in result


# --------------------------------------------------------------------------
# Videos, traces and other attachments are only named, with their address.
# --------------------------------------------------------------------------


def test_a_video_is_only_named_with_its_address(tmp_path: Path) -> None:
    folder = tmp_path / "report"
    _junit_with_attachments(folder, "login works", ["video/recording.mp4"])
    result = test_report(str(folder), test="login works")
    attachment = _one_attachment(result)
    assert attachment["kind"] == "video"
    assert attachment["address"] == "video/recording.mp4"
    assert "content" not in attachment  # never opened
    assert "shown" not in attachment


def test_a_trace_is_only_named_with_its_address(tmp_path: Path) -> None:
    folder = tmp_path / "report"
    _junit_with_attachments(folder, "login works", ["trace.trace"])
    (folder / "trace.trace").write_text("stack frame", encoding="utf-8")
    result = test_report(str(folder), test="login works")
    attachment = _one_attachment(result)
    assert attachment["kind"] == "trace"
    assert attachment["address"] == "trace.trace"
    assert "content" not in attachment


def test_an_unknown_kind_is_only_named(tmp_path: Path) -> None:
    folder = tmp_path / "report"
    _junit_with_attachments(folder, "login works", ["data.bin"])
    (folder / "data.bin").write_bytes(b"\x00\x01\x02")
    result = test_report(str(folder), test="login works")
    attachment = _one_attachment(result)
    assert attachment["kind"] == "other"
    assert attachment["address"] == "data.bin"
    assert "content" not in attachment


# --------------------------------------------------------------------------
# Day rule 2: inputs a real user has that the ticket does not name.
# --------------------------------------------------------------------------


def test_break_an_attachment_that_leads_out_of_the_folder_is_named_only(tmp_path: Path) -> None:
    folder = tmp_path / "report"
    _junit_with_attachments(folder, "login works", ["../outside.log"])
    (tmp_path / "outside.log").write_text("secret outside the report", encoding="utf-8")
    result = test_report(str(folder), test="login works")
    attachment = _one_attachment(result)
    # The file is there but outside the report folder: named, not opened.
    assert attachment["content"] is None
    assert "only its name is known" in attachment["note"]


def test_break_an_absolute_attachment_address_is_named_only(tmp_path: Path) -> None:
    folder = tmp_path / "report"
    outside = tmp_path / "abs.log"
    outside.write_text("an absolute address", encoding="utf-8")
    _junit_with_attachments(folder, "login works", [str(outside)])
    result = test_report(str(folder), test="login works")
    attachment = _one_attachment(result)
    assert attachment["content"] is None


def test_break_a_huge_text_attachment_is_capped(tmp_path: Path) -> None:
    folder = tmp_path / "report"
    _junit_with_attachments(folder, "login works", ["huge.log"])
    (folder / "huge.log").write_text("x" * (3 * 1024 * 1024), encoding="utf-8")
    result = test_report(str(folder), test="login works")
    content = _one_attachment(result)["content"]
    assert content is not None
    assert len(content) <= 4100  # capped, and it says so if cut


def test_break_more_attachments_than_listed_are_counted(tmp_path: Path) -> None:
    folder = tmp_path / "report"
    paths = [f"file-{i}.txt" for i in range(15)]
    _junit_with_attachments(folder, "login works", paths)
    for i in range(15):
        (folder / f"file-{i}.txt").write_text(f"content {i}", encoding="utf-8")
    result = test_report(str(folder), test="login works")
    case = result["cases"][0]
    assert len(case["attachments"]) == 10  # the cap
    assert case["more_attachments"] == 5


def test_break_a_binary_file_named_txt_does_not_crash(tmp_path: Path) -> None:
    folder = tmp_path / "report"
    _junit_with_attachments(folder, "login works", ["odd.txt"])
    (folder / "odd.txt").write_bytes(b"\x00\xff\xfe\x01 not text")
    result = test_report(str(folder), test="login works")
    attachment = _one_attachment(result)
    assert attachment["kind"] == "text"
    assert attachment["content"] is not None  # decoded with replacement, no crash


def test_break_a_test_with_no_attachments_has_an_empty_list(tmp_path: Path) -> None:
    folder = tmp_path / "report"
    folder.mkdir()
    (folder / "junit.xml").write_text(
        '<testsuites><testsuite name="s">'
        '<testcase name="clean" classname="s" time="0.1">'
        '<failure message="boom">the trace</failure>'
        "</testcase></testsuite></testsuites>",
        encoding="utf-8",
    )
    result = test_report(str(folder), test="clean")
    assert result["cases"][0]["attachments"] == []
    assert "_pictures" not in result


def test_group_details_still_list_the_attachment_names(tmp_path: Path) -> None:
    # CI-7 enriches the details of one test; the group answer keeps listing
    # the names, as before.
    folder = tmp_path / "report"
    _junit_with_attachments(folder, "login works", ["server.log"])
    (folder / "server.log").write_text("ERROR boom", encoding="utf-8")
    overview = test_report(str(folder))
    number = overview["groups"][0]["number"]
    detail = test_report(str(folder), group=number)
    case = detail["cases"][0]
    assert case["attachments"] == ["server.log"]
