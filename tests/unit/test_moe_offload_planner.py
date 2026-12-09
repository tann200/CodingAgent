"""Tests for MoE/PLE GGUF inspection, hybrid GPU/CPU offload planning, and Qwen4 profiles."""

from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any, List, Tuple

from src.cli.local_launch_cmd import build_local_launch_plan
from src.core.inference.gguf_header import GGUF_MAGIC, GgufHeaderInfo, read_gguf_header
from src.core.inference.moe_offload_planner import plan_hybrid_moe_offload
from src.main import main as cli_main


def _pack_str(s: str) -> bytes:
    raw = s.encode("utf-8")
    return struct.pack("<Q", len(raw)) + raw


def _pack_kv(key: str, vtype: int, val: Any) -> bytes:
    out = _pack_str(key) + struct.pack("<I", vtype)
    if vtype == 4:
        out += struct.pack("<I", int(val))
    elif vtype == 8:
        out += _pack_str(str(val))
    else:
        raise ValueError(f"Unsupported test vtype {vtype}")
    return out


def _write_gguf(
    path: Path,
    *,
    kvs: List[Tuple[str, int, Any]],
    tensors: List[Tuple[str, Tuple[int, ...], int, int]],
) -> Path:
    buf = bytearray(GGUF_MAGIC)
    buf += struct.pack("<IQQ", 3, len(tensors), len(kvs))
    for k, vt, v in kvs:
        buf += _pack_kv(k, vt, v)
    for name, dims, ggml_type, offset in tensors:
        buf += _pack_str(name)
        buf += struct.pack("<I", len(dims))
        for d in dims:
            buf += struct.pack("<Q", d)
        buf += struct.pack("<IQ", ggml_type, offset)
    path.write_bytes(bytes(buf))
    return path


def _qwen4_35b_info() -> GgufHeaderInfo:
    """Synthetic Qwen4-35B-A3B IQ3_XXS (~14.0 GiB core + 2.4 GiB dense + 20B PLE)."""
    gb = 1024**3
    moe_bytes = int(12.2 * gb)
    dense_bytes = int(2.3 * gb)
    token_embd_bytes = int(0.45 * gb)
    ple_bytes = int(10.0 * gb)
    return GgufHeaderInfo(
        version=3,
        tensor_count=600,
        kv_count=40,
        file_size_bytes=moe_bytes + dense_bytes + token_embd_bytes + ple_bytes,
        architecture="qwen4moe",
        model_name="Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS",
        context_length=1_048_576,
        block_count=40,
        attention_kv_layers=10,  # 3:1 Gated DeltaNet + QSA
        head_count=16,
        head_count_kv=2,
        key_length=256,
        value_length=256,
        total_weight_bytes=moe_bytes + dense_bytes + token_embd_bytes + ple_bytes,
        expert_count=256,
        expert_used_count=8,
        moe_weight_bytes=moe_bytes,
        ple_weight_bytes=ple_bytes,
        token_embd_bytes=token_embd_bytes,
        has_per_layer_token_embd=True,
        split_count=2,
    )


def test_gguf_header_parses_moe_ple_and_split_shards(tmp_path: Path) -> None:
    # Shard 1: metadata + dense + routed MoE tensors (IQ3_XXS type 18: 256 elems -> 110 bytes)
    s1 = _write_gguf(
        tmp_path / "Qwen4-35B-A3B-IQ3_XXS-00001-of-00002.gguf",
        kvs=[
            ("general.architecture", 8, "qwen4moe"),
            ("general.name", 8, "Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS"),
            ("split.count", 4, 2),
            ("qwen4moe.context_length", 4, 1048576),
            ("qwen4moe.block_count", 4, 40),
            ("qwen4moe.full_attention_interval", 4, 4),
            ("qwen4moe.attention.head_count", 4, 16),
            ("qwen4moe.attention.head_count_kv", 4, 2),
            ("qwen4moe.attention.key_length", 4, 256),
            ("qwen4moe.attention.value_length", 4, 256),
            ("qwen4moe.expert_count", 4, 256),
            ("qwen4moe.expert_used_count", 4, 8),
        ],
        tensors=[
            ("token_embd.weight", (2048, 4096), 12, 0),
            ("blk.0.attn_q.weight", (2048, 2048), 12, 100),
            ("blk.0.ffn_gate_exps.weight", (2048, 1024, 256), 18, 200),
        ],
    )
    # Shard 2: Layer-2 per_layer_token_embd + second MoE block
    _write_gguf(
        tmp_path / "Qwen4-35B-A3B-IQ3_XXS-00002-of-00002.gguf",
        kvs=[("general.architecture", 8, "qwen4moe"), ("split.count", 4, 2)],
        tensors=[
            ("per_layer_token_embd.weight", (4096, 4096), 12, 0),
            ("blk.1.ffn_down_exps.weight", (2048, 1024, 256), 18, 100),
        ],
    )

    info = read_gguf_header(s1)
    assert info.split_count == 2
    assert info.is_moe is True
    assert info.expert_count == 256
    assert info.expert_used_count == 8
    assert info.attention_kv_layers == 10
    assert info.kv_bytes_per_token("f16") == 20480.0
    assert info.kv_bytes_per_token("q4_0") == 5760.0
    assert info.has_per_layer_token_embd is True
    assert info.ple_weight_bytes > 0
    assert info.token_embd_bytes > 0
    assert info.moe_weight_bytes > 0
    assert info.tensor_count == 5


