"""Textual Rich markup rendering for `codingagent doctor` / `/doctor` diagnostics.

Lives under ``tui/tui_src/ui/`` so CLI backend modules (``src/cli/doctor_cmd.py``)
remain pure structured-data / ANSI-CLI modules with zero Textual markup coupling.
"""

from __future__ import annotations

from typing import Any, Dict

from rich.markup import escape as _escape


def _e(value: Any) -> str:
    return _escape(str(value))


def format_doctor_tui_markup(diag: Dict[str, Any]) -> str:
    """Format diagnosis payload into Textual-compatible markup for TUI display."""
    sys_d = diag.get("system") or {}
    hw = diag.get("hardware") or {}
    sb = diag.get("sandbox") or {}
    provs = diag.get("providers") or []
    recs = diag.get("recommendations") or []
    status = str(diag.get("status", "unknown"))

    status_color = "green" if status == "healthy" else ("yellow" if status in ("warning", "offline") else "red")

    lines = [
        f"[bold cyan]CodingAgent Doctor — Diagnostic Health Audit[/] ([{status_color}]{_e(status.upper())}[/])",
        f"[dim]Version {_e(sys_d.get('version', '—'))} | Python {_e(sys_d.get('python', '—'))} | {_e(sys_d.get('os', '—'))} ({_e(hw.get('machine', '—'))})[/]",
        "",
    ]
    route = diag.get("effective_route") or {}
    if isinstance(route, dict) and route:
        r_prov = route.get("provider") or {}
        r_model = route.get("model") or {}
        r_ep = route.get("endpoint") or {}
        r_dest = route.get("destination") or {}
        r_cred = route.get("credential") or {}
        r_perm = route.get("permission_mode") or {}
        r_ctx = route.get("requested_context") or {}
        lines.append("[bold]Active Route[/]")
        lines.append(
            f"  • Route:       [bold]{_e(r_prov.get('value') or '(none)')}[/] ({_e(r_prov.get('source', 'none'))}) / "
            f"[cyan]{_e(r_model.get('value') or '(default)')}[/] ({_e(r_model.get('source', 'none'))})"
        )
        ep_val = _e(r_ep.get("value") or "(none)")
        lines.append(
            f"  • Destination: {_e(r_dest.get('value', 'unknown'))} @ {ep_val} ({_e(r_ep.get('source', 'none'))})"
        )
        ctx_text = f"requested {_e(r_ctx.get('value') or '—')} ({_e(r_ctx.get('source', 'unknown'))})"
        if route.get("served_context"):
            ctx_text += f", served {_e(route['served_context'])}"
        lines.append(f"  • Context:     {ctx_text}")
        lines.append(
            f"  • Security:    credential {_e(r_cred.get('value', 'unknown'))} ({_e(r_cred.get('source', 'none'))}) | "
            f"permission {_e(r_perm.get('value', 'workspace_write'))} ({_e(r_perm.get('source', 'default'))}) | "
            f"workspace {'trusted' if route.get('trusted') else 'untrusted'}"
        )
        if route.get("error"):
            lines.append(f"  • [red]Config Err:  {_e(route['error'])}[/]")
        for ig in route.get("ignored") or []:
            lines.append(
                f"  • [yellow]Ignored:[/]     {_e(ig.get('key'))} from {_e(ig.get('source'))} ({_e(ig.get('reason'))})"
            )
        lines.append("")

    lines.append("[bold]Hardware & Memory Capacity[/]")
    mem_str = f"RAM: {hw.get('ram_gb', 0)} GB"
    if hw.get("vram_gb", 0) > 0:
        mem_str += f" | VRAM: {hw.get('vram_gb')} GB"
    lines.append(f"  • Hardware:    {mem_str} | {hw.get('cpu_cores', 0)} cores ({hw.get('cpu_threads', 0)} threads)")
    rec_ctx = hw.get("recommended_context") or {}
    lines.append(
        f"  • Context Cap: Compact 9–14B: [green]{rec_ctx.get('compact_9b_14b', 0):,} tokens[/] | "
        f"Standard: {rec_ctx.get('standard_15b_70b', 0):,} tokens"
    )
    autotune_rec = (diag.get("local_autotune") or {}).get("recommended") or {}
    if autotune_rec:
        lines.append(
            f"  • Auto-Tune:   Headroom: {autotune_rec.get('headroom_gb', 0)} GB | "
            f"n_ctx: [green]{autotune_rec.get('recommended_n_ctx', 0):,}[/] | "
            f"KV: {_e(autotune_rec.get('kv_cache_quant', 'q8_0'))} | "
            f"Toolset: [bold]{_e(autotune_rec.get('recommended_toolset', 'compact-flat'))}[/]"
        )

    lines.append("")
    lines.append("[bold]Execution Sandbox Security[/]")
    sb_badge = (
        "[green]✓ Enforced[/]"
        if sb.get("enforced")
        else ("[green]✓ Available[/]" if sb.get("available") else "[yellow]! Unenforced[/]")
    )
    lines.append(f"  • Strictness:  Level '{_e(sb.get('level', 'none'))}' ({sb_badge})")
    lines.append(f"  • Workdir:     {_e(sys_d.get('workdir', '—'))} (Git: {_e(sys_d.get('git_branch') or 'none')})")

    lines.append("")
    lines.append("[bold]Model Providers & Flat Toolsets[/]")
    for p in provs:
        p_name = str(p.get("provider", "unknown"))
        p_stat = str(p.get("status", "unknown"))
        if p_stat == "healthy":
            stag = "[green][ONLINE][/]"
        elif p_stat == "configured":
            stag = "[green][CONFIGURED][/]"
        elif p_stat == "no_credentials":
            stag = "[yellow][NO CREDENTIALS][/]"
        elif p_stat == "warning":
            stag = "[yellow][WARNING][/]"
        elif p_stat == "offline":
            stag = "[yellow][OFFLINE][/]"
        else:
            stag = "[red][ERROR][/]"
        endpoint = f" @ {_e(p.get('endpoint'))}" if p.get("endpoint") else ""
        lat = f" ({p.get('latency_ms')} ms)" if p.get("latency_ms") is not None else ""
        lines.append(f"  • [bold]{_e(p_name.upper())}[/] {stag}{endpoint}{lat}")
        if p.get("target_model"):
            pol = p.get("policy") or {}
            lines.append(f"    - Target Model:   [cyan]{_e(p['target_model'])}[/]")
            lines.append(
                f"    - Runtime Policy: Tier: [bold]{_e(pol.get('tier', '—'))}[/] | "
                f"Toolset: [bold]{_e(pol.get('toolset', '—'))}[/] ({pol.get('tool_limit', 0)} tools)"
            )
            lines.append(
                f"    - Execution Mode: Verify: '{_e(pol.get('verification_mode', '—'))}' | "
                f"Parallel Reads: {pol.get('parallel_reads', 1)} waves"
            )
            t_val = p.get("tool_validation") or {}
            if t_val.get("schemas_valid"):
                lines.append(f"    - Flat Schemas:   [green]✓ All {t_val.get('schemas_count', 0)} schemas valid[/]")
            elif t_val.get("schema_errors"):
                lines.append(f"    - Flat Schemas:   [red]✗ Schema errors: {_e(t_val.get('schema_errors'))}[/]")
            tb = t_val.get("budget") or {}
            if tb:
                badge = "[green]✓ Within budget[/]" if tb.get("within_budget") else "[red]✗ Over budget[/]"
                lines.append(
                    f"    - Tool Budget:    {badge} "
                    f"({tb.get('schemas_count', t_val.get('schemas_count', 0))}/"
                    f"{tb.get('max_tools', 0)} tools, "
                    f"{tb.get('estimated_schema_tokens', 0)}/{tb.get('max_schema_tokens', 0)} tok)"
                )
        if p.get("error"):
            lines.append(f"    - Probe Note:     [dim]{_e(p['error'])}[/]")

    if recs:
        lines.append("")
        lines.append("[bold]Actionable Recommendations[/]")
        for r in sorted(set(str(x) for x in recs)):
            lines.append(f"  [yellow]→[/] {_e(r)}")
    else:
        lines.append("")
        lines.append("[green]✓ All configured providers and tool schemas are ready.[/]")

    return "\n".join(lines)
