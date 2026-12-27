"""ANSI terminal renderer for ``codingagent doctor`` CLI output.

Extracted from ``src/cli/doctor_cmd.py`` to separate presentation from
provider probing and hardware diagnostics.
"""

from __future__ import annotations

from typing import Any, Dict

from src.cli.terminal_output import colors

_C = colors()
_C_RESET = _C["reset"]
_C_BOLD = _C["bold"]
_C_DIM = _C["dim"]
_C_GREEN = _C["green"]
_C_YELLOW = _C["yellow"]
_C_RED = _C["red"]
_C_CYAN = _C["cyan"]


def print_doctor_report(payload: Dict[str, Any]) -> None:
    """Print the human-readable ANSI diagnostic report for ``codingagent doctor``."""
    sys_diag = payload["system"]
    hw_diag = payload["hardware"]
    sb_diag = payload["sandbox"]
    provider_results = payload["providers"]
    all_recommendations = payload["recommendations"]

    print(f"\n{_C_BOLD}{_C_CYAN}CodingAgent Doctor — Local Model & Capability Health Audit{_C_RESET}")
    print(f"{_C_DIM}Version {sys_diag['version']} | Python {sys_diag['python']} | {sys_diag['os']} ({hw_diag['machine']}){_C_RESET}\n")

    route = payload.get("effective_route") or {}
    if isinstance(route, dict) and route:
        r_prov = route.get("provider") or {}
        r_model = route.get("model") or {}
        r_ep = route.get("endpoint") or {}
        r_dest = route.get("destination") or {}
        r_cred = route.get("credential") or {}
        r_perm = route.get("permission_mode") or {}
        r_ctx = route.get("requested_context") or {}
        print(f"{_C_BOLD}[0] Active Configuration & Route{_C_RESET}")
        print(
            f"  • Route:        {r_prov.get('value') or '(none)'} ({r_prov.get('source', 'none')}) / "
            f"{r_model.get('value') or '(default)'} ({r_model.get('source', 'none')})"
        )
        print(
            f"  • Destination:  {r_dest.get('value', 'unknown')} @ {r_ep.get('value') or '(none)'} "
            f"({r_ep.get('source', 'none')})"
        )
        ctx_desc = f"requested {r_ctx.get('value') or '—'} ({r_ctx.get('source', 'unknown')})"
        if route.get("served_context"):
            ctx_desc += f", served {route['served_context']}"
        print(f"  • Context:      {ctx_desc}")
        print(
            f"  • Security:     credential {r_cred.get('value', 'unknown')} ({r_cred.get('source', 'none')}) | "
            f"permission {r_perm.get('value', 'workspace_write')} ({r_perm.get('source', 'default')}) | "
            f"workspace {'trusted' if route.get('trusted') else 'untrusted'}"
        )
        if route.get("error"):
            print(f"  • Config Err:   {_C_RED}{route['error']}{_C_RESET}")
        for ig in route.get("ignored") or []:
            print(
                f"  • Ignored:      {_C_YELLOW}{ig.get('key')}{_C_RESET} from {ig.get('source')} ({ig.get('reason')})"
            )
        print()

    # Section 1: Hardware & Context Capacity
    print(f"{_C_BOLD}[1] System Hardware & Memory Capacity{_C_RESET}")
    mem_info = f"RAM: {hw_diag['ram_gb']} GB"
    if hw_diag["vram_gb"] > 0:
        mem_info += f" | VRAM: {hw_diag['vram_gb']} GB"
    print(f"  • Hardware:     {mem_info} | {hw_diag['cpu_cores']} cores ({hw_diag['cpu_threads']} threads)")
    rec = hw_diag["recommended_context"]
    print(f"  • Context Cap:  Compact 9–14B: {_C_GREEN}{rec['compact_9b_14b']:,} tokens{_C_RESET} | Standard 15–70B: {rec['standard_15b_70b']:,} tokens")
    autotune = payload.get("local_autotune") or {}
    autotune_rec = autotune.get("recommended") or {}
    if autotune_rec:
        sel = autotune.get("selected")
        sel_label = f"{sel['provider']} @ {sel['endpoint']}" if isinstance(sel, dict) else "none online (hardware profile)"
        print(
            f"  • Auto-Tune:    Engine: {sel_label} | Headroom: {autotune_rec.get('headroom_gb', 0)} GB | "
            f"n_ctx: {_C_GREEN}{autotune_rec.get('recommended_n_ctx', 0):,}{_C_RESET} | "
            f"KV: {autotune_rec.get('kv_cache_quant', 'q8_0')} | "
            f"Toolset: {_C_BOLD}{autotune_rec.get('recommended_toolset', 'compact-flat')}{_C_RESET}"
        )

    # Section 2: Sandbox Security
    print(f"\n{_C_BOLD}[2] Execution Sandbox Security{_C_RESET}")
    sb_badge = f"{_C_GREEN}✓ Enforced{_C_RESET}" if sb_diag["enforced"] else (
        f"{_C_GREEN}✓ Available{_C_RESET}" if sb_diag["available"] else f"{_C_YELLOW}! Unenforced{_C_RESET}"
    )
    print(f"  • Strictness:   Level: '{sb_diag['level']}' ({sb_badge})")
    print(f"  • Workdir:      {sys_diag['workdir']} (Git: {sys_diag['git_branch'] or 'none'})")

    # Section 3: Model Providers & Flat Toolsets
    print(f"\n{_C_BOLD}[3] Model Providers & 2026 Flat Toolsets{_C_RESET}")
    for p in provider_results:
        p_name = p.get("provider", "unknown")
        p_stat = p.get("status", "unknown")

        if p_stat == "healthy":
            status_tag = f"{_C_GREEN}[ONLINE]{_C_RESET}"
        elif p_stat == "configured":
            status_tag = f"{_C_GREEN}[CONFIGURED]{_C_RESET}"
        elif p_stat == "no_credentials":
            status_tag = f"{_C_YELLOW}[NO CREDENTIALS]{_C_RESET}"
        elif p_stat == "warning":
            status_tag = f"{_C_YELLOW}[WARNING]{_C_RESET}"
        elif p_stat == "offline":
            status_tag = f"{_C_YELLOW}[OFFLINE]{_C_RESET}"
        else:
            status_tag = f"{_C_RED}[ERROR]{_C_RESET}"

        endpoint_str = f" @ {p.get('endpoint')}" if p.get("endpoint") else ""
        lat_str = f" ({p.get('latency_ms')} ms)" if p.get("latency_ms") is not None else ""
        print(f"  • {_C_BOLD}{p_name.upper()}{_C_RESET} {status_tag}{endpoint_str}{lat_str}")

        if p.get("target_model"):
            pol = p.get("policy") or {}
            tier = pol.get("tier", "unknown")
            toolset = pol.get("toolset", "unknown")
            t_count = pol.get("tool_limit", 0)
            verify_m = pol.get("verification_mode", "targeted")
            p_reads = pol.get("parallel_reads", 2)
            ctx = pol.get("context_window", 32768)

            print(f"    - Target Model:    {_C_CYAN}{p['target_model']}{_C_RESET}")
            print(f"    - Runtime Policy:  Tier: {_C_BOLD}{tier}{_C_RESET} | Flat Toolset: {_C_BOLD}{toolset}{_C_RESET} ({t_count} tools)")
            print(f"    - Execution Guard: Verify Mode: '{verify_m}' (SHA-256 deduplicated) | Parallel Reads: {p_reads} waves")
            served = f" (server: {pol['served_context']:,})" if pol.get("served_context") else ""
            print(f"    - Context Budget:  {ctx:,} tokens{served} | Thinking: {'Enabled' if pol.get('thinking_enabled') else 'Standard'}")

            t_val = p.get("tool_validation") or {}
            if t_val.get("schemas_valid"):
                tool_badge = f"{_C_GREEN}✓ All {t_val.get('schemas_count', 0)} tool schemas valid{_C_RESET}"
            else:
                tool_badge = f"{_C_RED}✗ Schema errors: {t_val.get('schema_errors')}{_C_RESET}"
            print(f"    - Schema Surface:  {tool_badge}")

            if t_val.get("server_acceptance_tested"):
                if t_val.get("server_acceptance_ok"):
                    print(f"    - Tool Probe:      {_C_GREEN}✓ Server accepted native tool schema ping{_C_RESET}")
                else:
                    print(f"    - Tool Probe:      {_C_RED}✗ Server rejected tools: {t_val.get('server_acceptance_error')}{_C_RESET}")

        if p.get("error"):
            print(f"    - Probe Note:      {_C_DIM}{p['error']}{_C_RESET}")

    # Section 4: Recommendations
    if all_recommendations:
        print(f"\n{_C_BOLD}[4] Actionable Recommendations{_C_RESET}")
        for rec_item in set(all_recommendations):
            print(f"  {_C_YELLOW}→{_C_RESET} {rec_item}")
    else:
        print(f"\n{_C_BOLD}[4] System Verdict{_C_RESET}")
        print(f"  {_C_GREEN}✓ All configured providers and tool schemas are ready for local coding agent tasks.{_C_RESET}")

    print()
