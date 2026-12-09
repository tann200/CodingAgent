"""CLI handler for ``codingagent local-launch <model.gguf>`` (TASK-35).

Inspects a local ``.gguf`` file using the pure-stdlib bounded GGUF reader,
computes hardware-safe ``--ctx-size`` and KV-cache quantization flags for
``llama-server``, and either prints a copy-pasteable launch script (default /
``--script``) or optionally starts ``llama-server`` when ``--autostart`` is
explicitly requested.
"""

from __future__ import annotations

import json
import platform
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.core.inference.gguf_header import (
    GgufHeaderError,
    GgufHeaderInfo,
    GgufMemoryFit,
    estimate_gguf_memory_fit,
    read_gguf_header,
)
from src.core.inference.hardware_capability_profile import detect_hardware
from src.core.inference.moe_offload_planner import (
    MoeOffloadPlan,
    plan_hybrid_moe_offload,
)


def build_llama_server_command(
    gguf_path: str | Path,
    fit: GgufMemoryFit,
    *,
    host: str = "127.0.0.1",
    port: int = 8080,
    cache_reuse: int = 256,
    parallel: int = 1,
    moe_plan: Optional[MoeOffloadPlan] = None,
) -> List[str]:
    """Build a safe ``llama-server`` argv list for *gguf_path* and *fit*."""
    cmd: List[str] = [
        "llama-server",
        "-m",
        str(Path(gguf_path)),
        "--host",
        str(host),
        "--port",
        str(int(port)),
        "--ctx-size",
        str(max(4096, int(fit.recommended_n_ctx))),
        "--jinja",
        "--cache-reuse",
        str(max(0, int(cache_reuse))),
        "-fa",
        "on",
        "--parallel",
        str(max(1, int(parallel))),
    ]
    q = (fit.kv_quant or "f16").strip().lower()
    if q in ("q8_0", "q4_0"):
        cmd.extend(["-ctk", q, "-ctv", q])
    if moe_plan is not None and moe_plan.enabled and moe_plan.fits:
        cmd.extend(["-ngl", "99", "-fit", "off", "-ncmoe", str(moe_plan.ncmoe)])
        if moe_plan.moe_cache_mib > 0:
            cmd.extend([
                "--moe-cache-mib",
                str(moe_plan.moe_cache_mib),
                "--moe-cache-cpu-share",
                f"{moe_plan.moe_cache_cpu_share:.2f}",
            ])
        cmd.extend([
            "-b",
            str(moe_plan.batch_size),
            "-ub",
            str(moe_plan.ubatch_size),
            "--load-mode",
            moe_plan.load_mode,
            "--lazy-mode",
            moe_plan.lazy_mode,
        ])
        if moe_plan.cache_ram_mib is not None:
            cmd.extend(["--cache-ram", str(moe_plan.cache_ram_mib)])
        if moe_plan.tensor_overrides:
            cmd.extend(["-ot", ",".join(moe_plan.tensor_overrides)])
    return cmd


def format_launch_script(
    cmd: List[str],
    info: GgufHeaderInfo,
    fit: GgufMemoryFit,
) -> str:
    """Format a copy-pasteable POSIX shell script with ``shlex.quote`` safety."""
    grouped: List[str] = []
    i = 0
    while i < len(cmd):
        tok = cmd[i]
        if i > 0 and tok.startswith("-") and i + 1 < len(cmd) and not cmd[i + 1].startswith("-"):
            grouped.append(f"{shlex.quote(tok)} {shlex.quote(cmd[i + 1])}")
            i += 2
        else:
            grouped.append(shlex.quote(tok))
            i += 1
    def _safe_comment(text: Any) -> str:
        return re.sub(r"[\r\n\x00-\x1f\x7f]+", " ", str(text or "")).strip()

    quoted = " \\\n  ".join(grouped)
    lines = [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        f"# Model: {_safe_comment(info.model_name)} (arch={_safe_comment(info.architecture)}, weights={fit.weight_gb:.2f} GiB)",
        f"# Fit: {_safe_comment(fit.reason)}",
        f"exec {quoted}",
    ]
    return "\n".join(lines) + "\n"


