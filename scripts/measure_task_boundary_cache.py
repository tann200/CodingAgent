"""Measure whether keeping the thoughts across the task boundary helps (FA26-86).

The card: when a new task begins, the thoughts of the earlier one are left
out of the request, and the server reads everything after the first of them
again.  The fix carries the thought fields (``reasoning_content``,
``thinking_blocks``) across the boundary; this instrument measures on a live
Basalt server whether that keeps the prompt-cache prefix intact.  The
server's own cached-token report is the verdict -- the server's template may
drop the thoughts anyway, in which case the numbers do not move and keeping
them does not help.

Two tasks run in ONE process -- the faithful boundary: a TUI session keeps
the conversation between tasks (``start_new_task()`` is called only from
``/new``).  Task 1 reads a file, so its last request carries an assistant
turn with thoughts; task 2 is a short follow-up.  The number that matters
is the cached tokens of task 2's first model call: the call whose prefix a
boundary break corrupts.

Arms:

* ``keep`` -- the shipped behaviour: the boundary sync carries the thoughts.
* ``drop`` -- the old behaviour, reproduced: the thought fields are stripped
  from the conversation after task 1, exactly as the sync used to do.
* ``both`` -- keep then drop in one process.  The server-side cache carries
  between the arms; each arm's task-2 divergence point is still what it
  measures, but for the cleanest numbers run each arm in its own process.

The server is the one a benchmark and the reviewer quiz use: start it and
run this while no benchmark runs.  Needs the server up; a connection error
is reported, not retried.

Usage:
    python scripts/measure_task_boundary_cache.py --both
    python scripts/measure_task_boundary_cache.py --arm keep
    python scripts/measure_task_boundary_cache.py --provider basalt --model qwen4-35b-a3b
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

#: Task 1 makes a tool call, so its last request carries an assistant turn
#: with the model's thoughts.  Task 2 is the follow-up the card describes.
TASK_1 = (
    "Read the file measure.txt in the working directory with the read_file "
    "tool and say the number it holds."
)
TASK_2 = "What number did you just read from measure.txt? One word, no tools."
FIXTURE_TEXT = "The number is 407.\n"


def _count_messages_with_thoughts(messages: List[Dict[str, Any]]) -> int:
    return sum(
        1
        for m in messages
        if isinstance(m, dict) and (m.get("reasoning_content") or m.get("thinking_blocks"))
    )


def _per_call_cache(orch: Any) -> List[Dict[str, int]]:
    tracker = getattr(orch, "cost_tracker", None)
    series = getattr(tracker, "per_call_cache_series", None)
    if not callable(series):
        return []
    try:
        return list(series() or [])
    except Exception:
        return []


def _run_task(orch: Any, task: str) -> Dict[str, Any]:
    """Run one task the way a TUI follow-up does: append, then run the list."""
    msg_mgr = getattr(orch, "msg_mgr", None)
    if msg_mgr is not None:
        msg_mgr.append("user", task)
        messages = list(getattr(msg_mgr, "messages", []))
    else:
        messages = [{"role": "user", "content": task}]
    result = orch.run_agent_once(
        system_prompt_name=None,
        messages=messages,
        tools={},
    )
    return result if isinstance(result, dict) else {"result": str(result)}


def _measure_arm(orch: Any, arm: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {"arm": arm}

    first = _run_task(orch, TASK_1)
    conversation = list(getattr(orch.msg_mgr, "messages", []) or [])
    out["task1"] = {
        "status": str(first.get("status") or first.get("run", {}).get("status") or ""),
        "calls": _per_call_cache(orch),
        "conversation_messages": len(conversation),
        "messages_with_thoughts": _count_messages_with_thoughts(conversation),
    }

    if arm == "drop":
        # Reproduce the old boundary sync: carry nothing but the structured
        # tool fields; the thought fields are left out.
        for m in conversation:
            if isinstance(m, dict):
                m.pop("reasoning_content", None)
                m.pop("thinking_blocks", None)
        out["after_strip_messages_with_thoughts"] = _count_messages_with_thoughts(
            list(getattr(orch.msg_mgr, "messages", []) or [])
        )

    second = _run_task(orch, TASK_2)
    out["task2"] = {
        "status": str(second.get("status") or second.get("run", {}).get("status") or ""),
        "calls": _per_call_cache(orch),
    }
    first_call = out["task2"]["calls"][:1]
    out["task2_first_call"] = first_call[0] if first_call else {}
    return out


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--arm", choices=("keep", "drop", "both"), default="both")
    parser.add_argument("--provider", default=None, help="provider override for this run only")
    parser.add_argument("--model", default=None, help="model override for this run only")
    args = parser.parse_args(argv)

    from src.core.orchestration.orchestrator import Orchestrator

    workdir = tempfile.mkdtemp(prefix="fa26-86-measure-")
    Path(workdir, "measure.txt").write_text(FIXTURE_TEXT, encoding="utf-8")

    orch = Orchestrator(
        working_dir=workdir,
        trusted=True,
        answers_possible=False,
    )

    provider = str(getattr(orch, "_provider_name", "") or "")
    model = str(getattr(orch, "model", "") or getattr(orch, "_model", "") or "")
    print(f"provider={provider or '(default)'} model={model or '(default)'}", flush=True)
    if provider and not provider.strip().lower().startswith("basalt"):
        print(
            "WARNING: the active provider is not Basalt; this card measures on "
            "Basalt.  Pass --provider basalt or switch the default.",
            flush=True,
        )

    if args.provider or args.model:
        try:
            from src.core.inference.llm_manager import get_provider_manager
            from src.core.messaging.event_types import ModelRouting

            pm = get_provider_manager()
            orch.event_bus.publish_typed(
                ModelRouting(
                    provider=args.provider or "",
                    selected=args.model or "",
                    available_models=[],
                    persist=False,
                )
            )
            active = pm.get_active_adapter() if hasattr(pm, "get_active_adapter") else None
            if active is not None:
                orch.adapter = active
            if args.provider:
                orch._provider_name = args.provider
            if args.model:
                orch.model = args.model
            print(
                f"routing override applied: provider={args.provider or ''} "
                f"model={args.model or ''}",
                flush=True,
            )
        except Exception as exc:
            print(f"routing override failed: {type(exc).__name__}: {exc}", flush=True)
            return 2

    arms = ("keep", "drop") if args.arm == "both" else (args.arm,)
    report: Dict[str, Any] = {"workdir": workdir, "arms": []}
    try:
        for arm in arms:
            report["arms"].append(_measure_arm(orch, arm))
    except Exception as exc:
        print(f"FAILED: {type(exc).__name__}: {exc}", flush=True)
        print(
            "Is the Basalt server up, and is no benchmark running?  "
            "The run needs the server (default http://127.0.0.1:8080/v1).",
            flush=True,
        )
        return 1

    print(json.dumps(report, indent=1, ensure_ascii=False), flush=True)
    for arm_report in report["arms"]:
        first_call = arm_report.get("task2_first_call") or {}
        print(
            f"[{arm_report['arm']}] task2 first call: "
            f"prompt_tokens={first_call.get('prompt_tokens')} "
            f"cache_read_tokens={first_call.get('cache_read_tokens')}",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
