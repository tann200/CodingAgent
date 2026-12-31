"""N4/TG-2: every registered tool has a row in ``TOOL_PERMISSIONS``.

A tool without a row counts as ``DEFAULT_PERMISSION_LEVEL``
(``WORKSPACE_WRITE``), so a plainly reading tool that was never given a row
is silently treated as a writer — and is blocked in read-only mode.  This
test compares every tool the production registry builds with the table and
fails with the name of each tool that has no row.
"""

from __future__ import annotations

import pytest

from src.tools import build_registry
from src.tools.tools_config import (
    PermissionLevel,
    TOOL_PERMISSIONS,
    get_tool_permission,
    reset_to_defaults,
    resolve_tool_alias,
    set_active_permission_mode,
)


def test_every_registered_tool_has_a_permission_row() -> None:
    registry = build_registry()
    missing = sorted(
        name
        for name in registry.list()
        if resolve_tool_alias(name) not in TOOL_PERMISSIONS
    )
    assert not missing, (
        "registered tools without a TOOL_PERMISSIONS row "
        f"(they count as {PermissionLevel.WORKSPACE_WRITE.value}): {missing}"
    )


@pytest.mark.parametrize(
    "name",
    ["security_scan", "check_background_task", "test_report"],
)
def test_plainly_reading_tools_are_read_only(name: str) -> None:
    assert (
        get_tool_permission(name) == PermissionLevel.READ_ONLY
    ), f"{name} reads the workspace and changes nothing; it must be READ_ONLY"


def test_read_only_mode_lets_the_reading_tools_through() -> None:
    from src.core.orchestration.pipeline.permissions import (
        _check_permission_mode_guard,
    )

    set_active_permission_mode(PermissionLevel.READ_ONLY)
    try:
        for name in ("security_scan", "check_background_task", "test_report"):
            assert (
                _check_permission_mode_guard(None, name) is None
            ), f"{name} was blocked although it only reads"
        assert _check_permission_mode_guard(None, "write_file") is not None
    finally:
        reset_to_defaults()
