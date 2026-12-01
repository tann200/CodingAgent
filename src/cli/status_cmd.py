"""``codingagent status`` — print agent/provider/model/runtime status.

Mirrors the TUI ``/status`` panel as a headless, scriptable output.
"""

from __future__ import annotations

from typing import Any

from src.cli._helpers import (
    cli_version,
    git_branch,
    print_json,
    python_version,
    resolve_workdir,
    runtime_os,
)


def _route(
    workdir: str | None = None,
    *,
    trusted: bool | None = None,
    provider: str | None = None,
    model: str | None = None,
    endpoint: str | None = None,
    permission_mode: str | None = None,
):
    """Return the shared read-only route projection for *workdir*."""
    from src.core.inference.effective_route import build_effective_route

    return build_effective_route(
        workdir,
        trusted=trusted,
        provider=provider,
        model=model,
        endpoint=endpoint,
        permission_mode=permission_mode,
    )


def _active_provider(workdir: str | None = None) -> dict:
    """Return ``{provider, model}`` from the shared route projection."""
    route = _route(workdir)
    return {"provider": route.provider.value, "model": route.model.value}


_DEFAULT_ACTIVE_PROVIDER = _active_provider


def run_status(args: Any) -> int:
    workdir = resolve_workdir(getattr(args, "workdir", None))
    route = _route(
        workdir,
        trusted=getattr(args, "trusted", None),
        provider=getattr(args, "provider", None),
        model=getattr(args, "model", None),
        endpoint=getattr(args, "endpoint", None),
        permission_mode=getattr(args, "permission_mode", None),
    )
    if _active_provider is _DEFAULT_ACTIVE_PROVIDER:
        provider_val = route.provider.value
        model_val = route.model.value
    else:
        overridden = _active_provider()
        provider_val = str(overridden.get("provider") or "")
        model_val = str(overridden.get("model") or "")

    payload: dict = {
        "version": cli_version(),
        "runtime": {
            "python": python_version(),
            "os": runtime_os(),
        },
        "provider": provider_val,
        "model": model_val,
        "workdir": workdir,
        "git_branch": git_branch(workdir),
        "route": route.to_dict(),
    }

    try:
        from src.core.memory.session_store import SessionStore

        store = SessionStore(workdir=workdir)
        try:
            payload["sessions_available"] = len(store.list_sessions())
        finally:
            store.close()
    except Exception:
        payload["sessions_available"] = 0

    if route.policy:
        payload["policy"] = {
            "tier": route.policy.get("tier"),
            "toolset": route.policy.get("toolset"),
            "tool_limit": route.policy.get("tool_limit"),
            "verification_mode": route.policy.get("verification_mode"),
            "parallel_reads": route.policy.get("parallel_reads"),
            "turn_limit": route.policy.get("turn_limit"),
        }

    if getattr(args, "json", False):
        print_json(payload)
        return 0

    print(f"CodingAgent {payload['version']}")
    print(f"  Runtime:     {payload['runtime']['python']} ({payload['runtime']['os']})")
    prov_meta = f" (from {route.provider.source}, applies: {route.applies.get('provider', 'next run')})" if route.provider.value else ""
    model_meta = f" (from {route.model.source}, applies: {route.applies.get('model', 'next run')})" if route.model.value else ""
    print(f"  Provider:    {payload['provider'] or '(none configured)'}{prov_meta}")
    print(f"  Model:       {payload['model'] or '(default)'}{model_meta}")
    if route.endpoint.value:
        print(
            f"  Endpoint:    {route.endpoint.value} "
            f"({route.destination.value}, from {route.endpoint.source})"
        )
    else:
        print(f"  Destination: {route.destination.value} ({route.destination.source})")
    if route.requested_context.value or route.served_context:
        ctx_parts: list[str] = []
        if route.requested_context.value:
            ctx_parts.append(
                f"requested {route.requested_context.value} ({route.requested_context.source})"
            )
        if route.served_context:
            ctx_parts.append(f"served {route.served_context}")
        print(f"  Context:     {', '.join(ctx_parts)} tokens")
    cred_meta = (
        f"{route.credential.value} ({route.credential.source}"
        + (f": {route.credential.detail}" if route.credential.detail else "")
        + ")"
    )
    print(f"  Credential:  {cred_meta}")
    print(
        f"  Permission:  {route.permission_mode.value} "
        f"({route.permission_mode.source}, applies: {route.applies.get('permission_mode', 'next run')})"
    )
    print(f"  Workspace:   {'trusted' if route.trusted else 'untrusted'}")
    if "policy" in payload:
        p_info = payload["policy"]
        print(
            f"  Policy Tier: {p_info['tier']} (toolset: {p_info['toolset']} "
            f"[{p_info['tool_limit']} tools], verify: {p_info['verification_mode']})"
        )
    if route.error:
        print(f"  Config Err:  {route.error}")
    for ignored in route.ignored:
        print(f"  Ignored:     {ignored.key} from {ignored.source} ({ignored.reason})")
    print(f"  WorkDir:     {payload['workdir']}")
    if payload["git_branch"]:
        print(f"  Git branch:  {payload['git_branch']}")
    print(f"  Sessions:    {payload['sessions_available']} saved")
    return 0
