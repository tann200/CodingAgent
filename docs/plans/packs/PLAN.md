# Packs: one agent for every stack

Plan of 2026-12-27. State of the tickets: [TASKLIST](../../TASKLIST.md#pack-tasks-pk).

## The idea

The way of working is the same for all work: understand, plan, change, **check**, review, finish. Only the proof
differs. A **pack** is a folder that adds a stack or a tool: knowledge (skills), tools, and checks. A new stack is
then a new folder and no change in CodingAgent.

| Work | Proof |
|---|---|
| Code | it builds, and the related tests pass |
| Web design | the page has no errors at two sizes, and somebody looked at the screenshots |
| Games | the project builds, a scene runs without errors, a picture of the scene |
| Blender | the script runs, sizes and mesh are right, a rendered picture |
| CAD | valid bodies, measured sizes, an export |

```json
{
  "name": "dotnet",
  "description": "C# and other .NET projects",
  "detect": [
    "*.sln",
    "*.csproj"
  ],
  "sources": [
    ".cs"
  ],
  "visual": false,
  "checks": [
    {
      "name": "build",
      "command": [
        "dotnet",
        "build",
        "{project}",
        "--nologo"
      ],
      "when": "always",
      "timeout_s": 300,
      "needs": "dotnet"
    }
  ],
  "tools": []
}
```

## Rules

1. One branch per stage, one commit per ticket. Write the named test first and see it fail.
2. Run only the related tests, `scripts/gates.py lint` and `scripts/gates.py types`. The full gate runs once per stage.
3. Never change settlement or rollback, raise a size limit, weaken a fail-closed default, or edit an existing test to make it pass.
4. A project never brings its own packs. Packs come with CodingAgent or from the user's own folder.
5. If the code does not match the ticket, stop and report. Do not guess options of outside programs; ask the program.
6. Never while a benchmark runs.
7. Tickets marked **review** go to Claude before the merge.

## Order

**Stage A — Checks for every stack.** After this stage: C#, Godot, Go and Rust projects are really checked at the end of a run.

| Ticket | Size | Needs | Review |
|---|---|---|---|
| PK-1 Go and Rust checks work on Windows | S | none | review |
| PK-2 The pack file and its loader | M | none | review |
| PK-3 Find the packs of a project | S | PK-2 |  |
| PK-4 Run the checks of a pack | M | PK-1, PK-3 | review |
| PK-5 The final check uses packs; Go and Rust become packs | M | PK-4 | review |
| PK-6 Pack: .NET | S | PK-5 |  |
| PK-7 Pack: Godot, without pictures | S | PK-6 |  |

**Stage B — Pictures.** After this stage: the model sees screenshots and picture files, and visual work is looked at.

| Ticket | Size | Needs | Review |
|---|---|---|---|
| PK-8 A picture from a tool no longer floods the context | S | none |  |
| PK-9 Know whether a model can see | S | none |  |
| PK-10 Send pictures with a request | L | PK-8, PK-9 | review |
| PK-11 Look at a picture file | S | PK-10 |  |
| PK-12 Visual work is looked at before it is finished | M | PK-5, PK-10 | review |

**Stage C — Tools and packs.** After this stage: web design, Godot, Blender and CAD, and a way to add more.

| Ticket | Size | Needs | Review |
|---|---|---|---|
| PK-13 Tools of a pack on demand | M | PK-2 | review |
| PK-14 Pack: web design | M | PK-5, PK-11 |  |
| PK-15 Pack: Godot, with pictures | S | PK-7, PK-12 |  |
| PK-16 Pack: Blender | M | PK-12, PK-13 |  |
| PK-17 Pack: CAD with SolidCraft | M | PK-13 | review |
| PK-18 Make your own pack | S | PK-5 |  |
| PK-21 Good practice for the kind of work | M | PK-5 | review |

**Stage D — Measure.** After this stage: CodingAgent and OpenCode can be compared on every stack.

| Ticket | Size | Needs | Review |
|---|---|---|---|
| PK-19 Benchmark for all stacks | M | PK-5 | review |
| PK-20 The first twelve tasks | M | PK-19 | review |

Stages A and B do not depend on each other, except PK-12. Size: S is one short run, M one long run, L is split by
`ticket-loop` if needed.

## With OpenCode

One ticket per session. Prompt:

```text
Read AGENTS.md and docs/plans/packs/PLAN.md. Do ticket PK-1 and nothing else. Follow the rules of the plan.
Write the named test first and show that it fails. Finish with the output of the checks and what is still open.
```

## With CodingAgent itself

CodingAgent must not change the copy that it runs from: `ticket-loop` starts a new process per ticket, and a half
finished edit would break the next one. So the work goes into a second folder. In PowerShell, from the CodingAgent folder:

```powershell
git worktree add ..\CodingAgent-work -b feat/packs-stage-a
cd ..\CodingAgent-work
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
mkdir .codingAgent -Force
copy docs\plans\packs\stage-a.todo.json .codingAgent\todo.json
cd ..\CodingAgent
.venv\Scripts\python.exe -m src.main ticket-loop --workdir ..\CodingAgent-work --provider basalt --model qwen4-35b-a3b --autonomous-permissive --max-tickets 1
```

`--max-tickets 1` stops after each run, so that you can read and commit the change; the same command goes on with the
next ticket. `--autonomous-permissive` approves every command
without a question. Leave it out to be stricter; then only the checks of the ticket are approved.

The files `stage-*.todo.json` hold the same tickets as this page.

## Tickets

### PK-1 — Go and Rust checks work on Windows

Size S, needs nothing, **review**.

On Windows without the WSL sandbox, `run_required_check` answers `verifier_unavailable`. The final check then fails and undoes correct work, in every Go and Rust project. Python tests already run there without that sandbox.

**Files:** `src/tools/_verification_formatters.py`, `src/core/config_loader.py`, `README.md`

**Do**

1. Add the user setting `checks_without_sandbox`: `true` or `false`. Without a setting it is `false`, so nothing changes by itself.
2. When it is `true` and the workspace is trusted, `run_required_check` runs the command as `run_tests` does and returns its real result with `sandbox_enforced: false`.
3. When it is `false`, keep the status `error`, but name the setting and the reason in the message to the user.
4. Add the key to `_UNTRUSTED_WORKSPACE_PRIVILEGED_KEYS`.
5. The owner has said yes for this PC (2026-12-27). The README names the line for the user `config.json`: `"checks_without_sandbox": true`.

**Traps**

- Do not turn `verifier_unavailable` into `ok` or `skipped`.
- A check without sandbox pays no red-green debt. `record_command` decides that; do not change it.
- `tests/unit/test_polyglot_verification.py` must pass unchanged.

**Done when**

- Setting on, no sandbox: a passing `go vet` gives `ok`, a failing one gives `fail`.
- Setting off: the result is as before, and the message names the setting.
- A project config cannot switch it on.

**Test:** `tests/unit/test_checks_without_sandbox.py`

### PK-2 — The pack file and its loader

Size M, needs nothing, **review**.

A pack adds a stack or a tool without new code in CodingAgent. It is a folder with `pack.json`, and optionally `skills/` and `scripts/`.

**Files:** `src/core/packs/__init__.py`, `src/core/packs/pack_file.py`, `src/core/config_loader.py`

**Do**

1. Read packs from `src/config/packs/<name>/` (bundled) and `~/.coding_agent/packs/<name>/` (own ones; honor `CODINGAGENT_DATA_DIR`). An own pack replaces a bundled one with the same name.
2. Frozen dataclasses `Pack` and `Check`. `Pack`: name, description, detect (file patterns), sources (suffixes), checks, tools, visual (bool), folder. `Check`: name, command (list of strings), when (`small`, `always`), timeout_s, needs (program).
3. Placeholders in commands: `{project}`, `{changed}`, `{related_tests}`, `{pack}`. An unknown placeholder makes the pack invalid.
4. An invalid pack is left out with one log line that names the file and the field. It never raises.
5. User config `packs.disabled` takes names, as `skills.disabled` does. Add `packs` to the privileged keys.

**Traps**

- NEVER read a pack from the project folder: its commands would run without a question.
- Commands are lists, never one string. No shell.
- Limits: 64 KB per file, 50 packs, 10 checks per pack.
- `src/config` must be part of the wheel: `pyproject.toml` already packs `src/`.

**Done when**

- A valid pack is loaded with all fields.
- A pack in the project folder is ignored.
- A wrong type, an unknown field, an unknown placeholder and a file that is too big are each refused with a log line.
- `packs.disabled` hides a pack.

**Test:** `tests/unit/test_pack_file.py`

### PK-3 — Find the packs of a project

Size S, needs PK-2.

The harness knows which packs belong to the files that changed, also when one repository holds several projects.

**Files:** `src/core/packs/detect.py`

**Do**

1. `packs_for(workdir, changed) -> list[tuple[Pack, Path]]`: for each changed file, look upwards from its folder to `workdir` for the first folder that matches a `detect` pattern. That folder is the project folder.
2. Without changed files, look only in `workdir` and its direct subfolders.
3. At most three results, in a fixed order: most changed files first, then by name.

**Traps**

- Never leave `workdir`, also not through a link.
- Skip the folders that `whole_suite._SKIP` names; reuse that set.
- Two packs may match the same folder, such as .NET and Godot. Return both.

**Done when**

- A repository with `api/` in Go and `web/` in TypeScript gives the right pack for each changed file.
- A Godot .NET project gives both packs.
- A project without a known stack gives an empty list.

**Test:** `tests/unit/test_pack_detect.py`

### PK-4 — Run the checks of a pack

Size M, needs PK-1, PK-3, **review**.

One function runs the checks of the found packs and returns results in the form that the final check already uses.

**Files:** `src/core/packs/run_checks.py`, `src/tools/_verification_formatters.py`, `src/core/packs/pack_file.py`

**Do**

1. `run_pack_checks(orchestrator, workdir, changed, small, cancelled) -> dict[str, dict]`. Keys: `custom_cmd_<pack>_<check>`; `mark_debt_paid_by_verifier` already accepts that prefix.
2. Fill in the placeholders. `{related_tests}` comes from `whole_suite.tests_named_like` and `_related`; without related tests, skip a check that needs them and say so.
3. Run commands the way `run_required_check` does after PK-1, with the time limit of the check.
4. A missing program gives `skipped` with the reason `<program> is not installed`. The answer to the user must show it.
5. Write each check to the run log with `log_event(orchestrator, "check", ...)`: name, status, seconds, last 500 characters.

**Decided after the technical review (2026-12-28)**

- `run_required_check(workdir, argv, timeout=120)` gets the time limit as a parameter and passes it on; the default stays, so Go and Rust behave as before.
- The sandbox setting of the user is `"sandbox": "optional"` (PK-1); `run_required_check` obeys it already.
- An argument that is only a placeholder with several values, such as `{changed}`, becomes one argument per value. Inside a longer argument only `{project}`, `{pack}`, `{needs}` and `{python}` are allowed; the loader refuses the others there.
- Two more placeholders: `{needs}` is the whole path of the program in `needs`, `{python}` the Python that runs CodingAgent.
- Where a program is: user config `packs.programs.<name>` (a whole path), then the variable `<NAME>_BIN`, then `PATH` by `trusted_program`. Never a file of the project.
- `tests/unit/test_dead_code.py` lists modules that nothing uses yet. Add `src.core.packs.run_checks` to `_KNOWN_DEAD` in the same way as the other pack modules.

**Traps**

- `skipped` is never shown as passed.
- After a change that `is_small_change` calls small, run only checks with `when: small` or `always`.
- Stop between checks when `cancelled()` is true.

**Done when**

- A failing check gives `fail` with the end of its output.
- A missing program gives `skipped` and names the program.
- A small change runs only the small checks.
- No command goes through a shell: a file name with `;` or `&` does nothing.

**Test:** `tests/unit/test_pack_checks.py`

### PK-5 — The final check uses packs; Go and Rust become packs

Size M, needs PK-4, **review**.

New stacks need only a folder. Two built-in languages prove it.

**Files:** `src/core/orchestration/graph/nodes/verification_node.py`, `src/core/orchestration/graph/nodes/verification_helpers.py`, `src/config/packs/go/pack.json`, `src/config/packs/rust/pack.json`, `ARCHITECTURE.md`, `src/core/packs/pack_file.py`, `src/core/packs/run_checks.py`

**Do**

1. Replace the `has_rust_project` / `has_go_project` branches in `verification_node` by one call of `run_pack_checks`. Python and JavaScript stay as they are.
2. Write the packs `go` and `rust` with the same commands as today, for the changed packages only (`changed_go_packages`, `changed_crates` move into placeholders `{go_packages}` and `{crates}`).
3. A project that has both a pack and Python or JavaScript files runs both kinds of checks.
4. Remove the code that is no longer used.

**Decided after the technical review (2026-12-28)**

- The loader permits `{go_packages}` and `{crates}`, and the runner fills them with the helpers that exist today.
- `changed_go_packages` and `changed_crates` keep their names and places: `tests/unit/test_whole_suite.py` imports them. Item 4 is about the branches in the node only.
- Go and Cargo are not on every computer. The tests use fake programs; the real ones run where they are installed.
- `verification_node.py` has 599 of 600 lines. The branches that go away make the room.
- Take the pack modules out of `_KNOWN_DEAD` in `tests/unit/test_dead_code.py`: from now on they are used.

**Traps**

- `verification_node.py` has exactly 600 of 600 lines. It must not grow.
- An open failure of `go test ./...` is settled only by the same command. `verification_scope` handles that; keep using it.
- `tests/unit/test_polyglot_verification.py` must pass unchanged. If it cannot, stop and report.

**Done when**

- `test_polyglot_verification.py` passes unchanged.
- A made-up stack, added only as a folder in a temporary data directory, is checked at the end of a run.
- `verification_node.py` has at most 600 lines.

**Test:** `tests/unit/test_packs_in_final_check.py`

### PK-6 — Pack: .NET

Size S, needs PK-5.

C# projects are built and tested at the end of a run. Today nothing checks them.

**Files:** `src/config/packs/dotnet/pack.json`, `src/config/packs/dotnet/skills/dotnet-checks/SKILL.md`, `src/core/orchestration/graph/untried_conditions.py`

**Do**

1. Detect `*.sln`, `*.slnx`, `*.csproj`.
2. Checks: `dotnet build --nologo -v q` (always) and `dotnet test --nologo -v q` limited to related tests with `--filter` (small).
3. A skill of at most 60 lines: how to build, run one test, and read the usual compiler errors.

**Decided after the technical review (2026-12-28)**

- `untried_conditions.py` may be changed: `FooTests.cs`, `FooTest.cs` and a folder `Foo.Tests/` are tests, in `_TEST` and in `_NOT_THE_CHANGE`. Capital `T` only, so that `Contests.cs` and `Latest.cs` stay ordinary code. Cases for both go into `tests/unit/test_pack_dotnet.py`.
- .NET is installed on the PC of the owner, so also run the real commands once and say what they printed.

**Traps**

- Try each command on a real small project first; check the options with `dotnet build --help`.
- The first build downloads packages. Give it 300 s and say so when it fails without network.
- `FooTests.cs` next to `Foo.cs` is a test. `untried_conditions._TEST` may not know that form; add it there with a test.

**Done when**

- A project with a compiler error fails the final check.
- A correct change passes.
- Without `dotnet` the check is `skipped`; tests use a fake program, so they run everywhere.

**Test:** `tests/unit/test_pack_dotnet.py`

### PK-7 — Pack: Godot, without pictures

Size S, needs PK-6.

A Godot project is imported and its main scene runs for a moment without script errors.

**Files:** `src/config/packs/godot/pack.json`, `src/config/packs/godot/scripts/`, `src/config/packs/godot/skills/godot-checks/SKILL.md`

**Do**

1. Detect `project.godot`.
2. A check imports the project without a window; another runs the main scene for a few seconds without a window and ends by itself.
3. Godot can end with 0 although a script failed. So a small script of the pack reads the output and fails on `SCRIPT ERROR`, `ERROR:` and `Parse Error`, with a list of allowed messages.
4. The program is called differently on each PC: user config `packs.programs.godot` holds its path; without it, the variable `GODOT_BIN` counts.
5. In a Godot .NET project, run `dotnet build` on the `.csproj` next to `project.godot` before the scene.

**Decided after the technical review (2026-12-28)**

- The manifest gets no new field. The allowed messages are lines in `scripts/allowed.txt` of the pack; the script reads the file beside itself.
- The checks start `{python} {pack}/scripts/...py {needs} {project}` with `needs: godot`. The path of Godot comes from `packs.programs.godot` or `GODOT_BIN` (PK-4).
- The build of item 5 happens in the script too: first `dotnet build`, then the import, then the scene. One script, one result.
- Godot is installed on the PC of the owner: run it once on a small project made in a temporary folder and say what it printed.
- Use `sources` in the manifest: `.gd`, `.tscn`, `.tres`, `.gdshader`, `.cs`. A pack runs only when one of its files changed (PK-5).
- `{project_file}` is the one file that made the pack fit. The .NET pack builds the solution already; the script builds only when there is a `.csproj` beside `project.godot`.
- A `SKILL.md` begins with `name` and `description` between `---` lines, as in `src/config/packs/dotnet/skills/dotnet-checks/SKILL.md`.

**Traps**

- Check the options with `godot --help` for the installed version. Do not write them from memory.
- Never write to `.godot/` in the project of the user from a test.
- Godot loads C# from `.godot/mono/temp/bin/`. Only a build of the game project renews it; `dotnet test` and a run without a window do not. Without the build, the check looks at old code (seen in Neon City Crashers).
- `project.godot` can be in a subfolder, such as `game/`.

**Done when**

- Output with `SCRIPT ERROR` fails although the program ended with 0.
- A clean run passes.
- Without Godot the check is `skipped`.

**Test:** `tests/unit/test_pack_godot.py`

### PK-8 — A picture from a tool no longer floods the context

Size S, needs nothing.

All MCP clients put the base64 data of a picture into the text for the model. One screenshot can fill the context. This is a bug today.

**Files:** `src/core/mcp/mcp_content.py`, `src/core/mcp/_pinned_transport.py`, `src/core/mcp/mcp_client.py`, `src/core/mcp/mcp_http_client.py`

**Do**

1. One function for all four clients: text blocks become text; a picture block is stored as a file and becomes `[picture 1: 1280x720 png, .codingAgent/images/<hash>.png]`.
2. Store under `.codingAgent/images/`, named by content hash, at most 200 files and 200 MB; the oldest go first.
3. Return the pictures also as a list `images: [{path, media_type, width, height}]` next to the text.
4. Other binary blocks (sound, files) become one line with type and size.

**Traps**

- Check the first bytes: only PNG, JPEG and WebP are stored. The server's own type is not to be trusted.
- Read width and height from the header; no new dependency.
- Limit: 10 MB per picture. A bigger one becomes a line of text.

**Done when**

- No base64 reaches the text of a tool result, for all four transports.
- The stored file has the same bytes as the block.
- Data that is no picture is not stored.

**Test:** `tests/unit/test_mcp_pictures.py`

### PK-9 — Know whether a model can see

Size S, needs nothing.

The harness sends pictures only to models that can read them. The local qwen4 can.

**Files:** `src/core/inference/image_support.py`, `src/cli/doctor_cmd.py`, `src/core/inference/provider_schema.py`

**Do**

1. `can_see(provider, model) -> bool` reads `imageModels` (names and patterns) of the provider entry. Without an entry: `false`.
2. `codingagent doctor --images` sends one small generated picture (left half red, right half blue) and asks for the two colors in order. It prints whether the model can see and the line to add to the config.
3. The picture goes as an `image_url` part with a `data:` address, as OpenAI-compatible servers expect.

**Traps**

- `doctor` never writes the config.
- A server that refuses pictures with an error means `no`, not a crash.
- The generated PNG needs only `zlib` and `struct`.

**Done when**

- With a fake server that answers `red, blue`, doctor reports yes and prints the config line.
- A wrong answer or an error status reports no.
- `can_see` knows patterns such as `qwen4-*`.

**Test:** `tests/unit/test_image_support.py`

### PK-10 — Send pictures with a request

Size L, needs PK-8, PK-9, **review**.

A picture that a tool returned or the user added is shown to the model.

**Files:** `src/core/inference/image_messages.py`, `src/core/orchestration/graph/nodes/frontier_turn_helpers.py`, `src/core/inference/tokenizer.py`

**Do**

1. The history keeps only the line of text with the path. Just before the call, `with_pictures(messages, provider, model)` adds the picture itself in a user message directly after that tool result.
2. Only when `can_see` is true. Otherwise the line says that this model cannot see pictures.
3. The last three pictures are sent. Older ones stay as text.
4. Count a picture as `width * height / 750` tokens, at least 100, at most 4,000, in `count_messages_tokens` and in the compaction budget.

**Traps**

- A picture inside a `tool` message is refused by many servers. Use a user message.
- The prompt cache needs the same beginning in every request. Drop old pictures only in steps of three, not one per turn, and test how much of the prompt stays the same.
- Compaction, redaction and the run log must never see base64.
- Never send a file from outside the workspace or `.codingAgent/images/`.
- `frontier_loop_node.py` has 600 of 600 lines. Do not touch it.

**Done when**

- With a fake server, the request holds the picture right after the tool result.
- A model that cannot see gets text only.
- Ten pictures in one run: no request holds more than five, and the beginning of the prompt changes at most every third picture.
- The stored session holds no base64.

**Test:** `tests/unit/test_image_messages.py`

### PK-11 — Look at a picture file

Size S, needs PK-10.

The model can open a picture of the project, and the user can add one to a task.

**Files:** `src/tools/image_tools.py`, `src/tools/tools_config.py`, `src/core/orchestration/role_config.py`, `src/cli/arg_parser.py`, `src/main.py`

**Do**

1. Tool `view_image(path)`: same path rules as `read_file`, same picture rules as PK-8, result with `images`.
2. Show the tool only when `can_see` is true, so that other models pay no tokens for it.
3. `--image FILE` (repeatable) for `--task` adds pictures to the first message.
4. `read_file` on a picture says: use `view_image`.

**Traps**

- Secret files and folders outside the workspace stay blocked.
- A new tool needs its entry in `TOOL_PERMISSIONS` (read only) and in the tool contracts.

**Done when**

- A PNG in the project reaches the model.
- A renamed text file is refused.
- `--image` with a missing file ends with a clear message before the run starts.
- A model that cannot see does not get the tool.

**Test:** `tests/unit/test_view_image.py`

### PK-12 — Visual work is looked at before it is finished

Size M, needs PK-5, PK-10, **review**.

For packs with `visual: true`, the quality steps ask for a picture made after the last edit, and the reviewer sees it.

**Files:** `src/core/orchestration/graph/quality_steps.py`, `src/core/orchestration/graph/reviewer.py`

**Do**

1. New step `look`: a changed source file belongs to a visual pack, the model can see, and no picture was made after the last edit. Asked once: make the picture, look at it, name what differs from the task.
2. The reviewer gets the last two pictures when its own model can see (`can_see` of the reviewer's provider and model).
3. Its instructions then also ask for overlapping, cut off, unreadable or missing parts, but not for taste.

**Traps**

- A model that cannot see is never asked.
- The order stays: check, review, look, tests, code, scratch.
- The reviewer still has no tools.

**Done when**

- A changed page without a picture is sent back once; with a picture it is accepted.
- The review request holds the pictures only when the reviewer can see.
- Work without a visual pack behaves as before.

**Test:** `tests/unit/test_visual_quality_step.py`

### PK-13 — Tools of a pack on demand

Size M, needs PK-2, **review**.

An MCP server such as Blender offers more tools than a 35B model can use well. The model loads a small group when it needs it.

**Files:** `src/tools/tool_group_tools.py`, `src/core/orchestration/graph/tool_budget.py`, `src/core/packs/pack_file.py`

**Do**

1. `tools` in `pack.json`: groups with a name, one line of description, an MCP server name and at most eight tools. Example: `blender-model`, `blender-render`.
2. `load_tool_group` accepts these names. Its description lists only groups whose server is connected.
3. Loading a group replaces the group before it, so the number of tools stays the same.
4. Offer `load_tool_group` to 9B and 12B models too when a pack with groups matches the project.

**Traps**

- Tools that no group names stay hidden.
- The permission questions of MCP tools do not change: loading a group approves nothing.
- `runtime_policy.py` has 810 of 810 lines. Put logic into `tool_group_tools.py`.
- The type `ToolGroupName` is fixed today; the list has to be made when the schema is built.

**Done when**

- With a fake server of 40 tools, the model sees only the group it loaded.
- A second group replaces the first.
- A group of a server that is not connected is not offered.

**Test:** `tests/unit/test_pack_tool_groups.py`

### PK-14 — Pack: web design

Size M, needs PK-5, PK-11.

A page is opened in a real browser and checked for errors at two sizes.

**Files:** `src/config/packs/web/pack.json`, `src/config/packs/web/scripts/check_page.py`, `src/config/packs/web/skills/web-design/SKILL.md`, `pyproject.toml`

**Do**

1. `check_page.py` opens a local file or a `localhost` address with Playwright, at 390 and 1440 pixels width.
2. It fails on script errors, failed requests, a page that is wider than the window, text under 12 pixels, pictures without `alt`, and links or buttons without a name.
3. It stores a screenshot per size in `.codingAgent/images/` and prints the paths.
4. Playwright is an optional extra `web`. Without it the check is `skipped` with the install command.
5. `visual: true`. The skill: at most 80 lines on layout, spacing, type, color contrast and states, with things to check instead of general advice.

**Traps**

- Only `file:` inside the workspace and `localhost`. Block every other request.
- A project with its own dev server: start it with the project's command, wait for the port, always stop it.
- Do not detect `package.json` alone; a server without pages is no web design. Need an `.html`, `.css`, `.tsx`, `.vue` or `.svelte` file in the change.

**Done when**

- A page with a script error, one that is too wide and one with a missing `alt` each fail with a clear line.
- A clean page passes and leaves two screenshots.
- A request to another host is blocked.

**Test:** `tests/unit/test_pack_web.py`

### PK-15 — Pack: Godot, with pictures

Size S, needs PK-7, PK-12.

The harness makes pictures of a running scene.

**Files:** `src/config/packs/godot/pack.json`, `src/config/packs/godot/scripts/`, `src/config/packs/godot/skills/godot-checks/SKILL.md`

**Do**

1. A script of the pack starts a scene, waits some frames, stores a picture, and ends. Scene, number of frames and size are arguments.
2. Optional: a list of input actions with times, so that a car drives before the picture is made.
3. Set `visual: true`.

**Traps**

- Without a window there is no picture. The script needs a real window; say so when there is no screen.
- The script must not be copied into the project of the user.
- Limit the time to 60 s and stop the program also when it hangs.

**Done when**

- With a fake Godot, the arguments and the path of the picture are right.
- A program that hangs is stopped.
- By hand on Windows: one picture of a real scene, path noted in the commit message.

**Test:** `tests/unit/test_pack_godot_pictures.py`

### PK-16 — Pack: Blender

Size M, needs PK-12, PK-13.

Models are made by scripts, measured, and shown as a picture. The connection to a running Blender is an extra, not a condition.

**Files:** `src/config/packs/blender/pack.json`, `src/config/packs/blender/scripts/inspect.py`, `src/config/packs/blender/scripts/render.py`, `src/config/packs/blender/skills/blender-modeling/SKILL.md`

**Do**

1. Detect `*.blend` and Python files that import `bpy`.
2. `inspect.py` runs in Blender without a window and prints JSON: objects, sizes in meters, triangles, open edges, flipped faces, materials, missing files.
3. `render.py` makes pictures from the front, the side and at an angle, at 768 pixels.
4. Tool groups for the MCP server when it is connected (PK-13).
5. The skill: work with scripts, real sizes, names for objects, apply scale, check with `inspect.py`, then look at the pictures.

**Traps**

- A script error must end Blender with an error code; look up the option in `blender --help`.
- Never save over the `.blend` file of the user: work on a copy unless the task says so.
- Give the path of the program in `packs.programs.blender`.

**Done when**

- A script with an error fails the check.
- A cube of 2 m is reported as 2 x 2 x 2 with 12 triangles (needs Blender; skipped without it).
- The file of the user has the same bytes after `inspect` and `render`.

**Test:** `tests/unit/test_pack_blender.py`

### PK-17 — Pack: CAD with SolidCraft

Size M, needs PK-13, **review**.

Parts are built from commands, measured and exported. First find out what the connection offers.

**Files:** `docs/plans/packs/cad-notes.md`, `src/config/packs/cad/pack.json`, `src/config/packs/cad/skills/cad-parts/SKILL.md`

**Do**

1. Step 1, only reading: how does SolidCraft start its MCP server, which tools does it have, does it work without the Claude app, can it measure and export without a click? Write the answers to `cad-notes.md`. If it only works inside the Claude app, stop there and report.
2. Step 2: groups for building, measuring and exporting, at most eight tools each.
3. Step 3: a check that compares the measured sizes with the numbers in the task, requires valid closed bodies, and exports STEP and STL.

**Traps**

- Do not guess tool names. Take them from the server's own list.
- Sizes always with their unit.
- A size is right when the measurement says so, not the picture.

**Done when**

- `cad-notes.md` answers the four questions with the commands that were used.
- With a fake server: a part of the wrong size fails, a right one passes.
- No tool is offered when the server is not connected.

**Test:** `tests/unit/test_pack_cad.py`

### PK-18 — Make your own pack

Size S, needs PK-5.

A new stack or tool takes an hour, not a change in CodingAgent.

**Files:** `src/cli/pack_cmd.py`, `src/cli/arg_parser.py`, `src/main.py`, `docs/plans/packs/make-a-pack.md`, `README.md`

**Do**

1. `codingagent pack list` shows each pack, where it comes from, and which programs are missing.
2. `codingagent pack new NAME` writes a folder with a commented example.
3. `codingagent pack check NAME --workdir DIR` shows whether the pack matches the project and runs its checks once.
4. A guide of one page, with Java as the worked example.

**Traps**

- `pack new` never writes over an existing folder.
- Names: small letters, digits, `-`; no path parts.

**Done when**

- `pack new` followed by `pack check` works on a sample project.
- A broken `pack.json` is explained with file and field.

**Test:** `tests/unit/test_pack_cmd.py`

### PK-21 — Good practice for the kind of work

Size M, needs PK-5, **review**.

A task says "add a phone field". It does not say "with validation, a label and an error message". A good developer adds
these without being asked; a small model often does not. A pack brings such rules, and the harness brings them up at the
right moment, so nobody has to repeat them in every task.

**Files:** `src/core/packs/practices.py`, `src/core/packs/pack_file.py`, `src/core/orchestration/graph/second_opinion.py`, `src/config/packs/web/practices.json`

**Do**

1. A pack may hold `practices.json`: a list of `{name, when, rules}`. `when` is a list of patterns for **added lines**, such as `<input`, `<form`, `<textarea`. `rules` are at most six sentences that can be answered with yes or no by reading the change.
2. After an edit whose added lines match for the first time in a run, the reply of the edit tool names the rules, once.
3. Before the answer is accepted, the reviewer gets only the rules that match the change, as a separate list after the requirements of the task.
4. The reviewer may ask for a repair only if a user would meet the problem, such as a wrong value that is saved. It never asks for something that the task or the project rules out.
5. How the project does it wins: the rules say "as the fields beside it do", and `AGENTS.md` comes before a pack.
6. First set, web forms: the browser type and limits fit the value; the server or the saving code checks it again; a wrong value shows a message at the field; the field has a label; what was typed stays after an error; saving, loading and showing know the new field.

**Traps**

- No general advice such as "write clean code". A rule without a yes or no answer is left out.
- Rules cost context: at most 400 tokens per run. A change without a match costs nothing.
- Never more work than the change is worth: a rule is about the lines that were added, not about the old code.
- The project folder supplies no `practices.json`; its own rules belong into `AGENTS.md`.

**Done when**

- A new `<input>` brings the form rules once; a change of a color brings nothing.
- The reviewer sees the matching rules only.
- `scripts/eval_review.py` has at least four new cases: a missing check is found, a complete field passes, a rule that does not fit is ignored, a task that rules something out is respected.
- `bench_packs.py` has a task that says only "add a field"; its checks try wrong values.

**Test:** `tests/unit/test_pack_practices.py`

### PK-19 — Benchmark for all stacks

Size M, needs PK-5, **review**.

The same small tasks for CodingAgent and OpenCode, with the same model, on every stack.

**Files:** `scripts/bench_packs.py`, `benchmarks/packs/README.md`

**Do**

1. A task is a folder: `task.md`, `start/`, `check.json` (commands of the grader), `hidden/` (files that are copied in only for grading).
2. Import the running of the two agents from `bench_agent_faceoff.py`. A fresh folder per run, three repeats, never both agents at once.
3. Result per run: solved or not, part of the checks, seconds, turns, tokens. Keep the run log.
4. `--tasks DIR` (repeatable) adds task folders that are kept outside the repository.
5. `--dry-run` grades `start/` (must fail) and `solution/` (must pass) for every task, without a model.

**Traps**

- Do not change `scripts/bench_real_issues.py`.
- The agents never see `hidden/` or `solution/`.
- Only the owner starts real runs.

**Done when**

- `--dry-run` finds a task whose start already passes and one whose solution fails.
- The folder of a run holds no hidden file before grading.

**Test:** `tests/unit/test_bench_packs.py`

### PK-20 — The first twelve tasks

Size M, needs PK-19, **review**.

Two tasks each for Python, TypeScript, C#, Godot, web design, and Blender.

**Files:** `benchmarks/packs/`

**Do**

1. Prefer bugs that were really fixed in the owner's own projects: `start/` is the state before the fix, `hidden/` holds the test of the fix.
2. C# and Godot: the owner allows Neon City Crashers. Its `core/` is pure C# with tests in `tests/`, so it is graded without Godot. Look first at the commits `c4114a4` (one shot takes 10 hull, whatever the number of barrels), `f38f010` (a car with no hull left is out) and `4271125` (bug sweep). For Godot: `0b325b6` (wheels leave their wells at speed) and ticket R119 (restart puts the racers back at the start). Check that each has a test that fails before it and passes after it.
3. Take only the files that a task needs, not the whole game.
4. One task per stack is a repair, one is something small and new.
5. Web, Godot and Blender are graded by facts: no errors, sizes, number of parts, contrast. A picture goes to the owner; it gives no points.

**Traps**

- CodingAgent is a public repository. Never commit game code there: such tasks live in a folder outside it, given to `bench_packs.py` with `--tasks DIR`.
- The history and the documents of the game describe the fixes. Neither may be in `start/`.
- No task may come from a bug that was used to build this plan.
- Write the task as a user would. Do not name the hidden cases, but the task text must decide each of them.
- A second person or model has to solve the task from its text alone before it counts.

**Done when**

- `bench_packs.py --dry-run` is green for all twelve.

**Test:** `tests/unit/test_bench_packs_tasks.py`

## Decisions of the owner

1. **PK-1:** checks may run without the sandbox on the owner's PC (yes, 2026-12-27).
2. **PK-20:** Neon City Crashers may be used for C# and Godot tasks (yes, 2026-12-27). Its code stays out of this public repository.
3. **PK-17:** open until it is known whether SolidCraft works outside the Claude app.
