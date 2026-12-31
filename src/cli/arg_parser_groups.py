"""Self-contained subcommand parser groups of `codingagent`, split out of
`arg_parser.py` when Q7 grew it past its ratchet ceiling (the module-size
rule: ceilings are lowered by splitting, never raised).

Each function adds one subcommand group to the shared subparsers; the
definitions are exactly the ones that lived in `arg_parser.py` before the
split, so the command lines do not change.
"""

from __future__ import annotations

import argparse


def add_local_launch(subparsers: argparse._SubParsersAction) -> None:
    """TASK-35: `local-launch` — bounded GGUF memory fit & llama-server script generator."""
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


def add_hooks(subparsers: argparse._SubParsersAction) -> None:
    """A5: `hooks` — workspace hook hash approval management."""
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


def add_ticket_loop(subparsers: argparse._SubParsersAction) -> None:
    """Phase D: `ticket-loop` — the unattended outer loop over todo tickets."""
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


__all__ = ["add_hooks", "add_local_launch", "add_ticket_loop"]
