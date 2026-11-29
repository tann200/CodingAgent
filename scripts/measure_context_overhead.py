"""Measure isolated repository retrieval latency and stale tool-output waste.

This script is offline and repeatable. It does not call a model provider and
does not write to the repository. Timings are observations for this host, not
SLAs.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def _measure_retrieval() -> dict[str, dict[str, Any]]:
    from src.tools.repo_read_tools import find_references

    measurements: dict[str, dict[str, Any]] = {}
    for name in ("approval_gate", "call_model"):
        started = time.perf_counter()
        result = find_references(name=name, workdir=str(_ROOT))
        elapsed_ms = (time.perf_counter() - started) * 1000
        measurements[name] = {
            "elapsed_ms": round(elapsed_ms, 2),
            "status": str(result.get("status") or ""),
            "matches": len(result.get("results") or []),
        }
    return measurements


def _measure_stale_output_waste() -> dict[str, Any]:
    from src.core.context.tool_output_pruning import condense_stale_large_tool_outputs

    payload = "x" * 2_000
    messages: list[dict[str, Any]] = [{"role": "user", "content": "task"}]
    messages.extend(
        {"role": "tool", "name": "read_file", "content": payload} for _ in range(8)
    )
    messages.extend({"role": "assistant", "content": "working"} for _ in range(4))
    messages.extend(
        {"role": "tool", "name": "read_file", "content": payload} for _ in range(4)
    )

    before_chars = sum(len(str(m.get("content") or "")) for m in messages)
    condensed = condense_stale_large_tool_outputs(messages, token_budget=2_000)
    after_chars = sum(len(str(m.get("content") or "")) for m in condensed)
    saved = before_chars - after_chars
    return {
        "messages_before": len(messages),
        "messages_after": len(condensed),
        "estimated_tokens_before": before_chars // 4,
        "estimated_tokens_after": after_chars // 4,
        "estimated_tokens_saved": saved // 4,
        "waste_ratio_pct": round(100.0 * saved / before_chars, 1) if before_chars else 0.0,
    }


def main() -> None:
    print(
        json.dumps(
            {
                "retrieval": _measure_retrieval(),
                "stale_output_waste": _measure_stale_output_waste(),
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
