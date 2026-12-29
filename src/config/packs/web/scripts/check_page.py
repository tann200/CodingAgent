"""Web page check for the pack: open the page in a real browser, look at it.

Usage: ``python check_page.py <project-dir> [changed files]``

The page is opened with Playwright at 390 and 1440 pixels wide.  What is
opened: the project's own dev server when the project has one (started
with the project's command, waited for, and always stopped — a module
project does not render from ``file://``), else a changed ``.html``
file, else the project's ``index.html``.  The check fails on a script
error, a failed request, a page wider than the window, text under 12
pixels, a picture without ``alt`` and a link or button without a name.
A screenshot per size is stored in ``<project>/.codingAgent/images/``
and its path is printed.

Requests reach only ``localhost`` and files inside the project; every
other request is blocked and named.  ``data:``, ``blob:`` and ``about:``
never leave the machine and pass.

Exit codes: 0 passed, 1 failed, 77 nothing could be checked here (the
last printed line is then the reason, and the runner turns it into a
skip), 2 a usage error.  Playwright is the optional extra ``web``:
without it the install command is printed and the exit is 77.

Standalone: only the standard library and, when it is there, Playwright.
The comparison reads the page, not its source: a trick inside a shadow
root or an iframe is not seen, and that is recorded, not hidden.
"""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import unquote, urlparse

NOT_CHECKED = 77
#: (width, height) of the two checks.  The ticket fixes the widths; the
#: heights are a phone and a desktop, mine, recorded in the report.
WIDTHS: Tuple[Tuple[int, int], ...] = ((390, 844), (1440, 900))
MIN_TEXT_PX = 12
DEV_SERVER_WAIT_S = 90
PAGE_LOAD_TIMEOUT_MS = 30_000
SETTLE_MS = 300  # the page settles; late requests still count
MOST_LISTED = 10
IMAGES_FOLDER = ".codingAgent/images"
INSTALL_EXTRA = 'python -m pip install "codingagent[web]"'
INSTALL_BROWSER = "python -m playwright install chromium"
#: ``cmd.exe`` runs a ``.cmd`` file and would read these in an argument.
_UNSAFE = set('&|<>^%"!\r\n')
#: The script names of a dev server, in the order the ticket's trap implies.
_DEV_SCRIPTS = ("dev", "start", "serve")
#: The hosts a request may reach; every other host is blocked.
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

_PAGE_SCAN = """\
() => {
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== "hidden";
  };
  const ownText = (el) => [...el.childNodes].some(
    (n) => n.nodeType === 3 && n.textContent.trim());
  const small = [];
  const scope = document.body || document.documentElement;
  for (const el of scope.querySelectorAll("*")) {
    if (!ownText(el) || !visible(el)) continue;
    const size = parseFloat(getComputedStyle(el).fontSize);
    if (size && size < 12) small.push([el.textContent.trim().slice(0, 40), size]);
  }
  const pictures = [...document.images]
    .filter((img) => !img.hasAttribute("alt"))
    .map((img) => (img.currentSrc || img.getAttribute("src") || "?").slice(0, 80));
  const nameless = [];
  for (const el of document.querySelectorAll("a, button, [role='button'], [role='link']")) {
    if (!visible(el)) continue;
    const text = (el.textContent || "").trim();
    const labelled = el.hasAttribute("aria-label") || el.hasAttribute("title")
      || (el.getAttribute("aria-labelledby") || "").split(/\\s+/).filter(Boolean)
        .some((id) => document.getElementById(id));
    const pictured = [...el.querySelectorAll("img")]
      .some((im) => (im.getAttribute("alt") || "").trim());
    if (!text && !labelled && !pictured) {
      const href = el.getAttribute("href");
      nameless.push(el.tagName.toLowerCase() + (href ? " href=" + href.slice(0, 40) : ""));
    }
  }
  const scroll = Math.max(
    document.documentElement.scrollWidth,
    document.body ? document.body.scrollWidth : 0);
  return {
    small: small.slice(0, 20),
    pictures: pictures.slice(0, 20),
    nameless: nameless.slice(0, 20),
    scroll,
    inner: window.innerWidth,
  };
}
"""


def _load_playwright() -> Any:
    """The sync Playwright factory, or ``None`` when the extra is not there."""
    try:
        from playwright.sync_api import sync_playwright

        return sync_playwright
    except ImportError:
        return None