def test_qwen4_hybrid_moe_fits_rtx4060_8gb_32gb_ram_at_256k_q4_kv() -> None:
    info = _qwen4_35b_info()
    plan = plan_hybrid_moe_offload(
        info,
        vram_gb=8.0,
        system_ram_gb=32.0,
        os_name="windows",
        kv_quant="q4_0",
        target_n_ctx=262144,
    )
    assert plan.enabled is True
    assert plan.fits is True
    assert plan.recommended_n_ctx == 262144
    assert plan.kv_quant == "q4_0"
    assert plan.estimated_vram_gb <= 7.45  # strictly below Windows WDDM spill ceiling
    assert plan.ncmoe >= 35
    assert plan.moe_cache_mib >= 1024
    assert plan.moe_cache_cpu_share == 0.90
    assert "per_layer_token_embd=CPU" in plan.tensor_overrides
    assert "token_embd.weight=CPU" in plan.tensor_overrides
    # Honest operator advisories present
    joined_warnings = " ".join(plan.warnings).lower()
    assert "q4_0" in joined_warnings
    assert "wddm" in joined_warnings
    assert "nvme" in joined_warnings


def test_qwen4_auto_kv_avoids_q4_for_coding_accuracy_on_8gb_gpu() -> None:
    info = _qwen4_35b_info()
    # At 65K default target, 10/40 QSA KV layers fit even lossless f16 KV cache
    plan_64k = plan_hybrid_moe_offload(
        info,
        vram_gb=8.0,
        system_ram_gb=32.0,
        os_name="linux",
        kv_quant="auto",
    )
    assert plan_64k.fits is True
    assert plan_64k.kv_quant in ("f16", "q8_0")
    assert plan_64k.recommended_n_ctx >= 65536
    assert plan_64k.estimated_vram_gb <= 7.5

    # At 192K target, auto steps down cleanly to q8_0 rather than q4_0
    plan_192k = plan_hybrid_moe_offload(
        info,
        vram_gb=8.0,
        system_ram_gb=32.0,
        os_name="linux",
        kv_quant="auto",
        target_n_ctx=196608,
    )
    assert plan_192k.fits is True
    assert plan_192k.kv_quant == "q8_0"
    assert plan_192k.recommended_n_ctx == 196608
    assert plan_192k.estimated_vram_gb <= 7.5


def test_hybrid_moe_fails_closed_when_system_ram_insufficient() -> None:
    info = _qwen4_35b_info()
    plan = plan_hybrid_moe_offload(
        info,
        vram_gb=8.0,
        system_ram_gb=16.0,
        os_name="windows",
        kv_quant="q4_0",
        target_n_ctx=262144,
    )
    assert plan.enabled is True
    assert plan.fits is False
    assert "system ram" in plan.reason.lower()


def test_hybrid_moe_rejects_unified_memory_apple_silicon_and_cache_overflow() -> None:
    info = _qwen4_35b_info()
    mac_plan = plan_hybrid_moe_offload(
        info, vram_gb=16.0, system_ram_gb=16.0, os_name="darwin"
    )
    assert mac_plan.enabled is False
    assert mac_plan.fits is False

    overflow_plan = plan_hybrid_moe_offload(
        info,
        vram_gb=8.0,
        system_ram_gb=32.0,
        os_name="linux",
        moe_cache_mib=8192,
    )
    assert overflow_plan.fits is False
    assert "moe-cache-mib" in overflow_plan.reason


