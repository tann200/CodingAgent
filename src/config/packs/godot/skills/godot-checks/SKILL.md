---
name: godot-checks
description: Import a Godot project headless and run its main scene briefly, failing on script errors.
---

# godot-checks

Godot projects are checked headless, without a window: import, then the main
scene for a few seconds. The check is one script of the pack
(`scripts/godot_check.py`), run by CodingAgent as

    python <pack>/scripts/godot_check.py <godot-program> <project>

## The Godot program

Its path comes from the user config `packs.programs.godot` or from the
variable `GODOT_BIN`; otherwise CodingAgent looks it up on `PATH`. The name
differs per PC, so never hardcode it.

## What the check does

1. A Godot .NET project (a `.csproj` beside `project.godot`) is built first:
   `dotnet build <csproj> --nologo -v q`. Godot loads C# from
   `.godot/mono/temp/bin/`, and only a build of the game project renews it;
   `dotnet test` and a plain run do not. Without the build the check would
   look at old code. The first build downloads packages: it gets 300 s.
2. Import: `godot --headless --path <project> --import` (editor builds the
   import cache, then quits).
3. Load: every changed script and scene is loaded once, also those
   that the main scene does not use.
4. Scene: `godot --headless --path <project> --fixed-fps 60 --quit-after 180`
   runs the main scene about three seconds and ends by itself.

`project.godot` may sit in a subfolder such as `game/`; the check runs on the
folder that holds it.

## Reading the result

Godot can exit 0 although a script failed, so the check reads the output. It
fails on errors of scripts and on files that do not load. Without a window Godot
does not compile shaders, so look at those yourself. Other
`ERROR:` lines, such as a `push_error` of the game, are shown as a note. Lines
in `scripts/allowed.txt` of the pack are ignored.

- `SCRIPT ERROR: Parse Error: ...` — the GDScript does not parse; the line
  after it names the file and the position.
- `ERROR: Failed to load script ...` — usually follows a parse error.
- A non-zero exit of Godot itself fails the check with its last output.

## Never

- Never run the check against the user's project folder with the intent to
  change it. The import writes `.godot/`, and `.uid` and `.import` files beside
  new scripts and assets; these belong into git, as after opening the editor.
- Never pass project paths through a shell; the script uses one argument per
  list item and refuses batch-file programs with unsafe characters.
