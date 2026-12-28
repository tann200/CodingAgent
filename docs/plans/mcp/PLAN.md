# MCP: the user adds the servers he wants

Plan of 2026-12-29. State of the tickets: [TASKLIST](../../TASKLIST.md#pack-tasks-pk). The rules of
[AGENTS.md](../../../AGENTS.md) and of the [pack plan](../packs/PLAN.md#rules) hold.

## Decision of the owner

"I want the possibility to add different mainstream MCPs to CodingAgent and not bundle it with MCPs."

So CodingAgent ships the client and an easy way to add servers. It ships no server, installs none, starts none and asks for
none. A fresh installation has an empty list. What CodingAgent needs for its own work, such as reading a test report, never
depends on an MCP server.

What exists: stdio, HTTP, SSE and WebSocket, a question of trust before a server is saved, names of secrets instead of their values, a
list of suggestions in `catalog.json` that is off until chosen, and tools on demand (PK-13).

## Order

| Ticket | Size | Needs | |
|---|---|---|---|
| MCP-1 Add a server in the TUI | M | TUI-7 |  |
| MCP-2 Paste or import a configuration | S | MCP-1 | review |
| MCP-3 Sign-in: key, Basic, OAuth | M | TUI-8 | review |
| MCP-4 Choose tools; many servers do not make a small model slow | M | PK-13 | review |
| MCP-5 Search the official registry | S | MCP-1 | review |
| MCP-6 Tried with the servers people use | M | MCP-1 to MCP-4 |  |

## Tickets

### MCP-1 — Add a server in the TUI

**Files:** `tui/tui_src/ui/features/mcp/screen.py`, `tui/tui_src/ui/_slash_session_commands_mixin.py`, `src/config/mcp/presets/catalog.json`

**Do**

1. `/mcp` opens a screen: servers with state in words (connected, off, sign-in needed, error with its reason), number of tools, and add,
   test, on and off, remove.
2. Add: a program or an address, for all projects or this one. Test before saving, and show the tools that the server has.
3. The suggestions are only a filled form. Check each entry against its maker and remove or replace those that are outdated; one test
   keeps names and form right, and a script asks npm and PyPI whether they still exist.
4. A missing program, such as `npx` or `uvx`, is named, with where to get it. On Windows `npx.cmd` works too.

**Traps:** a server runs with the rights of the user, so the question of trust shows the whole command. A project never adds a
server by itself.

**Done when** a user adds a server, uses it, turns it off and removes it without editing a file.

**Test:** `tests/e2e/test_tui_mcp.py`

### MCP-2 — Paste or import a configuration

**Files:** `src/core/mcp/config.py`, `src/core/mcp/import_config.py`

**Do:** paste the JSON that the makers of servers publish (`mcpServers`), or read the servers of Claude Code, OpenCode, VS Code or
Cursor. Show a list, the user picks. Secrets in the text go to the key store and are replaced by their names.

**Traps:** read the other files, never change them. Nothing is taken over without the choice of the user.

**Test:** `tests/unit/test_mcp_import.py`

### MCP-3 — Sign-in: key, Basic, OAuth

**Files:** `src/core/mcp/manager.py`, `src/core/mcp/sign_in.py`

**Do**

1. Values come from the key store (TUI-8) or an environment variable: Bearer, Basic (user and token, as Jenkins and others want) and own
   header names.
2. OAuth in the browser for remote servers that ask for it, as the MCP specification describes.
3. A server in a private network: the refusal names the setting that allows this one address.

**Traps:** a token goes only to its own server, also after a redirect, and never into a log or an export.

**Test:** `tests/unit/test_mcp_sign_in.py`

### MCP-4 — Choose tools; many servers do not make a small model slow

**Files:** `src/core/mcp/manager.py`, `src/tools/tool_group_tools.py`, `src/core/orchestration/graph/tool_budget.py`

**Do**

1. When a server is added, choose its tools; those that only read are selected first, by the mark of the server and by name.
2. An added server becomes a tool group without a pack: one line for the model, tools when it asks. This includes 9B and 12B models
   (item 4 of PK-13).
3. Long results are shortened, the whole result is kept in a file that `read_file` can open.

**Traps:** the mark "only reads" comes from the server and is not proof; asking before a change stays.

**Done when** ten added servers cost a task that does not use them less than 500 tokens.

**Test:** `tests/unit/test_mcp_tool_choice.py`

### MCP-5 — Search the official registry

**Files:** `src/core/mcp/registry_search.py`

**Do:** search `registry.modelcontextprotocol.io` by name, only when the user searches. A result fills the form of MCP-1.

**Traps:** being listed says nothing about safety: show the maker, the source and the command. No connection to the registry is an ordinary message.

**Test:** `tests/unit/test_mcp_registry_search.py`

### MCP-6 — Tried with the servers people use

**Do:** add, use and remove on Windows, each with one real task on qwen4: Playwright, GitHub, Context7, Blender, a database, Jenkins or
Atlassian. Write down what failed as tickets. The list of suggestions keeps only servers that passed.

**Test:** `tests/integration/test_mcp_servers_people_use.py`, marked as needing the network.