def build_local_launch_plan(
    gguf_path: str | Path,
    *,
    memory_gb: Optional[float] = None,
    system_ram_gb: Optional[float] = None,
    os_name: Optional[str] = None,
    kv_quant: str = "auto",
    target_n_ctx: Optional[int] = None,
    host: str = "127.0.0.1",
    port: int = 8080,
    cache_reuse: int = 256,
    parallel: int = 1,
    moe_cache_mib: Optional[int] = None,
    moe_cache_cpu_share: Optional[float] = None,
    allow_moe_offload: bool = True,
) -> Dict[str, Any]:
    """Inspect *gguf_path* and return structured fit metadata, argv, and script."""
    info = read_gguf_header(gguf_path)
    hw = detect_hardware()
    eff_os = os_name or str(getattr(hw, "os", platform.system().lower()))
    ram_gb = float(system_ram_gb) if (system_ram_gb is not None and system_ram_gb > 0) else float(getattr(hw, "ram_gb", 0.0) or 0.0)
    if memory_gb is not None and memory_gb > 0:
        eff_mem = float(memory_gb)
    else:
        vram_gb = float(getattr(hw, "vram_gb", 0.0) or 0.0)
        eff_mem = max(vram_gb, ram_gb if eff_os.lower() == "darwin" else 0.0)
        if eff_mem <= 0:
            eff_mem = ram_gb

    fit = estimate_gguf_memory_fit(
        info,
        total_memory_gb=eff_mem,
        os_name=eff_os,
        kv_quant=kv_quant,
        target_n_ctx=target_n_ctx,
    )
    moe_plan: Optional[MoeOffloadPlan] = None
    if allow_moe_offload and info.is_moe and (not fit.fits or moe_cache_mib is not None):
        candidate = plan_hybrid_moe_offload(
            info,
            vram_gb=eff_mem,
            system_ram_gb=ram_gb,
            os_name=eff_os,
            kv_quant=kv_quant,
            target_n_ctx=target_n_ctx,
            moe_cache_mib=moe_cache_mib,
            moe_cache_cpu_share=moe_cache_cpu_share,
        )
        if candidate.enabled:
            moe_plan = candidate
            fit = candidate.to_memory_fit(info)

    cmd = build_llama_server_command(
        gguf_path,
        fit,
        host=host,
        port=port,
        cache_reuse=cache_reuse,
        parallel=parallel,
        moe_plan=moe_plan,
    )
    script = format_launch_script(cmd, info, fit)
    return {
        "model_path": str(Path(gguf_path)),
        "model_name": info.model_name,
        "architecture": info.architecture,
        "version": info.version,
        "block_count": info.block_count,
        "attention_kv_layers": info.attention_kv_layers,
        "head_count_kv": info.head_count_kv,
        "expert_count": info.expert_count,
        "expert_used_count": info.expert_used_count,
        "is_moe": info.is_moe,
        "split_count": info.split_count,
        "has_per_layer_token_embd": info.has_per_layer_token_embd,
        "model_max_ctx": info.context_length,
        "fits": fit.fits,
        "available_memory_gb": fit.available_memory_gb,
        "system_ram_gb": round(ram_gb, 2),
        "os_reserve_gb": fit.os_reserve_gb,
        "weight_gb": fit.weight_gb,
        "compute_buffer_gb": fit.compute_buffer_gb,
        "kv_budget_gb": fit.kv_budget_gb,
        "kv_quant": fit.kv_quant,
        "kv_mb_per_1k_tokens": fit.kv_mb_per_1k_tokens,
        "recommended_n_ctx": fit.recommended_n_ctx,
        "hybrid_moe": (
            {
                "enabled": moe_plan.enabled,
                "ncmoe": moe_plan.ncmoe,
                "gpu_moe_layers": moe_plan.gpu_moe_layers,
                "moe_cache_mib": moe_plan.moe_cache_mib,
                "moe_cache_cpu_share": moe_plan.moe_cache_cpu_share,
                "estimated_vram_gb": moe_plan.estimated_vram_gb,
                "cpu_moe_weight_gb": moe_plan.cpu_moe_weight_gb,
                "required_system_ram_gb": moe_plan.required_system_ram_gb,
                "tensor_overrides": list(moe_plan.tensor_overrides),
            }
            if moe_plan is not None
            else None
        ),
        "warnings": list(moe_plan.warnings) if moe_plan is not None else [],
        "reason": fit.reason,
        "command": cmd,
        "command_line": " ".join(shlex.quote(arg) for arg in cmd),
        "script": script,
    }


