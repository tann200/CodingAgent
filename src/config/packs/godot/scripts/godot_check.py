"""Headless Godot check for the pack: build (.NET), import, run the main scene.

Godot can exit 0 although a script failed, so the output is scanned.  Errors of
scripts and files that do not load fail the check; shaders are not compiled
without a window.  Other ``ERROR:``
lines, such as a ``push_error`` of the game, are only shown: they are often old.
Lines listed in ``allowed.txt`` beside this script are ignored.  Exit code 77
means that nothing could be checked here.  No shell is ever used: every
argument is passed as one list item, and a batch program (``.cmd``/``.bat`` on
Windows) refuses arguments it would reinterpret.

Usage: ``python godot_check.py <godot-program> <project-dir> [changed files]``
The Godot program comes from ``packs.programs.godot`` or ``GODOT_BIN``
(resolved by CodingAgent before this script starts).
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

# At the start of a line, so that a text which the game prints is not one of them.
_ERROR = re.compile(r"^\s*(?:USER )?(?:SCRIPT ERROR|SHADER ERROR|Parse Error|ERROR):")
_FAILS = re.compile(
    r"^\s*(?:USER )?(?:SCRIPT ERROR|SHADER ERROR|Parse Error):"
    r"|Parse Error|Failed (?:to load|loading)|(?:Cannot|Can't) (?:open|load)|No loader found", re.IGNORECASE)
_LOADS = (".gd", ".gdshader", ".tscn", ".tres")
_MOST_LOADS = 200
NOT_CHECKED = 77
BUILD_TIMEOUT = 300
IMPORT_TIMEOUT = 300
RUN_TIMEOUT = 120
SCENE_FRAMES = "180"
ALLOWED_FILE: Path = Path(__file__).resolve().parent / "allowed.txt"
_UNSAFE = set('&|<>^%"!\r\n')


def _find_program(name: str) -> str | None:
    """Absolute path of *name* on PATH; never a file of the current folder."""
    if any(sep in name for sep in "/\\"):
        return None
    endings: tuple[str, ...] = ("",)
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


def _allowed_lines() -> list[str]:
    try:
        raw = ALLOWED_FILE.read_text(encoding="utf-8")
    except OSError:
        return []
    return [
        line.strip()
        for line in raw.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def scan_errors(output: str, allowed: list[str]) -> tuple[list[str], list[str]]:
    """The error lines that fail the check, each with its place, and the other ones."""
    bad: list[str] = []
    others: list[str] = []
    lines = output.splitlines()
    for number, line in enumerate(lines):
        if not _ERROR.match(line) or any(entry in line for entry in allowed):
            continue
        place = lines[number + 1].strip() if number + 1 < len(lines) else ""
        text = f"{line.strip()}  {place}" if place.startswith("at:") else line.strip()
        (bad if _FAILS.search(line) else others).append(text)
    return bad, others


def _game_project(files: list[Path], project: Path) -> Path:
    """The C# project of the game: Godot names it in ``project.godot``."""
    text = (project / "project.godot").read_text(encoding="utf-8", errors="replace")
    named = re.search(r'(?m)^project/assembly_name\s*=\s*"([^"]+)"', text)
    return next((file for file in files if named and file.stem == named[1]), files[0])


def _run(argv: list[str], timeout: int) -> tuple[int, str]:
    proc = subprocess.run(  # noqa: S603 -- fixed argv list, never a shell
        argv, capture_output=True, encoding="utf-8", errors="replace", timeout=timeout,
    )
    return proc.returncode, f"{proc.stdout or ''}\n{proc.stderr or ''}"


def _to_load(names: list[str], project: Path) -> list[str]:
    """The changed files that Godot can load, as ``res://`` paths."""
    paths = []
    for name in names:
        path = Path(os.path.abspath(project / name))
        if path.suffix.lower() in _LOADS and path.is_file() and path.is_relative_to(project):
            paths.append(f"res://{path.relative_to(project).as_posix()}")
    return paths


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):  # Windows: a sign outside its code page ended the script
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if len(argv) < 2:
        print("usage: godot_check.py <godot-program> <project-dir>")
        return 2
    godot, project = argv[0], Path(os.path.abspath(argv[1]))
    if not (project / "project.godot").is_file():
        print(f"no project.godot in {project}")
        return 1
    if Path(godot).suffix.lower() in (".cmd", ".bat") and any(
        ch in str(project) for ch in _UNSAFE
    ):
        print(f"the Godot program is a batch file; the project path holds characters cmd.exe would run: {project}")
        return 1
    allowed = _allowed_lines()

    # 1. A Godot .NET project needs a fresh build: Godot loads C# from
    #    .godot/mono/temp/bin/, which only a build of the game project renews.
    csproj_files = sorted(project.glob("*.csproj"))
    if csproj_files:
        dotnet = _find_program("dotnet")
        if not dotnet:
            print("dotnet is not installed; a Godot .NET project needs it before the scene can run")
            return NOT_CHECKED
        try:
            rc, out = _run([dotnet, "build", str(_game_project(csproj_files, project)), "--nologo", "-v", "q"], BUILD_TIMEOUT)
        except subprocess.TimeoutExpired:
            print(f"dotnet build timed out after {BUILD_TIMEOUT}s; the first build downloads packages")
            return NOT_CHECKED
        if rc != 0:
            print("dotnet build failed:")
            print(out[-1500:])
            return 1

    # 2. Import without a window, 3. load what was changed, also when the main scene does
    #    not use it, 4. run the main scene and quit by itself.
    stages = [("import", IMPORT_TIMEOUT, ["--import"])]
    if changed := _to_load(argv[2:], project)[:_MOST_LOADS]:
        loader = str(Path(__file__).resolve().parent / "load_changed.gd")
        stages.append(("load", RUN_TIMEOUT, ["--script", loader, "--", *changed]))
    settings = (project / "project.godot").read_text(encoding="utf-8", errors="replace")
    if re.search(r'(?m)^run/main_scene\s*=\s*"[^"]', settings):
        stages.append(("scene", RUN_TIMEOUT, ["--fixed-fps", "60", "--quit-after", SCENE_FRAMES]))
    else:
        print("note: the project has no main scene, so nothing was run")
    for stage, limit, extra in stages:
        try:
            rc, out = _run([godot, "--headless", "--path", str(project), *extra], limit)
        except subprocess.TimeoutExpired:
            print(f"godot {stage} timed out after {limit}s")
            return NOT_CHECKED if stage == "import" else 1  # the first import of a big project is slow
        if rc != 0:
            print(f"godot {stage} exited with {rc}:")
            print(out.strip()[-1500:])
            return 1
        bad, others = scan_errors(out, allowed)
        for line in others[:10]:
            print(f"note: {line}")
        if bad:
            print(f"godot {stage} reported errors although it exited 0:")
            for line in bad[:20]:
                print(line)
            return 1
        print(f"godot {stage}: ok")
    print("godot check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