def _find_program(name: str) -> Optional[str]:
    """Absolute path of *name* on PATH; never a file of the current folder
    (a project must not replace ``npm``).  The pattern of the godot check."""
    if any(sep in name for sep in "/\\"):
        return None
    endings: Tuple[str, ...] = ("",)
    if os.name == "nt":
        endings = tuple(
            ext
            for ext in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";")
            if ext
        ) or ("",)
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if not entry:
            continue
        folder = Path(entry)
        if not folder.is_absolute():
            continue
        for ext in endings:
            candidate = folder / f"{name}{ext}"
            if candidate.is_file():
                return str(candidate)
    return None


def node_manager(folder: Path) -> str:
    """``npm``, ``pnpm`` or ``yarn`` — the package manager of the project,
    by its lock file; ``npm`` when there is none."""
    if (folder / "pnpm-lock.yaml").is_file():
        return "pnpm"
    if (folder / "yarn.lock").is_file():
        return "yarn"
    return "npm"


def _nearest_project_dir(project: Path) -> Path:
    """The nearest folder at or above *project* that holds a
    ``package.json``; *project* itself when none does (at most eight
    folders up, so a stray parent file cannot claim the project)."""
    folder = project
    for _ in range(8):
        if (folder / "package.json").is_file():
            return folder
        if folder == folder.parent:
            break
        folder = folder.parent
    return project


def dev_command(folder: Path) -> Optional[List[str]]:
    """The project's own dev-server command, or ``None`` when the project
    has no ``package.json`` with a ``dev``, ``start`` or ``serve`` script.
    The manager comes first; it is resolved when the server starts."""
    try:
        data = json.loads((folder / "package.json").read_text(encoding="utf-8", errors="replace"))
        scripts = data.get("scripts") if isinstance(data, dict) else None
        scripts = scripts if isinstance(scripts, dict) else {}
    except (OSError, ValueError):
        return None
    manager = node_manager(folder)
    for name in _DEV_SCRIPTS:
        script = scripts.get(name)
        if isinstance(script, str) and script.strip():
            return [manager, "run", name]
    return None


def page_target(
    project: Path, changed: Sequence[str]
) -> Tuple[Any, ...]:
    """What the check opens.

    ``("file", path)`` — a changed ``.html`` inside the project, else the
    project's ``index.html``; ``("server", argv, url_path, cwd)`` — the
    project's dev server, run in *cwd*, the folder of its package.json;
    ``(None, reason)`` — nothing to check.  The dev server comes first:
    a module project does not render from ``file://``.
    """
    project = Path(os.path.abspath(str(project)))
    pkg_dir = _nearest_project_dir(project)
    dev = dev_command(pkg_dir)
    if dev is not None:
        url_path = ""
        for name in changed:
            path = (project / name).resolve()
            if path.suffix.lower() == ".html" and path.is_file() and path.is_relative_to(project):
                rel = Path(os.path.relpath(str(path), str(pkg_dir))).as_posix()
                url_path = "" if rel.startswith("..") else "/" + rel
                break
        return ("server", dev, url_path, str(pkg_dir))
    for name in changed:
        path = (project / name).resolve()
        if path.suffix.lower() == ".html" and path.is_file() and path.is_relative_to(project):
            return ("file", str(path))
    index = project / "index.html"
    if index.is_file():
        return ("file", str(index.resolve()))
    return (
        None,
        "no page to check: change an .html file, or give the project a "
        "dev, start or serve script",
    )


def _file_url_path(url: str) -> Optional[Path]:
    parts = urlparse(url)
    path = unquote(parts.path)
    if os.name == "nt" and re.match(r"^/[A-Za-z]:", path):
        path = path[1:]
    try:
        return Path(path).resolve()
    except (OSError, ValueError):
        return None


def request_allowed(url: str, root: Path) -> bool:
    """Whether *url* may reach the machine: a ``file:`` inside *root*, a
    host that is localhost, or a URI that never leaves the machine
    (``data:``, ``blob:``, ``about:``).  Every other request is blocked."""
    try:
        parts = urlparse(url)
    except ValueError:
        return False
    scheme = parts.scheme.lower()
    if scheme in ("data", "blob", "about"):
        return True
    if scheme == "file":
        path = _file_url_path(url)
        return path is not None and path.is_relative_to(Path(root).resolve())
    if scheme in ("http", "https", "ws", "wss"):
        return (parts.hostname or "").lower() in _LOCAL_HOSTS
    return False