def test_local_launch_cli_emits_mainline_moe_cache_flags(tmp_path: Path, capsys) -> None:
    # Build a synthetic MoE GGUF whose routed experts (~10 GiB) exceed 8 GiB VRAM
    # Q4_K (type 12): 256 elems -> 144 bytes.
    # 1024 * 1024 * 16 = 16M elems -> 9 MiB per block; use large expert dims to exceed 8 GiB VRAM
    gguf_path = _write_gguf(
        tmp_path / "qwen4-35b-a3b.gguf",
        kvs=[
            ("general.architecture", 8, "qwen4moe"),
            ("general.name", 8, "Qwen4-35B-A3B-IQ3_XXS"),
            ("qwen4moe.context_length", 4, 262144),
            ("qwen4moe.block_count", 4, 40),
            ("qwen4moe.full_attention_interval", 4, 4),
            ("qwen4moe.attention.head_count", 4, 16),
            ("qwen4moe.attention.head_count_kv", 4, 2),
            ("qwen4moe.attention.key_length", 4, 256),
            ("qwen4moe.attention.value_length", 4, 256),
            ("qwen4moe.expert_count", 4, 256),
            ("qwen4moe.expert_used_count", 4, 8),
        ],
        tensors=[
            ("token_embd.weight", (2048, 131072), 12, 0),              # ~0.14 GiB
            ("per_layer_token_embd.weight", (2048, 262144), 12, 0),   # ~0.28 GiB
            ("blk.0.attn_q.weight", (4096, 262144), 12, 0),           # ~0.56 GiB dense
            ("blk.0.ffn_gate_exps.weight", (8192, 1024, 2560), 18, 0), # ~8.59 GiB MoE
        ],
    )

    plan = build_local_launch_plan(
        gguf_path,
        memory_gb=8.0,
        system_ram_gb=32.0,
        os_name="linux",
        kv_quant="q4_0",
        target_n_ctx=262144,
    )
    assert plan["fits"] is True
    assert plan["is_moe"] is True
    assert plan["hybrid_moe"] is not None
    cmd = plan["command"]
    assert "-ncmoe" in cmd
    assert "--moe-cache-mib" in cmd
    assert "--moe-cache-cpu-share" in cmd
    assert "--load-mode" in cmd and "mmap" in cmd
    assert "--lazy-mode" in cmd and "on" in cmd
    assert "-ot" in cmd
    ot_val = cmd[cmd.index("-ot") + 1]
    assert "per_layer_token_embd=CPU" in ot_val
    assert "token_embd.weight=CPU" in ot_val

    # Disabling hybrid MoE offload must fail closed on 8 GB VRAM
    strict_plan = build_local_launch_plan(
        gguf_path,
        memory_gb=8.0,
        system_ram_gb=32.0,
        os_name="linux",
        allow_moe_offload=False,
    )
    assert strict_plan["fits"] is False

    # CLI JSON round-trip
    rc = cli_main([
        "local-launch",
        str(gguf_path),
        "--memory-gb", "8",
        "--system-ram-gb", "32",
        "--kv-quant", "q4_0",
        "--ctx", "262144",
        "--json",
    ])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["fits"] is True
    assert payload["hybrid_moe"]["ncmoe"] > 0


def test_qwen4_35b_a3b_profile_tier_and_reasoning_detection() -> None:
    from src.core.context.static_prompt_parts import select_prompt_partial
    from src.core.inference.model_capability_profile import Architecture, get_model_profile
    from src.core.inference.model_tiers import ModelTier, classify_model, extract_model_params
    from src.core.inference.thinking_utils import is_reasoning_model, supports_no_think

    model_id = "Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS"
    assert extract_model_params(model_id) == (35.0, 3.0)
    assert classify_model(model_id) == ModelTier.MEDIUM
    assert is_reasoning_model(model_id) is True
    assert supports_no_think(model_id) is True

    prof = get_model_profile(model_id)
    assert prof.architecture == Architecture.MOE
    assert prof.params_total == 35.0
    assert prof.params_active == 3.0
    assert prof.kv_per_token_mb <= 0.05

    partial = select_prompt_partial(
        model_tier="standard",
        provider_capabilities={"model": model_id},
        is_reasoning=True,
        load_partial=lambda name: name,
    )
    assert partial == "local-medium.md"
