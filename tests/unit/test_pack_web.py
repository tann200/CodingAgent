"""PK-14: the web pack opens a page in a real browser and checks it.

These tests need no browser for the pack itself: the manifest, the
recognition, the page choice, the request block, the failure lines and
the screenshot storage are tested through the script's own functions.
The tests that open a real page are marked ``browser`` and skip with
the reason when Playwright or its Chromium is not installed.

The traps of the ticket are tested as traps: only ``file:`` inside the
workspace and ``localhost`` pass, every other request is blocked; a
project with its own dev server is started with its command, waited
for, and always stopped; ``package.json`` alone is no web design — the
change must hold an ``.html``, ``.css``, ``.tsx``, ``.vue`` or
``.svelte`` file.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core.packs.detect import packs_for
from src.core.packs.run_checks import run_pack_checks

PACK = Path(__file__).resolve().parents[2] / "src" / "config" / "packs" / "web"
SCRIPT = PACK / "scripts" / "check_page.py"
MANIFEST = PACK / "pack.json"
SKILL = PACK / "skills" / "web-design" / "SKILL.md"

CLEAN_PAGE = """\
<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Clean</title></head>
<body>
<h1>Checkout</h1>
<p style="font-size:14px">The total is correct.</p>
<a href="/cart">Back to the cart</a>
<button>Pay</button>
<img src="logo.png" alt="The shop logo">
</body>
</html>
"""

SCRIPT_ERROR_PAGE = """\
<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Broken</title></head>
<body>
<script>throw new Error("cart is not defined");</script>
<p style="font-size:14px">hello</p>
</body>
</html>
"""

TOO_WIDE_PAGE = """\
<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Wide</title></head>
<body style="margin:0">
<div style="width:900px;height:20px;background:#ccc"></div>
<p style="font-size:14px">hello</p>
</body>
</html>
"""

NO_ALT_PAGE = """\
<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>No alt</title></head>
<body>
<p style="font-size:14px">hello</p>
<img src="photo.png">
</body>
</html>
"""

OTHER_HOST_PAGE = """\
<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Other host</title></head>
<body>
<p style="font-size:14px">hello</p>
<img src="https://cdn.example.com/pixel.gif" alt="a pixel">
</body>
</html>
"""


def _load_script():
    spec = importlib.util.spec_from_file_location("check_page_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _project(tmp_path: Path, files: dict[str, str], name: str = "site") -> Path:
    root = tmp_path / name
    root.mkdir(parents=True, exist_ok=True)
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return root


# ------------------------------------------------------- the pack itself


def test_the_manifest_is_valid():
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert data["name"] == "web"
    assert data["visual"] is True
    # The five file types of the trap are the sources of the pack.
    for suffix in (".html", ".css", ".tsx", ".vue", ".svelte"):
        assert suffix in data["sources"]
    # package.json alone must not detect the pack: a server without
    # pages is no web design.
    assert "package.json" not in data["detect"]
    check, = data["checks"]
    assert check["command"][:2] == ["{python}", "{pack}/scripts/check_page.py"]
    assert check["timeout_s"] >= 300


def test_the_skill_is_short_and_has_frontmatter():
    lines = SKILL.read_text(encoding="utf-8").splitlines()
    assert len(lines) <= 80
    assert lines[0] == "---"
    end = lines.index("---", 1)
    front = dict(line.split(":", 1) for line in lines[1:end] if ":" in line)
    assert front.get("name", "").strip() == "web-design"
    assert front.get("description", "").strip()
    text = " ".join(" ".join(lines).lower().split())
    for topic in ("layout", "spacing", "type", "contrast", "states"):
        assert topic in text, f"the skill lacks {topic!r}"


def test_the_pack_is_found_by_a_page_file(tmp_path, monkeypatch):
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(tmp_path / "user"))
    root = _project(tmp_path, {"index.html": CLEAN_PAGE, "site.css": "body{}"})
    pairs = packs_for(root, ["index.html", "site.css"])
    assert any(pack.name == "web" for pack, _folder in pairs), pairs


def test_package_json_alone_is_no_web_design(tmp_path, monkeypatch):
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(tmp_path / "user"))
    root = _project(tmp_path, {"package.json": "{}", "server.js": "serve()"})
    pairs = packs_for(root, ["package.json", "server.js"])
    assert not any(pack.name == "web" for pack, _folder in pairs), pairs


def test_a_package_json_change_alone_runs_no_check(tmp_path, monkeypatch):
    """A Vite project (index.html at the root) whose only change is
    package.json: the folder is a web project, but the change is not
    web design, so no check runs."""
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(tmp_path / "data"))
    root = _project(tmp_path, {"index.html": CLEAN_PAGE, "package.json": "{}"})
    results = run_pack_checks(SimpleNamespace(trusted=True), root, ["package.json"], True, lambda: False)
    assert results == {}


# ------------------------------------------- the page choice (no browser)


def test_a_changed_html_file_is_the_page(tmp_path):
    mod = _load_script()
    project = _project(tmp_path, {"index.html": CLEAN_PAGE, "about.html": "<p>about</p>"})
    target = mod.page_target(project, ["about.html", "index.html"])
    assert target[0] == "file"
    assert Path(target[1]).resolve() == (project / "about.html").resolve()


def test_a_dev_server_wins_over_a_file(tmp_path):
    """A Vite project: the changed index.html opens through the project's
    own dev server, because file:// breaks its module scripts."""
    mod = _load_script()
    project = _project(
        tmp_path,
        {"package.json": json.dumps({"scripts": {"dev": "vite"}}), "index.html": CLEAN_PAGE},
    )
    target = mod.page_target(project, ["index.html"])
    assert target[0] == "server"
    assert target[1][:2] == ["npm", "run"] or target[1][0] == "npm"


