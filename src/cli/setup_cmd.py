"""``codingagent setup`` — guided first-run local setup CLI.

Walks through loopback runtime discovery, installed model selection, context
capacity inspection, minimal native tool exchange verification, atomic saving
of the verified route, and optional creation of a disposable sample workspace.
Never contacts external hosts on the local-only path.
"""

from __future__ import annotations

from typing import Any

from src.cli._helpers import print_json
from src.core.inference.local_setup import (
    MIN_CODING_CONTEXT_TOKENS,
    check_hosted_provider,
    dismiss_first_run_setup,
    run_local_setup_pipeline,
)


def run_setup(args: Any) -> int:
    """Execute ``codingagent setup`` and return exit code 0 on success, 1 on failure."""
    as_json = bool(getattr(args, "json", False))

    if getattr(args, "skip", False):
        try:
            dismiss_first_run_setup()
        except OSError as exc:
            err = str(exc) or "preferences_write_failed"
            if as_json:
                print_json({"ok": False, "skipped": False, "error": err})
            else:
                print(f"Setup skip failed: {err}")
            return 1
        if as_json:
            print_json({"ok": True, "skipped": True})
        else:
            print("First-run setup skipped. Run `codingagent setup` any time to configure a local runtime.")
        return 0

    hosted = getattr(args, "hosted", None)
    if hosted:
        result = check_hosted_provider(
            provider=hosted,
            endpoint=getattr(args, "endpoint", None),
            test_connection=bool(getattr(args, "test_hosted", False)),
            workdir=getattr(args, "workdir", None),
        )
        payload = {
            "ok": result.ok,
            "mode": "hosted",
            "step": result.to_dict(),
        }
        if as_json:
            print_json(payload)
        else:
            status_tag = "OK" if result.ok else "FAILED"
            print(f"Hosted setup check [{status_tag}]: {result.detail}")
            if result.remedy:
                print(f"  Remedy: {result.remedy}")
        return 0 if result.ok else 1

    outcome = run_local_setup_pipeline(
        provider=getattr(args, "provider", None),
        model=getattr(args, "model", None),
        endpoint=getattr(args, "endpoint", None),
        min_context=int(getattr(args, "min_context", MIN_CODING_CONTEXT_TOKENS) or MIN_CODING_CONTEXT_TOKENS),
        commit=not bool(getattr(args, "no_save", False)),
        create_sample=bool(getattr(args, "sample", False)),
    )

    if as_json:
        print_json(outcome)
        return 0 if outcome.get("ok") else 1

    print("CodingAgent Local Setup")
    for step in outcome.get("steps") or []:
        mark = "OK" if step.get("ok") else "FAIL"
        print(f"  [{mark}] {step.get('step')}: {step.get('detail')}")

    if not outcome.get("ok"):
        print(f"\nFailed step: {outcome.get('failed_step')}")
        if outcome.get("remedy"):
            print(f"Remedy:      {outcome.get('remedy')}")
        print("Your previous route was left unchanged.")
        return 1

    route = outcome.get("route") or {}
    prov = (route.get("provider") or {}).get("value") or ""
    model = (route.get("model") or {}).get("value") or ""
    ep = (route.get("endpoint") or {}).get("value") or ""
    dest = (route.get("destination") or {}).get("value") or "unknown"
    print(f"\nActive route: {prov} / {model} ({dest} @ {ep})")

    sample = outcome.get("sample")
    if isinstance(sample, dict) and sample.get("workdir"):
        print(f"\nDisposable sample created: {sample['workdir']}")
        print(f"  Files: {', '.join(sample.get('files') or [])}")
        print(
            f"  Try:   codingagent --workdir {sample['workdir']} --task \"{sample['prompt']}\""
        )
    return 0
