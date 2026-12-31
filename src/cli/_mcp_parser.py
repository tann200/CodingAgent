"""The ``mcp`` subcommand tree (D9: extracted so ``arg_parser`` stays
within its module-size ceiling; the tree itself is unchanged apart from
the new ``import`` action)."""

from __future__ import annotations

import argparse
from typing import Any


def add_mcp_subcommands(subparsers: Any) -> None:
    """Build the ``mcp`` parser and its actions on *subparsers*."""
    mcp_parser = subparsers.add_parser(
        "mcp",
        help="List, status-check, or add MCP servers (headless /mcp).",
    )
    mcp_parser.add_argument("--workdir", metavar="DIR", default=None,
                            help="Working directory for mcp operations.")
    mcp_sub = mcp_parser.add_subparsers(dest="mcp_action")

    mcp_list = mcp_sub.add_parser("list", help="List configured MCP servers.")
    mcp_list.add_argument("--json", action="store_true")

    mcp_status = mcp_sub.add_parser("status", help="Show configured MCP servers (no live connections headlessly).")
    mcp_status.add_argument("--json", action="store_true")
    mcp_status.add_argument("--live", action="store_true", help="Include live manager state when available.")

    mcp_search = mcp_sub.add_parser(
        "search", help="Search the official MCP registry (registry.modelcontextprotocol.io) by name."
    )
    mcp_search.add_argument("query", help="At least 3 characters: the registry searches server names by substring.")
    mcp_search.add_argument("--json", action="store_true")

    mcp_add = mcp_sub.add_parser("add", help="Add an MCP server with optional policy hints.")
    mcp_add.add_argument("name")
    mcp_add.add_argument("cmd", nargs=argparse.REMAINDER)
    mcp_add.add_argument("--url", default=None, help="Remote MCP URL (HTTP Streamable by default).")
    mcp_add.add_argument("--transport", default=None,
                         choices=("stdio", "http", "sse", "ws", "websocket"))
    mcp_add.add_argument("--scope", default=None, choices=("user", "workspace"))
    mcp_add.add_argument("--toolsets", default=None, help="Comma-separated server-side toolsets.")
    mcp_add.add_argument("--expose", default=None,
                         choices=("direct", "deferred", "codemode", "hidden"))
    mcp_add.add_argument("--read-only", action="store_true")
    mcp_add.add_argument("--bearer-token-env-var", default=None)
    mcp_add.add_argument("--env-name", action="append", default=[],
                         help="Environment variable name to expose to the server (value is not stored).")
    mcp_add.add_argument("--test", action="store_true", help="Probe the server before saving.")
    mcp_add.add_argument("--dry-run", action="store_true")
    mcp_add.add_argument("--yes", action="store_true")
    mcp_add.add_argument("--json", action="store_true")

    mcp_import = mcp_sub.add_parser(
        "import",
        help="Import MCP servers from pasted JSON or another tool's config file.",
    )
    mcp_import.add_argument("--text", default=None,
                            help="JSON (with comments and trailing commas) holding mcpServers or mcp.")
    mcp_import.add_argument("--from", dest="from_paths", action="append", default=[],
                            metavar="FILE",
                            help="Config file to read (repeatable). Default: discover the known files.")
    mcp_import.add_argument("--select", default=None,
                            help="Comma-separated names to take over. Without a choice, nothing is written.")
    mcp_import.add_argument("--scope", default=None, choices=("user", "workspace"))
    mcp_import.add_argument("--dry-run", action="store_true")
    mcp_import.add_argument("--yes", action="store_true")
    mcp_import.add_argument("--json", action="store_true")

    mcp_init = mcp_sub.add_parser("init", help="Initialize reviewed MCP presets.")
    mcp_init.add_argument("--preset", default="common",
                          choices=("common", "filesystem", "git", "docs", "context7",
                                   "github-read", "time", "fetch", "sqlite", "browser", "memory"))
    mcp_init.add_argument("--scope", default="user", choices=("user", "workspace"))
    mcp_init.add_argument("--yes", action="store_true")
    mcp_init.add_argument("--dry-run", action="store_true")
    mcp_init.add_argument("--json", action="store_true")

    mcp_inspect = mcp_sub.add_parser("inspect", help="Show a redacted MCP server configuration.")
    mcp_inspect.add_argument("name")
    mcp_inspect.add_argument("--json", action="store_true")

    mcp_doctor = mcp_sub.add_parser("doctor", help="Report MCP config health without secrets.")
    mcp_doctor.add_argument("--json", action="store_true")

    for action in ("enable", "disable"):
        parser_action = mcp_sub.add_parser(action, help=f"{action.title()} a configured MCP server.")
        parser_action.add_argument("name")
        parser_action.add_argument("--scope", default=None, choices=("user", "workspace"))
        parser_action.add_argument("--json", action="store_true")

    mcp_approve = mcp_sub.add_parser(
        "approve", help="Allow servers, plugins and settings of this project that are new or were changed.")
    mcp_approve.add_argument("--yes", action="store_true")
    mcp_approve.add_argument("--json", action="store_true")

    mcp_remove = mcp_sub.add_parser("remove", help="Remove a configured MCP server.")
    mcp_remove.add_argument("name")
    mcp_remove.add_argument("--scope", default=None, choices=("user", "workspace"))
    mcp_remove.add_argument("--yes", action="store_true")
    mcp_remove.add_argument("--json", action="store_true")