def run_local_launch(args: Any) -> int:
    """Execute ``codingagent local-launch <model.gguf>``."""
    model_path = getattr(args, "model_path", None)
    if not model_path:
        print("local-launch: missing <model.gguf> path", file=sys.stderr)
        return 2

    try:
        plan = build_local_launch_plan(
            model_path,
            memory_gb=getattr(args, "memory_gb", None),
            system_ram_gb=getattr(args, "system_ram_gb", None),
            kv_quant=getattr(args, "kv_quant", "auto") or "auto",
            target_n_ctx=getattr(args, "ctx", None),
            host=getattr(args, "host", "127.0.0.1") or "127.0.0.1",
            port=int(getattr(args, "port", 8080) or 8080),
            cache_reuse=int(getattr(args, "cache_reuse", 256) or 256),
            parallel=int(getattr(args, "parallel", 1) or 1),
            moe_cache_mib=getattr(args, "moe_cache_mib", None),
            moe_cache_cpu_share=getattr(args, "moe_cache_cpu_share", None),
            allow_moe_offload=not bool(getattr(args, "no_moe_offload", False)),
        )
    except GgufHeaderError as exc:
        print(f"local-launch: invalid or unsafe GGUF file: {exc}", file=sys.stderr)
        return 2

    as_json = bool(getattr(args, "json", False))
    as_script = bool(getattr(args, "script", False))
    autostart = bool(getattr(args, "autostart", False))

    if as_json:
        print(json.dumps(plan, indent=2))
        return 0 if plan["fits"] else 1

    if as_script and not autostart:
        print(plan["script"], end="")
        return 0 if plan["fits"] else 1

    if autostart:
        if not plan["fits"]:
            print(
                f"local-launch: refusing to autostart OOM configuration: {plan['reason']}",
                file=sys.stderr,
            )
            return 1
        binary = shutil.which("llama-server")
        if not binary:
            print(
                "local-launch: 'llama-server' not found in PATH. Install llama.cpp or run with --script.",
                file=sys.stderr,
            )
            return 1
        cmd = [binary] + plan["command"][1:]
        print(f"Starting llama-server: {plan['command_line']}")
        proc = subprocess.Popen(cmd)
        print(f"llama-server started (pid={proc.pid}) on http://{getattr(args, 'host', '127.0.0.1')}:{getattr(args, 'port', 8080)}")
        return 0

    print(f"Model:        {plan['model_name']} ({plan['architecture']}, GGUF v{plan['version']})")
    print(f"Weights:      {plan['weight_gb']:.2f} GiB  |  KV layers: {plan['attention_kv_layers']}/{plan['block_count']}")
    print(f"Memory fit:   {'OK' if plan['fits'] else 'DOES NOT FIT'} — {plan['reason']}")
    print(f"KV cache:     {plan['kv_quant']} ({plan['kv_mb_per_1k_tokens']:.2f} MiB / 1K tokens, budget {plan['kv_budget_gb']:.2f} GiB)")
    print(f"Recommended:  --ctx-size {plan['recommended_n_ctx']}")
    if plan.get("hybrid_moe"):
        hm = plan["hybrid_moe"]
        print(
            f"Hybrid MoE:   -ncmoe {hm['ncmoe']} | --moe-cache-mib {hm['moe_cache_mib']} "
            f"| --moe-cache-cpu-share {hm['moe_cache_cpu_share']:.2f} "
            f"| est. VRAM {hm['estimated_vram_gb']:.2f} GiB + CPU {hm['cpu_moe_weight_gb']:.2f} GiB"
        )
    for warn in plan.get("warnings") or []:
        print(f"Warning:      {warn}")
    print("")
    print("Launch command:")
    print(f"  {plan['command_line']}")
    return 0 if plan["fits"] else 1


__all__ = [
    "build_llama_server_command",
    "build_local_launch_plan",
    "format_launch_script",
    "run_local_launch",
]
