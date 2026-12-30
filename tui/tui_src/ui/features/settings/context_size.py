"""How much of the context of the model in use a run may take. The server says how much there is."""

from __future__ import annotations

from typing import Any

from textual.widgets import Label, Select

from ..._bridge_ui_services import BridgeUiServicesMixin

_SIZES = (8_000, 16_000, 32_000, 64_000, 100_000, 128_000, 200_000)


def build_context_section(in_use: tuple[str, str] | tuple[()], now: int = 0, source: str = "") -> list[Any]:
    provider, model = in_use or ("", "")
    if not provider or not model:
        return []
    limit = BridgeUiServicesMixin.context_limit(provider, model)
    sizes = sorted({*_SIZES, limit} - {0})
    field: Select[str] = Select(
        [("All that the server has", "0"), *((f"At most {size:,} tokens", str(size)) for size in sizes)],
        value=str(limit), id="field_context_limit", allow_blank=False,
    )
    field.in_use, field.before = (provider, model), limit  # type: ignore[attr-defined]
    words = f": {now:,} tokens now{f' ({source})' if source else ''}" if now else ""
    return [Label("Context", classes="section_title"), Label(f"Use of {model}{words}", classes="field_label", markup=False), field]


def save_context_limit(screen: Any) -> bool:
    """Store a changed limit and use it from the next task on."""
    for field in screen.query("#field_context_limit"):
        limit = int(str(field.value))
        if limit == field.before:
            continue
        try:
            limits = BridgeUiServicesMixin.save_context_limit(field.in_use[0], field.in_use[1], limit)
        except (OSError, ValueError):
            return False
        refresh = getattr(getattr(screen.app, "_bridge", None), "refresh_context_size", None)
        if callable(refresh):
            refresh(limits)
    return True
