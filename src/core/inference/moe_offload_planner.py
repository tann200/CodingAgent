"""Hybrid GPU/CPU MoE offload & mainline llama.cpp expert-cache planner.

Computes safe hybrid VRAM + system-RAM launch plans for Mixture-of-Experts
GGUF models (e.g. Qwen4-35B-A3B, DeepSeek, Mixtral) that exceed discrete GPU
VRAM when fully loaded, using mainline ``llama.cpp`` flags:

- ``-ncmoe <N>``: offload routed MoE experts for ``N`` layers to host RAM
- ``--moe-cache-mib <M>`` (PR #29887): GPU SLRU cache for hot routed experts
- ``--moe-cache-cpu-share <F>`` (PR #30966): fraction of cache misses computed
  directly on CPU instead of saturating PCIe
- ``--load-mode mmap --lazy-mode on`` + ``-ot per_layer_token_embd=CPU,...``:
  on-demand paging for large N-gram / PLE lookup tables and embeddings
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from src.core.inference.gguf_header import (
    GgufHeaderError,
    GgufHeaderInfo,
    GgufMemoryFit,
    _KV_QUANT_BYTES,
    _snap_context_length,
)


@dataclass(frozen=True)
class MoeOffloadPlan:
    """Hardware-bounded hybrid GPU/CPU MoE offload plan for ``llama-server``."""

    enabled: bool
    fits: bool
    vram_gb: float
    system_ram_gb: float
    vram_reserve_gb: float
    estimated_vram_gb: float
    gpu_dense_weight_gb: float
    gpu_moe_layers: int
    ncmoe: int
    cpu_moe_weight_gb: float
    required_system_ram_gb: float
    moe_cache_mib: int
    moe_cache_cpu_share: float
    kv_quant: str
    kv_budget_gb: float
    kv_bytes_per_token: float
    kv_mb_per_1k_tokens: float
    recommended_n_ctx: int
    load_mode: str = "mmap"
    lazy_mode: str = "on"
    cache_ram_mib: Optional[int] = None
    batch_size: int = 2048
    ubatch_size: int = 1024
    tensor_overrides: Tuple[str, ...] = ()
    warnings: Tuple[str, ...] = field(default_factory=tuple)
    reason: str = ""

    def to_memory_fit(self, info: GgufHeaderInfo) -> GgufMemoryFit:
        """Project into a standard :class:`GgufMemoryFit` summary."""
        model_max_ctx = info.context_length if info.context_length > 0 else 32768
        compute_buf = round(max(0.4, min(1.2, self.gpu_dense_weight_gb * 0.22 + 0.25)), 2)
        return GgufMemoryFit(
            fits=self.fits,
            available_memory_gb=round(self.vram_gb, 2),
            os_reserve_gb=round(self.vram_reserve_gb, 2),
            weight_gb=round(info.weight_gb, 3),
            compute_buffer_gb=compute_buf,
            kv_budget_gb=round(self.kv_budget_gb, 3),
            kv_quant=self.kv_quant,
            kv_bytes_per_token=round(self.kv_bytes_per_token, 2),
            kv_mb_per_1k_tokens=round(self.kv_mb_per_1k_tokens, 3),
            model_max_ctx=model_max_ctx,
            recommended_n_ctx=self.recommended_n_ctx,
            attention_kv_layers=info.attention_kv_layers,
            block_count=info.block_count,
            reason=self.reason,
        )


def _vram_reserve(vram_gb: float, os_name: str) -> float:
    os_low = (os_name or "").lower()
    if os_low == "darwin":
        return round(max(4.0, vram_gb * 0.25), 2) if vram_gb > 0 else 4.0
    if os_low.startswith("win"):
        # Stay strictly below Windows WDDM spill threshold (~0.64-1.5 GiB reserve)
        return round(max(0.6, min(1.5, vram_gb * 0.08)), 2) if vram_gb > 0 else 0.75
    return round(max(0.5, min(1.5, vram_gb * 0.07)), 2) if vram_gb > 0 else 0.5


def _default_cpu_share(vram_gb: float) -> float:
    if vram_gb <= 10.5:
        return 0.90
    if vram_gb <= 16.5:
        return 0.75
    return 0.50


def plan_hybrid_moe_offload(
    info: GgufHeaderInfo,
    *,
    vram_gb: float,
    system_ram_gb: float,
    os_name: str = "linux",
    kv_quant: str = "auto",
    target_n_ctx: Optional[int] = None,
    moe_cache_mib: Optional[int] = None,
    moe_cache_cpu_share: Optional[float] = None,
) -> MoeOffloadPlan:
    """Compute a hardware-bounded hybrid GPU/CPU MoE offload plan for *info*."""
    vram = max(0.0, float(vram_gb or 0.0))
    sys_ram = max(0.0, float(system_ram_gb or 0.0))
    os_low = (os_name or "").lower()
    reserve = _vram_reserve(vram, os_name)
    warnings: List[str] = []

    if not info.is_moe or info.block_count <= 0:
        return MoeOffloadPlan(
            enabled=False,
            fits=False,
            vram_gb=vram,
            system_ram_gb=sys_ram,
            vram_reserve_gb=reserve,
            estimated_vram_gb=0.0,
            gpu_dense_weight_gb=info.weight_gb,
            gpu_moe_layers=0,
            ncmoe=0,
            cpu_moe_weight_gb=0.0,
            required_system_ram_gb=0.0,
            moe_cache_mib=0,
            moe_cache_cpu_share=0.0,
            kv_quant="q8_0",
            kv_budget_gb=0.0,
            kv_bytes_per_token=0.0,
            kv_mb_per_1k_tokens=0.0,
            recommended_n_ctx=0,
            reason="Model is not a Mixture-of-Experts architecture; hybrid MoE offload does not apply.",
        )

    if os_low == "darwin" and sys_ram <= vram + 0.5:
        return MoeOffloadPlan(
            enabled=False,
            fits=False,
            vram_gb=vram,
            system_ram_gb=sys_ram,
            vram_reserve_gb=reserve,
            estimated_vram_gb=0.0,
            gpu_dense_weight_gb=info.weight_gb,
            gpu_moe_layers=0,
            ncmoe=0,
            cpu_moe_weight_gb=0.0,
            required_system_ram_gb=0.0,
            moe_cache_mib=0,
            moe_cache_cpu_share=0.0,
            kv_quant="q8_0",
            kv_budget_gb=0.0,
            kv_bytes_per_token=0.0,
            kv_mb_per_1k_tokens=0.0,
            recommended_n_ctx=0,
            reason="Apple Silicon uses unified memory; hybrid GPU/CPU MoE offload does not add memory capacity.",
        )

    core_weight_gb = max(0.0, info.weight_gb - info.ple_weight_gb)
    moe_total_gb = info.moe_weight_gb if info.moe_weight_bytes > 0 else core_weight_gb * 0.80
    token_embd_on_cpu = vram <= 12.5 and (info.token_embd_bytes > 0 or vram <= 10.5)
    overrides: List[str] = []
    if info.has_per_layer_token_embd:
        overrides.append("per_layer_token_embd=CPU")
    if token_embd_on_cpu:
        overrides.append("token_embd.weight=CPU")

    embd_saved_gb = info.token_embd_gb if token_embd_on_cpu else 0.0
    dense_gpu_gb = max(0.3, core_weight_gb - moe_total_gb - embd_saved_gb)
    compute_buf_gb = round(max(0.4, min(1.2, dense_gpu_gb * 0.22 + 0.25)), 2)
    usable_vram_gb = max(0.0, vram - reserve)
    headroom_gb = usable_vram_gb - dense_gpu_gb - compute_buf_gb

    if headroom_gb < 0.6:
        return MoeOffloadPlan(
            enabled=True,
            fits=False,
            vram_gb=vram,
            system_ram_gb=sys_ram,
            vram_reserve_gb=reserve,
            estimated_vram_gb=round(dense_gpu_gb + compute_buf_gb + reserve, 2),
            gpu_dense_weight_gb=round(dense_gpu_gb, 3),
            gpu_moe_layers=0,
            ncmoe=info.block_count,
            cpu_moe_weight_gb=round(moe_total_gb, 3),
            required_system_ram_gb=round(moe_total_gb + embd_saved_gb + 4.0, 2),
            moe_cache_mib=0,
            moe_cache_cpu_share=0.0,
            kv_quant="q8_0",
            kv_budget_gb=0.0,
            kv_bytes_per_token=0.0,
            kv_mb_per_1k_tokens=0.0,
            recommended_n_ctx=0,
            tensor_overrides=tuple(overrides),
            reason=(
                f"Non-MoE GPU weights ({dense_gpu_gb:.2f} GiB) + compute ({compute_buf_gb:.2f} GiB) "
                f"+ reserve ({reserve:.2f} GiB) leave insufficient headroom on {vram:.1f} GiB VRAM."
            ),
        )

    # Determine desired MoE GPU SLRU cache floor (keep room for KV cache too)
    if moe_cache_mib is not None:
        if moe_cache_mib < 0:
            raise GgufHeaderError(f"moe_cache_mib must be >= 0, got {moe_cache_mib}")
        cache_floor_gb = moe_cache_mib / 1024.0
        if cache_floor_gb > headroom_gb - 0.25:
            return MoeOffloadPlan(
                enabled=True,
                fits=False,
                vram_gb=vram,
                system_ram_gb=sys_ram,
                vram_reserve_gb=reserve,
                estimated_vram_gb=round(dense_gpu_gb + compute_buf_gb + cache_floor_gb + reserve, 2),
                gpu_dense_weight_gb=round(dense_gpu_gb, 3),
                gpu_moe_layers=0,
                ncmoe=info.block_count,
                cpu_moe_weight_gb=round(moe_total_gb, 3),
                required_system_ram_gb=round(moe_total_gb + embd_saved_gb + 4.0, 2),
                moe_cache_mib=moe_cache_mib,
                moe_cache_cpu_share=0.0,
                kv_quant="q8_0",
                kv_budget_gb=0.0,
                kv_bytes_per_token=0.0,
                kv_mb_per_1k_tokens=0.0,
                recommended_n_ctx=0,
                tensor_overrides=tuple(overrides),
                reason=(
                    f"Requested --moe-cache-mib {moe_cache_mib} ({cache_floor_gb:.2f} GiB) exceeds "
                    f"remaining VRAM headroom ({headroom_gb:.2f} GiB) after core weights and compute."
                ),
            )
    else:
        cache_floor_gb = min(2.0, max(0.5, round(headroom_gb * 0.40, 2)))

    per_layer_moe_gb = moe_total_gb / float(info.block_count)
    model_max_ctx = info.context_length if info.context_length > 0 else 32768
    requested_q = (kv_quant or "auto").strip().lower()

    # Reserve at least 1 GPU MoE layer when affordable alongside cache + KV.
    avail_for_kv_and_gpu_moe = max(0.0, headroom_gb - cache_floor_gb)
    if requested_q == "auto":
        # Coding-agent accuracy rule: prefer q8_0 KV at >=32K (or target_n_ctx) before q4_0.
        desired_floor = target_n_ctx or min(65536, model_max_ctx)
        chosen_q = "q4_0"
        for cand in ("f16", "q8_0", "q4_0"):
            bpt = info.kv_bytes_per_token(cand)
            if bpt <= 0:
                chosen_q = cand
                break
            if int((avail_for_kv_and_gpu_moe * (1024**3)) / bpt) >= desired_floor:
                chosen_q = cand
                break
    else:
        if requested_q not in _KV_QUANT_BYTES:
            raise GgufHeaderError(
                f"Unsupported kv_quant {kv_quant!r}; expected auto or one of {sorted(_KV_QUANT_BYTES)}"
            )
        chosen_q = requested_q

    bpt = info.kv_bytes_per_token(chosen_q)
    kv_mb_1k = (bpt * 1000.0) / (1024.0 * 1024.0)

    # First place as many whole MoE layers on GPU as fit while preserving target KV + cache.
    desired_ctx = target_n_ctx if (target_n_ctx and target_n_ctx > 0) else min(65536, model_max_ctx)
    kv_needed_for_desired_gb = (desired_ctx * bpt) / float(1024**3) if bpt > 0 else 0.0
    extra_after_kv_and_cache = max(0.0, headroom_gb - cache_floor_gb - kv_needed_for_desired_gb)
    if per_layer_moe_gb > 0:
        gpu_moe_layers = min(info.block_count - 1, int(extra_after_kv_and_cache // per_layer_moe_gb))
    else:
        gpu_moe_layers = 0
    ncmoe = info.block_count - gpu_moe_layers
    gpu_moe_gb = gpu_moe_layers * per_layer_moe_gb
    cpu_moe_gb = moe_total_gb - gpu_moe_gb

    # Check system RAM capacity (fail closed before recommending a thrashing setup).
    ple_working_set_gb = 1.0 if info.has_per_layer_token_embd else 0.0
    required_ram_gb = round(cpu_moe_gb + embd_saved_gb + ple_working_set_gb + 4.0, 2)
    if sys_ram > 0 and sys_ram < required_ram_gb:
        return MoeOffloadPlan(
            enabled=True,
            fits=False,
            vram_gb=vram,
            system_ram_gb=sys_ram,
            vram_reserve_gb=reserve,
            estimated_vram_gb=round(dense_gpu_gb + gpu_moe_gb + compute_buf_gb + cache_floor_gb + reserve, 2),
            gpu_dense_weight_gb=round(dense_gpu_gb, 3),
            gpu_moe_layers=gpu_moe_layers,
            ncmoe=ncmoe,
            cpu_moe_weight_gb=round(cpu_moe_gb, 3),
            required_system_ram_gb=required_ram_gb,
            moe_cache_mib=int(cache_floor_gb * 1024),
            moe_cache_cpu_share=0.0,
            kv_quant=chosen_q,
            kv_budget_gb=0.0,
            kv_bytes_per_token=round(bpt, 2),
            kv_mb_per_1k_tokens=round(kv_mb_1k, 3),
            recommended_n_ctx=0,
            tensor_overrides=tuple(overrides),
            reason=(
                f"Hybrid CPU MoE offload needs ~{required_ram_gb:.1f} GiB system RAM "
                f"({cpu_moe_gb:.2f} GiB offloaded experts + OS headroom), but only {sys_ram:.1f} GiB RAM available."
            ),
        )

    # Finalize KV context & snap SLRU GPU MoE cache to 256 MiB multiples within VRAM ceiling.
    remaining_for_kv_and_cache = max(0.0, headroom_gb - gpu_moe_gb)
    if moe_cache_mib is not None:
        final_cache_mib = moe_cache_mib
    else:
        raw_cache_gb = max(cache_floor_gb, remaining_for_kv_and_cache - kv_needed_for_desired_gb)
        raw_cache_gb = min(raw_cache_gb, max(0.5, remaining_for_kv_and_cache - 0.35), cpu_moe_gb)
        final_cache_mib = max(0, (int(raw_cache_gb * 1024) // 256) * 256)

    final_cache_gb = final_cache_mib / 1024.0
    kv_budget_gb = round(max(0.0, remaining_for_kv_and_cache - final_cache_gb), 3)
    raw_max_tokens = int((kv_budget_gb * (1024**3)) / bpt) if bpt > 0 else model_max_ctx
    rec_ctx = _snap_context_length(raw_max_tokens, model_max_ctx)
    if target_n_ctx is not None and target_n_ctx > 0:
        rec_ctx = min(rec_ctx, int(target_n_ctx))

    actual_kv_gb = (rec_ctx * bpt) / float(1024**3) if bpt > 0 else 0.0
    est_vram_gb = round(dense_gpu_gb + gpu_moe_gb + compute_buf_gb + final_cache_gb + actual_kv_gb, 2)
    fits = rec_ctx >= 4096 and est_vram_gb <= usable_vram_gb + 0.05

    cpu_share = (
        max(0.0, min(1.0, float(moe_cache_cpu_share)))
        if moe_cache_cpu_share is not None
        else _default_cpu_share(vram)
    )
    cache_ram_mib = 0 if (sys_ram > 0 and sys_ram <= required_ram_gb + 8.0) else None

    # Practical, honest operator advisories
    if chosen_q == "q4_0":
        warnings.append(
            "q4_0 KV cache (especially -ctv q4_0) degrades long-context recall and exact-edit accuracy; "
            "consider --kv-quant q8_0 with a smaller --ctx for coding tasks."
        )
    if os_low.startswith("win") and vram <= 8.5:
        warnings.append(
            "Windows desktop/display usage on a dGPU (non-Optimus desktop 3060 Ti/3070) can consume 0.6-1.2 GiB VRAM; "
            "lower --ctx or --moe-cache-mib if WDDM shared-memory spill occurs."
        )
    if info.has_per_layer_token_embd:
        warnings.append(
            "per_layer_token_embd offloaded with --load-mode mmap --lazy-mode on; "
            "a fast NVMe SSD is required to avoid page-fault stalls."
        )
    if rec_ctx >= 131072:
        warnings.append(
            "High allocated --ctx-size does not sustain short-prompt decode/prefill throughput when filled near capacity."
        )

    reason = (
        f"Hybrid MoE fit: {rec_ctx:,} ctx ({chosen_q} KV), -ncmoe {ncmoe}/{info.block_count}, "
        f"--moe-cache-mib {final_cache_mib}, est. {est_vram_gb:.2f}/{vram:.1f} GiB VRAM "
        f"+ ~{cpu_moe_gb:.2f} GiB RAM"
        if fits
        else f"Insufficient VRAM headroom ({kv_budget_gb:.2f} GiB KV budget) for hybrid MoE minimum 4096 ctx."
    )

    return MoeOffloadPlan(
        enabled=True,
        fits=fits,
        vram_gb=round(vram, 2),
        system_ram_gb=round(sys_ram, 2),
        vram_reserve_gb=reserve,
        estimated_vram_gb=est_vram_gb,
        gpu_dense_weight_gb=round(dense_gpu_gb, 3),
        gpu_moe_layers=gpu_moe_layers,
        ncmoe=ncmoe,
        cpu_moe_weight_gb=round(cpu_moe_gb, 3),
        required_system_ram_gb=required_ram_gb,
        moe_cache_mib=final_cache_mib,
        moe_cache_cpu_share=round(cpu_share, 2),
        kv_quant=chosen_q,
        kv_budget_gb=kv_budget_gb,
        kv_bytes_per_token=round(bpt, 2),
        kv_mb_per_1k_tokens=round(kv_mb_1k, 3),
        recommended_n_ctx=rec_ctx,
        cache_ram_mib=cache_ram_mib,
        tensor_overrides=tuple(overrides),
        warnings=tuple(warnings),
        reason=reason,
    )


__all__ = ["MoeOffloadPlan", "plan_hybrid_moe_offload"]
