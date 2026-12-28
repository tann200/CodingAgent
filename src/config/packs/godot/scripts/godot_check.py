"""Headless Godot check for the pack: build (.NET), import, run the main scene.

Godot can exit 0 although a script failed, so every stage's output is scanned
for ``SCRIPT ERROR``, ``ERROR:`` and ``Parse Error`` lines.  Lines listed in
``allowed.txt`` beside this script are ignored.  No shell is ever used: every
argument is passed as one list item, and a batch program (``.cmd``/``.bat`` on
Windows) refuses arguments it would reinterpret.

Usage: ``python godot_check.py <godot-program> <project-dir>``
The Godot program comes from ``packs.programs.godot`` or ``GODOT_BIN``
(resolved by CodingAgent before this script starts).
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

MARKERS: tuple[str, ...] = ("SCRIPT ERROR", "ERROR:", "Parse Error")
BUILD_TIMEOUT = 300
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


def scan_errors(output: str, allowed: list[str]) -> list[str]:
    """Error lines that are not on the allowed list."""
    bad: list[str] = []
    for line in output.splitlines():
        if any(marker in line for marker in MARKERS):
            if not any(entry in line for entry in allowed):
                bad.append(line.strip())
    return bad


def _run(argv: list[str], timeout: int) -> tuple[int, str]:
    proc = subprocess.run(  # noqa: S603 -- fixed argv list, never a shell
        argv, capture_output=True, text=True, timeout=timeout,
    )
    return proc.returncode, f"{proc.stdout or ''}\n{proc.stderr or ''}"


def main(argv: list[str]) -> int:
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
            return 1
        try:
            rc, out = _run([dotnet, "build", str(csproj_files[0]), "--nologo", "-v", "q"], BUILD_TIMEOUT)
        except subprocess.TimeoutExpired:
            print(f"dotnet build timed out after {BUILD_TIMEOUT}s; the first build downloads packages")
            return 1
        if rc != 0:
            print("dotnet build failed:")
            print(out[-1500:])
            return 1

    # 2. Import without a window, 3. run the main scene and quit by itself.
    for stage, extra in (("import", ["--import"]), ("scene", ["--fixed-fps", "60", "--quit-after", SCENE_FRAMES])):
        try:
            rc, out = _run([godot, "--headless", "--path", str(project), *extra], RUN_TIMEOUT)
        except subprocess.TimeoutExpired:
            print(f"godot {stage} timed out after {RUN_TIMEOUT}s")
            return 1
        if rc != 0:
            print(f"godot {stage} exited with {rc}:")
            print(out[-1500:])
            return 1
        bad = scan_errors(out, allowed)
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