def test_the_dev_script_is_chosen_in_order(tmp_path):
    mod = _load_script()
    for scripts, wanted in (
        ({"serve": "x", "start": "y", "dev": "z"}, "dev"),
        ({"serve": "x", "start": "y"}, "start"),
        ({"serve": "x"}, "serve"),
        ({"build": "x", "test": "y"}, None),
    ):
        project = _project(tmp_path, {"package.json": json.dumps({"scripts": scripts})})
        target = mod.page_target(project, [])
        if wanted is None:
            assert target[0] == "file" or target[0] is None
        else:
            assert wanted in target[1]
        shutil.rmtree(project)


def test_a_static_site_without_a_dev_server_opens_its_file(tmp_path):
    mod = _load_script()
    project = _project(tmp_path, {"index.html": CLEAN_PAGE})
    target = mod.page_target(project, [])
    assert target[0] == "file"
    assert Path(target[1]).name == "index.html"


def test_nothing_to_check_says_so(tmp_path):
    mod = _load_script()
    project = _project(tmp_path, {"server.js": "serve()"})
    target = mod.page_target(project, ["server.js"])
    assert target[0] is None
    assert "no page" in (target[1] or "").lower()


def test_a_changed_html_outside_the_project_is_not_the_page(tmp_path):
    mod = _load_script()
    project = _project(tmp_path, {"keep.txt": "x"})
    # A target named from outside the project is not the page: the check
    # only ever opens files inside it.
    target = mod.page_target(project, ["../outside.html"])
    assert target[0] is None
    assert "no page" in (target[1] or "").lower()


def test_the_port_of_a_dev_server_is_found():
    mod = _load_script()
    assert mod.port_from_output("Local: http://localhost:5173/") == 5173
    assert mod.port_from_output("Serving HTTP on :: port 8080 (http://[::]:8080/)") == 8080
    assert mod.port_from_output("ready on 0.0.0.0:4321") == 4321
    assert mod.port_from_output("no address here") is None


