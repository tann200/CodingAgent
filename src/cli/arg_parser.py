"""CLI argument parser for ``codingagent`` (extracted from ``src/main.py``)."""

from __future__ import annotations

import argparse


def _scoped_bash_command(value: str) -> str:
    """Argparse type for exact, operator-supplied shell commands."""
    from src.tools.command_approval import canonicalize_shell_command

    try:
        return canonicalize_shell_command(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def parse_args(argv: list) -> argparse.Namespace:
    import argparse

    parser = argparse.ArgumentParser(
        prog="codingagent",
        description="CodingAgent — AI coding assistant",
        add_help=True,
        allow_abbrev=False,
    )

    from src.cli._helpers import cli_version

    parser.add_argument(
        "--version", action="version", version=f"codingagent {cli_version()}",
        help="Print the version and exit.",
    )

    subparsers = parser.add_subparsers(dest="subcommand")

    # TASK-10: `init` subcommand — scaffold .codingAgent/ workspace
    init_parser = subparsers.add_parser(
        "init",
        help="Scaffold a .codingAgent/ workspace directory with config, hooks, and AGENT.md.",
    )
    init_parser.add_argument(
        "--dir",
        metavar="DIR",
        default=None,
        help="Target directory to initialise (default: cwd).",
    )
    init_parser.add_argument(
        "--force",
        action="store_true",
        default=False,
        help="Overwrite existing files.",
    )

    # TASK-22: `system-prompt` debug subcommand
    sp_parser = subparsers.add_parser(
        "system-prompt",
        help="Print the resolved system prompt for a given working directory and exit.",
    )
    sp_parser.add_argument(
        "--dir",
        metavar="DIR",
        default=None,
        help="Working directory to resolve prompt for (default: cwd).",
    )
    sp_parser.add_argument(
        "--role",
        metavar="ROLE",
        default="operational",
        help="Role name to resolve (default: operational).",
    )

    # Phase 3.7: `session` subcommand — list / show / export session snapshots
    session_parser = subparsers.add_parser(
        "session",
        help="List, show, or export persisted session snapshots (headless /sessions, /timeline, /share).",
    )
    session_sub = session_parser.add_subparsers(dest="session_action")
    session_list = session_sub.add_parser("list", help="List saved sessions (most recent first).")
    session_list.add_argument("--limit", type=int, default=50)
    session_list.add_argument("--json", action="store_true")
    session_show = session_sub.add_parser("show", help="Show a session's message timeline.")
    session_show.add_argument("session_id")
    session_show.add_argument("--json", action="store_true")
    session_export = session_sub.add_parser("export", help="Export a session to markdown.")
    session_export.add_argument("session_id")
    session_export.add_argument("--out", metavar="FILE", default=None)
    session_export.add_argument("--json", action="store_true")
    session_errors = session_sub.add_parser(
        "errors", help="Show redacted recorded errors and durable settlement recovery metadata for a session."
    )
    session_errors.add_argument("session_id")
    session_errors.add_argument("--workdir", metavar="DIR", default=None)
    session_errors.add_argument("--json", action="store_true")

    # Phase 3.7: `status` subcommand — agent/provider/model runtime info
    status_parser = subparsers.add_parser(
        "status",
        help="Print agent/provider/model/runtime status (headless /status).",
    )
    status_parser.add_argument("--workdir", metavar="DIR", default=None)
    status_parser.add_argument("--provider", metavar="NAME", default=None)
    status_parser.add_argument("--model", metavar="MODEL_ID", default=None)
    status_parser.add_argument("--endpoint", metavar="URL", default=None)
    status_parser.add_argument(
        "--permission-mode",
        metavar="MODE",
        default=None,
        choices=["read_only", "workspace_write", "danger", "prompt", "allow"],
    )
    status_parser.add_argument("--trusted", action="store_true", default=None)
    status_parser.add_argument("--untrusted", action="store_false", dest="trusted")
    status_parser.add_argument("--json", action="store_true")

    # Deliverable 3: `setup` subcommand — guided first-run local setup
    setup_parser = subparsers.add_parser(
        "setup",
        help="Guided loopback-first local setup (discover runtime, select model, verify capacity & tools, create sample).",
    )
    setup_parser.add_argument("--provider", metavar="NAME", default=None)
    setup_parser.add_argument("--model", metavar="MODEL_ID", default=None)
    setup_parser.add_argument("--endpoint", metavar="URL", default=None)
    setup_parser.add_argument("--min-context", type=int, default=8192)
    setup_parser.add_argument("--no-save", action="store_true", default=False)
    setup_parser.add_argument(
        "--sample",
        action="store_true",
        default=False,
        help="Create a disposable sample repair workspace after setup succeeds.",
    )
    setup_parser.add_argument(
        "--skip",
        action="store_true",
        default=False,
        help="Dismiss first-run setup without changing your current route.",
    )
    setup_parser.add_argument(
        "--hosted",
        metavar="NAME",
        default=None,
        help="Explicitly inspect a hosted provider (never called during local-only setup).",
    )
    setup_parser.add_argument(
        "--test-hosted",
        action="store_true",
        default=False,
        help="Opt in to testing external connectivity for --hosted when credentials are present.",
    )
    setup_parser.add_argument("--workdir", metavar="DIR", default=None)
    setup_parser.add_argument("--json", action="store_true", default=False)

    # Phase 3.7: `mcp` subcommand — list / status / add MCP servers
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

    mcp_remove = mcp_sub.add_parser("remove", help="Remove a configured MCP server.")
    mcp_remove.add_argument("name")
    mcp_remove.add_argument("--scope", default=None, choices=("user", "workspace"))
    mcp_remove.add_argument("--yes", action="store_true")
    mcp_remove.add_argument("--json", action="store_true")

    # Phase 3.7: `diff` subcommand — working-directory diff since HEAD/snapshot
    diff_parser = subparsers.add_parser(
        "diff",
        help="Show the working-directory diff (headless /diff).",
    )
    diff_parser.add_argument("--workdir", metavar="DIR", default=None)
    diff_parser.add_argument("--json", action="store_true")
    diff_parser.add_argument("--path", metavar="PATH", default=None,
                             help="Restrict the diff to a specific path.")

    # Phase 3.8: `doctor` subcommand — diagnose local model providers & validate tool schemas
    doctor_parser = subparsers.add_parser(
        "doctor",
        help="Diagnose local model providers (llama.cpp, MLX, vLLM), inspect hardware limits, and validate native tool schemas.",
    )
    doctor_parser.add_argument(
        "--provider",
        metavar="NAME",
        default=None,
        help="Specific provider to diagnose (e.g. llama_server, mlx_lm, vllm, or all).",
    )
    doctor_parser.add_argument(
        "--model",
        metavar="MODEL_ID",
        default=None,
        help="Specific model identifier to probe and validate.",
    )
    doctor_parser.add_argument(
        "--endpoint",
        metavar="URL",
        default=None,
        help="Custom server URL override to probe (e.g. http://localhost:8080).",
    )
    doctor_parser.add_argument(
        "--validate-tools",
        action="store_true",
        default=False,
        help="Send a test ping with flat tool schemas to verify server native tool acceptance.",
    )
    doctor_parser.add_argument(
        "--workdir",
        metavar="DIR",
        default=None,
        help="Working directory to inspect.",
    )
    doctor_parser.add_argument(
        "--json",
        action="store_true",
        default=False,
        help="Output diagnostic report as structured JSON.",
    )
    doctor_parser.add_argument("--images", action="store_true", help="Ask the model for the colors of a small picture.")

    # Phase 3.8: `skill` subcommand — list, inspect, and export agent skills
    skill_parser = subparsers.add_parser(
        "skill",
        help="List, inspect, and export packaged agent skills for Agensi, Claude Code, and Cursor.",
    )
    skill_sub = skill_parser.add_subparsers(dest="skill_action")

    skill_list = skill_sub.add_parser("list", help="List all available agent skills.")
    skill_list.add_argument("--json", action="store_true")

    skill_show = skill_sub.add_parser("show", help="Show instructions for a specific skill.")
    skill_show.add_argument("name", help="Name of the skill to inspect.")
    skill_show.add_argument("--json", action="store_true")

    skill_export = skill_sub.add_parser("export", help="Export skill(s) to target agent harness.")
    skill_export.add_argument("name", nargs="?", default=None, help="Name of the skill to export (or omit with --all).")
    skill_export.add_argument("--all", action="store_true", help="Export all available skills.")
    skill_export.add_argument(
        "--target",
        choices=["claude", "cursor", "agensi", "dir"],
        default="agensi",
        help="Target agent harness format (default: agensi).",
    )
    skill_export.add_argument("--out", metavar="DIR", default=None, help="Destination directory (default: current workspace).")
    skill_export.add_argument("--json", action="store_true")

    skill_val = skill_sub.add_parser("validate", help="Validate skill metadata and structure.")
    skill_val.add_argument("name", nargs="?", default=None, help="Name of skill to validate (or omit with --all).")
    skill_val.add_argument("--all", action="store_true", help="Validate all available skills.")
    skill_val.add_argument("--json", action="store_true")

    # TASK-28: `context-report` subcommand — offline prompt & tool-schema token budget report
    ctx_report_parser = subparsers.add_parser(
        "context-report",
        help="Print offline token breakdown for static system prompt, instructions, skills, and tool schemas.",
    )
    ctx_report_parser.add_argument(
        "--tier",
        choices=("nano", "compact-flat", "standard-flat", "frontier-flat"),
        default="compact-flat",
        help="Flat toolset tier to measure (default: compact-flat).",
    )
    ctx_report_parser.add_argument(
        "--workdir",
        metavar="DIR",
        default=None,
        help="Working directory to inspect.",
    )
    ctx_report_parser.add_argument(
        "--json",
        action="store_true",
        default=False,
        help="Output context report as JSON.",
    )
    ctx_report_parser.add_argument(
        "--include-mcp",
        action="store_true",
        default=False,
        help="Include explicitly registered MCP tool schemas in the effective budget.",
    )

    # TASK-28: `bench-diff` subcommand — benchmark-driven regression gate
    bench_diff_parser = subparsers.add_parser(
        "bench-diff",
        help="Compare baseline and candidate evaluation JSONs (exit 0 improved, 1 regressed, 2 noise, 3 error).",
    )
    bench_diff_parser.add_argument("baseline", help="Baseline JSON file or directory.")
    bench_diff_parser.add_argument("candidate", help="Candidate JSON file or directory.")
    bench_diff_parser.add_argument(
        "--threshold",
        type=float,
        default=0.02,
        help="Minimum pass-rate delta for improved/regressed classification (default: 0.02).",
    )
    bench_diff_parser.add_argument(
        "--json",
        action="store_true",
        default=False,
        help="Output diff verdict as JSON.",
    )

    # TASK-35: `local-launch` subcommand — bounded GGUF memory fit & llama-server script generator
    ll_parser = subparsers.add_parser(
        "local-launch",
        help="Inspect a local .gguf file, compute safe n_ctx & KV quant, and generate a llama-server launch script.",
    )
    ll_parser.add_argument("model_path", help="Path to local .gguf model file.")
    ll_parser.add_argument(
        "--script",
        action="store_true",
        default=False,
        help="Print a copy-pasteable POSIX bash launch script.",
    )
    ll_parser.add_argument(
        "--autostart",
        action="store_true",
        default=False,
        help="Start llama-server directly if the model fits available memory.",
    )
    ll_parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1).")
    ll_parser.add_argument("--port", type=int, default=8080, help="Bind port (default: 8080).")
    ll_parser.add_argument(
        "--kv-quant",
        choices=("auto", "f16", "bf16", "q8_0", "q4_0"),
        default="auto",
        help="KV-cache quantization override (default: auto).",
    )
    ll_parser.add_argument(
        "--ctx",
        type=int,
        default=None,
        help="Optional maximum target context window (never exceeds hardware fit).",
    )
    ll_parser.add_argument(
        "--memory-gb",
        type=float,
        default=None,
        help="Override detected unified RAM / VRAM in GiB.",
    )
    ll_parser.add_argument(
        "--system-ram-gb",
        type=float,
        default=None,
        help="Override detected host system RAM in GiB (used for hybrid CPU MoE offload planning).",
    )
    ll_parser.add_argument(
        "--moe-cache-mib",
        type=int,
        default=None,
        help="Override llama.cpp GPU MoE SLRU expert cache size in MiB (PR #29887).",
    )
    ll_parser.add_argument(
        "--moe-cache-cpu-share",
        type=float,
        default=None,
        help="Fraction [0.0-1.0] of MoE cache misses computed on CPU (llama.cpp PR #30966).",
    )
    ll_parser.add_argument(
        "--no-moe-offload",
        action="store_true",
        default=False,
        help="Disable automatic hybrid GPU/CPU MoE offload fallback when full weights exceed VRAM.",
    )
    ll_parser.add_argument("--cache-reuse", type=int, default=256, help="llama-server --cache-reuse value (default: 256).")
    ll_parser.add_argument("--parallel", type=int, default=1, help="llama-server --parallel slot count (default: 1).")
    ll_parser.add_argument("--json", action="store_true", default=False, help="Output fit report and command as JSON.")

    # Workspace hook hash approval management (A5)
    hooks_parser = subparsers.add_parser(
        "hooks",
        help="Inspect, approve, or revoke SHA-256 trust hashes for workspace tool hooks.",
    )
    hooks_parser.add_argument(
        "hooks_action",
        nargs="?",
        default="status",
        choices=["status", "approve", "revoke"],
        help="Action: status (default), approve, or revoke.",
    )
    hooks_parser.add_argument(
        "path",
        nargs="?",
        default=None,
        help="Optional specific hook file path (defaults to all hooks under .codingAgent/).",
    )
    hooks_parser.add_argument("--workdir", metavar="DIR", default=None, help="Working directory (default: cwd).")
    hooks_parser.add_argument("--json", action="store_true", default=False, help="Output as JSON.")

    ci_parser = subparsers.add_parser(
        "ci",
        help="Read a CI test report (Allure results, JUnit XML, a Jenkins build).",
    )
    ci_parser.add_argument(
        "ci_action",
        nargs="?",
        default=None,
        choices=["add", "report", "remove", "test"],
        help="Action: report PATH (a report or a Jenkins build address), add ADDRESS (save a Jenkins server), test, remove.",
    )
    ci_parser.add_argument(
        "path",
        nargs="?",
        default=None,
        help="For report: a folder, junit*.xml file, zip, or Jenkins build address. For add: the Jenkins address.",
    )
    ci_parser.add_argument("--json", action="store_true", default=False, help="Output as JSON.")
    ci_parser.add_argument("--teams", action="store_true", default=False, help="With report and a master build address: show the teams of the master build.")

    # Evaluation harness subcommand (delegates to src.core.evaluation.cli)
    eval_parser = subparsers.add_parser(
        "eval",
        help="Run the scenario evaluation, SWE-bench, comparison, and protocol-check harness.",
        add_help=False,
    )
    eval_parser.add_argument(
        "eval_args",
        nargs=argparse.REMAINDER,
        help="Arguments forwarded to `python -m src.core.evaluation`.",
    )

    # Quality & Security scanner subcommand
    sec_parser = subparsers.add_parser(
        "security",
        help="Run deterministic security scans (secrets, Python AST & polyglot SAST, dependencies, or git diff).",
    )
    sec_parser.add_argument(
        "security_action",
        nargs="?",
        default="all",
        choices=["all", "diff", "secrets", "sast", "deps"],
        help="Scan scope: all (default), diff, secrets, sast, or deps.",
    )
    sec_parser.add_argument(
        "--path",
        metavar="PATH",
        default=".",
        help="Relative file or directory inside the workspace to scan (default: '.').",
    )
    sec_parser.add_argument("--workdir", metavar="DIR", default=None, help="Working directory (default: cwd).")
    sec_parser.add_argument(
        "--include-external",
        action="store_true",
        default=False,
        help="Also run optional sandboxed ruff --select S rules if installed.",
    )
    sec_parser.add_argument(
        "--fail-on",
        choices=["critical", "high", "medium", "low", "none"],
        default="high",
        help="Exit with code 1 when findings meet or exceed this severity (default: high).",
    )
    sec_parser.add_argument("--json", action="store_true", default=False, help="Output structured JSON report.")

    # Phase D: `ticket-loop` subcommand — unattended outer loop over todo tickets
    tl_parser = subparsers.add_parser(
        "ticket-loop",
        help="Unattended driver: run one headless autonomous agent per TODO ticket until done or blocked.",
    )
    tl_parser.add_argument("--workdir", metavar="DIR", default=None,
                           help="Working directory holding .codingAgent/todo.json (default: cwd).")
    tl_parser.add_argument("--goal-file", metavar="FILE", default=None,
                           help="Goal statement file used for a one-shot planning run when no ticket artifact exists yet.")
    tl_parser.add_argument("--approve", metavar="TOOL", nargs="+", default=None,
                           help="Tool names child runs may auto-approve in autonomous mode (forwarded to --autonomous-approve).")
    tl_parser.add_argument("--approve-bash", metavar="COMMAND", nargs="+", action="append", default=None,
                           help="Extra exact shell commands child runs may execute (forwarded to --autonomous-approve-bash). Repeatable.")
    tl_parser.add_argument("--autonomous-permissive", action="store_true", default=False,
                           help="Forward --autonomous-permissive to child runs (unattended auto-approval of every gated tool and shell command).")
    tl_parser.add_argument("--retries", type=int, default=2,
                           help="Max attempts per ticket before it is blocked (default: 2).")
    tl_parser.add_argument("--max-blocks", type=int, default=1,
                           help="Stop the loop once this many tickets are blocked (default: 1).")
    tl_parser.add_argument("--max-tickets", type=int, default=0,
                           help="Cap on total child runs (0 = unlimited).")
    tl_parser.add_argument("--timeout", type=float, default=3600.0,
                           help="Per-run timeout in seconds (default: 3600).")
    tl_parser.add_argument("--provider", metavar="NAME", default=None,
                           help="Provider override forwarded to child runs.")
    tl_parser.add_argument("--model", metavar="MODEL_ID", default=None,
                           help="Model override forwarded to child runs.")
    tl_parser.add_argument("--dry-run", action="store_true",
                           help="Print the planned child command(s) without spawning them.")

    # Global (non-subcommand) flags
    parser.add_argument(
        "--output-format",
        choices=["pretty", "json", "raw", "stream", "stream-json"],
        default="pretty",
        help=(
            "Output format: pretty (default TUI), json (structured JSON per turn), "
            "raw (plain assistant text only), stream (incremental token streaming to stdout), "
            "stream-json (live NDJSON lifecycle events terminated by authoritative result envelope)."
        ),
    )
    parser.add_argument(
        "--output",
        choices=["text", "json", "stream-json"],
        default=None,
        help=(
            "Headless output mode (TASK-36): text (plain assistant text), "
            "json (authoritative result JSON), or stream-json (live NDJSON lifecycle stream)."
        ),
    )
    parser.add_argument(
        "--private",
        action="store_true",
        default=False,
        help=(
            "Ephemeral private session (TASK-36): disables SQLite session, memory, and trace "
            "disk writes while allowing normal workspace edits."
        ),
    )
    parser.add_argument(
        "--parallel",
        action="store_true",
        default=False,
        help=(
            "Run inside a timestamped temporary git worktree (TASK-36) and locally squash-merge "
            "changes on exit (never auto-pushes; prompts [a]bort/[l]eave/[h]elp on conflict)."
        ),
    )
    parser.add_argument(
        "--task",
        metavar="TASK",
        help="Run a single task non-interactively and exit.",
    )
    parser.add_argument("--image", metavar="FILE", action="append", help="Show a png, jpeg or webp to the model with --task (repeatable).")
    parser.add_argument(
        "--workdir",
        metavar="DIR",
        help="Working directory (default: cwd).",
    )
    parser.add_argument(
        "--sandbox-level",
        choices=["off", "workspace", "full"],
        help="Bash sandbox strictness (overrides CODINGAGENT_SANDBOX_LEVEL env var).",
    )
    parser.add_argument(
        "--sandbox-expose",
        metavar="PATH",
        action="append",
        default=None,
        help=(
            "Explicitly expose a host path read-only inside the OS sandbox "
            "(overrides default credential-directory masking; repeatable)."
        ),
    )
    parser.add_argument(
        "--autonomous",
        action="store_true",
        default=False,
        help=(
            "Run in autonomous mode: DANGER and PROMPT-level tools execute without "
            "interactive user approval — but ONLY for tools listed via "
            "--autonomous-approve (or the CODINGAGENT_AUTONOMOUS_APPROVE env var). "
            "Unlisted gated tools are denied, never silently approved. Bash requires "
            "separate exact-command approval via --autonomous-approve-bash. For long "
            "unattended runs, --autonomous-permissive removes the approval "
            "restriction entirely (explicit operator opt-in; safety layers unchanged)."
        ),
    )
    # HS-1: operator override for autonomous approval suppression
    parser.add_argument(
        "--autonomous-approve",
        metavar="TOOL",
        nargs="+",
        default=None,
        help=(
            "Explicit operator override listing canonical tool names that "
            "autonomous mode may auto-approve without prompting; pass '*' to allow "
            "every gated tool except bash. Equivalent to CODINGAGENT_AUTONOMOUS_APPROVE."
        ),
    )
    parser.add_argument(
        "--autonomous-approve-bash",
        metavar="COMMAND",
        nargs="+",
        action="append",
        type=_scoped_bash_command,
        default=None,
        help=(
            "Exact shell commands autonomous mode may execute without a prompt. "
            "Quote each command; no wildcards or prefix matching. Repeatable. "
            "Equivalent to newline-separated CODINGAGENT_AUTONOMOUS_APPROVE_BASH."
        ),
    )
    # TG-8: explicit operator opt-in for long unattended runs
    parser.add_argument(
        "--autonomous-permissive",
        action="store_true",
        default=False,
        help=(
            "Explicit operator opt-in for long unattended runs: in autonomous "
            "mode, auto-approve EVERY gated tool and EVERY shell command at the "
            "approval gates (supersedes --autonomous-approve and the exact-command "
            "list). Command-safety layers (Gate 1/2 analysis, denylist, sandbox, "
            "workspace confinement) and audit recording remain in force. "
            "Equivalent to CODINGAGENT_AUTONOMOUS_PERMISSIVE=1. Default off: "
            "autonomous mode denies gated calls that were not explicitly opted in."
        ),
    )
    # TASK-20: permission-mode flag
    parser.add_argument(
        "--permission-mode",
        metavar="MODE",
        default=None,
        choices=["read_only", "workspace_write", "danger", "prompt", "allow"],
        help=(
            "Active permission mode: read_only, workspace_write, danger, prompt, or allow. "
            "Overrides the default WORKSPACE_WRITE mode."
        ),
    )
    # TASK-09: Tool permission filters (direct port of claw permissions.py)
    parser.add_argument(
        "--allowed-tools",
        metavar="TOOL",
        nargs="+",
        default=None,
        help=(
            "Allowlist: only these tool names are available to the agent. "
            "All other tools are blocked."
        ),
    )
    parser.add_argument(
        "--deny-tool",
        metavar="TOOL",
        nargs="+",
        default=None,
        help="Block specific tool names.",
    )
    parser.add_argument(
        "--deny-prefix",
        metavar="PREFIX",
        nargs="+",
        default=None,
        help="Block any tool whose name starts with PREFIX (case-insensitive).",
    )
    # UX-2: --validate-config — validate workspace config/settings layers without running the agent
    parser.add_argument(
        "--validate-config",
        action="store_true",
        default=False,
        help=(
            "Validate the workspace config.json, config.local.json, settings.json, "
            "and settings.local.json chain and print a summary.  Exits 0 on success, "
            "1 on parse error."
        ),
    )
    # UX-3: --dry-run — show plan + affected files without executing writes or bash
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help=(
            "Preview the plan and affected files without executing any write or "
            "destructive tools.  Read-only tools still run normally."
        ),
    )
    # CP-14: --resume-session — resume from a previous session snapshot
    parser.add_argument(
        "--resume-session",
        metavar="SESSION_ID",
        default=None,
        help=(
            "Resume from a previous session by its session_id or path to session file. "
            "Loads the persisted message history and continues the task."
        ),
    )
    # v2 Phase 2: --thinking flag for thinking mode control
    parser.add_argument(
        "--thinking",
        metavar="MODE",
        default=None,
        choices=["auto", "on", "off"],
        help=(
            "Control thinking/reasoning mode: auto (default, on for reasoning models), "
            "on (always enable), off (disable for small models). "
            "For models like Qwen3 that emit  thinking blocks."
        ),
    )
    # TASK-29: --reasoning / --effort portable reasoning effort level
    parser.add_argument(
        "--reasoning",
        "--effort",
        dest="reasoning",
        metavar="LEVEL",
        default=None,
        choices=["off", "low", "medium", "high", "unset"],
        help="Control portable reasoning effort / thinking token budget (off|low|medium|high|unset).",
    )
    # Phase 3.7: --provider / --model headless overrides (mirror TUI /provider + /model)
    parser.add_argument(
        "--provider",
        metavar="NAME",
        default=None,
        help="Provider to use for --task runs (live model.routing switch before run).",
    )
    parser.add_argument(
        "--model",
        metavar="MODEL_ID",
        default=None,
        help="Model id to use for --task runs (live model.routing switch before run).",
    )
    # Phase 4: explicit, confirmed, one-shot model escalation. Disabled by default.
    parser.add_argument(
        "--escalate-provider",
        metavar="NAME",
        default=None,
        help="Provider for a one-run escalation; requires --escalate-model and --confirm-escalation.",
    )
    parser.add_argument(
        "--escalate-model",
        metavar="MODEL_ID",
        default=None,
        help="Model for a one-run escalation; requires --escalate-provider and --confirm-escalation.",
    )
    parser.add_argument(
        "--confirm-escalation",
        action="store_true",
        default=False,
        help="Explicitly confirm the one-run model escalation requested by --escalate-*.",
    )
    # Phase 3.7: --continue — re-run the most recent task (mirror TUI /continue)
    parser.add_argument(
        "--continue",
        dest="continue_task",
        action="store_true",
        default=False,
        help=(
            "Re-run the most recent user task from the latest saved session. "
            "Overrides --task."
        ),
    )
    parser.add_argument(
        "--debug", action="store_true", default=False, help="Enable debug logging (sets CODINGAGENT_DEBUG=1).",
    )
    parser.add_argument("--last-project", action="store_true", help="Open the TUI in the project of the last time.")
    parser.add_argument("--unfinished", metavar="N", nargs="?", const="", help="List unfinished work, or go on with number N.")
    parser.add_argument(
        "--trusted",
        action="store_true",
        default=None,
        help="Mark the workspace as trusted, enabling plugins and MCP servers.",
    )
    parser.add_argument(
        "--untrusted",
        action="store_false",
        dest="trusted",
        help="Mark the workspace as untrusted, disabling plugins and MCP servers.",
    )
    parser.add_argument(
        "--plugin-dir",
        metavar="DIR",
        default=None,
        help="Directory to load plugins from (requires trusted workspace).",
    )
    # Fail closed on unrecognized flags so typos on security flags (e.g.
    # --untrsted or --permision-mode) never degrade silently.
    args = parser.parse_args(argv)
    escalate_provider = bool(args.escalate_provider)
    escalate_model = bool(args.escalate_model)
    if escalate_provider != escalate_model:
        parser.error("--escalate-provider and --escalate-model must be supplied together")
    if (escalate_provider or escalate_model) and not args.confirm_escalation:
        parser.error("model escalation requires explicit --confirm-escalation")
    if args.image and not args.task:
        parser.error("--image needs --task")
    if (escalate_provider or escalate_model) and (args.provider or args.model):
        parser.error("model escalation cannot be combined with --provider/--model")
    return args

_parse_args = parse_args