def port_from_output(text: str) -> Optional[int]:
    """The port a dev server printed (``localhost:5173``, ``[::]:8080``,
    ``0.0.0.0:4321``), or ``None``."""
    match = re.search(r"(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1?\]):(\d{2,5})", text)
    return int(match.group(1)) if match else None


def _port_open(port: int) -> bool:
    for host in ("127.0.0.1", "localhost"):
        try:
            with socket.create_connection((host, port), timeout=1):
                return True
        except OSError:
            continue
    return False


def _start_server(
    argv: List[str], cwd: Path
) -> Tuple[Optional[int], Optional[subprocess.Popen], str]:
    """``(port, process, reason)``.  Starts the project's command, waits
    for it to print its address and for the port to accept a connection.
    The caller always stops the process, also when it failed."""
    program = _find_program(argv[0])
    if program is None:
        return None, None, f"{argv[0]} is not installed; the dev server cannot start"
    argv = [program, *argv[1:]]
    if Path(program).suffix.lower() in (".cmd", ".bat") and any(
        ch in str(cwd) for ch in _UNSAFE
    ):
        return None, None, (
            f"the dev server is a batch file; the project path holds characters "
            f"cmd.exe would run: {cwd}"
        )
    try:
        proc = subprocess.Popen(  # noqa: S603 -- fixed argv list, never a shell
            argv,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        return None, None, f"the dev server did not start: {exc}"
    lines: List[str] = []
    finished = threading.Event()

    def reader() -> None:
        try:
            for line in proc.stdout or ():
                lines.append(line)
        finally:
            finished.set()

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    deadline = time.monotonic() + DEV_SERVER_WAIT_S
    while time.monotonic() < deadline:
        port = port_from_output("".join(lines))
        if port is not None and _port_open(port):
            return port, proc, ""
        if proc.poll() is not None and finished.wait(0.5):
            break
        time.sleep(0.5)
    _stop(proc)
    tail = "".join(lines[-5:]).strip()[-400:]
    if proc.poll() is not None:
        return None, None, f"the dev server exited ({proc.returncode}): {tail}"
    return None, None, f"the dev server did not print its address within {DEV_SERVER_WAIT_S}s: {tail}"


def _stop(proc: Optional[subprocess.Popen]) -> None:
    """Always stop: the whole process tree where the platform allows it
    (``taskkill /T`` on Windows reaches the node under ``npm.cmd``)."""
    if proc is None or proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(  # noqa: S603 -- fixed argv, never a shell
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],  # noqa: S607
                capture_output=True,
                timeout=15,
            )
            return
        proc.terminate()
        proc.wait(timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        try:
            proc.kill()
        except OSError:
            pass


def _error_text(error: Any) -> str:
    text = str(error).strip().splitlines()
    return (text[0][:160] if text else type(error).__name__)


def failure_lines(facts: Dict[str, Any], width: int) -> List[str]:
    """One clear line per broken rule; the width names the window.  At
    most ``MOST_LISTED`` per kind; the rest is counted on the last line
    of that kind."""

    def add(prefix: str, items: Sequence[Any],
            fmt: Callable[[Any], str] = str) -> None:
        for item in list(items)[:MOST_LISTED]:
            lines.append(prefix + fmt(item))
        if len(items) > MOST_LISTED:
            lines[-1] += f" (and {len(items) - MOST_LISTED} more)"

    lines: List[str] = []
    add("script error: ", facts.get("script_errors", []))
    add("failed request: ", facts.get("failed_requests", []))
    if facts.get("too_wide"):
        lines.append(
            f"the page is {facts['too_wide']}px wide at a {width}px window"
        )
    add("text under 12 px: ", facts.get("small_text", []),
        fmt=lambda pair: f'"{pair[0]}" is {pair[1]}px')
    add("picture without alt: ", facts.get("pictures_without_alt", []))
    add("link or button without a name: ", facts.get("nameless", []))
    return lines


def _safe_stem(stem: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-")[:40]
    return cleaned or "page"


def store_screenshots(project: Path, shots: Dict[int, bytes], stem: str) -> List[str]:
    """Write one screenshot per size below ``<project>/.codingAgent/images``
    and return their paths from the project, sorted.  The name is the page
    and the width; a repeated run overwrites its own evidence."""
    folder = Path(project) / IMAGES_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    safe = _safe_stem(stem)
    paths: List[str] = []
    for width, data in shots.items():
        name = f"{safe}-{width}.png"
        (folder / name).write_bytes(data)
        paths.append(f"{IMAGES_FOLDER}/{name}")
    return sorted(paths)


def _check_one_size(
    browser: Any, url: str, width: int, height: int, confinement: Path
) -> Tuple[Dict[str, Any], List[str], bytes]:
    """One size: open, block, collect, scan, screenshot."""
    context = browser.new_context(viewport={"width": width, "height": height})
    aborted: set = set()
    blocked: List[str] = []
    errors: List[str] = []
    failures: List[str] = []

    def route(handler_route: Any) -> None:
        request_url = handler_route.request.url
        if request_allowed(request_url, confinement):
            handler_route.continue_()
        else:
            aborted.add(request_url)
            if request_url not in blocked:
                blocked.append(request_url)
            handler_route.abort()

    def on_failed(request: Any) -> None:
        if request.url in aborted:
            return
        failures.append(f"{request.url} ({request.failure or 'failed'})")

    def on_response(response: Any) -> None:
        url_ = response.url
        if url_ in aborted or response.status < 400:
            return
        if url_.split("/")[-1] == "favicon.ico":  # the automatic one, not the page's
            return
        failures.append(f"{url_} (status {response.status})")

    context.route("**/*", route)
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(_error_text(error)))
    page.on("requestfailed", on_failed)
    page.on("response", on_response)
    page.goto(url, timeout=PAGE_LOAD_TIMEOUT_MS, wait_until="load")
    page.wait_for_timeout(SETTLE_MS)
    scanned = page.evaluate(_PAGE_SCAN)
    shot = page.screenshot()
    context.close()
    facts: Dict[str, Any] = {
        "script_errors": errors,
        "failed_requests": failures,
        "too_wide": scanned["scroll"] if scanned["scroll"] > scanned["inner"] else None,
        "small_text": [tuple(item) for item in scanned["small"]],
        "pictures_without_alt": scanned["pictures"],
        "nameless": scanned["nameless"],
    }
    return facts, blocked, shot


def main(argv: List[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):  # Windows: a sign outside its code page
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if len(argv) < 1:
        print("usage: check_page.py <project-dir> [changed files]")
        return 2
    project = Path(os.path.abspath(argv[0]))
    changed = argv[1:]
    factory = _load_playwright()
    if factory is None:
        # The runner keeps the last line as the skip reason: it must name
        # Playwright and carry the install command.
        print(f"the web pack needs Playwright: install it with {INSTALL_EXTRA}")
        return NOT_CHECKED
    kind, *rest = page_target(project, changed)
    if kind is None:
        print(str(rest[0]))
        return NOT_CHECKED
    proc: Optional[subprocess.Popen] = None
    try:
        if kind == "server":
            detail, url_path, cwd = rest[0], rest[1], rest[2]
            port, proc, reason = _start_server(list(detail), Path(str(cwd)))
            if port is None:
                print(reason)
                return NOT_CHECKED
            url = f"http://localhost:{port}{url_path}"
            stem = Path(url_path).stem or "localhost"
        else:
            url = Path(str(rest[0])).as_uri()
            stem = Path(str(rest[0])).stem
        shots: Dict[int, bytes] = {}
        all_failures: List[str] = []
        blocked: List[str] = []
        with factory() as playwright:
            try:
                browser = playwright.chromium.launch()
            except Exception as exc:  # the browser binary is not installed
                print(f"chromium could not start: {_error_text(exc)}")
                print(INSTALL_BROWSER)
                return NOT_CHECKED
            try:
                for width, height in WIDTHS:
                    facts, size_blocked, shot = _check_one_size(
                        browser, url, width, height, project
                    )
                    shots[width] = shot
                    for name in size_blocked:
                        if name not in blocked:
                            blocked.append(name)
                    for line in failure_lines(facts, width):
                        all_failures.append(f"at {width}px: {line}")
            finally:
                browser.close()
    finally:
        _stop(proc)
    print(f"page: {url}")
    for name in blocked[:MOST_LISTED]:
        print(f"blocked: {name}")
    if len(blocked) > MOST_LISTED:
        print(f"blocked: … and {len(blocked) - MOST_LISTED} more")
    for rel in store_screenshots(project, shots, stem):
        print(f"screenshot: {project / rel}")
    for line in all_failures:
        print(line)
    if all_failures:
        return 1
    print("page check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