def test_the_package_manager_follows_the_lock_file(tmp_path):
    mod = _load_script()
    for lock, manager in (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"), (None, "npm")):
        files = {"package.json": json.dumps({"scripts": {"dev": "vite"}})}
        if lock:
            files[lock] = ""
        project = _project(tmp_path, files, name=f"p-{manager}")
        target = mod.page_target(project, [])
        assert target[0] == "server" and target[1][0] == manager
        shutil.rmtree(project)


def test_a_broken_package_json_falls_back_to_the_file(tmp_path):
    mod = _load_script()
    project = _project(tmp_path, {"package.json": "{not json", "index.html": CLEAN_PAGE})
    target = mod.page_target(project, ["index.html"])
    assert target[0] == "file"


def test_a_dev_project_opens_its_root_when_the_change_is_outside(tmp_path):
    mod = _load_script()
    project = _project(
        tmp_path,
        {"package.json": json.dumps({"scripts": {"dev": "vite"}}), "index.html": CLEAN_PAGE},
    )
    target = mod.page_target(project, ["../outside.html"])
    assert target[0] == "server" and target[2] == ""


# ------------------------------------------- the request block (no browser)


def test_only_workspace_files_and_localhost_pass(tmp_path):
    mod = _load_script()
    project = _project(tmp_path, {"index.html": CLEAN_PAGE})
    root = project.resolve()
    assert mod.request_allowed(f"file:///{(project / 'a.png').as_posix()}", root)
    assert mod.request_allowed("http://localhost:5173/app.js", root)
    assert mod.request_allowed("http://127.0.0.1:3000/", root)
    assert not mod.request_allowed("https://cdn.example.com/lib.js", root)
    assert not mod.request_allowed("http://example.com:8080/x", root)
    outside = (tmp_path.parent / "elsewhere.png").resolve()
    assert not mod.request_allowed(f"file:///{outside.as_posix()}", root)


def test_a_request_to_another_host_is_blocked_end_to_end(tmp_path):
    """The done-when: a page that asks another host is checked, and the
    block is named.  Without a browser the block decision is the test;
    with one, the run below proves it too."""
    mod = _load_script()
    project = _project(tmp_path, {"index.html": OTHER_HOST_PAGE})
    root = project.resolve()
    assert not mod.request_allowed("https://cdn.example.com/pixel.gif", root)
    assert mod.request_allowed("http://localhost:5173/", root)


# ------------------------------------------- the failure lines (no browser)


def test_every_failure_kind_has_a_clear_line():
    mod = _load_script()
    lines = mod.failure_lines(
        {
            "script_errors": ["ReferenceError: cart is not defined (index.html:3)"],
            "failed_requests": ["http://localhost:5173/missing.png (net::ERR_FAILED)"],
            "too_wide": 1512,
            "small_text": [("footer note", 10)],
            "pictures_without_alt": ["photo.png"],
            "nameless": ["a href=/checkout"],
        },
        width=390,
    )
    joined = "\n".join(lines)
    assert "script error" in joined
    assert "failed request" in joined
    assert "1512" in joined and "390" in joined  # the width line names both
    assert "10" in joined and "footer note" in joined  # the text line
    assert "alt" in joined
    assert "name" in joined
    for line in lines:
        assert line.startswith(("script error", "failed request", "the page is",
                                "text under 12", "picture without", "link or button without"))


def test_a_clean_version_has_no_failure_lines():
    mod = _load_script()
    assert mod.failure_lines(
        {"script_errors": [], "failed_requests": [], "too_wide": None,
         "small_text": [], "pictures_without_alt": [], "nameless": []},
        width=1440,
    ) == []


# ------------------------------------------- the screenshots (no browser)


def test_a_screenshot_per_size_is_stored_and_named(tmp_path):
    mod = _load_script()
    project = _project(tmp_path, {"index.html": CLEAN_PAGE})
    stored = mod.store_screenshots(
        project,
        {390: b"png-bytes-390", 1440: b"png-bytes-1440"},
        stem="index",
    )
    folder = project / ".codingAgent" / "images"
    assert sorted(stored) == sorted(
        [".codingAgent/images/index-1440.png", ".codingAgent/images/index-390.png"]
    )
    for rel in stored:
        assert (project / rel).is_file()
    assert (folder / "index-390.png").read_bytes() == b"png-bytes-390"


def test_an_odd_page_name_stays_a_safe_file_name(tmp_path):
    mod = _load_script()
    project = _project(tmp_path, {"index.html": CLEAN_PAGE})
    stored = mod.store_screenshots(project, {390: b"x"}, stem="My Page!!")
    assert stored == [".codingAgent/images/my-page-390.png"]
    assert (project / stored[0]).is_file()


# ------------------------------------------- the skip channels (no browser)


def test_without_playwright_the_check_is_skipped_with_the_install_command(tmp_path, monkeypatch, capsys):
    mod = _load_script()
    project = _project(tmp_path, {"index.html": CLEAN_PAGE})
    monkeypatch.setattr(mod, "_load_playwright", lambda: None)
    assert mod.main([str(project), "index.html"]) == mod.NOT_CHECKED
    out = capsys.readouterr().out
    last = [line for line in out.splitlines() if line.strip()][-1]
    assert "playwright" in last.lower()
    assert "pip install" in last


def test_the_runner_turns_the_skip_into_a_reason(tmp_path, monkeypatch):
    """Exit 77 with the pack in the command becomes ``skipped`` whose
    reason is the last printed line (run_checks.py).  The sandbox and
    subprocess patches are the pattern of the godot pack tests."""
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(tmp_path / "data"))
    root = _project(tmp_path, {"index.html": CLEAN_PAGE})
    monkeypatch.setattr("src.tools.sandbox.sandbox_enforces_fs_and_network", lambda: False)
    monkeypatch.setattr("src.tools.sandbox_setting.counts_without_sandbox", lambda: True)

    def real(argv, **kwargs):
        proc = subprocess.run(argv, capture_output=True, text=True, check=False,
                              timeout=kwargs.get("timeout"), cwd=kwargs.get("cwd"))
        return SimpleNamespace(returncode=proc.returncode, stdout=proc.stdout,
                               stderr=proc.stderr, sandbox_enforced=True)

    monkeypatch.setattr("src.tools.verification_tools._run_subprocess", real)
    results = run_pack_checks(SimpleNamespace(trusted=True), root, ["index.html"], True, lambda: False)
    entry = results["custom_cmd_web_page"]
    assert entry["status"] == "skipped"
    assert "pip install" in entry["reason"]
    assert entry["unchecked"]


# ------------------------------------------- a real browser (marked)


def _browser_available() -> bool:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            browser.close()
        return True
    except Exception:
        return False


BROWSER = _browser_available()

needs_browser = pytest.mark.browser
skip_no_browser = pytest.mark.skipif(not BROWSER, reason="Playwright or its Chromium is not installed")


def _run_on(mod, project: Path, *changed: str) -> int:
    return mod.main([str(project), *changed])


@needs_browser
@skip_no_browser
def test_a_clean_page_passes_and_leaves_two_screenshots(tmp_path):
    mod = _load_script()
    project = _project(tmp_path, {"index.html": CLEAN_PAGE, "logo.png": ""})
    assert _run_on(mod, project, "index.html") == 0
    assert (project / ".codingAgent" / "images" / "index-390.png").is_file()
    assert (project / ".codingAgent" / "images" / "index-1440.png").is_file()


@needs_browser
@skip_no_browser
def test_a_script_error_fails_with_a_clear_line(tmp_path, capsys):
    mod = _load_script()
    project = _project(tmp_path, {"broken.html": SCRIPT_ERROR_PAGE})
    assert _run_on(mod, project, "broken.html") == 1
    out = capsys.readouterr().out
    assert "script error" in out


@needs_browser
@skip_no_browser
def test_a_page_that_is_too_wide_fails(tmp_path, capsys):
    mod = _load_script()
    project = _project(tmp_path, {"wide.html": TOO_WIDE_PAGE})
    assert _run_on(mod, project, "wide.html") == 1
    assert "the page is" in capsys.readouterr().out


@needs_browser
@skip_no_browser
def test_a_picture_without_alt_fails(tmp_path, capsys):
    mod = _load_script()
    project = _project(tmp_path, {"noalt.html": NO_ALT_PAGE, "photo.png": ""})
    assert _run_on(mod, project, "noalt.html") == 1
    assert "alt" in capsys.readouterr().out


@needs_browser
@skip_no_browser
def test_a_request_to_another_host_is_blocked_in_the_browser(tmp_path, capsys):
    mod = _load_script()
    project = _project(tmp_path, {"host.html": OTHER_HOST_PAGE})
    rc = _run_on(mod, project, "host.html")
    out = capsys.readouterr().out
    # The page itself is clean at both sizes; the block is named, and the
    # blocked request is not a failure of the page.
    assert "cdn.example.com" in out
    assert "blocked" in out.lower()
    assert rc == 0
